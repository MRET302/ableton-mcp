"""Live's browser: navigating, searching and previewing content."""

import json
from typing import Any

from mcp.server.mcpserver import Context

from ..app import mcp
from ..commands import CommandName
from ..connection import logger, send
from ..live_enums import BrowserCategory, coerce


@mcp.tool()
def get_browser_tree(ctx: Context, category_type: BrowserCategory = BrowserCategory.ALL) -> str:
    """
    Get a hierarchical tree of browser categories from Ableton.

    Parameters:
    - category_type: Which browser section to walk ('all' for every section)
    """
    try:
        result = send(
            CommandName.GET_BROWSER_TREE,
            {"category_type": coerce(BrowserCategory, category_type).value},
        )

        # Check if we got any categories
        if "available_categories" in result and len(result.get("categories", [])) == 0:
            available_cats = result.get("available_categories", [])
            return (
                f"No categories found for '{category_type}'. "
                f"Available browser categories: {', '.join(available_cats)}"
            )

        # Format the tree in a more readable way
        total_folders = result.get("total_folders", 0)
        formatted_output = (
            f"Browser tree for '{category_type}' (showing {total_folders} folders):\n\n"
        )

        def format_tree(item: dict[str, Any], indent: int = 0) -> str:
            output = ""
            if item:
                prefix = "  " * indent
                name = item.get("name", "Unknown")
                path = item.get("path", "")
                has_more = item.get("has_more", False)

                # Add this item
                output += f"{prefix}• {name}"
                if path:
                    output += f" (path: {path})"
                if has_more:
                    output += " [...]"
                output += "\n"

                # Add children
                for child in item.get("children", []):
                    output += format_tree(child, indent + 1)
            return output

        # Format each category
        for category in result.get("categories", []):
            formatted_output += format_tree(category)
            formatted_output += "\n"

        return formatted_output
    except Exception as e:
        error_msg = str(e)
        if "Browser is not available" in error_msg:
            logger.error(f"Browser is not available in Ableton: {error_msg}")
            return "Error: The Ableton browser is not available. Make sure Ableton Live is fully loaded and try again."
        elif "Could not access Live application" in error_msg:
            logger.error(f"Could not access Live application: {error_msg}")
            return "Error: Could not access the Ableton Live application. Make sure Ableton Live is running and the Remote Script is loaded."
        else:
            logger.error(f"Error getting browser tree: {error_msg}")
            return f"Error getting browser tree: {error_msg}"


@mcp.tool()
def get_browser_items_at_path(ctx: Context, path: str, limit: int | None = None) -> str:
    """
    Get browser items at a specific path in Ableton's browser.

    Some folders (e.g. 'samples') can contain tens of thousands of items — pass
    `limit` to cap the response, or use search_browser to find items by name.

    Parameters:
    - path: Path in the format "category/folder/subfolder"
            where category is one of the available browser categories in Ableton
    - limit: Optional maximum number of items to return
    """
    try:
        result = send(CommandName.GET_BROWSER_ITEMS_AT_PATH, {"path": path, "limit": limit})

        # Check if there was an error with available categories
        if "error" in result and "available_categories" in result:
            error = result.get("error", "")
            available_cats = result.get("available_categories", [])
            return f"Error: {error}\nAvailable browser categories: {', '.join(available_cats)}"

        return json.dumps(result, indent=2)
    except Exception as e:
        error_msg = str(e)
        if "Browser is not available" in error_msg:
            logger.error(f"Browser is not available in Ableton: {error_msg}")
            return "Error: The Ableton browser is not available. Make sure Ableton Live is fully loaded and try again."
        elif "Could not access Live application" in error_msg:
            logger.error(f"Could not access Live application: {error_msg}")
            return "Error: Could not access the Ableton Live application. Make sure Ableton Live is running and the Remote Script is loaded."
        elif "Unknown or unavailable category" in error_msg:
            logger.error(f"Invalid browser category: {error_msg}")
            return (
                f"Error: {error_msg}. Please check the available categories using get_browser_tree."
            )
        elif "Path part" in error_msg and "not found" in error_msg:
            logger.error(f"Path not found: {error_msg}")
            return f"Error: {error_msg}. Please check the path and try again."
        else:
            logger.error(f"Error getting browser items at path: {error_msg}")
            return f"Error getting browser items at path: {error_msg}"


@mcp.tool()
def search_browser(
    ctx: Context,
    query: str,
    category: BrowserCategory = BrowserCategory.ALL,
    limit: int = 50,
) -> str:
    """
    Search the browser for loadable items by name — returns only matches + URIs
    (avoids the huge dumps from listing a whole category).

    Parameters:
    - query: Case-insensitive substring to match against item names
    - category: Browser section to search ('all' searches every section)
    - limit: Maximum number of results
    """
    try:
        result = send(
            CommandName.SEARCH_BROWSER,
            {"query": query, "category": coerce(BrowserCategory, category).value, "limit": limit},
        )
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error searching browser: {e!s}")
        return f"Error searching browser: {e!s}"


@mcp.tool()
def preview_browser_item(ctx: Context, uri: str) -> str:
    """
    Audition (preview) a browser item, e.g. a sample, without loading it.

    Parameters:
    - uri: The browser URI of the item to preview
    """
    try:
        result = send(CommandName.PREVIEW_BROWSER_ITEM, {"uri": uri})
        return f"Previewing '{result.get('previewing', uri)}'"
    except Exception as e:
        logger.error(f"Error previewing browser item: {e!s}")
        return f"Error previewing browser item: {e!s}"


@mcp.tool()
def stop_preview(ctx: Context) -> str:
    """Stop the browser preview started by preview_browser_item."""
    try:
        send(CommandName.STOP_PREVIEW)
        return "Stopped preview"
    except Exception as e:
        logger.error(f"Error stopping preview: {e!s}")
        return f"Error stopping preview: {e!s}"
