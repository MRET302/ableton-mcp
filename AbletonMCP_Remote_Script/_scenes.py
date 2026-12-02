"""Scenes: listing, creating, deleting, firing, renaming, tempo."""

from ._base import SurfaceBase
from ._support import TEMPO_RANGE, finite_number


class ScenesMixin(SurfaceBase):
    # ── Scene implementations ─────────────────────────────────────────────────

    def _get_scenes(self):
        scenes = []
        for i, scene in enumerate(self._song.scenes):
            scenes.append(
                {
                    "index": i,
                    "name": scene.name,
                    "tempo": scene.tempo,
                    "tempo_enabled": scene.tempo_enabled,
                    "is_empty": scene.is_empty,
                }
            )
        return {"scene_count": len(scenes), "scenes": scenes}

    def _create_scene(self, index):
        self._song.create_scene(index)
        new_index = len(self._song.scenes) - 1 if index == -1 else index
        return {"index": new_index, "name": self._song.scenes[new_index].name}

    def _delete_scene(self, scene_index):
        self._get_scene(scene_index)
        self._song.delete_scene(scene_index)
        return {"deleted_scene_index": scene_index, "scene_count": len(self._song.scenes)}

    def _fire_scene(self, scene_index):
        self._get_scene(scene_index).fire()
        return {"scene_index": scene_index, "fired": True}

    def _set_scene_name(self, scene_index, name):
        scene = self._get_scene(scene_index)
        scene.name = name
        return {"scene_index": scene_index, "name": scene.name}

    def _set_scene_tempo(self, scene_index, tempo):
        scene = self._get_scene(scene_index)
        scene.tempo = finite_number(tempo, "tempo", *TEMPO_RANGE)
        scene.tempo_enabled = True
        return {"scene_index": scene_index, "tempo": scene.tempo}
