# pyright: strict
"""What this script and the running Live offer: capabilities, API
introspection, and the lom_get / lom_invoke probes."""

from __future__ import annotations

import sys
import threading
from collections.abc import Callable, Iterable
from typing import Any, cast

from ._base import SurfaceBase
from ._introspection import introspect_live_api, lom_value, resolve_lom_path
from ._protocol import DEFAULT_PORT
from ._source import reload_package


class CapabilitiesMixin(SurfaceBase):
    # ── Capability discovery / observability implementations ──────────────────

    def _get_capabilities(self) -> dict[str, Any]:
        """Report the command set this installed Remote Script actually handles."""
        # Defined in the package __init__ (the install recipe reads it there),
        # which imports this module, so it is looked up at call time.
        from . import REMOTE_SCRIPT_VERSION, SOURCE_HASH

        result: dict[str, Any] = {
            "version": REMOTE_SCRIPT_VERSION,
            "source_hash": SOURCE_HASH,
            "commands": sorted(self._get_command_handlers().keys()),
            "transport": self._transport_info(),
        }
        try:
            app = self.application()
            result["live_version"] = (
                f"{app.get_major_version()}.{app.get_minor_version()}.{app.get_bugfix_version()}"
            )
            # "Intro", "Standard", "Suite", ...: Intro lacks devices such as
            # EQ Eight and Glue Compressor.
            result["edition"] = app.get_variant()
        except Exception as e:
            self.log_message("Live version not readable: " + str(e))
        return result

    def _transport_info(self) -> dict[str, Any]:
        """Which socket servers run: the main-loop one (``_mainloop``) and the
        socket thread's (``_server``), each with its port."""
        main_loop: Callable[[], dict[str, Any] | None] | None = getattr(
            self, "_main_loop_info", None
        )
        thread: threading.Thread | None = getattr(self, "server_thread", None)
        return {
            "main_loop": main_loop() if main_loop is not None else None,
            "socket_thread": {"port": DEFAULT_PORT}
            if thread is not None and thread.is_alive()
            else None,
        }

    def _reload_remote_script(self) -> dict[str, Any]:
        """Load this Remote Script's code again from disk, without restarting
        Live (which only imports it once, and toggling the Control Surface
        doesn't re-import). Run ``just install-remote`` first: this reloads
        the installed copy.

        The surface object stays (its socket, listeners and state); it moves
        to the reloaded class, and the command table is rebuilt from it.
        Listener callbacks bound before the reload keep their old code until
        they are re-registered. The main-loop server (``_mainloop``) is
        reloaded too, and started (on the next port) if Live started with an
        older script that served from a socket thread. A change to the
        surface's ``__init__`` still needs a restart.
        """
        package = type(self).__module__
        before = self._get_capabilities().get("source_hash")
        reloaded = reload_package(package)
        fresh = sys.modules[package]
        self.__class__ = fresh.AbletonMCP
        del self._command_handlers  # rebuilt from the new class on next use
        after = getattr(fresh, "SOURCE_HASH", None)
        # A Live that started with a script older than 2.19 serves from a
        # socket thread; from now on the main loop serves too (next port).
        ensure: Callable[[], dict[str, Any] | None] | None = getattr(
            self, "_ensure_main_loop", None
        )
        main_loop = ensure() if ensure is not None else None
        self.log_message(f"AbletonMCP reloaded {len(reloaded)} modules: {before} -> {after}")
        return {
            "reloaded": reloaded,
            "source_hash_before": before,
            "source_hash": after,
            "changed": before != after,
            "commands": len(self._get_command_handlers()),
            "main_loop": main_loop,
        }

    def _introspect_api(self) -> dict[str, Any]:
        """Dump the Live API this build exposes, for the coverage audit.

        Read-only reflection (see ``introspect_live_api``); the version lets
        snapshots from different Live releases be diffed.
        """
        # Defined in the package __init__ (the install recipe reads it there),
        # which imports this module, so it is looked up at call time.
        import sys

        import Live

        from . import REMOTE_SCRIPT_VERSION

        app = Live.Application.get_application()
        live_version = (
            f"{app.get_major_version()}.{app.get_minor_version()}.{app.get_bugfix_version()}"
        )
        return dict(
            introspect_live_api(Live),
            live_version=live_version,
            python_version="{}.{}.{}".format(*sys.version_info[:3]),
            remote_script_version=REMOTE_SCRIPT_VERSION,
        )

    def _lom_roots(self) -> dict[str, object]:
        roots: dict[str, object] = {"song": self._song, "application": self.application()}
        for key, obj in self._lom_vars.items():
            roots["$" + key] = obj
        return roots

    def _lom_arg(self, arg: object) -> object:
        """``{"lom": path}`` is the Live object at ``path``; anything else is itself."""
        candidate: object = arg  # narrowed below; ``arg`` itself is returned as is
        if isinstance(candidate, dict):
            ref = cast("dict[object, object]", candidate)
            if set(ref) == {"lom"}:
                # A JSON path string; resolve_lom_path fails on anything else.
                return resolve_lom_path(self._lom_roots(), cast(str, ref["lom"]))[2]
        return arg

    def _lom_get(self, path: str) -> dict[str, Any]:
        """Read one Live API path (no calls, no writes)."""
        _parent, _name, value = resolve_lom_path(self._lom_roots(), path)
        if callable(value) and not isinstance(value, type):
            raise TypeError(f"{path} is a method; use lom_invoke to call it")
        return {"path": path, "value": lom_value(value)}

    def _lom_invoke(
        self,
        path: str,
        args: Iterable[object],
        value: object,
        has_value: bool,
        store_as: object = None,
    ) -> dict[str, Any]:
        """Set a property (when ``value`` is given) or call a method at ``path``.

        Arguments written ``{"lom": path}`` are resolved to Live objects. With
        ``store_as``, the call's result is kept so later paths can start from
        ``$<store_as>`` (an envelope returned by ``automation_envelope``, say).
        Runs in its own undo step like every modifying command.
        """
        parent, name, target = resolve_lom_path(self._lom_roots(), path)
        if has_value:
            if parent is None:
                raise ValueError("Cannot assign to a root")
            if callable(target):
                # Assigning would shadow the method on this wrapper and report
                # success; the caller meant to call it.
                raise TypeError(f"{path} is a method; pass args to call it, not a value")
            setattr(parent, name, self._lom_arg(value))
            return {"path": path, "value": lom_value(getattr(parent, name))}
        if not callable(target):
            raise TypeError(f"{path} is not callable; pass a value to set it")
        result = target(*[self._lom_arg(a) for a in args])
        if store_as:
            if not str(store_as).isidentifier():
                raise ValueError("store_as must be an identifier")
            self._lom_vars[str(store_as)] = result
        return {"path": path, "result": lom_value(result)}
