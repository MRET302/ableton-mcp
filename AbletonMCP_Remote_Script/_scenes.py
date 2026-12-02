# pyright: strict
"""Scenes: listing, creating, deleting, firing, renaming, tempo."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ._base import SurfaceBase
from ._support import SIGNATURE_DENOMINATORS, TEMPO_RANGE, finite_number

if TYPE_CHECKING:
    from Live.Scene import Scene


def _scene_signature(scene: Scene) -> dict[str, Any]:
    """The scene's own time signature, or None when it has none."""
    if not scene.time_signature_enabled:
        return {"time_signature": None}
    return {
        "time_signature": f"{scene.time_signature_numerator}/{scene.time_signature_denominator}"
    }


class ScenesMixin(SurfaceBase):
    # ── Scene implementations ─────────────────────────────────────────────────

    def _get_scenes(self) -> dict[str, Any]:
        scenes: list[dict[str, Any]] = []
        for i, scene in enumerate(self._song.scenes):
            scenes.append(
                {
                    "index": i,
                    "name": scene.name,
                    "tempo": scene.tempo,
                    "tempo_enabled": scene.tempo_enabled,
                    "is_empty": scene.is_empty,
                    **_scene_signature(scene),
                }
            )
        return {"scene_count": len(scenes), "scenes": scenes}

    def _create_scene(self, index: int) -> dict[str, Any]:
        self._song.create_scene(index)
        new_index = len(self._song.scenes) - 1 if index == -1 else index
        return {"index": new_index, "name": self._song.scenes[new_index].name}

    def _delete_scene(self, scene_index: int) -> dict[str, Any]:
        self._get_scene(scene_index)
        self._song.delete_scene(scene_index)
        return {"deleted_scene_index": scene_index, "scene_count": len(self._song.scenes)}

    def _fire_scene(self, scene_index: int) -> dict[str, Any]:
        self._get_scene(scene_index).fire()
        return {"scene_index": scene_index, "fired": True}

    def _set_scene_name(self, scene_index: int, name: str) -> dict[str, Any]:
        scene = self._get_scene(scene_index)
        scene.name = name
        return {"scene_index": scene_index, "name": scene.name}

    def _set_scene_tempo(self, scene_index: int, tempo: float) -> dict[str, Any]:
        scene = self._get_scene(scene_index)
        scene.tempo = finite_number(tempo, "tempo", *TEMPO_RANGE)
        scene.tempo_enabled = True
        return {"scene_index": scene_index, "tempo": scene.tempo}

    def _capture_scene(self) -> dict[str, Any]:
        """Capture the playing clips into a new scene after the selected one."""
        before = len(self._song.scenes)
        self._song.capture_and_insert_scene()
        scenes = list(self._song.scenes)
        selected = self._song.view.selected_scene
        index = next((i for i, scene in enumerate(scenes) if scene == selected), len(scenes) - 1)
        return {
            "scene_index": index,
            "name": scenes[index].name,
            "scene_count": len(scenes),
            "created": len(scenes) > before,
        }

    def _set_scene_time_signature(
        self, scene_index: int, numerator: int | None, denominator: int = 4
    ) -> dict[str, Any]:
        """Give a scene its own time signature, or (numerator None) remove it."""
        scene = self._get_scene(scene_index)
        if numerator is None:
            scene.time_signature_enabled = False
        else:
            top = int(finite_number(numerator, "numerator", 1, 99))
            if denominator not in SIGNATURE_DENOMINATORS:
                raise ValueError(f"denominator must be one of {SIGNATURE_DENOMINATORS}")
            scene.time_signature_numerator = top
            scene.time_signature_denominator = int(denominator)
            scene.time_signature_enabled = True
        return {"scene_index": scene_index, "name": scene.name, **_scene_signature(scene)}

    def _duplicate_scene(self, scene_index: int) -> dict[str, Any]:
        """Duplicate a scene (and its clips) right after itself."""
        self._get_scene(scene_index)
        self._song.duplicate_scene(scene_index)
        new_index = scene_index + 1
        return {
            "scene_index": new_index,
            "name": self._song.scenes[new_index].name,
            "scene_count": len(self._song.scenes),
        }
