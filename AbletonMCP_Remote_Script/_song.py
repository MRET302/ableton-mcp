"""Song-wide state: transport, tempo, time signature, groove, scale, undo, and
the data this script stores in the Live Set."""

import json

from ._base import SurfaceBase
from ._support import SIGNATURE_DENOMINATORS, TEMPO_RANGE, WAIT, Deferred, finite_number

# Prefix for keys this script stores in the Live Set with set_data, so they
# can't collide with another script's.
_DATA_KEY_PREFIX = "ableton_mcp:"


class SongMixin(SurfaceBase):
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

    def _set_tempo(self, tempo):
        """Set the tempo of the session"""
        try:
            self._song.tempo = finite_number(tempo, "tempo", *TEMPO_RANGE)

            result = {"tempo": self._song.tempo}
            return result
        except Exception as e:
            self.log_message("Error setting tempo: " + str(e))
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
            target = finite_number(position, "position", 0.0, 1e7)
        # Already rolling with no position given: nothing to move.
        state = {"moved": from_start_marker or (position is None and song.is_playing)}
        if from_start_marker:
            song.start_playing()
        else:
            song.continue_playing()

        def started():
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

    def _stop_playback(self):
        """Stop playing the session"""
        try:
            self._song.stop_playing()

            result = {"playing": self._song.is_playing}
            return result
        except Exception as e:
            self.log_message("Error stopping playback: " + str(e))
            raise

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
        numerator = finite_number(numerator, "numerator", 1, 99)
        denominator = finite_number(denominator, "denominator", 1, 16)
        if (
            numerator != int(numerator)
            or denominator != int(denominator)
            or int(denominator) not in SIGNATURE_DENOMINATORS
        ):
            raise ValueError(
                "Time signature must be a whole numerator 1-99 over one of %s"
                % ", ".join(str(d) for d in SIGNATURE_DENOMINATORS)
            )
        self._song.signature_numerator = int(numerator)
        self._song.signature_denominator = int(denominator)
        return {
            "numerator": self._song.signature_numerator,
            "denominator": self._song.signature_denominator,
        }

    # ── Cue points / groove / scale / master & returns implementations ────────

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

    # ── Capability discovery / observability implementations ──────────────────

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

    # ── Live API additions (docs/live-api/findings-12.4.16.md) ────────────────

    def _beats_song_time(self):
        """The playhead as Live writes it: "bars.beats.sixteenths.ticks"."""
        try:
            t = self._song.get_current_beats_song_time()
            return "%d.%d.%d.%d" % (t.bars, t.beats, t.sub_division, t.ticks)
        except (AttributeError, RuntimeError):
            return None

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
