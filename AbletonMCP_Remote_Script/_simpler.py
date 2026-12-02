# pyright: strict
"""Simpler and its sample: playback mode, slices, sample range, warping, loading."""

from __future__ import annotations

import os
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any, cast

from ._base import SurfaceBase
from ._support import WAIT, Deferred, finite_number

if TYPE_CHECKING:
    from Live.Sample import Sample
    from Live.SimplerDevice import SimplerDevice


# Sample settings for each warp mode, with their ranges in Live 12.4.
_SAMPLE_WARP_SETTINGS: dict[str, tuple[float, float]] = {
    "beats_granulation_resolution": (0, 6),
    "beats_transient_envelope": (0, 100),
    "beats_transient_loop_mode": (0, 2),
    "tones_grain_size": (12, 100),
    "texture_grain_size": (2, 263),
    "texture_flux": (0, 100),
    "complex_pro_formants": (0, 100),
    "complex_pro_envelope": (8, 256),
}

# What simpler_sample_action can do, and whether it needs a sample.
_SAMPLE_ACTIONS = ("reverse", "crop", "warp_double", "warp_half", "warp_as", "reset_slices")


class SimplerMixin(SurfaceBase):
    # ── Simpler / sample implementations ──────────────────────────────────────

    def _get_simpler(
        self,
        track_index: int,
        device_index: int,
        track_type: str | None = "track",
        device_path: Iterable[object] | None = None,
    ) -> SimplerDevice:
        """Return a Simpler device, raising if the device isn't a Simpler.

        Simpler-specific attributes are accessed via getattr because the base
        Device type doesn't statically expose them.
        """
        device = self._get_device(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        if device.class_name != "OriginalSimpler":
            raise Exception(f"Device '{device.name}' is not a Simpler")
        return cast("SimplerDevice", device)

    def _get_simpler_info(
        self,
        track_index: int,
        device_index: int,
        track_type: str | None = "track",
        device_path: Iterable[object] | None = None,
    ) -> dict[str, Any]:
        simpler = self._get_simpler(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        sample: Sample | None = getattr(simpler, "sample", None)
        info: dict[str, Any] = {
            "track_index": track_index,
            "device_index": device_index,
            "name": simpler.name,
            "playback_mode": int(getattr(simpler, "playback_mode", 0)),
            "has_sample": sample is not None,
            "voices": self._safe_song_property_of(simpler, "voices", None),
            "retrigger": self._safe_song_property_of(simpler, "retrigger", None),
            "pitch_bend_range": self._safe_song_property_of(simpler, "pitch_bend_range", None),
            "multi_sample_mode": self._safe_song_property_of(simpler, "multi_sample_mode", None),
            "can_warp_as": self._safe_song_property_of(simpler, "can_warp_as", None),
        }
        if sample is not None:
            slices: list[int] = list(getattr(sample, "slices", []))
            info["sample"] = {
                "file_path": sample.file_path,
                "length": sample.length,
                "gain": sample.gain,
                "warping": sample.warping,
                "slice_count": len(slices),
                "slices": slices,
                "warp_mode": self._safe_song_property_of(sample, "warp_mode", None),
                "warp_settings": {
                    name: self._safe_song_property_of(sample, name, None)
                    for name in _SAMPLE_WARP_SETTINGS
                },
            }
        return info

    def _set_simpler_playback_mode(
        self,
        track_index: int,
        device_index: int,
        mode: int,
        track_type: str | None = "track",
        device_path: Iterable[object] | None = None,
    ) -> dict[str, Any]:
        simpler = self._get_simpler(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        current = simpler.playback_mode
        simpler.playback_mode = type(current)(int(mode))
        return {
            "device_index": device_index,
            "playback_mode": int(simpler.playback_mode),
        }

    def _slice_sample(
        self,
        track_index: int,
        device_index: int,
        style: int | None,
        region_count: int | None,
        sensitivity: float | None,
        track_type: str | None = "track",
        device_path: Iterable[object] | None = None,
    ) -> dict[str, Any]:
        simpler = self._get_simpler(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        sample: Sample | None = getattr(simpler, "sample", None)
        if sample is None:
            raise Exception("Simpler has no sample loaded")
        # PlaybackMode.slicing == 2. Construct the right enum from the int.
        current = simpler.playback_mode
        simpler.playback_mode = type(current)(2)
        if style is not None:
            sample.slicing_style = type(sample.slicing_style)(int(style))
        if region_count is not None:
            sample.slicing_region_count = int(region_count)
        if sensitivity is not None:
            sample.slicing_sensitivity = float(sensitivity)
        return {
            "track_index": track_index,
            "device_index": device_index,
            "playback_mode": int(simpler.playback_mode),
            "slice_count": len(list(sample.slices)),
        }

    def _add_slice(
        self,
        track_index: int,
        device_index: int,
        slice_time: int,
        track_type: str | None = "track",
        device_path: Iterable[object] | None = None,
    ) -> dict[str, Any]:
        simpler = self._get_simpler(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        sample: Sample | None = getattr(simpler, "sample", None)
        if sample is None:
            raise Exception("Simpler has no sample loaded")
        sample.insert_slice(int(slice_time))
        return {"device_index": device_index, "slice_count": len(list(sample.slices))}

    def _remove_slice(
        self,
        track_index: int,
        device_index: int,
        slice_time: int,
        track_type: str | None = "track",
        device_path: Iterable[object] | None = None,
    ) -> dict[str, Any]:
        simpler = self._get_simpler(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        sample: Sample | None = getattr(simpler, "sample", None)
        if sample is None:
            raise Exception("Simpler has no sample loaded")
        sample.remove_slice(int(slice_time))
        return {"device_index": device_index, "slice_count": len(list(sample.slices))}

    def _clear_slices(
        self,
        track_index: int,
        device_index: int,
        track_type: str | None = "track",
        device_path: Iterable[object] | None = None,
    ) -> dict[str, Any]:
        simpler = self._get_simpler(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        sample: Sample | None = getattr(simpler, "sample", None)
        if sample is None:
            raise Exception("Simpler has no sample loaded")
        sample.clear_slices()
        return {"device_index": device_index, "cleared": True}

    def _set_sample_gain(
        self,
        track_index: int,
        device_index: int,
        gain: float,
        track_type: str | None = "track",
        device_path: Iterable[object] | None = None,
    ) -> dict[str, Any]:
        simpler = self._get_simpler(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        sample: Sample | None = getattr(simpler, "sample", None)
        if sample is None:
            raise Exception("Simpler has no sample loaded")
        sample.gain = float(gain)
        return {"device_index": device_index, "gain": sample.gain}

    # ── Live API additions (docs/live-api/findings-12.4.16.md) ────────────────

    def _load_sample_file(
        self,
        track_index: int,
        device_index: int,
        file_path: str | None,
        track_type: str | None = "track",
        device_path: Iterable[object] | None = None,
    ) -> Deferred:
        """Load an audio file from disk into a Simpler (Live 12.4+)."""
        simpler = self._get_simpler(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        path = os.path.abspath(os.path.expanduser(str(file_path or "")))
        if not os.path.isfile(path):
            raise ValueError(f"No file at {path}")
        replace = getattr(simpler, "replace_sample", None)
        if replace is None:
            raise RuntimeError(
                "This Live has no Simpler.replace_sample; it needs Live 12.4 or later"
            )
        replace(path)
        name = os.path.basename(path)

        def loaded() -> object:
            sample: Sample | None = getattr(simpler, "sample", None)
            loaded_path = getattr(sample, "file_path", "") if sample is not None else ""
            if not loaded_path or os.path.basename(loaded_path) != name:
                return WAIT
            return {
                "device": simpler.name,
                "file_path": loaded_path,
                "length": getattr(sample, "length", None),
                "sample_rate": getattr(sample, "sample_rate", None),
            }

        return Deferred(loaded, max_ticks=100)

    # ── Simpler sample-range / warp implementations ───────────────────────────

    def _set_simpler_sample_range(
        self,
        track_index: int,
        device_index: int,
        start: int,
        end: int,
        track_type: str | None = "track",
        device_path: Iterable[object] | None = None,
    ) -> dict[str, Any]:
        simpler = self._get_simpler(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        sample: Sample | None = getattr(simpler, "sample", None)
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
        self,
        track_index: int,
        device_index: int,
        warping: bool,
        warp_mode: int | None,
        track_type: str | None = "track",
        device_path: Iterable[object] | None = None,
    ) -> dict[str, Any]:
        simpler = self._get_simpler(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        sample: Sample | None = getattr(simpler, "sample", None)
        if sample is None:
            raise Exception("Simpler has no sample loaded")
        sample.warping = bool(warping)
        if warp_mode is not None:
            sample.warp_mode = type(sample.warp_mode)(int(warp_mode))
        return {"device_index": device_index, "warping": sample.warping}

    def _set_simpler_options(
        self,
        track_index: int,
        device_index: int,
        voices: int | None = None,
        retrigger: bool | None = None,
        pitch_bend_range: int | None = None,
        track_type: str | None = "track",
        device_path: Iterable[object] | None = None,
    ) -> dict[str, Any]:
        simpler = self._get_simpler(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        if voices is not None:
            simpler.voices = int(finite_number(voices, "voices", 0, 32))
        if retrigger is not None:
            simpler.retrigger = bool(retrigger)
        if pitch_bend_range is not None:
            simpler.pitch_bend_range = int(
                finite_number(pitch_bend_range, "pitch_bend_range", 0, 48)
            )
        return {
            "device": simpler.name,
            "voices": simpler.voices,
            "retrigger": simpler.retrigger,
            "pitch_bend_range": simpler.pitch_bend_range,
        }

    def _simpler_sample_action(
        self,
        track_index: int,
        device_index: int,
        action: str,
        beats: float | None = None,
        track_type: str | None = "track",
        device_path: Iterable[object] | None = None,
    ) -> dict[str, Any]:
        """Reverse, crop, double/halve the warp tempo, warp as N beats, reset slices."""
        simpler = self._get_simpler(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        if action not in _SAMPLE_ACTIONS:
            raise ValueError(f"action must be one of {_SAMPLE_ACTIONS}")
        sample = simpler.sample
        if sample is None:
            raise Exception("The Simpler has no sample")
        if action == "reverse":
            simpler.reverse()
        elif action == "crop":
            simpler.crop()
        elif action == "warp_double":
            simpler.warp_double()
        elif action == "warp_half":
            simpler.warp_half()
        elif action == "warp_as":
            if beats is None:
                raise ValueError("warp_as needs beats (the length to warp the region to)")
            if not simpler.can_warp_as:
                raise Exception("warp_as is not available for this sample now")
            simpler.warp_as(finite_number(beats, "beats", 0.01, 1e4))
        else:
            sample.reset_slices()
        return {
            "action": action,
            **self._get_simpler_info(track_index, device_index, track_type, device_path),
        }

    def _move_slice(
        self,
        track_index: int,
        device_index: int,
        old_time: int,
        new_time: int,
        track_type: str | None = "track",
        device_path: Iterable[object] | None = None,
    ) -> dict[str, Any]:
        """Move a slice point (in sample frames)."""
        simpler = self._get_simpler(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        sample = simpler.sample
        if sample is None:
            raise Exception("The Simpler has no sample")
        if int(old_time) not in list(sample.slices):
            raise ValueError(f"No slice at frame {old_time}")
        moved = sample.move_slice(
            int(old_time), int(finite_number(new_time, "new_time", 0, sample.length))
        )
        return {"moved_to": int(moved), "slices": list(sample.slices)}

    def _set_sample_warp_settings(
        self,
        track_index: int,
        device_index: int,
        settings: dict[str, Any],
        track_type: str | None = "track",
        device_path: Iterable[object] | None = None,
    ) -> dict[str, Any]:
        """Set the sample's per-warp-mode settings (grain size, formants, ...)."""
        simpler = self._get_simpler(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        sample = simpler.sample
        if sample is None:
            raise Exception("The Simpler has no sample")
        unknown = sorted(set(settings) - set(_SAMPLE_WARP_SETTINGS))
        if unknown:
            raise ValueError(f"Unknown settings {unknown}; known: {sorted(_SAMPLE_WARP_SETTINGS)}")
        for name, value in settings.items():
            lo, hi = _SAMPLE_WARP_SETTINGS[name]
            number = finite_number(value, name, lo, hi)
            setattr(
                sample,
                name,
                int(number)
                if name == "beats_transient_loop_mode" or name == "beats_granulation_resolution"
                else number,
            )
        return {name: getattr(sample, name) for name in _SAMPLE_WARP_SETTINGS}
