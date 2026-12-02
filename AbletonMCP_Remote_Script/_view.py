# pyright: strict
"""Selection and Live's views."""

from __future__ import annotations

from typing import Any

from ._base import SurfaceBase


class ViewMixin(SurfaceBase):
    # ── Selection / navigation implementations ────────────────────────────────

    def _select_track(self, track_index: int) -> dict[str, Any]:
        track = self._get_track(track_index)
        self._song.view.selected_track = track
        return {"selected_track": track.name}

    def _select_scene(self, scene_index: int) -> dict[str, Any]:
        scene = self._get_scene(scene_index)
        self._song.view.selected_scene = scene
        return {"selected_scene": scene.name}

    def _select_clip(self, track_index: int, clip_index: int) -> dict[str, Any]:
        clip_slot = self._get_clip_slot(track_index, clip_index)
        self._song.view.highlighted_clip_slot = clip_slot
        if clip_slot.has_clip:
            self._song.view.detail_clip = clip_slot.clip
        return {"track_index": track_index, "clip_index": clip_index}

    def _select_device(
        self,
        track_index: int,
        device_index: int,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        device = self._get_device(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        self._song.view.select_device(device)
        return {
            "track_index": track_index,
            "device_index": device_index,
            "device_name": device.name,
        }

    def _show_view(self, view_name: str) -> dict[str, Any]:
        self.application().view.show_view(view_name)
        return {"view": view_name, "shown": True}

    def _hide_view(self, view_name: str) -> dict[str, Any]:
        self.application().view.hide_view(view_name)
        return {"view": view_name, "hidden": True}

    def _set_follow_song(self, on: bool) -> dict[str, Any]:
        self._song.view.follow_song = bool(on)
        return {"follow_song": bool(on)}

    # ── Capability discovery / observability implementations ──────────────────

    def _get_selection(self) -> dict[str, Any]:
        view = self._song.view
        track_index = None
        for i, track in enumerate(self._song.tracks):
            if track == view.selected_track:
                track_index = i
                break
        scene_index = None
        for i, scene in enumerate(self._song.scenes):
            if scene == view.selected_scene:
                scene_index = i
                break
        selected_device = None
        try:
            # None on a track with no devices, though the stub does not say so.
            device = view.selected_track.view.selected_device
            selected_device = device.name if device is not None else None
        except (AttributeError, RuntimeError):
            pass
        parameter = view.selected_parameter
        selected_parameter = None
        if parameter is not None:
            owner = getattr(parameter, "canonical_parent", None)
            selected_parameter = {
                "name": parameter.name,
                "value": parameter.value,
                "display_value": parameter.str_for_value(parameter.value),
                "device": getattr(owner, "name", None),
            }
        appointed = self._song.appointed_device
        detail_clip = view.detail_clip
        return {
            "selected_track_index": track_index,
            "selected_track_name": getattr(view.selected_track, "name", None),
            "selected_scene_index": scene_index,
            "selected_device": selected_device,
            "selected_parameter": selected_parameter,
            "appointed_device": appointed.name if appointed is not None else None,
            "detail_clip": detail_clip.name if detail_clip is not None else None,
            "focused_view": self._safe_song_property_of(
                self.application().view, "focused_document_view", None
            ),
        }
