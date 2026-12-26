# pyright: strict
"""Clips: session clip slots, clip properties, notes, envelopes and warp markers."""

from __future__ import annotations

import os
from itertools import pairwise
from typing import TYPE_CHECKING, Any, cast

from ._base import SurfaceBase
from ._support import WAIT, Deferred, finite_number

if TYPE_CHECKING:
    from Live.Clip import Clip, MidiNoteSpecification
    from Live.DeviceParameter import DeviceParameter
    from Live.Track import Track


class ClipsMixin(SurfaceBase):
    def _create_clip(self, track_index: int, clip_index: int, length: float) -> dict[str, Any]:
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

    def _create_audio_clip(self, track_index: int, clip_index: int, path: str) -> dict[str, Any]:
        """Create an audio clip in the specified audio track clip slot by importing a file.

        Requires Ableton Live 12.0.5 or newer (the underlying
        ClipSlot.create_audio_clip Live API was introduced in 12.0.5 — it is
        not available in earlier 12.0.x releases).
        """
        try:
            if not path:
                raise ValueError("Audio file path is required")

            if not os.path.isabs(path):
                raise ValueError(f"Audio file path must be absolute (got: {path})")

            track = self._get_track(track_index)

            # Must be an audio track. Audio tracks expose audio input; MIDI
            # tracks don't. Reject MIDI / return tracks up front so the caller
            # gets a clear error instead of a Live API exception.
            if getattr(track, "has_midi_input", False) or not getattr(
                track, "has_audio_input", True
            ):
                raise ValueError(f"Track {track_index} is not an audio track")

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

    def _add_notes_to_clip(
        self, track_index: int, clip_index: int, notes: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Add MIDI notes to a clip"""
        try:
            clip_slot = self._get_clip_slot(track_index, clip_index)

            if not clip_slot.has_clip:
                raise Exception("No clip in slot")

            clip = clip_slot.clip

            # Convert note data to Live's format
            live_notes: list[tuple[int, float, float, float, bool]] = []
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

    def _set_clip_name(self, track_index: int, clip_index: int, name: str) -> dict[str, Any]:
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

    def _fire_clip(self, track_index: int, clip_index: int) -> dict[str, Any]:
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

    def _stop_clip(self, track_index: int, clip_index: int) -> dict[str, Any]:
        """Stop a clip"""
        try:
            clip_slot = self._get_clip_slot(track_index, clip_index)

            clip_slot.stop()

            result = {"stopped": True}
            return result
        except Exception as e:
            self.log_message("Error stopping clip: " + str(e))
            raise

    # ── Clip editing implementations ──────────────────────────────────────────

    def _get_clip_notes(self, track_index: int, clip_index: int) -> dict[str, Any]:
        clip = self._get_clip(track_index, clip_index)
        if not clip.is_midi_clip:
            raise Exception("Clip is not a MIDI clip")
        notes: list[dict[str, Any]] = []
        for note in clip.get_notes_extended(0, 128, 0.0, clip.length):
            notes.append(
                {
                    # modify_notes finds notes by this id.
                    "note_id": note.note_id,
                    "pitch": note.pitch,
                    "start_time": note.start_time,
                    "duration": note.duration,
                    "velocity": note.velocity,
                    "mute": note.mute,
                    "probability": note.probability,
                    "velocity_deviation": note.velocity_deviation,
                    "release_velocity": note.release_velocity,
                }
            )
        return {
            "track_index": track_index,
            "clip_index": clip_index,
            "note_count": len(notes),
            "notes": notes,
        }

    def _remove_clip_notes(self, track_index: int, clip_index: int) -> dict[str, Any]:
        clip = self._get_clip(track_index, clip_index)
        if not clip.is_midi_clip:
            raise Exception("Clip is not a MIDI clip")
        clip.remove_notes_extended(0, 128, 0.0, clip.length)
        return {"track_index": track_index, "clip_index": clip_index, "cleared": True}

    def _set_clip_loop(
        self, track_index: int, clip_index: int, loop_start: float, loop_end: float, looping: bool
    ) -> dict[str, Any]:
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

    def _duplicate_clip(
        self, track_index: int, clip_index: int, target_clip_index: int
    ) -> dict[str, Any]:
        track = self._get_track(track_index)
        source = self._get_clip_slot(track_index, clip_index)
        if not source.has_clip:
            raise Exception("No clip in source slot")
        if target_clip_index < 0 or target_clip_index >= len(track.clip_slots):
            raise IndexError("Target clip index out of range")
        source.duplicate_clip_to(track.clip_slots[target_clip_index])
        return {"track_index": track_index, "from_clip": clip_index, "to_clip": target_clip_index}

    def _delete_clip(self, track_index: int, clip_index: int) -> dict[str, Any]:
        clip_slot = self._get_clip_slot(track_index, clip_index)
        if not clip_slot.has_clip:
            raise Exception("No clip in slot")
        clip_slot.delete_clip()
        return {"track_index": track_index, "clip_index": clip_index, "deleted": True}

    def _quantize_clip(
        self, track_index: int, clip_index: int, quantization: int, amount: float
    ) -> dict[str, Any]:
        clip = self._get_clip(track_index, clip_index)
        clip.quantize(int(quantization), float(amount))
        return {
            "track_index": track_index,
            "clip_index": clip_index,
            "quantization": int(quantization),
            "amount": float(amount),
        }

    def _set_clip_gain(self, track_index: int, clip_index: int, gain: float) -> dict[str, Any]:
        clip = self._get_clip(track_index, clip_index)
        if not clip.is_audio_clip:
            raise Exception("Clip is not an audio clip")
        clip.gain = float(gain)
        return {"track_index": track_index, "clip_index": clip_index, "gain": clip.gain}

    # ── Deep clip editing implementations ─────────────────────────────────────

    def _add_notes_extended(
        self, track_index: int, clip_index: int, notes: list[dict[str, Any]]
    ) -> dict[str, Any]:
        # MidiNoteSpecification carries probability / velocity_deviation /
        # release_velocity that the classic set_notes tuple format can't.
        from Live.Clip import MidiNoteSpecification

        clip = self._get_clip(track_index, clip_index)
        if not clip.is_midi_clip:
            raise Exception("Clip is not a MIDI clip")
        specs: list[MidiNoteSpecification] = []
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

    def _set_clip_pitch(
        self, track_index: int, clip_index: int, coarse: int, fine: float
    ) -> dict[str, Any]:
        clip = self._get_clip(track_index, clip_index)
        clip.pitch_coarse = int(coarse)
        clip.pitch_fine = float(fine)
        return {"pitch_coarse": clip.pitch_coarse, "pitch_fine": clip.pitch_fine}

    def _set_clip_warping(
        self, track_index: int, clip_index: int, warping: bool, warp_mode: int | None = None
    ) -> dict[str, Any]:
        """Warp on or off, and optionally the warp mode (Live's number).

        Warping matters beyond timing: Live 12.4.16 doesn't play an unwarped
        clip's envelopes at all (they are kept, and play once it's warped).
        Re-Pitch at a 1:1 ratio plays a file at its own tempo sample for
        sample, so it's the way to keep envelopes on a pre-cut loop.
        """
        clip = self._get_clip(track_index, clip_index)
        if not clip.is_audio_clip:
            raise Exception("Clip is not an audio clip")
        clip.warping = bool(warping)
        if warp_mode is not None:
            clip.warp_mode = type(clip.warp_mode)(int(warp_mode))
        return {"warping": clip.warping, "warp_mode": int(clip.warp_mode)}

    def _crop_clip(self, track_index: int, clip_index: int) -> dict[str, Any]:
        clip = self._get_clip(track_index, clip_index)
        clip.crop()
        return {"cropped": True, "length": clip.length}

    def _duplicate_clip_loop(self, track_index: int, clip_index: int) -> dict[str, Any]:
        clip = self._get_clip(track_index, clip_index)
        clip.duplicate_loop()
        return {"duplicated_loop": True, "length": clip.length}

    def _set_clip_color(self, track_index: int, clip_index: int, color: int) -> dict[str, Any]:
        clip = self._get_clip(track_index, clip_index)
        clip.color = int(color)
        return {"color": clip.color}

    def _set_clip_launch_quantization(
        self, track_index: int, clip_index: int, value: int
    ) -> dict[str, Any]:
        clip = self._get_clip(track_index, clip_index)
        current = clip.launch_quantization
        clip.launch_quantization = type(current)(int(value))
        return {"launch_quantization": int(clip.launch_quantization)}

    def _set_clip_launch_mode(
        self, track_index: int, clip_index: int, value: int
    ) -> dict[str, Any]:
        clip = self._get_clip(track_index, clip_index)
        current = clip.launch_mode
        clip.launch_mode = type(current)(int(value))
        return {"launch_mode": int(clip.launch_mode)}

    def _set_clip_legato(self, track_index: int, clip_index: int, on: bool) -> dict[str, Any]:
        clip = self._get_clip(track_index, clip_index)
        clip.legato = bool(on)
        return {"legato": clip.legato}

    def _set_clip_envelope(
        self,
        track_index: int,
        clip_index: int,
        device_index: int | None,
        parameter_index: int | None,
        points: list[dict[str, Any]],
        shape: str = "step",
        mixer: str | None = None,
        parameter_name: str | None = None,
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        """Automate a Session clip. The target is a mixer control ("volume",
        "pan", "send:N"), or a device parameter by index or by name; with
        ``device_path`` the device may sit inside racks."""
        clip = self._get_clip(track_index, clip_index)
        param = envelope_parameter(
            self,
            track_index,
            {
                "device_index": device_index,
                "parameter_index": parameter_index,
                "mixer": mixer,
                "parameter_name": parameter_name,
                "device_path": device_path,
            },
        )
        steps = write_envelope(clip, param, points, shape)
        result: dict[str, Any] = {
            "track_index": track_index,
            "clip_index": clip_index,
            "parameter": param.name,
            "point_count": len(points),
            "step_count": steps,
        }
        if clip.is_audio_clip and not clip.warping:
            result["warning"] = (
                "The clip isn't warped: Live doesn't carry its envelope into the "
                "Arrangement. Warp it, or use write_arrangement_automation"
            )
        return result

    def _envelope_target(
        self,
        track_index: int,
        device_index: int | None,
        parameter_index: int | None,
        mixer: str | None,
    ) -> Any:
        """A device parameter, or a mixer one: "volume", "pan" or "send:N"."""
        track = self._get_track(track_index)
        if mixer is not None:
            key = mixer.strip().lower()
            if key == "volume":
                return track.mixer_device.volume
            if key in ("pan", "panning"):
                return track.mixer_device.panning
            if key.startswith("send:"):
                sends = track.mixer_device.sends
                index = int(key.split(":", 1)[1])
                if not 0 <= index < len(sends):
                    raise IndexError(f"Send {index} out of range ({len(sends)} sends)")
                return sends[index]
            raise ValueError(f'Unknown mixer target {mixer!r}: use "volume", "pan" or "send:N"')
        if device_index is None or parameter_index is None:
            raise ValueError("Give device_index and parameter_index, or mixer")
        device = self._get_device(track_index, device_index)
        if not 0 <= parameter_index < len(device.parameters):
            raise IndexError("Parameter index out of range")
        return device.parameters[parameter_index]

    def _set_arrangement_clip_envelope(
        self,
        track_index: int,
        clip_start: float,
        points: list[dict[str, Any]],
        device_index: int | None = None,
        parameter_index: int | None = None,
        mixer: str | None = None,
        shape: str = "ramp",
    ) -> dict[str, Any]:
        """EXPERIMENTAL, kept for investigation: Live 12.4.16 refuses it.

        Automate a clip already in the Arrangement: the clip that starts at
        ``clip_start`` (beats). Point times are beats from the clip's start.

        Probed live in 12.4.16: ``create_automation_envelope`` on an
        Arrangement clip raises "Not a session clip or parameter belongs to
        another track" for mixer and device parameters, on MIDI and audio
        tracks. What works instead: automate a Session clip, then
        duplicate_clip_to_arrangement (the copy keeps its envelopes).
        """
        track = self._get_track(track_index)
        start = finite_number(clip_start, "clip_start", -1e7, 1e7)
        clips = [c for c in track.arrangement_clips if abs(c.start_time - start) < 1e-3]
        if not clips:
            starts = ", ".join(f"{c.start_time:g}" for c in track.arrangement_clips)
            raise ValueError(
                f"No Arrangement clip starts at beat {start:g} (clips start at: {starts})"
            )
        param = self._envelope_target(track_index, device_index, parameter_index, mixer)
        try:
            steps = write_envelope(clips[0], param, points, shape)
        except RuntimeError as e:
            raise RuntimeError(
                f"Live refused automation on an Arrangement clip ({e}). This tool is "
                "experimental: Live 12.4.16 accepts envelopes only on Session clips. "
                "Automate a Session clip with set_clip_envelope, then copy it in with "
                "duplicate_to_arrangement; the copy keeps its envelopes."
            ) from e
        return {
            "track_index": track_index,
            "clip_start": clips[0].start_time,
            "clip_name": clips[0].name,
            "parameter": param.name,
            "point_count": len(points),
            "step_count": steps,
            "experimental": True,
        }

    def _clear_clip_envelope(
        self, track_index: int, clip_index: int, device_index: int, parameter_index: int
    ) -> dict[str, Any]:
        clip = self._get_clip(track_index, clip_index)
        device = self._get_device(track_index, device_index)
        if parameter_index < 0 or parameter_index >= len(device.parameters):
            raise IndexError("Parameter index out of range")
        param = device.parameters[parameter_index]
        clip.clear_envelope(param)
        return {"track_index": track_index, "clip_index": clip_index, "parameter": param.name}

    # ── Cue points / groove / scale / master & returns implementations ────────

    def _song_tempo_parameter(self) -> DeviceParameter:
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

    def _set_clip_tempo_envelope(
        self, track_index: int, clip_index: int, points: list[dict[str, Any]]
    ) -> dict[str, Any]:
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

    # ── Capability discovery / observability implementations ──────────────────

    def _get_clip_file_path(self, track_index: int, clip_index: int) -> dict[str, Any]:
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

    # ── Live API additions (docs/live-api/findings-12.4.16.md) ────────────────

    def _get_clip_info(self, track_index: int, clip_index: int) -> dict[str, Any]:
        """Everything readable about one Session clip."""
        clip = self._get_clip(track_index, clip_index)

        def read(attr: str, default: Any = None) -> Any:
            value = self._safe_song_property_of(clip, attr, default)
            return int(value) if isinstance(value, int) and not isinstance(value, bool) else value

        info: dict[str, Any] = {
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
            "has_groove": read("has_groove"),
            "is_triggered": read("is_triggered"),
            "is_overdubbing": read("is_overdubbing"),
            "playing_position": read("playing_position"),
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
                    "ram_mode": read("ram_mode"),
                    "available_warp_modes": [
                        int(mode)
                        for mode in cast(
                            "list[int]", list(read("available_warp_modes", None) or [])
                        )
                    ],
                }
            )
        return info

    def _get_clip_envelope(
        self, track_index: int, clip_index: int, device_index: int, parameter_index: int
    ) -> dict[str, Any]:
        """A clip's automation for one device parameter, as breakpoints.

        ``events_in_range`` reports some parameters in their internal unit
        (Track Volume as linear gain: 0.5 on the knob, -14 dB, reads 0.1995),
        so each breakpoint's value is read back with ``value_at_time``, which
        uses the parameter's own scale, the one set_clip_envelope writes.
        Two events at the same time are a jump: the first is the value just
        before it, the second the value from it on. ``curve`` is the shape of
        the segment an event starts, when it isn't straight. A jump at time 0 reports
        only the value from it on, and the one Live adds at the clip end
        (back to the parameter's previous value) is left out.
        """
        clip = self._get_clip(track_index, clip_index)
        device = self._get_device(track_index, device_index)
        if parameter_index < 0 or parameter_index >= len(device.parameters):
            raise IndexError("Parameter index out of range")
        param = device.parameters[parameter_index]
        result: dict[str, Any] = {
            "track_index": track_index,
            "clip_index": clip_index,
            "device": device.name,
            "parameter": param.name,
            "min": param.min,
            "max": param.max,
        }
        # None when the clip has no automation for param; the stub says otherwise.
        envelope = clip.automation_envelope(param)
        if envelope is None:
            result.update({"has_envelope": False, "events": []})
            return result
        end = max(clip.length, self._safe_song_property_of(clip, "loop_end", 0.0) or 0.0)
        raw = list(envelope.events_in_range(0.0, end))
        events: list[dict[str, Any]] = []
        for i, event in enumerate(raw):
            t = event.time
            # value_at_time at a jump returns the value before it, so read
            # the second event of a jump just after it.
            if i > 0 and raw[i - 1].time == t and t >= clip.length:
                # Live closes the envelope with the parameter's previous value
                # at the clip end; nothing plays from there, so skip it.
                continue
            if i + 1 < len(raw) and raw[i + 1].time == t:
                if t <= 0.0:
                    # Live keeps the parameter's previous value as an event
                    # at 0; nothing plays before the clip start, so skip it.
                    continue
                value = envelope.value_at_time(t)
            elif i > 0 and raw[i - 1].time == t:
                value = envelope.value_at_time(t + 1e-4)
            else:
                value = envelope.value_at_time(t)
            entry: dict[str, Any] = {
                "time": t,
                "value": value,
                "display_value": param.str_for_value(value),
            }
            curve = _event_curve(event)
            if curve is not None:
                entry["curve"] = curve
            events.append(entry)
        result.update({"has_envelope": True, "events": events})
        return result

    def _get_audio_clip(self, track_index: int, clip_index: int) -> Clip:
        clip = self._get_clip(track_index, clip_index)
        if not clip.is_audio_clip:
            raise ValueError(f"Clip '{clip.name}' is not an audio clip")
        return clip

    def _warp_markers(self, clip: Clip) -> list[dict[str, Any]]:
        return [{"beat_time": m.beat_time, "sample_time": m.sample_time} for m in clip.warp_markers]

    def _add_warp_marker(
        self, track_index: int, clip_index: int, beat_time: float, sample_time: float | None = None
    ) -> dict[str, Any]:
        """Add a warp marker. ``sample_time`` is in seconds of audio, like the
        markers Live lists (a 4 s file's end marker is at 4.0). Without it,
        the marker pins the audio that currently plays at ``beat_time``
        (warped clips only)."""
        import Live

        clip = self._get_audio_clip(track_index, clip_index)
        beat_time = finite_number(beat_time, "beat_time", -1e7, 1e7)
        if sample_time is None:
            if not clip.warping:
                raise ValueError("Clip is not warped; give sample_time")
            # beat_to_sample_time answers in sample frames, not seconds.
            sample_time = clip.beat_to_sample_time(beat_time) / clip.sample_rate
        marker = Live.Clip.WarpMarker(
            sample_time=finite_number(sample_time, "sample_time", 0.0, 1e12),
            beat_time=beat_time,
        )
        before = len(clip.warp_markers)
        clip.add_warp_marker(marker)
        markers = self._warp_markers(clip)
        return {"added": len(markers) > before, "warp_markers": markers}

    def _remove_warp_marker(
        self, track_index: int, clip_index: int, beat_time: float
    ) -> dict[str, Any]:
        clip = self._get_audio_clip(track_index, clip_index)
        before = len(clip.warp_markers)
        clip.remove_warp_marker(finite_number(beat_time, "beat_time", -1e7, 1e7))
        markers = self._warp_markers(clip)
        return {"removed": len(markers) < before, "warp_markers": markers}

    # ── Selective note-editing implementations ────────────────────────────────

    def _remove_notes_range(
        self,
        track_index: int,
        clip_index: int,
        from_pitch: int,
        pitch_span: int,
        from_time: float,
        time_span: float | None,
    ) -> dict[str, Any]:
        clip = self._get_clip(track_index, clip_index)
        if not clip.is_midi_clip:
            raise Exception("Clip is not a MIDI clip")
        span = float(clip.length) if time_span is None else float(time_span)
        args = (int(from_pitch), int(pitch_span), float(from_time), span)
        count = len(clip.get_notes_extended(*args))
        clip.remove_notes_extended(*args)
        return {"track_index": track_index, "clip_index": clip_index, "removed": count}

    def _transpose_clip_notes(
        self,
        track_index: int,
        clip_index: int,
        semitones: int,
        from_pitch: int,
        pitch_span: int,
        from_time: float,
        time_span: float | None,
    ) -> dict[str, Any]:
        from Live.Clip import MidiNoteSpecification

        clip = self._get_clip(track_index, clip_index)
        if not clip.is_midi_clip:
            raise Exception("Clip is not a MIDI clip")
        fp = int(from_pitch)
        ps = int(pitch_span)
        ft = float(from_time)
        ts = float(clip.length) if time_span is None else float(time_span)
        shift = int(semitones)
        specs: list[MidiNoteSpecification] = []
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

    def _modify_notes(
        self, track_index: int, clip_index: int, changes: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Change existing notes in place, found by note_id; untouched fields
        (and the id) stay as they were."""
        clip = self._get_clip(track_index, clip_index)
        if not clip.is_midi_clip:
            raise Exception("Clip is not a MIDI clip")
        if not isinstance(changes, list) or not changes:  # pyright: ignore[reportUnnecessaryIsInstance]  # JSON input
            raise ValueError("changes must be a non-empty list of {note_id, ...}")
        notes = clip.get_all_notes_extended()
        by_id = {note.note_id: note for note in notes}
        missing: list[object] = []
        changed = 0
        for change in changes:
            note = by_id.get(change.get("note_id"))  # pyright: ignore[reportArgumentType, reportCallIssue]  # JSON input
            if note is None:
                missing.append(change.get("note_id"))
                continue
            for field, value in change.items():
                if field == "note_id":
                    continue
                if field not in _NOTE_FIELDS:
                    raise ValueError(
                        "Unknown note field '{}'; use {}".format(
                            field, ", ".join(sorted(_NOTE_FIELDS))
                        )
                    )
                low, high = _NOTE_FIELDS[field]
                if field == "mute":
                    note.mute = bool(value)
                    continue
                number = finite_number(value, field, low, high)
                setattr(note, field, int(number) if field == "pitch" else number)
            changed += 1
        if changed:
            clip.apply_note_modifications(notes)
        return {
            "track_index": track_index,
            "clip_index": clip_index,
            "changed": changed,
            "missing_note_ids": missing,
        }

    def _set_clip_groove(
        self, track_index: int, clip_index: int, groove_index: int | None
    ) -> dict[str, Any]:
        """Apply a groove from the pool to a clip, or (None) remove it."""
        clip = self._get_clip(track_index, clip_index)
        if groove_index is None:
            clip.groove = None
            return {"track_index": track_index, "clip_index": clip_index, "groove": None}
        grooves = list(self._song.groove_pool.grooves)
        if not 0 <= groove_index < len(grooves):
            raise IndexError(
                f"Groove index {groove_index} out of range; the pool has {len(grooves)}"
            )
        clip.groove = grooves[groove_index]
        return {
            "track_index": track_index,
            "clip_index": clip_index,
            "groove": grooves[groove_index].name,
        }

    # ── Notes by id, regions, pitch quantize ────────────────────────────────

    @staticmethod
    def _note_ids(note_ids: object) -> list[int]:
        if not isinstance(note_ids, list) or not note_ids:
            raise ValueError("note_ids must be a non-empty list of note ids")
        ids: list[int] = []
        for note_id in cast("list[object]", note_ids):
            if isinstance(note_id, bool) or not isinstance(note_id, int):
                raise TypeError(f"note ids are integers, got {note_id!r}")
            ids.append(note_id)
        return ids

    def _existing_note_ids(self, clip: Clip) -> set[int]:
        return {int(note.note_id) for note in clip.get_all_notes_extended()}

    def _duplicate_notes(
        self,
        track_index: int,
        clip_index: int,
        note_ids: object,
        destination_time: float | None = None,
        transpose: int = 0,
    ) -> dict[str, Any]:
        """Copy notes by id, to a time (default: right after them) and/or transposed."""
        clip = self._get_midi_clip(track_index, clip_index)
        ids = self._note_ids(note_ids)
        missing = sorted(set(ids) - self._existing_note_ids(clip))
        if missing:
            raise ValueError(f"No notes with ids {missing} in this clip")
        destination = (
            None
            if destination_time is None
            else finite_number(destination_time, "destination_time", 0.0, 1e6)
        )
        shift = int(finite_number(transpose, "transpose", -127, 127))
        new_ids = clip.duplicate_notes_by_id(ids, destination, shift)
        return {
            "track_index": track_index,
            "clip_index": clip_index,
            "new_note_ids": [int(i) for i in new_ids],
        }

    def _remove_notes_by_id(
        self, track_index: int, clip_index: int, note_ids: object
    ) -> dict[str, Any]:
        clip = self._get_midi_clip(track_index, clip_index)
        ids = self._note_ids(note_ids)
        present = self._existing_note_ids(clip)
        found = [i for i in ids if i in present]
        if found:
            clip.remove_notes_by_id(found)
        return {
            "track_index": track_index,
            "clip_index": clip_index,
            "removed": len(found),
            "missing_note_ids": [i for i in ids if i not in present],
        }

    def _duplicate_clip_region(
        self,
        track_index: int,
        clip_index: int,
        region_start: float,
        region_length: float,
        destination_time: float,
        pitch: int = -1,
        transpose: int = 0,
    ) -> dict[str, Any]:
        """Copy the notes in a time range (optionally one pitch) to another time."""
        clip = self._get_midi_clip(track_index, clip_index)
        start = finite_number(region_start, "region_start", 0.0, 1e6)
        length = finite_number(region_length, "region_length", 0.001, 1e6)
        destination = finite_number(destination_time, "destination_time", 0.0, 1e6)
        only = int(finite_number(pitch, "pitch", -1, 127))
        shift = int(finite_number(transpose, "transpose", -127, 127))
        before = len(clip.get_all_notes_extended())
        clip.duplicate_region(start, length, destination, only, shift)
        return {
            "track_index": track_index,
            "clip_index": clip_index,
            "notes_added": len(clip.get_all_notes_extended()) - before,
            "clip_length": clip.length,
        }

    def _quantize_clip_pitch(
        self, track_index: int, clip_index: int, pitch: int, grid: int, amount: float = 1.0
    ) -> dict[str, Any]:
        clip = self._get_midi_clip(track_index, clip_index)
        note = int(finite_number(pitch, "pitch", 0, 127))
        clip.quantize_pitch(note, int(grid), finite_number(amount, "amount", 0.0, 1.0))
        return {"track_index": track_index, "clip_index": clip_index, "pitch": note}

    def _get_midi_clip(self, track_index: int, clip_index: int) -> Clip:
        clip = self._get_clip(track_index, clip_index)
        if not clip.is_midi_clip:
            raise Exception("This is an audio clip; notes need a MIDI clip")
        return clip

    # ── Automation: listing, clearing all, clearing a range ─────────────────

    def _get_clip_envelopes(self, track_index: int, clip_index: int) -> dict[str, Any]:
        """Which parameters a clip automates."""
        clip = self._get_clip(track_index, clip_index)
        track = self._get_track(track_index)
        devices = list(track.devices)
        found: list[dict[str, Any]] = []
        for device_index, device in enumerate(devices):
            for parameter_index, param in enumerate(device.parameters):
                if clip.automation_envelope(param) is not None:
                    found.append(
                        {
                            "device_index": device_index,
                            "device": device.name,
                            "parameter_index": parameter_index,
                            "parameter": param.name,
                        }
                    )
        mixer = track.mixer_device
        mixer_params = [("Track Volume", mixer.volume), ("Track Panning", mixer.panning)]
        mixer_params += [(f"Send {i}", send) for i, send in enumerate(mixer.sends)]
        for name, param in mixer_params:
            if clip.automation_envelope(param) is not None:
                found.append({"device": "Mixer", "parameter": name})
        return {
            "track_index": track_index,
            "clip_index": clip_index,
            "has_envelopes": bool(clip.has_envelopes),
            "envelopes": found,
        }

    def _clear_all_clip_envelopes(self, track_index: int, clip_index: int) -> dict[str, Any]:
        clip = self._get_clip(track_index, clip_index)
        had = bool(clip.has_envelopes)
        clip.clear_all_envelopes()
        return {"track_index": track_index, "clip_index": clip_index, "cleared": had}

    def _clear_clip_envelope_range(
        self,
        track_index: int,
        clip_index: int,
        device_index: int,
        parameter_index: int,
        start_time: float,
        end_time: float,
    ) -> dict[str, Any]:
        clip = self._get_clip(track_index, clip_index)
        device = self._get_device(track_index, device_index)
        if parameter_index < 0 or parameter_index >= len(device.parameters):
            raise IndexError("Parameter index out of range")
        param = device.parameters[parameter_index]
        envelope = clip.automation_envelope(param)
        if envelope is None:
            raise Exception(f"The clip has no automation for '{param.name}'")
        start = finite_number(start_time, "start_time", 0.0, 1e6)
        end = finite_number(end_time, "end_time", start, 1e6)
        envelope.delete_events_in_range(start, end)
        return {
            "track_index": track_index,
            "clip_index": clip_index,
            "parameter": param.name,
            "start_time": start,
            "end_time": end,
        }

    # ── Audio clip settings ──────────────────────────────────────────────────

    def _set_clip_ram_mode(self, track_index: int, clip_index: int, on: bool) -> dict[str, Any]:
        clip = self._get_audio_clip(track_index, clip_index)
        clip.ram_mode = bool(on)
        return {"track_index": track_index, "clip_index": clip_index, "ram_mode": clip.ram_mode}

    def _move_warp_marker(
        self, track_index: int, clip_index: int, beat_time: float, distance: float
    ) -> dict[str, Any]:
        """Move the warp marker at beat_time by distance beats."""
        clip = self._get_audio_clip(track_index, clip_index)
        beat = finite_number(beat_time, "beat_time", -1e6, 1e6)
        if not any(abs(m.beat_time - beat) < 1e-6 for m in clip.warp_markers):
            raise ValueError(f"No warp marker at beat {beat:g}")
        clip.move_warp_marker(beat, finite_number(distance, "distance", -1e6, 1e6))
        return {
            "track_index": track_index,
            "clip_index": clip_index,
            "warp_markers": self._warp_markers(clip),
        }

    # ── Audio to MIDI (Live's Convert Harmony / Melody / Drums) ───────────────

    def _convert_audio_to_midi(
        self, track_index: int, clip_index: int, conversion: object, arrangement: object = False
    ) -> dict[str, Any] | Deferred:
        """Run Live's own Convert <conversion> to New MIDI Track on an audio clip.

        ``clip_index`` is a Session slot, or with ``arrangement`` an index into
        the track's Arrangement clips (as get_arrangement_clips lists them).

        Calls ``Live.Conversions.audio_to_midi_clip(song, audio_clip,
        audio_to_midi_type)``, signature and doc from the API dump
        (docs/live-api/live-12.4.16.json, "Conversions.audio_to_midi_clip"):
        it "creates a MIDI clip in a new MIDI track" and returns None, so the
        new track is found by comparing the track list before and after.

        Not yet verified against Live (none of this is measured): where Live
        inserts the new track, whether the clip lands in the same slot or
        Arrangement position, whether the analysis finishes inside the call
        or on a later tick (hence the Deferred fallback), and whether it is
        one undo step.
        """
        import Live

        kind = str(conversion or "").strip().lower()
        if kind not in _AUDIO_TO_MIDI_TYPES:
            raise ValueError(
                f"conversion must be one of {', '.join(_AUDIO_TO_MIDI_TYPES)}, got {conversion!r}"
            )
        if arrangement:
            clips = list(self._get_track(track_index).arrangement_clips)
            if clip_index < 0 or clip_index >= len(clips):
                raise IndexError(
                    f"Arrangement clip index {clip_index} out of range "
                    f"({len(clips)} clips on track {track_index})"
                )
            clip = clips[clip_index]
            if not clip.is_audio_clip:
                raise ValueError(f"Clip '{clip.name}' is not an audio clip")
        else:
            clip = self._get_audio_clip(track_index, clip_index)

        conversions = Live.Conversions
        # Live disables the Convert commands for some audio clips; this says
        # whether it would refuse (what exactly it checks is unmeasured).
        if not conversions.is_convertible_to_midi(self._song, clip):
            raise ValueError(f"Live can't convert clip '{clip.name}' to MIDI")
        member = _AUDIO_TO_MIDI_TYPES[kind]
        # AudioToMidiType: harmony_to_midi=0, melody_to_midi=1, drums_to_midi=2
        # (docs/live-api/coverage-12.4.16.md, Enums).
        live_type = getattr(conversions.AudioToMidiType, member)
        before = list(self._song.tracks)
        conversions.audio_to_midi_clip(self._song, clip, live_type)

        def converted() -> object:
            tracks = list(self._song.tracks)
            new = [i for i, t in enumerate(tracks) if not any(t == b for b in before)]
            if not new:
                return WAIT
            new_index = new[0]
            track = tracks[new_index]
            found = self._first_clip_on(track)
            if found is None:
                return WAIT
            where, index, midi_clip = found
            notes_count = len(midi_clip.get_all_notes_extended()) if midi_clip.is_midi_clip else 0
            result: dict[str, Any] = {
                "conversion": kind,
                "source": {
                    "track_index": track_index,
                    "clip_index": clip_index,
                    "arrangement": bool(arrangement),
                    "name": clip.name,
                },
                "track_index": new_index,
                "track_name": track.name,
                "clip": {
                    "view": where,
                    "clip_index": index,
                    "name": midi_clip.name,
                    "length": midi_clip.length,
                    "is_midi_clip": bool(midi_clip.is_midi_clip),
                },
                "notes_count": notes_count,
                "devices": self._summarize_devices(track.devices),
            }
            if where == "arrangement":
                result["clip"]["start_time"] = midi_clip.start_time
            if len(new) > 1:
                result["other_new_track_indices"] = new[1:]
            return result

        result = converted()
        if result is WAIT:
            # 200 ticks is 10-20 s, inside the 120 s command budget.
            return Deferred(converted, max_ticks=200)
        return cast("dict[str, Any]", result)

    @staticmethod
    def _first_clip_on(track: Track) -> tuple[str, int, Clip] | None:
        """The first Session clip on ``track``, else its first Arrangement
        clip, as (view, index, clip)."""
        for i, slot in enumerate(track.clip_slots):
            if slot.has_clip:
                return "session", i, slot.clip
        for i, arrangement_clip in enumerate(track.arrangement_clips):
            return "arrangement", i, arrangement_clip
        return None


# Live.Conversions.AudioToMidiType members, by the name the tool takes.
_AUDIO_TO_MIDI_TYPES: dict[str, str] = {
    "harmony": "harmony_to_midi",
    "melody": "melody_to_midi",
    "drums": "drums_to_midi",
}


# Fields modify_notes may change, with their ranges (mute is a bool).
_NOTE_FIELDS: dict[str, tuple[float, float]] = {
    "pitch": (0, 127),
    "start_time": (0.0, 1e6),
    "duration": (1e-6, 1e6),
    "velocity": (0.0, 127.0),
    "mute": (0, 1),
    "probability": (0.0, 1.0),
    "velocity_deviation": (-127.0, 127.0),
    "release_velocity": (0.0, 127.0),
}


# Before Live 12.4 there is no Envelope.create_event, so ramps are written as
# short steps.
_RAMP_STEP = 1.0 / 16  # beats
_RAMP_MAX_STEPS = 1024


def _parameter(device: Any, index: int | None, name: str | None) -> Any:
    """A device's parameter by index, or by its name (exact, then
    case-insensitive)."""
    params: list[Any] = list(device.parameters)
    names: list[str] = [str(p.name) for p in params]
    if name is not None:
        if name in names:
            return params[names.index(name)]
        folded = [n.lower() for n in names]
        if name.lower() in folded:
            return params[folded.index(name.lower())]
        listed = ", ".join(names)
        raise ValueError(f"{device.name} has no parameter {name!r}. It has: {listed}")
    if index is None or not 0 <= index < len(params):
        raise IndexError("Parameter index out of range")
    return params[index]


def envelope_parameter(surface: Any, track_index: int, target: dict[str, Any]) -> Any:
    """The parameter an envelope is for: ``mixer`` ("volume", "pan", "send:N"),
    or a device's by ``parameter_index`` or ``parameter_name``, the device by
    ``device_index`` or, inside racks, ``device_path``."""
    mixer, name = target.get("mixer"), target.get("parameter_name")
    index, path = target.get("parameter_index"), target.get("device_path")
    device_index = target.get("device_index")
    if mixer is not None or (path is None and name is None):
        param = surface._envelope_target(track_index, device_index, index, mixer)
    else:
        device = surface._get_device(track_index, device_index or 0, "track", path)
        param = _parameter(device, index, name)
    if not getattr(param, "is_enabled", True):
        raise ValueError(f"{param.name} is controlled by a macro: automate the macro")
    return param


def write_envelope(clip: Any, param: Any, points: list[dict[str, Any]], shape: str) -> int:
    """Replace ``param``'s envelope in ``clip`` with ``points``.

    "step" holds each value until the next point; "ramp" moves to the next one
    in a straight line or, where a point has ``curve`` (x1, y1, x2, y2, 0 to
    1), along Live's own curve: a cubic Bezier over the segment that starts
    there, y the fraction of the way to the next value. Two points at one time
    are a jump. The last value holds to the clip's end, and the first from its
    start. Returns how many events were written.
    """
    if shape not in ("step", "ramp"):
        raise ValueError('shape must be "step" or "ramp"')
    lo, hi = float(param.min), float(param.max)
    pts: list[tuple[float, float, tuple[float, ...] | None]] = []
    for p in points:
        value = min(hi, max(lo, float(p.get("value", 0.0))))
        pts.append((float(p.get("time", 0.0)), value, _curve(p.get("curve"))))
    pts.sort(key=lambda p: p[0])
    if shape == "step":
        if any(c for _, _, c in pts):
            raise ValueError('A curve needs shape "ramp"')
        stepped = pts[:1]
        for before, point in pairwise(pts):
            stepped += [(point[0], before[1], None), point]
        pts = stepped
    clip.clear_envelope(param)
    envelope = clip.create_automation_envelope(param)
    if hasattr(envelope, "create_event"):
        count = _write_events(envelope, pts)
    elif any(c for _, _, c in pts):
        raise RuntimeError("Curves need Live 12.4 or later")
    else:
        count = _write_steps(envelope, pts, float(clip.length))
    # A parameter moved by hand ignores its automation until this.
    re_enable = getattr(param, "re_enable_automation", None)
    if re_enable is not None:
        re_enable()
    return count


def _event_curve(event: Any) -> list[float] | None:
    """An event's curve as ``write_envelope`` takes it; None if straight."""
    c = getattr(event, "control_coefficients", None)
    if c is None:
        return None
    curve = [float(c.x1), float(c.y1), float(c.x2), float(c.y2)]
    # A line's two controls both lie on it.
    if abs(curve[0] - curve[1]) < 1e-6 and abs(curve[2] - curve[3]) < 1e-6:
        return None
    return curve


def _curve(value: object) -> tuple[float, ...] | None:
    if value is None:
        return None
    if not isinstance(value, (list, tuple)) or len(cast("list[object]", value)) != 4:
        raise ValueError("curve must be [x1, y1, x2, y2]")
    return tuple(finite_number(v, "curve", 0.0, 1.0) for v in cast("list[object]", value))


def _write_events(envelope: Any, pts: list[tuple[float, float, tuple[float, ...] | None]]) -> int:
    """One event per point, latest time first: Live straightens the curve of
    an event that has none after it. Events at one time keep their order (Live
    adds each after those already there)."""
    from Live.Envelope import EnvelopeEvent, EnvelopeEventControlCoefficients

    groups: list[list[tuple[float, float, tuple[float, ...] | None]]] = []
    for point in pts:
        if groups and groups[-1][0][0] == point[0]:
            if groups[-1][-1][1] == point[1]:
                # The same event twice; the later one's curve is what follows.
                groups[-1][-1] = point
                continue
            groups[-1].append(point)
        else:
            groups.append([point])
    for group in reversed(groups):
        for time, value, curve in group:
            straight = (0.5, 0.5, 0.5, 0.5)
            x1, y1, x2, y2 = curve or straight
            envelope.create_event(
                EnvelopeEvent(time, value, EnvelopeEventControlCoefficients(x1, y1, x2, y2))
            )
    return sum(len(g) for g in groups)


def _write_steps(
    envelope: Any, pts: list[tuple[float, float, tuple[float, ...] | None]], end: float
) -> int:
    """The points as flat steps, a ramp as many short ones (Live before 12.4)."""
    steps = 0
    for i, (time, value, _) in enumerate(pts):
        next_time, next_value = (pts[i + 1][0], pts[i + 1][1]) if i + 1 < len(pts) else (end, value)
        length = next_time - time
        if length <= 0:
            continue
        if next_value == value:
            envelope.insert_step(time, length, value)
            steps += 1
            continue
        count = max(1, min(_RAMP_MAX_STEPS, round(length / _RAMP_STEP)))
        for k in range(count):
            fraction = (k + 0.5) / count
            envelope.insert_step(
                time + length * k / count, length / count, value + (next_value - value) * fraction
            )
        steps += count
    return steps
