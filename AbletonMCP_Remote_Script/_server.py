# pyright: strict
"""The socket server: accepting clients, reading requests, and running each
command on Live's main thread."""

from __future__ import annotations

import json
import queue
import socket
import threading
import time
import traceback
from collections.abc import Callable
from typing import Any

from ._base import SurfaceBase
from ._protocol import DEFAULT_PORT, HOST, may_be_complete, parse_request
from ._support import WAIT, Deferred, Params

# A command's reply: {"status": "success", "result": ...} or
# {"status": "error", "message": ...}.
Response = dict[str, Any]

# Commands that must not be wrapped in an undo step of their own.
_NO_UNDO_STEP = frozenset(["undo", "redo"])


class ServerMixin(SurfaceBase):
    def start_server(self) -> None:
        """Start the socket server in a separate thread"""
        try:
            self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.server.bind((HOST, DEFAULT_PORT))
            self.server.listen(5)  # Allow up to 5 pending connections

            self.running = True
            self.server_thread = threading.Thread(target=self._server_thread)
            self.server_thread.daemon = True
            self.server_thread.start()

            self.log_message("Server started on port " + str(DEFAULT_PORT))
        except Exception as e:
            self.log_message("Error starting server: " + str(e))
            self.show_message("AbletonMCP: Error starting server - " + str(e))

    def _server_thread(self) -> None:
        """Server thread implementation - handles client connections"""
        try:
            self.log_message("Server thread started")
            server = self.server
            if server is None:
                return
            # Set a timeout to allow regular checking of running flag
            server.settimeout(1.0)

            while self.running:
                try:
                    # Accept connections with timeout
                    client, address = server.accept()
                    self.log_message("Connection accepted from " + str(address))
                    self.show_message("AbletonMCP: Client connected")

                    # Handle client in a separate thread
                    client_thread = threading.Thread(target=self._handle_client, args=(client,))
                    client_thread.daemon = True
                    client_thread.start()

                    # Keep track of client threads
                    self.client_threads.append(client_thread)

                    # Clean up finished client threads
                    self.client_threads = [t for t in self.client_threads if t.is_alive()]

                except TimeoutError:
                    # No connection yet, just continue
                    continue
                except Exception as e:
                    if self.running:  # Only log if still running
                        self.log_message("Server accept error: " + str(e))
                    time.sleep(0.5)

            self.log_message("Server thread stopped")
        except Exception as e:
            self.log_message("Server thread error: " + str(e))

    def _handle_client(self, client: socket.socket) -> None:
        """Handle communication with a connected client"""
        self.log_message("Client handler started")
        client.settimeout(None)  # No timeout for client socket
        # Raw bytes: a multi-byte UTF-8 character can straddle two recv() calls,
        # so nothing is decoded until a whole JSON document has arrived.
        buffer = bytearray()

        try:
            while self.running:
                data = client.recv(8192)
                if not data:
                    self.log_message("Client disconnected")
                    break
                buffer += data
                if not may_be_complete(buffer, data):
                    continue

                try:
                    command = parse_request(buffer)
                except Exception as e:
                    # Oversized or malformed: the stream can't be resynchronised,
                    # so report once and drop the connection.
                    self.log_message("Rejecting request: " + str(e))
                    self._send_json(client, {"status": "error", "message": str(e)})
                    break
                if command is None:
                    continue  # incomplete, wait for more bytes
                buffer = bytearray()

                self.log_message("Received command: " + str(command.get("type", "unknown")))
                response = self._process_command(command)
                self._send_json(client, response)
        except Exception as e:
            self.log_message("Error in client handler: " + str(e))
        finally:
            try:
                client.close()
            except Exception:
                pass
            self.log_message("Client handler stopped")

    @staticmethod
    def _send_json(client: socket.socket, payload: Response) -> None:
        client.sendall(json.dumps(payload).encode("utf-8"))

    def _run_on_main_thread(
        self,
        func: Callable[[Params], Any],
        params: Params,
        timeout: float,
        undo_step: bool = False,
    ) -> Response:
        """Run ``func(params)`` on Live's main thread and return its response.

        Returns a response dict of the same shape as :meth:`_process_command`.

        With ``undo_step`` the work is wrapped in one Live undo step, so a
        command that makes several edits is undone by a single ``undo``.

        If ``timeout`` passes before Live gets to the task, the task is cancelled
        and will not run later; the caller can safely retry. If it passes while
        the task is already running, the outcome is unknown and the error says
        so, because a blind retry could apply the change twice.
        """
        response_queue: queue.Queue[Response] = queue.Queue(maxsize=1)
        lock = threading.Lock()
        state = {"phase": "pending"}  # pending -> running -> done, or cancelled

        def run_step(call: Callable[[], Any]) -> tuple[Any, Exception | None]:
            """One tick of work inside its own undo step. Returns (result, error)."""
            undo_open = False
            try:
                if undo_step:
                    self._song.begin_undo_step()
                    undo_open = True
                return call(), None
            except Exception as e:
                self.log_message("Error in main thread task: " + str(e))
                self.log_message(traceback.format_exc())
                return None, e
            finally:
                if undo_open:
                    try:
                        self._song.end_undo_step()
                    except Exception as e:
                        self.log_message("end_undo_step failed: " + str(e))

        def finish(response: Response) -> None:
            # Queue the response before marking done, so a waiter that sees
            # "done" can always collect it.
            response_queue.put(response)
            with lock:
                state["phase"] = "done"

        def close_deferred(deferred: Deferred, failed: bool) -> Exception | None:
            cleanup = deferred.cleanup
            if cleanup is None:
                return None
            _, error = run_step(lambda: cleanup(failed))
            return error

        def poll(deferred: Deferred, ticks: int) -> None:
            result, error = run_step(deferred.step)
            if error is None and result is WAIT:
                if ticks < deferred.max_ticks:
                    self.schedule_message(1, lambda: poll(deferred, ticks + 1))
                    return
                error = RuntimeError(
                    f"Live did not settle within {deferred.max_ticks} ticks; outcome unknown. Check the set before retrying."
                )
            cleanup_error = close_deferred(deferred, error is not None)
            if error is None and cleanup_error is not None:
                error = cleanup_error
            if error is not None:
                finish({"status": "error", "message": str(error)})
            else:
                finish({"status": "success", "result": result})

        def task() -> None:
            with lock:
                if state["phase"] == "cancelled":
                    self.log_message("Skipping a command that timed out before it started")
                    return
                state["phase"] = "running"
            result, error = run_step(lambda: func(params))
            if error is not None:
                finish({"status": "error", "message": str(error)})
            elif isinstance(result, Deferred):
                # Continue on the next tick; this one has to end for Live to
                # apply what the handler just set.
                self.schedule_message(1, lambda: poll(result, 1))
            else:
                finish({"status": "success", "result": result})

        try:
            self.schedule_message(0, task)
        except AssertionError:
            # If we're already on the main thread, execute directly
            task()

        try:
            return response_queue.get(timeout=timeout)
        except queue.Empty:
            pass
        with lock:
            phase = state["phase"]
            if phase == "pending":
                state["phase"] = "cancelled"
        if phase == "pending":
            return {
                "status": "error",
                "message": f"Timed out after {timeout:g}s before Live ran the command; it was "
                "cancelled and will not run, so it is safe to retry.",
            }
        if phase == "done":
            # Finished in the instant between the timeout and the check.
            return response_queue.get()
        return {
            "status": "error",
            "message": f"Timed out after {timeout:g}s while Live was still running the command; "
            "its outcome is unknown. Check the set's state before retrying.",
        }

    def _process_command(self, command: dict[str, Any]) -> Response:
        """Process a command from the client and return a response"""
        command_type: str = command.get("type", "")
        params: Params = command.get("params", {})

        handler = self._get_command_handlers().get(command_type)
        if handler is None:
            return {"status": "error", "message": "Unknown command: " + command_type}

        if not handler.main_thread:
            try:
                return {"status": "success", "result": handler.func(params)}
            except Exception as e:
                return {"status": "error", "message": str(e)}

        try:
            return self._run_on_main_thread(
                handler.func,
                params,
                handler.timeout,
                undo_step=handler.mutates and command_type not in _NO_UNDO_STEP,
            )
        except Exception as e:
            self.log_message("Error processing command: " + str(e))
            self.log_message(traceback.format_exc())
            return {"status": "error", "message": str(e)}
