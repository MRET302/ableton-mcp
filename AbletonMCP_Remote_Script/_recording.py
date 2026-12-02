# pyright: strict
"""Recording: session and arrangement recording, punch, automation, and
resampling a track into a clip."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from ._base import SurfaceBase

if TYPE_CHECKING:
    from Live.ClipSlot import ClipSlot
    from Live.Track import RoutingType, Track


class RecordingMixin(SurfaceBase):
    # ── Recording / performance implementations ───────────────────────────────

    def _set_session_record(self, on: bool) -> dict[str, Any]:
        # Echo the intended value; Live applies boolean writes on the next tick,
        # so reading the property back here returns the pre-change state.
        self._song.session_record = bool(on)
        return {"session_record": bool(on)}

    def _trigger_session_record(self, record_length: float | None) -> dict[str, Any]:
        if record_length and float(record_length) > 0:
            self._song.trigger_session_record(float(record_length))
        else:
            self._song.trigger_session_record()
        return {"triggered": True}

    def _set_arrangement_overdub(self, on: bool) -> dict[str, Any]:
        self._song.arrangement_overdub = bool(on)
        return {"arrangement_overdub": bool(on)}

    def _set_overdub(self, on: bool) -> dict[str, Any]:
        self._song.overdub = bool(on)
        return {"overdub": bool(on)}

    def _set_punch(self, punch_in: bool, punch_out: bool) -> dict[str, Any]:
        self._song.punch_in = bool(punch_in)
        self._song.punch_out = bool(punch_out)
        return {"punch_in": bool(punch_in), "punch_out": bool(punch_out)}

    def _set_record_mode(self, on: bool) -> dict[str, Any]:
        # Echo the intended value; the record_mode write is applied on the next
        # tick, so a same-call read-back reports the old ("off") state.
        self._song.record_mode = bool(on)
        return {"record_mode": bool(on)}

    def _re_enable_automation(self) -> dict[str, Any]:
        self._song.re_enable_automation()
        return {"re_enabled": True}

    def _set_session_automation_record(self, on: bool) -> dict[str, Any]:
        self._song.session_automation_record = bool(on)
        return {"session_automation_record": bool(on)}

    def _set_clip_trigger_quantization(self, value: int) -> dict[str, Any]:
        current = self._song.clip_trigger_quantization
        self._song.clip_trigger_quantization = type(current)(int(value))
        return {"clip_trigger_quantization": int(self._song.clip_trigger_quantization)}

    def _set_midi_recording_quantization(self, value: int) -> dict[str, Any]:
        current = self._song.midi_recording_quantization
        self._song.midi_recording_quantization = type(current)(int(value))
        return {"midi_recording_quantization": int(self._song.midi_recording_quantization)}

    # ── Capability discovery / observability implementations ──────────────────

    def _record_resample(
        self,
        track_index: int,
        clip_index: int,
        start_playback: bool = True,
        record_length_beats: float | None = None,
        quantize_start: bool = True,
        start_quantum_bars: int | None = None,
    ) -> dict[str, Any]:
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

        resampling: RoutingType | None = None
        for routing in track.available_input_routing_types:
            if routing.display_name == "Resampling":
                resampling = routing
                break
        if resampling is None:
            raise Exception(f"'Resampling' input routing not available on track {track_index}")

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
            raise Exception(f"Track {track_index} cannot be armed")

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
        track: Track,
        track_index: int,
        clip_slot: ClipSlot,
        clip_index: int,
        phase_locked: bool,
        start_playback: bool,
        record_length_beats: float | None,
        quantize_start: bool,
        start_quantum_bars: int | None,
    ) -> dict[str, Any]:
        """The part of record_resample that runs after the routing switch."""
        state = self._resample_state
        assert state is not None  # set by _record_resample just before this call
        # Monitor Off (0=In, 1=Auto, 2=Off) avoids a resampling feedback loop.
        try:
            track.current_monitoring_state = 2
        except Exception as e:
            self.log_message("Could not set monitoring off: " + str(e))

        from Live.Song import Quantization

        # The stub types the enum's members as int; at runtime they are
        # Quantization values, which is what clip_trigger_quantization takes.
        no_quantization = Quantization.q_no_q
        # Live only offers these bar quanta; map bars -> enum value.
        bars_to_q: dict[int, Quantization] = {
            1: Quantization.q_bar,
            2: Quantization.q_2_bars,
            4: Quantization.q_4_bars,
            8: Quantization.q_8_bars,
        }
        start_quantum_bars_eff = 0
        beats_per_bar = self._song.signature_numerator * 4.0 / self._song.signature_denominator

        if phase_locked:
            # phase_locked means _record_resample was given a length.
            length_beats = cast(float, record_length_beats)
            # Quantize the start so every capture begins at the same phase.
            # IMPORTANT: the quantum must be a multiple of the LOOP length or a
            # short capture can start on different bars of the loop (bimodal
            # results). Caller picks start_quantum_bars to match their loop;
            # default is 1 bar. record_length gives the exact length, so a large
            # quantum no longer bloats the recording — it only delays the start.
            try:
                if not quantize_start:
                    self._song.clip_trigger_quantization = no_quantization
                    start_quantum_bars_eff = 0
                else:
                    want = int(start_quantum_bars) if start_quantum_bars else 1
                    # Snap to the nearest supported bar quantum (1, 2, 4, 8).
                    bars = min(bars_to_q.keys(), key=lambda b: (abs(b - want), b))
                    self._song.clip_trigger_quantization = bars_to_q[bars]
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
            self._song.trigger_session_record(float(length_beats))
            return {
                "recording": True,
                "phase_locked": True,
                "record_length_beats": float(length_beats),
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
            self._song.clip_trigger_quantization = no_quantization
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

    def _stop_resample(self, track_index: int, clip_index: int) -> dict[str, Any]:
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
        result: dict[str, Any] = {
            "stopped": True,
            "track_index": track_index,
            "clip_index": clip_index,
        }

        state = getattr(self, "_resample_state", None)
        if state and state.get("track_index") == track_index:
            track = self._get_track(track_index)
            result["input_routing_intended"] = state.get("input_routing_name")
            result["routing_restored"] = self._restore_resample_state(track, state)
            self._resample_state = None

        if clip_slot.has_clip and getattr(clip_slot.clip, "is_audio_clip", False):
            result["file_path"] = getattr(clip_slot.clip, "file_path", "")
        return result

    def _restore_resample_state(self, track: Track, state: dict[str, Any]) -> bool:
        """Put back what record_resample changed. Returns whether routing came back."""
        # Restore input routing: prefer a fresh object re-resolved by name
        # from the CURRENT available list (Live rejects stale/foreign
        # objects), then fall back to the held object. Some routings (e.g.
        # "Ext. In" with no enabled audio input) simply aren't in the list
        # and cannot be restored via the API — report that instead of
        # failing silently.
        wanted_name = state.get("input_routing_name")
        routing_restored = False
        fresh: RoutingType | None = None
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
                f"Input routing '{wanted_name}' could not be restored (not selectable); "
                "left on Resampling"
            )
        for target, attr, key in (
            (track, "current_monitoring_state", "monitoring_state"),
            (track, "arm", "arm"),
            (self._song, "clip_trigger_quantization", "clip_trigger_quantization"),
        ):
            try:
                setattr(target, attr, state[key])
            except Exception as e:
                self.log_message(f"Could not restore {attr}: {e!s}")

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
