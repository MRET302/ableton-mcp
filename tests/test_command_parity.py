"""Cross-process contract check.

The MCP server and the Ableton Remote Script live in different processes and
can't share code, so the command vocabulary is maintained by hand on both sides.
:class:`~MCP_Server.commands.CommandName` is the server's half; the Remote
Script's dispatch table is the other. This asserts they agree — turning drift
into a red test instead of a runtime "Unknown command".

This used to regex-scrape ``_send("...")`` out of ``server.py``, which silently
missed every command sent from anywhere else: the resample capture path in
``audio/sources.py`` sends ``record_resample``/``stop_resample`` and had no
coverage at all. Checking the enum instead covers the whole package, and a
separate test below makes sure no call site bypasses the enum with a raw string.
"""

import ast
import pathlib

import AbletonMCP_Remote_Script as remote
import MCP_Server
from MCP_Server.commands import MODIFYING_COMMANDS, CommandName


def _dispatch_table():
    inst = remote.AbletonMCP.__new__(remote.AbletonMCP)
    # Building the table only creates closures; it never touches Live.
    return inst._get_command_handlers()


def _package_files():
    root = pathlib.Path(MCP_Server.__file__).parent
    return sorted(root.rglob("*.py"))


def test_every_command_name_has_a_remote_handler():
    missing = {c.value for c in CommandName} - set(_dispatch_table())

    assert not missing, (
        f"Server can send commands the Remote Script can't handle: {sorted(missing)}"
    )


def test_every_remote_handler_is_reachable_from_the_server():
    """The reverse direction: a handler nothing can call is dead weight."""
    unreachable = set(_dispatch_table()) - {c.value for c in CommandName}

    assert not unreachable, (
        f"Remote Script handlers no server command reaches: {sorted(unreachable)}"
    )


def test_modifying_commands_match_the_remote_main_thread_flags():
    """The send-side timeout must agree with how the Remote Script dispatches.

    A command the Remote Script marshals onto Live's main thread does real work
    there; if the server doesn't know it is modifying, it applies the short
    read-only timeout and can give up while Live is still working.
    """
    main_thread = {name for name, cmd in _dispatch_table().items() if cmd.main_thread}
    ours = {c.value for c in MODIFYING_COMMANDS}

    assert ours - main_thread == set(), (
        f"Marked modifying but read-only in the Remote Script: {sorted(ours - main_thread)}"
    )
    assert main_thread - ours == set(), (
        f"Modifying in the Remote Script but not on the server (short timeout): "
        f"{sorted(main_thread - ours)}"
    )


def test_no_call_site_bypasses_the_enum_with_a_raw_string():
    """Keep the enum authoritative even if someone adds a call in a hurry.

    pyright would flag a raw string, but only if it is run; parsing the package
    makes it a test failure too.
    """
    offenders = []
    for path in _package_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if name not in ("_send", "send_command"):
                continue
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                offenders.append(f"{path.name}:{first.lineno} -> {first.value!r}")

    assert not offenders, "Use CommandName instead of a raw string: " + ", ".join(offenders)


def test_capture_path_commands_are_covered():
    """Explicit guard for the commands the old regex scan missed."""
    handlers = set(_dispatch_table())

    for command in (
        CommandName.RECORD_RESAMPLE,
        CommandName.STOP_RESAMPLE,
        CommandName.GET_CLIP_FILE_PATH,
    ):
        assert command.value in handlers
