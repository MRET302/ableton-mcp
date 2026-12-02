# pyright: strict
"""Song-wide state: transport, tempo, time signature, groove, scale, undo, and
the data this script stores in the Live Set."""

from __future__ import annotations

import gc
import importlib
import json
import os
from typing import TYPE_CHECKING, Any

from ._base import SurfaceBase
from ._support import SIGNATURE_DENOMINATORS, TEMPO_RANGE, WAIT, Deferred, finite_number

if TYPE_CHECKING:
    from Live.Groove import Groove
    from Live.Song import Song
    from Live.Track import Track

# Prefix for keys this script stores in the Live Set with set_data, so they
# can't collide with another script's.
_DATA_KEY_PREFIX = "ableton_mcp:"

# Song.count_in_duration is an index into these bar counts.
_COUNT_IN_BARS = (0, 1, 2, 4)

# Live's licensing bridge, found once (see _licensing_bridge). False: looked, absent.
_bridge_cache: list[Any] = []


def _licensing_bridge() -> Any:
    """Live's ``Licensing.PythonLicensingBridge``, or None.

    It is the only part of Live's Python API that can save the set
    (``save_current_set``), report unsaved changes or start a new set. Live
    creates one for its own licensing code and hands it to no control
    surface, so this looks for that instance: among the objects Python
    tracks, then among everything those objects refer to, then by
    constructing one. Found once and cached; ``_bridge_search`` says how.
    """
    if _bridge_cache:
        return _bridge_cache[0]
    bridge: Any = None
    # Live exposes it as Live.Licensing (the API audit found it there); a
    # top-level Licensing module is tried too, for other Live versions.
    module: Any = None
    for name in ("Live.Licensing", "Licensing"):
        try:
            module = importlib.import_module(name)
            break
        except ImportError:
            continue
    if module is None:
        try:
            module = getattr(importlib.import_module("Live"), "Licensing", None)
        except ImportError:
            module = None
    cls: Any = getattr(module, "PythonLicensingBridge", None) if module is not None else None
    if module is None:
        _bridge_search["error"] = "no Licensing module in Live"
    _bridge_search["class_found"] = cls is not None
    if cls is not None:
        objects = gc.get_objects()
        bridge = next((obj for obj in objects if type(obj) is cls), None)
        if bridge is not None:
            _bridge_search["found_by"] = "tracked objects"
        else:
            # Boost.Python instances may not be tracked by the collector;
            # whatever holds one (a module, an object's __dict__) is.
            for obj in objects:
                bridge = next((r for r in gc.get_referents(obj) if type(r) is cls), None)
                if bridge is not None:
                    _bridge_search["found_by"] = f"referent of {type(obj).__name__}"
                    break
        if bridge is None:
            try:
                bridge = cls()
                _bridge_search["found_by"] = "constructor"
            except Exception as e:
                _bridge_search["error"] = f"{type(e).__name__}: {e}"
    _bridge_cache.append(bridge)
    return bridge


# How _licensing_bridge looked, for get_set_info to report.
_bridge_search: dict[str, Any] = {}


def _require_bridge() -> Any:
    bridge = _licensing_bridge()
    if bridge is None:
        raise Exception(
            "This Live does not expose saving to scripts (no licensing bridge found: "
            f"{_bridge_search.get('error', 'no instance')})"
        )
    return bridge


class SongMixin(SurfaceBase):
    def _get_session_info(self) -> dict[str, Any]:
        """Get information about the current session"""
        try:
            result: dict[str, Any] = {
                "tempo": self._song.tempo,
                "signature_numerator": self._song.signature_numerator,
                "signature_denominator": self._song.signature_denominator,
                "track_count": len(self._song.tracks),
                "return_track_count": len(self._song.return_tracks),
                "master_track": {
                    "name": "Master",
                    "volume": self._song.master_track.mixer_device.volume.value,
                    "panning": self._song.master_track.mixer_device.panning.value,
                    "crossfader": self._mixer_value("crossfader"),
                    "cue_volume": self._mixer_value("cue_volume"),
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
                # Live's preferences for the set (read-only to scripts).
                "options": self._get_song_options(),
            }
            return result
        except Exception as e:
            self.log_message("Error getting session info: " + str(e))
            raise

    def _set_tempo(self, tempo: float) -> dict[str, Any]:
        """Set the tempo of the session"""
        try:
            self._song.tempo = finite_number(tempo, "tempo", *TEMPO_RANGE)

            result = {"tempo": self._song.tempo}
            return result
        except Exception as e:
            self.log_message("Error setting tempo: " + str(e))
            raise

    def _start_playback(
        self, position: float | None = None, from_start_marker: bool = False
    ) -> Deferred:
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
            target = finite_number(position, "position", 0.0, 1e7)
        # Already rolling with no position given: nothing to move.
        state = {"moved": from_start_marker or (position is None and song.is_playing)}
        if from_start_marker:
            song.start_playing()
        else:
            song.continue_playing()

        def started() -> object:
            if not song.is_playing:
                return WAIT
            if not state["moved"]:
                song.current_song_time = target
                state["moved"] = True
                return WAIT  # report the position once Live applied it
            return {
                "playing": True,
                "from": "start_marker" if from_start_marker else "playhead",
                "current_song_time": song.current_song_time,
                # Arrangement clips stay silent while this is set; see
                # back_to_arrangement.
                "back_to_arranger": bool(song.back_to_arranger),
            }

        return Deferred(started)

    def _stop_playback(self) -> dict[str, Any]:
        """Stop playing the session"""
        try:
            self._song.stop_playing()

            result = {"playing": self._song.is_playing}
            return result
        except Exception as e:
            self.log_message("Error stopping playback: " + str(e))
            raise

    # ── Transport / global implementations ────────────────────────────────────

    def _undo(self) -> dict[str, Any]:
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

    def _redo(self) -> dict[str, Any]:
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

    def _set_metronome(self, on: bool) -> dict[str, Any]:
        # Echo the intended value; Live applies boolean writes on the next tick.
        self._song.metronome = bool(on)
        return {"metronome": bool(on)}

    def _set_loop(self, loop_start: float, loop_length: float, enabled: bool) -> dict[str, Any]:
        self._song.loop_start = float(loop_start)
        self._song.loop_length = float(loop_length)
        self._song.loop = bool(enabled)
        return {
            "loop_start": float(loop_start),
            "loop_length": float(loop_length),
            "loop": bool(enabled),
        }

    def _stop_all_clips(self) -> dict[str, Any]:
        self._song.stop_all_clips()
        return {"stopped": True}

    def _capture_midi(self) -> dict[str, Any]:
        self._song.capture_midi()
        return {"captured": True}

    def _set_time_signature(self, numerator: float, denominator: float) -> dict[str, Any]:
        numerator = finite_number(numerator, "numerator", 1, 99)
        denominator = finite_number(denominator, "denominator", 1, 16)
        if (
            numerator != int(numerator)
            or denominator != int(denominator)
            or int(denominator) not in SIGNATURE_DENOMINATORS
        ):
            raise ValueError(
                "Time signature must be a whole numerator 1-99 over one of {}".format(
                    ", ".join(str(d) for d in SIGNATURE_DENOMINATORS)
                )
            )
        self._song.signature_numerator = int(numerator)
        self._song.signature_denominator = int(denominator)
        return {
            "numerator": self._song.signature_numerator,
            "denominator": self._song.signature_denominator,
        }

    # ── Cue points / groove / scale / master & returns implementations ────────

    def _set_groove_amount(self, amount: float) -> dict[str, Any]:
        self._song.groove_amount = float(amount)
        return {"groove_amount": self._song.groove_amount}

    def _set_swing_amount(self, amount: float) -> dict[str, Any]:
        self._song.swing_amount = float(amount)
        return {"swing_amount": self._song.swing_amount}

    def _set_scale(
        self, scale_name: str | None, root_note: int | None, scale_mode: bool | None
    ) -> dict[str, Any]:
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

    # ── Capability discovery / observability implementations ──────────────────

    def _get_transport_state(self) -> dict[str, Any]:
        song = self._song
        tracks: list[dict[str, Any]] = []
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

    def _get_scale(self) -> dict[str, Any]:
        return {
            "scale_name": self._safe_song_property("scale_name", str, ""),
            "root_note": self._safe_song_property("root_note", int, 0),
            "scale_mode": self._safe_song_property("scale_mode", bool, False),
        }

    # ── Live API additions (docs/live-api/findings-12.4.16.md) ────────────────

    def _beats_song_time(self) -> str | None:
        """The playhead as Live writes it: "bars.beats.sixteenths.ticks"."""
        try:
            t = self._song.get_current_beats_song_time()
            return f"{t.bars}.{t.beats}.{t.sub_division}.{t.ticks}"
        except (AttributeError, RuntimeError):
            return None

    def _data_owner(self, scope: str | None, track_index: int) -> Song | Track:
        scope = (scope or "song").lower()
        if scope == "song":
            return self._song
        return self._get_any_track(track_index, scope)

    def _set_stored_data(
        self, key: object, value: Any, scope: str = "song", track_index: int = 0
    ) -> dict[str, Any]:
        """Store a JSON value in the Live Set; it is saved with the set."""
        if not key or not isinstance(key, str):
            raise ValueError("key must be a non-empty string")
        text = json.dumps(value)
        if len(text) > 1000000:
            raise ValueError(f"Value is {len(text)} bytes as JSON; the limit is 1,000,000")
        self._data_owner(scope, track_index).set_data(_DATA_KEY_PREFIX + key, text)
        return {"key": key, "scope": scope, "bytes": len(text)}

    def _get_stored_data(
        self, key: object, scope: str = "song", track_index: int = 0
    ) -> dict[str, Any]:
        if not key or not isinstance(key, str):
            raise ValueError("key must be a non-empty string")
        text = self._data_owner(scope, track_index).get_data(_DATA_KEY_PREFIX + key, None)
        if text is None:
            return {"key": key, "scope": scope, "found": False, "value": None}
        return {"key": key, "scope": scope, "found": True, "value": json.loads(text)}

    def _get_performance(self) -> dict[str, Any]:
        app = self.application()
        tracks: list[dict[str, Any]] = []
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

    def _get_grooves(self) -> dict[str, Any]:
        """The groove pool: each groove's amounts, plus the global amount."""
        grooves = [
            _groove_fields(i, groove) for i, groove in enumerate(self._song.groove_pool.grooves)
        ]
        return {"groove_amount": self._song.groove_amount, "grooves": grooves}

    def _set_groove(
        self,
        groove_index: int,
        timing_amount: float | None = None,
        random_amount: float | None = None,
        velocity_amount: float | None = None,
        quantization_amount: float | None = None,
    ) -> dict[str, Any]:
        grooves = list(self._song.groove_pool.grooves)
        if not 0 <= groove_index < len(grooves):
            raise IndexError(
                f"Groove index {groove_index} out of range; the pool has {len(grooves)}"
            )
        groove = grooves[groove_index]
        for name, value in (
            ("timing_amount", timing_amount),
            ("random_amount", random_amount),
            ("velocity_amount", velocity_amount),
            ("quantization_amount", quantization_amount),
        ):
            if value is not None:
                setattr(groove, name, finite_number(value, name, -1000.0, 1000.0))
        return _groove_fields(groove_index, groove)

    # ── The Live Set as a file ───────────────────────────────────────────────

    def _set_file_path(self) -> str:
        return str(self._safe_song_property_of(self._song, "file_path", "") or "")

    def _get_set_info(self) -> dict[str, Any]:
        """The open set's file, and whether it has unsaved changes."""
        path = self._set_file_path()
        bridge = _licensing_bridge()
        unsaved: bool | None = None
        if bridge is not None:
            try:
                unsaved = bool(bridge.set_has_unsaved_changes)
            except Exception as e:
                _bridge_search["unsaved_error"] = f"{type(e).__name__}: {e}"
        return {
            "file_path": path or None,
            "name": os.path.splitext(os.path.basename(path))[0] if path else None,
            "saved_before": bool(path),
            "has_unsaved_changes": unsaved,
            "can_save": bridge is not None and bool(path),
            "save_support": dict(_bridge_search, available=bridge is not None),
        }

    def _save_live_set(self) -> dict[str, Any] | Deferred:
        """Save the open set to its own file (Cmd-S).

        An untitled set has no file, and saving it would open Live's Save As
        dialog and block Live, so that is refused: save it once by hand.
        """
        path = self._set_file_path()
        if not path:
            raise Exception(
                "The set has never been saved, so it has no file; save it once in Live "
                "(File > Save Live Set As) and this can save it from then on"
            )
        bridge = _require_bridge()
        before = os.path.getmtime(path) if os.path.exists(path) else None
        bridge.save_current_set()

        def saved() -> object:
            written = os.path.getmtime(path) if os.path.exists(path) else None
            unsaved: bool | None
            try:
                unsaved = bool(bridge.set_has_unsaved_changes)
            except Exception:
                unsaved = None
            if written == before and unsaved:
                return WAIT
            return {
                "file_path": path,
                "written": written is not None and written != before,
                "has_unsaved_changes": unsaved,
            }

        return Deferred(saved, max_ticks=50)

    def _new_live_set(self, discard_unsaved: bool = False) -> dict[str, Any]:
        """Close the open set and start a new, empty one.

        Live discards unsaved changes when it does this, so it is refused while
        there are any unless ``discard_unsaved`` is true. It happens a few ticks
        after this replies: loading a set restarts this control surface, which
        closes the connection.
        """
        bridge = _require_bridge()
        unsaved = bool(bridge.set_has_unsaved_changes)
        if unsaved and not discard_unsaved:
            raise Exception(
                "The set has unsaved changes; save it first, or pass discard_unsaved=True"
            )
        self.schedule_message(3, bridge.create_new_live_set)
        return {"new_set": True, "discarded_unsaved_changes": unsaved}

    # ── Song options and Live's dialogs ──────────────────────────────────────

    def _mixer_value(self, name: str) -> float | None:
        """A master mixer parameter's value, None where Live lacks it."""
        param = self._safe_song_property_of(self._song.master_track.mixer_device, name, None)
        return None if param is None else float(param.value)

    def _get_song_options(self) -> dict[str, Any]:
        def read(name: str) -> Any:
            return self._safe_song_property_of(self._song, name, None)

        count_in = read("count_in_duration")
        return {
            "count_in_bars": _COUNT_IN_BARS[count_in]
            if isinstance(count_in, int) and 0 <= count_in < len(_COUNT_IN_BARS)
            else None,
            "is_counting_in": read("is_counting_in"),
            "exclusive_arm": read("exclusive_arm"),
            "exclusive_solo": read("exclusive_solo"),
            "select_on_launch": read("select_on_launch"),
        }

    def _get_dialog(self) -> dict[str, Any]:
        """Live's open dialogs: how many, the last one's text and its buttons."""
        app = self.application()
        count = int(app.open_dialog_count)
        return {
            "open_dialog_count": count,
            "message": app.current_dialog_message or None,
            "button_count": int(app.current_dialog_button_count) if count else 0,
        }

    def _press_dialog_button(self, button_index: int) -> dict[str, Any]:
        app = self.application()
        if not app.open_dialog_count:
            raise Exception("No dialog is open")
        buttons = int(app.current_dialog_button_count)
        if not 0 <= button_index < buttons:
            raise IndexError(f"Button index {button_index} out of range ({buttons} buttons)")
        message = app.current_dialog_message
        app.press_current_dialog_button(button_index)
        return {"pressed": button_index, "message": message or None}


def _groove_fields(index: int, groove: Groove) -> dict[str, Any]:
    return {
        "index": index,
        "name": groove.name,
        "timing_amount": groove.timing_amount,
        "random_amount": groove.random_amount,
        "velocity_amount": groove.velocity_amount,
        "quantization_amount": groove.quantization_amount,
    }
