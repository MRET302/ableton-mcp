# pyright: strict
"""Devices and their parameters: reading, setting, inserting, moving, deleting."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any, cast

from ._base import SurfaceBase

if TYPE_CHECKING:
    from Live.Chain import Chain
    from Live.DeviceParameter import DeviceParameter
    from Live.PluginDevice import PluginDevice
    from Live.RackDevice import RackDevice
    from Live.Track import Track


# DeviceParameter.automation_state, by name: none, has automation that plays,
# or overridden by a manual change (re_enable_automation brings it back).
_AUTOMATION_STATES = {0: "none", 1: "playing", 2: "overridden"}


# Parameter names of the sidechain on/off switch (Live 12.4).
SIDECHAIN_SWITCHES = ("S/C On", "Sidechain", "Side Chain On")


class DevicesMixin(SurfaceBase):
    # ── Shared lookup helpers ─────────────────────────────────────────────────

    @staticmethod
    def _serialize_parameter(index: int, param: DeviceParameter) -> dict[str, Any]:
        """Serialize a Live DeviceParameter into a plain dict."""
        # ``default_value`` raises RuntimeError for quantized params (on/off
        # switches, list enums), which almost every device has — guard it so a
        # single un-defaultable param doesn't fail the whole serialization.
        try:
            default_value = param.default_value
        except (RuntimeError, AttributeError):
            default_value = None
        result: dict[str, Any] = {
            "index": index,
            "name": param.name,
            "value": param.value,
            "min": param.min,
            "max": param.max,
            "default_value": default_value,
            "is_quantized": param.is_quantized,
            "is_enabled": param.is_enabled,
            "display_value": param.str_for_value(param.value),
            "automation_state": _AUTOMATION_STATES.get(
                int(getattr(param, "automation_state", 0)), "none"
            ),
        }
        try:
            original = param.original_name
        except (RuntimeError, AttributeError):
            original = param.name
        if original != param.name:
            result["original_name"] = original
        if param.is_quantized:
            # The choices of a switch or list parameter, by value (0, 1, ...).
            try:
                result["value_items"] = list(param.value_items)
            except (RuntimeError, AttributeError):
                pass
        return result

    # ── Device parameter implementations ──────────────────────────────────────

    def _get_device_parameters(
        self,
        track_index: int,
        device_index: int,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        device = self._get_device(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        params = [self._serialize_parameter(i, p) for i, p in enumerate(device.parameters)]
        return {
            "track_index": track_index,
            "track_type": track_type,
            "device_path": device_path,
            "device_index": device_index,
            "device_name": device.name,
            "is_active": self._safe_song_property_of(device, "is_active", True),
            "latency_in_ms": self._safe_song_property_of(device, "latency_in_ms", None),
            "latency_in_samples": self._safe_song_property_of(device, "latency_in_samples", None),
            "parameters": params,
        }

    def _set_device_parameter(
        self,
        track_index: int,
        device_index: int,
        parameter_index: int,
        value: float,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        device = self._get_device(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        if parameter_index < 0 or parameter_index >= len(device.parameters):
            raise IndexError("Parameter index out of range")
        param = device.parameters[parameter_index]
        if not param.is_enabled:
            raise Exception(f"Parameter '{param.name}' cannot be modified")
        param.value = float(value)
        return {
            "device_index": device_index,
            "parameter_index": parameter_index,
            "name": param.name,
            "value": param.value,
            "display_value": param.str_for_value(param.value),
        }

    def _set_device_parameter_by_name(
        self,
        track_index: int,
        device_index: int,
        parameter_name: str,
        value: float,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        device = self._get_device(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        for i, param in enumerate(device.parameters):
            if param.name == parameter_name:
                if not param.is_enabled:
                    raise Exception(f"Parameter '{param.name}' cannot be modified")
                param.value = float(value)
                return {
                    "device_index": device_index,
                    "parameter_index": i,
                    "name": param.name,
                    "value": param.value,
                    "display_value": param.str_for_value(param.value),
                }
        raise Exception(f"Parameter '{parameter_name}' not found on device '{device.name}'")

    def _delete_device(
        self,
        track_index: int,
        device_index: int,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        container, index, device = self._device_container(
            track_index, device_index, track_type, device_path
        )
        name = device.name
        container.delete_device(index)
        return {
            "track_index": track_index,
            "track_type": track_type,
            "device_path": device_path,
            "deleted_device": name,
        }

    # ── Live API additions (docs/live-api/findings-12.4.16.md) ────────────────

    def _chain_container(
        self,
        track_index: int,
        track_type: str | None = "track",
        chain_path: Iterable[object] | None = None,
    ) -> Track | Chain:
        """A track, or a rack chain inside it, that can hold devices.

        ``chain_path`` alternates device and chain indices and ends on a chain:
        ``[2, 0]`` is the first chain of the track's third device. Empty or
        None is the track itself.
        """
        container: Track | Chain = self._get_any_track(track_index, track_type)
        path: list[object] = list(chain_path or [])
        if len(path) % 2:
            raise ValueError(
                "chain_path must alternate device and chain indices and end on a "
                f"chain, e.g. [2, 0]; got {chain_path!r}"
            )
        for depth in range(0, len(path), 2):
            device_index, chain_index = path[depth], path[depth + 1]
            for step in (device_index, chain_index):
                if isinstance(step, bool) or not isinstance(step, int):
                    raise TypeError(f"chain_path entries must be integers, got {step!r}")
            # Both checked just above; the loop over them hides that from the checker.
            device_index, chain_index = cast(int, device_index), cast(int, chain_index)
            devices = container.devices
            if device_index < 0 or device_index >= len(devices):
                raise IndexError(
                    f"Device index {device_index} out of range ({len(devices)} devices)"
                )
            device = devices[device_index]
            if not getattr(device, "can_have_chains", False):
                raise ValueError(f"Device '{device.name}' is not a rack; it has no chains")
            chains = cast("RackDevice", device).chains
            if chain_index < 0 or chain_index >= len(chains):
                raise IndexError(
                    f"Chain index {chain_index} out of range on '{device.name}' ({len(chains)} chains)"
                )
            container = chains[chain_index]
        return container

    def _insert_device(
        self,
        track_index: int,
        device_name: str | None,
        index: int = -1,
        track_type: str | None = "track",
        chain_path: list[int] | None = None,
    ) -> dict[str, Any]:
        """Insert one of Live's built-in devices by name, without the browser."""
        name = str(device_name or "").strip()
        if not name:
            raise ValueError("device_name is required, e.g. 'Reverb' or 'Drift'")
        container = self._chain_container(track_index, track_type, chain_path)
        count = len(container.devices)
        index = int(index)
        if index != -1 and not 0 <= index <= count:
            raise IndexError(f"index must be -1 (the end) or 0..{count}, got {index}")
        before = list(container.devices)
        try:
            inserted = container.insert_device(name, index)
        except Exception as e:
            if "not available" not in str(e):
                raise
            edition = None
            try:
                edition = self.application().get_variant()
            except Exception:
                pass
            raise RuntimeError(
                "{} Use the name Live shows for a built-in device (plug-ins and "
                "presets go through load_instrument_or_effect){}.".format(
                    str(e), f"; this Live is {edition}" if edition else ""
                )
            )
        # Live may not put it where asked: an instrument goes before the
        # effects whatever the index. Find it rather than assume.
        devices = list(container.devices)
        new_index = None
        for i, device in enumerate(devices):
            if device == inserted:
                new_index = i
                break
        if new_index is None:
            new_index = next(
                (i for i, d in enumerate(devices) if not any(d == b for b in before)), None
            )
        return {
            "inserted": devices[new_index].name if new_index is not None else name,
            "device_index": new_index,
            "devices": self._summarize_devices(devices),
        }

    def _duplicate_device(
        self,
        track_index: int,
        device_index: int,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        container, index, device = self._device_container(
            track_index, device_index, track_type, device_path
        )
        container.duplicate_device(index)
        return {
            "duplicated": device.name,
            "new_device_index": index + 1,
            "devices": self._summarize_devices(container.devices),
        }

    def _move_device(
        self,
        track_index: int,
        device_index: int,
        target_track_index: int,
        target_position: int | None = -1,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
        target_track_type: str | None = "track",
        target_chain_path: list[int] | None = None,
    ) -> dict[str, Any]:
        """Move a device within its track, or to another track or rack chain."""
        _, _, device = self._device_container(track_index, device_index, track_type, device_path)
        target = self._chain_container(target_track_index, target_track_type, target_chain_path)
        count = len(target.devices)
        position = count if target_position in (None, -1) else int(target_position)
        if not 0 <= position <= count:
            raise IndexError(f"target_position must be -1 (the end) or 0..{count}, got {position}")
        name = device.name
        new_index = self._song.move_device(device, target, position)
        return {
            "moved": name,
            "device_index": new_index,
            "devices": self._summarize_devices(target.devices),
        }

    def _get_plugin(
        self,
        track_index: int,
        device_index: int,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> PluginDevice:
        device = self._get_device(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        if not hasattr(device, "presets"):
            raise Exception(f"Device '{device.name}' is not a VST or AU plug-in")
        return cast("PluginDevice", device)

    def _plugin_state(self, plugin: PluginDevice) -> dict[str, Any]:
        presets = list(plugin.presets)
        index = plugin.selected_preset_index
        state: dict[str, Any] = {
            "device": plugin.name,
            "presets": presets,
            "selected_preset_index": index,
            "selected_preset": presets[index] if 0 <= index < len(presets) else None,
        }
        # is_editor_open is new in Live 12.4.3.
        if hasattr(plugin, "is_editor_open"):
            state["editor_open"] = plugin.is_editor_open
        return state

    def _get_plugin_presets(
        self,
        track_index: int,
        device_index: int,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        return self._plugin_state(
            self._get_plugin(track_index, device_index, track_type, device_path)
        )

    def _set_plugin_preset(
        self,
        track_index: int,
        device_index: int,
        preset_index: int | None = None,
        editor_open: bool | None = None,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        plugin = self._get_plugin(track_index, device_index, track_type, device_path)
        if preset_index is not None:
            count = len(plugin.presets)
            if not 0 <= preset_index < count:
                raise IndexError(f"Preset index {preset_index} out of range (0-{count - 1})")
            plugin.selected_preset_index = preset_index
        if editor_open is not None:
            if not hasattr(plugin, "is_editor_open"):
                raise Exception("Opening a plug-in window needs Live 12.4.3 or later")
            plugin.is_editor_open = bool(editor_open)
        return self._plugin_state(plugin)

    # ── Sidechain input (Compressor, Gate and other devices with one) ─────

    @staticmethod
    def _sidechain_switch(device: Any) -> Any:
        """The device's sidechain on/off parameter ("S/C On" on Compressor,
        Glue Compressor and Gate), or None."""
        for parameter in device.parameters:
            if parameter.name in SIDECHAIN_SWITCHES:
                return parameter
        return None

    def _sidechain_state(self, device: Any) -> dict[str, Any]:
        routing = device.input_routing_type
        channel = device.input_routing_channel
        switch = self._sidechain_switch(device)
        return {
            "device": device.name,
            "source": routing.display_name if routing is not None else None,
            "channel": channel.display_name if channel is not None else None,
            "enabled": bool(switch.value) if switch is not None else None,
            "available_sources": [r.display_name for r in device.available_input_routing_types],
            "available_channels": [c.display_name for c in device.available_input_routing_channels],
        }

    def _sidechain_device(
        self,
        track_index: int,
        device_index: int,
        track_type: str | None,
        device_path: list[int] | None,
    ) -> Any:
        device = self._get_device(track_index, device_index, track_type, device_path)
        if not hasattr(device, "available_input_routing_types"):
            raise Exception(f"'{device.name}' has no sidechain input")
        return device

    def _get_device_sidechain(
        self,
        track_index: int,
        device_index: int,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        return self._sidechain_state(
            self._sidechain_device(track_index, device_index, track_type, device_path)
        )

    def _set_device_sidechain(
        self,
        track_index: int,
        device_index: int,
        source: str,
        channel: str | None = None,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        """Feed a device's sidechain from another track, by the names Live
        shows (a track name such as "1-Kick", or "No Input")."""
        device = self._sidechain_device(track_index, device_index, track_type, device_path)

        def pick(options: Any, name: str, what: str) -> Any:
            options = list(options)
            wanted = name.strip().lower()
            for option in options:
                if option.display_name.lower() == wanted:
                    return option
            matches = [o for o in options if wanted in o.display_name.lower()]
            if len(matches) == 1:
                return matches[0]
            names = ", ".join(o.display_name for o in options)
            raise Exception(f"No single sidechain {what} matches '{name}'. Available: {names}")

        device.input_routing_type = pick(device.available_input_routing_types, source, "source")
        if channel is not None:
            device.input_routing_channel = pick(
                device.available_input_routing_channels, channel, "channel"
            )
        # Choosing a source doesn't switch the sidechain on: a compressor
        # routed from the kick but left off compresses its own signal.
        switch = self._sidechain_switch(device)
        if switch is not None:
            switch.value = switch.min if source.strip().lower() == "no input" else switch.max
        return self._sidechain_state(device)
