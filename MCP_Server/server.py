# ableton_mcp_server.py
import json
import logging
import os
import socket
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from mcp.server.fastmcp import Context, FastMCP, Image

from . import audio
from .live_enums import (
    HIDEABLE_VIEWS,
    BrowserCategory,
    ClipLaunchQuantization,
    GridQuantization,
    LaunchMode,
    MonitoringState,
    Quantization,
    RecordingQuantization,
    SimplerPlaybackMode,
    SlicingStyle,
    ViewName,
    WarpMode,
)
from .schemas import Command, EnvelopePoint, ExtendedNoteDict, NoteDict

ABLETON_HOST = os.environ.get("ABLETON_HOST", "localhost")
ABLETON_PORT = int(os.environ.get("ABLETON_PORT", "9877"))

# Configure logging
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger("AbletonMCPServer")

# Socket timeouts (seconds). Commands that mutate Live's state are dispatched
# onto Live's main thread and may take a little longer, so they get a wider
# budget than read-only queries.
DEFAULT_TIMEOUT = 10.0
MODIFYING_TIMEOUT = 15.0

# Commands that change Live's state. Kept in one place so the send-side timeout
# logic and the Remote Script's main-thread routing stay in agreement.
MODIFYING_COMMANDS: frozenset[str] = frozenset(
    {
        "create_midi_track",
        "set_track_name",
        "create_clip",
        "create_audio_clip",
        "add_notes_to_clip",
        "set_clip_name",
        "set_tempo",
        "fire_clip",
        "stop_clip",
        "start_playback",
        "stop_playback",
        "record_resample",
        "stop_resample",
        "load_browser_item",
        # Arrangement view commands
        "switch_to_arrangement_view",
        "set_current_song_time",
        "duplicate_session_clip_to_arrangement",
        # Mixer
        "set_track_volume",
        "set_track_pan",
        "set_track_send",
        "set_track_mute",
        "set_track_solo",
        "set_track_arm",
        "set_track_color",
        # Device parameters
        "set_device_parameter",
        "set_device_parameter_by_name",
        "delete_device",
        # Track management
        "create_audio_track",
        "create_return_track",
        "delete_track",
        "duplicate_track",
        # Clip editing
        "remove_clip_notes",
        "set_clip_loop",
        "duplicate_clip",
        "delete_clip",
        "quantize_clip",
        "set_clip_gain",
        # Scenes
        "create_scene",
        "delete_scene",
        "fire_scene",
        "set_scene_name",
        "set_scene_tempo",
        # Transport / global
        "undo",
        "redo",
        "set_metronome",
        "set_loop",
        "stop_all_clips",
        "capture_midi",
        "set_time_signature",
        # Simpler / sample
        "set_simpler_playback_mode",
        "slice_sample",
        "add_slice",
        "remove_slice",
        "clear_slices",
        "set_sample_gain",
        # Racks / drum racks
        "set_chain_mute",
        "set_chain_solo",
        "set_chain_name",
        "set_chain_color",
        "set_chain_volume",
        "set_chain_pan",
        "set_drum_pad_mute",
        "set_drum_pad_solo",
        "randomize_macros",
        "store_variation",
        "recall_variation",
        "delete_variation",
        # Browser sample loading
        "load_sample_to_device",
        "preview_browser_item",
        "stop_preview",
        # Selection / navigation
        "select_track",
        "select_scene",
        "select_clip",
        "select_device",
        "show_view",
        "hide_view",
        "set_follow_song",
        # Recording / performance
        "set_session_record",
        "trigger_session_record",
        "set_arrangement_overdub",
        "set_overdub",
        "set_punch",
        "set_record_mode",
        "re_enable_automation",
        "set_session_automation_record",
        "set_clip_trigger_quantization",
        "set_midi_recording_quantization",
        # Deep clip editing
        "create_arrangement_midi_clip",
        "create_arrangement_audio_clip",
        "add_notes_extended",
        "set_clip_pitch",
        "set_clip_warping",
        "crop_clip",
        "duplicate_clip_loop",
        "set_clip_color",
        "set_clip_launch_quantization",
        "set_clip_launch_mode",
        "set_clip_legato",
        "set_clip_envelope",
        "clear_clip_envelope",
        # Cue points / groove / scale / master & returns
        "jump_to_next_cue",
        "jump_to_prev_cue",
        "set_or_delete_cue",
        "set_groove_amount",
        "set_swing_amount",
        "set_scale",
        "set_master_volume",
        "set_master_pan",
        "set_return_volume",
        "set_return_pan",
        # Track routing / grouping
        "set_track_input_routing",
        "set_track_output_routing",
        "set_track_monitoring",
        "set_group_fold",
        # Simpler sample range / warp + selective note editing
        "set_simpler_sample_range",
        "set_simpler_warp",
        "remove_notes_range",
        "transpose_clip_notes",
    }
)

# Commands whose work on Live's main thread can take noticeably longer than the
# default modifying-command budget (e.g. importing/decoding a large audio file).
# They get a wider socket timeout so we don't give up before the Remote Script's
# own queue does.
LONG_RUNNING_COMMAND_TIMEOUTS: dict[str, float] = {
    "create_audio_clip": 65.0,
    "create_arrangement_audio_clip": 65.0,
}


@dataclass
class AbletonConnection:
    host: str
    port: int
    sock: socket.socket | None = None

    def connect(self) -> bool:
        """Connect to the Ableton Remote Script socket server"""
        if self.sock:
            return True

        try:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.sock.settimeout(5.0)
            self.sock.connect((self.host, self.port))
            self.sock.settimeout(None)
            logger.info(f"Connected to Ableton at {self.host}:{self.port}")
            return True
        except Exception as e:
            logger.error(f"Failed to connect to Ableton at {self.host}:{self.port}: {str(e)}")
            self.sock = None
            return False

    def disconnect(self):
        """Disconnect from the Ableton Remote Script"""
        if self.sock:
            try:
                self.sock.close()
            except Exception as e:
                logger.error(f"Error disconnecting from Ableton: {str(e)}")
            finally:
                self.sock = None

    def receive_full_response(self, sock: socket.socket, buffer_size: int = 8192) -> bytes:
        """Receive the complete response, potentially in multiple chunks"""
        chunks = []
        sock.settimeout(15.0)  # Increased timeout for operations that might take longer

        try:
            while True:
                try:
                    chunk = sock.recv(buffer_size)
                    if not chunk:
                        if not chunks:
                            raise Exception("Connection closed before receiving any data")
                        break

                    chunks.append(chunk)

                    # Check if we've received a complete JSON object
                    try:
                        data = b"".join(chunks)
                        json.loads(data.decode("utf-8"))
                        logger.info(f"Received complete response ({len(data)} bytes)")
                        return data
                    except json.JSONDecodeError:
                        # Incomplete JSON, continue receiving
                        continue
                except TimeoutError:
                    logger.warning("Socket timeout during chunked receive")
                    break
                except (ConnectionError, BrokenPipeError, ConnectionResetError) as e:
                    logger.error(f"Socket connection error during receive: {str(e)}")
                    raise
        except Exception as e:
            logger.error(f"Error during receive: {str(e)}")
            raise

        # If we get here, we either timed out or broke out of the loop
        if chunks:
            data = b"".join(chunks)
            logger.info(f"Returning data after receive completion ({len(data)} bytes)")
            try:
                json.loads(data.decode("utf-8"))
                return data
            except json.JSONDecodeError:
                raise Exception("Incomplete JSON response received") from None
        else:
            raise Exception("No data received")

    def send_command(
        self, command_type: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Send a command to Ableton and return the response"""
        if not self.sock and not self.connect():
            raise ConnectionError("Not connected to Ableton")
        assert self.sock is not None  # narrowed by the connect() check above

        command: Command = {"type": command_type, "params": params or {}}

        try:
            logger.info(f"Sending command: {command_type} with params: {params}")

            # Send the command
            self.sock.sendall(json.dumps(command).encode("utf-8"))
            logger.info("Command sent, waiting for response...")

            # Set timeout based on command type
            if command_type in LONG_RUNNING_COMMAND_TIMEOUTS:
                timeout = LONG_RUNNING_COMMAND_TIMEOUTS[command_type]
            elif command_type in MODIFYING_COMMANDS:
                timeout = MODIFYING_TIMEOUT
            else:
                timeout = DEFAULT_TIMEOUT
            self.sock.settimeout(timeout)

            # Receive the response
            response_data = self.receive_full_response(self.sock)
            logger.info(f"Received {len(response_data)} bytes of data")

            # Parse the response
            response = json.loads(response_data.decode("utf-8"))
            logger.info(f"Response parsed, status: {response.get('status', 'unknown')}")

            if response.get("status") == "error":
                logger.error(f"Ableton error: {response.get('message')}")
                raise Exception(response.get("message", "Unknown error from Ableton"))

            return response.get("result", {})
        except TimeoutError:
            logger.error("Socket timeout while waiting for response from Ableton")
            self.sock = None
            raise Exception("Timeout waiting for Ableton response") from None
        except (ConnectionError, BrokenPipeError, ConnectionResetError) as e:
            logger.error(f"Socket connection error: {str(e)}")
            self.sock = None
            raise Exception(f"Connection to Ableton lost: {str(e)}") from e
        except json.JSONDecodeError as e:
            logger.error(f"Invalid JSON response from Ableton: {str(e)}")
            if "response_data" in locals() and response_data:
                logger.error(f"Raw response (first 200 bytes): {response_data[:200]}")
            self.sock = None
            raise Exception(f"Invalid response from Ableton: {str(e)}") from e
        except Exception as e:
            logger.error(f"Error communicating with Ableton: {str(e)}")
            self.sock = None
            raise Exception(f"Communication error with Ableton: {str(e)}") from e


@asynccontextmanager
async def server_lifespan(server: FastMCP) -> AsyncIterator[dict[str, Any]]:
    """Manage server startup and shutdown lifecycle"""
    try:
        logger.info("AbletonMCP server starting up")

        try:
            get_ableton_connection()
            logger.info("Successfully connected to Ableton on startup")
            _log_capability_handshake()
        except Exception as e:
            logger.warning(f"Could not connect to Ableton on startup: {str(e)}")
            logger.warning("Make sure the Ableton Remote Script is running")

        yield {}
    finally:
        global _ableton_connection
        if _ableton_connection:
            logger.info("Disconnecting from Ableton on shutdown")
            _ableton_connection.disconnect()
            _ableton_connection = None
        logger.info("AbletonMCP server shut down")


# Create the MCP server with lifespan support
mcp = FastMCP("AbletonMCP", lifespan=server_lifespan)

# Global connection for resources
_ableton_connection: AbletonConnection | None = None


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
            logger.warning(f"Existing connection is no longer valid: {str(e)}")
            try:
                _ableton_connection.disconnect()
            except Exception:
                pass
            _ableton_connection = None

    # Connection doesn't exist or is invalid, create a new one
    if _ableton_connection is None:
        max_attempts = 3
        for attempt in range(1, max_attempts + 1):
            try:
                logger.info(
                    f"Connecting to Ableton at {ABLETON_HOST}:{ABLETON_PORT} (attempt {attempt}/{max_attempts})..."
                )
                _ableton_connection = AbletonConnection(host=ABLETON_HOST, port=ABLETON_PORT)
                if _ableton_connection.connect():
                    logger.info("Created new persistent connection to Ableton")
                    return _ableton_connection
                else:
                    _ableton_connection = None
            except Exception as e:
                logger.error(f"Connection attempt {attempt} failed: {str(e)}")
                if _ableton_connection:
                    _ableton_connection.disconnect()
                    _ableton_connection = None

            if attempt < max_attempts:
                time.sleep(1.0)

        # If we get here, all connection attempts failed
        if _ableton_connection is None:
            logger.error("Failed to connect to Ableton after multiple attempts")
            raise Exception("Could not connect to Ableton. Make sure the Remote Script is running.")

    return _ableton_connection


def _send(command_type: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Send a command over the shared persistent Ableton connection.

    Thin wrapper so tools don't each repeat the get-connection/send-command
    dance. Raises on connection loss or an error status from the Remote Script.
    """
    return get_ableton_connection().send_command(command_type, params)


def _log_capability_handshake() -> None:
    """Warn if the installed Remote Script is older than this server's tool list.

    Best-effort: an old Remote Script without get_capabilities just fails the
    handshake and we stay quiet. This surfaces the version-drift that otherwise
    shows up as "Unknown command" mid-session.
    """
    try:
        caps = _send("get_capabilities")
    except Exception as e:
        logger.debug(f"Capability handshake skipped: {e}")
        return
    remote_commands = set(caps.get("commands", []))
    if not remote_commands:
        return
    missing = MODIFYING_COMMANDS - remote_commands
    version = caps.get("version", "unknown")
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


# Core Tool endpoints


@mcp.tool()
def get_session_info(ctx: Context) -> str:
    """Get detailed information about the current Ableton session"""
    try:
        result = _send("get_session_info")
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting session info from Ableton: {str(e)}")
        return f"Error getting session info: {str(e)}"


@mcp.tool()
def get_track_info(ctx: Context, track_index: int) -> str:
    """
    Get detailed information about a specific track in Ableton.

    Parameters:
    - track_index: The index of the track to get information about
    """
    try:
        result = _send("get_track_info", {"track_index": track_index})
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting track info from Ableton: {str(e)}")
        return f"Error getting track info: {str(e)}"


@mcp.tool()
def create_midi_track(ctx: Context, index: int = -1) -> str:
    """
    Create a new MIDI track in the Ableton session.

    Parameters:
    - index: The index to insert the track at (-1 = end of list)
    """
    try:
        result = _send("create_midi_track", {"index": index})
        return f"Created new MIDI track: {result.get('name', 'unknown')}"
    except Exception as e:
        logger.error(f"Error creating MIDI track: {str(e)}")
        return f"Error creating MIDI track: {str(e)}"


@mcp.tool()
def set_track_name(ctx: Context, track_index: int, name: str) -> str:
    """
    Set the name of a track.

    Parameters:
    - track_index: The index of the track to rename
    - name: The new name for the track
    """
    try:
        result = _send("set_track_name", {"track_index": track_index, "name": name})
        return f"Renamed track to: {result.get('name', name)}"
    except Exception as e:
        logger.error(f"Error setting track name: {str(e)}")
        return f"Error setting track name: {str(e)}"


@mcp.tool()
def create_clip(ctx: Context, track_index: int, clip_index: int, length: float = 4.0) -> str:
    """
    Create a new MIDI clip in the specified track and clip slot.

    Parameters:
    - track_index: The index of the track to create the clip in
    - clip_index: The index of the clip slot to create the clip in
    - length: The length of the clip in beats (default: 4.0)
    """
    try:
        _send(
            "create_clip", {"track_index": track_index, "clip_index": clip_index, "length": length}
        )
        return (
            f"Created new clip at track {track_index}, slot {clip_index} with length {length} beats"
        )
    except Exception as e:
        logger.error(f"Error creating clip: {str(e)}")
        return f"Error creating clip: {str(e)}"


@mcp.tool()
def create_audio_clip(ctx: Context, track_index: int, clip_index: int, path: str) -> str:
    """
    Create a new audio clip in an audio track's clip slot by importing a file.

    Requires Ableton Live 12.0.5 or newer — the underlying
    ClipSlot.create_audio_clip Live API was introduced in 12.0.5 and is not
    available in earlier 12.0.x releases.

    Parameters:
    - track_index: The index of the audio track to create the clip in
    - clip_index: The index of the clip slot to create the clip in
    - path: Absolute path to a supported audio file (e.g. a .wav). The target
      track must be an audio track and the clip slot must be empty.
    """
    try:
        result = _send(
            "create_audio_clip",
            {"track_index": track_index, "clip_index": clip_index, "path": path},
        )
        return f"Created audio clip '{result.get('name', 'clip')}' at track {track_index}, slot {clip_index} (length {result.get('length', '?')} beats)"
    except Exception as e:
        logger.error(f"Error creating audio clip: {str(e)}")
        return f"Error creating audio clip: {str(e)}"


@mcp.tool()
def add_notes_to_clip(
    ctx: Context, track_index: int, clip_index: int, notes: list[NoteDict]
) -> str:
    """
    Add MIDI notes to a clip.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot containing the clip
    - notes: List of note dictionaries, each with pitch, start_time, duration, velocity, and mute
    """
    try:
        _send(
            "add_notes_to_clip",
            {"track_index": track_index, "clip_index": clip_index, "notes": notes},
        )
        return f"Added {len(notes)} notes to clip at track {track_index}, slot {clip_index}"
    except Exception as e:
        logger.error(f"Error adding notes to clip: {str(e)}")
        return f"Error adding notes to clip: {str(e)}"


@mcp.tool()
def set_clip_name(ctx: Context, track_index: int, clip_index: int, name: str) -> str:
    """
    Set the name of a clip.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot containing the clip
    - name: The new name for the clip
    """
    try:
        _send("set_clip_name", {"track_index": track_index, "clip_index": clip_index, "name": name})
        return f"Renamed clip at track {track_index}, slot {clip_index} to '{name}'"
    except Exception as e:
        logger.error(f"Error setting clip name: {str(e)}")
        return f"Error setting clip name: {str(e)}"


@mcp.tool()
def set_tempo(ctx: Context, tempo: float) -> str:
    """
    Set the tempo of the Ableton session.

    Parameters:
    - tempo: The new tempo in BPM
    """
    try:
        _send("set_tempo", {"tempo": tempo})
        return f"Set tempo to {tempo} BPM"
    except Exception as e:
        logger.error(f"Error setting tempo: {str(e)}")
        return f"Error setting tempo: {str(e)}"


@mcp.tool()
def load_instrument_or_effect(ctx: Context, track_index: int, uri: str) -> str:
    """
    Load an instrument or effect onto a track using its URI.

    Parameters:
    - track_index: The index of the track to load the instrument on
    - uri: The URI of the instrument or effect to load (e.g., 'query:Synths#Instrument%20Rack:Bass:FileId_5116')
    """
    try:
        result = _send("load_browser_item", {"track_index": track_index, "item_uri": uri})

        # Check if the instrument was loaded successfully
        if result.get("loaded", False):
            new_devices = result.get("new_devices", [])
            if new_devices:
                return f"Loaded instrument with URI '{uri}' on track {track_index}. New devices: {', '.join(new_devices)}"
            else:
                devices = result.get("devices_after", [])
                return f"Loaded instrument with URI '{uri}' on track {track_index}. Devices on track: {', '.join(devices)}"
        else:
            return f"Failed to load instrument with URI '{uri}'"
    except Exception as e:
        logger.error(f"Error loading instrument by URI: {str(e)}")
        return f"Error loading instrument by URI: {str(e)}"


@mcp.tool()
def fire_clip(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Start playing a clip.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot containing the clip
    """
    try:
        _send("fire_clip", {"track_index": track_index, "clip_index": clip_index})
        return f"Started playing clip at track {track_index}, slot {clip_index}"
    except Exception as e:
        logger.error(f"Error firing clip: {str(e)}")
        return f"Error firing clip: {str(e)}"


@mcp.tool()
def stop_clip(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Stop playing a clip.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot containing the clip
    """
    try:
        _send("stop_clip", {"track_index": track_index, "clip_index": clip_index})
        return f"Stopped clip at track {track_index}, slot {clip_index}"
    except Exception as e:
        logger.error(f"Error stopping clip: {str(e)}")
        return f"Error stopping clip: {str(e)}"


@mcp.tool()
def start_playback(ctx: Context) -> str:
    """Start playing the Ableton session."""
    try:
        _send("start_playback")
        return "Started playback"
    except Exception as e:
        logger.error(f"Error starting playback: {str(e)}")
        return f"Error starting playback: {str(e)}"


@mcp.tool()
def stop_playback(ctx: Context) -> str:
    """Stop playing the Ableton session."""
    try:
        _send("stop_playback")
        return "Stopped playback"
    except Exception as e:
        logger.error(f"Error stopping playback: {str(e)}")
        return f"Error stopping playback: {str(e)}"


@mcp.tool()
def get_browser_tree(ctx: Context, category_type: BrowserCategory = BrowserCategory.ALL) -> str:
    """
    Get a hierarchical tree of browser categories from Ableton.

    Parameters:
    - category_type: Which browser section to walk ('all' for every section)
    """
    try:
        result = _send("get_browser_tree", {"category_type": category_type.value})

        # Check if we got any categories
        if "available_categories" in result and len(result.get("categories", [])) == 0:
            available_cats = result.get("available_categories", [])
            return (
                f"No categories found for '{category_type}'. "
                f"Available browser categories: {', '.join(available_cats)}"
            )

        # Format the tree in a more readable way
        total_folders = result.get("total_folders", 0)
        formatted_output = (
            f"Browser tree for '{category_type}' (showing {total_folders} folders):\n\n"
        )

        def format_tree(item, indent=0):
            output = ""
            if item:
                prefix = "  " * indent
                name = item.get("name", "Unknown")
                path = item.get("path", "")
                has_more = item.get("has_more", False)

                # Add this item
                output += f"{prefix}• {name}"
                if path:
                    output += f" (path: {path})"
                if has_more:
                    output += " [...]"
                output += "\n"

                # Add children
                for child in item.get("children", []):
                    output += format_tree(child, indent + 1)
            return output

        # Format each category
        for category in result.get("categories", []):
            formatted_output += format_tree(category)
            formatted_output += "\n"

        return formatted_output
    except Exception as e:
        error_msg = str(e)
        if "Browser is not available" in error_msg:
            logger.error(f"Browser is not available in Ableton: {error_msg}")
            return "Error: The Ableton browser is not available. Make sure Ableton Live is fully loaded and try again."
        elif "Could not access Live application" in error_msg:
            logger.error(f"Could not access Live application: {error_msg}")
            return "Error: Could not access the Ableton Live application. Make sure Ableton Live is running and the Remote Script is loaded."
        else:
            logger.error(f"Error getting browser tree: {error_msg}")
            return f"Error getting browser tree: {error_msg}"


@mcp.tool()
def get_browser_items_at_path(ctx: Context, path: str, limit: int | None = None) -> str:
    """
    Get browser items at a specific path in Ableton's browser.

    Some folders (e.g. 'samples') can contain tens of thousands of items — pass
    `limit` to cap the response, or use search_browser to find items by name.

    Parameters:
    - path: Path in the format "category/folder/subfolder"
            where category is one of the available browser categories in Ableton
    - limit: Optional maximum number of items to return
    """
    try:
        result = _send("get_browser_items_at_path", {"path": path, "limit": limit})

        # Check if there was an error with available categories
        if "error" in result and "available_categories" in result:
            error = result.get("error", "")
            available_cats = result.get("available_categories", [])
            return f"Error: {error}\nAvailable browser categories: {', '.join(available_cats)}"

        return json.dumps(result, indent=2)
    except Exception as e:
        error_msg = str(e)
        if "Browser is not available" in error_msg:
            logger.error(f"Browser is not available in Ableton: {error_msg}")
            return "Error: The Ableton browser is not available. Make sure Ableton Live is fully loaded and try again."
        elif "Could not access Live application" in error_msg:
            logger.error(f"Could not access Live application: {error_msg}")
            return "Error: Could not access the Ableton Live application. Make sure Ableton Live is running and the Remote Script is loaded."
        elif "Unknown or unavailable category" in error_msg:
            logger.error(f"Invalid browser category: {error_msg}")
            return (
                f"Error: {error_msg}. Please check the available categories using get_browser_tree."
            )
        elif "Path part" in error_msg and "not found" in error_msg:
            logger.error(f"Path not found: {error_msg}")
            return f"Error: {error_msg}. Please check the path and try again."
        else:
            logger.error(f"Error getting browser items at path: {error_msg}")
            return f"Error getting browser items at path: {error_msg}"


@mcp.tool()
def load_drum_kit(ctx: Context, track_index: int, rack_uri: str, kit_path: str) -> str:
    """
    Load a drum rack and then load a specific drum kit into it.

    Parameters:
    - track_index: The index of the track to load on
    - rack_uri: The URI of the drum rack to load (e.g., 'Drums/Drum Rack')
    - kit_path: Path to the drum kit inside the browser (e.g., 'drums/acoustic/kit1')
    """
    try:
        # Step 1: Load the drum rack
        result = _send("load_browser_item", {"track_index": track_index, "item_uri": rack_uri})

        if not result.get("loaded", False):
            return f"Failed to load drum rack with URI '{rack_uri}'"

        # Step 2: Get the drum kit items at the specified path
        kit_result = _send("get_browser_items_at_path", {"path": kit_path})

        if "error" in kit_result:
            return f"Loaded drum rack but failed to find drum kit: {kit_result.get('error')}"

        # Step 3: Find a loadable drum kit
        kit_items = kit_result.get("items", [])
        loadable_kits = [item for item in kit_items if item.get("is_loadable", False)]

        if not loadable_kits:
            return f"Loaded drum rack but no loadable drum kits found at '{kit_path}'"

        # Step 4: Load the first loadable kit
        kit_uri = loadable_kits[0].get("uri")
        _send("load_browser_item", {"track_index": track_index, "item_uri": kit_uri})

        return f"Loaded drum rack and kit '{loadable_kits[0].get('name')}' on track {track_index}"
    except Exception as e:
        logger.error(f"Error loading drum kit: {str(e)}")
        return f"Error loading drum kit: {str(e)}"


# ── Arrangement view tools ────────────────────────────────────────────────────


@mcp.tool()
def switch_to_arrangement_view(ctx: Context) -> str:
    """Switch Ableton's main window to the Arrangement view."""
    try:
        _send("switch_to_arrangement_view")
        return "Switched to Arrangement view"
    except Exception as e:
        logger.error(f"Error switching to arrangement view: {str(e)}")
        return f"Error switching to arrangement view: {str(e)}"


@mcp.tool()
def set_arrangement_time(ctx: Context, time: float) -> str:
    """
    Move the arrangement playhead to a specific position.

    Parameters:
    - time: Position in beats from the start of the arrangement (e.g. 8.0 = bar 3 in 4/4)
    """
    try:
        result = _send("set_current_song_time", {"time": time})
        return f"Playhead moved to beat {result.get('current_song_time', time)}"
    except Exception as e:
        logger.error(f"Error setting arrangement time: {str(e)}")
        return f"Error setting arrangement time: {str(e)}"


@mcp.tool()
def get_arrangement_clips(ctx: Context, track_index: int) -> str:
    """
    List all clips placed in the Arrangement timeline for a track.

    Returns each clip's name, start_time, end_time, length, and type.

    Parameters:
    - track_index: The index of the track to inspect
    """
    try:
        result = _send("get_arrangement_clips", {"track_index": track_index})
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting arrangement clips: {str(e)}")
        return f"Error getting arrangement clips: {str(e)}"


@mcp.tool()
def duplicate_to_arrangement(
    ctx: Context, track_index: int, clip_index: int, destination_time: float
) -> str:
    """
    Copy a Session-view clip into the Arrangement timeline.

    Uses Live's track.duplicate_clip_to_arrangement() API (Live 11 / 12).
    The clip is placed at destination_time beats from the start of the
    arrangement on the same track it lives in.

    Typical workflow:
      1. create_clip / add_notes_to_clip to build a Session clip
      2. Call duplicate_to_arrangement once per bar/section you need
      3. Call switch_to_arrangement_view to confirm the result in Live

    Parameters:
    - track_index:       Index of the track that owns the Session clip
    - clip_index:        Index of the clip slot in that track (Session view)
    - destination_time:  Beat position in the arrangement to place the clip
                         (e.g. 0.0 = start, 8.0 = bar 3 in 4/4)
    """
    try:
        result = _send(
            "duplicate_session_clip_to_arrangement",
            {
                "track_index": track_index,
                "clip_index": clip_index,
                "destination_time": destination_time,
            },
        )
        clip_name = result.get("clip_name", "clip")
        track_name = result.get("track_name", f"track {track_index}")
        return (
            f"Duplicated '{clip_name}' from Session slot {clip_index} "
            f"on '{track_name}' to arrangement at beat {destination_time}"
        )
    except Exception as e:
        logger.error(f"Error duplicating clip to arrangement: {str(e)}")
        return f"Error duplicating clip to arrangement: {str(e)}"


# ── Mixer tools ───────────────────────────────────────────────────────────────


@mcp.tool()
def set_track_volume(ctx: Context, track_index: int, value: float) -> str:
    """
    Set a track's volume fader.

    Parameters:
    - track_index: The index of the track
    - value: Normalized volume 0.0-1.0 (0.85 ~= 0 dB, 1.0 = +6 dB)
    """
    try:
        result = _send("set_track_volume", {"track_index": track_index, "value": value})
        return f"Set track {track_index} volume to {result.get('volume', value):.3f}"
    except Exception as e:
        logger.error(f"Error setting track volume: {str(e)}")
        return f"Error setting track volume: {str(e)}"


@mcp.tool()
def set_track_pan(ctx: Context, track_index: int, pan: float) -> str:
    """
    Set a track's pan.

    Parameters:
    - track_index: The index of the track
    - pan: Pan position from -1.0 (hard left) to 1.0 (hard right); 0.0 = center
    """
    try:
        result = _send("set_track_pan", {"track_index": track_index, "pan": pan})
        return f"Set track {track_index} pan to {result.get('panning', pan):.3f}"
    except Exception as e:
        logger.error(f"Error setting track pan: {str(e)}")
        return f"Error setting track pan: {str(e)}"


@mcp.tool()
def set_track_send(ctx: Context, track_index: int, send_index: int, value: float) -> str:
    """
    Set a track's send level to a return track.

    Parameters:
    - track_index: The index of the track
    - send_index: The index of the send (0 = Send A, 1 = Send B, ...)
    - value: Normalized send amount 0.0-1.0
    """
    try:
        result = _send(
            "set_track_send",
            {"track_index": track_index, "send_index": send_index, "value": value},
        )
        return f"Set track {track_index} send {send_index} to {result.get('value', value):.3f}"
    except Exception as e:
        logger.error(f"Error setting track send: {str(e)}")
        return f"Error setting track send: {str(e)}"


@mcp.tool()
def set_track_mute(ctx: Context, track_index: int, mute: bool = True) -> str:
    """
    Mute or unmute a track.

    Parameters:
    - track_index: The index of the track
    - mute: True to mute, False to unmute
    """
    try:
        _send("set_track_mute", {"track_index": track_index, "mute": mute})
        return f"{'Muted' if mute else 'Unmuted'} track {track_index}"
    except Exception as e:
        logger.error(f"Error setting track mute: {str(e)}")
        return f"Error setting track mute: {str(e)}"


@mcp.tool()
def set_track_solo(ctx: Context, track_index: int, solo: bool = True) -> str:
    """
    Solo or unsolo a track.

    Parameters:
    - track_index: The index of the track
    - solo: True to solo, False to unsolo
    """
    try:
        _send("set_track_solo", {"track_index": track_index, "solo": solo})
        return f"{'Soloed' if solo else 'Unsoloed'} track {track_index}"
    except Exception as e:
        logger.error(f"Error setting track solo: {str(e)}")
        return f"Error setting track solo: {str(e)}"


@mcp.tool()
def set_track_arm(ctx: Context, track_index: int, arm: bool = True) -> str:
    """
    Arm or disarm a track for recording.

    Parameters:
    - track_index: The index of the track
    - arm: True to arm, False to disarm
    """
    try:
        _send("set_track_arm", {"track_index": track_index, "arm": arm})
        return f"{'Armed' if arm else 'Disarmed'} track {track_index}"
    except Exception as e:
        logger.error(f"Error setting track arm: {str(e)}")
        return f"Error setting track arm: {str(e)}"


@mcp.tool()
def set_track_color(ctx: Context, track_index: int, color: int) -> str:
    """
    Set a track's color.

    Parameters:
    - track_index: The index of the track
    - color: Color as a packed 0xRRGGBB integer (e.g. 0xFF0000 = red)
    """
    try:
        _send("set_track_color", {"track_index": track_index, "color": color})
        return f"Set track {track_index} color to #{color & 0xFFFFFF:06X}"
    except Exception as e:
        logger.error(f"Error setting track color: {str(e)}")
        return f"Error setting track color: {str(e)}"


# ── Device parameter tools ────────────────────────────────────────────────────


@mcp.tool()
def get_device_parameters(ctx: Context, track_index: int, device_index: int) -> str:
    """
    List all automatable parameters (knobs) of a device, with current/min/max values.

    Use this to discover parameter indices and names before calling
    set_device_parameter / set_device_parameter_by_name.

    Parameters:
    - track_index: The index of the track containing the device
    - device_index: The index of the device on that track (see get_track_info)
    """
    try:
        result = _send(
            "get_device_parameters", {"track_index": track_index, "device_index": device_index}
        )
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting device parameters: {str(e)}")
        return f"Error getting device parameters: {str(e)}"


@mcp.tool()
def set_device_parameter(
    ctx: Context, track_index: int, device_index: int, parameter_index: int, value: float
) -> str:
    """
    Set a device parameter (knob) by its index.

    Values must be within the parameter's own min..max range (see
    get_device_parameters). For on/off style params, parameter index 0 is
    usually the device on/off switch (0 or 1).

    Parameters:
    - track_index: The index of the track containing the device
    - device_index: The index of the device on that track
    - parameter_index: The index of the parameter (see get_device_parameters)
    - value: The new value, within the parameter's min..max range
    """
    try:
        result = _send(
            "set_device_parameter",
            {
                "track_index": track_index,
                "device_index": device_index,
                "parameter_index": parameter_index,
                "value": value,
            },
        )
        return (
            f"Set '{result.get('name', 'parameter')}' to {result.get('value', value)} "
            f"({result.get('display_value', '')})"
        )
    except Exception as e:
        logger.error(f"Error setting device parameter: {str(e)}")
        return f"Error setting device parameter: {str(e)}"


@mcp.tool()
def set_device_parameter_by_name(
    ctx: Context, track_index: int, device_index: int, parameter_name: str, value: float
) -> str:
    """
    Set a device parameter (knob) by its name (e.g. 'Filter Freq', 'Dry/Wet').

    Parameters:
    - track_index: The index of the track containing the device
    - device_index: The index of the device on that track
    - parameter_name: The exact parameter name (see get_device_parameters)
    - value: The new value, within the parameter's min..max range
    """
    try:
        result = _send(
            "set_device_parameter_by_name",
            {
                "track_index": track_index,
                "device_index": device_index,
                "parameter_name": parameter_name,
                "value": value,
            },
        )
        return (
            f"Set '{result.get('name', parameter_name)}' to {result.get('value', value)} "
            f"({result.get('display_value', '')})"
        )
    except Exception as e:
        logger.error(f"Error setting device parameter by name: {str(e)}")
        return f"Error setting device parameter by name: {str(e)}"


@mcp.tool()
def delete_device(ctx: Context, track_index: int, device_index: int) -> str:
    """
    Delete a device from a track.

    Parameters:
    - track_index: The index of the track containing the device
    - device_index: The index of the device to delete
    """
    try:
        result = _send("delete_device", {"track_index": track_index, "device_index": device_index})
        return f"Deleted device '{result.get('deleted_device', '')}' from track {track_index}"
    except Exception as e:
        logger.error(f"Error deleting device: {str(e)}")
        return f"Error deleting device: {str(e)}"


# ── Track management tools ─────────────────────────────────────────────────────


@mcp.tool()
def create_audio_track(ctx: Context, index: int = -1) -> str:
    """
    Create a new audio track.

    Parameters:
    - index: The index to insert the track at (-1 = end of list)
    """
    try:
        result = _send("create_audio_track", {"index": index})
        return f"Created audio track: {result.get('name', 'unknown')}"
    except Exception as e:
        logger.error(f"Error creating audio track: {str(e)}")
        return f"Error creating audio track: {str(e)}"


@mcp.tool()
def create_return_track(ctx: Context) -> str:
    """Create a new return track."""
    try:
        result = _send("create_return_track")
        return f"Created return track: {result.get('name', 'unknown')}"
    except Exception as e:
        logger.error(f"Error creating return track: {str(e)}")
        return f"Error creating return track: {str(e)}"


@mcp.tool()
def delete_track(ctx: Context, track_index: int) -> str:
    """
    Delete a track.

    Parameters:
    - track_index: The index of the track to delete
    """
    try:
        result = _send("delete_track", {"track_index": track_index})
        return f"Deleted track '{result.get('deleted_track', '')}'"
    except Exception as e:
        logger.error(f"Error deleting track: {str(e)}")
        return f"Error deleting track: {str(e)}"


@mcp.tool()
def duplicate_track(ctx: Context, track_index: int) -> str:
    """
    Duplicate a track (including its clips and devices).

    Parameters:
    - track_index: The index of the track to duplicate
    """
    try:
        result = _send("duplicate_track", {"track_index": track_index})
        return f"Duplicated track {track_index} -> '{result.get('name', '')}' at index {result.get('new_index')}"
    except Exception as e:
        logger.error(f"Error duplicating track: {str(e)}")
        return f"Error duplicating track: {str(e)}"


# ── Clip editing tools ─────────────────────────────────────────────────────────


@mcp.tool()
def get_clip_notes(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Read the MIDI notes in a clip (pitch, start_time, duration, velocity, mute).

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    """
    try:
        result = _send("get_clip_notes", {"track_index": track_index, "clip_index": clip_index})
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting clip notes: {str(e)}")
        return f"Error getting clip notes: {str(e)}"


@mcp.tool()
def remove_clip_notes(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Remove all MIDI notes from a clip (leaving the clip in place).

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    """
    try:
        _send("remove_clip_notes", {"track_index": track_index, "clip_index": clip_index})
        return f"Cleared notes in clip at track {track_index}, slot {clip_index}"
    except Exception as e:
        logger.error(f"Error removing clip notes: {str(e)}")
        return f"Error removing clip notes: {str(e)}"


@mcp.tool()
def set_clip_loop(
    ctx: Context,
    track_index: int,
    clip_index: int,
    loop_start: float = 0.0,
    loop_end: float = 4.0,
    looping: bool = True,
) -> str:
    """
    Set a clip's loop region and enable/disable looping.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - loop_start: Loop start in beats
    - loop_end: Loop end in beats
    - looping: Whether the clip loops
    """
    try:
        result = _send(
            "set_clip_loop",
            {
                "track_index": track_index,
                "clip_index": clip_index,
                "loop_start": loop_start,
                "loop_end": loop_end,
                "looping": looping,
            },
        )
        return (
            f"Clip loop: {result.get('loop_start')}..{result.get('loop_end')} beats, "
            f"looping={result.get('looping')}"
        )
    except Exception as e:
        logger.error(f"Error setting clip loop: {str(e)}")
        return f"Error setting clip loop: {str(e)}"


@mcp.tool()
def duplicate_clip(ctx: Context, track_index: int, clip_index: int, target_clip_index: int) -> str:
    """
    Duplicate a Session clip into another clip slot on the same track.

    Parameters:
    - track_index: The index of the track
    - clip_index: The source clip slot index
    - target_clip_index: The destination clip slot index (will be overwritten)
    """
    try:
        _send(
            "duplicate_clip",
            {
                "track_index": track_index,
                "clip_index": clip_index,
                "target_clip_index": target_clip_index,
            },
        )
        return f"Duplicated clip {clip_index} -> {target_clip_index} on track {track_index}"
    except Exception as e:
        logger.error(f"Error duplicating clip: {str(e)}")
        return f"Error duplicating clip: {str(e)}"


@mcp.tool()
def delete_clip(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Delete the clip in a clip slot.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    """
    try:
        _send("delete_clip", {"track_index": track_index, "clip_index": clip_index})
        return f"Deleted clip at track {track_index}, slot {clip_index}"
    except Exception as e:
        logger.error(f"Error deleting clip: {str(e)}")
        return f"Error deleting clip: {str(e)}"


@mcp.tool()
def quantize_clip(
    ctx: Context,
    track_index: int,
    clip_index: int,
    quantization: GridQuantization = GridQuantization.SIXTEENTH,
    amount: float = 1.0,
) -> str:
    """
    Quantize the notes in a clip to a grid.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - quantization: Grid to snap to — '1/16', '1/8', '1 bar', ... (no triplets;
      Live's note grid has none)
    - amount: Quantize strength 0.0-1.0 (1.0 = full snap)
    """
    try:
        _send(
            "quantize_clip",
            {
                "track_index": track_index,
                "clip_index": clip_index,
                "quantization": quantization.live_value,
                "amount": amount,
            },
        )
        return f"Quantized clip at track {track_index}, slot {clip_index} to {quantization}"
    except Exception as e:
        logger.error(f"Error quantizing clip: {str(e)}")
        return f"Error quantizing clip: {str(e)}"


@mcp.tool()
def set_clip_gain(ctx: Context, track_index: int, clip_index: int, gain: float) -> str:
    """
    Set an audio clip's gain.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - gain: Normalized gain 0.0-1.0
    """
    try:
        result = _send(
            "set_clip_gain",
            {"track_index": track_index, "clip_index": clip_index, "gain": gain},
        )
        return f"Set clip gain to {result.get('gain', gain):.3f}"
    except Exception as e:
        logger.error(f"Error setting clip gain: {str(e)}")
        return f"Error setting clip gain: {str(e)}"


# ── Scene tools ────────────────────────────────────────────────────────────────


@mcp.tool()
def get_scenes(ctx: Context) -> str:
    """List all scenes with their name, tempo, and whether they're empty."""
    try:
        result = _send("get_scenes")
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting scenes: {str(e)}")
        return f"Error getting scenes: {str(e)}"


@mcp.tool()
def create_scene(ctx: Context, index: int = -1) -> str:
    """
    Create a new scene.

    Parameters:
    - index: The index to insert the scene at (-1 = end of list)
    """
    try:
        result = _send("create_scene", {"index": index})
        return f"Created scene at index {result.get('index')}"
    except Exception as e:
        logger.error(f"Error creating scene: {str(e)}")
        return f"Error creating scene: {str(e)}"


@mcp.tool()
def delete_scene(ctx: Context, scene_index: int) -> str:
    """
    Delete a scene.

    Parameters:
    - scene_index: The index of the scene to delete
    """
    try:
        _send("delete_scene", {"scene_index": scene_index})
        return f"Deleted scene {scene_index}"
    except Exception as e:
        logger.error(f"Error deleting scene: {str(e)}")
        return f"Error deleting scene: {str(e)}"


@mcp.tool()
def fire_scene(ctx: Context, scene_index: int) -> str:
    """
    Launch a scene (fires every clip in that scene row).

    Parameters:
    - scene_index: The index of the scene to fire
    """
    try:
        _send("fire_scene", {"scene_index": scene_index})
        return f"Fired scene {scene_index}"
    except Exception as e:
        logger.error(f"Error firing scene: {str(e)}")
        return f"Error firing scene: {str(e)}"


@mcp.tool()
def set_scene_name(ctx: Context, scene_index: int, name: str) -> str:
    """
    Rename a scene.

    Parameters:
    - scene_index: The index of the scene
    - name: The new scene name
    """
    try:
        _send("set_scene_name", {"scene_index": scene_index, "name": name})
        return f"Renamed scene {scene_index} to '{name}'"
    except Exception as e:
        logger.error(f"Error setting scene name: {str(e)}")
        return f"Error setting scene name: {str(e)}"


@mcp.tool()
def set_scene_tempo(ctx: Context, scene_index: int, tempo: float) -> str:
    """
    Set a scene's tempo (enables per-scene tempo so firing it changes the BPM).

    Parameters:
    - scene_index: The index of the scene
    - tempo: The tempo in BPM to apply when the scene is fired
    """
    try:
        _send("set_scene_tempo", {"scene_index": scene_index, "tempo": tempo})
        return f"Set scene {scene_index} tempo to {tempo} BPM"
    except Exception as e:
        logger.error(f"Error setting scene tempo: {str(e)}")
        return f"Error setting scene tempo: {str(e)}"


# ── Transport / global tools ───────────────────────────────────────────────────


@mcp.tool()
def undo(ctx: Context) -> str:
    """Undo the last action in Live."""
    try:
        _send("undo")
        return "Undid last action"
    except Exception as e:
        logger.error(f"Error undoing: {str(e)}")
        return f"Error undoing: {str(e)}"


@mcp.tool()
def redo(ctx: Context) -> str:
    """Redo the last undone action in Live."""
    try:
        _send("redo")
        return "Redid last action"
    except Exception as e:
        logger.error(f"Error redoing: {str(e)}")
        return f"Error redoing: {str(e)}"


@mcp.tool()
def set_metronome(ctx: Context, on: bool = True) -> str:
    """
    Turn Live's metronome on or off.

    Parameters:
    - on: True to enable the metronome, False to disable
    """
    try:
        result = _send("set_metronome", {"on": on})
        return f"Metronome {'on' if result.get('metronome') else 'off'}"
    except Exception as e:
        logger.error(f"Error setting metronome: {str(e)}")
        return f"Error setting metronome: {str(e)}"


@mcp.tool()
def set_loop(
    ctx: Context, loop_start: float = 0.0, loop_length: float = 4.0, enabled: bool = True
) -> str:
    """
    Set the arrangement loop region and enable/disable loop playback.

    Parameters:
    - loop_start: Loop start in beats from the arrangement start
    - loop_length: Loop length in beats
    - enabled: Whether arrangement looping is on
    """
    try:
        result = _send(
            "set_loop",
            {"loop_start": loop_start, "loop_length": loop_length, "enabled": enabled},
        )
        return (
            f"Loop {result.get('loop_start')}..+{result.get('loop_length')} beats, "
            f"enabled={result.get('loop')}"
        )
    except Exception as e:
        logger.error(f"Error setting loop: {str(e)}")
        return f"Error setting loop: {str(e)}"


@mcp.tool()
def stop_all_clips(ctx: Context) -> str:
    """Stop all currently playing Session clips."""
    try:
        _send("stop_all_clips")
        return "Stopped all clips"
    except Exception as e:
        logger.error(f"Error stopping all clips: {str(e)}")
        return f"Error stopping all clips: {str(e)}"


@mcp.tool()
def capture_midi(ctx: Context) -> str:
    """Capture recently played MIDI into a clip (Live's Capture MIDI feature)."""
    try:
        _send("capture_midi")
        return "Captured MIDI"
    except Exception as e:
        logger.error(f"Error capturing MIDI: {str(e)}")
        return f"Error capturing MIDI: {str(e)}"


@mcp.tool()
def set_time_signature(ctx: Context, numerator: int = 4, denominator: int = 4) -> str:
    """
    Set the song's time signature.

    Parameters:
    - numerator: Beats per bar (e.g. 4, 3, 6)
    - denominator: Beat unit (e.g. 4 = quarter, 8 = eighth)
    """
    try:
        _send("set_time_signature", {"numerator": numerator, "denominator": denominator})
        return f"Set time signature to {numerator}/{denominator}"
    except Exception as e:
        logger.error(f"Error setting time signature: {str(e)}")
        return f"Error setting time signature: {str(e)}"


# ── Simpler / sample tools ─────────────────────────────────────────────────────


@mcp.tool()
def get_simpler_info(ctx: Context, track_index: int, device_index: int) -> str:
    """
    Get info about a Simpler device: sample path/length, playback mode, and slices.

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device on that track
    """
    try:
        result = _send(
            "get_simpler_info", {"track_index": track_index, "device_index": device_index}
        )
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting Simpler info: {str(e)}")
        return f"Error getting Simpler info: {str(e)}"


@mcp.tool()
def set_simpler_playback_mode(
    ctx: Context, track_index: int, device_index: int, mode: SimplerPlaybackMode
) -> str:
    """
    Set a Simpler's playback mode.

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device
    - mode: 'classic' (sustain/loop), 'one-shot' (play to end), or 'slicing'
    """
    try:
        _send(
            "set_simpler_playback_mode",
            {"track_index": track_index, "device_index": device_index, "mode": mode.live_value},
        )
        return f"Set Simpler playback mode to {mode}"
    except Exception as e:
        logger.error(f"Error setting Simpler playback mode: {str(e)}")
        return f"Error setting Simpler playback mode: {str(e)}"


@mcp.tool()
def slice_sample(
    ctx: Context,
    track_index: int,
    device_index: int,
    style: SlicingStyle = SlicingStyle.TRANSIENT,
    region_count: int | None = None,
    sensitivity: float | None = None,
) -> str:
    """
    Put a Simpler into Slicing mode and configure how its sample is sliced.

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device
    - style: 'transient' (at detected onsets), 'beat' (on the grid),
      'region' (equal divisions), or 'manual' (only slices you add)
    - region_count: Number of regions (for 'region' style)
    - sensitivity: Transient sensitivity 0.0-1.0 (for 'transient' style)
    """
    try:
        result = _send(
            "slice_sample",
            {
                "track_index": track_index,
                "device_index": device_index,
                "style": style.live_value,
                "region_count": region_count,
                "sensitivity": sensitivity,
            },
        )
        return f"Sliced sample into {result.get('slice_count', '?')} slices"
    except Exception as e:
        logger.error(f"Error slicing sample: {str(e)}")
        return f"Error slicing sample: {str(e)}"


@mcp.tool()
def add_slice(ctx: Context, track_index: int, device_index: int, slice_time: int) -> str:
    """
    Add a manual slice marker to a Simpler's sample.

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device
    - slice_time: Slice position in sample time (samples from the start)
    """
    try:
        result = _send(
            "add_slice",
            {"track_index": track_index, "device_index": device_index, "slice_time": slice_time},
        )
        return f"Added slice; now {result.get('slice_count', '?')} slices"
    except Exception as e:
        logger.error(f"Error adding slice: {str(e)}")
        return f"Error adding slice: {str(e)}"


@mcp.tool()
def remove_slice(ctx: Context, track_index: int, device_index: int, slice_time: int) -> str:
    """
    Remove a slice marker from a Simpler's sample.

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device
    - slice_time: The sample-time position of the slice to remove
    """
    try:
        result = _send(
            "remove_slice",
            {"track_index": track_index, "device_index": device_index, "slice_time": slice_time},
        )
        return f"Removed slice; now {result.get('slice_count', '?')} slices"
    except Exception as e:
        logger.error(f"Error removing slice: {str(e)}")
        return f"Error removing slice: {str(e)}"


@mcp.tool()
def clear_slices(ctx: Context, track_index: int, device_index: int) -> str:
    """
    Clear all slice markers from a Simpler's sample.

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device
    """
    try:
        _send("clear_slices", {"track_index": track_index, "device_index": device_index})
        return "Cleared all slices"
    except Exception as e:
        logger.error(f"Error clearing slices: {str(e)}")
        return f"Error clearing slices: {str(e)}"


@mcp.tool()
def set_sample_gain(ctx: Context, track_index: int, device_index: int, gain: float) -> str:
    """
    Set the gain of a Simpler's sample.

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device
    - gain: Normalized gain 0.0-1.0
    """
    try:
        result = _send(
            "set_sample_gain",
            {"track_index": track_index, "device_index": device_index, "gain": gain},
        )
        return f"Set sample gain to {result.get('gain', gain):.3f}"
    except Exception as e:
        logger.error(f"Error setting sample gain: {str(e)}")
        return f"Error setting sample gain: {str(e)}"


# ── Rack / drum-rack tools ─────────────────────────────────────────────────────


@mcp.tool()
def get_rack_chains(ctx: Context, track_index: int, device_index: int) -> str:
    """
    List the chains of an Instrument/Audio/Drum Rack (name, mute, solo, color).

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device on that track
    """
    try:
        result = _send(
            "get_rack_chains", {"track_index": track_index, "device_index": device_index}
        )
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting rack chains: {str(e)}")
        return f"Error getting rack chains: {str(e)}"


@mcp.tool()
def get_drum_pads(ctx: Context, track_index: int, device_index: int) -> str:
    """
    List the active pads of a Drum Rack (MIDI note, name, mute, solo).

    Parameters:
    - track_index: The index of the track containing the drum rack
    - device_index: The index of the drum rack device on that track
    """
    try:
        result = _send("get_drum_pads", {"track_index": track_index, "device_index": device_index})
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting drum pads: {str(e)}")
        return f"Error getting drum pads: {str(e)}"


@mcp.tool()
def set_chain_mute(
    ctx: Context, track_index: int, device_index: int, chain_index: int, mute: bool = True
) -> str:
    """
    Mute/unmute a chain within a rack.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - chain_index: The index of the chain (see get_rack_chains)
    - mute: True to mute, False to unmute
    """
    try:
        _send(
            "set_chain_mute",
            {
                "track_index": track_index,
                "device_index": device_index,
                "chain_index": chain_index,
                "mute": mute,
            },
        )
        return f"{'Muted' if mute else 'Unmuted'} chain {chain_index}"
    except Exception as e:
        logger.error(f"Error setting chain mute: {str(e)}")
        return f"Error setting chain mute: {str(e)}"


@mcp.tool()
def set_chain_solo(
    ctx: Context, track_index: int, device_index: int, chain_index: int, solo: bool = True
) -> str:
    """
    Solo/unsolo a chain within a rack.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - chain_index: The index of the chain (see get_rack_chains)
    - solo: True to solo, False to unsolo
    """
    try:
        _send(
            "set_chain_solo",
            {
                "track_index": track_index,
                "device_index": device_index,
                "chain_index": chain_index,
                "solo": solo,
            },
        )
        return f"{'Soloed' if solo else 'Unsoloed'} chain {chain_index}"
    except Exception as e:
        logger.error(f"Error setting chain solo: {str(e)}")
        return f"Error setting chain solo: {str(e)}"


@mcp.tool()
def set_chain_name(
    ctx: Context, track_index: int, device_index: int, chain_index: int, name: str
) -> str:
    """
    Rename a chain within a rack.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - chain_index: The index of the chain
    - name: The new chain name
    """
    try:
        _send(
            "set_chain_name",
            {
                "track_index": track_index,
                "device_index": device_index,
                "chain_index": chain_index,
                "name": name,
            },
        )
        return f"Renamed chain {chain_index} to '{name}'"
    except Exception as e:
        logger.error(f"Error setting chain name: {str(e)}")
        return f"Error setting chain name: {str(e)}"


@mcp.tool()
def set_chain_color(
    ctx: Context, track_index: int, device_index: int, chain_index: int, color: int
) -> str:
    """
    Set a chain's color.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - chain_index: The index of the chain
    - color: Color as a packed 0xRRGGBB integer
    """
    try:
        _send(
            "set_chain_color",
            {
                "track_index": track_index,
                "device_index": device_index,
                "chain_index": chain_index,
                "color": color,
            },
        )
        return f"Set chain {chain_index} color"
    except Exception as e:
        logger.error(f"Error setting chain color: {str(e)}")
        return f"Error setting chain color: {str(e)}"


@mcp.tool()
def set_chain_volume(
    ctx: Context, track_index: int, device_index: int, chain_index: int, value: float
) -> str:
    """
    Set a chain's volume (its internal mixer level).

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - chain_index: The index of the chain
    - value: Normalized volume 0.0-1.0
    """
    try:
        result = _send(
            "set_chain_volume",
            {
                "track_index": track_index,
                "device_index": device_index,
                "chain_index": chain_index,
                "value": value,
            },
        )
        return f"Set chain {chain_index} volume to {result.get('volume', value):.3f}"
    except Exception as e:
        logger.error(f"Error setting chain volume: {str(e)}")
        return f"Error setting chain volume: {str(e)}"


@mcp.tool()
def set_chain_pan(
    ctx: Context, track_index: int, device_index: int, chain_index: int, pan: float
) -> str:
    """
    Set a chain's pan.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - chain_index: The index of the chain
    - pan: Pan from -1.0 (left) to 1.0 (right)
    """
    try:
        result = _send(
            "set_chain_pan",
            {
                "track_index": track_index,
                "device_index": device_index,
                "chain_index": chain_index,
                "pan": pan,
            },
        )
        return f"Set chain {chain_index} pan to {result.get('panning', pan):.3f}"
    except Exception as e:
        logger.error(f"Error setting chain pan: {str(e)}")
        return f"Error setting chain pan: {str(e)}"


@mcp.tool()
def set_drum_pad_mute(
    ctx: Context, track_index: int, device_index: int, pad_note: int, mute: bool = True
) -> str:
    """
    Mute/unmute a Drum Rack pad by its MIDI note.

    Parameters:
    - track_index: The index of the track containing the drum rack
    - device_index: The index of the drum rack device
    - pad_note: The pad's MIDI note (e.g. 36 = C1, the classic kick pad)
    - mute: True to mute, False to unmute
    """
    try:
        result = _send(
            "set_drum_pad_mute",
            {
                "track_index": track_index,
                "device_index": device_index,
                "pad_note": pad_note,
                "mute": mute,
            },
        )
        return f"{'Muted' if mute else 'Unmuted'} pad '{result.get('name', pad_note)}'"
    except Exception as e:
        logger.error(f"Error setting drum pad mute: {str(e)}")
        return f"Error setting drum pad mute: {str(e)}"


@mcp.tool()
def set_drum_pad_solo(
    ctx: Context, track_index: int, device_index: int, pad_note: int, solo: bool = True
) -> str:
    """
    Solo/unsolo a Drum Rack pad by its MIDI note.

    Parameters:
    - track_index: The index of the track containing the drum rack
    - device_index: The index of the drum rack device
    - pad_note: The pad's MIDI note (e.g. 36 = C1)
    - solo: True to solo, False to unsolo
    """
    try:
        result = _send(
            "set_drum_pad_solo",
            {
                "track_index": track_index,
                "device_index": device_index,
                "pad_note": pad_note,
                "solo": solo,
            },
        )
        return f"{'Soloed' if solo else 'Unsoloed'} pad '{result.get('name', pad_note)}'"
    except Exception as e:
        logger.error(f"Error setting drum pad solo: {str(e)}")
        return f"Error setting drum pad solo: {str(e)}"


@mcp.tool()
def randomize_macros(ctx: Context, track_index: int, device_index: int) -> str:
    """
    Randomize the macro knobs of a rack (great for quick sound-design variations).

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    """
    try:
        _send("randomize_macros", {"track_index": track_index, "device_index": device_index})
        return f"Randomized macros of device {device_index} on track {track_index}"
    except Exception as e:
        logger.error(f"Error randomizing macros: {str(e)}")
        return f"Error randomizing macros: {str(e)}"


@mcp.tool()
def get_variations(ctx: Context, track_index: int, device_index: int) -> str:
    """
    Get a rack's macro-variation count and currently selected variation.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    """
    try:
        result = _send("get_variations", {"track_index": track_index, "device_index": device_index})
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting variations: {str(e)}")
        return f"Error getting variations: {str(e)}"


@mcp.tool()
def store_variation(ctx: Context, track_index: int, device_index: int) -> str:
    """
    Store the rack's current macro values as a new variation (snapshot).

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    """
    try:
        result = _send(
            "store_variation", {"track_index": track_index, "device_index": device_index}
        )
        return f"Stored variation; now {result.get('variation_count', '?')} variations"
    except Exception as e:
        logger.error(f"Error storing variation: {str(e)}")
        return f"Error storing variation: {str(e)}"


@mcp.tool()
def recall_variation(
    ctx: Context, track_index: int, device_index: int, variation_index: int
) -> str:
    """
    Recall a stored rack macro variation.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - variation_index: The variation to recall (see get_variations)
    """
    try:
        _send(
            "recall_variation",
            {
                "track_index": track_index,
                "device_index": device_index,
                "variation_index": variation_index,
            },
        )
        return f"Recalled variation {variation_index}"
    except Exception as e:
        logger.error(f"Error recalling variation: {str(e)}")
        return f"Error recalling variation: {str(e)}"


@mcp.tool()
def delete_variation(
    ctx: Context, track_index: int, device_index: int, variation_index: int
) -> str:
    """
    Delete a stored rack macro variation.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - variation_index: The variation to delete
    """
    try:
        _send(
            "delete_variation",
            {
                "track_index": track_index,
                "device_index": device_index,
                "variation_index": variation_index,
            },
        )
        return f"Deleted variation {variation_index}"
    except Exception as e:
        logger.error(f"Error deleting variation: {str(e)}")
        return f"Error deleting variation: {str(e)}"


# ── Browser sample-loading tools ───────────────────────────────────────────────


@mcp.tool()
def load_sample_to_device(
    ctx: Context, track_index: int, device_index: int, sample_uri: str
) -> str:
    """
    Load a sample from the browser into an existing device (e.g. into a Simpler),
    using Live's hotswap. Find sample URIs with get_browser_items_at_path (e.g.
    path 'samples/...').

    Parameters:
    - track_index: The index of the track containing the target device
    - device_index: The index of the device to load the sample into
    - sample_uri: The browser URI of the sample to load
    """
    try:
        result = _send(
            "load_sample_to_device",
            {"track_index": track_index, "device_index": device_index, "sample_uri": sample_uri},
        )
        return f"Loaded '{result.get('item_name', 'sample')}' into device {device_index}"
    except Exception as e:
        logger.error(f"Error loading sample to device: {str(e)}")
        return f"Error loading sample to device: {str(e)}"


@mcp.tool()
def preview_browser_item(ctx: Context, uri: str) -> str:
    """
    Audition (preview) a browser item, e.g. a sample, without loading it.

    Parameters:
    - uri: The browser URI of the item to preview
    """
    try:
        result = _send("preview_browser_item", {"uri": uri})
        return f"Previewing '{result.get('previewing', uri)}'"
    except Exception as e:
        logger.error(f"Error previewing browser item: {str(e)}")
        return f"Error previewing browser item: {str(e)}"


@mcp.tool()
def stop_preview(ctx: Context) -> str:
    """Stop the browser preview started by preview_browser_item."""
    try:
        _send("stop_preview")
        return "Stopped preview"
    except Exception as e:
        logger.error(f"Error stopping preview: {str(e)}")
        return f"Error stopping preview: {str(e)}"


# ── Selection / navigation tools ───────────────────────────────────────────────


@mcp.tool()
def select_track(ctx: Context, track_index: int) -> str:
    """
    Select a track in Live's UI (focuses it in Session/Arrangement).

    Parameters:
    - track_index: The index of the track to select
    """
    try:
        result = _send("select_track", {"track_index": track_index})
        return f"Selected track '{result.get('selected_track', track_index)}'"
    except Exception as e:
        logger.error(f"Error selecting track: {str(e)}")
        return f"Error selecting track: {str(e)}"


@mcp.tool()
def select_scene(ctx: Context, scene_index: int) -> str:
    """
    Select a scene in Live's UI.

    Parameters:
    - scene_index: The index of the scene to select
    """
    try:
        result = _send("select_scene", {"scene_index": scene_index})
        return f"Selected scene '{result.get('selected_scene', scene_index)}'"
    except Exception as e:
        logger.error(f"Error selecting scene: {str(e)}")
        return f"Error selecting scene: {str(e)}"


@mcp.tool()
def select_clip(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Select/highlight a clip slot and show its clip in the Detail view.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    """
    try:
        _send("select_clip", {"track_index": track_index, "clip_index": clip_index})
        return f"Selected clip at track {track_index}, slot {clip_index}"
    except Exception as e:
        logger.error(f"Error selecting clip: {str(e)}")
        return f"Error selecting clip: {str(e)}"


@mcp.tool()
def select_device(ctx: Context, track_index: int, device_index: int) -> str:
    """
    Select a device so it's focused in the Detail/Device view.

    Parameters:
    - track_index: The index of the track containing the device
    - device_index: The index of the device
    """
    try:
        result = _send("select_device", {"track_index": track_index, "device_index": device_index})
        return f"Selected device '{result.get('device_name', device_index)}'"
    except Exception as e:
        logger.error(f"Error selecting device: {str(e)}")
        return f"Error selecting device: {str(e)}"


@mcp.tool()
def show_view(ctx: Context, view_name: ViewName) -> str:
    """
    Show a Live view.

    Parameters:
    - view_name: The view to bring up
    """
    try:
        _send("show_view", {"view_name": view_name.value})
        return f"Showed view '{view_name}'"
    except Exception as e:
        logger.error(f"Error showing view: {str(e)}")
        return f"Error showing view: {str(e)}"


@mcp.tool()
def hide_view(ctx: Context, view_name: ViewName) -> str:
    """
    Hide a Live view.

    Parameters:
    - view_name: The view to hide. Session and Arranger cannot be hidden —
      one of them is always showing — so those are rejected up front.
    """
    try:
        if view_name not in HIDEABLE_VIEWS:
            return (
                f"Error: '{view_name}' cannot be hidden. Hideable views: "
                f"{', '.join(sorted(v.value for v in HIDEABLE_VIEWS))}"
            )
        _send("hide_view", {"view_name": view_name.value})
        return f"Hid view '{view_name}'"
    except Exception as e:
        logger.error(f"Error hiding view: {str(e)}")
        return f"Error hiding view: {str(e)}"


@mcp.tool()
def set_follow_song(ctx: Context, on: bool = True) -> str:
    """
    Enable/disable 'Follow' (the view scrolls to track the playhead).

    Parameters:
    - on: True to follow the playhead, False to stop following
    """
    try:
        result = _send("set_follow_song", {"on": on})
        return f"Follow {'on' if result.get('follow_song') else 'off'}"
    except Exception as e:
        logger.error(f"Error setting follow: {str(e)}")
        return f"Error setting follow: {str(e)}"


# ── Recording / performance tools ──────────────────────────────────────────────


@mcp.tool()
def set_session_record(ctx: Context, on: bool = True) -> str:
    """
    Enable/disable Session record (arms Session-view clip recording).

    Parameters:
    - on: True to enable, False to disable
    """
    try:
        result = _send("set_session_record", {"on": on})
        return f"Session record {'on' if result.get('session_record') else 'off'}"
    except Exception as e:
        logger.error(f"Error setting session record: {str(e)}")
        return f"Error setting session record: {str(e)}"


@mcp.tool()
def trigger_session_record(ctx: Context, record_length: float = 0.0) -> str:
    """
    Trigger Session recording on armed tracks.

    Parameters:
    - record_length: Fixed record length in beats; 0 = record until stopped
    """
    try:
        _send("trigger_session_record", {"record_length": record_length})
        return "Triggered session record"
    except Exception as e:
        logger.error(f"Error triggering session record: {str(e)}")
        return f"Error triggering session record: {str(e)}"


@mcp.tool()
def set_arrangement_overdub(ctx: Context, on: bool = True) -> str:
    """
    Enable/disable Arrangement overdub.

    Parameters:
    - on: True to enable, False to disable
    """
    try:
        result = _send("set_arrangement_overdub", {"on": on})
        return f"Arrangement overdub {'on' if result.get('arrangement_overdub') else 'off'}"
    except Exception as e:
        logger.error(f"Error setting arrangement overdub: {str(e)}")
        return f"Error setting arrangement overdub: {str(e)}"


@mcp.tool()
def set_overdub(ctx: Context, on: bool = True) -> str:
    """
    Enable/disable MIDI overdub (add to existing notes when recording).

    Parameters:
    - on: True to enable, False to disable
    """
    try:
        result = _send("set_overdub", {"on": on})
        return f"Overdub {'on' if result.get('overdub') else 'off'}"
    except Exception as e:
        logger.error(f"Error setting overdub: {str(e)}")
        return f"Error setting overdub: {str(e)}"


@mcp.tool()
def set_punch(ctx: Context, punch_in: bool = True, punch_out: bool = True) -> str:
    """
    Set Arrangement punch-in / punch-out recording around the loop region.

    Parameters:
    - punch_in: Enable punch-in
    - punch_out: Enable punch-out
    """
    try:
        _send("set_punch", {"punch_in": punch_in, "punch_out": punch_out})
        return f"Punch in={punch_in}, out={punch_out}"
    except Exception as e:
        logger.error(f"Error setting punch: {str(e)}")
        return f"Error setting punch: {str(e)}"


@mcp.tool()
def set_record_mode(ctx: Context, on: bool = True) -> str:
    """
    Set the global record-enable (transport record button).

    Parameters:
    - on: True to arm recording, False to disarm
    """
    try:
        result = _send("set_record_mode", {"on": on})
        return f"Record mode {'on' if result.get('record_mode') else 'off'}"
    except Exception as e:
        logger.error(f"Error setting record mode: {str(e)}")
        return f"Error setting record mode: {str(e)}"


@mcp.tool()
def re_enable_automation(ctx: Context) -> str:
    """Re-enable automation that was overridden by manual parameter changes."""
    try:
        _send("re_enable_automation")
        return "Re-enabled automation"
    except Exception as e:
        logger.error(f"Error re-enabling automation: {str(e)}")
        return f"Error re-enabling automation: {str(e)}"


@mcp.tool()
def set_session_automation_record(ctx: Context, on: bool = True) -> str:
    """
    Enable/disable recording automation into Session clips.

    Parameters:
    - on: True to enable, False to disable
    """
    try:
        result = _send("set_session_automation_record", {"on": on})
        state = "on" if result.get("session_automation_record") else "off"
        return f"Session automation record {state}"
    except Exception as e:
        logger.error(f"Error setting session automation record: {str(e)}")
        return f"Error setting session automation record: {str(e)}"


@mcp.tool()
def set_clip_trigger_quantization(ctx: Context, value: Quantization) -> str:
    """
    Set the global clip launch quantization — the grid clips wait for when fired.

    Parameters:
    - value: Grid to snap launches to, e.g. '1 bar', '1/4', '1/8T', or 'none'
    """
    try:
        _send("set_clip_trigger_quantization", {"value": value.live_value})
        return f"Set clip trigger quantization to {value}"
    except Exception as e:
        logger.error(f"Error setting clip trigger quantization: {str(e)}")
        return f"Error setting clip trigger quantization: {str(e)}"


@mcp.tool()
def set_midi_recording_quantization(ctx: Context, value: RecordingQuantization) -> str:
    """
    Set the global MIDI recording quantization — notes snap to this as recorded.

    Parameters:
    - value: Grid to record onto, e.g. '1/16', '1/8T', '1/16 + 1/16T', or 'none'
    """
    try:
        _send("set_midi_recording_quantization", {"value": value.live_value})
        return f"Set MIDI recording quantization to {value}"
    except Exception as e:
        logger.error(f"Error setting MIDI recording quantization: {str(e)}")
        return f"Error setting MIDI recording quantization: {str(e)}"


# ── Deep clip editing tools ────────────────────────────────────────────────────


@mcp.tool()
def create_arrangement_midi_clip(
    ctx: Context, track_index: int, start_time: float, length: float = 4.0
) -> str:
    """
    Create a MIDI clip directly in the Arrangement timeline.

    Parameters:
    - track_index: The index of the (MIDI) track
    - start_time: Start position in beats from the arrangement start
    - length: Clip length in beats
    """
    try:
        result = _send(
            "create_arrangement_midi_clip",
            {"track_index": track_index, "start_time": start_time, "length": length},
        )
        return f"Created arrangement MIDI clip '{result.get('name', '')}' at beat {start_time}"
    except Exception as e:
        logger.error(f"Error creating arrangement MIDI clip: {str(e)}")
        return f"Error creating arrangement MIDI clip: {str(e)}"


@mcp.tool()
def create_arrangement_audio_clip(
    ctx: Context, track_index: int, path: str, position: float
) -> str:
    """
    Place an audio file directly in the Arrangement timeline.

    Parameters:
    - track_index: The index of the (audio) track
    - path: Absolute path to an audio file
    - position: Start position in beats from the arrangement start
    """
    try:
        result = _send(
            "create_arrangement_audio_clip",
            {"track_index": track_index, "path": path, "position": position},
        )
        return f"Placed audio clip '{result.get('name', '')}' at beat {position}"
    except Exception as e:
        logger.error(f"Error creating arrangement audio clip: {str(e)}")
        return f"Error creating arrangement audio clip: {str(e)}"


@mcp.tool()
def add_notes_extended(
    ctx: Context, track_index: int, clip_index: int, notes: list[ExtendedNoteDict]
) -> str:
    """
    Add MIDI notes with per-note probability and humanization.

    Unlike add_notes_to_clip, each note may include probability (0.0-1.0),
    velocity_deviation, and release_velocity. Notes are added to the existing
    clip content (not replaced).

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - notes: List of notes with pitch, start_time, duration, velocity, and
      optional mute/probability/velocity_deviation/release_velocity
    """
    try:
        result = _send(
            "add_notes_extended",
            {"track_index": track_index, "clip_index": clip_index, "notes": notes},
        )
        return f"Added {result.get('note_count', len(notes))} notes (extended)"
    except Exception as e:
        logger.error(f"Error adding extended notes: {str(e)}")
        return f"Error adding extended notes: {str(e)}"


@mcp.tool()
def set_clip_pitch(
    ctx: Context, track_index: int, clip_index: int, coarse: int = 0, fine: float = 0.0
) -> str:
    """
    Transpose a clip (audio clip pitch, or MIDI clip transposition).

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - coarse: Semitones (e.g. -12 to +12)
    - fine: Cents fine-tune (-50.0 to 50.0)
    """
    try:
        _send(
            "set_clip_pitch",
            {"track_index": track_index, "clip_index": clip_index, "coarse": coarse, "fine": fine},
        )
        return f"Set clip pitch to {coarse:+d} st, {fine:+.0f} cents"
    except Exception as e:
        logger.error(f"Error setting clip pitch: {str(e)}")
        return f"Error setting clip pitch: {str(e)}"


@mcp.tool()
def set_clip_warping(ctx: Context, track_index: int, clip_index: int, warping: bool = True) -> str:
    """
    Enable/disable warping on an audio clip.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - warping: True to warp, False for un-warped playback
    """
    try:
        _send(
            "set_clip_warping",
            {"track_index": track_index, "clip_index": clip_index, "warping": warping},
        )
        return f"Set clip warping to {warping}"
    except Exception as e:
        logger.error(f"Error setting clip warping: {str(e)}")
        return f"Error setting clip warping: {str(e)}"


@mcp.tool()
def crop_clip(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Crop a clip to its loop/region (destructive on audio; trims MIDI).

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    """
    try:
        _send("crop_clip", {"track_index": track_index, "clip_index": clip_index})
        return f"Cropped clip at track {track_index}, slot {clip_index}"
    except Exception as e:
        logger.error(f"Error cropping clip: {str(e)}")
        return f"Error cropping clip: {str(e)}"


@mcp.tool()
def duplicate_clip_loop(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Double a clip's loop length, copying its content (Live's "Duplicate Loop").

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    """
    try:
        result = _send(
            "duplicate_clip_loop", {"track_index": track_index, "clip_index": clip_index}
        )
        return f"Duplicated loop; new length {result.get('length', '?')} beats"
    except Exception as e:
        logger.error(f"Error duplicating clip loop: {str(e)}")
        return f"Error duplicating clip loop: {str(e)}"


@mcp.tool()
def set_clip_color(ctx: Context, track_index: int, clip_index: int, color: int) -> str:
    """
    Set a clip's color.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - color: Color as a packed 0xRRGGBB integer
    """
    try:
        _send(
            "set_clip_color",
            {"track_index": track_index, "clip_index": clip_index, "color": color},
        )
        return f"Set clip color to #{color & 0xFFFFFF:06X}"
    except Exception as e:
        logger.error(f"Error setting clip color: {str(e)}")
        return f"Error setting clip color: {str(e)}"


@mcp.tool()
def set_clip_launch_quantization(
    ctx: Context,
    track_index: int,
    clip_index: int,
    value: ClipLaunchQuantization = ClipLaunchQuantization.GLOBAL,
) -> str:
    """
    Set one clip's launch quantization, overriding the global setting.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - value: Grid for this clip, or 'global' to follow the song setting.
      Note this scale is NOT interchangeable with set_clip_trigger_quantization's
      — use the names and the difference is handled for you.
    """
    try:
        _send(
            "set_clip_launch_quantization",
            {"track_index": track_index, "clip_index": clip_index, "value": value.live_value},
        )
        return f"Set clip launch quantization to {value}"
    except Exception as e:
        logger.error(f"Error setting clip launch quantization: {str(e)}")
        return f"Error setting clip launch quantization: {str(e)}"


@mcp.tool()
def set_clip_launch_mode(ctx: Context, track_index: int, clip_index: int, value: LaunchMode) -> str:
    """
    Set how a clip responds to being launched.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - value: 'trigger' (play on press), 'gate' (play while held),
      'toggle' (press to start/stop), or 'repeat' (retrigger while held)
    """
    try:
        _send(
            "set_clip_launch_mode",
            {"track_index": track_index, "clip_index": clip_index, "value": value.live_value},
        )
        return f"Set clip launch mode to {value}"
    except Exception as e:
        logger.error(f"Error setting clip launch mode: {str(e)}")
        return f"Error setting clip launch mode: {str(e)}"


@mcp.tool()
def set_clip_legato(ctx: Context, track_index: int, clip_index: int, on: bool = True) -> str:
    """
    Enable/disable legato launch for a clip.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - on: True to enable legato
    """
    try:
        _send(
            "set_clip_legato",
            {"track_index": track_index, "clip_index": clip_index, "on": on},
        )
        return f"Set clip legato to {on}"
    except Exception as e:
        logger.error(f"Error setting clip legato: {str(e)}")
        return f"Error setting clip legato: {str(e)}"


@mcp.tool()
def set_clip_envelope(
    ctx: Context,
    track_index: int,
    clip_index: int,
    device_index: int,
    parameter_index: int,
    points: list[EnvelopePoint],
) -> str:
    """
    Write a clip automation envelope for a device parameter (step breakpoints).

    Replaces any existing envelope for that parameter in the clip. Points are
    step segments: each point's value holds until the next point's time.

    Parameters:
    - track_index: The index of the track containing the clip and device
    - clip_index: The index of the clip slot
    - device_index: The index of the device on that track
    - parameter_index: The parameter to automate (see get_device_parameters)
    - points: List of {time (beats), value} breakpoints
    """
    try:
        result = _send(
            "set_clip_envelope",
            {
                "track_index": track_index,
                "clip_index": clip_index,
                "device_index": device_index,
                "parameter_index": parameter_index,
                "points": points,
            },
        )
        return f"Wrote {result.get('point_count', len(points))}-point envelope for '{result.get('parameter', '')}'"
    except Exception as e:
        logger.error(f"Error setting clip envelope: {str(e)}")
        return f"Error setting clip envelope: {str(e)}"


@mcp.tool()
def clear_clip_envelope(
    ctx: Context, track_index: int, clip_index: int, device_index: int, parameter_index: int
) -> str:
    """
    Clear a clip's automation envelope for a device parameter.

    Parameters:
    - track_index: The index of the track containing the clip and device
    - clip_index: The index of the clip slot
    - device_index: The index of the device
    - parameter_index: The parameter whose envelope to clear
    """
    try:
        _send(
            "clear_clip_envelope",
            {
                "track_index": track_index,
                "clip_index": clip_index,
                "device_index": device_index,
                "parameter_index": parameter_index,
            },
        )
        return "Cleared clip envelope"
    except Exception as e:
        logger.error(f"Error clearing clip envelope: {str(e)}")
        return f"Error clearing clip envelope: {str(e)}"


# ── Cue points / groove / scale / master & return tools ────────────────────────


@mcp.tool()
def get_cue_points(ctx: Context) -> str:
    """List the arrangement's cue points (locators) with their name and beat time."""
    try:
        result = _send("get_cue_points")
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting cue points: {str(e)}")
        return f"Error getting cue points: {str(e)}"


@mcp.tool()
def jump_to_next_cue(ctx: Context) -> str:
    """Move the playhead to the next cue point (locator)."""
    try:
        _send("jump_to_next_cue")
        return "Jumped to next cue point"
    except Exception as e:
        logger.error(f"Error jumping to next cue: {str(e)}")
        return f"Error jumping to next cue: {str(e)}"


@mcp.tool()
def jump_to_prev_cue(ctx: Context) -> str:
    """Move the playhead to the previous cue point (locator)."""
    try:
        _send("jump_to_prev_cue")
        return "Jumped to previous cue point"
    except Exception as e:
        logger.error(f"Error jumping to previous cue: {str(e)}")
        return f"Error jumping to previous cue: {str(e)}"


@mcp.tool()
def set_or_delete_cue(ctx: Context) -> str:
    """Add a cue point at the current playhead position, or delete the one there."""
    try:
        result = _send("set_or_delete_cue")
        return f"Toggled cue; now {result.get('cue_count', '?')} cue points"
    except Exception as e:
        logger.error(f"Error setting/deleting cue: {str(e)}")
        return f"Error setting/deleting cue: {str(e)}"


@mcp.tool()
def set_groove_amount(ctx: Context, amount: float) -> str:
    """
    Set the global groove amount (how strongly grooves affect timing/velocity).

    Parameters:
    - amount: Groove amount 0.0-1.0 (mapped to Live's 0-130% internally)
    """
    try:
        result = _send("set_groove_amount", {"amount": amount})
        return f"Set groove amount to {result.get('groove_amount', amount)}"
    except Exception as e:
        logger.error(f"Error setting groove amount: {str(e)}")
        return f"Error setting groove amount: {str(e)}"


@mcp.tool()
def set_swing_amount(ctx: Context, amount: float) -> str:
    """
    Set the global swing amount used when quantizing/recording.

    Parameters:
    - amount: Swing amount 0.0-1.0
    """
    try:
        result = _send("set_swing_amount", {"amount": amount})
        return f"Set swing amount to {result.get('swing_amount', amount)}"
    except Exception as e:
        logger.error(f"Error setting swing amount: {str(e)}")
        return f"Error setting swing amount: {str(e)}"


@mcp.tool()
def set_scale(
    ctx: Context,
    scale_name: str | None = None,
    root_note: int | None = None,
    scale_mode: bool | None = None,
) -> str:
    """
    Set the song's global key/scale (Live 12). Any omitted field is left unchanged.

    Parameters:
    - scale_name: Scale name, e.g. 'Major', 'Minor', 'Dorian', 'Phrygian'
    - root_note: Root pitch class 0-11 (0=C, 1=C#, ... 11=B)
    - scale_mode: True to enable scale highlighting/snap
    """
    try:
        result = _send(
            "set_scale",
            {"scale_name": scale_name, "root_note": root_note, "scale_mode": scale_mode},
        )
        return f"Scale: {result.get('scale_name')} root={result.get('root_note')} on={result.get('scale_mode')}"
    except Exception as e:
        logger.error(f"Error setting scale: {str(e)}")
        return f"Error setting scale: {str(e)}"


@mcp.tool()
def set_master_volume(ctx: Context, value: float) -> str:
    """
    Set the master track volume.

    Parameters:
    - value: Normalized volume 0.0-1.0 (0.85 ~= 0 dB)
    """
    try:
        result = _send("set_master_volume", {"value": value})
        return f"Set master volume to {result.get('volume', value):.3f}"
    except Exception as e:
        logger.error(f"Error setting master volume: {str(e)}")
        return f"Error setting master volume: {str(e)}"


@mcp.tool()
def set_master_pan(ctx: Context, pan: float) -> str:
    """
    Set the master track pan.

    Parameters:
    - pan: Pan from -1.0 (left) to 1.0 (right)
    """
    try:
        result = _send("set_master_pan", {"pan": pan})
        return f"Set master pan to {result.get('panning', pan):.3f}"
    except Exception as e:
        logger.error(f"Error setting master pan: {str(e)}")
        return f"Error setting master pan: {str(e)}"


@mcp.tool()
def set_return_volume(ctx: Context, return_index: int, value: float) -> str:
    """
    Set a return track's volume.

    Parameters:
    - return_index: The index of the return track (0 = Return A, ...)
    - value: Normalized volume 0.0-1.0
    """
    try:
        result = _send("set_return_volume", {"return_index": return_index, "value": value})
        return f"Set return {return_index} volume to {result.get('volume', value):.3f}"
    except Exception as e:
        logger.error(f"Error setting return volume: {str(e)}")
        return f"Error setting return volume: {str(e)}"


@mcp.tool()
def set_return_pan(ctx: Context, return_index: int, pan: float) -> str:
    """
    Set a return track's pan.

    Parameters:
    - return_index: The index of the return track (0 = Return A, ...)
    - pan: Pan from -1.0 (left) to 1.0 (right)
    """
    try:
        result = _send("set_return_pan", {"return_index": return_index, "pan": pan})
        return f"Set return {return_index} pan to {result.get('panning', pan):.3f}"
    except Exception as e:
        logger.error(f"Error setting return pan: {str(e)}")
        return f"Error setting return pan: {str(e)}"


# ── Track routing / grouping tools ─────────────────────────────────────────────


@mcp.tool()
def get_track_routing(ctx: Context, track_index: int) -> str:
    """
    Get a track's current input/output routing, the available options, and its
    monitoring state.

    Parameters:
    - track_index: The index of the track
    """
    try:
        result = _send("get_track_routing", {"track_index": track_index})
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting track routing: {str(e)}")
        return f"Error getting track routing: {str(e)}"


@mcp.tool()
def set_track_input_routing(ctx: Context, track_index: int, routing_name: str) -> str:
    """
    Set a track's input routing by its display name (see get_track_routing).

    Parameters:
    - track_index: The index of the track
    - routing_name: The exact input routing display name (e.g. 'Ext. In', 'Resampling')
    """
    try:
        result = _send(
            "set_track_input_routing", {"track_index": track_index, "routing_name": routing_name}
        )
        return f"Set track {track_index} input to '{result.get('input_routing', routing_name)}'"
    except Exception as e:
        logger.error(f"Error setting track input routing: {str(e)}")
        return f"Error setting track input routing: {str(e)}"


@mcp.tool()
def set_track_output_routing(ctx: Context, track_index: int, routing_name: str) -> str:
    """
    Set a track's output routing by its display name (see get_track_routing).

    Parameters:
    - track_index: The index of the track
    - routing_name: The exact output routing display name (e.g. 'Master', 'Send Only')
    """
    try:
        result = _send(
            "set_track_output_routing", {"track_index": track_index, "routing_name": routing_name}
        )
        return f"Set track {track_index} output to '{result.get('output_routing', routing_name)}'"
    except Exception as e:
        logger.error(f"Error setting track output routing: {str(e)}")
        return f"Error setting track output routing: {str(e)}"


@mcp.tool()
def set_track_monitoring(
    ctx: Context, track_index: int, state: MonitoringState = MonitoringState.AUTO
) -> str:
    """
    Set a track's input monitoring state.

    Parameters:
    - track_index: The index of the track
    - state: 'in' (always monitor input), 'auto' (monitor when armed),
      or 'off' (never monitor input)
    """
    try:
        _send("set_track_monitoring", {"track_index": track_index, "state": state.live_value})
        return f"Set track {track_index} monitoring to {state}"
    except Exception as e:
        logger.error(f"Error setting track monitoring: {str(e)}")
        return f"Error setting track monitoring: {str(e)}"


@mcp.tool()
def set_group_fold(ctx: Context, track_index: int, folded: bool = True) -> str:
    """
    Fold or unfold a group track.

    Parameters:
    - track_index: The index of the group track
    - folded: True to collapse the group, False to expand it
    """
    try:
        _send("set_group_fold", {"track_index": track_index, "folded": folded})
        return f"{'Folded' if folded else 'Unfolded'} group track {track_index}"
    except Exception as e:
        logger.error(f"Error setting group fold: {str(e)}")
        return f"Error setting group fold: {str(e)}"


# ── Capability discovery / observability tools ─────────────────────────────────


@mcp.tool()
def get_capabilities(ctx: Context) -> str:
    """
    Report the command set the *installed* Remote Script actually handles, plus
    its version. Use this to feature-detect before calling newer tools (if a
    command isn't listed, the installed Remote Script is older than this server —
    reinstall it with `just install-remote`).
    """
    try:
        result = _send("get_capabilities")
        expected = sorted(MODIFYING_COMMANDS)
        remote = set(result.get("commands", []))
        result["missing_expected"] = [c for c in expected if c not in remote]
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting capabilities: {str(e)}")
        return f"Error getting capabilities: {str(e)}"


@mcp.tool()
def get_meters(ctx: Context) -> str:
    """
    Get per-track and master output/input meter levels (peak, 0.0-1.0). A cheap
    loudness/balance/clip check while audio is playing (no render needed).
    """
    try:
        result = _send("get_meters")
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting meters: {str(e)}")
        return f"Error getting meters: {str(e)}"


@mcp.tool()
def get_transport_state(ctx: Context) -> str:
    """
    Get transport state: song position, tempo, signature, loop, record/session
    state, quantization, and each track's playing/fired slot index.
    """
    try:
        result = _send("get_transport_state")
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting transport state: {str(e)}")
        return f"Error getting transport state: {str(e)}"


@mcp.tool()
def get_scale(ctx: Context) -> str:
    """Get the song's global key/scale (Live 12): scale_name, root_note, scale_mode."""
    try:
        result = _send("get_scale")
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting scale: {str(e)}")
        return f"Error getting scale: {str(e)}"


@mcp.tool()
def get_selection(ctx: Context) -> str:
    """Get the currently selected track and scene (indices and track name)."""
    try:
        result = _send("get_selection")
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting selection: {str(e)}")
        return f"Error getting selection: {str(e)}"


@mcp.tool()
def search_browser(
    ctx: Context,
    query: str,
    category: BrowserCategory = BrowserCategory.ALL,
    limit: int = 50,
) -> str:
    """
    Search the browser for loadable items by name — returns only matches + URIs
    (avoids the huge dumps from listing a whole category).

    Parameters:
    - query: Case-insensitive substring to match against item names
    - category: Browser section to search ('all' searches every section)
    - limit: Maximum number of results
    """
    try:
        result = _send(
            "search_browser", {"query": query, "category": category.value, "limit": limit}
        )
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error searching browser: {str(e)}")
        return f"Error searching browser: {str(e)}"


# ── Simpler sample-range / warp tools ──────────────────────────────────────────


@mcp.tool()
def set_simpler_sample_range(
    ctx: Context, track_index: int, device_index: int, start: int, end: int
) -> str:
    """
    Set a Simpler's sample start/end markers (in sample frames) so playback uses
    only the good part of the sample — avoids leading silence in Classic mode.

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device
    - start: Start marker in sample frames
    - end: End marker in sample frames
    """
    try:
        result = _send(
            "set_simpler_sample_range",
            {"track_index": track_index, "device_index": device_index, "start": start, "end": end},
        )
        return f"Set sample range to {result.get('start_marker', start)}-{result.get('end_marker', end)}"
    except Exception as e:
        logger.error(f"Error setting simpler sample range: {str(e)}")
        return f"Error setting simpler sample range: {str(e)}"


@mcp.tool()
def set_simpler_warp(
    ctx: Context,
    track_index: int,
    device_index: int,
    warping: bool = True,
    warp_mode: WarpMode | None = None,
) -> str:
    """
    Enable/disable warping on a Simpler's sample (and optionally set warp mode).

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device
    - warping: True to warp, False for un-warped playback
    - warp_mode: Stretching algorithm — 'beats' for drums/rhythmic, 'tones' for
      monophonic pitched, 'texture' for pads, 'repitch' for tape-style pitch
      change, 'complex'/'complex pro' for full mixes. Omit to leave unchanged.
    """
    try:
        result = _send(
            "set_simpler_warp",
            {
                "track_index": track_index,
                "device_index": device_index,
                "warping": warping,
                "warp_mode": None if warp_mode is None else warp_mode.live_value,
            },
        )
        return f"Set Simpler warping to {result.get('warping', warping)}"
    except Exception as e:
        logger.error(f"Error setting simpler warp: {str(e)}")
        return f"Error setting simpler warp: {str(e)}"


# ── Selective note-editing tools ───────────────────────────────────────────────


@mcp.tool()
def remove_notes_range(
    ctx: Context,
    track_index: int,
    clip_index: int,
    from_pitch: int = 0,
    pitch_span: int = 128,
    from_time: float = 0.0,
    time_span: float | None = None,
) -> str:
    """
    Remove MIDI notes within a pitch and time range (not the whole clip).

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - from_pitch: Lowest MIDI pitch in the range (0-127)
    - pitch_span: Number of pitches from from_pitch (128 = all)
    - from_time: Start of the time range in beats
    - time_span: Length of the time range in beats (omit = to end of clip)
    """
    try:
        _send(
            "remove_notes_range",
            {
                "track_index": track_index,
                "clip_index": clip_index,
                "from_pitch": from_pitch,
                "pitch_span": pitch_span,
                "from_time": from_time,
                "time_span": time_span,
            },
        )
        return f"Removed notes in range on clip at track {track_index}, slot {clip_index}"
    except Exception as e:
        logger.error(f"Error removing notes range: {str(e)}")
        return f"Error removing notes range: {str(e)}"


@mcp.tool()
def transpose_clip_notes(
    ctx: Context,
    track_index: int,
    clip_index: int,
    semitones: int,
    from_pitch: int = 0,
    pitch_span: int = 128,
    from_time: float = 0.0,
    time_span: float | None = None,
) -> str:
    """
    Transpose MIDI notes in a clip by a number of semitones. Restrict to a pitch
    and time range to transpose only a subset (e.g. fix one wrong note).

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - semitones: Amount to transpose (negative = down)
    - from_pitch: Lowest MIDI pitch in the range to transpose (0-127)
    - pitch_span: Number of pitches from from_pitch (128 = all)
    - from_time: Start of the time range in beats
    - time_span: Length of the time range in beats (omit = to end of clip)
    """
    try:
        result = _send(
            "transpose_clip_notes",
            {
                "track_index": track_index,
                "clip_index": clip_index,
                "semitones": semitones,
                "from_pitch": from_pitch,
                "pitch_span": pitch_span,
                "from_time": from_time,
                "time_span": time_span,
            },
        )
        return f"Transposed {result.get('transposed', '?')} notes by {semitones:+d} semitones"
    except Exception as e:
        logger.error(f"Error transposing clip notes: {str(e)}")
        return f"Error transposing clip notes: {str(e)}"


# ── Audio capture + analysis (the "listening" loop) ────────────────────────────

# Kept as a module-level alias so existing imports/tests (test_analyze_audio)
# keep working after the implementation moved into the audio package.
_analyze_wav = audio.analyze_basic


@mcp.tool()
def analyze_audio(ctx: Context, path: str, rich: bool = True) -> str:
    """
    Measure a WAV file on disk. Runs in the MCP server (no Ableton needed);
    useful for checking a sample before loading it or a bounce after recording.

    Always returns the basic tier: peak/RMS (linear + dBFS), DC offset, duration,
    and leading/trailing silence. When rich=True and the optional 'audio' extra
    is installed (numpy/librosa), also returns spectral balance (centroid,
    rolloff, bandwidth, flatness), low/mid/high band energy, an estimated tempo,
    and onset density.

    Parameters:
    - path: Absolute path to a WAV file (8/16/24/32-bit PCM)
    - rich: Include spectral/rhythmic features when the audio extra is available
    """
    try:
        if not os.path.isabs(path):
            return f"Error: path must be absolute (got: {path})"
        if not os.path.exists(path):
            return f"Error: file not found: {path}"
        return json.dumps(audio.analyze(path, rich=rich), indent=2)
    except Exception as e:
        logger.error(f"Error analyzing audio: {str(e)}")
        return f"Error analyzing audio: {str(e)}"


@mcp.tool()
def compare_audio(
    ctx: Context,
    path_a: str,
    path_b: str,
    rich: bool = True,
    label_a: str = "A",
    label_b: str = "B",
) -> str:
    """
    A/B two WAV files and report what actually changed. Runs in the MCP server.

    This is the "correct" step of the production loop: measure, change something,
    measure again, and see the difference. All deltas are B minus A.

    Two standard uses:
    - Before/after: capture, make a mix move, capture again, compare. A = before.
    - Reference matching: A = a reference track you like, B = your own mix.

    Returns per-band level deltas, overall level/LUFS/crest deltas, stereo width,
    tempo/key differences, warning flags (new clipping, silence, mono collapse,
    phase problems), and a ranked plain-language `summary` of what to act on.

    Band deltas are reported BOTH raw (`delta_db`) and gain-matched
    (`relative_delta_db`). Use the gain-matched number to judge tonal balance:
    if B is simply 3 dB louder, every raw band delta reads +3 dB and tells you
    nothing about tone. `level.gain_match_db` is how much to move B to match A.

    Parameters:
    - path_a: Absolute path to the first/reference WAV
    - path_b: Absolute path to the second/current WAV
    - rich: Include spectral/stereo/tonal comparison (needs the 'audio' extra)
    - label_a: Name for A in the summary text (e.g. "before", "reference")
    - label_b: Name for B in the summary text (e.g. "after", "my mix")
    """
    try:
        for name, path in (("path_a", path_a), ("path_b", path_b)):
            if not os.path.isabs(path):
                return f"Error: {name} must be absolute (got: {path})"
            if not os.path.exists(path):
                return f"Error: file not found: {path}"
        result = audio.compare(path_a, path_b, rich=rich, label_a=label_a, label_b=label_b)
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error comparing audio: {str(e)}")
        return f"Error comparing audio: {str(e)}"


@mcp.tool()
def capture_and_analyze(
    ctx: Context,
    track_index: int,
    clip_index: int,
    duration_beats: float = 8.0,
    start_playback: bool = True,
    rich: bool = True,
    quantize_start: bool = True,
    start_quantum_bars: int = 1,
) -> str:
    """
    Close the loop: record Live's own output and analyze what it sounds like.

    Records the master bus via Resampling into an EMPTY session clip slot on the
    given audio track for exactly duration_beats, then reads the recorded WAV off
    disk and analyzes it — so the agent can "listen" to the current set and
    react. Make sure something is playing on the master and the slot is empty.

    The capture is phase-locked: Live quantizes the start and records the exact
    length itself, so repeated captures of the same loop are directly comparable
    — reliable for A/B-ing mix moves.

    IMPORTANT for A/B accuracy: the start quantum must be a multiple of your
    LOOP length, or a short capture can begin on different bars of the loop and
    give inconsistent (bimodal) results. Two safe options:
    - Capture several loop passes: duration_beats >= 32 (averages the phase out).
    - Or set start_quantum_bars to your loop length (e.g. 2 for a 2-bar loop).

    Requirements: an audio track that supports the "Resampling" input routing,
    and (for rich analysis) the 'audio' extra installed.

    Parameters:
    - track_index: Index of the audio track to record into
    - clip_index: Index of an EMPTY clip slot on that track to record into
    - duration_beats: Exact number of beats to record (Live-timed, not wall-clock)
    - start_playback: Start the transport before recording if not already playing
    - rich: Include spectral/rhythmic features when the audio extra is available
    - quantize_start: Align the recording start to the grid (recommended); set
      False to start as soon as possible
    - start_quantum_bars: Grid quantum for the start, in bars (snapped to the
      nearest of 1, 2, 4, 8). Set to your loop length for accurate short A/Bs.
    """
    try:
        source = audio.ResamplingSource(_send)
        path = source.capture(
            duration_beats=duration_beats,
            track_index=track_index,
            clip_index=clip_index,
            start_playback=start_playback,
            quantize_start=quantize_start,
            start_quantum_bars=start_quantum_bars,
        )
        # Trim analysis to exactly the requested window — a realtime capture runs
        # slightly long, and that variable tail otherwise adds noise between
        # otherwise-identical captures (a 6 dB fader move can hide under it).
        result = audio.analyze(str(path), rich=rich, max_seconds=source.last_duration_s)
        # Surface track-state restoration so a silent routing failure (e.g. an
        # "Ext. In" input that Live won't let us re-select) is visible to the
        # agent, which can then warn the user to fix the routing by hand.
        stop = source.last_stop or {}
        if stop.get("routing_restored") is False:
            intended = stop.get("input_routing_intended") or "its original value"
            result["warning"] = (
                f"Track {track_index} input routing was left on 'Resampling'; could "
                f"not restore it to '{intended}' (Live does not offer it as a "
                "selectable input). Restore it manually in Live if needed."
            )
            result["routing_restored"] = False
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error in capture_and_analyze: {str(e)}")
        return f"Error in capture_and_analyze: {str(e)}"


@mcp.tool()
def get_clip_file_path(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Get the on-disk sample path of an audio clip (e.g. a recorded/resampled clip).

    Returns the absolute WAV path plus is_audio_clip / is_recording / length.
    file_path is empty for MIDI clips, empty slots, or clips still recording.
    Useful for locating a recording to analyze, or inspecting any audio clip's
    source file.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot containing the clip
    """
    try:
        result = _send("get_clip_file_path", {"track_index": track_index, "clip_index": clip_index})
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting clip file path: {str(e)}")
        return f"Error getting clip file path: {str(e)}"


@mcp.tool()
def get_spectrogram(ctx: Context, path: str, mel: bool = True) -> Image:
    """
    Render a spectrogram of a WAV file as an image the model can view.

    Since Claude can't hear audio but can see images, this turns a recording
    into a picture of its frequency content over time (energy piling up in the
    low end, a sparse high end, rhythmic transients, etc.). Pair with a
    capture_and_analyze recording to visually inspect a mix.

    Requires the 'audio' extra (numpy/librosa/matplotlib).

    Parameters:
    - path: Absolute path to a WAV file
    - mel: Use a mel-frequency scale (True) or a log-frequency STFT (False)
    """
    png = audio.spectrogram_png(path, mel=mel)
    return Image(data=png, format="png")


# Main execution
def main() -> None:
    """Run the MCP server"""
    mcp.run()


if __name__ == "__main__":
    main()
