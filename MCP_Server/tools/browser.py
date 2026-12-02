"""Live's browser: navigating, searching and previewing content."""

from typing import Any

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError

from ..app import tool
from ..commands import CommandName
from ..connection import send
from ..live_enums import BrowserCategory, coerce


def _browser_failure(e: Exception) -> ToolError:
    """Turn Live's browser failures into a ToolError that says what to do next."""
    msg = str(e)
    if "Browser is not available" in msg:
        return ToolError(
            "The Ableton browser is not available. "
            "Make sure Ableton Live is fully loaded and try again."
        )
    if "Could not access Live application" in msg:
        return ToolError(
            "Could not access the Ableton Live application. "
            "Make sure Ableton Live is running and the Remote Script is loaded."
        )
    if "Unknown or unavailable category" in msg:
        return ToolError(f"{msg}. Please check the available categories using get_browser_tree.")
    if "Path part" in msg and "not found" in msg:
        return ToolError(f"{msg}. Please check the path and try again.")
    return ToolError(msg or type(e).__name__)


def _format_tree(item: dict[str, Any], indent: int = 0) -> str:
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
        children: list[dict[str, Any]] = item.get("children", [])
        for child in children:
            output += _format_tree(child, indent + 1)
    return output


@tool()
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
    except Exception as e:
        raise _browser_failure(e) from e

    categories: list[dict[str, Any]] = result.get("categories", [])
    # Check if we got any categories
    if "available_categories" in result and not categories:
        available_cats: list[str] = result.get("available_categories", [])
        raise ToolError(
            f"No categories found for '{category_type}'. "
            f"Available browser categories: {', '.join(available_cats)}"
        )

    # Format the tree in a more readable way
    total_folders = result.get("total_folders", 0)
    formatted_output = f"Browser tree for '{category_type}' (showing {total_folders} folders):\n\n"
    for category in categories:
        formatted_output += _format_tree(category)
        formatted_output += "\n"
    return formatted_output


@tool()
def get_browser_items_at_path(ctx: Context, path: str, limit: int | None = None) -> dict[str, Any]:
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
    except Exception as e:
        raise _browser_failure(e) from e

    # Check if there was an error with available categories
    if "error" in result and "available_categories" in result:
        error = result.get("error", "")
        available_cats: list[str] = result.get("available_categories", [])
        raise ToolError(f"{error}\nAvailable browser categories: {', '.join(available_cats)}")

    return result


@tool()
def search_browser(
    ctx: Context,
    query: str,
    category: BrowserCategory = BrowserCategory.ALL,
    limit: int = 50,
) -> dict[str, Any]:
    """
    Search the browser for loadable items by name — returns only matches + URIs
    (avoids the huge dumps from listing a whole category).

    Parameters:
    - query: Case-insensitive substring to match against item names
    - category: Browser section to search ('all' searches every section)
    - limit: Maximum number of results
    """
    result = send(
        CommandName.SEARCH_BROWSER,
        {"query": query, "category": coerce(BrowserCategory, category).value, "limit": limit},
    )
    return result


@tool()
def preview_browser_item(ctx: Context, uri: str) -> str:
    """
    Audition (preview) a browser item, e.g. a sample, without loading it.

    Parameters:
    - uri: The browser URI of the item to preview
    """
    result = send(CommandName.PREVIEW_BROWSER_ITEM, {"uri": uri})
    return f"Previewing '{result.get('previewing', uri)}'"


@tool()
def stop_preview(ctx: Context) -> str:
    """Stop the browser preview started by preview_browser_item."""
    send(CommandName.STOP_PREVIEW)
    return "Stopped preview"
