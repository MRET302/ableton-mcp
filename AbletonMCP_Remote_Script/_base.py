# pyright: strict
"""The base every handler mixin builds on.

``SurfaceBase`` declares the state the control surface keeps (set up in
``AbletonMCP.__init__``) and holds the lookups several areas share: tracks,
clip slots, clips, scenes and devices by index or path, and reads that
tolerate Live's raising properties. It is the typed contract the mixins
check against, so it is held to pyright's strict mode.

``Live`` exists only inside Live, so its types are imported for the checker
alone.
"""

from __future__ import annotations

import socket
import threading
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any, TypeVar, cast

from _Framework.ControlSurface import ControlSurface

from ._events import EventJournal
from ._support import Command

if TYPE_CHECKING:
    from Live.Browser import BrowserItem
    from Live.Chain import Chain
    from Live.Clip import Clip
    from Live.ClipSlot import ClipSlot
    from Live.Device import Device
    from Live.RackDevice import RackDevice
    from Live.Scene import Scene
    from Live.Song import Song
    from Live.Track import Track

_T = TypeVar("_T")
_D = TypeVar("_D")

# A listener this script added: the object, the property, and the callback,
# kept so the listener can be removed again.
Listener = tuple[object, str, Callable[[], None]]


class SurfaceBase(ControlSurface):
    """State and shared lookups of the AbletonMCP control surface."""

    # The main-loop server (``_mainloop.MainLoopState``), None when the
    # socket thread's server (``_server``) runs instead.
    _io: Any
    # The socket thread's server (``_server``).
    server: socket.socket | None
    client_threads: list[threading.Thread]
    server_thread: threading.Thread | None
    running: bool
    # The dispatch table, built on first use by ``_get_command_handlers``.
    _command_handlers: dict[str, Command]

    # The Live set, cached at start-up.
    _song: Song

    # Changes Live reports through listeners, read by get_events
    # (``_listeners``, ``_events``).
    _events: EventJournal
    _song_listeners: list[Listener]
    _track_listeners: list[Listener]
    _track_rebind_pending: bool

    # Objects that lom_invoke probes stored with store_as, by name.
    _lom_vars: dict[str, Any]
    # What record_resample changed on its track, until it is put back.
    _resample_state: dict[str, Any] | None
    # Browser items found by URI (``_browser``), set on first lookup.
    _uri_cache: dict[str, BrowserItem]

    def _get_command_handlers(self) -> dict[str, Command]:
        """The command dispatch table (built by ``AbletonMCP``)."""
        raise NotImplementedError

    def _lom_roots(self) -> dict[str, object]:
        """The roots a Live API path may start from (``_capabilities``)."""
        raise NotImplementedError

    def _safe_song_property(self, attr: str, cast: Callable[[Any], _T], default: _D) -> _T | _D:
        """Read self._song.<attr> with cast, returning default on common failures.
        Catches only narrow exceptions so genuine bugs still surface."""
        try:
            return cast(getattr(self._song, attr))
        except (AttributeError, TypeError, ValueError):
            return default

    @staticmethod
    def _safe_arm(track: Track) -> bool:
        """A track's arm state, False for tracks that cannot be armed.

        Live raises RuntimeError on reading ``arm`` from group, return and master
        tracks; ``getattr(track, "arm", False)`` does not catch that, so a single
        group track used to break get_track_info and abort capture setup.
        """
        try:
            return bool(track.can_be_armed and track.arm)
        except (AttributeError, RuntimeError):
            return False

    def _get_track(self, track_index: int) -> Track:
        """Return the track at track_index, or raise IndexError if out of range."""
        if track_index < 0 or track_index >= len(self._song.tracks):
            raise IndexError("Track index out of range")
        return self._song.tracks[track_index]

    def _get_clip_slot(self, track_index: int, clip_index: int) -> ClipSlot:
        """Return the clip slot at (track_index, clip_index) with bounds checks."""
        track = self._get_track(track_index)
        if clip_index < 0 or clip_index >= len(track.clip_slots):
            raise IndexError("Clip index out of range")
        return track.clip_slots[clip_index]

    def _summarize_devices(self, devices: Iterable[Device]) -> list[dict[str, Any]]:
        """Index, name, class and rack-ness of each device, for path discovery."""
        return [
            {
                "index": i,
                "name": device.name,
                "class_name": device.class_name,
                "type": self._get_device_type(device),
                "can_have_chains": bool(getattr(device, "can_have_chains", False)),
            }
            for i, device in enumerate(devices)
        ]

    def _get_any_track(self, track_index: int, track_type: str | None = "track") -> Track:
        """A regular, return or master track.

        ``track_type`` is "track" (``track_index`` into the regular tracks),
        "return" (``track_index`` into the return tracks) or "master"
        (``track_index`` ignored).
        """
        kind = (track_type or "track").lower()
        if kind == "track":
            return self._get_track(track_index)
        if kind == "return":
            return self._get_return_track(track_index)
        if kind == "master":
            return self._song.master_track
        raise ValueError(f"track_type must be 'track', 'return' or 'master', got {track_type!r}")

    def _device_container(
        self,
        track_index: int,
        device_index: int,
        track_type: str | None,
        device_path: Iterable[object] | None,
    ) -> tuple[Track | Chain, int, Device]:
        """Walk to a device. Returns (container, index, device).

        ``container`` is the track or rack chain holding the device and
        ``index`` its position there, so callers can also delete it.

        Without ``device_path``, ``device_index`` picks a top-level device on the
        track. With it, the path alternates device and chain indices from the
        top level down and ``device_index`` is ignored: ``[2]`` is the track's
        third device, ``[2, 0, 1]`` the second device in the first chain of
        that rack, ``[2, 0, 1, 3, 0]`` goes one rack deeper.
        """
        track = self._get_any_track(track_index, track_type)
        path: list[object] = [device_index] if device_path is None else list(device_path)
        if not path or len(path) % 2 == 0:
            raise ValueError(
                "device_path must alternate device and chain indices and end on a "
                f"device, e.g. [2] or [2, 0, 1]; got {device_path!r}"
            )
        steps: list[int] = []
        for step in path:
            if isinstance(step, bool) or not isinstance(step, int):
                raise TypeError(f"device_path entries must be integers, got {step!r}")
            steps.append(step)
        container: Track | Chain = track
        device: Device | None = None
        for depth in range(0, len(steps), 2):
            index = steps[depth]
            devices = container.devices
            if index < 0 or index >= len(devices):
                raise IndexError(
                    f"Device index {index} out of range at depth {depth // 2} ({len(devices)} devices)"
                )
            device = devices[index]
            if depth + 1 < len(steps):
                chain_index = steps[depth + 1]
                if not getattr(device, "can_have_chains", False):
                    raise ValueError(f"Device '{device.name}' is not a rack; it has no chains")
                chains = cast("RackDevice", device).chains
                if chain_index < 0 or chain_index >= len(chains):
                    raise IndexError(
                        f"Chain index {chain_index} out of range on '{device.name}' ({len(chains)} chains)"
                    )
                container = chains[chain_index]
        assert device is not None  # path is non-empty, so the loop ran
        return container, steps[-1], device

    def _get_device(
        self,
        track_index: int,
        device_index: int,
        track_type: str | None = "track",
        device_path: Iterable[object] | None = None,
    ) -> Device:
        """Return a device by track address and index or nested path (see
        :meth:`_device_container`)."""
        return self._device_container(track_index, device_index, track_type, device_path)[2]

    def _get_clip(self, track_index: int, clip_index: int) -> Clip:
        """Return the Clip at (track_index, clip_index), raising if the slot is empty."""
        clip_slot = self._get_clip_slot(track_index, clip_index)
        if not clip_slot.has_clip:
            raise Exception("No clip in slot")
        return clip_slot.clip

    def _get_scene(self, scene_index: int) -> Scene:
        """Return the scene at scene_index with bounds checks."""
        if scene_index < 0 or scene_index >= len(self._song.scenes):
            raise IndexError("Scene index out of range")
        return self._song.scenes[scene_index]

    def _get_return_track(self, return_index: int) -> Track:
        returns = self._song.return_tracks
        if return_index < 0 or return_index >= len(returns):
            raise IndexError("Return track index out of range")
        return returns[return_index]

    def _safe_song_property_of(self, obj: object, attr: str, default: Any) -> Any:
        """Like _safe_song_property but for an arbitrary object (track, etc.)."""
        try:
            return getattr(obj, attr)
        except (AttributeError, TypeError, ValueError, RuntimeError):
            return default

    def _get_device_type(self, device: Device) -> str:
        """Get the type of a device"""
        try:
            # Simple heuristic - in a real implementation you'd look at the device class
            if device.can_have_drum_pads:
                return "drum_machine"
            elif device.can_have_chains:
                return "rack"
            elif "instrument" in device.class_display_name.lower():
                return "instrument"
            elif "audio_effect" in device.class_name.lower():
                return "audio_effect"
            elif "midi_effect" in device.class_name.lower():
                return "midi_effect"
            else:
                return "unknown"
        except Exception:
            return "unknown"
