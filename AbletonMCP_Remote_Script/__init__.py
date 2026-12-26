# pyright: strict
"""AbletonMCP Remote Script for Ableton Live.

Live loads this package from "<User Library>/Remote Scripts/AbletonMCP/" and
calls :func:`create_instance`. The handlers live in one mixin per area of
Live (``_song``, ``_tracks``, ``_clips``, ...), all built on ``SurfaceBase``
(``_base``), which holds the shared lookups and declares the instance state.
This module puts them together and owns the command dispatch table.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from _Framework.ControlSurface import ControlSurface

from ._arrangement import ArrangementMixin
from ._arrangement_edit import ArrangementEditMixin
from ._base import SurfaceBase
from ._batch import BatchMixin
from ._browser import BROWSER_SEARCH_NODE_BUDGET, BrowserMixin
from ._capabilities import CapabilitiesMixin
from ._clips import ClipsMixin
from ._devices import DevicesMixin
from ._events import MAX_EVENT_WAIT, EventJournal, event_value
from ._introspection import clean_doc, introspect_live_api, lom_value, resolve_lom_path
from ._listeners import ListenersMixin
from ._mainloop import MainLoopMixin
from ._protocol import DEFAULT_PORT, HOST, MAX_REQUEST_BYTES, may_be_complete, parse_request
from ._racks import RacksMixin
from ._recording import RecordingMixin
from ._scenes import ScenesMixin
from ._server import ServerMixin
from ._simpler import SimplerMixin
from ._song import SongMixin
from ._source import source_hash
from ._support import WAIT, Command, Deferred, Params, finite_number
from ._tracks import TracksMixin
from ._view import ViewMixin

# Bumped whenever the command set changes. Exposed via get_capabilities so a
# client can detect when the installed Remote Script is older than the MCP
# server's tool list (reinstall the Remote Script after updating).
REMOTE_SCRIPT_VERSION = "2.22.0"

# What this package's source hashes to, taken when the modules loaded (so
# after a reload it describes the reloaded code, whatever is on disk later).
SOURCE_HASH = source_hash(os.path.dirname(os.path.abspath(__file__)))

# The names these helpers had when the script was a single module, for tests
# and tools that reach into it (``import AbletonMCP_Remote_Script as remote``).
# Patching one of these does not reach the code; patch the defining module.
_BROWSER_SEARCH_NODE_BUDGET = BROWSER_SEARCH_NODE_BUDGET
_Command = Command
_Deferred = Deferred
_EventJournal = EventJournal
_MAX_EVENT_WAIT = MAX_EVENT_WAIT
_WAIT = WAIT
_clean_doc = clean_doc
_event_value = event_value
_finite_number = finite_number
_introspect_live_api = introspect_live_api
_lom_value = lom_value
_may_be_complete = may_be_complete
_parse_request = parse_request
_resolve_lom_path = resolve_lom_path

__all__ = ["HOST", "MAX_REQUEST_BYTES", "REMOTE_SCRIPT_VERSION", "AbletonMCP", "create_instance"]


def create_instance(c_instance: object) -> AbletonMCP:
    """Create and return the AbletonMCP script instance"""
    return AbletonMCP(c_instance)


class AbletonMCP(
    MainLoopMixin,
    ServerMixin,
    SongMixin,
    TracksMixin,
    ClipsMixin,
    ArrangementMixin,
    ArrangementEditMixin,
    DevicesMixin,
    RacksMixin,
    SimplerMixin,
    BrowserMixin,
    ScenesMixin,
    ViewMixin,
    RecordingMixin,
    CapabilitiesMixin,
    ListenersMixin,
    BatchMixin,
    SurfaceBase,
):
    """AbletonMCP Remote Script for Ableton Live"""

    def __init__(self, c_instance: object) -> None:
        """Initialize the control surface"""
        ControlSurface.__init__(self, c_instance)
        self.log_message("AbletonMCP Remote Script initializing...")

        # Socket server for communication: the main-loop server (_mainloop),
        # or the socket thread's (_server) if that one could not start.
        self._io = None
        self.server = None
        self.client_threads = []
        self.server_thread = None
        self.running = False
        # Objects that lom_invoke probes stored with store_as, by name.
        self._lom_vars = {}

        # Cache the song reference for easier access
        self._song = self.song()

        # Changes Live reports through listeners, read by get_events.
        self._events = EventJournal()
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

    def disconnect(self) -> None:
        """Called when Ableton closes or the control surface is removed"""
        self.log_message("AbletonMCP disconnecting...")
        self.running = False
        self._remove_listeners(self._track_listeners)
        self._remove_listeners(self._song_listeners)
        self.stop_server()

        ControlSurface.disconnect(self)
        self.log_message("AbletonMCP disconnected")

    def _get_command_handlers(self) -> dict[str, Command]:
        """Return the command dispatch table, building it once and caching it.

        Each entry maps a command name to a :class:`Command` describing how to
        run it. Every handler runs on Live's main thread; ``mutates`` handlers
        change the set and each get one undo step. Each handler takes the
        request's ``params`` dict.
        """
        handlers: dict[str, Command] | None = getattr(self, "_command_handlers", None)
        if handlers is not None:
            return handlers

        def cmd(
            func: Callable[[Params], Any],
            mutates: bool = False,
            timeout: float = 10.0,
            main_thread: bool = True,
        ) -> Command:
            return Command(func, mutates, timeout, main_thread)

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
                    p.get("track_index", 0),
                    p.get("clip_index", 0),
                    p.get("warping", True),
                    p.get("warp_mode"),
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
                    p.get("device_index"),
                    p.get("parameter_index"),
                    p.get("points", []),
                    str(p.get("shape", "step")),
                    p.get("mixer"),
                    p.get("parameter_name"),
                    p.get("device_path"),
                ),
                mutates=True,
            ),
            "set_arrangement_clip_envelope": cmd(
                lambda p: self._set_arrangement_clip_envelope(
                    p.get("track_index", 0),
                    p.get("clip_start", 0.0),
                    p.get("points", []),
                    p.get("device_index"),
                    p.get("parameter_index"),
                    p.get("mixer"),
                    str(p.get("shape", "ramp")),
                ),
                mutates=True,
            ),
            "write_arrangement_automation": cmd(
                lambda p: self._write_arrangement_automation(
                    p.get("track_index", 0),
                    p.get("start_time"),
                    p.get("end_time"),
                    p.get("lanes"),
                ),
                mutates=True,
            ),
            "clear_arrangement_range": cmd(
                lambda p: self._clear_arrangement_range(
                    p.get("track_index", 0), p.get("start_time"), p.get("end_time")
                ),
                mutates=True,
            ),
            "split_arrangement_clip": cmd(
                lambda p: self._split_arrangement_clip(
                    p.get("track_index", 0), p.get("clip_start"), p.get("at")
                ),
                mutates=True,
            ),
            "trim_arrangement_clip": cmd(
                lambda p: self._trim_arrangement_clip(
                    p.get("track_index", 0),
                    p.get("clip_start"),
                    p.get("start_time"),
                    p.get("end_time"),
                ),
                mutates=True,
            ),
            "move_arrangement_clip": cmd(
                lambda p: self._move_arrangement_clip(
                    p.get("track_index", 0),
                    p.get("clip_start"),
                    p.get("to"),
                    p.get("to_track_index"),
                    bool(p.get("overwrite", False)),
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
            "delete_locator": cmd(lambda p: self._delete_locator(p.get("time")), mutates=True),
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
            # Many commands in one main-thread pass and one undo step (_batch).
            "batch": cmd(
                lambda p: self._batch(p.get("ops"), p.get("atomic", True), p.get("trace")),
                mutates=True,
                timeout=30.0,
            ),
            "reload_remote_script": cmd(lambda p: self._reload_remote_script()),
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
            # ── Full API coverage (2.16) ──────────────────────────────────────
            "get_dialog": cmd(lambda p: self._get_dialog()),
            "press_dialog_button": cmd(
                lambda p: self._press_dialog_button(p.get("button_index", 0)), mutates=True
            ),
            "duplicate_scene": cmd(
                lambda p: self._duplicate_scene(p.get("scene_index", 0)), mutates=True
            ),
            "delete_return_track": cmd(
                lambda p: self._delete_return_track(p.get("return_index", 0)), mutates=True
            ),
            "set_track_panning": cmd(
                lambda p: self._set_track_panning(
                    p.get("track_index", 0),
                    p.get("mode"),
                    p.get("left"),
                    p.get("right"),
                    p.get("track_type", "track"),
                ),
                mutates=True,
            ),
            "set_crossfade_assign": cmd(
                lambda p: self._set_crossfade_assign(
                    p.get("track_index", 0), p.get("assign", "none"), p.get("track_type", "track")
                ),
                mutates=True,
            ),
            "set_master_mixer": cmd(
                lambda p: self._set_master_mixer(p.get("crossfader"), p.get("cue_volume")),
                mutates=True,
            ),
            "duplicate_notes": cmd(
                lambda p: self._duplicate_notes(
                    p.get("track_index", 0),
                    p.get("clip_index", 0),
                    p.get("note_ids"),
                    p.get("destination_time"),
                    p.get("transpose", 0),
                ),
                mutates=True,
            ),
            "remove_notes_by_id": cmd(
                lambda p: self._remove_notes_by_id(
                    p.get("track_index", 0), p.get("clip_index", 0), p.get("note_ids")
                ),
                mutates=True,
            ),
            "duplicate_clip_region": cmd(
                lambda p: self._duplicate_clip_region(
                    p.get("track_index", 0),
                    p.get("clip_index", 0),
                    p.get("region_start", 0.0),
                    p.get("region_length", 1.0),
                    p.get("destination_time", 0.0),
                    p.get("pitch", -1),
                    p.get("transpose", 0),
                ),
                mutates=True,
            ),
            "quantize_clip_pitch": cmd(
                lambda p: self._quantize_clip_pitch(
                    p.get("track_index", 0),
                    p.get("clip_index", 0),
                    p.get("pitch", 60),
                    p.get("grid", 5),
                    p.get("amount", 1.0),
                ),
                mutates=True,
            ),
            "get_clip_envelopes": cmd(
                lambda p: self._get_clip_envelopes(p.get("track_index", 0), p.get("clip_index", 0))
            ),
            "clear_all_clip_envelopes": cmd(
                lambda p: self._clear_all_clip_envelopes(
                    p.get("track_index", 0), p.get("clip_index", 0)
                ),
                mutates=True,
            ),
            "clear_clip_envelope_range": cmd(
                lambda p: self._clear_clip_envelope_range(
                    p.get("track_index", 0),
                    p.get("clip_index", 0),
                    p.get("device_index", 0),
                    p.get("parameter_index", 0),
                    p.get("start_time", 0.0),
                    p.get("end_time", 0.0),
                ),
                mutates=True,
            ),
            "set_clip_ram_mode": cmd(
                lambda p: self._set_clip_ram_mode(
                    p.get("track_index", 0), p.get("clip_index", 0), bool(p.get("on", False))
                ),
                mutates=True,
            ),
            "move_warp_marker": cmd(
                lambda p: self._move_warp_marker(
                    p.get("track_index", 0),
                    p.get("clip_index", 0),
                    p.get("beat_time", 0.0),
                    p.get("distance", 0.0),
                ),
                mutates=True,
            ),
            "set_visible_macros": cmd(
                lambda p: self._set_visible_macros(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("count", 8),
                    p.get("track_type", "track"),
                    p.get("device_path"),
                ),
                mutates=True,
            ),
            "copy_drum_pad": cmd(
                lambda p: self._copy_drum_pad(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("source_note", 36),
                    p.get("destination_note", 37),
                    p.get("track_type", "track"),
                    p.get("device_path"),
                ),
                mutates=True,
            ),
            "set_simpler_options": cmd(
                lambda p: self._set_simpler_options(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("voices"),
                    p.get("retrigger"),
                    p.get("pitch_bend_range"),
                    p.get("track_type", "track"),
                    p.get("device_path"),
                ),
                mutates=True,
            ),
            "simpler_sample_action": cmd(
                lambda p: self._simpler_sample_action(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("action", ""),
                    p.get("beats"),
                    p.get("track_type", "track"),
                    p.get("device_path"),
                ),
                mutates=True,
            ),
            "move_slice": cmd(
                lambda p: self._move_slice(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("old_time", 0),
                    p.get("new_time", 0),
                    p.get("track_type", "track"),
                    p.get("device_path"),
                ),
                mutates=True,
            ),
            "set_sample_warp_settings": cmd(
                lambda p: self._set_sample_warp_settings(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("settings", {}),
                    p.get("track_type", "track"),
                    p.get("device_path"),
                ),
                mutates=True,
            ),
            # ── Production features (Live 12 API) ─────────────────────────────
            "modify_notes": cmd(
                lambda p: self._modify_notes(
                    p.get("track_index", 0), p.get("clip_index", 0), p.get("changes", [])
                ),
                mutates=True,
            ),
            "get_take_lanes": cmd(lambda p: self._get_take_lanes(p.get("track_index", 0))),
            "create_take_lane": cmd(
                lambda p: self._create_take_lane(p.get("track_index", 0), p.get("name")),
                mutates=True,
            ),
            "create_take_lane_clip": cmd(
                lambda p: self._create_take_lane_clip(
                    p.get("track_index", 0),
                    p.get("lane_index", 0),
                    p.get("start_time", 0.0),
                    p.get("length", 4.0),
                    p.get("file_path"),
                ),
                mutates=True,
            ),
            "capture_scene": cmd(lambda p: self._capture_scene(), mutates=True),
            "set_scene_time_signature": cmd(
                lambda p: self._set_scene_time_signature(
                    p.get("scene_index", 0), p.get("numerator"), p.get("denominator", 4)
                ),
                mutates=True,
            ),
            "set_drum_chain": cmd(
                lambda p: self._set_drum_chain(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("chain_index", 0),
                    p.get("in_note"),
                    p.get("out_note"),
                    p.get("choke_group"),
                    p.get("track_type", "track"),
                    p.get("device_path"),
                ),
                mutates=True,
            ),
            "insert_rack_chain": cmd(
                lambda p: self._insert_rack_chain(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("index", -1),
                    p.get("track_type", "track"),
                    p.get("device_path"),
                ),
                mutates=True,
            ),
            "get_grooves": cmd(lambda p: self._get_grooves()),
            "get_set_info": cmd(lambda p: self._get_set_info()),
            "save_live_set": cmd(lambda p: self._save_live_set()),
            "new_live_set": cmd(lambda p: self._new_live_set()),
            "set_groove": cmd(
                lambda p: self._set_groove(
                    p.get("groove_index", 0),
                    p.get("timing_amount"),
                    p.get("random_amount"),
                    p.get("velocity_amount"),
                    p.get("quantization_amount"),
                ),
                mutates=True,
            ),
            "set_clip_groove": cmd(
                lambda p: self._set_clip_groove(
                    p.get("track_index", 0), p.get("clip_index", 0), p.get("groove_index")
                ),
                mutates=True,
            ),
            "get_device_sidechain": cmd(
                lambda p: self._get_device_sidechain(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("track_type", "track"),
                    p.get("device_path"),
                )
            ),
            "set_device_sidechain": cmd(
                lambda p: self._set_device_sidechain(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    str(p.get("source", "")),
                    p.get("channel"),
                    p.get("track_type", "track"),
                    p.get("device_path"),
                ),
                mutates=True,
            ),
            "get_plugin_presets": cmd(
                lambda p: self._get_plugin_presets(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("track_type", "track"),
                    p.get("device_path"),
                )
            ),
            "set_plugin_preset": cmd(
                lambda p: self._set_plugin_preset(
                    p.get("track_index", 0),
                    p.get("device_index", 0),
                    p.get("preset_index"),
                    p.get("editor_open"),
                    p.get("track_type", "track"),
                    p.get("device_path"),
                ),
                mutates=True,
            ),
            # Live's analysis may run long on a long clip; it is refused in a
            # batch (_batch.NOT_BATCHABLE).
            "convert_audio_to_midi": cmd(
                lambda p: self._convert_audio_to_midi(
                    p.get("track_index", 0),
                    p.get("clip_index", 0),
                    p.get("conversion", ""),
                    p.get("arrangement", False),
                ),
                mutates=True,
                timeout=120.0,
            ),
            # Reads only the event journal, so it runs on the socket thread and
            # can wait without holding up Live.
            "get_events": cmd(
                lambda p: self._events.since(
                    p.get("since"), p.get("kinds"), p.get("timeout", 0.0), p.get("epoch")
                ),
                timeout=MAX_EVENT_WAIT,
                main_thread=False,
            ),
        }
        self._command_handlers = handlers
        return handlers
