# AbletonMCP/init.py
from __future__ import absolute_import, print_function, unicode_literals

import json
import math
import os
import re
import socket
import threading
import time
import traceback
from collections import namedtuple

from _Framework.ControlSurface import ControlSurface

# Change queue import for Python 2
try:
    import Queue as queue  # type: ignore[import-not-found]  # Python 2
except ImportError:
    import queue  # Python 3

# A single command handler: the callable that runs it (taking the params dict),
# whether it changes the Live set (and so gets its own undo step), how long to
# wait for it, and whether it runs on Live's main thread. Every command that
# touches the Live API must: the API is not safe to touch from the socket
# thread, even for reads. Only get_events, which reads the event journal and
# may wait for it, runs on the socket thread.
_Command = namedtuple("_Command", ["func", "mutates", "timeout", "main_thread"])

# Bumped whenever the command set changes. Exposed via get_capabilities so a
# client can detect when the installed Remote Script is older than the MCP
# server's tool list (reinstall the Remote Script after updating).
REMOTE_SCRIPT_VERSION = "2.13.2"

# Constants for socket communication
DEFAULT_PORT = 9877
# Loopback only by default: anyone who can reach this port can drive Live.
# Set ABLETON_MCP_HOST (e.g. "0.0.0.0") to expose it deliberately.
HOST = os.environ.get("ABLETON_MCP_HOST", "127.0.0.1")
# A single request larger than this is refused and the connection closed.
MAX_REQUEST_BYTES = 16 * 1024 * 1024
# Commands that must not be wrapped in an undo step of their own.
_NO_UNDO_STEP = frozenset(["undo", "redo"])
# Browser nodes search_browser may visit before giving up (it runs on the
# main thread). Narrow the query or category when this is hit.
_BROWSER_SEARCH_NODE_BUDGET = 20000


def _finite_number(value, name, minimum, maximum):
    """``value`` as a float within [minimum, maximum], or a clear error.

    Live clamps or rejects out-of-range values with errors that don't name the
    parameter, and NaN or infinity can be accepted silently, so check first.
    """
    if isinstance(value, bool):
        raise TypeError("%s must be a number, not a boolean" % name)
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError("%s must be a number, got %r" % (name, value))
    if math.isnan(number) or math.isinf(number):
        raise ValueError("%s must be finite" % name)
    if not minimum <= number <= maximum:
        raise ValueError("%s must be between %g and %g, got %g" % (name, minimum, maximum, number))
    return number


# Live's accepted ranges.
_TEMPO_RANGE = (20.0, 999.0)
_SIGNATURE_DENOMINATORS = (1, 2, 4, 8, 16)


class _Deferred(object):
    """A handler result that needs more of Live's ticks to finish.

    Some Live state only settles on a later tick: after ``current_song_time``
    is set, ``set_or_delete_cue`` still acts at the old playhead in the same
    tick. A handler that must wait returns ``_Deferred(step)``; the dispatcher
    calls ``step()`` once per tick until it returns something other than
    ``_WAIT``, which becomes the command's result. ``cleanup(failed)`` runs
    once at the end either way (``failed`` true on an error or on running out
    of ticks), to put back anything the handler changed along the way.
    """

    def __init__(self, step, cleanup=None, max_ticks=20):
        self.step = step
        self.cleanup = cleanup
        self.max_ticks = max_ticks


# Returned by a _Deferred step that is still waiting for Live.
_WAIT = object()

# Longest get_events may wait for a change, in seconds.
_MAX_EVENT_WAIT = 30.0

# Prefix for keys this script stores in the Live Set with set_data, so they
# can't collide with another script's.
_DATA_KEY_PREFIX = "ableton_mcp:"

# What the event journal follows. Song and view properties are listened to
# once; track properties (and the track list itself, "song.tracks") are
# rebound whenever the track list changes.
# current_song_time and the meters are left out: they change on every tick.
_SONG_EVENTS = (
    "is_playing",
    "tempo",
    "signature_numerator",
    "signature_denominator",
    "loop",
    "loop_start",
    "loop_length",
    "record_mode",
    "session_record",
    "arrangement_overdub",
    "metronome",
    "back_to_arranger",
    "root_note",
    "scale_name",
    "clip_trigger_quantization",
    "swing_amount",
    "groove_amount",
    "return_tracks",
    "scenes",
    "cue_points",
    "appointed_device",
)
_VIEW_EVENTS = ("selected_track", "selected_scene", "detail_clip", "selected_parameter")
_TRACK_EVENTS = (
    "name",
    "mute",
    "solo",
    "arm",
    "playing_slot_index",
    "fired_slot_index",
    "back_to_arranger",
    "devices",
    "arrangement_clips",
    "current_monitoring_state",
)
_MIXER_EVENTS = ("volume", "panning")


def _event_value(value):
    """A listener's new value as JSON: plain values as they are, Live objects
    by name, Live lists by length."""
    if value is None or isinstance(value, (bool, str, float)):
        return value
    if isinstance(value, int):
        return int(value)  # Live enums are int subclasses
    name = getattr(value, "name", None)
    if isinstance(name, str):
        return name
    try:
        return len(value)
    except TypeError:
        return str(value)


class _EventJournal(object):
    """Changes Live reported through listeners, for ``get_events``.

    Listener callbacks run on Live's main thread and only record here;
    ``get_events`` reads from a socket thread and may wait, so every access
    goes through one condition. A change to something already in the journal
    replaces the older entry: a fader drag is one event, not hundreds. The
    journal keeps the newest ``limit`` keys; a reader whose cursor is older
    than the oldest dropped entry is told it missed some.
    """

    def __init__(self, limit=512):
        self.epoch = "%x" % int(time.time() * 1000)
        self._limit = limit
        self._cond = threading.Condition()
        self._seq = 0
        self._dropped_through = 0
        self._latest = {}  # key -> event, in seq order (re-inserted on change)

    def record(self, key, event):
        with self._cond:
            self._seq += 1
            self._latest.pop(key, None)
            event = dict(event)
            event["key"] = key
            event["seq"] = self._seq
            event["time"] = time.time()
            self._latest[key] = event
            while len(self._latest) > self._limit:
                oldest = next(iter(self._latest))
                self._dropped_through = self._latest.pop(oldest)["seq"]
            self._cond.notify_all()

    def since(self, cursor=None, kinds=None, timeout=0.0, epoch=None):
        """Events after ``cursor``, waiting up to ``timeout`` seconds for one.

        A ``cursor`` of None starts watching: no events, just the current
        cursor. ``kinds`` keeps only events whose kind starts with one of
        the given prefixes ("song.", "track.mute"). A cursor from another
        ``epoch`` (the script restarted since) counts from the start, and
        ``reset`` says so.
        """
        reset = epoch is not None and epoch != self.epoch
        if reset and cursor is not None:
            cursor = 0
        timeout = max(0.0, min(float(timeout or 0.0), _MAX_EVENT_WAIT))
        prefixes = tuple(kinds) if kinds else None
        deadline = time.time() + timeout
        with self._cond:
            while True:
                if cursor is None:
                    events = []
                    break
                events = [
                    e
                    for e in self._latest.values()
                    if e["seq"] > cursor and (prefixes is None or e["kind"].startswith(prefixes))
                ]
                remaining = deadline - time.time()
                if events or remaining <= 0:
                    break
                self._cond.wait(remaining)
            return {
                "epoch": self.epoch,
                "cursor": self._seq,
                "events": events,
                "missed_some": cursor is not None and cursor < self._dropped_through,
                "reset": reset,
            }


def _parse_request(buffer):
    """Parse one request from the bytes received so far.

    Returns the command dict, or None when the buffer is a valid prefix of a
    request that is still arriving. Raises ValueError (TypeError for a JSON
    value that is not an object) when the bytes can never become a valid
    request, so the caller can drop the connection instead of waiting forever.
    """
    if len(buffer) > MAX_REQUEST_BYTES:
        raise ValueError("Request exceeds %d bytes" % MAX_REQUEST_BYTES)
    try:
        text = buffer.decode("utf-8")
    except UnicodeDecodeError as e:
        # Only a sequence cut off at the very end is "still arriving".
        if e.end == len(buffer) and e.reason == "unexpected end of data":
            return None
        raise ValueError("Request is not valid UTF-8")
    try:
        command = json.loads(text)
    except ValueError as e:
        msg = getattr(e, "msg", "")
        pos = getattr(e, "pos", 0)
        if (
            msg.startswith("Unterminated string")
            or pos >= len(text.rstrip())
            # A "\uXXXX" escape cut off by the end of a read.
            or (msg.startswith("Invalid \\uXXXX escape") and pos >= len(text) - 6)
        ):
            return None
        raise ValueError("Malformed request JSON: " + str(e))
    if not isinstance(command, dict):
        raise TypeError("Request must be a JSON object")
    return command


def _may_be_complete(buffer, chunk):
    """Whether parsing ``buffer`` (which ends with ``chunk``) is worth trying.

    Parsing on every chunk re-decodes and re-scans everything received so far,
    which is quadratic for a large request. A complete request is a JSON object
    and so ends in "}", so only a chunk ending that way can complete it. Bytes
    that cannot start an object, and an oversized buffer, are parsed at once so
    they are still rejected immediately.
    """
    if len(buffer) > MAX_REQUEST_BYTES or chunk.rstrip()[-1:] == b"}":
        return True
    return bytes(buffer[:64]).lstrip()[:1] not in (b"{", b"")


def _clean_doc(obj):
    """An API docstring without Boost.Python's ``C++ signature`` blocks.

    Those blocks repeat the Python signature in C++ terms and roughly double
    the size of the dump without adding anything a caller can use.
    """
    doc = getattr(obj, "__doc__", None)
    if not isinstance(doc, str):
        return ""
    kept = []
    skip = False
    for line in doc.splitlines():
        stripped = line.strip()
        if stripped.startswith("C++ signature"):
            skip = True
            continue
        if skip:
            # The signature block is indented and ends at the first blank line.
            if stripped:
                continue
            skip = False
        kept.append(line.rstrip())
    return "\n".join(kept).strip()


def _member_kind(value):
    """Classify a class attribute of Live's Boost.Python API."""
    if isinstance(value, type):
        return "class"
    if isinstance(value, property) or hasattr(value, "fget"):
        return "property"
    if callable(value):
        return "method"
    return "constant"


def _enum_values(cls):
    """``{name: int}`` for a Boost.Python enum class, else None."""
    names = getattr(cls, "names", None)
    if not isinstance(names, dict) or not issubclass(cls, int):
        return None
    return {str(name): int(member) for name, member in names.items()}


def _introspect_class(cls, qualname, out, seen):
    """Record ``cls`` and the classes nested in it (``Song.View``) into ``out``."""
    if id(cls) in seen:
        return
    seen.add(id(cls))
    entry = {
        "module": getattr(cls, "__module__", ""),
        "bases": [b.__name__ for b in cls.__bases__ if b.__name__ not in ("object", "instance")],
        "doc": _clean_doc(cls),
    }
    values = _enum_values(cls)
    if values is not None:
        entry["enum"] = values
        out[qualname] = entry
        return
    members = {}
    nested = []
    own = getattr(cls, "__dict__", {})
    for name in sorted(dir(cls)):
        if name.startswith("_"):
            continue
        try:
            value = getattr(cls, name)
        except Exception as e:
            members[name] = {"kind": "error", "error": str(e)}
            continue
        kind = _member_kind(value)
        if kind == "class":
            nested.append((name, value))
            continue
        member = {"kind": kind, "own": name in own, "doc": _clean_doc(value)}
        if kind == "property":
            member["settable"] = getattr(value, "fset", None) is not None
        members[name] = member
    entry["members"] = members
    out[qualname] = entry
    for name, value in nested:
        _introspect_class(value, qualname + "." + name, out, seen)


def _introspect_live_api(live_module):
    """Every class, member, enum and module function ``live_module`` exposes.

    Walks the module by reflection only: it reads class attributes and their
    docstrings and never touches the Song or any instance, so it cannot change
    the set. The result is what this Live build really provides, which the
    published docs and stubs only approximate.
    """
    classes = {}
    functions = {}
    errors = {}
    seen = set()
    for mod_name in sorted(dir(live_module)):
        if mod_name.startswith("_"):
            continue
        module = getattr(live_module, mod_name)
        if isinstance(module, type):
            _introspect_class(module, mod_name, classes, seen)
            continue
        if not hasattr(module, "__dict__") or callable(module):
            continue
        for name in sorted(dir(module)):
            if name.startswith("_"):
                continue
            try:
                value = getattr(module, name)
            except Exception as e:
                errors[mod_name + "." + name] = str(e)
                continue
            if isinstance(value, type):
                # Live.Song.Song is "Song"; Live.Song.Quantization is
                # "Song.Quantization". A class re-exported from another module
                # is recorded once, under the first module walked.
                qualname = name if name == mod_name else mod_name + "." + name
                _introspect_class(value, qualname, classes, seen)
            elif callable(value):
                functions[mod_name + "." + name] = _clean_doc(value)
    return {"classes": classes, "functions": functions, "errors": errors}


_LOM_PATH_STEP = re.compile(r"^([A-Za-z][A-Za-z0-9_]*)(?:\[(-?\d+)\])?$")


def _resolve_lom_path(roots, path):
    """Follow a dotted path such as ``song.tracks[0].view.selected_device``.

    ``roots`` maps the allowed first steps (``song``, ``application``) to
    objects. A step is a public attribute name, optionally indexed; names
    starting with an underscore are refused, so a path can reach Live objects
    and their values but not Python internals (``__class__``, ``__globals__``).
    Returns ``(parent, last_name, value)``.
    """
    steps = path.split(".")
    if not steps or steps[0] not in roots:
        raise ValueError("A path starts with one of: %s" % ", ".join(sorted(roots)))
    parent, name, obj = None, steps[0], roots[steps[0]]
    for step in steps[1:]:
        match = _LOM_PATH_STEP.match(step)
        if match is None:
            raise ValueError("Bad path step %r (public names only, e.g. tracks[0])" % step)
        name, index = match.group(1), match.group(2)
        parent, obj = obj, getattr(obj, name)
        if index is not None:
            parent, obj = obj, list(obj)[int(index)]
    return parent, name, obj


def _lom_value(value, depth=0):
    """A JSON-safe rendering of what a Live API call returned."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple)) or type(value).__name__.endswith("Vector"):
        items = list(value)
        if depth >= 1:
            return {"type": "list", "length": len(items)}
        rendered = [_lom_value(v, depth + 1) for v in items[:64]]
        if len(items) > 64:
            rendered.append({"truncated": len(items) - 64})
        return rendered
    if isinstance(value, dict):
        return {str(k): _lom_value(v, depth + 1) for k, v in list(value.items())[:64]}
    out = {}
    out["type"] = type(value).__name__
    # A Live object (it has a parent in the object model) is summarised by
    # name; a small value type (WarpMarker, EnvelopeEvent, MidiNote) by all of
    # its simple fields, which is what a probe wants to see.
    is_lom_object = hasattr(value, "canonical_parent")
    names = ("name", "class_name", "value") if is_lom_object else dir(value)
    for attr in names:
        if attr.startswith("_"):
            continue
        try:
            got = getattr(value, attr)
        except Exception:
            got = None  # some fields only read in some states; leave them out
        if isinstance(got, (bool, int, float, str)):
            out[attr] = got
    if len(out) == 1:
        out["repr"] = str(value)[:200]
    return out


def create_instance(c_instance):
    """Create and return the AbletonMCP script instance"""
    return AbletonMCP(c_instance)


class AbletonMCP(ControlSurface):
    """AbletonMCP Remote Script for Ableton Live"""

    def __init__(self, c_instance):
        """Initialize the control surface"""
        ControlSurface.__init__(self, c_instance)
        self.log_message("AbletonMCP Remote Script initializing...")

        # Socket server for communication
        self.server = None
        self.client_threads = []
        self.server_thread = None
        self.running = False
        # Objects that lom_invoke probes stored with store_as, by name.
        self._lom_vars = {}

        # Cache the song reference for easier access
        self._song = self.song()

        # Changes Live reports through listeners, read by get_events.
        self._events = _EventJournal()
        self._song_listeners = []
        self._track_listeners = []
        self._track_rebind_pending = False
        try:
            self._start_event_listeners()
        except Exception as e:
            self.log_message("Event listeners not started: " + str(e))

        # Start the socket server
        self.start_server()

        self.log_message("AbletonMCP initialized")

        # Show a message in Ableton
        self.show_message("AbletonMCP: Listening for commands on port " + str(DEFAULT_PORT))

    def disconnect(self):
        """Called when Ableton closes or the control surface is removed"""
        self.log_message("AbletonMCP disconnecting...")
        self.running = False
        self._remove_listeners(self._track_listeners)
        self._remove_listeners(self._song_listeners)

        # Stop the server
        if self.server:
            try:
                self.server.close()
            except:
                pass

        # Wait for the server thread to exit
        if self.server_thread and self.server_thread.is_alive():
            self.server_thread.join(1.0)

        # Clean up any client threads
        for client_thread in self.client_threads[:]:
            if client_thread.is_alive():
                # We don't join them as they might be stuck
                self.log_message("Client thread still alive during disconnect")

        ControlSurface.disconnect(self)
        self.log_message("AbletonMCP disconnected")

    def start_server(self):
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

    def _server_thread(self):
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

                except socket.timeout:
                    # No connection yet, just continue
                    continue
                except Exception as e:
                    if self.running:  # Only log if still running
                        self.log_message("Server accept error: " + str(e))
                    time.sleep(0.5)

            self.log_message("Server thread stopped")
        except Exception as e:
            self.log_message("Server thread error: " + str(e))

    def _handle_client(self, client):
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
                if not _may_be_complete(buffer, data):
                    continue

                try:
                    command = _parse_request(buffer)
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
            except:
                pass
            self.log_message("Client handler stopped")

    def _get_command_handlers(self):
        """Return the command dispatch table, building it once and caching it.

        Each entry maps a command name to a :class:`_Command` describing how to
        run it. Every handler runs on Live's main thread; ``mutates`` handlers
        change the set and each get one undo step. Each handler takes the
        request's ``params`` dict.
        """
        handlers = getattr(self, "_command_handlers", None)
        if handlers is not None:
            return handlers

        def cmd(func, mutates=False, timeout=10.0, main_thread=True):
            return _Command(func, mutates, timeout, main_thread)

        handlers = {
            # ── Read-only queries ─────────────────────────────────────────────
            "get_session_info": cmd(lambda p: self._get_session_info()),
            "get_track_info": cmd(lambda p: self._get_track_info(p.get("track_index", 0))),
            "get_browser_item": cmd(lambda p: self._get_browser_item(p.get("uri"), p.get("path"))),
            "get_browser_tree": cmd(lambda p: self.get_browser_tree(p.get("category_type", "all"))),
            "get_browser_items_at_path": cmd(
                lambda p: self.get_browser_items_at_path(p.get("path", ""), p.get("limit"))
            ),
            "get_arrangement_clips": cmd(
                lambda p: self._get_arrangement_clips(p.get("track_index", 0))
            ),
            "set_arrangement_clip_name": cmd(
                lambda p: self._set_arrangement_clip_name(
                    p.get("track_index", 0), p.get("clip_index", 0), p.get("name", "")
                ),
                mutates=True,
            ),
            # ── State-modifying commands (scheduled on Live's main thread) ────
            "create_midi_track": cmd(
                lambda p: self._create_midi_track(p.get("index", -1)), mutates=True
            ),
            "set_track_name": cmd(
                lambda p: self._set_track_name(p.get("track_index", 0), p.get("name", "")),
                mutates=True,
            ),
            "create_clip": cmd(
                lambda p: self._create_clip(
                    p.get("track_index", 0), p.get("clip_index", 0), p.get("length", 4.0)
                ),
                mutates=True,
            ),
            "create_audio_clip": cmd(
                lambda p: self._create_audio_clip(
                    p.get("track_index", 0), p.get("clip_index", 0), p.get("path", "")
                ),
                mutates=True,
                # Decoding/importing an audio file on the main thread can take
                # much longer than the default budget on large files.
                timeout=60.0,
            ),
            "add_notes_to_clip": cmd(
                lambda p: self._add_notes_to_clip(
                    p.get("track_index", 0), p.get("clip_index", 0), p.get("notes", [])
                ),
                mutates=True,
            ),
            "set_clip_name": cmd(
                lambda p: self._set_clip_name(
                    p.get("track_index", 0), p.get("clip_index", 0), p.get("name", "")
                ),
                mutates=True,
            ),
            "set_tempo": cmd(lambda p: self._set_tempo(p.get("tempo", 120.0)), mutates=True),
            "fire_clip": cmd(
                lambda p: self._fire_clip(p.get("track_index", 0), p.get("clip_index", 0)),
                mutates=True,
            ),
            "stop_clip": cmd(
                lambda p: self._stop_clip(p.get("track_index", 0), p.get("clip_index", 0)),
                mutates=True,
            ),
            "start_playback": cmd(
                lambda p: self._start_playback(
                    p.get("position"), p.get("from_start_marker", False)
                ),
                mutates=True,
            ),
            "stop_playback": cmd(lambda p: self._stop_playback(), mutates=True),
            "load_browser_item": cmd(
                lambda p: self._load_browser_item(
                    p.get("track_index", 0),
                    p.get("item_uri", ""),
                    track_type=p.get("track_type", "track"),
                ),
                mutates=True,
            ),
            "switch_to_arrangement_view": cmd(
                lambda p: self._switch_to_arrangement_view(), mutates=True
            ),
            "set_current_song_time": cmd(
                lambda p: self._set_current_song_time(p.get("time", 0.0)), mutates=True
            ),
            "duplicate_session_clip_to_arrangement": cmd(
                lambda p: self._duplicate_session_clip_to_arrangement(
                    p.get("track_index", 0),
                    p.get("clip_index", 0),
                    p.get("destination_time", 0.0),
                ),
                mutates=True,
            ),
            # ── Mixer ─────────────────────────────────────────────────────────
            "set_track_volume": cmd(
                lambda p: self._set_track_volume(p.get("track_index", 0), p.get("value", 0.85)),
                mutates=True,
            ),
            "set_track_pan": cmd(
                lambda p: self._set_track_pan(p.get("track_index", 0), p.get("pan", 0.0)),
                mutates=True,
            ),
            "set_track_send": cmd(
                lambda p: self._set_track_send(
                    p.get("track_index", 0), p.get("send_index", 0), p.get("value", 0.0)
                ),
                mutates=True,
            ),
            "set_track_mute": cmd(
                lambda p: self._set_track_mute(p.get("track_index", 0), p.get("mute", True)),
                mutates=True,
            ),
            "set_track_solo": cmd(
                lambda p: self._set_track_solo(p.get("track_index", 0), p.get("solo", True)),
                mutates=True,
            ),
            "set_track_arm": cmd(
                lambda p: self._set_track_arm(p.get("track_index", 0), p.get("arm", True)),
                mutates=True,
            ),
            "set_track_color": cmd(
                lambda p: self._set_track_color(p.get("track_index", 0), p.get("color", 0)),
                mutates=True,
            ),
            # ── Device parameters ─────────────────────────────────────────────
            "get_device_parameters": cmd(
                lambda p: self._get_device_parameters(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                )
            ),
            "set_device_parameter": cmd(
                lambda p: self._set_device_parameter(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("parameter_index", 0),
                    p.get("value", 0.0),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            "set_device_parameter_by_name": cmd(
                lambda p: self._set_device_parameter_by_name(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("parameter_name", ""),
                    p.get("value", 0.0),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            "delete_device": cmd(
                lambda p: self._delete_device(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            # ── Track management ──────────────────────────────────────────────
            "create_audio_track": cmd(
                lambda p: self._create_audio_track(p.get("index", -1)), mutates=True
            ),
            "create_return_track": cmd(lambda p: self._create_return_track(), mutates=True),
            "delete_track": cmd(
                lambda p: self._delete_track(p.get("track_index", 0)), mutates=True
            ),
            "duplicate_track": cmd(
                lambda p: self._duplicate_track(p.get("track_index", 0)), mutates=True
            ),
            # ── Clip editing ──────────────────────────────────────────────────
            "get_clip_notes": cmd(
                lambda p: self._get_clip_notes(p.get("track_index", 0), p.get("clip_index", 0))
            ),
            "remove_clip_notes": cmd(
                lambda p: self._remove_clip_notes(p.get("track_index", 0), p.get("clip_index", 0)),
                mutates=True,
            ),
            "set_clip_loop": cmd(
                lambda p: self._set_clip_loop(
                    p.get("track_index", 0),
                    p.get("clip_index", 0),
                    p.get("loop_start", 0.0),
                    p.get("loop_end", 4.0),
                    p.get("looping", True),
                ),
                mutates=True,
            ),
            "duplicate_clip": cmd(
                lambda p: self._duplicate_clip(
                    p.get("track_index", 0), p.get("clip_index", 0), p.get("target_clip_index", 0)
                ),
                mutates=True,
            ),
            "delete_clip": cmd(
                lambda p: self._delete_clip(p.get("track_index", 0), p.get("clip_index", 0)),
                mutates=True,
            ),
            "quantize_clip": cmd(
                lambda p: self._quantize_clip(
                    p.get("track_index", 0),
                    p.get("clip_index", 0),
                    p.get("quantization", 5),
                    p.get("amount", 1.0),
                ),
                mutates=True,
            ),
            "set_clip_gain": cmd(
                lambda p: self._set_clip_gain(
                    p.get("track_index", 0), p.get("clip_index", 0), p.get("gain", 0.5)
                ),
                mutates=True,
            ),
            # ── Scenes ────────────────────────────────────────────────────────
            "get_scenes": cmd(lambda p: self._get_scenes()),
            "create_scene": cmd(lambda p: self._create_scene(p.get("index", -1)), mutates=True),
            "delete_scene": cmd(
                lambda p: self._delete_scene(p.get("scene_index", 0)), mutates=True
            ),
            "fire_scene": cmd(lambda p: self._fire_scene(p.get("scene_index", 0)), mutates=True),
            "set_scene_name": cmd(
                lambda p: self._set_scene_name(p.get("scene_index", 0), p.get("name", "")),
                mutates=True,
            ),
            "set_scene_tempo": cmd(
                lambda p: self._set_scene_tempo(p.get("scene_index", 0), p.get("tempo", 120.0)),
                mutates=True,
            ),
            # ── Transport / global ────────────────────────────────────────────
            "undo": cmd(lambda p: self._undo(), mutates=True),
            "redo": cmd(lambda p: self._redo(), mutates=True),
            "set_metronome": cmd(lambda p: self._set_metronome(p.get("on", True)), mutates=True),
            "set_loop": cmd(
                lambda p: self._set_loop(
                    p.get("loop_start", 0.0), p.get("loop_length", 4.0), p.get("enabled", True)
                ),
                mutates=True,
            ),
            "stop_all_clips": cmd(lambda p: self._stop_all_clips(), mutates=True),
            "capture_midi": cmd(lambda p: self._capture_midi(), mutates=True),
            "set_time_signature": cmd(
                lambda p: self._set_time_signature(p.get("numerator", 4), p.get("denominator", 4)),
                mutates=True,
            ),
            # ── Simpler / sample ──────────────────────────────────────────────
            "get_simpler_info": cmd(
                lambda p: self._get_simpler_info(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                )
            ),
            "set_simpler_playback_mode": cmd(
                lambda p: self._set_simpler_playback_mode(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("mode", 0),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            "slice_sample": cmd(
                lambda p: self._slice_sample(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("style"),
                    p.get("region_count"),
                    p.get("sensitivity"),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            "add_slice": cmd(
                lambda p: self._add_slice(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("slice_time", 0),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            "remove_slice": cmd(
                lambda p: self._remove_slice(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("slice_time", 0),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            "clear_slices": cmd(
                lambda p: self._clear_slices(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            "set_sample_gain": cmd(
                lambda p: self._set_sample_gain(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("gain", 0.0),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            # ── Racks / drum racks ────────────────────────────────────────────
            "get_rack_chains": cmd(
                lambda p: self._get_rack_chains(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                )
            ),
            "get_drum_pads": cmd(
                lambda p: self._get_drum_pads(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                )
            ),
            "set_chain_mute": cmd(
                lambda p: self._set_chain_mute(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("chain_index", 0),
                    p.get("mute", True),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            "set_chain_solo": cmd(
                lambda p: self._set_chain_solo(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("chain_index", 0),
                    p.get("solo", True),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            "set_chain_name": cmd(
                lambda p: self._set_chain_name(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("chain_index", 0),
                    p.get("name", ""),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            "set_chain_color": cmd(
                lambda p: self._set_chain_color(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("chain_index", 0),
                    p.get("color", 0),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            "set_chain_volume": cmd(
                lambda p: self._set_chain_volume(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("chain_index", 0),
                    p.get("value", 0.85),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            "set_chain_pan": cmd(
                lambda p: self._set_chain_pan(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("chain_index", 0),
                    p.get("pan", 0.0),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            "set_drum_pad_mute": cmd(
                lambda p: self._set_drum_pad_mute(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("pad_note", 36),
                    p.get("mute", True),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            "set_drum_pad_solo": cmd(
                lambda p: self._set_drum_pad_solo(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("pad_note", 36),
                    p.get("solo", True),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            "randomize_macros": cmd(
                lambda p: self._randomize_macros(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            "get_variations": cmd(
                lambda p: self._get_variations(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                )
            ),
            "store_variation": cmd(
                lambda p: self._store_variation(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            "recall_variation": cmd(
                lambda p: self._recall_variation(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("variation_index", 0),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            "delete_variation": cmd(
                lambda p: self._delete_variation(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("variation_index", 0),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            # ── Browser sample loading ────────────────────────────────────────
            "load_sample_to_device": cmd(
                lambda p: self._load_sample_to_device(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("sample_uri", ""),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            "preview_browser_item": cmd(
                lambda p: self._preview_browser_item(p.get("uri", "")), mutates=True
            ),
            "stop_preview": cmd(lambda p: self._stop_preview(), mutates=True),
            # ── Selection / navigation ────────────────────────────────────────
            "select_track": cmd(
                lambda p: self._select_track(p.get("track_index", 0)), mutates=True
            ),
            "select_scene": cmd(
                lambda p: self._select_scene(p.get("scene_index", 0)), mutates=True
            ),
            "select_clip": cmd(
                lambda p: self._select_clip(p.get("track_index", 0), p.get("clip_index", 0)),
                mutates=True,
            ),
            "select_device": cmd(
                lambda p: self._select_device(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            "show_view": cmd(
                lambda p: self._show_view(p.get("view_name", "Session")), mutates=True
            ),
            "hide_view": cmd(
                lambda p: self._hide_view(p.get("view_name", "Browser")), mutates=True
            ),
            "set_follow_song": cmd(
                lambda p: self._set_follow_song(p.get("on", True)), mutates=True
            ),
            # ── Recording / performance ───────────────────────────────────────
            "set_session_record": cmd(
                lambda p: self._set_session_record(p.get("on", True)), mutates=True
            ),
            "trigger_session_record": cmd(
                lambda p: self._trigger_session_record(p.get("record_length", 0.0)),
                mutates=True,
            ),
            "set_arrangement_overdub": cmd(
                lambda p: self._set_arrangement_overdub(p.get("on", True)), mutates=True
            ),
            "set_overdub": cmd(lambda p: self._set_overdub(p.get("on", True)), mutates=True),
            "set_punch": cmd(
                lambda p: self._set_punch(p.get("punch_in", True), p.get("punch_out", True)),
                mutates=True,
            ),
            "set_record_mode": cmd(
                lambda p: self._set_record_mode(p.get("on", True)), mutates=True
            ),
            "re_enable_automation": cmd(lambda p: self._re_enable_automation(), mutates=True),
            "set_session_automation_record": cmd(
                lambda p: self._set_session_automation_record(p.get("on", True)), mutates=True
            ),
            "set_clip_trigger_quantization": cmd(
                lambda p: self._set_clip_trigger_quantization(p.get("value", 0)), mutates=True
            ),
            "set_midi_recording_quantization": cmd(
                lambda p: self._set_midi_recording_quantization(p.get("value", 0)), mutates=True
            ),
            # ── Deep clip editing ─────────────────────────────────────────────
            "create_arrangement_midi_clip": cmd(
                lambda p: self._create_arrangement_midi_clip(
                    p.get("track_index", 0), p.get("start_time", 0.0), p.get("length", 4.0)
                ),
                mutates=True,
            ),
            "create_arrangement_audio_clip": cmd(
                lambda p: self._create_arrangement_audio_clip(
                    p.get("track_index", 0), p.get("path", ""), p.get("position", 0.0)
                ),
                mutates=True,
                timeout=60.0,
            ),
            "add_notes_extended": cmd(
                lambda p: self._add_notes_extended(
                    p.get("track_index", 0), p.get("clip_index", 0), p.get("notes", [])
                ),
                mutates=True,
            ),
            "set_clip_pitch": cmd(
                lambda p: self._set_clip_pitch(
                    p.get("track_index", 0),
                    p.get("clip_index", 0),
                    p.get("coarse", 0),
                    p.get("fine", 0.0),
                ),
                mutates=True,
            ),
            "set_clip_warping": cmd(
                lambda p: self._set_clip_warping(
                    p.get("track_index", 0), p.get("clip_index", 0), p.get("warping", True)
                ),
                mutates=True,
            ),
            "crop_clip": cmd(
                lambda p: self._crop_clip(p.get("track_index", 0), p.get("clip_index", 0)),
                mutates=True,
            ),
            "duplicate_clip_loop": cmd(
                lambda p: self._duplicate_clip_loop(
                    p.get("track_index", 0), p.get("clip_index", 0)
                ),
                mutates=True,
            ),
            "set_clip_color": cmd(
                lambda p: self._set_clip_color(
                    p.get("track_index", 0), p.get("clip_index", 0), p.get("color", 0)
                ),
                mutates=True,
            ),
            "set_clip_launch_quantization": cmd(
                lambda p: self._set_clip_launch_quantization(
                    p.get("track_index", 0), p.get("clip_index", 0), p.get("value", 0)
                ),
                mutates=True,
            ),
            "set_clip_launch_mode": cmd(
                lambda p: self._set_clip_launch_mode(
                    p.get("track_index", 0), p.get("clip_index", 0), p.get("value", 0)
                ),
                mutates=True,
            ),
            "set_clip_legato": cmd(
                lambda p: self._set_clip_legato(
                    p.get("track_index", 0), p.get("clip_index", 0), p.get("on", True)
                ),
                mutates=True,
            ),
            "set_clip_envelope": cmd(
                lambda p: self._set_clip_envelope(
                    p.get("track_index", 0),
                    p.get("clip_index", 0),
                    p.get("device_index", 0),
                    p.get("parameter_index", 0),
                    p.get("points", []),
                ),
                mutates=True,
            ),
            "clear_clip_envelope": cmd(
                lambda p: self._clear_clip_envelope(
                    p.get("track_index", 0),
                    p.get("clip_index", 0),
                    p.get("device_index", 0),
                    p.get("parameter_index", 0),
                ),
                mutates=True,
            ),
            # ── Cue points / groove / scale / master & returns ────────────────
            "get_cue_points": cmd(lambda p: self._get_cue_points()),
            "jump_to_next_cue": cmd(lambda p: self._jump_to_next_cue(), mutates=True),
            "jump_to_prev_cue": cmd(lambda p: self._jump_to_prev_cue(), mutates=True),
            "set_or_delete_cue": cmd(lambda p: self._set_or_delete_cue(), mutates=True),
            "create_locator": cmd(
                lambda p: self._create_locator(p.get("time"), p.get("name")),
                mutates=True,
            ),
            "set_groove_amount": cmd(
                lambda p: self._set_groove_amount(p.get("amount", 0.0)), mutates=True
            ),
            "set_swing_amount": cmd(
                lambda p: self._set_swing_amount(p.get("amount", 0.0)), mutates=True
            ),
            "set_scale": cmd(
                lambda p: self._set_scale(
                    p.get("scale_name"), p.get("root_note"), p.get("scale_mode")
                ),
                mutates=True,
            ),
            "set_master_volume": cmd(
                lambda p: self._set_master_volume(p.get("value", 0.85)), mutates=True
            ),
            "set_master_pan": cmd(lambda p: self._set_master_pan(p.get("pan", 0.0)), mutates=True),
            "set_return_volume": cmd(
                lambda p: self._set_return_volume(p.get("return_index", 0), p.get("value", 0.85)),
                mutates=True,
            ),
            "set_return_pan": cmd(
                lambda p: self._set_return_pan(p.get("return_index", 0), p.get("pan", 0.0)),
                mutates=True,
            ),
            # ── Track routing / grouping ──────────────────────────────────────
            "delete_arrangement_range": cmd(
                lambda p: self._delete_arrangement_range(
                    p.get("track_index", 0), p.get("start_time", 0.0), p.get("end_time", 0.0)
                ),
                mutates=True,
            ),
            "set_clip_tempo_envelope": cmd(
                lambda p: self._set_clip_tempo_envelope(
                    p.get("track_index", 0), p.get("clip_index", 0), p.get("points", [])
                ),
                mutates=True,
            ),
            "get_return_tracks": cmd(lambda p: self._get_return_tracks()),
            "get_track_routing": cmd(lambda p: self._get_track_routing(p.get("track_index", 0))),
            "set_track_input_routing": cmd(
                lambda p: self._set_track_input_routing(
                    p.get("track_index", 0), p.get("routing_name", "")
                ),
                mutates=True,
            ),
            "set_track_output_routing": cmd(
                lambda p: self._set_track_output_routing(
                    p.get("track_index", 0), p.get("routing_name", "")
                ),
                mutates=True,
            ),
            "set_track_monitoring": cmd(
                lambda p: self._set_track_monitoring(p.get("track_index", 0), p.get("state", 1)),
                mutates=True,
            ),
            "set_group_fold": cmd(
                lambda p: self._set_group_fold(p.get("track_index", 0), p.get("folded", True)),
                mutates=True,
            ),
            # ── Capability discovery / observability ──────────────────────────
            "get_capabilities": cmd(lambda p: self._get_capabilities()),
            "get_meters": cmd(lambda p: self._get_meters()),
            # Reflection over the whole Live module; large, so a wider timeout.
            "introspect_api": cmd(lambda p: self._introspect_api(), timeout=30.0),
            # Audit probes: read, set or call one Live API path.
            "lom_get": cmd(lambda p: self._lom_get(p.get("path", ""))),
            "lom_invoke": cmd(
                lambda p: self._lom_invoke(
                    p.get("path", ""),
                    p.get("args", []),
                    p.get("value"),
                    "value" in p,
                    p.get("store_as"),
                ),
                mutates=True,
            ),
            "get_clip_file_path": cmd(
                lambda p: self._get_clip_file_path(p.get("track_index", 0), p.get("clip_index", 0))
            ),
            "record_resample": cmd(
                lambda p: self._record_resample(
                    p.get("track_index", 0),
                    p.get("clip_index", 0),
                    p.get("start_playback", True),
                    p.get("record_length_beats", None),
                    p.get("quantize_start", True),
                    p.get("start_quantum_bars", None),
                ),
                mutates=True,
            ),
            "stop_resample": cmd(
                lambda p: self._stop_resample(p.get("track_index", 0), p.get("clip_index", 0)),
                mutates=True,
            ),
            "get_transport_state": cmd(lambda p: self._get_transport_state()),
            "get_scale": cmd(lambda p: self._get_scale()),
            "get_selection": cmd(lambda p: self._get_selection()),
            "search_browser": cmd(
                lambda p: self._search_browser(
                    p.get("query", ""), p.get("category", "all"), p.get("limit", 50)
                ),
                timeout=30.0,
            ),
            # ── Simpler sample range / warp ───────────────────────────────────
            "set_simpler_sample_range": cmd(
                lambda p: self._set_simpler_sample_range(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("start", 0),
                    p.get("end", 0),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            "set_simpler_warp": cmd(
                lambda p: self._set_simpler_warp(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("warping", True),
                    p.get("warp_mode"),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            # ── Selective note editing ────────────────────────────────────────
            "remove_notes_range": cmd(
                lambda p: self._remove_notes_range(
                    p.get("track_index", 0),
                    p.get("clip_index", 0),
                    p.get("from_pitch", 0),
                    p.get("pitch_span", 128),
                    p.get("from_time", 0.0),
                    p.get("time_span"),
                ),
                mutates=True,
            ),
            "transpose_clip_notes": cmd(
                lambda p: self._transpose_clip_notes(
                    p.get("track_index", 0),
                    p.get("clip_index", 0),
                    p.get("semitones", 0),
                    p.get("from_pitch", 0),
                    p.get("pitch_span", 128),
                    p.get("from_time", 0.0),
                    p.get("time_span"),
                ),
                mutates=True,
            ),
            # ── Live API additions (docs/live-api/findings-12.4.16.md) ────────
            "back_to_arrangement": cmd(lambda p: self._back_to_arrangement(), mutates=True),
            "insert_device": cmd(
                lambda p: self._insert_device(
                    p.get("track_index", 0),
                    p.get("device_name", ""),
                    p.get("index", -1),
                    track_type=p.get("track_type", "track"),
                    chain_path=p.get("chain_path"),
                ),
                mutates=True,
            ),
            "duplicate_device": cmd(
                lambda p: self._duplicate_device(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
            ),
            "move_device": cmd(
                lambda p: self._move_device(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("target_track_index", 0),
                    p.get("target_position", -1),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                    target_track_type=p.get("target_track_type", "track"),
                    target_chain_path=p.get("target_chain_path"),
                ),
                mutates=True,
            ),
            "load_sample_file": cmd(
                lambda p: self._load_sample_file(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("file_path", ""),
                    track_type=p.get("track_type", "track"),
                    device_path=p.get("device_path"),
                ),
                mutates=True,
                timeout=30.0,
            ),
            "set_stored_data": cmd(
                lambda p: self._set_stored_data(
                    p.get("key", ""),
                    p.get("value"),
                    p.get("scope", "song"),
                    p.get("track_index", 0),
                ),
                mutates=True,
            ),
            "get_stored_data": cmd(
                lambda p: self._get_stored_data(
                    p.get("key", ""), p.get("scope", "song"), p.get("track_index", 0)
                )
            ),
            "get_performance": cmd(lambda p: self._get_performance()),
            "get_clip_info": cmd(
                lambda p: self._get_clip_info(p.get("track_index", 0), p.get("clip_index", 0))
            ),
            "get_clip_envelope": cmd(
                lambda p: self._get_clip_envelope(
                    p.get("track_index", 0),
                    p.get("clip_index", 0),
                    p.get("device_index", 0),
                    p.get("parameter_index", 0),
                )
            ),
            "add_warp_marker": cmd(
                lambda p: self._add_warp_marker(
                    p.get("track_index", 0),
                    p.get("clip_index", 0),
                    p.get("beat_time", 0.0),
                    p.get("sample_time"),
                ),
                mutates=True,
            ),
            "remove_warp_marker": cmd(
                lambda p: self._remove_warp_marker(
                    p.get("track_index", 0), p.get("clip_index", 0), p.get("beat_time", 0.0)
                ),
                mutates=True,
            ),
            # Reads only the event journal, so it runs on the socket thread and
            # can wait without holding up Live.
            "get_events": cmd(
                lambda p: self._events.since(
                    p.get("since"), p.get("kinds"), p.get("timeout", 0.0), p.get("epoch")
                ),
                timeout=_MAX_EVENT_WAIT,
                main_thread=False,
            ),
        }
        self._command_handlers = handlers
        return handlers

    @staticmethod
    def _send_json(client, payload):
        client.sendall(json.dumps(payload).encode("utf-8"))

    def _run_on_main_thread(self, func, params, timeout, undo_step=False):
        """Run ``func(params)`` on Live's main thread and return its response.

        Returns a response dict of the same shape as :meth:`_process_command`.

        With ``undo_step`` the work is wrapped in one Live undo step, so a
        command that makes several edits is undone by a single ``undo``.

        If ``timeout`` passes before Live gets to the task, the task is cancelled
        and will not run later; the caller can safely retry. If it passes while
        the task is already running, the outcome is unknown and the error says
        so, because a blind retry could apply the change twice.
        """
        response_queue = queue.Queue(maxsize=1)
        lock = threading.Lock()
        state = {"phase": "pending"}  # pending -> running -> done, or cancelled

        def run_step(call):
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

        def finish(response):
            # Queue the response before marking done, so a waiter that sees
            # "done" can always collect it.
            response_queue.put(response)
            with lock:
                state["phase"] = "done"

        def close_deferred(deferred, failed):
            if deferred.cleanup is None:
                return None
            _, error = run_step(lambda: deferred.cleanup(failed))
            return error

        def poll(deferred, ticks):
            result, error = run_step(deferred.step)
            if error is None and result is _WAIT:
                if ticks < deferred.max_ticks:
                    self.schedule_message(1, lambda: poll(deferred, ticks + 1))
                    return
                error = RuntimeError(
                    "Live did not settle within %d ticks; outcome unknown. Check the set "
                    "before retrying." % deferred.max_ticks
                )
            cleanup_error = close_deferred(deferred, error is not None)
            if error is None and cleanup_error is not None:
                error = cleanup_error
            if error is not None:
                finish({"status": "error", "message": str(error)})
            else:
                finish({"status": "success", "result": result})

        def task():
            with lock:
                if state["phase"] == "cancelled":
                    self.log_message("Skipping a command that timed out before it started")
                    return
                state["phase"] = "running"
            result, error = run_step(lambda: func(params))
            if error is not None:
                finish({"status": "error", "message": str(error)})
            elif isinstance(result, _Deferred):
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
                "message": "Timed out after %gs before Live ran the command; it was "
                "cancelled and will not run, so it is safe to retry." % timeout,
            }
        if phase == "done":
            # Finished in the instant between the timeout and the check.
            return response_queue.get()
        return {
            "status": "error",
            "message": "Timed out after %gs while Live was still running the command; "
            "its outcome is unknown. Check the set's state before retrying." % timeout,
        }

    def _process_command(self, command):
        """Process a command from the client and return a response"""
        command_type = command.get("type", "")
        params = command.get("params", {})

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

    # Command implementations

    def _safe_song_property(self, attr, cast, default):
        """Read self._song.<attr> with cast, returning default on common failures.
        Catches only narrow exceptions so genuine bugs still surface."""
        try:
            return cast(getattr(self._song, attr))
        except (AttributeError, TypeError, ValueError):
            return default

    @staticmethod
    def _safe_arm(track):
        """A track's arm state, False for tracks that cannot be armed.

        Live raises RuntimeError on reading ``arm`` from group, return and master
        tracks; ``getattr(track, "arm", False)`` does not catch that, so a single
        group track used to break get_track_info and abort capture setup.
        """
        try:
            return bool(track.can_be_armed and track.arm)
        except (AttributeError, RuntimeError):
            return False

    def _get_track(self, track_index):
        """Return the track at track_index, or raise IndexError if out of range."""
        if track_index < 0 or track_index >= len(self._song.tracks):
            raise IndexError("Track index out of range")
        return self._song.tracks[track_index]

    def _get_clip_slot(self, track_index, clip_index):
        """Return the clip slot at (track_index, clip_index) with bounds checks."""
        track = self._get_track(track_index)
        if clip_index < 0 or clip_index >= len(track.clip_slots):
            raise IndexError("Clip index out of range")
        return track.clip_slots[clip_index]

    def _get_session_info(self):
        """Get information about the current session"""
        try:
            result = {
                "tempo": self._song.tempo,
                "signature_numerator": self._song.signature_numerator,
                "signature_denominator": self._song.signature_denominator,
                "track_count": len(self._song.tracks),
                "return_track_count": len(self._song.return_tracks),
                "master_track": {
                    "name": "Master",
                    "volume": self._song.master_track.mixer_device.volume.value,
                    "panning": self._song.master_track.mixer_device.panning.value,
                    # Address these with track_type="master".
                    "devices": self._summarize_devices(self._song.master_track.devices),
                },
                # Transport / playback state — lets clients render a live
                # playhead without polling separately. Each property is read
                # via _safe_song_property so an attribute missing on a given
                # Live version falls back to its default rather than breaking
                # the response shape.
                "is_playing": self._safe_song_property("is_playing", bool, False),
                "current_song_time": self._safe_song_property("current_song_time", float, 0.0),
                "song_length": self._safe_song_property("song_length", float, 0.0),
                "loop": self._safe_song_property("loop", bool, False),
                "loop_start": self._safe_song_property("loop_start", float, 0.0),
                "loop_length": self._safe_song_property("loop_length", float, 0.0),
            }
            return result
        except Exception as e:
            self.log_message("Error getting session info: " + str(e))
            raise

    def _get_track_info(self, track_index):
        """Get information about a track"""
        try:
            track = self._get_track(track_index)

            # Get clip slots
            clip_slots = []
            for slot_index, slot in enumerate(track.clip_slots):
                clip_info = None
                if slot.has_clip:
                    clip = slot.clip
                    clip_info = {
                        "name": clip.name,
                        "length": clip.length,
                        "is_playing": clip.is_playing,
                        "is_recording": clip.is_recording,
                    }

                clip_slots.append(
                    {"index": slot_index, "has_clip": slot.has_clip, "clip": clip_info}
                )

            # Send levels, one per return track. Previously unreadable from the
            # server: set_track_send could write them but nothing reported them.
            sends = []
            for send_index, send in enumerate(track.mixer_device.sends):
                sends.append({"index": send_index, "value": send.value})

            # Get devices
            devices = []
            for device_index, device in enumerate(track.devices):
                devices.append(
                    {
                        "index": device_index,
                        "name": device.name,
                        "class_name": device.class_name,
                        "type": self._get_device_type(device),
                    }
                )

            result = {
                "index": track_index,
                "name": track.name,
                "is_audio_track": track.has_audio_input,
                "is_midi_track": track.has_midi_input,
                "mute": track.mute,
                "solo": track.solo,
                "arm": self._safe_arm(track),
                "volume": track.mixer_device.volume.value,
                "panning": track.mixer_device.panning.value,
                "sends": sends,
                "clip_slots": clip_slots,
                "devices": devices,
            }
            return result
        except Exception as e:
            self.log_message("Error getting track info: " + str(e))
            raise

    def _create_midi_track(self, index):
        """Create a new MIDI track at the specified index"""
        try:
            # Create the track
            self._song.create_midi_track(index)

            # Get the new track
            new_track_index = len(self._song.tracks) - 1 if index == -1 else index
            new_track = self._song.tracks[new_track_index]

            result = {"index": new_track_index, "name": new_track.name}
            return result
        except Exception as e:
            self.log_message("Error creating MIDI track: " + str(e))
            raise

    def _set_track_name(self, track_index, name):
        """Set the name of a track"""
        try:
            # Set the name
            track = self._get_track(track_index)
            track.name = name

            result = {"name": track.name}
            return result
        except Exception as e:
            self.log_message("Error setting track name: " + str(e))
            raise

    def _create_clip(self, track_index, clip_index, length):
        """Create a new MIDI clip in the specified track and clip slot"""
        try:
            clip_slot = self._get_clip_slot(track_index, clip_index)

            # Check if the clip slot already has a clip
            if clip_slot.has_clip:
                raise Exception("Clip slot already has a clip")

            # Create the clip
            clip_slot.create_clip(length)

            result = {"name": clip_slot.clip.name, "length": clip_slot.clip.length}
            return result
        except Exception as e:
            self.log_message("Error creating clip: " + str(e))
            raise

    def _create_audio_clip(self, track_index, clip_index, path):
        """Create an audio clip in the specified audio track clip slot by importing a file.

        Requires Ableton Live 12.0.5 or newer (the underlying
        ClipSlot.create_audio_clip Live API was introduced in 12.0.5 — it is
        not available in earlier 12.0.x releases).
        """
        try:
            if not path:
                raise ValueError("Audio file path is required")

            if not os.path.isabs(path):
                raise ValueError("Audio file path must be absolute (got: %s)" % path)

            track = self._get_track(track_index)

            # Must be an audio track. Audio tracks expose audio input; MIDI
            # tracks don't. Reject MIDI / return tracks up front so the caller
            # gets a clear error instead of a Live API exception.
            if getattr(track, "has_midi_input", False) or not getattr(
                track, "has_audio_input", True
            ):
                raise ValueError("Track %d is not an audio track" % track_index)

            clip_slot = self._get_clip_slot(track_index, clip_index)

            if clip_slot.has_clip:
                raise Exception("Clip slot already has a clip")

            if not hasattr(clip_slot, "create_audio_clip"):
                raise Exception(
                    "ClipSlot.create_audio_clip is unavailable in this Ableton Live "
                    "version. Requires Live 12.0.5 or newer."
                )

            clip_slot.create_audio_clip(path)

            result = {
                "name": clip_slot.clip.name,
                "length": clip_slot.clip.length,
                "is_audio_clip": clip_slot.clip.is_audio_clip,
            }
            return result
        except Exception as e:
            self.log_message("Error creating audio clip: " + str(e))
            raise

    def _add_notes_to_clip(self, track_index, clip_index, notes):
        """Add MIDI notes to a clip"""
        try:
            clip_slot = self._get_clip_slot(track_index, clip_index)

            if not clip_slot.has_clip:
                raise Exception("No clip in slot")

            clip = clip_slot.clip

            # Convert note data to Live's format
            live_notes = []
            for note in notes:
                pitch = note.get("pitch", 60)
                start_time = note.get("start_time", 0.0)
                duration = note.get("duration", 0.25)
                velocity = note.get("velocity", 100)
                mute = note.get("mute", False)

                live_notes.append((pitch, start_time, duration, velocity, mute))

            # Add the notes
            clip.set_notes(tuple(live_notes))

            result = {"note_count": len(notes)}
            return result
        except Exception as e:
            self.log_message("Error adding notes to clip: " + str(e))
            raise

    def _set_clip_name(self, track_index, clip_index, name):
        """Set the name of a clip"""
        try:
            clip_slot = self._get_clip_slot(track_index, clip_index)

            if not clip_slot.has_clip:
                raise Exception("No clip in slot")

            clip = clip_slot.clip
            clip.name = name

            result = {"name": clip.name}
            return result
        except Exception as e:
            self.log_message("Error setting clip name: " + str(e))
            raise

    def _set_tempo(self, tempo):
        """Set the tempo of the session"""
        try:
            self._song.tempo = _finite_number(tempo, "tempo", *_TEMPO_RANGE)

            result = {"tempo": self._song.tempo}
            return result
        except Exception as e:
            self.log_message("Error setting tempo: " + str(e))
            raise

    def _fire_clip(self, track_index, clip_index):
        """Fire a clip"""
        try:
            clip_slot = self._get_clip_slot(track_index, clip_index)

            if not clip_slot.has_clip:
                raise Exception("No clip in slot")

            clip_slot.fire()

            result = {"fired": True}
            return result
        except Exception as e:
            self.log_message("Error firing clip: " + str(e))
            raise

    def _stop_clip(self, track_index, clip_index):
        """Stop a clip"""
        try:
            clip_slot = self._get_clip_slot(track_index, clip_index)

            clip_slot.stop()

            result = {"stopped": True}
            return result
        except Exception as e:
            self.log_message("Error stopping clip: " + str(e))
            raise

    def _start_playback(self, position=None, from_start_marker=False):
        """Start the transport at the playhead (or ``position``).

        Setting ``current_song_time`` while stopped moves the start marker
        (``song.start_time``) in Live 12.4, not the point ``continue_playing``
        resumes from: that is where the transport last stopped (probed: set
        to 16, playback began at 8). That was the "resumes from a stale
        position" bug. Moving it while playing does stick, so this starts the
        transport, then moves the playhead once Live is rolling.
        ``from_start_marker`` is Live's Play button (``start_playing``): it
        starts at the start marker, with no move.
        """
        song = self._song
        if position is None:
            target = song.current_song_time
        else:
            target = _finite_number(position, "position", 0.0, 1e7)
        # Already rolling with no position given: nothing to move.
        state = {"moved": from_start_marker or (position is None and song.is_playing)}
        if from_start_marker:
            song.start_playing()
        else:
            song.continue_playing()

        def started():
            if not song.is_playing:
                return _WAIT
            if not state["moved"]:
                song.current_song_time = target
                state["moved"] = True
                return _WAIT  # report the position once Live applied it
            return {
                "playing": True,
                "from": "start_marker" if from_start_marker else "playhead",
                "current_song_time": song.current_song_time,
                # Arrangement clips stay silent while this is set; see
                # back_to_arrangement.
                "back_to_arranger": bool(song.back_to_arranger),
            }

        return _Deferred(started)

    def _stop_playback(self):
        """Stop playing the session"""
        try:
            self._song.stop_playing()

            result = {"playing": self._song.is_playing}
            return result
        except Exception as e:
            self.log_message("Error stopping playback: " + str(e))
            raise

    # ── Arrangement view implementations ──────────────────────────────────────

    def _switch_to_arrangement_view(self):
        """Switch Ableton's main window to the Arrangement view"""
        try:
            self.application().view.show_view("Arranger")
            return {"view": "Arranger"}
        except Exception as e:
            self.log_message("Error switching to arrangement view: " + str(e))
            raise

    def _set_current_song_time(self, time_val):
        """Move the arrangement playhead to a position in beats"""
        try:
            self._song.current_song_time = float(time_val)
            # Live applies the write on the next tick; echo the intended value
            # rather than reading back the (still-moving / pre-change) playhead.
            return {"current_song_time": float(time_val)}
        except Exception as e:
            self.log_message("Error setting current song time: " + str(e))
            raise

    def _get_arrangement_clips(self, track_index):
        """Return all clips placed in the Arrangement timeline for a track.

        Each clip dict contains:
          name, start_time, end_time, length, color,
          is_midi_clip, is_audio_clip, is_playing
        """
        try:
            track = self._get_track(track_index)
            clips = []

            # track.arrangement_clips is available in Live 11 / 12
            for index, clip in enumerate(track.arrangement_clips):
                clips.append(
                    {
                        "index": index,
                        "name": clip.name,
                        "start_time": clip.start_time,
                        "end_time": clip.end_time,
                        "length": clip.length,
                        "color": clip.color,
                        "is_midi_clip": clip.is_midi_clip,
                        "is_audio_clip": clip.is_audio_clip,
                        "is_playing": clip.is_playing,
                    }
                )

            return {
                "track_index": track_index,
                "track_name": track.name,
                "clip_count": len(clips),
                "clips": clips,
            }
        except Exception as e:
            self.log_message("Error getting arrangement clips: " + str(e))
            raise

    def _set_arrangement_clip_name(self, track_index, clip_index, name):
        """Rename an Arrangement clip, by its index in get_arrangement_clips."""
        if not isinstance(name, str):
            raise TypeError("name must be a string")
        track = self._get_track(track_index)
        clips = list(track.arrangement_clips)
        if clip_index < 0 or clip_index >= len(clips):
            raise IndexError(
                "Arrangement clip index %d out of range (%d clips on track %d)"
                % (clip_index, len(clips), track_index)
            )
        clip = clips[clip_index]
        clip.name = name
        return {
            "track_index": track_index,
            "clip_index": clip_index,
            "name": clip.name,
            "start_time": clip.start_time,
        }

    def _duplicate_session_clip_to_arrangement(self, track_index, clip_index, destination_time):
        """Copy a Session-view clip into the Arrangement timeline.

        Uses the real Live API:
          track.duplicate_clip_to_arrangement(clip, destination_time)

        Available in Live 11 / 12.  destination_time is in beats from the
        start of the arrangement.
        """
        try:
            track = self._get_track(track_index)
            clip_slot = self._get_clip_slot(track_index, clip_index)

            if not clip_slot.has_clip:
                raise Exception(
                    "No clip in slot " + str(clip_index) + " on track " + str(track_index)
                )

            clip = clip_slot.clip

            # Duplicate to arrangement at the requested beat position
            track.duplicate_clip_to_arrangement(clip, float(destination_time))

            return {
                "success": True,
                "track_index": track_index,
                "track_name": track.name,
                "clip_name": clip.name,
                "destination_time": destination_time,
            }
        except Exception as e:
            self.log_message("Error duplicating clip to arrangement: " + str(e))
            raise

    # ── Shared lookup helpers ─────────────────────────────────────────────────

    def _summarize_devices(self, devices):
        """Index, name, class and rack-ness of each device, for path discovery."""
        return [
            {
                "index": i,
                "name": device.name,
                "class_name": device.class_name,
                "type": self._get_device_type(device),
                "can_have_chains": bool(getattr(device, "can_have_chains", False)),
            }
            for i, device in enumerate(devices)
        ]

    def _get_any_track(self, track_index, track_type="track"):
        """A regular, return or master track.

        ``track_type`` is "track" (``track_index`` into the regular tracks),
        "return" (``track_index`` into the return tracks) or "master"
        (``track_index`` ignored).
        """
        kind = (track_type or "track").lower()
        if kind == "track":
            return self._get_track(track_index)
        if kind == "return":
            return self._get_return_track(track_index)
        if kind == "master":
            return self._song.master_track
        raise ValueError("track_type must be 'track', 'return' or 'master', got %r" % track_type)

    def _device_container(self, track_index, device_index, track_type, device_path):
        """Walk to a device. Returns (container, index, device).

        ``container`` is the track or rack chain holding the device and
        ``index`` its position there, so callers can also delete it.

        Without ``device_path``, ``device_index`` picks a top-level device on the
        track. With it, the path alternates device and chain indices from the
        top level down and ``device_index`` is ignored: ``[2]`` is the track's
        third device, ``[2, 0, 1]`` the second device in the first chain of
        that rack, ``[2, 0, 1, 3, 0]`` goes one rack deeper.
        """
        track = self._get_any_track(track_index, track_type)
        path = [device_index] if device_path is None else list(device_path)
        if not path or len(path) % 2 == 0:
            raise ValueError(
                "device_path must alternate device and chain indices and end on a "
                "device, e.g. [2] or [2, 0, 1]; got %r" % (device_path,)
            )
        for step in path:
            if isinstance(step, bool) or not isinstance(step, int):
                raise TypeError("device_path entries must be integers, got %r" % (step,))
        container = track
        device = None
        for depth in range(0, len(path), 2):
            index = path[depth]
            devices = container.devices
            if index < 0 or index >= len(devices):
                raise IndexError(
                    "Device index %d out of range at depth %d (%d devices)"
                    % (index, depth // 2, len(devices))
                )
            device = devices[index]
            if depth + 1 < len(path):
                chain_index = path[depth + 1]
                if not getattr(device, "can_have_chains", False):
                    raise ValueError("Device '%s' is not a rack; it has no chains" % device.name)
                chains = getattr(device, "chains")
                if chain_index < 0 or chain_index >= len(chains):
                    raise IndexError(
                        "Chain index %d out of range on '%s' (%d chains)"
                        % (chain_index, device.name, len(chains))
                    )
                container = chains[chain_index]
        assert device is not None  # path is non-empty, so the loop ran
        return container, path[-1], device

    def _get_device(self, track_index, device_index, track_type="track", device_path=None):
        """Return a device by track address and index or nested path (see
        :meth:`_device_container`)."""
        return self._device_container(track_index, device_index, track_type, device_path)[2]

    def _get_clip(self, track_index, clip_index):
        """Return the Clip at (track_index, clip_index), raising if the slot is empty."""
        clip_slot = self._get_clip_slot(track_index, clip_index)
        if not clip_slot.has_clip:
            raise Exception("No clip in slot")
        return clip_slot.clip

    def _get_scene(self, scene_index):
        """Return the scene at scene_index with bounds checks."""
        if scene_index < 0 or scene_index >= len(self._song.scenes):
            raise IndexError("Scene index out of range")
        return self._song.scenes[scene_index]

    @staticmethod
    def _serialize_parameter(index, param):
        """Serialize a Live DeviceParameter into a plain dict."""
        # ``default_value`` raises RuntimeError for quantized params (on/off
        # switches, list enums), which almost every device has — guard it so a
        # single un-defaultable param doesn't fail the whole serialization.
        try:
            default_value = param.default_value
        except (RuntimeError, AttributeError):
            default_value = None
        return {
            "index": index,
            "name": param.name,
            "value": param.value,
            "min": param.min,
            "max": param.max,
            "default_value": default_value,
            "is_quantized": param.is_quantized,
            "is_enabled": param.is_enabled,
            "display_value": param.str_for_value(param.value),
        }

    # ── Mixer implementations ─────────────────────────────────────────────────

    def _set_track_volume(self, track_index, value):
        track = self._get_track(track_index)
        track.mixer_device.volume.value = float(value)
        return {"track_index": track_index, "volume": track.mixer_device.volume.value}

    def _set_track_pan(self, track_index, pan):
        track = self._get_track(track_index)
        track.mixer_device.panning.value = float(pan)
        return {"track_index": track_index, "panning": track.mixer_device.panning.value}

    def _set_track_send(self, track_index, send_index, value):
        track = self._get_track(track_index)
        sends = track.mixer_device.sends
        if send_index < 0 or send_index >= len(sends):
            raise IndexError("Send index out of range")
        sends[send_index].value = float(value)
        return {
            "track_index": track_index,
            "send_index": send_index,
            "value": sends[send_index].value,
        }

    def _set_track_mute(self, track_index, mute):
        track = self._get_track(track_index)
        track.mute = bool(mute)
        return {"track_index": track_index, "mute": track.mute}

    def _set_track_solo(self, track_index, solo):
        track = self._get_track(track_index)
        track.solo = bool(solo)
        return {"track_index": track_index, "solo": track.solo}

    def _set_track_arm(self, track_index, arm):
        track = self._get_track(track_index)
        if not track.can_be_armed:
            raise Exception("Track %d cannot be armed" % track_index)
        track.arm = bool(arm)
        return {"track_index": track_index, "arm": track.arm}

    def _set_track_color(self, track_index, color):
        track = self._get_track(track_index)
        track.color = int(color)
        return {"track_index": track_index, "color": track.color}

    # ── Device parameter implementations ──────────────────────────────────────

    def _get_device_parameters(
        self, track_index, device_index, track_type="track", device_path=None
    ):
        device = self._get_device(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        params = [self._serialize_parameter(i, p) for i, p in enumerate(device.parameters)]
        return {
            "track_index": track_index,
            "track_type": track_type,
            "device_path": device_path,
            "device_index": device_index,
            "device_name": device.name,
            "parameters": params,
        }

    def _set_device_parameter(
        self,
        track_index,
        device_index,
        parameter_index,
        value,
        track_type="track",
        device_path=None,
    ):
        device = self._get_device(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        if parameter_index < 0 or parameter_index >= len(device.parameters):
            raise IndexError("Parameter index out of range")
        param = device.parameters[parameter_index]
        if not param.is_enabled:
            raise Exception("Parameter '%s' cannot be modified" % param.name)
        param.value = float(value)
        return {
            "device_index": device_index,
            "parameter_index": parameter_index,
            "name": param.name,
            "value": param.value,
            "display_value": param.str_for_value(param.value),
        }

    def _set_device_parameter_by_name(
        self, track_index, device_index, parameter_name, value, track_type="track", device_path=None
    ):
        device = self._get_device(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        for i, param in enumerate(device.parameters):
            if param.name == parameter_name:
                if not param.is_enabled:
                    raise Exception("Parameter '%s' cannot be modified" % param.name)
                param.value = float(value)
                return {
                    "device_index": device_index,
                    "parameter_index": i,
                    "name": param.name,
                    "value": param.value,
                    "display_value": param.str_for_value(param.value),
                }
        raise Exception("Parameter '%s' not found on device '%s'" % (parameter_name, device.name))

    def _delete_device(self, track_index, device_index, track_type="track", device_path=None):
        container, index, device = self._device_container(
            track_index, device_index, track_type, device_path
        )
        name = device.name
        container.delete_device(index)
        return {
            "track_index": track_index,
            "track_type": track_type,
            "device_path": device_path,
            "deleted_device": name,
        }

    # ── Track management implementations ──────────────────────────────────────

    def _create_audio_track(self, index):
        self._song.create_audio_track(index)
        new_index = len(self._song.tracks) - 1 if index == -1 else index
        track = self._song.tracks[new_index]
        return {"index": new_index, "name": track.name}

    def _create_return_track(self):
        self._song.create_return_track()
        idx = len(self._song.return_tracks) - 1
        return {"index": idx, "name": self._song.return_tracks[idx].name}

    def _delete_track(self, track_index):
        name = self._get_track(track_index).name
        self._song.delete_track(track_index)
        return {"deleted_track": name, "track_count": len(self._song.tracks)}

    def _duplicate_track(self, track_index):
        self._get_track(track_index)
        self._song.duplicate_track(track_index)
        new_index = track_index + 1
        return {"new_index": new_index, "name": self._song.tracks[new_index].name}

    # ── Clip editing implementations ──────────────────────────────────────────

    def _get_clip_notes(self, track_index, clip_index):
        clip = self._get_clip(track_index, clip_index)
        if not clip.is_midi_clip:
            raise Exception("Clip is not a MIDI clip")
        notes = []
        for note in clip.get_notes_extended(0, 128, 0.0, clip.length):
            notes.append(
                {
                    "pitch": note.pitch,
                    "start_time": note.start_time,
                    "duration": note.duration,
                    "velocity": note.velocity,
                    "mute": note.mute,
                }
            )
        return {
            "track_index": track_index,
            "clip_index": clip_index,
            "note_count": len(notes),
            "notes": notes,
        }

    def _remove_clip_notes(self, track_index, clip_index):
        clip = self._get_clip(track_index, clip_index)
        if not clip.is_midi_clip:
            raise Exception("Clip is not a MIDI clip")
        clip.remove_notes_extended(0, 128, 0.0, clip.length)
        return {"track_index": track_index, "clip_index": clip_index, "cleared": True}

    def _set_clip_loop(self, track_index, clip_index, loop_start, loop_end, looping):
        clip = self._get_clip(track_index, clip_index)
        clip.looping = bool(looping)
        if looping:
            # loop_end must be set before loop_start can move past the old end.
            clip.loop_end = float(loop_end)
            clip.loop_start = float(loop_start)
        return {
            "loop_start": clip.loop_start,
            "loop_end": clip.loop_end,
            "looping": clip.looping,
        }

    def _duplicate_clip(self, track_index, clip_index, target_clip_index):
        track = self._get_track(track_index)
        source = self._get_clip_slot(track_index, clip_index)
        if not source.has_clip:
            raise Exception("No clip in source slot")
        if target_clip_index < 0 or target_clip_index >= len(track.clip_slots):
            raise IndexError("Target clip index out of range")
        source.duplicate_clip_to(track.clip_slots[target_clip_index])
        return {"track_index": track_index, "from_clip": clip_index, "to_clip": target_clip_index}

    def _delete_clip(self, track_index, clip_index):
        clip_slot = self._get_clip_slot(track_index, clip_index)
        if not clip_slot.has_clip:
            raise Exception("No clip in slot")
        clip_slot.delete_clip()
        return {"track_index": track_index, "clip_index": clip_index, "deleted": True}

    def _quantize_clip(self, track_index, clip_index, quantization, amount):
        clip = self._get_clip(track_index, clip_index)
        clip.quantize(int(quantization), float(amount))
        return {
            "track_index": track_index,
            "clip_index": clip_index,
            "quantization": int(quantization),
            "amount": float(amount),
        }

    def _set_clip_gain(self, track_index, clip_index, gain):
        clip = self._get_clip(track_index, clip_index)
        if not clip.is_audio_clip:
            raise Exception("Clip is not an audio clip")
        clip.gain = float(gain)
        return {"track_index": track_index, "clip_index": clip_index, "gain": clip.gain}

    # ── Scene implementations ─────────────────────────────────────────────────

    def _get_scenes(self):
        scenes = []
        for i, scene in enumerate(self._song.scenes):
            scenes.append(
                {
                    "index": i,
                    "name": scene.name,
                    "tempo": scene.tempo,
                    "tempo_enabled": scene.tempo_enabled,
                    "is_empty": scene.is_empty,
                }
            )
        return {"scene_count": len(scenes), "scenes": scenes}

    def _create_scene(self, index):
        self._song.create_scene(index)
        new_index = len(self._song.scenes) - 1 if index == -1 else index
        return {"index": new_index, "name": self._song.scenes[new_index].name}

    def _delete_scene(self, scene_index):
        self._get_scene(scene_index)
        self._song.delete_scene(scene_index)
        return {"deleted_scene_index": scene_index, "scene_count": len(self._song.scenes)}

    def _fire_scene(self, scene_index):
        self._get_scene(scene_index).fire()
        return {"scene_index": scene_index, "fired": True}

    def _set_scene_name(self, scene_index, name):
        scene = self._get_scene(scene_index)
        scene.name = name
        return {"scene_index": scene_index, "name": scene.name}

    def _set_scene_tempo(self, scene_index, tempo):
        scene = self._get_scene(scene_index)
        scene.tempo = _finite_number(tempo, "tempo", *_TEMPO_RANGE)
        scene.tempo_enabled = True
        return {"scene_index": scene_index, "tempo": scene.tempo}

    # ── Transport / global implementations ────────────────────────────────────

    def _undo(self):
        song = self._song
        if not song.can_undo:
            return {"undone": False, "reason": "Nothing to undo", "can_redo": bool(song.can_redo)}
        action = song.undo()
        return {
            "undone": True,
            "action": action or None,
            "can_undo": bool(song.can_undo),
            "can_redo": bool(song.can_redo),
        }

    def _redo(self):
        song = self._song
        if not song.can_redo:
            return {"redone": False, "reason": "Nothing to redo", "can_undo": bool(song.can_undo)}
        action = song.redo()
        return {
            "redone": True,
            "action": action or None,
            "can_undo": bool(song.can_undo),
            "can_redo": bool(song.can_redo),
        }

    def _set_metronome(self, on):
        # Echo the intended value; Live applies boolean writes on the next tick.
        self._song.metronome = bool(on)
        return {"metronome": bool(on)}

    def _set_loop(self, loop_start, loop_length, enabled):
        self._song.loop_start = float(loop_start)
        self._song.loop_length = float(loop_length)
        self._song.loop = bool(enabled)
        return {
            "loop_start": float(loop_start),
            "loop_length": float(loop_length),
            "loop": bool(enabled),
        }

    def _stop_all_clips(self):
        self._song.stop_all_clips()
        return {"stopped": True}

    def _capture_midi(self):
        self._song.capture_midi()
        return {"captured": True}

    def _set_time_signature(self, numerator, denominator):
        numerator = _finite_number(numerator, "numerator", 1, 99)
        denominator = _finite_number(denominator, "denominator", 1, 16)
        if (
            numerator != int(numerator)
            or denominator != int(denominator)
            or int(denominator) not in _SIGNATURE_DENOMINATORS
        ):
            raise ValueError(
                "Time signature must be a whole numerator 1-99 over one of %s"
                % ", ".join(str(d) for d in _SIGNATURE_DENOMINATORS)
            )
        self._song.signature_numerator = int(numerator)
        self._song.signature_denominator = int(denominator)
        return {
            "numerator": self._song.signature_numerator,
            "denominator": self._song.signature_denominator,
        }

    # ── Simpler / sample implementations ──────────────────────────────────────

    def _get_simpler(self, track_index, device_index, track_type="track", device_path=None):
        """Return a Simpler device, raising if the device isn't a Simpler.

        Simpler-specific attributes are accessed via getattr because the base
        Device type doesn't statically expose them.
        """
        device = self._get_device(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        if device.class_name != "OriginalSimpler":
            raise Exception("Device '%s' is not a Simpler" % device.name)
        return device

    def _get_simpler_info(self, track_index, device_index, track_type="track", device_path=None):
        simpler = self._get_simpler(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        sample = getattr(simpler, "sample", None)
        info = {
            "track_index": track_index,
            "device_index": device_index,
            "name": simpler.name,
            "playback_mode": int(getattr(simpler, "playback_mode", 0)),
            "has_sample": sample is not None,
        }
        if sample is not None:
            slices = list(getattr(sample, "slices", []))
            info["sample"] = {
                "file_path": sample.file_path,
                "length": sample.length,
                "gain": sample.gain,
                "warping": sample.warping,
                "slice_count": len(slices),
                "slices": slices,
            }
        return info

    def _set_simpler_playback_mode(
        self, track_index, device_index, mode, track_type="track", device_path=None
    ):
        simpler = self._get_simpler(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        current = getattr(simpler, "playback_mode")
        setattr(simpler, "playback_mode", type(current)(int(mode)))
        return {
            "device_index": device_index,
            "playback_mode": int(getattr(simpler, "playback_mode")),
        }

    def _slice_sample(
        self,
        track_index,
        device_index,
        style,
        region_count,
        sensitivity,
        track_type="track",
        device_path=None,
    ):
        simpler = self._get_simpler(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        sample = getattr(simpler, "sample", None)
        if sample is None:
            raise Exception("Simpler has no sample loaded")
        # PlaybackMode.slicing == 2. Construct the right enum from the int.
        current = getattr(simpler, "playback_mode")
        setattr(simpler, "playback_mode", type(current)(2))
        if style is not None:
            sample.slicing_style = type(sample.slicing_style)(int(style))
        if region_count is not None:
            sample.slicing_region_count = int(region_count)
        if sensitivity is not None:
            sample.slicing_sensitivity = float(sensitivity)
        return {
            "track_index": track_index,
            "device_index": device_index,
            "playback_mode": int(getattr(simpler, "playback_mode")),
            "slice_count": len(list(sample.slices)),
        }

    def _add_slice(
        self, track_index, device_index, slice_time, track_type="track", device_path=None
    ):
        simpler = self._get_simpler(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        sample = getattr(simpler, "sample", None)
        if sample is None:
            raise Exception("Simpler has no sample loaded")
        sample.insert_slice(int(slice_time))
        return {"device_index": device_index, "slice_count": len(list(sample.slices))}

    def _remove_slice(
        self, track_index, device_index, slice_time, track_type="track", device_path=None
    ):
        simpler = self._get_simpler(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        sample = getattr(simpler, "sample", None)
        if sample is None:
            raise Exception("Simpler has no sample loaded")
        sample.remove_slice(int(slice_time))
        return {"device_index": device_index, "slice_count": len(list(sample.slices))}

    def _clear_slices(self, track_index, device_index, track_type="track", device_path=None):
        simpler = self._get_simpler(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        sample = getattr(simpler, "sample", None)
        if sample is None:
            raise Exception("Simpler has no sample loaded")
        sample.clear_slices()
        return {"device_index": device_index, "cleared": True}

    def _set_sample_gain(
        self, track_index, device_index, gain, track_type="track", device_path=None
    ):
        simpler = self._get_simpler(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        sample = getattr(simpler, "sample", None)
        if sample is None:
            raise Exception("Simpler has no sample loaded")
        sample.gain = float(gain)
        return {"device_index": device_index, "gain": sample.gain}

    # ── Rack / drum-rack implementations ──────────────────────────────────────
    #
    # Rack-specific members (chains, drum_pads, variations, ...) live on
    # RackDevice, a subclass the base Device type doesn't statically expose, so
    # they're reached via getattr — same duck-typed pattern as the Simpler tools.

    def _get_rack(self, track_index, device_index, track_type="track", device_path=None):
        device = self._get_device(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        if not device.can_have_chains:
            raise Exception("Device '%s' is not a rack" % device.name)
        return device

    def _get_chain(
        self, track_index, device_index, chain_index, track_type="track", device_path=None
    ):
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        chains = getattr(rack, "chains")
        if chain_index < 0 or chain_index >= len(chains):
            raise IndexError("Chain index out of range")
        return chains[chain_index]

    def _get_drum_pad(
        self, track_index, device_index, pad_note, track_type="track", device_path=None
    ):
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        if not rack.can_have_drum_pads:
            raise Exception("Device '%s' is not a drum rack" % rack.name)
        pads = getattr(rack, "drum_pads")
        if pad_note < 0 or pad_note >= len(pads):
            raise IndexError("Pad note out of range (0-127)")
        return pads[pad_note]

    def _get_rack_chains(self, track_index, device_index, track_type="track", device_path=None):
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        chains = []
        for i, chain in enumerate(getattr(rack, "chains")):
            chains.append(
                {
                    "index": i,
                    "name": chain.name,
                    "mute": chain.mute,
                    "solo": chain.solo,
                    "color": chain.color,
                    # Extend this rack's device_path with [chain index, device
                    # index] to address one of these.
                    "devices": self._summarize_devices(chain.devices),
                }
            )
        return {
            "track_index": track_index,
            "track_type": track_type,
            "device_path": device_path,
            "device_index": device_index,
            "rack_name": rack.name,
            "chains": chains,
        }

    def _get_drum_pads(self, track_index, device_index, track_type="track", device_path=None):
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        if not rack.can_have_drum_pads:
            raise Exception("Device '%s' is not a drum rack" % rack.name)
        pads = []
        for pad in getattr(rack, "visible_drum_pads"):
            pads.append(
                {
                    "note": pad.note,
                    "name": pad.name,
                    "mute": pad.mute,
                    "solo": pad.solo,
                    "has_chains": len(pad.chains) > 0,
                }
            )
        return {"track_index": track_index, "device_index": device_index, "drum_pads": pads}

    def _set_chain_mute(
        self, track_index, device_index, chain_index, mute, track_type="track", device_path=None
    ):
        chain = self._get_chain(
            track_index, device_index, chain_index, track_type=track_type, device_path=device_path
        )
        chain.mute = bool(mute)
        return {"chain_index": chain_index, "mute": chain.mute}

    def _set_chain_solo(
        self, track_index, device_index, chain_index, solo, track_type="track", device_path=None
    ):
        chain = self._get_chain(
            track_index, device_index, chain_index, track_type=track_type, device_path=device_path
        )
        chain.solo = bool(solo)
        return {"chain_index": chain_index, "solo": chain.solo}

    def _set_chain_name(
        self, track_index, device_index, chain_index, name, track_type="track", device_path=None
    ):
        chain = self._get_chain(
            track_index, device_index, chain_index, track_type=track_type, device_path=device_path
        )
        chain.name = name
        return {"chain_index": chain_index, "name": chain.name}

    def _set_chain_color(
        self, track_index, device_index, chain_index, color, track_type="track", device_path=None
    ):
        chain = self._get_chain(
            track_index, device_index, chain_index, track_type=track_type, device_path=device_path
        )
        chain.color = int(color)
        return {"chain_index": chain_index, "color": chain.color}

    def _set_chain_volume(
        self, track_index, device_index, chain_index, value, track_type="track", device_path=None
    ):
        chain = self._get_chain(
            track_index, device_index, chain_index, track_type=track_type, device_path=device_path
        )
        chain.mixer_device.volume.value = float(value)
        return {"chain_index": chain_index, "volume": chain.mixer_device.volume.value}

    def _set_chain_pan(
        self, track_index, device_index, chain_index, pan, track_type="track", device_path=None
    ):
        chain = self._get_chain(
            track_index, device_index, chain_index, track_type=track_type, device_path=device_path
        )
        chain.mixer_device.panning.value = float(pan)
        return {"chain_index": chain_index, "panning": chain.mixer_device.panning.value}

    def _set_drum_pad_mute(
        self, track_index, device_index, pad_note, mute, track_type="track", device_path=None
    ):
        pad = self._get_drum_pad(
            track_index, device_index, pad_note, track_type=track_type, device_path=device_path
        )
        pad.mute = bool(mute)
        return {"pad_note": pad_note, "name": pad.name, "mute": pad.mute}

    def _set_drum_pad_solo(
        self, track_index, device_index, pad_note, solo, track_type="track", device_path=None
    ):
        pad = self._get_drum_pad(
            track_index, device_index, pad_note, track_type=track_type, device_path=device_path
        )
        pad.solo = bool(solo)
        return {"pad_note": pad_note, "name": pad.name, "solo": pad.solo}

    def _randomize_macros(self, track_index, device_index, track_type="track", device_path=None):
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        getattr(rack, "randomize_macros")()
        return {"track_index": track_index, "device_index": device_index, "randomized": True}

    def _get_variations(self, track_index, device_index, track_type="track", device_path=None):
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        return {
            "track_index": track_index,
            "device_index": device_index,
            "variation_count": getattr(rack, "variation_count"),
            "selected_variation_index": getattr(rack, "selected_variation_index"),
        }

    def _store_variation(self, track_index, device_index, track_type="track", device_path=None):
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        getattr(rack, "store_variation")()
        return {"variation_count": getattr(rack, "variation_count")}

    def _recall_variation(
        self, track_index, device_index, variation_index, track_type="track", device_path=None
    ):
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        setattr(rack, "selected_variation_index", int(variation_index))
        getattr(rack, "recall_selected_variation")()
        return {"selected_variation_index": getattr(rack, "selected_variation_index")}

    def _delete_variation(
        self, track_index, device_index, variation_index, track_type="track", device_path=None
    ):
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        setattr(rack, "selected_variation_index", int(variation_index))
        getattr(rack, "delete_selected_variation")()
        return {"variation_count": getattr(rack, "variation_count")}

    # ── Browser sample-loading implementations ────────────────────────────────

    def _load_sample_to_device(
        self, track_index, device_index, sample_uri, track_type="track", device_path=None
    ):
        device = self._get_device(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        browser = self.application().browser
        item = self._find_browser_item_by_uri(browser, sample_uri)
        if not item:
            raise ValueError("Browser item with URI '%s' not found" % sample_uri)
        # Hotswap loads the item into the targeted device (e.g. a sample into a
        # Simpler) rather than adding a new device to the track.
        browser.hotswap_target = device
        try:
            browser.load_item(item)
        finally:
            browser.hotswap_target = None
        return {"loaded": True, "device_index": device_index, "item_name": item.name}

    def _preview_browser_item(self, uri):
        browser = self.application().browser
        item = self._find_browser_item_by_uri(browser, uri)
        if not item:
            raise ValueError("Browser item with URI '%s' not found" % uri)
        browser.preview_item(item)
        return {"previewing": item.name}

    def _stop_preview(self):
        self.application().browser.stop_preview()
        return {"stopped": True}

    # ── Selection / navigation implementations ────────────────────────────────

    def _select_track(self, track_index):
        track = self._get_track(track_index)
        self._song.view.selected_track = track
        return {"selected_track": track.name}

    def _select_scene(self, scene_index):
        scene = self._get_scene(scene_index)
        self._song.view.selected_scene = scene
        return {"selected_scene": scene.name}

    def _select_clip(self, track_index, clip_index):
        clip_slot = self._get_clip_slot(track_index, clip_index)
        self._song.view.highlighted_clip_slot = clip_slot
        if clip_slot.has_clip:
            self._song.view.detail_clip = clip_slot.clip
        return {"track_index": track_index, "clip_index": clip_index}

    def _select_device(self, track_index, device_index, track_type="track", device_path=None):
        device = self._get_device(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        self._song.view.select_device(device)
        return {
            "track_index": track_index,
            "device_index": device_index,
            "device_name": device.name,
        }

    def _show_view(self, view_name):
        self.application().view.show_view(view_name)
        return {"view": view_name, "shown": True}

    def _hide_view(self, view_name):
        self.application().view.hide_view(view_name)
        return {"view": view_name, "hidden": True}

    def _set_follow_song(self, on):
        self._song.view.follow_song = bool(on)
        return {"follow_song": bool(on)}

    # ── Recording / performance implementations ───────────────────────────────

    def _set_session_record(self, on):
        # Echo the intended value; Live applies boolean writes on the next tick,
        # so reading the property back here returns the pre-change state.
        self._song.session_record = bool(on)
        return {"session_record": bool(on)}

    def _trigger_session_record(self, record_length):
        if record_length and float(record_length) > 0:
            self._song.trigger_session_record(float(record_length))
        else:
            self._song.trigger_session_record()
        return {"triggered": True}

    def _set_arrangement_overdub(self, on):
        self._song.arrangement_overdub = bool(on)
        return {"arrangement_overdub": bool(on)}

    def _set_overdub(self, on):
        self._song.overdub = bool(on)
        return {"overdub": bool(on)}

    def _set_punch(self, punch_in, punch_out):
        self._song.punch_in = bool(punch_in)
        self._song.punch_out = bool(punch_out)
        return {"punch_in": bool(punch_in), "punch_out": bool(punch_out)}

    def _set_record_mode(self, on):
        # Echo the intended value; the record_mode write is applied on the next
        # tick, so a same-call read-back reports the old ("off") state.
        self._song.record_mode = bool(on)
        return {"record_mode": bool(on)}

    def _re_enable_automation(self):
        self._song.re_enable_automation()
        return {"re_enabled": True}

    def _set_session_automation_record(self, on):
        self._song.session_automation_record = bool(on)
        return {"session_automation_record": bool(on)}

    def _set_clip_trigger_quantization(self, value):
        current = self._song.clip_trigger_quantization
        self._song.clip_trigger_quantization = type(current)(int(value))
        return {"clip_trigger_quantization": int(self._song.clip_trigger_quantization)}

    def _set_midi_recording_quantization(self, value):
        current = self._song.midi_recording_quantization
        self._song.midi_recording_quantization = type(current)(int(value))
        return {"midi_recording_quantization": int(self._song.midi_recording_quantization)}

    # ── Deep clip editing implementations ─────────────────────────────────────

    def _create_arrangement_midi_clip(self, track_index, start_time, length):
        track = self._get_track(track_index)
        clip = track.create_midi_clip(float(start_time), float(length))
        return {
            "track_index": track_index,
            "start_time": float(start_time),
            "length": float(length),
            "name": clip.name,
        }

    def _create_arrangement_audio_clip(self, track_index, path, position):
        if not path or not os.path.isabs(path):
            raise ValueError("Audio file path must be absolute")
        track = self._get_track(track_index)
        clip = track.create_audio_clip(path, float(position))
        return {"track_index": track_index, "position": float(position), "name": clip.name}

    def _add_notes_extended(self, track_index, clip_index, notes):
        # MidiNoteSpecification carries probability / velocity_deviation /
        # release_velocity that the classic set_notes tuple format can't.
        from Live.Clip import MidiNoteSpecification

        clip = self._get_clip(track_index, clip_index)
        if not clip.is_midi_clip:
            raise Exception("Clip is not a MIDI clip")
        specs = []
        for note in notes:
            specs.append(
                MidiNoteSpecification(
                    pitch=int(note.get("pitch", 60)),
                    start_time=float(note.get("start_time", 0.0)),
                    duration=float(note.get("duration", 0.25)),
                    velocity=float(note.get("velocity", 100)),
                    mute=bool(note.get("mute", False)),
                    probability=float(note.get("probability", 1.0)),
                    velocity_deviation=float(note.get("velocity_deviation", 0.0)),
                    release_velocity=float(note.get("release_velocity", 64.0)),
                )
            )
        clip.add_new_notes(specs)
        return {"track_index": track_index, "clip_index": clip_index, "note_count": len(specs)}

    def _set_clip_pitch(self, track_index, clip_index, coarse, fine):
        clip = self._get_clip(track_index, clip_index)
        clip.pitch_coarse = int(coarse)
        clip.pitch_fine = float(fine)
        return {"pitch_coarse": clip.pitch_coarse, "pitch_fine": clip.pitch_fine}

    def _set_clip_warping(self, track_index, clip_index, warping):
        clip = self._get_clip(track_index, clip_index)
        if not clip.is_audio_clip:
            raise Exception("Clip is not an audio clip")
        clip.warping = bool(warping)
        return {"warping": clip.warping}

    def _crop_clip(self, track_index, clip_index):
        clip = self._get_clip(track_index, clip_index)
        clip.crop()
        return {"cropped": True, "length": clip.length}

    def _duplicate_clip_loop(self, track_index, clip_index):
        clip = self._get_clip(track_index, clip_index)
        clip.duplicate_loop()
        return {"duplicated_loop": True, "length": clip.length}

    def _set_clip_color(self, track_index, clip_index, color):
        clip = self._get_clip(track_index, clip_index)
        clip.color = int(color)
        return {"color": clip.color}

    def _set_clip_launch_quantization(self, track_index, clip_index, value):
        clip = self._get_clip(track_index, clip_index)
        current = clip.launch_quantization
        clip.launch_quantization = type(current)(int(value))
        return {"launch_quantization": int(clip.launch_quantization)}

    def _set_clip_launch_mode(self, track_index, clip_index, value):
        clip = self._get_clip(track_index, clip_index)
        current = clip.launch_mode
        clip.launch_mode = type(current)(int(value))
        return {"launch_mode": int(clip.launch_mode)}

    def _set_clip_legato(self, track_index, clip_index, on):
        clip = self._get_clip(track_index, clip_index)
        clip.legato = bool(on)
        return {"legato": clip.legato}

    def _set_clip_envelope(self, track_index, clip_index, device_index, parameter_index, points):
        clip = self._get_clip(track_index, clip_index)
        device = self._get_device(track_index, device_index)
        if parameter_index < 0 or parameter_index >= len(device.parameters):
            raise IndexError("Parameter index out of range")
        param = device.parameters[parameter_index]
        clip.clear_envelope(param)
        envelope = clip.create_automation_envelope(param)
        pts = list(points)
        for i, point in enumerate(pts):
            time = float(point.get("time", 0.0))
            value = float(point.get("value", 0.0))
            if i + 1 < len(pts):
                length = float(pts[i + 1].get("time", time)) - time
            else:
                length = max(0.0, clip.length - time)
            envelope.insert_step(time, length, value)
        return {
            "track_index": track_index,
            "clip_index": clip_index,
            "parameter": param.name,
            "point_count": len(pts),
        }

    def _clear_clip_envelope(self, track_index, clip_index, device_index, parameter_index):
        clip = self._get_clip(track_index, clip_index)
        device = self._get_device(track_index, device_index)
        if parameter_index < 0 or parameter_index >= len(device.parameters):
            raise IndexError("Parameter index out of range")
        param = device.parameters[parameter_index]
        clip.clear_envelope(param)
        return {"track_index": track_index, "clip_index": clip_index, "parameter": param.name}

    # ── Cue points / groove / scale / master & returns implementations ────────

    def _get_cue_points(self):
        cues = []
        for i, cue in enumerate(self._song.cue_points):
            cues.append({"index": i, "name": cue.name, "time": cue.time})
        return {"cue_count": len(cues), "cue_points": cues}

    def _jump_to_next_cue(self):
        self._song.jump_to_next_cue()
        return {"current_song_time": self._song.current_song_time}

    def _jump_to_prev_cue(self):
        self._song.jump_to_prev_cue()
        return {"current_song_time": self._song.current_song_time}

    def _set_or_delete_cue(self):
        self._song.set_or_delete_cue()
        return {"cue_count": len(self._song.cue_points)}

    def _create_locator(self, time_beats, name=None):
        """Create (or rename) the locator at ``time_beats``, without the playhead race.

        ``set_or_delete_cue`` acts at the playhead Live had at the start of the
        tick, so moving the playhead and toggling in one go marks the old spot
        (or deletes a locator there). This moves the playhead, waits until Live
        reports it at the target, toggles, waits for the new cue to appear,
        names it, and puts the playhead back. A locator already at the target
        is renamed instead of toggled, so this never deletes one.
        """
        target = _finite_number(time_beats, "time", 0.0, 1e7)
        if name is not None and (not isinstance(name, str) or len(name) > 256):
            raise ValueError("Locator name must be a string of at most 256 characters")
        song = self._song
        if song.is_playing:
            raise ValueError("Stop playback before creating a locator (the playhead moves)")

        def at_target(cue):
            return abs(cue.time - target) < 1e-3

        existing = [cue for cue in song.cue_points if at_target(cue)]
        if len(existing) > 1:
            raise ValueError("Several locators already sit at beat %g" % target)
        if existing:
            if name is not None:
                existing[0].name = name
            return {"time": existing[0].time, "name": existing[0].name, "created": False}

        original_time = float(song.current_song_time)
        before = list(song.cue_points)
        progress = {"toggled": False}

        def step():
            if song.is_playing:
                raise RuntimeError("Playback started while creating the locator")
            if not progress["toggled"]:
                if abs(song.current_song_time - target) >= 1e-3:
                    return _WAIT
                if any(at_target(cue) for cue in song.cue_points):
                    raise RuntimeError("A locator appeared at beat %g meanwhile" % target)
                song.set_or_delete_cue()
                progress["toggled"] = True
                return _WAIT
            new = [
                cue
                for cue in song.cue_points
                if at_target(cue) and all(cue is not b for b in before)
            ]
            if not new:
                return _WAIT
            if len(new) > 1:
                raise RuntimeError("Cannot tell which new locator is ours")
            if name is not None:
                new[0].name = name
            return {"time": new[0].time, "name": new[0].name, "created": True}

        def cleanup(_failed):
            # Only move the playhead back if nobody else has moved it.
            if not song.is_playing and abs(song.current_song_time - target) < 1e-3:
                song.current_song_time = original_time

        song.current_song_time = target
        return _Deferred(step, cleanup)

    def _set_groove_amount(self, amount):
        self._song.groove_amount = float(amount)
        return {"groove_amount": self._song.groove_amount}

    def _set_swing_amount(self, amount):
        self._song.swing_amount = float(amount)
        return {"swing_amount": self._song.swing_amount}

    def _set_scale(self, scale_name, root_note, scale_mode):
        if scale_name is not None:
            self._song.scale_name = scale_name
        if root_note is not None:
            self._song.root_note = int(root_note)
        if scale_mode is not None:
            self._song.scale_mode = bool(scale_mode)
        return {
            "scale_name": self._song.scale_name,
            "root_note": self._song.root_note,
            "scale_mode": self._song.scale_mode,
        }

    def _set_master_volume(self, value):
        self._song.master_track.mixer_device.volume.value = float(value)
        return {"volume": self._song.master_track.mixer_device.volume.value}

    def _set_master_pan(self, pan):
        self._song.master_track.mixer_device.panning.value = float(pan)
        return {"panning": self._song.master_track.mixer_device.panning.value}

    def _get_return_track(self, return_index):
        returns = self._song.return_tracks
        if return_index < 0 or return_index >= len(returns):
            raise IndexError("Return track index out of range")
        return returns[return_index]

    def _set_return_volume(self, return_index, value):
        track = self._get_return_track(return_index)
        track.mixer_device.volume.value = float(value)
        return {"return_index": return_index, "volume": track.mixer_device.volume.value}

    def _set_return_pan(self, return_index, pan):
        track = self._get_return_track(return_index)
        track.mixer_device.panning.value = float(pan)
        return {"return_index": return_index, "panning": track.mixer_device.panning.value}

    def _delete_arrangement_range(self, track_index, start_time, end_time):
        """Delete every arrangement clip overlapping [start_time, end_time).

        Arrangement editing was write-only: clips could be created and
        duplicated but never removed, so any structural mistake was permanent
        without going into the GUI by hand. Live exposes Track.delete_clip for
        exactly this.
        """
        track = self._get_track(track_index)
        start = float(start_time)
        end = float(end_time)
        doomed = []
        for clip in track.arrangement_clips:
            # Overlap test, not containment: a clip straddling the boundary
            # still has to go or the hole is not clean.
            if clip.start_time < end and clip.end_time > start:
                doomed.append(clip)
        deleted = []
        for clip in doomed:
            deleted.append({"start_time": clip.start_time, "end_time": clip.end_time})
            track.delete_clip(clip)
        return {
            "track_index": track_index,
            "start_time": start,
            "end_time": end,
            "deleted_count": len(deleted),
            "deleted": deleted,
        }

    def _song_tempo_parameter(self):
        """The Song Tempo as an automatable DeviceParameter.

        Tempo looks like a plain Song property, but the MAIN track's mixer
        device also exposes it as a real DeviceParameter ("MainTrack only:
        Const access to the Song's Tempo"). That distinction is the whole
        difference between "tempo cannot be automated through the API" and
        this method: because it is a DeviceParameter, it can be the target of
        Clip.create_automation_envelope like any knob.
        """
        mixer = self._song.master_track.mixer_device
        param = getattr(mixer, "song_tempo", None)
        if param is None:
            raise Exception(
                "This Live version does not expose master_track.mixer_device.song_tempo"
            )
        return param

    def _set_clip_tempo_envelope(self, track_index, clip_index, points):
        """Write a tempo automation envelope into a clip.

        Envelopes are per-clip, so the clip carrying this becomes the thing
        that drives song tempo while it plays. Put it on an arrangement clip
        spanning the region whose tempo should move.
        """
        clip = self._get_clip(track_index, clip_index)
        param = self._song_tempo_parameter()
        clip.clear_envelope(param)
        envelope = clip.create_automation_envelope(param)
        pts = list(points)
        for i, point in enumerate(pts):
            time = float(point.get("time", 0.0))
            value = float(point.get("value", 120.0))
            if i + 1 < len(pts):
                length = float(pts[i + 1].get("time", time)) - time
            else:
                length = max(0.0, clip.length - time)
            envelope.insert_step(time, length, value)
        return {
            "track_index": track_index,
            "clip_index": clip_index,
            "parameter": param.name,
            "min": param.min,
            "max": param.max,
            "point_count": len(pts),
        }

    def _get_return_tracks(self):
        """List the return tracks with their mixer state and devices."""
        returns = []
        for index, track in enumerate(self._song.return_tracks):
            devices = []
            for device_index, device in enumerate(track.devices):
                devices.append(
                    {
                        "index": device_index,
                        "name": device.name,
                        "class_name": device.class_name,
                        "type": self._get_device_type(device),
                    }
                )
            returns.append(
                {
                    "index": index,
                    "name": track.name,
                    "volume": track.mixer_device.volume.value,
                    "panning": track.mixer_device.panning.value,
                    "mute": track.mute,
                    "devices": devices,
                }
            )
        return {"return_track_count": len(returns), "return_tracks": returns}

    # ── Track routing / grouping implementations ──────────────────────────────

    def _get_track_routing(self, track_index):
        track = self._get_track(track_index)
        return {
            "track_index": track_index,
            "current_input": track.input_routing_type.display_name,
            "current_output": track.output_routing_type.display_name,
            "available_inputs": [rt.display_name for rt in track.available_input_routing_types],
            "available_outputs": [rt.display_name for rt in track.available_output_routing_types],
            # A group track has no monitoring state: Live raises on the read
            # (with a message about Main and Return tracks).
            "monitoring_state": self._safe_monitoring_state(track),
            "is_group": bool(getattr(track, "is_foldable", False)),
        }

    @staticmethod
    def _safe_monitoring_state(track):
        try:
            return track.current_monitoring_state
        except (AttributeError, RuntimeError):
            return None

    def _set_track_input_routing(self, track_index, routing_name):
        track = self._get_track(track_index)
        for routing in track.available_input_routing_types:
            if routing.display_name == routing_name:
                track.input_routing_type = routing
                return {"track_index": track_index, "input_routing": routing.display_name}
        raise Exception("Input routing '%s' not found" % routing_name)

    def _set_track_output_routing(self, track_index, routing_name):
        track = self._get_track(track_index)
        for routing in track.available_output_routing_types:
            if routing.display_name == routing_name:
                track.output_routing_type = routing
                return {"track_index": track_index, "output_routing": routing.display_name}
        raise Exception("Output routing '%s' not found" % routing_name)

    def _set_track_monitoring(self, track_index, state):
        track = self._get_track(track_index)
        if getattr(track, "is_foldable", False):
            raise ValueError(
                "Track %d is a group track; group tracks have no monitoring state" % track_index
            )
        track.current_monitoring_state = int(state)
        return {"track_index": track_index, "monitoring_state": track.current_monitoring_state}

    def _set_group_fold(self, track_index, folded):
        track = self._get_track(track_index)
        if not track.is_foldable:
            raise Exception("Track %d is not a group track" % track_index)
        track.fold_state = bool(folded)
        return {"track_index": track_index, "fold_state": track.fold_state}

    # ── Capability discovery / observability implementations ──────────────────

    def _get_capabilities(self):
        """Report the command set this installed Remote Script actually handles."""
        result = {
            "version": REMOTE_SCRIPT_VERSION,
            "commands": sorted(self._get_command_handlers().keys()),
        }
        try:
            app = self.application()
            result["live_version"] = "%d.%d.%d" % (
                app.get_major_version(),
                app.get_minor_version(),
                app.get_bugfix_version(),
            )
            # "Intro", "Standard", "Suite", ...: Intro lacks devices such as
            # EQ Eight and Glue Compressor.
            result["edition"] = app.get_variant()
        except Exception as e:
            self.log_message("Live version not readable: " + str(e))
        return result

    def _introspect_api(self):
        """Dump the Live API this build exposes, for the coverage audit.

        Read-only reflection (see ``_introspect_live_api``); the version lets
        snapshots from different Live releases be diffed.
        """
        import sys

        import Live

        app = Live.Application.get_application()
        live_version = "%d.%d.%d" % (
            app.get_major_version(),
            app.get_minor_version(),
            app.get_bugfix_version(),
        )
        return dict(
            _introspect_live_api(Live),
            live_version=live_version,
            python_version="%d.%d.%d" % tuple(sys.version_info[:3]),
            remote_script_version=REMOTE_SCRIPT_VERSION,
        )

    def _lom_roots(self):
        roots = {"song": self._song, "application": self.application()}
        for key, obj in self._lom_vars.items():
            roots["$" + key] = obj
        return roots

    def _lom_arg(self, arg):
        """``{"lom": path}`` is the Live object at ``path``; anything else is itself."""
        if isinstance(arg, dict) and set(arg) == {"lom"}:
            return _resolve_lom_path(self._lom_roots(), arg["lom"])[2]
        return arg

    def _lom_get(self, path):
        """Read one Live API path (no calls, no writes)."""
        _parent, _name, value = _resolve_lom_path(self._lom_roots(), path)
        if callable(value) and not isinstance(value, type):
            raise TypeError("%s is a method; use lom_invoke to call it" % path)
        return {"path": path, "value": _lom_value(value)}

    def _lom_invoke(self, path, args, value, has_value, store_as=None):
        """Set a property (when ``value`` is given) or call a method at ``path``.

        Arguments written ``{"lom": path}`` are resolved to Live objects. With
        ``store_as``, the call's result is kept so later paths can start from
        ``$<store_as>`` (an envelope returned by ``automation_envelope``, say).
        Runs in its own undo step like every modifying command.
        """
        parent, name, target = _resolve_lom_path(self._lom_roots(), path)
        if has_value:
            if parent is None:
                raise ValueError("Cannot assign to a root")
            setattr(parent, name, self._lom_arg(value))
            return {"path": path, "value": _lom_value(getattr(parent, name))}
        if not callable(target):
            raise TypeError("%s is not callable; pass a value to set it" % path)
        result = target(*[self._lom_arg(a) for a in args])
        if store_as:
            if not str(store_as).isidentifier():
                raise ValueError("store_as must be an identifier")
            self._lom_vars[str(store_as)] = result
        return {"path": path, "result": _lom_value(result)}

    def _get_meters(self):
        """Per-track and master output/input meter levels (peak, 0.0-1.0)."""

        def track_meter(track):
            return {
                "output_left": self._safe_song_property_of(track, "output_meter_left", 0.0),
                "output_right": self._safe_song_property_of(track, "output_meter_right", 0.0),
                "output_level": self._safe_song_property_of(track, "output_meter_level", 0.0),
                "input_level": self._safe_song_property_of(track, "input_meter_level", 0.0),
            }

        tracks = []
        for i, track in enumerate(self._song.tracks):
            meter = track_meter(track)
            meter["index"] = i
            meter["name"] = track.name
            tracks.append(meter)
        return {"tracks": tracks, "master": track_meter(self._song.master_track)}

    def _record_resample(
        self,
        track_index,
        clip_index,
        start_playback=True,
        record_length_beats=None,
        quantize_start=True,
        start_quantum_bars=None,
    ):
        """Start recording Live's master output ("Resampling") into a session slot.

        Two mechanisms, chosen by ``record_length_beats``:

        * **Phase-locked (when a length is given)** — the accurate path. The
          start is quantized to ``start_quantum_bars`` (default 1) so repeated
          captures begin at the same phase, and Live records an *exact*
          ``record_length_beats`` via ``trigger_session_record`` — the recorded
          region is defined by Live's timeline, not the client's wall-clock, so
          it's deterministic and jitter-free. Only the target track is armed
          (others are temporarily disarmed and restored), so session record
          captures nothing else. NOTE: the quantum must be a multiple of the
          *loop* length, else a short capture can start on different bars of the
          loop and give bimodal results — pass a larger start_quantum_bars, or
          capture several loop passes (>= 32 beats), which averages it out.
        * **Free-run fallback (length omitted)** — routes, arms, and fires the
          empty slot immediately with quantization disabled; the client stops it
          by wall-clock. Kept for callers that don't specify a length.

        Either way the wait happens on the client side; this must not block
        Live's main thread for the record duration.
        """
        track = self._get_track(track_index)

        clip_slot = self._get_clip_slot(track_index, clip_index)
        if clip_slot.has_clip:
            raise Exception("Clip slot already has a clip; pick an empty slot to record into")

        resampling = None
        for routing in track.available_input_routing_types:
            if routing.display_name == "Resampling":
                resampling = routing
                break
        if resampling is None:
            raise Exception("'Resampling' input routing not available on track %d" % track_index)

        phase_locked = record_length_beats is not None

        # Snapshot everything we're about to change so stop_resample can put the
        # track (and transport) back exactly as we found it. We hold BOTH the
        # routing-type object and its display name: Live validates an assignment
        # to input_routing_type against the *current* available_input_routing_types
        # list, so a held object may be rejected even when the same routing is
        # still available — restoring by re-resolving the name from that list is
        # more robust. The object is kept only as a fallback.
        self._resample_state = {
            "track_index": track_index,
            "input_routing_type": track.input_routing_type,
            "input_routing_name": track.input_routing_type.display_name,
            "monitoring_state": track.current_monitoring_state,
            "arm": self._safe_arm(track),
            "clip_trigger_quantization": self._song.clip_trigger_quantization,
            "other_armed": [],
            "highlighted_clip_slot": None,
        }

        # Route to Resampling FIRST. A track set to "No Input" reports
        # can_be_armed == False until it has an input routing, so the arm-capable
        # check must come *after* this assignment or such tracks are wrongly
        # rejected. If it still can't be armed, put the routing back before bailing.
        track.input_routing_type = resampling
        if not track.can_be_armed:
            try:
                track.input_routing_type = self._resample_state["input_routing_type"]
            except Exception:
                pass
            self._resample_state = None
            raise Exception("Track %d cannot be armed" % track_index)

        # From here on the track is already re-routed. Any failure must put it
        # back, or the set is left on Resampling with monitoring and trigger
        # quantization changed and other tracks disarmed (stop_resample only
        # runs after a successful start).
        try:
            return self._start_resample(
                track,
                track_index,
                clip_slot,
                clip_index,
                phase_locked,
                start_playback,
                record_length_beats,
                quantize_start,
                start_quantum_bars,
            )
        except Exception:
            state = self._resample_state
            self._resample_state = None
            if state:
                self._restore_resample_state(track, state)
            raise

    def _start_resample(
        self,
        track,
        track_index,
        clip_slot,
        clip_index,
        phase_locked,
        start_playback,
        record_length_beats,
        quantize_start,
        start_quantum_bars,
    ):
        """The part of record_resample that runs after the routing switch."""
        state = self._resample_state
        assert state is not None  # set by _record_resample just before this call
        # Monitor Off (0=In, 1=Auto, 2=Off) avoids a resampling feedback loop.
        try:
            track.current_monitoring_state = 2
        except Exception as e:
            self.log_message("Could not set monitoring off: " + str(e))

        from Live.Song import Quantization

        # Live only offers these bar quanta; map bars -> enum value.
        bars_to_q = {
            1: Quantization.q_bar,
            2: Quantization.q_2_bars,
            4: Quantization.q_4_bars,
            8: Quantization.q_8_bars,
        }
        start_quantum_bars_eff = 0
        beats_per_bar = self._song.signature_numerator * 4.0 / self._song.signature_denominator

        if phase_locked:
            # Quantize the start so every capture begins at the same phase.
            # IMPORTANT: the quantum must be a multiple of the LOOP length or a
            # short capture can start on different bars of the loop (bimodal
            # results). Caller picks start_quantum_bars to match their loop;
            # default is 1 bar. record_length gives the exact length, so a large
            # quantum no longer bloats the recording — it only delays the start.
            try:
                if not quantize_start:
                    self._song.clip_trigger_quantization = Quantization.q_no_q  # type: ignore
                    start_quantum_bars_eff = 0
                else:
                    want = int(start_quantum_bars) if start_quantum_bars else 1
                    # Snap to the nearest supported bar quantum (1, 2, 4, 8).
                    bars = min(bars_to_q.keys(), key=lambda b: (abs(b - want), b))
                    self._song.clip_trigger_quantization = bars_to_q[bars]  # type: ignore
                    start_quantum_bars_eff = bars
            except Exception as e:
                self.log_message("Could not set trigger quantization: " + str(e))

            # trigger_session_record records into EVERY armed track's slot in the
            # highlighted scene. Disarm all others so only our resample lands.
            for i, other in enumerate(self._song.tracks):
                if i != track_index and self._safe_arm(other):
                    state["other_armed"].append(i)
                    try:
                        other.arm = False
                    except Exception:
                        pass
            track.arm = True

            # Point session record at our slot (sets the highlighted scene/track).
            try:
                view = self._song.view
                state["highlighted_clip_slot"] = view.highlighted_clip_slot
                view.highlighted_clip_slot = clip_slot
            except Exception as e:
                self.log_message("Could not set highlighted clip slot: " + str(e))

            if start_playback and not self._song.is_playing:
                self._song.start_playing()

            # Live records exactly this many beats, then auto-stops.
            self._song.trigger_session_record(float(record_length_beats))
            return {
                "recording": True,
                "phase_locked": True,
                "record_length_beats": float(record_length_beats),
                "quantized": bool(quantize_start),
                "start_quantum_bars": start_quantum_bars_eff,
                "start_quantum_beats": start_quantum_bars_eff * beats_per_bar,
                "tempo": self._song.tempo,
                "track_index": track_index,
                "clip_index": clip_index,
            }

        # --- Free-run fallback: fire the slot, client stops by wall-clock. ---
        # Disable quantization so the fired region isn't snapped out to bars.
        try:
            # Stub bug: q_no_q is typed as int, not Quantization (an int subclass).
            self._song.clip_trigger_quantization = Quantization.q_no_q  # type: ignore
        except Exception as e:
            self.log_message("Could not disable trigger quantization: " + str(e))

        track.arm = True
        if start_playback and not self._song.is_playing:
            self._song.start_playing()
        clip_slot.fire()
        return {
            "recording": True,
            "phase_locked": False,
            "tempo": self._song.tempo,
            "track_index": track_index,
            "clip_index": clip_index,
        }

    def _stop_resample(self, track_index, clip_index):
        """Stop a resampling recording and restore the state record_resample changed.

        In phase-locked mode Live has usually auto-stopped the recording after
        the exact ``record_length`` already; this call finalizes and restores.
        Puts input routing, monitoring, arm (of the target AND any tracks we
        temporarily disarmed), the highlighted clip slot, and the global trigger
        quantization back to their pre-capture values. Restoring arm to its
        original (usually off) state is what prevents a later set_session_record
        from silently recording into this track.
        """
        clip_slot = self._get_clip_slot(track_index, clip_index)
        # Defensively end any still-running session record before finalizing, so
        # the clip closes cleanly even if the client called stop early.
        try:
            if self._song.session_record_status != 0:
                self._song.session_record = False
        except Exception:
            pass
        clip_slot.stop()
        result = {"stopped": True, "track_index": track_index, "clip_index": clip_index}

        state = getattr(self, "_resample_state", None)
        if state and state.get("track_index") == track_index:
            track = self._get_track(track_index)
            result["input_routing_intended"] = state.get("input_routing_name")
            result["routing_restored"] = self._restore_resample_state(track, state)
            self._resample_state = None

        if clip_slot.has_clip and getattr(clip_slot.clip, "is_audio_clip", False):
            result["file_path"] = getattr(clip_slot.clip, "file_path", "")
        return result

    def _restore_resample_state(self, track, state):
        """Put back what record_resample changed. Returns whether routing came back."""
        # Restore input routing: prefer a fresh object re-resolved by name
        # from the CURRENT available list (Live rejects stale/foreign
        # objects), then fall back to the held object. Some routings (e.g.
        # "Ext. In" with no enabled audio input) simply aren't in the list
        # and cannot be restored via the API — report that instead of
        # failing silently.
        wanted_name = state.get("input_routing_name")
        routing_restored = False
        fresh = None
        for routing in track.available_input_routing_types:
            if routing.display_name == wanted_name:
                fresh = routing
                break
        for candidate in (fresh, state.get("input_routing_type")):
            if candidate is None:
                continue
            try:
                track.input_routing_type = candidate
                routing_restored = True
                break
            except Exception as e:
                self.log_message("Could not restore input routing: " + str(e))
        if not routing_restored:
            self.log_message(
                "Input routing '%s' could not be restored (not selectable); "
                "left on Resampling" % wanted_name
            )
        for target, attr, key in (
            (track, "current_monitoring_state", "monitoring_state"),
            (track, "arm", "arm"),
            (self._song, "clip_trigger_quantization", "clip_trigger_quantization"),
        ):
            try:
                setattr(target, attr, state[key])
            except Exception as e:
                self.log_message("Could not restore %s: %s" % (attr, str(e)))

        # Re-arm any tracks phase-locked mode temporarily disarmed.
        for i in state.get("other_armed", []):
            try:
                self._song.tracks[i].arm = True
            except Exception:
                pass

        # Restore the previously-highlighted clip slot (selection).
        prev_slot = state.get("highlighted_clip_slot")
        if prev_slot is not None:
            try:
                self._song.view.highlighted_clip_slot = prev_slot
            except Exception:
                pass
        return routing_restored

    def _get_clip_file_path(self, track_index, clip_index):
        """Return the on-disk sample path of an audio clip (e.g. a resampling).

        This is the bridge that lets the MCP server pick a recorded clip up off
        disk and analyze it. ``file_path`` is empty while a clip is still
        recording or for MIDI clips.
        """
        # session_record_status (0=off, 1=on, 2=transition) lets a client poll a
        # phase-locked capture: it goes 2 -> 1 -> 0 as the recording waits for
        # the quantized start, records, then auto-stops.
        try:
            srs = int(self._song.session_record_status)
        except Exception:
            srs = 0
        clip_slot = self._get_clip_slot(track_index, clip_index)
        if not clip_slot.has_clip:
            return {
                "track_index": track_index,
                "clip_index": clip_index,
                "file_path": "",
                "session_record_status": srs,
            }
        clip = clip_slot.clip
        is_audio = getattr(clip, "is_audio_clip", False)
        return {
            "track_index": track_index,
            "clip_index": clip_index,
            "file_path": getattr(clip, "file_path", "") if is_audio else "",
            "is_audio_clip": is_audio,
            "is_recording": getattr(clip, "is_recording", False),
            "length": clip.length,
            "session_record_status": srs,
        }

    def _get_transport_state(self):
        song = self._song
        tracks = []
        for i, track in enumerate(song.tracks):
            tracks.append(
                {
                    "index": i,
                    "playing_slot_index": self._safe_song_property_of(
                        track, "playing_slot_index", -1
                    ),
                    "fired_slot_index": self._safe_song_property_of(track, "fired_slot_index", -1),
                    "back_to_arranger": bool(
                        self._safe_song_property_of(track, "back_to_arranger", False)
                    ),
                }
            )
        return {
            "is_playing": self._safe_song_property("is_playing", bool, False),
            "current_song_time": self._safe_song_property("current_song_time", float, 0.0),
            # bars.beats.sixteenths.ticks as Live shows it, and where
            # start_playback(from_start_marker=True) would start.
            "position": self._beats_song_time(),
            "start_marker": self._safe_song_property("start_time", float, 0.0),
            "song_length": self._safe_song_property("song_length", float, 0.0),
            # True after a Session clip was launched: Arrangement clips stay
            # silent until back_to_arrangement.
            "back_to_arranger": self._safe_song_property("back_to_arranger", bool, False),
            "can_undo": self._safe_song_property("can_undo", bool, False),
            "can_redo": self._safe_song_property("can_redo", bool, False),
            "tempo": song.tempo,
            "signature_numerator": song.signature_numerator,
            "signature_denominator": song.signature_denominator,
            "loop": self._safe_song_property("loop", bool, False),
            "loop_start": self._safe_song_property("loop_start", float, 0.0),
            "loop_length": self._safe_song_property("loop_length", float, 0.0),
            "record_mode": self._safe_song_property("record_mode", bool, False),
            "session_record": self._safe_song_property("session_record", bool, False),
            "metronome": self._safe_song_property("metronome", bool, False),
            "clip_trigger_quantization": int(
                self._safe_song_property("clip_trigger_quantization", int, 0)
            ),
            # Exposed so groove/swing can be snapshotted and restored — both are
            # global song properties (swing_amount 0..1, groove_amount 0..1).
            "swing_amount": self._safe_song_property("swing_amount", float, 0.0),
            "groove_amount": self._safe_song_property("groove_amount", float, 0.0),
            "tracks": tracks,
        }

    def _get_scale(self):
        return {
            "scale_name": self._safe_song_property("scale_name", str, ""),
            "root_note": self._safe_song_property("root_note", int, 0),
            "scale_mode": self._safe_song_property("scale_mode", bool, False),
        }

    def _get_selection(self):
        view = self._song.view
        track_index = None
        for i, track in enumerate(self._song.tracks):
            if track == view.selected_track:
                track_index = i
                break
        scene_index = None
        for i, scene in enumerate(self._song.scenes):
            if scene == view.selected_scene:
                scene_index = i
                break
        selected_device = None
        try:
            device = view.selected_track.view.selected_device
            selected_device = device.name if device is not None else None
        except (AttributeError, RuntimeError):
            pass
        parameter = view.selected_parameter
        selected_parameter = None
        if parameter is not None:
            owner = getattr(parameter, "canonical_parent", None)
            selected_parameter = {
                "name": parameter.name,
                "value": parameter.value,
                "display_value": parameter.str_for_value(parameter.value),
                "device": getattr(owner, "name", None),
            }
        appointed = self._song.appointed_device
        detail_clip = view.detail_clip
        return {
            "selected_track_index": track_index,
            "selected_track_name": getattr(view.selected_track, "name", None),
            "selected_scene_index": scene_index,
            "selected_device": selected_device,
            "selected_parameter": selected_parameter,
            "appointed_device": appointed.name if appointed is not None else None,
            "detail_clip": detail_clip.name if detail_clip is not None else None,
            "focused_view": self._safe_song_property_of(
                self.application().view, "focused_document_view", None
            ),
        }

    # ── Live API additions (docs/live-api/findings-12.4.16.md) ────────────────

    def _beats_song_time(self):
        """The playhead as Live writes it: "bars.beats.sixteenths.ticks"."""
        try:
            t = self._song.get_current_beats_song_time()
            return "%d.%d.%d.%d" % (t.bars, t.beats, t.sub_division, t.ticks)
        except (AttributeError, RuntimeError):
            return None

    def _back_to_arrangement(self):
        """Press "Back to Arrangement".

        Launching a Session clip latches each track it plays on to the Session;
        while latched, that track's Arrangement clips stay silent, and stopping
        clips or the transport does not unlatch it. Waits until Live applies it.
        """
        song = self._song
        was_latched = bool(song.back_to_arranger)
        song.back_to_arranger = False

        def settled():
            if song.back_to_arranger:
                return _WAIT
            still = [
                i
                for i, track in enumerate(song.tracks)
                if self._safe_song_property_of(track, "back_to_arranger", False)
            ]
            return {
                "back_to_arranger": False,
                "was_latched": was_latched,
                "tracks_still_latched": still,
            }

        return _Deferred(settled)

    def _chain_container(self, track_index, track_type="track", chain_path=None):
        """A track, or a rack chain inside it, that can hold devices.

        ``chain_path`` alternates device and chain indices and ends on a chain:
        ``[2, 0]`` is the first chain of the track's third device. Empty or
        None is the track itself.
        """
        container = self._get_any_track(track_index, track_type)
        path = list(chain_path or [])
        if len(path) % 2:
            raise ValueError(
                "chain_path must alternate device and chain indices and end on a "
                "chain, e.g. [2, 0]; got %r" % (chain_path,)
            )
        for depth in range(0, len(path), 2):
            device_index, chain_index = path[depth], path[depth + 1]
            for step in (device_index, chain_index):
                if isinstance(step, bool) or not isinstance(step, int):
                    raise TypeError("chain_path entries must be integers, got %r" % (step,))
            devices = container.devices
            if device_index < 0 or device_index >= len(devices):
                raise IndexError(
                    "Device index %d out of range (%d devices)" % (device_index, len(devices))
                )
            device = devices[device_index]
            if not getattr(device, "can_have_chains", False):
                raise ValueError("Device '%s' is not a rack; it has no chains" % device.name)
            chains = getattr(device, "chains")
            if chain_index < 0 or chain_index >= len(chains):
                raise IndexError(
                    "Chain index %d out of range on '%s' (%d chains)"
                    % (chain_index, device.name, len(chains))
                )
            container = chains[chain_index]
        return container

    def _insert_device(
        self, track_index, device_name, index=-1, track_type="track", chain_path=None
    ):
        """Insert one of Live's built-in devices by name, without the browser."""
        name = str(device_name or "").strip()
        if not name:
            raise ValueError("device_name is required, e.g. 'Reverb' or 'Drift'")
        container = self._chain_container(track_index, track_type, chain_path)
        count = len(container.devices)
        index = int(index)
        if index != -1 and not 0 <= index <= count:
            raise IndexError("index must be -1 (the end) or 0..%d, got %d" % (count, index))
        before = list(container.devices)
        try:
            inserted = container.insert_device(name, index)
        except Exception as e:
            if "not available" not in str(e):
                raise
            edition = None
            try:
                edition = self.application().get_variant()
            except Exception:
                pass
            raise RuntimeError(
                "%s Use the name Live shows for a built-in device (plug-ins and "
                "presets go through load_instrument_or_effect)%s."
                % (str(e), "; this Live is %s" % edition if edition else "")
            )
        # Live may not put it where asked: an instrument goes before the
        # effects whatever the index. Find it rather than assume.
        devices = list(container.devices)
        new_index = None
        for i, device in enumerate(devices):
            if device == inserted:
                new_index = i
                break
        if new_index is None:
            new_index = next(
                (i for i, d in enumerate(devices) if not any(d == b for b in before)), None
            )
        return {
            "inserted": devices[new_index].name if new_index is not None else name,
            "device_index": new_index,
            "devices": self._summarize_devices(devices),
        }

    def _duplicate_device(self, track_index, device_index, track_type="track", device_path=None):
        container, index, device = self._device_container(
            track_index, device_index, track_type, device_path
        )
        container.duplicate_device(index)
        return {
            "duplicated": device.name,
            "new_device_index": index + 1,
            "devices": self._summarize_devices(container.devices),
        }

    def _move_device(
        self,
        track_index,
        device_index,
        target_track_index,
        target_position=-1,
        track_type="track",
        device_path=None,
        target_track_type="track",
        target_chain_path=None,
    ):
        """Move a device within its track, or to another track or rack chain."""
        _, _, device = self._device_container(track_index, device_index, track_type, device_path)
        target = self._chain_container(target_track_index, target_track_type, target_chain_path)
        count = len(target.devices)
        position = count if target_position in (None, -1) else int(target_position)
        if not 0 <= position <= count:
            raise IndexError(
                "target_position must be -1 (the end) or 0..%d, got %d" % (count, position)
            )
        name = device.name
        new_index = self._song.move_device(device, target, position)
        return {
            "moved": name,
            "device_index": new_index,
            "devices": self._summarize_devices(target.devices),
        }

    def _load_sample_file(
        self, track_index, device_index, file_path, track_type="track", device_path=None
    ):
        """Load an audio file from disk into a Simpler (Live 12.4+)."""
        simpler = self._get_simpler(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        path = os.path.abspath(os.path.expanduser(str(file_path or "")))
        if not os.path.isfile(path):
            raise ValueError("No file at %s" % path)
        replace = getattr(simpler, "replace_sample", None)
        if replace is None:
            raise RuntimeError(
                "This Live has no Simpler.replace_sample; it needs Live 12.4 or later"
            )
        replace(path)
        name = os.path.basename(path)

        def loaded():
            sample = getattr(simpler, "sample", None)
            loaded_path = getattr(sample, "file_path", "") if sample is not None else ""
            if not loaded_path or os.path.basename(loaded_path) != name:
                return _WAIT
            return {
                "device": simpler.name,
                "file_path": loaded_path,
                "length": getattr(sample, "length", None),
                "sample_rate": getattr(sample, "sample_rate", None),
            }

        return _Deferred(loaded, max_ticks=100)

    def _data_owner(self, scope, track_index):
        scope = (scope or "song").lower()
        if scope == "song":
            return self._song
        return self._get_any_track(track_index, scope)

    def _set_stored_data(self, key, value, scope="song", track_index=0):
        """Store a JSON value in the Live Set; it is saved with the set."""
        if not key or not isinstance(key, str):
            raise ValueError("key must be a non-empty string")
        text = json.dumps(value)
        if len(text) > 1000000:
            raise ValueError("Value is %d bytes as JSON; the limit is 1,000,000" % len(text))
        self._data_owner(scope, track_index).set_data(_DATA_KEY_PREFIX + key, text)
        return {"key": key, "scope": scope, "bytes": len(text)}

    def _get_stored_data(self, key, scope="song", track_index=0):
        if not key or not isinstance(key, str):
            raise ValueError("key must be a non-empty string")
        text = self._data_owner(scope, track_index).get_data(_DATA_KEY_PREFIX + key, None)
        if text is None:
            return {"key": key, "scope": scope, "found": False, "value": None}
        return {"key": key, "scope": scope, "found": True, "value": json.loads(text)}

    def _get_performance(self):
        app = self.application()
        tracks = []
        for i, track in enumerate(self._song.tracks):
            tracks.append(
                {
                    "index": i,
                    "name": track.name,
                    "performance_impact": self._safe_song_property_of(
                        track, "performance_impact", None
                    ),
                }
            )
        return {
            "average_process_usage": self._safe_song_property_of(
                app, "average_process_usage", None
            ),
            "peak_process_usage": self._safe_song_property_of(app, "peak_process_usage", None),
            "tracks": tracks,
        }

    def _get_clip_info(self, track_index, clip_index):
        """Everything readable about one Session clip."""
        clip = self._get_clip(track_index, clip_index)

        def read(attr, default=None):
            value = self._safe_song_property_of(clip, attr, default)
            return int(value) if isinstance(value, int) and not isinstance(value, bool) else value

        info = {
            "track_index": track_index,
            "clip_index": clip_index,
            "name": clip.name,
            "is_midi_clip": bool(clip.is_midi_clip),
            "is_audio_clip": bool(clip.is_audio_clip),
            "length": clip.length,
            "looping": read("looping"),
            "loop_start": read("loop_start"),
            "loop_end": read("loop_end"),
            "start_marker": read("start_marker"),
            "end_marker": read("end_marker"),
            "signature_numerator": read("signature_numerator"),
            "signature_denominator": read("signature_denominator"),
            "is_playing": read("is_playing"),
            "muted": read("muted"),
            "color_index": read("color_index"),
            "launch_mode": read("launch_mode"),
            "launch_quantization": read("launch_quantization"),
            "legato": read("legato"),
            "velocity_amount": read("velocity_amount"),
            "has_envelopes": read("has_envelopes"),
            # Live 12.4.15+. Read-only here on purpose: writing a clip's scale
            # also changes the Set's scale (use set_scale).
            "root_note": read("root_note"),
            "scale_name": read("scale_name"),
            "scale_mode": read("scale_mode"),
        }
        if clip.is_audio_clip:
            info.update(
                {
                    "file_path": read("file_path"),
                    "warping": read("warping"),
                    "warp_mode": read("warp_mode"),
                    "gain": read("gain"),
                    "gain_display": read("gain_display_string"),
                    "pitch_coarse": read("pitch_coarse"),
                    "pitch_fine": read("pitch_fine"),
                    "sample_length": read("sample_length"),
                    "sample_rate": read("sample_rate"),
                    "warp_markers": self._warp_markers(clip),
                }
            )
        return info

    def _get_clip_envelope(self, track_index, clip_index, device_index, parameter_index):
        """A clip's automation for one device parameter, as breakpoints.

        ``events_in_range`` reports some parameters in their internal unit
        (Track Volume as linear gain: 0.5 on the knob, -14 dB, reads 0.1995),
        so each breakpoint's value is read back with ``value_at_time``, which
        uses the parameter's own scale, the one set_clip_envelope writes.
        Two events at the same time are a jump: the first is the value just
        before it, the second the value from it on. A jump at time 0 reports
        only the value from it on.
        """
        clip = self._get_clip(track_index, clip_index)
        device = self._get_device(track_index, device_index)
        if parameter_index < 0 or parameter_index >= len(device.parameters):
            raise IndexError("Parameter index out of range")
        param = device.parameters[parameter_index]
        result = {
            "track_index": track_index,
            "clip_index": clip_index,
            "device": device.name,
            "parameter": param.name,
            "min": param.min,
            "max": param.max,
        }
        envelope = clip.automation_envelope(param)
        if envelope is None:
            result.update({"has_envelope": False, "events": []})
            return result
        end = max(clip.length, self._safe_song_property_of(clip, "loop_end", 0.0) or 0.0)
        raw = list(envelope.events_in_range(0.0, end))
        events = []
        for i, event in enumerate(raw):
            t = event.time
            # value_at_time at a jump returns the value before it, so read
            # the second event of a jump just after it.
            if i + 1 < len(raw) and raw[i + 1].time == t:
                if t <= 0.0:
                    # Live keeps the parameter's previous value as an event
                    # at 0; nothing plays before the clip start, so skip it.
                    continue
                value = envelope.value_at_time(t - 1e-4)
            elif i > 0 and raw[i - 1].time == t:
                value = envelope.value_at_time(t + 1e-4)
            else:
                value = envelope.value_at_time(t)
            events.append({"time": t, "value": value, "display_value": param.str_for_value(value)})
        result.update({"has_envelope": True, "events": events})
        return result

    def _get_audio_clip(self, track_index, clip_index):
        clip = self._get_clip(track_index, clip_index)
        if not clip.is_audio_clip:
            raise ValueError("Clip '%s' is not an audio clip" % clip.name)
        return clip

    def _warp_markers(self, clip):
        return [{"beat_time": m.beat_time, "sample_time": m.sample_time} for m in clip.warp_markers]

    def _add_warp_marker(self, track_index, clip_index, beat_time, sample_time=None):
        """Add a warp marker. ``sample_time`` is in seconds of audio, like the
        markers Live lists (a 4 s file's end marker is at 4.0). Without it,
        the marker pins the audio that currently plays at ``beat_time``
        (warped clips only)."""
        import Live

        clip = self._get_audio_clip(track_index, clip_index)
        beat_time = _finite_number(beat_time, "beat_time", -1e7, 1e7)
        if sample_time is None:
            if not clip.warping:
                raise ValueError("Clip is not warped; give sample_time")
            # beat_to_sample_time answers in sample frames, not seconds.
            sample_time = clip.beat_to_sample_time(beat_time) / clip.sample_rate
        marker = Live.Clip.WarpMarker(
            sample_time=_finite_number(sample_time, "sample_time", 0.0, 1e12),
            beat_time=beat_time,
        )
        before = len(clip.warp_markers)
        clip.add_warp_marker(marker)
        markers = self._warp_markers(clip)
        return {"added": len(markers) > before, "warp_markers": markers}

    def _remove_warp_marker(self, track_index, clip_index, beat_time):
        clip = self._get_audio_clip(track_index, clip_index)
        before = len(clip.warp_markers)
        clip.remove_warp_marker(_finite_number(beat_time, "beat_time", -1e7, 1e7))
        markers = self._warp_markers(clip)
        return {"removed": len(markers) < before, "warp_markers": markers}

    # ── Event journal: Live's listeners ───────────────────────────────────────

    def _start_event_listeners(self):
        """Listen to the song, its view, and every track (main thread only)."""
        song = self._song
        for prop in _SONG_EVENTS:
            self._listen(self._song_listeners, song, prop, "song." + prop)
        for prop in _VIEW_EVENTS:
            self._listen(self._song_listeners, song.view, prop, "view." + prop)
        self._bind_track_listeners()

    def _listen(self, bucket, subject, prop, kind, key=None, extra=None, after=None):
        """Record ``subject.prop``'s new value under ``kind`` when Live reports it."""
        add = getattr(subject, "add_%s_listener" % prop, None)
        if add is None:
            return
        key = key or kind
        extra = extra or {}

        def changed():
            try:
                value = _event_value(getattr(subject, prop))
            except Exception:
                value = None  # e.g. "arm" on a group track raises
            event = {"kind": kind, "value": value}
            event.update(extra)
            self._events.record(key, event)
            if after is not None:
                after()

        try:
            add(changed)
            bucket.append((subject, prop, changed))
        except Exception as e:
            self.log_message("Could not listen to %s: %s" % (key, e))

    def _bind_track_listeners(self):
        self._track_rebind_pending = False
        self._remove_listeners(self._track_listeners)
        for i, track in enumerate(self._song.tracks):
            extra = {"track_index": i, "track_name": track.name}
            for prop in _TRACK_EVENTS:
                if prop == "arm" and not getattr(track, "can_be_armed", False):
                    continue
                self._listen(
                    self._track_listeners,
                    track,
                    prop,
                    "track." + prop,
                    key="track[%d].%s" % (i, prop),
                    extra=extra,
                )
            mixer = track.mixer_device
            for prop in _MIXER_EVENTS:
                param = getattr(mixer, prop, None)
                if param is not None:
                    self._listen(
                        self._track_listeners,
                        param,
                        "value",
                        "track." + prop,
                        key="track[%d].%s" % (i, prop),
                        extra=extra,
                    )
        # Track indices in the events above are only right until the track
        # list changes, so rebind then (on the next tick: listeners shouldn't
        # be changed from inside a notification).
        self._listen(
            self._track_listeners,
            self._song,
            "tracks",
            "song.tracks",
            after=self._schedule_track_rebind,
        )

    def _schedule_track_rebind(self):
        if self._track_rebind_pending:
            return
        self._track_rebind_pending = True
        self.schedule_message(1, self._bind_track_listeners)

    def _remove_listeners(self, bucket):
        while bucket:
            subject, prop, callback = bucket.pop()
            try:
                remove = getattr(subject, "remove_%s_listener" % prop)
                has = getattr(subject, "%s_has_listener" % prop)
                if has(callback):
                    remove(callback)
            except Exception:
                pass  # the subject (a deleted track) is gone already

    def _safe_song_property_of(self, obj, attr, default):
        """Like _safe_song_property but for an arbitrary object (track, etc.)."""
        try:
            return getattr(obj, attr)
        except (AttributeError, TypeError, ValueError, RuntimeError):
            return default

    # ── Simpler sample-range / warp implementations ───────────────────────────

    def _set_simpler_sample_range(
        self, track_index, device_index, start, end, track_type="track", device_path=None
    ):
        simpler = self._get_simpler(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        sample = getattr(simpler, "sample", None)
        if sample is None:
            raise Exception("Simpler has no sample loaded")
        sample.start_marker = int(start)
        sample.end_marker = int(end)
        return {
            "device_index": device_index,
            "start_marker": sample.start_marker,
            "end_marker": sample.end_marker,
        }

    def _set_simpler_warp(
        self, track_index, device_index, warping, warp_mode, track_type="track", device_path=None
    ):
        simpler = self._get_simpler(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        sample = getattr(simpler, "sample", None)
        if sample is None:
            raise Exception("Simpler has no sample loaded")
        sample.warping = bool(warping)
        if warp_mode is not None:
            sample.warp_mode = type(sample.warp_mode)(int(warp_mode))
        return {"device_index": device_index, "warping": sample.warping}

    # ── Selective note-editing implementations ────────────────────────────────

    def _remove_notes_range(
        self, track_index, clip_index, from_pitch, pitch_span, from_time, time_span
    ):
        clip = self._get_clip(track_index, clip_index)
        if not clip.is_midi_clip:
            raise Exception("Clip is not a MIDI clip")
        span = float(clip.length) if time_span is None else float(time_span)
        clip.remove_notes_extended(int(from_pitch), int(pitch_span), float(from_time), span)
        return {"track_index": track_index, "clip_index": clip_index, "removed_range": True}

    def _transpose_clip_notes(
        self, track_index, clip_index, semitones, from_pitch, pitch_span, from_time, time_span
    ):
        from Live.Clip import MidiNoteSpecification

        clip = self._get_clip(track_index, clip_index)
        if not clip.is_midi_clip:
            raise Exception("Clip is not a MIDI clip")
        fp = int(from_pitch)
        ps = int(pitch_span)
        ft = float(from_time)
        ts = float(clip.length) if time_span is None else float(time_span)
        shift = int(semitones)
        specs = []
        for note in clip.get_notes_extended(fp, ps, ft, ts):
            new_pitch = max(0, min(127, int(note.pitch) + shift))
            specs.append(
                MidiNoteSpecification(
                    pitch=new_pitch,
                    start_time=note.start_time,
                    duration=note.duration,
                    velocity=note.velocity,
                    mute=note.mute,
                    probability=note.probability,
                    velocity_deviation=note.velocity_deviation,
                    release_velocity=note.release_velocity,
                )
            )
        clip.remove_notes_extended(fp, ps, ft, ts)
        clip.add_new_notes(specs)
        return {
            "track_index": track_index,
            "clip_index": clip_index,
            "transposed": len(specs),
            "semitones": shift,
        }

    # ── Browser search implementations ────────────────────────────────────────

    def _browser_category_roots(self, browser, category):
        standard = [
            "instruments",
            "sounds",
            "drums",
            "audio_effects",
            "midi_effects",
            "samples",
            "plugins",
            "max_for_live",
            "packs",
            "user_library",
        ]
        names = standard if (not category or category == "all") else [category]
        roots = []
        for name in names:
            if hasattr(browser, name):
                try:
                    roots.append(getattr(browser, name))
                except (AttributeError, RuntimeError):
                    pass
        return roots

    def _search_browser(self, query, category, limit):
        browser = self.application().browser
        needle = (query or "").lower()
        cap = int(limit) if limit else 50
        results = []
        # The walk runs on Live's main thread, so bound the work as well as the
        # results: a broad query over a large library must not freeze the UI.
        budget = {"nodes": _BROWSER_SEARCH_NODE_BUDGET}

        def walk(item, depth):
            if len(results) >= cap or depth > 8 or budget["nodes"] <= 0:
                return
            try:
                children = item.children
            except (AttributeError, RuntimeError):
                return
            for child in children:
                if len(results) >= cap or budget["nodes"] <= 0:
                    return
                budget["nodes"] -= 1
                name = getattr(child, "name", "")
                if getattr(child, "is_loadable", False) and needle in name.lower():
                    results.append(
                        {
                            "name": name,
                            "uri": getattr(child, "uri", None),
                            "is_device": getattr(child, "is_device", False),
                        }
                    )
                walk(child, depth + 1)

        for root in self._browser_category_roots(browser, category):
            walk(root, 0)
            if len(results) >= cap:
                break
        return {
            "query": query,
            "category": category or "all",
            "count": len(results),
            "truncated": len(results) >= cap or budget["nodes"] <= 0,
            "search_budget_exhausted": budget["nodes"] <= 0,
            "results": results,
        }

    # ── Browser implementations ───────────────────────────────────────────────

    def _get_browser_item(self, uri, path):
        """Get a browser item by URI or path"""
        try:
            # Access the application's browser instance instead of creating a new one
            app = self.application()
            if not app:
                raise RuntimeError("Could not access Live application")

            result = {"uri": uri, "path": path, "found": False}

            # Try to find by URI first if provided
            if uri:
                item = self._find_browser_item_by_uri(app.browser, uri)
                if item:
                    result["found"] = True
                    result["item"] = {
                        "name": item.name,
                        "is_folder": item.is_folder,
                        "is_device": item.is_device,
                        "is_loadable": item.is_loadable,
                        "uri": item.uri,
                    }
                    return result

            # If URI not provided or not found, try by path
            if path:
                # Parse the path and navigate to the specified item
                path_parts = path.split("/")

                # Determine the root based on the first part
                current_item = None
                if path_parts[0].lower() == "instruments":
                    current_item = app.browser.instruments
                elif path_parts[0].lower() == "sounds":
                    current_item = app.browser.sounds
                elif path_parts[0].lower() == "drums":
                    current_item = app.browser.drums
                elif path_parts[0].lower() == "audio_effects":
                    current_item = app.browser.audio_effects
                elif path_parts[0].lower() == "midi_effects":
                    current_item = app.browser.midi_effects
                else:
                    # Default to instruments if not specified
                    current_item = app.browser.instruments
                    # Don't skip the first part in this case
                    path_parts = ["instruments"] + path_parts

                # Navigate through the path
                for i in range(1, len(path_parts)):
                    part = path_parts[i]
                    if not part:  # Skip empty parts
                        continue

                    found = False
                    for child in current_item.children:
                        if child.name.lower() == part.lower():
                            current_item = child
                            found = True
                            break

                    if not found:
                        result["error"] = "Path part '{0}' not found".format(part)
                        return result

                # Found the item
                result["found"] = True
                result["item"] = {
                    "name": current_item.name,
                    "is_folder": current_item.is_folder,
                    "is_device": current_item.is_device,
                    "is_loadable": current_item.is_loadable,
                    "uri": current_item.uri,
                }

            return result
        except Exception as e:
            self.log_message("Error getting browser item: " + str(e))
            self.log_message(traceback.format_exc())
            raise

    def _load_browser_item(self, track_index, item_uri, track_type="track"):
        """Load a browser item onto a regular, return or master track by its URI"""
        try:
            track = self._get_any_track(track_index, track_type)

            # Access the application's browser instance instead of creating a new one
            app = self.application()

            # Find the browser item by URI
            item = self._find_browser_item_by_uri(app.browser, item_uri)

            if not item:
                raise ValueError("Browser item with URI '{0}' not found".format(item_uri))

            # Select the track
            self._song.view.selected_track = track

            # Snapshot devices so the caller can echo what actually landed. The
            # server reads new_devices/devices_after off this reply; without them
            # it always echoed an empty device list even on success.
            devices_before = [d.name for d in track.devices]

            # Load the item
            app.browser.load_item(item)

            devices_after = [d.name for d in track.devices]
            # Diff positionally-agnostic but count-aware, so loading a second
            # copy of an existing device still reports the new one.
            leftover = list(devices_before)
            new_devices = []
            for name in devices_after:
                if name in leftover:
                    leftover.remove(name)
                else:
                    new_devices.append(name)

            result = {
                "loaded": True,
                "item_name": item.name,
                "track_name": track.name,
                "uri": item_uri,
                "devices_after": devices_after,
                "new_devices": new_devices,
            }
            return result
        except Exception as e:
            self.log_message("Error loading browser item: {0}".format(str(e)))
            self.log_message(traceback.format_exc())
            raise

    # Substring markers that point a URI at a likely root. If no marker
    # matches we fall back to the default order, so this is purely an
    # optimisation — never a correctness change.
    _URI_ROOT_HINTS = (
        ("plugins", ("vst:", "vst3:", "au:", "query:plugins", "plugin#")),
        ("max_for_live", ("max for live", "maxforlive", "m4l", "query:max")),
        (
            "user_library",
            ("user library", "userlibrary", "query:user library", "query:user-library"),
        ),
        ("packs", ("query:packs", "/packs/")),
        ("samples", ("query:samples", "sample:", "/samples/")),
        ("drums", ("query:drums", "/drums/")),
        ("instruments", ("query:instruments", "/instruments/")),
        ("sounds", ("query:sounds", "/sounds/")),
        ("audio_effects", ("query:audio effects", "audioeffects", "/audio_effects/")),
        ("midi_effects", ("query:midi effects", "midieffects", "/midi_effects/")),
    )

    def _order_roots_by_uri(self, roots, uri):
        """Reorder ``roots`` so the URI's likely root is walked first."""
        if not isinstance(uri, str) or not uri:
            return roots
        lowered = uri.lower()
        for attr, markers in self._URI_ROOT_HINTS:
            if any(m in lowered for m in markers):
                head = [(a, r) for (a, r) in roots if a == attr]
                tail = [(a, r) for (a, r) in roots if a != attr]
                return head + tail
        return roots

    def _find_browser_item_by_uri(self, browser_or_item, uri, max_depth=10, current_depth=0):
        """Find a browser item by its URI.

        Top-level lookups are memoised on ``self._uri_cache`` so repeated
        loads of the same URI don't re-walk the entire browser tree.
        """
        if current_depth == 0:
            cache = getattr(self, "_uri_cache", None)
            if cache is None:
                self._uri_cache = cache = {}
            if uri in cache:
                return cache[uri]
            result = self._walk_browser_for_uri(browser_or_item, uri, max_depth, 0)
            if result is not None:
                cache[uri] = result
            return result
        return self._walk_browser_for_uri(browser_or_item, uri, max_depth, current_depth)

    def _walk_browser_for_uri(self, browser_or_item, uri, max_depth, current_depth):
        """Recursive walk used by :py:meth:`_find_browser_item_by_uri`."""
        try:
            # Check if this is the item we're looking for
            if hasattr(browser_or_item, "uri") and browser_or_item.uri == uri:
                return browser_or_item

            # Stop recursion if we've reached max depth
            if current_depth >= max_depth:
                return None

            # Check if this is a browser with root categories
            if hasattr(browser_or_item, "instruments"):
                roots = [
                    ("instruments", browser_or_item.instruments),
                    ("sounds", browser_or_item.sounds),
                    ("drums", browser_or_item.drums),
                    ("audio_effects", browser_or_item.audio_effects),
                    ("midi_effects", browser_or_item.midi_effects),
                ]
                for extra_attr in ("plugins", "max_for_live", "user_library", "packs", "samples"):
                    if hasattr(browser_or_item, extra_attr):
                        try:
                            roots.append((extra_attr, getattr(browser_or_item, extra_attr)))
                        except (AttributeError, RuntimeError) as e:
                            self.log_message(
                                "Could not access browser.{0}: {1}".format(extra_attr, str(e))
                            )

                for _attr, category in self._order_roots_by_uri(roots, uri):
                    item = self._find_browser_item_by_uri(
                        category, uri, max_depth, current_depth + 1
                    )
                    if item:
                        return item

                return None

            # Check if this item has children
            if hasattr(browser_or_item, "children") and browser_or_item.children:
                for child in browser_or_item.children:
                    item = self._find_browser_item_by_uri(child, uri, max_depth, current_depth + 1)
                    if item:
                        return item

            return None
        except Exception as e:
            self.log_message("Error finding browser item by URI: {0}".format(str(e)))
            return None

    # Helper methods

    def _get_device_type(self, device):
        """Get the type of a device"""
        try:
            # Simple heuristic - in a real implementation you'd look at the device class
            if device.can_have_drum_pads:
                return "drum_machine"
            elif device.can_have_chains:
                return "rack"
            elif "instrument" in device.class_display_name.lower():
                return "instrument"
            elif "audio_effect" in device.class_name.lower():
                return "audio_effect"
            elif "midi_effect" in device.class_name.lower():
                return "midi_effect"
            else:
                return "unknown"
        except:
            return "unknown"

    def get_browser_tree(self, category_type="all"):
        """
        Get a simplified tree of browser categories.

        Args:
            category_type: Type of categories to get ('all', 'instruments', 'sounds', etc.)

        Returns:
            Dictionary with the browser tree structure
        """
        try:
            # Access the application's browser instance instead of creating a new one
            app = self.application()
            if not app:
                raise RuntimeError("Could not access Live application")

            # Check if browser is available
            if not hasattr(app, "browser") or app.browser is None:
                raise RuntimeError("Browser is not available in the Live application")

            # Log available browser attributes to help diagnose issues
            browser_attrs = [attr for attr in dir(app.browser) if not attr.startswith("_")]
            self.log_message("Available browser attributes: {0}".format(browser_attrs))

            result = {
                "type": category_type,
                "categories": [],
                "available_categories": browser_attrs,
            }

            # Helper function to process a browser item and its children
            def process_item(item, depth=0):
                if not item:
                    return None

                result = {
                    "name": item.name if hasattr(item, "name") else "Unknown",
                    "is_folder": hasattr(item, "children") and bool(item.children),
                    "is_device": hasattr(item, "is_device") and item.is_device,
                    "is_loadable": hasattr(item, "is_loadable") and item.is_loadable,
                    "uri": item.uri if hasattr(item, "uri") else None,
                    "children": [],
                }

                return result

            # Process based on category type and available attributes
            if (category_type == "all" or category_type == "instruments") and hasattr(
                app.browser, "instruments"
            ):
                try:
                    instruments = process_item(app.browser.instruments)
                    if instruments:
                        instruments["name"] = "Instruments"  # Ensure consistent naming
                        result["categories"].append(instruments)
                except Exception as e:
                    self.log_message("Error processing instruments: {0}".format(str(e)))

            if (category_type == "all" or category_type == "sounds") and hasattr(
                app.browser, "sounds"
            ):
                try:
                    sounds = process_item(app.browser.sounds)
                    if sounds:
                        sounds["name"] = "Sounds"  # Ensure consistent naming
                        result["categories"].append(sounds)
                except Exception as e:
                    self.log_message("Error processing sounds: {0}".format(str(e)))

            if (category_type == "all" or category_type == "drums") and hasattr(
                app.browser, "drums"
            ):
                try:
                    drums = process_item(app.browser.drums)
                    if drums:
                        drums["name"] = "Drums"  # Ensure consistent naming
                        result["categories"].append(drums)
                except Exception as e:
                    self.log_message("Error processing drums: {0}".format(str(e)))

            if (category_type == "all" or category_type == "audio_effects") and hasattr(
                app.browser, "audio_effects"
            ):
                try:
                    audio_effects = process_item(app.browser.audio_effects)
                    if audio_effects:
                        audio_effects["name"] = "Audio Effects"  # Ensure consistent naming
                        result["categories"].append(audio_effects)
                except Exception as e:
                    self.log_message("Error processing audio_effects: {0}".format(str(e)))

            if (category_type == "all" or category_type == "midi_effects") and hasattr(
                app.browser, "midi_effects"
            ):
                try:
                    midi_effects = process_item(app.browser.midi_effects)
                    if midi_effects:
                        midi_effects["name"] = "MIDI Effects"
                        result["categories"].append(midi_effects)
                except Exception as e:
                    self.log_message("Error processing midi_effects: {0}".format(str(e)))

            # Try to process other potentially available categories
            for attr in browser_attrs:
                if attr not in [
                    "instruments",
                    "sounds",
                    "drums",
                    "audio_effects",
                    "midi_effects",
                ] and (category_type == "all" or category_type == attr):
                    try:
                        item = getattr(app.browser, attr)
                        if hasattr(item, "children") or hasattr(item, "name"):
                            category = process_item(item)
                            if category:
                                category["name"] = attr.capitalize()
                                result["categories"].append(category)
                    except Exception as e:
                        self.log_message("Error processing {0}: {1}".format(attr, str(e)))

            self.log_message(
                "Browser tree generated for {0} with {1} root categories".format(
                    category_type, len(result["categories"])
                )
            )
            return result

        except Exception as e:
            self.log_message("Error getting browser tree: {0}".format(str(e)))
            self.log_message(traceback.format_exc())
            raise

    def get_browser_items_at_path(self, path, limit=None):
        """
        Get browser items at a specific path.

        Args:
            path: Path in the format "category/folder/subfolder"
                 where category is one of: instruments, sounds, drums, audio_effects, midi_effects
                 or any other available browser category
            limit: Optional cap on the number of returned items (bounds output size)

        Returns:
            Dictionary with items at the specified path
        """
        try:
            # Access the application's browser instance instead of creating a new one
            app = self.application()
            if not app:
                raise RuntimeError("Could not access Live application")

            # Check if browser is available
            if not hasattr(app, "browser") or app.browser is None:
                raise RuntimeError("Browser is not available in the Live application")

            # Log available browser attributes to help diagnose issues
            browser_attrs = [attr for attr in dir(app.browser) if not attr.startswith("_")]
            self.log_message("Available browser attributes: {0}".format(browser_attrs))

            # Parse the path
            path_parts = path.split("/")
            if not path_parts:
                raise ValueError("Invalid path")

            # Determine the root category
            root_category = path_parts[0].lower()
            current_item = None

            # Check standard categories first
            if root_category == "instruments" and hasattr(app.browser, "instruments"):
                current_item = app.browser.instruments
            elif root_category == "sounds" and hasattr(app.browser, "sounds"):
                current_item = app.browser.sounds
            elif root_category == "drums" and hasattr(app.browser, "drums"):
                current_item = app.browser.drums
            elif root_category == "audio_effects" and hasattr(app.browser, "audio_effects"):
                current_item = app.browser.audio_effects
            elif root_category == "midi_effects" and hasattr(app.browser, "midi_effects"):
                current_item = app.browser.midi_effects
            else:
                # Try to find the category in other browser attributes
                found = False
                for attr in browser_attrs:
                    if attr.lower() == root_category:
                        try:
                            current_item = getattr(app.browser, attr)
                            found = True
                            break
                        except Exception as e:
                            self.log_message(
                                "Error accessing browser attribute {0}: {1}".format(attr, str(e))
                            )

                if not found:
                    # If we still haven't found the category, return available categories
                    return {
                        "path": path,
                        "error": "Unknown or unavailable category: {0}".format(root_category),
                        "available_categories": browser_attrs,
                        "items": [],
                    }

            # By here a category was resolved (every other path returned above).
            assert current_item is not None

            # Navigate through the path
            for i in range(1, len(path_parts)):
                part = path_parts[i]
                if not part:  # Skip empty parts
                    continue

                if not hasattr(current_item, "children"):
                    return {
                        "path": path,
                        "error": "Item at '{0}' has no children".format("/".join(path_parts[:i])),
                        "items": [],
                    }

                found = False
                for child in current_item.children:
                    if hasattr(child, "name") and child.name.lower() == part.lower():
                        current_item = child
                        found = True
                        break

                if not found:
                    return {
                        "path": path,
                        "error": "Path part '{0}' not found".format(part),
                        "items": [],
                    }

            # Get items at the current path
            items = []
            total_children = 0
            cap = int(limit) if limit else None
            if hasattr(current_item, "children"):
                for child in current_item.children:
                    total_children += 1
                    if cap is not None and len(items) >= cap:
                        continue
                    item_info = {
                        "name": child.name if hasattr(child, "name") else "Unknown",
                        "is_folder": hasattr(child, "children") and bool(child.children),
                        "is_device": hasattr(child, "is_device") and child.is_device,
                        "is_loadable": hasattr(child, "is_loadable") and child.is_loadable,
                        "uri": child.uri if hasattr(child, "uri") else None,
                    }
                    items.append(item_info)

            result = {
                "path": path,
                "name": current_item.name if hasattr(current_item, "name") else "Unknown",
                "uri": current_item.uri if hasattr(current_item, "uri") else None,
                "is_folder": hasattr(current_item, "children") and bool(current_item.children),
                "is_device": hasattr(current_item, "is_device") and current_item.is_device,
                "is_loadable": hasattr(current_item, "is_loadable") and current_item.is_loadable,
                "total_items": total_children,
                "truncated": cap is not None and total_children > cap,
                "items": items,
            }

            self.log_message("Retrieved {0} items at path: {1}".format(len(items), path))
            return result

        except Exception as e:
            self.log_message("Error getting browser items at path: {0}".format(str(e)))
            self.log_message(traceback.format_exc())
            raise
