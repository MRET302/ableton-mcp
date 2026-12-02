"""Clips: session clip slots, clip properties, notes, envelopes and warp markers."""

import os

from ._base import SurfaceBase
from ._support import finite_number


class ClipsMixin(SurfaceBase):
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

    # ── Deep clip editing implementations ─────────────────────────────────────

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

    # ── Capability discovery / observability implementations ──────────────────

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

    # ── Live API additions (docs/live-api/findings-12.4.16.md) ────────────────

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

    def _remove_warp_marker(self, track_index, clip_index, beat_time):
        clip = self._get_audio_clip(track_index, clip_index)
        before = len(clip.warp_markers)
        clip.remove_warp_marker(finite_number(beat_time, "beat_time", -1e7, 1e7))
        markers = self._warp_markers(clip)
        return {"removed": len(markers) < before, "warp_markers": markers}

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
