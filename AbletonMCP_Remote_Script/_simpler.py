"""Simpler and its sample: playback mode, slices, sample range, warping, loading."""

import os

from ._base import SurfaceBase
from ._support import WAIT, Deferred


class SimplerMixin(SurfaceBase):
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

    # ── Live API additions (docs/live-api/findings-12.4.16.md) ────────────────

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
