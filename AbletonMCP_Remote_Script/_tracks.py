"""Tracks: creating and deleting them, their mixer, master and return tracks,
routing, grouping and meters."""

from ._base import SurfaceBase


class TracksMixin(SurfaceBase):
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

    # ── Cue points / groove / scale / master & returns implementations ────────

    def _set_master_volume(self, value):
        self._song.master_track.mixer_device.volume.value = float(value)
        return {"volume": self._song.master_track.mixer_device.volume.value}

    def _set_master_pan(self, pan):
        self._song.master_track.mixer_device.panning.value = float(pan)
        return {"panning": self._song.master_track.mixer_device.panning.value}

    def _set_return_volume(self, return_index, value):
        track = self._get_return_track(return_index)
        track.mixer_device.volume.value = float(value)
        return {"return_index": return_index, "volume": track.mixer_device.volume.value}

    def _set_return_pan(self, return_index, pan):
        track = self._get_return_track(return_index)
        track.mixer_device.panning.value = float(pan)
        return {"return_index": return_index, "panning": track.mixer_device.panning.value}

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
