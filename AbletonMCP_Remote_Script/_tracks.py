# pyright: strict
"""Tracks: creating and deleting them, their mixer, master and return tracks,
routing, grouping and meters."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ._base import SurfaceBase
from ._support import finite_number

if TYPE_CHECKING:
    from Live.Track import Track


# Live's MixerDevice.panning_mode and crossfade_assign, by name.
_PANNING_MODES = {0: "stereo", 1: "split"}
_CROSSFADE = {0: "A", 1: "none", 2: "B"}


class TracksMixin(SurfaceBase):
    def _get_track_info(self, track_index: int) -> dict[str, Any]:
        """Get information about a track"""
        try:
            track = self._get_track(track_index)

            # Get clip slots
            clip_slots: list[dict[str, Any]] = []
            for slot_index, slot in enumerate(track.clip_slots):
                clip_info: dict[str, Any] | None = None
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
            sends: list[dict[str, Any]] = []
            for send_index, send in enumerate(track.mixer_device.sends):
                sends.append({"index": send_index, "value": send.value})

            # Get devices
            devices: list[dict[str, Any]] = []
            for device_index, device in enumerate(track.devices):
                devices.append(
                    {
                        "index": device_index,
                        "name": device.name,
                        "class_name": device.class_name,
                        "type": self._get_device_type(device),
                        "is_active": self._safe_song_property_of(device, "is_active", True),
                    }
                )

            def read(attr: str, default: Any = None) -> Any:
                return self._safe_song_property_of(track, attr, default)

            group = read("group_track")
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
                "panning_mode": _PANNING_MODES.get(
                    int(self._safe_song_property_of(track.mixer_device, "panning_mode", 0)),
                    "stereo",
                ),
                "crossfade_assign": _CROSSFADE.get(
                    int(self._safe_song_property_of(track.mixer_device, "crossfade_assign", 1)),
                    "none",
                ),
                "muted_via_solo": read("muted_via_solo"),
                "is_frozen": read("is_frozen", False),
                "can_be_frozen": read("can_be_frozen", False),
                "is_grouped": read("is_grouped", False),
                "group_track": group.name if group is not None else None,
                "is_visible": read("is_visible", True),
                "clip_slots": clip_slots,
                "devices": devices,
            }
            return result
        except Exception as e:
            self.log_message("Error getting track info: " + str(e))
            raise

    def _create_midi_track(self, index: int) -> dict[str, Any]:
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

    def _set_track_name(self, track_index: int, name: str) -> dict[str, Any]:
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

    def _set_track_volume(self, track_index: int, value: float) -> dict[str, Any]:
        track = self._get_track(track_index)
        track.mixer_device.volume.value = float(value)
        return {"track_index": track_index, "volume": track.mixer_device.volume.value}

    def _set_track_pan(self, track_index: int, pan: float) -> dict[str, Any]:
        track = self._get_track(track_index)
        track.mixer_device.panning.value = float(pan)
        return {"track_index": track_index, "panning": track.mixer_device.panning.value}

    def _set_track_send(self, track_index: int, send_index: int, value: float) -> dict[str, Any]:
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

    def _set_track_mute(self, track_index: int, mute: bool) -> dict[str, Any]:
        track = self._get_track(track_index)
        track.mute = bool(mute)
        return {"track_index": track_index, "mute": track.mute}

    def _set_track_solo(self, track_index: int, solo: bool) -> dict[str, Any]:
        track = self._get_track(track_index)
        track.solo = bool(solo)
        return {"track_index": track_index, "solo": track.solo}

    def _set_track_arm(self, track_index: int, arm: bool) -> dict[str, Any]:
        track = self._get_track(track_index)
        if not track.can_be_armed:
            # A track that can't be armed (a group, or a track with no input)
            # is already disarmed, so disarming it is done, not an error.
            if arm:
                raise Exception(f"Track {track_index} cannot be armed")
            return {"track_index": track_index, "arm": False}
        track.arm = bool(arm)
        return {"track_index": track_index, "arm": track.arm}

    def _set_track_color(self, track_index: int, color: int) -> dict[str, Any]:
        track = self._get_track(track_index)
        track.color = int(color)
        return {"track_index": track_index, "color": track.color}

    # ── Track management implementations ──────────────────────────────────────

    def _create_audio_track(self, index: int) -> dict[str, Any]:
        self._song.create_audio_track(index)
        new_index = len(self._song.tracks) - 1 if index == -1 else index
        track = self._song.tracks[new_index]
        return {"index": new_index, "name": track.name}

    def _create_return_track(self) -> dict[str, Any]:
        self._song.create_return_track()
        idx = len(self._song.return_tracks) - 1
        return {"index": idx, "name": self._song.return_tracks[idx].name}

    def _delete_track(self, track_index: int) -> dict[str, Any]:
        name = self._get_track(track_index).name
        self._song.delete_track(track_index)
        return {"deleted_track": name, "track_count": len(self._song.tracks)}

    def _duplicate_track(self, track_index: int) -> dict[str, Any]:
        self._get_track(track_index)
        self._song.duplicate_track(track_index)
        new_index = track_index + 1
        return {"new_index": new_index, "name": self._song.tracks[new_index].name}

    # ── Cue points / groove / scale / master & returns implementations ────────

    def _set_master_volume(self, value: float) -> dict[str, Any]:
        self._song.master_track.mixer_device.volume.value = float(value)
        return {"volume": self._song.master_track.mixer_device.volume.value}

    def _set_master_pan(self, pan: float) -> dict[str, Any]:
        self._song.master_track.mixer_device.panning.value = float(pan)
        return {"panning": self._song.master_track.mixer_device.panning.value}

    def _set_return_volume(self, return_index: int, value: float) -> dict[str, Any]:
        track = self._get_return_track(return_index)
        track.mixer_device.volume.value = float(value)
        return {"return_index": return_index, "volume": track.mixer_device.volume.value}

    def _set_return_pan(self, return_index: int, pan: float) -> dict[str, Any]:
        track = self._get_return_track(return_index)
        track.mixer_device.panning.value = float(pan)
        return {"return_index": return_index, "panning": track.mixer_device.panning.value}

    def _get_return_tracks(self) -> dict[str, Any]:
        """List the return tracks with their mixer state and devices."""
        returns: list[dict[str, Any]] = []
        for index, track in enumerate(self._song.return_tracks):
            devices: list[dict[str, Any]] = []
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

    def _get_track_routing(self, track_index: int) -> dict[str, Any]:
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
    def _safe_monitoring_state(track: Track) -> int | None:
        try:
            return track.current_monitoring_state
        except (AttributeError, RuntimeError):
            return None

    def _set_track_input_routing(self, track_index: int, routing_name: str) -> dict[str, Any]:
        track = self._get_track(track_index)
        for routing in track.available_input_routing_types:
            if routing.display_name == routing_name:
                track.input_routing_type = routing
                return {"track_index": track_index, "input_routing": routing.display_name}
        raise Exception(f"Input routing '{routing_name}' not found")

    def _set_track_output_routing(self, track_index: int, routing_name: str) -> dict[str, Any]:
        track = self._get_track(track_index)
        for routing in track.available_output_routing_types:
            if routing.display_name == routing_name:
                track.output_routing_type = routing
                return {"track_index": track_index, "output_routing": routing.display_name}
        raise Exception(f"Output routing '{routing_name}' not found")

    def _set_track_monitoring(self, track_index: int, state: int) -> dict[str, Any]:
        track = self._get_track(track_index)
        if getattr(track, "is_foldable", False):
            raise ValueError(
                f"Track {track_index} is a group track; group tracks have no monitoring state"
            )
        track.current_monitoring_state = int(state)
        return {"track_index": track_index, "monitoring_state": track.current_monitoring_state}

    def _set_group_fold(self, track_index: int, folded: bool) -> dict[str, Any]:
        track = self._get_track(track_index)
        if not track.is_foldable:
            raise Exception(f"Track {track_index} is not a group track")
        track.fold_state = bool(folded)
        return {"track_index": track_index, "fold_state": track.fold_state}

    # ── Capability discovery / observability implementations ──────────────────

    def _get_meters(self) -> dict[str, Any]:
        """Per-track and master meter levels, 0.0-1.0.

        Live's ``output_meter_level`` is a peak hold: it keeps the loudest
        recent value for about a second, then decays (probed in 12.4.16:
        identical across reads while playing, still 0.77 for ~1 s after
        stopping). ``output_meter_left``/``right`` are instantaneous, so
        ``output_now`` is their maximum.
        """

        def track_meter(track: Track) -> dict[str, Any]:
            left = self._safe_song_property_of(track, "output_meter_left", 0.0)
            right = self._safe_song_property_of(track, "output_meter_right", 0.0)
            return {
                "output_now": max(left, right),
                "output_left": left,
                "output_right": right,
                "output_level": self._safe_song_property_of(track, "output_meter_level", 0.0),
                "input_level": self._safe_song_property_of(track, "input_meter_level", 0.0),
            }

        tracks: list[dict[str, Any]] = []
        for i, track in enumerate(self._song.tracks):
            meter = track_meter(track)
            meter["index"] = i
            meter["name"] = track.name
            tracks.append(meter)
        return {"tracks": tracks, "master": track_meter(self._song.master_track)}

    def _delete_return_track(self, return_index: int) -> dict[str, Any]:
        track = self._get_return_track(return_index)
        name = track.name
        self._song.delete_return_track(return_index)
        return {
            "deleted": name,
            "return_index": return_index,
            "return_track_count": len(self._song.return_tracks),
        }

    def _set_track_panning(
        self,
        track_index: int,
        mode: str | None = None,
        left: float | None = None,
        right: float | None = None,
        track_type: str | None = "track",
    ) -> dict[str, Any]:
        """Stereo or split-stereo panning; left/right are -1..1 in split mode."""
        track = self._get_any_track(track_index, track_type)
        mixer = track.mixer_device
        if mode is not None:
            modes = {name: value for value, name in _PANNING_MODES.items()}
            if mode not in modes:
                raise ValueError(f"mode must be one of {sorted(modes)}")
            mixer.panning_mode = modes[mode]
        for value, param, name in (
            (left, mixer.left_split_stereo, "left"),
            (right, mixer.right_split_stereo, "right"),
        ):
            if value is not None:
                param.value = finite_number(value, name, param.min, param.max)
        return {
            "track_index": track_index,
            "panning_mode": _PANNING_MODES.get(int(mixer.panning_mode), "stereo"),
            "left": mixer.left_split_stereo.value,
            "right": mixer.right_split_stereo.value,
        }

    def _set_crossfade_assign(
        self, track_index: int, assign: str, track_type: str | None = "track"
    ) -> dict[str, Any]:
        track = self._get_any_track(track_index, track_type)
        values = {name: value for value, name in _CROSSFADE.items()}
        if assign not in values:
            raise ValueError(f"assign must be one of {sorted(values)}")
        track.mixer_device.crossfade_assign = values[assign]
        return {
            "track_index": track_index,
            "crossfade_assign": _CROSSFADE[int(track.mixer_device.crossfade_assign)],
        }

    def _set_master_mixer(
        self, crossfader: float | None = None, cue_volume: float | None = None
    ) -> dict[str, Any]:
        mixer = self._song.master_track.mixer_device
        if crossfader is not None:
            mixer.crossfader.value = finite_number(
                crossfader, "crossfader", mixer.crossfader.min, mixer.crossfader.max
            )
        if cue_volume is not None:
            mixer.cue_volume.value = finite_number(
                cue_volume, "cue_volume", mixer.cue_volume.min, mixer.cue_volume.max
            )
        return {"crossfader": mixer.crossfader.value, "cue_volume": mixer.cue_volume.value}
