"""Hot reload re-creates each class after the classes it subclasses."""

import sys

import AbletonMCP_Remote_Script  # noqa: F401  (conftest stubs _Framework)
from AbletonMCP_Remote_Script._source import reload_order, reload_package

PACKAGE = "AbletonMCP_Remote_Script"


def test_a_module_comes_after_what_it_imports():
    sources = {
        "_mainloop": "from ._server import ServerMixin\n",
        "_server": "from ._base import SurfaceBase\n",
        "_base": "from ._support import Command\n",
        "_support": "",
        "_alpha": "    from ._base import SurfaceBase\n",
    }
    order = reload_order(sources)
    assert sorted(order) == sorted(sources)
    for module, dep in (
        ("_mainloop", "_server"),
        ("_server", "_base"),
        ("_base", "_support"),
        ("_alpha", "_base"),
    ):
        assert order.index(dep) < order.index(module)


def test_a_cycle_still_lists_every_module():
    assert sorted(reload_order({"a": "from .b import x", "b": "from .a import y"})) == ["a", "b"]


def test_after_reloads_every_class_shares_one_base():
    for _ in range(2):
        reload_package(PACKAGE)
        cls = sys.modules[PACKAGE].AbletonMCP
        bases = [c for c in cls.__mro__ if c.__name__ == "SurfaceBase"]
        assert len(bases) == 1, [c.__name__ for c in cls.__mro__]
        owner = next(c for c in cls.__mro__ if "_lom_roots" in c.__dict__)
        assert owner.__name__ == "CapabilitiesMixin"
