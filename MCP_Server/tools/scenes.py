"""Scenes: the Session view's horizontal rows."""

import json

from mcp.server.fastmcp import Context

from ..app import mcp
from ..commands import CommandName
from ..connection import _send, logger


@mcp.tool()
def get_scenes(ctx: Context) -> str:
    """List all scenes with their name, tempo, and whether they're empty."""
    try:
        result = _send(CommandName.GET_SCENES)
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting scenes: {str(e)}")
        return f"Error getting scenes: {str(e)}"


@mcp.tool()
def create_scene(ctx: Context, index: int = -1) -> str:
    """
    Create a new scene.

    Parameters:
    - index: The index to insert the scene at (-1 = end of list)
    """
    try:
        result = _send(CommandName.CREATE_SCENE, {"index": index})
        return f"Created scene at index {result.get('index')}"
    except Exception as e:
        logger.error(f"Error creating scene: {str(e)}")
        return f"Error creating scene: {str(e)}"


@mcp.tool()
def delete_scene(ctx: Context, scene_index: int) -> str:
    """
    Delete a scene.

    Parameters:
    - scene_index: The index of the scene to delete
    """
    try:
        _send(CommandName.DELETE_SCENE, {"scene_index": scene_index})
        return f"Deleted scene {scene_index}"
    except Exception as e:
        logger.error(f"Error deleting scene: {str(e)}")
        return f"Error deleting scene: {str(e)}"


@mcp.tool()
def fire_scene(ctx: Context, scene_index: int) -> str:
    """
    Launch a scene (fires every clip in that scene row).

    Parameters:
    - scene_index: The index of the scene to fire
    """
    try:
        _send(CommandName.FIRE_SCENE, {"scene_index": scene_index})
        return f"Fired scene {scene_index}"
    except Exception as e:
        logger.error(f"Error firing scene: {str(e)}")
        return f"Error firing scene: {str(e)}"


@mcp.tool()
def set_scene_name(ctx: Context, scene_index: int, name: str) -> str:
    """
    Rename a scene.

    Parameters:
    - scene_index: The index of the scene
    - name: The new scene name
    """
    try:
        _send(CommandName.SET_SCENE_NAME, {"scene_index": scene_index, "name": name})
        return f"Renamed scene {scene_index} to '{name}'"
    except Exception as e:
        logger.error(f"Error setting scene name: {str(e)}")
        return f"Error setting scene name: {str(e)}"


@mcp.tool()
def set_scene_tempo(ctx: Context, scene_index: int, tempo: float) -> str:
    """
    Set a scene's tempo (enables per-scene tempo so firing it changes the BPM).

    Parameters:
    - scene_index: The index of the scene
    - tempo: The tempo in BPM to apply when the scene is fired
    """
    try:
        _send(CommandName.SET_SCENE_TEMPO, {"scene_index": scene_index, "tempo": tempo})
        return f"Set scene {scene_index} tempo to {tempo} BPM"
    except Exception as e:
        logger.error(f"Error setting scene tempo: {str(e)}")
        return f"Error setting scene tempo: {str(e)}"
