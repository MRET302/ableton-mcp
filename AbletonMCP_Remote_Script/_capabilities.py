# pyright: strict
"""What this script and the running Live offer: capabilities, API
introspection, and the lom_get / lom_invoke probes."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, cast

from ._base import SurfaceBase
from ._introspection import introspect_live_api, lom_value, resolve_lom_path


class CapabilitiesMixin(SurfaceBase):
    # ── Capability discovery / observability implementations ──────────────────

    def _get_capabilities(self) -> dict[str, Any]:
        """Report the command set this installed Remote Script actually handles."""
        # Defined in the package __init__ (the install recipe reads it there),
        # which imports this module, so it is looked up at call time.
        from . import REMOTE_SCRIPT_VERSION

        result: dict[str, Any] = {
            "version": REMOTE_SCRIPT_VERSION,
            "commands": sorted(self._get_command_handlers().keys()),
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
