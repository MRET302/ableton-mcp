"""Scenes: the Session view's horizontal rows."""

from typing import Any

from mcp.server.mcpserver import Context

from ..app import tool
from ..commands import CommandName
from ..connection import send


@tool()
def get_scenes(ctx: Context) -> dict[str, Any]:
    """List all scenes with their name, tempo, and whether they're empty."""
    result = send(CommandName.GET_SCENES)
    return result


@tool()
def create_scene(ctx: Context, index: int = -1) -> str:
    """
    Create a new scene.

    Parameters:
    - index: The index to insert the scene at (-1 = end of list)
    """
    result = send(CommandName.CREATE_SCENE, {"index": index})
    return f"Created scene at index {result.get('index')}"


@tool()
def delete_scene(ctx: Context, scene_index: int) -> str:
    """
    Delete a scene.

    Parameters:
    - scene_index: The index of the scene to delete
    """
    send(CommandName.DELETE_SCENE, {"scene_index": scene_index})
    return f"Deleted scene {scene_index}"


@tool()
def fire_scene(ctx: Context, scene_index: int) -> str:
    """
    Launch a scene (fires every clip in that scene row).

    Parameters:
    - scene_index: The index of the scene to fire
    """
    send(CommandName.FIRE_SCENE, {"scene_index": scene_index})
    return f"Fired scene {scene_index}"


@tool()
def set_scene_name(ctx: Context, scene_index: int, name: str) -> str:
    """
    Rename a scene.

    Parameters:
    - scene_index: The index of the scene
    - name: The new scene name
    """
    send(CommandName.SET_SCENE_NAME, {"scene_index": scene_index, "name": name})
    return f"Renamed scene {scene_index} to '{name}'"


@tool()
def set_scene_tempo(ctx: Context, scene_index: int, tempo: float) -> str:
    """
    Set a scene's tempo (enables per-scene tempo so firing it changes the BPM).

    Parameters:
    - scene_index: The index of the scene
    - tempo: The tempo in BPM to apply when the scene is fired
    """
    send(CommandName.SET_SCENE_TEMPO, {"scene_index": scene_index, "tempo": tempo})
    return f"Set scene {scene_index} tempo to {tempo} BPM"
