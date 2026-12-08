"""The socket link to Ableton: connection lifecycle and command dispatch.

Everything that talks to the Remote Script goes through here. Kept separate from
the tool modules so they can import ``send`` without importing each other, and
separate from ``app`` so the MCPServer instance can be built on top of it without
a cycle.
"""

import contextlib
import json
import logging
import os
import socket
import threading
import time
from dataclasses import dataclass
from typing import Any, cast

from mcp.server.mcpserver.exceptions import ToolError

from .commands import MODIFYING_COMMANDS, CommandName
from .provenance import remote_script_drift
from .schemas import Command

ABLETON_HOST = os.environ.get("ABLETON_HOST", "localhost")
ABLETON_PORT = int(os.environ.get("ABLETON_PORT", "9877"))
# The Remote Script (2.19+) serves from Live's main thread, ~20x faster per
# command than its old socket thread. In a Live started with an older script
# and hot-reloaded to 2.19, the old server keeps ABLETON_PORT and the fast one
# listens on the next port until Live restarts; so unless the port is pinned
# with ABLETON_PORT, connecting tries that one first (a refused localhost
# connect costs well under a millisecond).
PROBE_MAIN_LOOP_PORT = "ABLETON_PORT" not in os.environ

# Configure logging
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger("AbletonMCPServer")

# Socket timeouts (seconds). Every command runs on Live's main thread, and the
# Remote Script gives each one its own budget (10s by default). The client must
# wait a little longer than that, so the Remote Script's own timeout message —
# which says whether the command was cancelled or may still have applied —
# arrives instead of a bare socket timeout. Modifying commands get a wider
# budget because they also open and close an undo step.
DEFAULT_TIMEOUT = 12.0
MODIFYING_TIMEOUT = 15.0

# Commands whose Remote Script handler is unusually slow (file I/O, decoding,
# a browser walk), so they need more than the standard budgets.
LONG_RUNNING_COMMAND_TIMEOUTS: dict[CommandName, float] = {
    CommandName.CREATE_AUDIO_CLIP: 65.0,
    CommandName.CREATE_ARRANGEMENT_AUDIO_CLIP: 65.0,
    CommandName.SEARCH_BROWSER: 35.0,
    CommandName.INTROSPECT_API: 35.0,
    CommandName.LOAD_SAMPLE_FILE: 35.0,
    # Live's audio-to-MIDI analysis of a whole clip (the Remote Script allows 120 s).
    CommandName.CONVERT_AUDIO_TO_MIDI: 125.0,
    # Writing a large set to disk.
    CommandName.SAVE_LIVE_SET: 35.0,
    # The longest wait get_events allows (_MAX_EVENT_WAIT), plus margin.
    CommandName.GET_EVENTS: 35.0,
    # Up to 5000 ops in one main-thread pass (the Remote Script allows 30 s).
    CommandName.BATCH: 35.0,
}


def _parse_response(data: bytes) -> dict[str, Any] | None:
    """Parse a response from the bytes received so far.

    Returns None while ``data`` is still a valid prefix of a response. A
    multi-byte UTF-8 character split across two ``recv`` calls is such a
    prefix, not an error: decoding per chunk used to turn it into a transport
    failure. Raises :class:`AbletonTransportError` for bytes that can never
    become a response.
    """
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        if e.end == len(data) and e.reason == "unexpected end of data":
            return None
        raise AbletonTransportError(f"Response from Ableton is not valid UTF-8: {e}") from e
    try:
        response = json.loads(text)
    except json.JSONDecodeError as e:
        if (
            e.msg.startswith("Unterminated string")
            or e.pos >= len(text.rstrip())
            # A "\uXXXX" escape cut off by the end of a read. Live escapes all
            # non-ASCII, so a long name crossing an 8 KB boundary hit this.
            or (e.msg.startswith("Invalid \\uXXXX escape") and e.pos >= len(text) - 6)
        ):
            return None
        raise AbletonTransportError(f"Invalid response from Ableton: {e}") from e
    if not isinstance(response, dict):
        raise AbletonTransportError("Response from Ableton is not a JSON object")
    return cast("dict[str, Any]", response)


class AbletonError(Exception):
    """Live received the command and refused it.

    A *remote* error — a bad parameter name, an out-of-range index — as opposed
    to a transport failure. Distinguishing the two matters twice over: these
    used to be reported as "Communication error with Ableton", which points
    debugging at the socket when the socket is fine, and they used to reset the
    connection, so every rejected parameter forced a needless reconnect.

    ``detail`` is the structured part of the error when the Remote Script sent
    one (a failed ``batch`` says which op failed and what was rolled back).
    """

    def __init__(self, message: str, detail: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.detail = detail


class AbletonTransportError(Exception):
    """The socket link itself failed: connect, send, receive, or decode.

    Deliberately *not* a subclass of :class:`AbletonError`. ``send_command``
    re-raises ``AbletonError`` early to keep a healthy socket alive; a transport
    failure must fall through to the handlers below it that clear ``self.sock``,
    so the next call reconnects instead of reusing a dead socket.
    """


@dataclass
class AbletonConnection:
    host: str
    port: int
    sock: socket.socket | None = None
    # Try port + 1 first (see PROBE_MAIN_LOOP_PORT); off when the port is pinned.
    probe_main_loop: bool = False

    def connect(self) -> bool:
        """Connect to the Ableton Remote Script socket server"""
        if self.sock:
            return True

        if self.probe_main_loop:
            try:
                fast = socket.create_connection((self.host, self.port + 1), timeout=0.5)
            except OSError:
                pass  # nothing there: the main loop, if any, is on self.port
            else:
                fast.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                fast.settimeout(None)
                self.sock = fast
                self.port += 1
                logger.info(f"Connected to Ableton's main-loop server at {self.host}:{self.port}")
                return True

        try:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.sock.settimeout(5.0)
            self.sock.connect((self.host, self.port))
            self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.sock.settimeout(None)
            logger.info(f"Connected to Ableton at {self.host}:{self.port}")
            return True
        except Exception as e:
            logger.error(f"Failed to connect to Ableton at {self.host}:{self.port}: {e!s}")
            self.sock = None
            return False

    def disconnect(self):
        """Disconnect from the Ableton Remote Script"""
        if self.sock:
            try:
                self.sock.close()
            except Exception as e:
                logger.error(f"Error disconnecting from Ableton: {e!s}")
            finally:
                self.sock = None

    def receive_full_response(
        self, sock: socket.socket, buffer_size: int = 8192, timeout: float | None = None
    ) -> bytes:
        """Receive the complete response, potentially in multiple chunks.

        ``timeout`` is the read budget in seconds. It must be threaded through
        from the caller: this used to hardcode 15s, which silently overwrote the
        per-command budget :meth:`send_command` had just set — so the 65s
        allowance for slow file-decoding commands never applied and a large
        audio import could be abandoned while Live was still working on it.
        None leaves whatever the caller already set on the socket.
        """
        buffer = bytearray()
        if timeout is not None:
            sock.settimeout(timeout)

        try:
            while True:
                try:
                    chunk = sock.recv(buffer_size)
                    if not chunk:
                        if not buffer:
                            raise AbletonTransportError(
                                "Connection closed before receiving any data"
                            )
                        break

                    buffer += chunk
                    # A response is a JSON object, so only a chunk ending in
                    # "}" can complete it. Parsing on every chunk re-scanned
                    # everything received so far: quadratic in response size.
                    if chunk.rstrip()[-1:] == b"}" and _parse_response(bytes(buffer)) is not None:
                        logger.info(f"Received complete response ({len(buffer)} bytes)")
                        return bytes(buffer)
                except TimeoutError:
                    logger.warning("Socket timeout during chunked receive")
                    break
                except (ConnectionError, BrokenPipeError, ConnectionResetError) as e:
                    logger.error(f"Socket connection error during receive: {e!s}")
                    raise
        except Exception as e:
            logger.error(f"Error during receive: {e!s}")
            raise

        # If we get here, we either timed out or broke out of the loop
        if buffer:
            data = bytes(buffer)
            logger.info(f"Returning data after receive completion ({len(data)} bytes)")
            if _parse_response(data) is None:
                raise AbletonTransportError("Incomplete JSON response received")
            return data
        else:
            raise AbletonTransportError("No data received")

    def send_command(
        self,
        command_type: CommandName,
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """Send a command to Ableton and return the response.

        ``timeout`` overrides the command's usual read budget (seconds).
        """
        if not self.sock and not self.connect():
            raise ConnectionError("Not connected to Ableton")
        assert self.sock is not None  # narrowed by the connect() check above

        command: Command = {"type": command_type, "params": params or {}}
        # Bound up front so the JSONDecodeError handler can log the raw bytes
        # without a locals() check (it is only assigned inside the try below).
        response_data = b""

        try:
            logger.info(f"Sending command: {command_type} with params: {params}")

            # Send the command
            self.sock.sendall(json.dumps(command).encode("utf-8"))
            logger.info("Command sent, waiting for response...")

            # Set timeout based on command type
            if timeout is not None:
                pass
            elif command_type in LONG_RUNNING_COMMAND_TIMEOUTS:
                timeout = LONG_RUNNING_COMMAND_TIMEOUTS[command_type]
            elif command_type in MODIFYING_COMMANDS:
                timeout = MODIFYING_TIMEOUT
            else:
                timeout = DEFAULT_TIMEOUT

            # Receive the response under that budget (see receive_full_response:
            # passing it through is what makes the budget take effect).
            response_data = self.receive_full_response(self.sock, timeout=timeout)
            logger.info(f"Received {len(response_data)} bytes of data")

            # receive_full_response only returns once this parses.
            response = _parse_response(response_data)
            assert response is not None
            logger.info(f"Response parsed, status: {response.get('status', 'unknown')}")

            if response.get("status") == "error":
                logger.error(f"Ableton error: {response.get('message')}")
                detail = response.get("detail")
                raise AbletonError(
                    response.get("message", "Unknown error from Ableton"),
                    cast("dict[str, Any]", detail) if isinstance(detail, dict) else None,
                )

            return response.get("result", {})
        except AbletonError:
            # Live rejected the command. The transport did its job — keep the
            # socket and let the message through unwrapped.
            raise
        except TimeoutError:
            logger.error("Socket timeout while waiting for response from Ableton")
            self.disconnect()
            raise AbletonTransportError("Timeout waiting for Ableton response") from None
        except (ConnectionError, BrokenPipeError, ConnectionResetError) as e:
            logger.error(f"Socket connection error: {e!s}")
            self.disconnect()
            raise AbletonTransportError(f"Connection to Ableton lost: {e!s}") from e
        except AbletonTransportError as e:
            logger.error(f"Transport error talking to Ableton: {e!s}")
            if response_data:
                logger.error(f"Raw response (first 200 bytes): {response_data[:200]}")
            # Close rather than just drop the socket: a dropped-but-open socket
            # leaked its fd and left a Remote Script client thread blocked in
            # recv() for the rest of the session.
            self.disconnect()
            raise
        except Exception as e:
            logger.error(f"Error communicating with Ableton: {e!s}")
            self.disconnect()
            raise AbletonTransportError(f"Communication error with Ableton: {e!s}") from e


_ableton_connection: AbletonConnection | None = None

# One request at a time on the shared socket. MCP SDK 2 runs each sync tool on
# a worker thread, so two tool calls can overlap; without this they would
# interleave their sends and read each other's responses. Reentrant because
# the startup handshake sends from inside a connection check.
_socket_lock = threading.RLock()


def get_ableton_connection() -> AbletonConnection:
    """Get or create a persistent Ableton connection"""
    global _ableton_connection

    if _ableton_connection is not None and _ableton_connection.sock is not None:
        try:
            # Check if the socket is still alive by peeking for data
            # MSG_PEEK + MSG_DONTWAIT will raise BlockingIOError if alive but no data,
            # or return b'' if the remote end has closed the connection.
            _ableton_connection.sock.setblocking(False)
            try:
                data = _ableton_connection.sock.recv(1, socket.MSG_PEEK)
                if data == b"":
                    raise ConnectionError("Remote end closed")
            except BlockingIOError:
                pass  # Socket is alive, just no data waiting — this is normal
            finally:
                _ableton_connection.sock.setblocking(True)
            return _ableton_connection
        except Exception as e:
            logger.warning(f"Existing connection is no longer valid: {e!s}")
            # Best-effort close of a socket already known to be broken; whatever
            # disconnect() hits here is not worth reporting over the failure
            # above, and we drop the connection either way.
            with contextlib.suppress(Exception):
                _ableton_connection.disconnect()
            _ableton_connection = None

    # Connection doesn't exist or is invalid, create a new one
    if _ableton_connection is None:
        max_attempts = 3
        for attempt in range(1, max_attempts + 1):
            try:
                logger.info(
                    f"Connecting to Ableton at {ABLETON_HOST}:{ABLETON_PORT} (attempt {attempt}/{max_attempts})..."
                )
                _ableton_connection = AbletonConnection(
                    host=ABLETON_HOST, port=ABLETON_PORT, probe_main_loop=PROBE_MAIN_LOOP_PORT
                )
                if _ableton_connection.connect():
                    logger.info("Created new persistent connection to Ableton")
                    return _ableton_connection
                else:
                    _ableton_connection = None
            except Exception as e:
                logger.error(f"Connection attempt {attempt} failed: {e!s}")
                if _ableton_connection:
                    _ableton_connection.disconnect()
                    _ableton_connection = None

            if attempt < max_attempts:
                time.sleep(1.0)

        # If we get here, all connection attempts failed
        if _ableton_connection is None:
            logger.error("Failed to connect to Ableton after multiple attempts")
            raise AbletonTransportError(
                "Could not connect to Ableton. Make sure the Remote Script is running."
            )

    return _ableton_connection


def send(command_type: CommandName, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Send a command over the shared persistent Ableton connection.

    Thin wrapper so tools don't each repeat the get-connection/send-command
    dance. Raises on connection loss or an error status from the Remote Script.
    """
    with _socket_lock:
        return get_ableton_connection().send_command(command_type, params)


def log_capability_handshake() -> None:
    """Warn if the installed Remote Script is older than this server's tool list.

    Best-effort: an old Remote Script without get_capabilities just fails the
    handshake and we stay quiet. This surfaces the version-drift that otherwise
    shows up as "Unknown command" mid-session.
    """
    try:
        caps = send(CommandName.GET_CAPABILITIES)
    except Exception as e:
        logger.debug(f"Capability handshake skipped: {e}")
        return
    remote_commands = set(caps.get("commands", []))
    if not remote_commands:
        return
    # The full vocabulary, not just the modifying subset — a Remote Script
    # missing a read-only command is just as broken.
    missing = {c.value for c in CommandName} - remote_commands
    version = caps.get("version", "unknown")
    drift = remote_script_drift(caps.get("version"))
    if drift["stale"]:
        logger.warning(drift["warning"])
    if missing:
        logger.warning(
            "Installed Ableton Remote Script (v%s) is missing %d command(s) this "
            "server expects: %s. Reinstall it with `just install-remote` and reload "
            "the control surface in Live.",
            version,
            len(missing),
            ", ".join(sorted(missing)),
        )
    else:
        logger.info(
            "Ableton Remote Script v%s handshake OK (%d commands)",
            version,
            len(remote_commands),
        )


def reset_connection() -> None:
    """Drop the shared connection, disconnecting it if it is still open.

    Used by the server lifespan on shutdown; kept here so the module-level
    connection has exactly one owner.
    """
    global _ableton_connection
    with _socket_lock:
        if _ableton_connection:
            logger.info("Disconnecting from Ableton on shutdown")
            _ableton_connection.disconnect()
            _ableton_connection = None


def confirm_toggle(
    result: dict[str, Any],
    field: str,
    requested: bool,
    subject: str,
    on_word: str,
    off_word: str,
) -> str:
    """Report a boolean setter from Live's READ-BACK value, not the request.

    The Remote Script's mute/solo handlers already re-read the property after
    writing it and return the result. Formatting the confirmation from the
    request argument instead threw that away, so a refused or clamped change
    would still be reported as a success — the one failure mode a producer
    cannot detect from the outside.

    If Live disagrees with what was asked, that is an error: raise it. Falls back to the requested value when the field is absent, so an
    older Remote Script degrades to the previous behaviour.
    """
    actual = result.get(field)
    if not isinstance(actual, bool):
        return f"{on_word if requested else off_word} {subject}"
    if actual != requested:
        raise ToolError(
            f"Asked to set {field}={requested} on {subject}, "
            f"but Live reports {field}={actual}: the change did not take"
        )
    return f"{on_word if actual else off_word} {subject}"
