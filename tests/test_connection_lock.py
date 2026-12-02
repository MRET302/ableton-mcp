"""Concurrent tool calls must not interleave on the shared Ableton socket.

MCP SDK 2 runs each sync tool on a worker thread, so calls can overlap.
"""

import threading
import time
from typing import Any

from MCP_Server import connection
from MCP_Server.commands import CommandName


class _SerialChecker:
    """A stand-in connection that counts overlapping sends."""

    def __init__(self) -> None:
        self.active = 0
        self.overlaps = 0
        self.calls = 0

    def send_command(self, command_type: CommandName, params: Any = None) -> dict[str, Any]:
        self.active += 1
        if self.active > 1:
            self.overlaps += 1
        time.sleep(0.005)
        self.calls += 1
        self.active -= 1
        return {}


def test_send_serializes_threads(monkeypatch):
    fake = _SerialChecker()
    monkeypatch.setattr(connection, "get_ableton_connection", lambda: fake)
    threads = [
        threading.Thread(target=connection.send, args=(CommandName.GET_SESSION_INFO,))
        for _ in range(8)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert fake.calls == 8
    assert fake.overlaps == 0
