"""Shared test fixtures.

The Ableton Remote Script imports ``_Framework.ControlSurface``, which only
exists inside Live's interpreter. We inject a minimal stub into ``sys.modules``
so the module can be imported and its pure logic exercised off-Ableton.
"""

import sys
import types

# ── Stub out the Ableton-only _Framework module ───────────────────────────────
_framework = types.ModuleType("_Framework")
_control_surface = types.ModuleType("_Framework.ControlSurface")


class _StubControlSurface:
    """Stand-in for _Framework.ControlSurface.ControlSurface."""

    def __init__(self, *args, **kwargs):
        pass


_control_surface.ControlSurface = _StubControlSurface
_framework.ControlSurface = _control_surface
sys.modules.setdefault("_Framework", _framework)
sys.modules.setdefault("_Framework.ControlSurface", _control_surface)
