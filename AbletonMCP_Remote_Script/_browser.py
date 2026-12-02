# pyright: strict
"""Live's browser: walking, searching, loading items, previewing."""

from __future__ import annotations

import traceback
from typing import TYPE_CHECKING, Any, cast

from ._base import SurfaceBase

if TYPE_CHECKING:
    from Live.Browser import Browser, BrowserItem

# Browser nodes search_browser may visit before giving up (it runs on the
# main thread). Narrow the query or category when this is hit.
BROWSER_SEARCH_NODE_BUDGET = 20000


class BrowserMixin(SurfaceBase):
    # ── Browser sample-loading implementations ────────────────────────────────

    def _load_sample_to_device(
        self,
        track_index: int,
        device_index: int,
        sample_uri: str,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        device = self._get_device(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        browser = self.application().browser
        item = self._find_browser_item_by_uri(browser, sample_uri)
        if not item:
            raise ValueError(f"Browser item with URI '{sample_uri}' not found")
        # Hotswap loads the item into the targeted device (e.g. a sample into a
        # Simpler) rather than adding a new device to the track.
        browser.hotswap_target = device
        try:
            browser.load_item(item)
        finally:
            browser.hotswap_target = None
        return {"loaded": True, "device_index": device_index, "item_name": item.name}

    def _preview_browser_item(self, uri: str) -> dict[str, Any]:
        browser = self.application().browser
        item = self._find_browser_item_by_uri(browser, uri)
        if not item:
            raise ValueError(f"Browser item with URI '{uri}' not found")
        browser.preview_item(item)
        return {"previewing": item.name}

    def _stop_preview(self) -> dict[str, Any]:
        self.application().browser.stop_preview()
        return {"stopped": True}

    # ── Browser search implementations ────────────────────────────────────────

    def _browser_category_roots(self, browser: Browser, category: str | None) -> list[BrowserItem]:
        standard = [
            "instruments",
            "sounds",
            "drums",
            "audio_effects",
            "midi_effects",
            "samples",
            "plugins",
            "max_for_live",
            "packs",
            "user_library",
        ]
        names = standard if (not category or category == "all") else [category]
        roots: list[BrowserItem] = []
        for name in names:
            if hasattr(browser, name):
                try:
                    roots.append(getattr(browser, name))
                except (AttributeError, RuntimeError):
                    pass
        return roots

    def _search_browser(
        self, query: str | None, category: str | None, limit: int | None
    ) -> dict[str, Any]:
        browser = self.application().browser
        needle = (query or "").lower()
        cap = int(limit) if limit else 50
        results: list[dict[str, Any]] = []
        # The walk runs on Live's main thread, so bound the work as well as the
        # results: a broad query over a large library must not freeze the UI.
        budget = {"nodes": BROWSER_SEARCH_NODE_BUDGET}

        def walk(item: BrowserItem, depth: int) -> None:
            if len(results) >= cap or depth > 8 or budget["nodes"] <= 0:
                return
            try:
                children = item.children
            except (AttributeError, RuntimeError):
                return
            for child in children:
                if len(results) >= cap or budget["nodes"] <= 0:
                    return
                budget["nodes"] -= 1
                name = getattr(child, "name", "")
                if getattr(child, "is_loadable", False) and needle in name.lower():
                    results.append(
                        {
                            "name": name,
                            "uri": getattr(child, "uri", None),
                            "is_device": getattr(child, "is_device", False),
                        }
                    )
                walk(child, depth + 1)

        for root in self._browser_category_roots(browser, category):
            walk(root, 0)
            if len(results) >= cap:
                break
        return {
            "query": query,
            "category": category or "all",
            "count": len(results),
            "truncated": len(results) >= cap or budget["nodes"] <= 0,
            "search_budget_exhausted": budget["nodes"] <= 0,
            "results": results,
        }

    # ── Browser implementations ───────────────────────────────────────────────

    def _get_browser_item(self, uri: str | None, path: str | None) -> dict[str, Any]:
        """Get a browser item by URI or path"""
        try:
            # Access the application's browser instance instead of creating a new one
            app = self.application()
            if not app:
                raise RuntimeError("Could not access Live application")

            result: dict[str, Any] = {"uri": uri, "path": path, "found": False}

            # Try to find by URI first if provided
            if uri:
                item = self._find_browser_item_by_uri(app.browser, uri)
                if item:
                    result["found"] = True
                    result["item"] = {
                        "name": item.name,
                        "is_folder": item.is_folder,
                        "is_device": item.is_device,
                        "is_loadable": item.is_loadable,
                        "uri": item.uri,
                    }
                    return result

            # If URI not provided or not found, try by path
            if path:
                # Parse the path and navigate to the specified item
                path_parts = path.split("/")

                # Determine the root based on the first part
                current_item = None
                if path_parts[0].lower() == "instruments":
                    current_item = app.browser.instruments
                elif path_parts[0].lower() == "sounds":
                    current_item = app.browser.sounds
                elif path_parts[0].lower() == "drums":
                    current_item = app.browser.drums
                elif path_parts[0].lower() == "audio_effects":
                    current_item = app.browser.audio_effects
                elif path_parts[0].lower() == "midi_effects":
                    current_item = app.browser.midi_effects
                else:
                    # Default to instruments if not specified
                    current_item = app.browser.instruments
                    # Don't skip the first part in this case
                    path_parts = ["instruments"] + path_parts

                # Navigate through the path
                for i in range(1, len(path_parts)):
                    part = path_parts[i]
                    if not part:  # Skip empty parts
                        continue

                    found = False
                    for child in current_item.children:
                        if child.name.lower() == part.lower():
                            current_item = child
                            found = True
                            break

                    if not found:
                        result["error"] = f"Path part '{part}' not found"
                        return result

                # Found the item
                result["found"] = True
                result["item"] = {
                    "name": current_item.name,
                    "is_folder": current_item.is_folder,
                    "is_device": current_item.is_device,
                    "is_loadable": current_item.is_loadable,
                    "uri": current_item.uri,
                }

            return result
        except Exception as e:
            self.log_message("Error getting browser item: " + str(e))
            self.log_message(traceback.format_exc())
            raise

    def _load_browser_item(
        self, track_index: int, item_uri: str, track_type: str | None = "track"
    ) -> dict[str, Any]:
        """Load a browser item onto a regular, return or master track by its URI"""
        try:
            track = self._get_any_track(track_index, track_type)

            # Access the application's browser instance instead of creating a new one
            app = self.application()

            # Find the browser item by URI
            item = self._find_browser_item_by_uri(app.browser, item_uri)

            if not item:
                raise ValueError(f"Browser item with URI '{item_uri}' not found")

            # Select the track
            self._song.view.selected_track = track

            # Snapshot devices so the caller can echo what actually landed. The
            # server reads new_devices/devices_after off this reply; without them
            # it always echoed an empty device list even on success.
            devices_before = [d.name for d in track.devices]

            # Load the item
            app.browser.load_item(item)

            devices_after = [d.name for d in track.devices]
            # Diff positionally-agnostic but count-aware, so loading a second
            # copy of an existing device still reports the new one.
            leftover = list(devices_before)
            new_devices: list[str] = []
            for name in devices_after:
                if name in leftover:
                    leftover.remove(name)
                else:
                    new_devices.append(name)

            result = {
                "loaded": True,
                "item_name": item.name,
                "track_name": track.name,
                "uri": item_uri,
                "devices_after": devices_after,
                "new_devices": new_devices,
            }
            return result
        except Exception as e:
            self.log_message(f"Error loading browser item: {e!s}")
            self.log_message(traceback.format_exc())
            raise

    # Substring markers that point a URI at a likely root. If no marker
    # matches we fall back to the default order, so this is purely an
    # optimisation — never a correctness change.
    _URI_ROOT_HINTS = (
        ("plugins", ("vst:", "vst3:", "au:", "query:plugins", "plugin#")),
        ("max_for_live", ("max for live", "maxforlive", "m4l", "query:max")),
        (
            "user_library",
            ("user library", "userlibrary", "query:user library", "query:user-library"),
        ),
        ("packs", ("query:packs", "/packs/")),
        ("samples", ("query:samples", "sample:", "/samples/")),
        ("drums", ("query:drums", "/drums/")),
        ("instruments", ("query:instruments", "/instruments/")),
        ("sounds", ("query:sounds", "/sounds/")),
        ("audio_effects", ("query:audio effects", "audioeffects", "/audio_effects/")),
        ("midi_effects", ("query:midi effects", "midieffects", "/midi_effects/")),
    )

    def _order_roots_by_uri(
        self, roots: list[tuple[str, BrowserItem]], uri: str | None
    ) -> list[tuple[str, BrowserItem]]:
        """Reorder ``roots`` so the URI's likely root is walked first."""
        if not isinstance(uri, str) or not uri:
            return roots
        lowered = uri.lower()
        for attr, markers in self._URI_ROOT_HINTS:
            if any(m in lowered for m in markers):
                head = [(a, r) for (a, r) in roots if a == attr]
                tail = [(a, r) for (a, r) in roots if a != attr]
                return head + tail
        return roots

    def _find_browser_item_by_uri(
        self,
        browser_or_item: Browser | BrowserItem,
        uri: str,
        max_depth: int = 10,
        current_depth: int = 0,
    ) -> BrowserItem | None:
        """Find a browser item by its URI.

        Top-level lookups are memoised on ``self._uri_cache`` so repeated
        loads of the same URI don't re-walk the entire browser tree.
        """
        if current_depth == 0:
            cache: dict[str, BrowserItem] | None = getattr(self, "_uri_cache", None)
            if cache is None:
                self._uri_cache = cache = {}
            if uri in cache:
                return cache[uri]
            result = self._walk_browser_for_uri(browser_or_item, uri, max_depth, 0)
            if result is not None:
                cache[uri] = result
            return result
        return self._walk_browser_for_uri(browser_or_item, uri, max_depth, current_depth)

    def _walk_browser_for_uri(
        self,
        browser_or_item: Browser | BrowserItem,
        uri: str,
        max_depth: int,
        current_depth: int,
    ) -> BrowserItem | None:
        """Recursive walk used by :py:meth:`_find_browser_item_by_uri`."""
        # The hasattr checks below tell a Browser from a BrowserItem; the
        # checker can't narrow a union on hasattr, so these name each view.
        browser = cast("Browser", browser_or_item)
        node = cast("BrowserItem", browser_or_item)
        try:
            # Check if this is the item we're looking for
            if hasattr(browser_or_item, "uri") and node.uri == uri:
                return node

            # Stop recursion if we've reached max depth
            if current_depth >= max_depth:
                return None

            # Check if this is a browser with root categories
            if hasattr(browser_or_item, "instruments"):
                roots: list[tuple[str, BrowserItem]] = [
                    ("instruments", browser.instruments),
                    ("sounds", browser.sounds),
                    ("drums", browser.drums),
                    ("audio_effects", browser.audio_effects),
                    ("midi_effects", browser.midi_effects),
                ]
                for extra_attr in ("plugins", "max_for_live", "user_library", "packs", "samples"):
                    if hasattr(browser_or_item, extra_attr):
                        try:
                            roots.append((extra_attr, getattr(browser_or_item, extra_attr)))
                        except (AttributeError, RuntimeError) as e:
                            self.log_message(f"Could not access browser.{extra_attr}: {e!s}")

                for _attr, category in self._order_roots_by_uri(roots, uri):
                    item = self._find_browser_item_by_uri(
                        category, uri, max_depth, current_depth + 1
                    )
                    if item:
                        return item

                return None

            # Check if this item has children
            if hasattr(browser_or_item, "children") and node.children:
                for child in node.children:
                    item = self._find_browser_item_by_uri(child, uri, max_depth, current_depth + 1)
                    if item:
                        return item

            return None
        except Exception as e:
            self.log_message(f"Error finding browser item by URI: {e!s}")
            return None

    def get_browser_tree(self, category_type: str = "all") -> dict[str, Any]:
        """
        Get a simplified tree of browser categories.

        Args:
            category_type: Type of categories to get ('all', 'instruments', 'sounds', etc.)

        Returns:
            Dictionary with the browser tree structure
        """
        try:
            # Access the application's browser instance instead of creating a new one
            app = self.application()
            if not app:
                raise RuntimeError("Could not access Live application")

            # Check if browser is available
            if not hasattr(app, "browser") or app.browser is None:  # pyright: ignore[reportUnnecessaryComparison]  # defensive: Live may lack it
                raise RuntimeError("Browser is not available in the Live application")

            # Log available browser attributes to help diagnose issues
            browser_attrs = [attr for attr in dir(app.browser) if not attr.startswith("_")]
            self.log_message(f"Available browser attributes: {browser_attrs}")

            result: dict[str, Any] = {
                "type": category_type,
                "categories": [],
                "available_categories": browser_attrs,
            }

            # Helper function to process a browser item and its children
            def process_item(item: BrowserItem, depth: int = 0) -> dict[str, Any] | None:
                if not item:
                    return None

                result: dict[str, Any] = {
                    "name": item.name if hasattr(item, "name") else "Unknown",
                    "is_folder": hasattr(item, "children") and bool(item.children),
                    "is_device": hasattr(item, "is_device") and item.is_device,
                    "is_loadable": hasattr(item, "is_loadable") and item.is_loadable,
                    "uri": item.uri if hasattr(item, "uri") else None,
                    "children": [],
                }

                return result

            # Process based on category type and available attributes
            if (category_type == "all" or category_type == "instruments") and hasattr(
                app.browser, "instruments"
            ):
                try:
                    instruments = process_item(app.browser.instruments)
                    if instruments:
                        instruments["name"] = "Instruments"  # Ensure consistent naming
                        result["categories"].append(instruments)
                except Exception as e:
                    self.log_message(f"Error processing instruments: {e!s}")

            if (category_type == "all" or category_type == "sounds") and hasattr(
                app.browser, "sounds"
            ):
                try:
                    sounds = process_item(app.browser.sounds)
                    if sounds:
                        sounds["name"] = "Sounds"  # Ensure consistent naming
                        result["categories"].append(sounds)
                except Exception as e:
                    self.log_message(f"Error processing sounds: {e!s}")

            if (category_type == "all" or category_type == "drums") and hasattr(
                app.browser, "drums"
            ):
                try:
                    drums = process_item(app.browser.drums)
                    if drums:
                        drums["name"] = "Drums"  # Ensure consistent naming
                        result["categories"].append(drums)
                except Exception as e:
                    self.log_message(f"Error processing drums: {e!s}")

            if (category_type == "all" or category_type == "audio_effects") and hasattr(
                app.browser, "audio_effects"
            ):
                try:
                    audio_effects = process_item(app.browser.audio_effects)
                    if audio_effects:
                        audio_effects["name"] = "Audio Effects"  # Ensure consistent naming
                        result["categories"].append(audio_effects)
                except Exception as e:
                    self.log_message(f"Error processing audio_effects: {e!s}")

            if (category_type == "all" or category_type == "midi_effects") and hasattr(
                app.browser, "midi_effects"
            ):
                try:
                    midi_effects = process_item(app.browser.midi_effects)
                    if midi_effects:
                        midi_effects["name"] = "MIDI Effects"
                        result["categories"].append(midi_effects)
                except Exception as e:
                    self.log_message(f"Error processing midi_effects: {e!s}")

            # Try to process other potentially available categories
            for attr in browser_attrs:
                if attr not in [
                    "instruments",
                    "sounds",
                    "drums",
                    "audio_effects",
                    "midi_effects",
                ] and (category_type == "all" or category_type == attr):
                    try:
                        item = getattr(app.browser, attr)
                        if hasattr(item, "children") or hasattr(item, "name"):
                            category = process_item(item)
                            if category:
                                category["name"] = attr.capitalize()
                                result["categories"].append(category)
                    except Exception as e:
                        self.log_message(f"Error processing {attr}: {e!s}")

            self.log_message(
                "Browser tree generated for {} with {} root categories".format(
                    category_type, len(result["categories"])
                )
            )
            return result

        except Exception as e:
            self.log_message(f"Error getting browser tree: {e!s}")
            self.log_message(traceback.format_exc())
            raise

    def get_browser_items_at_path(self, path: str, limit: int | None = None) -> dict[str, Any]:
        """
        Get browser items at a specific path.

        Args:
            path: Path in the format "category/folder/subfolder"
                 where category is one of: instruments, sounds, drums, audio_effects, midi_effects
                 or any other available browser category
            limit: Optional cap on the number of returned items (bounds output size)

        Returns:
            Dictionary with items at the specified path
        """
        try:
            # Access the application's browser instance instead of creating a new one
            app = self.application()
            if not app:
                raise RuntimeError("Could not access Live application")

            # Check if browser is available
            if not hasattr(app, "browser") or app.browser is None:  # pyright: ignore[reportUnnecessaryComparison]  # defensive: Live may lack it
                raise RuntimeError("Browser is not available in the Live application")

            # Log available browser attributes to help diagnose issues
            browser_attrs = [attr for attr in dir(app.browser) if not attr.startswith("_")]
            self.log_message(f"Available browser attributes: {browser_attrs}")

            # Parse the path
            path_parts = path.split("/")
            if not path_parts:
                raise ValueError("Invalid path")

            # Determine the root category
            root_category = path_parts[0].lower()
            current_item: BrowserItem | None = None

            # Check standard categories first
            if root_category == "instruments" and hasattr(app.browser, "instruments"):
                current_item = app.browser.instruments
            elif root_category == "sounds" and hasattr(app.browser, "sounds"):
                current_item = app.browser.sounds
            elif root_category == "drums" and hasattr(app.browser, "drums"):
                current_item = app.browser.drums
            elif root_category == "audio_effects" and hasattr(app.browser, "audio_effects"):
                current_item = app.browser.audio_effects
            elif root_category == "midi_effects" and hasattr(app.browser, "midi_effects"):
                current_item = app.browser.midi_effects
            else:
                # Try to find the category in other browser attributes
                found = False
                for attr in browser_attrs:
                    if attr.lower() == root_category:
                        try:
                            current_item = getattr(app.browser, attr)
                            found = True
                            break
                        except Exception as e:
                            self.log_message(f"Error accessing browser attribute {attr}: {e!s}")

                if not found:
                    # If we still haven't found the category, return available categories
                    return {
                        "path": path,
                        "error": f"Unknown or unavailable category: {root_category}",
                        "available_categories": browser_attrs,
                        "items": [],
                    }

            # By here a category was resolved (every other path returned above).
            assert current_item is not None

            # Navigate through the path
            for i in range(1, len(path_parts)):
                part = path_parts[i]
                if not part:  # Skip empty parts
                    continue

                if not hasattr(current_item, "children"):
                    return {
                        "path": path,
                        "error": "Item at '{}' has no children".format("/".join(path_parts[:i])),
                        "items": [],
                    }

                found = False
                for child in current_item.children:
                    if hasattr(child, "name") and child.name.lower() == part.lower():
                        current_item = child
                        found = True
                        break

                if not found:
                    return {
                        "path": path,
                        "error": f"Path part '{part}' not found",
                        "items": [],
                    }

            # Get items at the current path
            items: list[dict[str, Any]] = []
            total_children = 0
            cap = int(limit) if limit else None
            if hasattr(current_item, "children"):
                for child in current_item.children:
                    total_children += 1
                    if cap is not None and len(items) >= cap:
                        continue
                    item_info = {
                        "name": child.name if hasattr(child, "name") else "Unknown",
                        "is_folder": hasattr(child, "children") and bool(child.children),
                        "is_device": hasattr(child, "is_device") and child.is_device,
                        "is_loadable": hasattr(child, "is_loadable") and child.is_loadable,
                        "uri": child.uri if hasattr(child, "uri") else None,
                    }
                    items.append(item_info)

            result = {
                "path": path,
                "name": current_item.name if hasattr(current_item, "name") else "Unknown",
                "uri": current_item.uri if hasattr(current_item, "uri") else None,
                "is_folder": hasattr(current_item, "children") and bool(current_item.children),
                "is_device": hasattr(current_item, "is_device") and current_item.is_device,
                "is_loadable": hasattr(current_item, "is_loadable") and current_item.is_loadable,
                "total_items": total_children,
                "truncated": cap is not None and total_children > cap,
                "items": items,
            }

            self.log_message(f"Retrieved {len(items)} items at path: {path}")
            return result

        except Exception as e:
            self.log_message(f"Error getting browser items at path: {e!s}")
            self.log_message(traceback.format_exc())
            raise
