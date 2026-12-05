# pyright: strict
"""The socket server on Live's main thread.

Why not a socket thread: Live's Python threads only get the interpreter around
Live's own ticks (``update_display``, every 100 ms), so every blocking call a
socket thread makes (``recv`` waking, a log line, waiting for the main
thread's answer) costs about one tick. Measured on Live 12.4.16: a command
that never left the socket thread took 200 ms, one run on the main thread
400 ms, in steps of 100 ms.

Here the sockets are non-blocking and polled from the main thread by a
``Live.Base.Timer`` every few milliseconds (``update_display`` polls too, as a
backstop). A request is handled in the poll that reads it and its reply is
sent in the same poll, so a command costs one poll interval plus its own work.

The timer calls ``self._main_loop_tick`` by name each time, so the whole loop
is reloaded by ``reload_remote_script`` like any handler; only the surface's
``__init__`` (which calls ``start_server``) needs a Live restart to change.

Requests on one connection are answered in order; a client may send the next
before the previous reply arrives (pipelining). A handler that needs more
ticks (a :class:`Deferred`) holds its connection's later requests until it
finishes, and does not hold up other connections.
"""

from __future__ import annotations

import collections
import json
import math
import socket
import threading
import time
from collections.abc import Callable
from typing import Any

from ._protocol import DEFAULT_PORT, HOST, split_requests
from ._server import NO_UNDO_STEP, ServerMixin
from ._support import WAIT, Deferred, Params

Response = dict[str, Any]

# How often the timer polls the sockets, in milliseconds. Live's timer is
# coarser than asked: on Live 12.4.16 (macOS, M3 Max) asking for 1 ms gave 99
# polls a second, 5 ms 97, 10 ms 75. A reload applies a changed value.
POLL_MS = 5
# Bytes read per recv call.
_CHUNK = 65536


class _Client:
    """One connection: bytes read but not yet parsed, requests not yet run,
    and reply bytes not yet sent."""

    def __init__(self, sock: socket.socket) -> None:
        self.sock = sock
        self.inbox = b""
        self.outbox = bytearray()
        self.queue: collections.deque[dict[str, Any]] = collections.deque()
        self.busy = False  # a request of this client is still running
        self.closing = False  # close once the outbox is sent
        self.closed = False


class MainLoopState:
    """The main-loop server: its listening socket, clients and timer."""

    def __init__(self, listener: socket.socket, port: int, poll_ms: int) -> None:
        self.listener = listener
        self.port = port
        self.poll_ms = poll_ms
        self.clients: list[_Client] = []
        self.timer: Any = None
        self.timer_error: str | None = None
        self.polls = 0
        self.served = 0
        self.started = time.time()
        self.last_poll = 0.0


def _open_listener(host: str, port: int) -> socket.socket:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        listener.bind((host, port))
        listener.listen(8)
        listener.setblocking(False)
    except Exception:
        listener.close()
        raise
    return listener


class MainLoopMixin(ServerMixin):
    def start_server(self) -> None:
        """Serve the socket from Live's main thread (called by ``__init__``,
        so on Live's start). Falls back to the socket thread if that fails."""
        try:
            self._start_main_loop(HOST, DEFAULT_PORT)
            self.show_message(f"AbletonMCP: Listening for commands on port {DEFAULT_PORT}")
        except Exception as e:
            self.log_message("Main-loop server failed, using the socket thread: " + str(e))
            self._io = None
            ServerMixin.start_server(self)

    def _ensure_main_loop(self) -> dict[str, Any] | None:
        """Start the main-loop server if it isn't running (after a reload into
        a Live that started with an older script). The socket thread's server
        keeps port 9877 until Live restarts, so this one takes the next port.
        """
        state: MainLoopState | None = getattr(self, "_io", None)
        if state is None:
            thread: threading.Thread | None = getattr(self, "server_thread", None)
            port = DEFAULT_PORT + 1 if thread is not None and thread.is_alive() else DEFAULT_PORT
            try:
                self._start_main_loop(HOST, port)
            except Exception as e:
                self._io = None
                return {"error": f"Main-loop server not started on port {port}: {e}"}
        elif state.poll_ms != POLL_MS:
            # POLL_MS changed in the reloaded code: restart the timer with it.
            self._start_timer(state, POLL_MS)
        return self._main_loop_info()

    def stop_server(self) -> None:
        self._stop_main_loop()
        ServerMixin.stop_server(self)

    def _start_main_loop(self, host: str, port: int, poll_ms: int = POLL_MS) -> MainLoopState:
        """Listen on ``port`` and poll from Live's main thread."""
        state = MainLoopState(_open_listener(host, port), port, poll_ms)
        self._io = state
        self._start_timer(state, poll_ms)
        self.log_message(f"Main-loop server on port {port}, polling every {poll_ms} ms")
        return state

    def _start_timer(self, state: MainLoopState, poll_ms: int) -> None:
        if state.timer is not None:
            try:
                state.timer.stop()
            except Exception:
                pass
        state.poll_ms = poll_ms
        state.timer_error = None
        try:
            from Live.Base import Timer

            # The lambda looks the method up on every call, so a reload's
            # new _main_loop_tick takes over at the next poll.
            state.timer = Timer(lambda: self._main_loop_tick(), poll_ms, True)
            state.timer.start()
        except Exception as e:
            # update_display still polls, every 100 ms.
            state.timer = None
            state.timer_error = str(e)
            self.log_message("Main-loop timer unavailable, polling per tick: " + str(e))

    def _stop_main_loop(self) -> None:
        state: MainLoopState | None = getattr(self, "_io", None)
        if state is None:
            return
        self._io = None
        if state.timer is not None:
            try:
                state.timer.stop()
            except Exception:
                pass
        for client in state.clients:
            self._close_client(client)
        try:
            state.listener.close()
        except Exception:
            pass

    def update_display(self) -> None:
        """Live's 100 ms tick: also polls, in case the timer stopped."""
        parent: Callable[[], None] | None = getattr(super(), "update_display", None)
        if parent is not None:
            parent()
        state: MainLoopState | None = getattr(self, "_io", None)
        if state is not None and (state.timer is None or not _timer_running(state.timer)):
            self._main_loop_tick()

    def _main_loop_tick(self) -> None:
        """One poll: accept, read, run what arrived, send. Never raises: an
        error in a timer callback would stop the timer."""
        state: MainLoopState | None = getattr(self, "_io", None)
        if state is None:
            return
        try:
            state.polls += 1
            state.last_poll = time.time()
            self._accept_clients(state)
            for client in list(state.clients):
                self._read_client(client)
                self._pump_client(client)
            state.clients = [c for c in state.clients if not c.closed]
        except Exception as e:
            self.log_message("Main-loop poll failed: " + str(e))

    def _accept_clients(self, state: MainLoopState) -> None:
        while True:
            try:
                sock, address = state.listener.accept()
            except (BlockingIOError, InterruptedError):
                return
            sock.setblocking(False)
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
            state.clients.append(_Client(sock))
            self.log_message("Main-loop connection from " + str(address))

    def _read_client(self, client: _Client) -> None:
        if client.closed or client.closing:
            return
        received = b""
        while True:
            try:
                chunk = client.sock.recv(_CHUNK)
            except (BlockingIOError, InterruptedError):
                break
            except OSError:
                self._close_client(client)
                return
            if not chunk:
                # The client is gone; nothing it asked for can be answered.
                self._close_client(client)
                return
            received += chunk
        if not received:
            return
        client.inbox += received
        try:
            requests, client.inbox = split_requests(client.inbox)
        except Exception as e:
            # The stream can't be resynchronised: report once and close.
            client.queue.clear()
            self._send(client, {"status": "error", "message": str(e)})
            client.closing = True
            return
        client.queue.extend(requests)

    def _pump_client(self, client: _Client) -> None:
        """Run this client's queued requests in order, then send replies."""
        while not client.closed and not client.busy and client.queue:
            self._serve(client, client.queue.popleft())
        self._flush(client)

    def _serve(self, client: _Client, command: dict[str, Any]) -> None:
        stamps: dict[str, float] | None = (
            {"received": time.time()} if command.get("timing") else None
        )
        client.busy = True
        # A Deferred handler finishes on a later tick, outside any poll; then
        # finish must also carry on with the client's queue itself.
        in_poll = [True]

        def finish(response: Response) -> None:
            if stamps is not None:
                stamps["replied"] = time.time()
                response["timing"] = stamps
            client.busy = False
            state: MainLoopState | None = getattr(self, "_io", None)
            if state is not None:
                state.served += 1
            self._send(client, response)
            if not in_poll[0]:
                self._pump_client(client)

        try:
            self._run_request(command, finish, stamps)
        except Exception as e:
            if client.busy:
                finish({"status": "error", "message": str(e)})
        in_poll[0] = False

    def _run_request(
        self,
        command: dict[str, Any],
        finish: Callable[[Response], None],
        stamps: dict[str, float] | None,
    ) -> None:
        command_type: str = command.get("type", "")
        params: Params = command.get("params") or {}
        handler = self._get_command_handlers().get(command_type)
        if handler is None:
            finish({"status": "error", "message": "Unknown command: " + command_type})
            return
        func = handler.func
        if command_type == "get_events":
            func = self._get_events_without_blocking
        self._execute(
            func,
            params,
            finish,
            undo_step=handler.mutates and command_type not in NO_UNDO_STEP,
            stamps=stamps,
        )

    def _get_events_without_blocking(self, p: Params) -> Any:
        """get_events for the main thread: waiting must not block Live, so a
        wait for new events checks the journal again on each tick."""
        since, kinds, epoch = p.get("since"), p.get("kinds"), p.get("epoch")
        first = self._events.since(since, kinds, 0.0, epoch)
        timeout = float(p.get("timeout") or 0.0)
        if first["events"] or since is None or timeout <= 0:
            return first
        deadline = time.time() + min(timeout, 30.0)

        def step() -> Any:
            result = self._events.since(since, kinds, 0.0, epoch)
            if result["events"] or time.time() >= deadline:
                return result
            return WAIT

        # Ticks are 100 ms; leave room so the deadline, not the count, ends it.
        return Deferred(step, max_ticks=math.ceil(timeout / 0.05) + 10)

    @staticmethod
    def _encode(response: Response) -> bytes:
        return json.dumps(response).encode("utf-8")

    def _send(self, client: _Client, response: Response) -> None:
        if client.closed:
            return
        try:
            client.outbox += self._encode(response)
        except Exception as e:
            client.outbox += self._encode(
                {"status": "error", "message": f"Unserializable reply: {e}"}
            )
        self._flush(client)

    def _flush(self, client: _Client) -> None:
        while client.outbox and not client.closed:
            try:
                sent = client.sock.send(client.outbox)
            except (BlockingIOError, InterruptedError):
                return  # the next poll sends the rest
            except OSError:
                self._close_client(client)
                return
            del client.outbox[:sent]
        if client.closing and not client.outbox:
            self._close_client(client)

    @staticmethod
    def _close_client(client: _Client) -> None:
        client.closed = True
        try:
            client.sock.close()
        except Exception:
            pass

    def _main_loop_info(self) -> dict[str, Any] | None:
        state: MainLoopState | None = getattr(self, "_io", None)
        if state is None:
            return None
        return {
            "port": state.port,
            "poll_ms": state.poll_ms,
            "timer": state.timer is not None and _timer_running(state.timer),
            "timer_error": state.timer_error,
            "clients": len(state.clients),
            "polls": state.polls,
            "served": state.served,
            "uptime_s": round(time.time() - state.started, 1),
        }


def _timer_running(timer: Any) -> bool:
    try:
        return bool(timer.running)
    except Exception:
        return False
