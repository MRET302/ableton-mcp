"""Cross-process contract check.

The MCP server and the Ableton Remote Script live in different processes and
can't share code, so every command the server sends must have a matching handler
in the Remote Script's dispatch table. This test scans the server source for the
command strings it sends and asserts the Remote Script handles each one — turning
drift into a red test instead of a runtime "Unknown command".
"""

import pathlib
import re

import AbletonMCP_Remote_Script as remote
import MCP_Server.server as server


def _remote_handler_names():
    inst = remote.AbletonMCP.__new__(remote.AbletonMCP)
    # Building the table only creates closures; it never touches Live.
    return set(inst._get_command_handlers())


def test_every_server_command_has_a_remote_handler():
    source = pathlib.Path(server.__file__).read_text(encoding="utf-8")
    sent_commands = set(re.findall(r'_send\(\s*"([a-z_]+)"', source))
    # Sanity: we actually found the calls.
    assert "get_session_info" in sent_commands
    assert "set_device_parameter" in sent_commands

    missing = sent_commands - _remote_handler_names()
    assert not missing, f"Server sends commands the Remote Script can't handle: {sorted(missing)}"


def test_all_modifying_commands_are_handled():
    missing = server.MODIFYING_COMMANDS - _remote_handler_names()
    assert not missing, f"MODIFYING_COMMANDS missing from dispatch: {sorted(missing)}"
