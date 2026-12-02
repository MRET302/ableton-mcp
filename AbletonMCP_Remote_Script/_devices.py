"""Devices and their parameters: reading, setting, inserting, moving, deleting."""

from ._base import SurfaceBase


class DevicesMixin(SurfaceBase):
    # ── Shared lookup helpers ─────────────────────────────────────────────────

    @staticmethod
    def _serialize_parameter(index, param):
        """Serialize a Live DeviceParameter into a plain dict."""
        # ``default_value`` raises RuntimeError for quantized params (on/off
        # switches, list enums), which almost every device has — guard it so a
        # single un-defaultable param doesn't fail the whole serialization.
        try:
            default_value = param.default_value
        except (RuntimeError, AttributeError):
            default_value = None
        return {
            "index": index,
            "name": param.name,
            "value": param.value,
            "min": param.min,
            "max": param.max,
            "default_value": default_value,
            "is_quantized": param.is_quantized,
            "is_enabled": param.is_enabled,
            "display_value": param.str_for_value(param.value),
        }

    # ── Device parameter implementations ──────────────────────────────────────

    def _get_device_parameters(
        self, track_index, device_index, track_type="track", device_path=None
    ):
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
            "parameters": params,
        }

    def _set_device_parameter(
        self,
        track_index,
        device_index,
        parameter_index,
        value,
        track_type="track",
        device_path=None,
    ):
        device = self._get_device(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        if parameter_index < 0 or parameter_index >= len(device.parameters):
            raise IndexError("Parameter index out of range")
        param = device.parameters[parameter_index]
        if not param.is_enabled:
            raise Exception("Parameter '%s' cannot be modified" % param.name)
        param.value = float(value)
        return {
            "device_index": device_index,
            "parameter_index": parameter_index,
            "name": param.name,
            "value": param.value,
            "display_value": param.str_for_value(param.value),
        }

    def _set_device_parameter_by_name(
        self, track_index, device_index, parameter_name, value, track_type="track", device_path=None
    ):
        device = self._get_device(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        for i, param in enumerate(device.parameters):
            if param.name == parameter_name:
                if not param.is_enabled:
                    raise Exception("Parameter '%s' cannot be modified" % param.name)
                param.value = float(value)
                return {
                    "device_index": device_index,
                    "parameter_index": i,
                    "name": param.name,
                    "value": param.value,
                    "display_value": param.str_for_value(param.value),
                }
        raise Exception("Parameter '%s' not found on device '%s'" % (parameter_name, device.name))

    def _delete_device(self, track_index, device_index, track_type="track", device_path=None):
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

    def _chain_container(self, track_index, track_type="track", chain_path=None):
        """A track, or a rack chain inside it, that can hold devices.

        ``chain_path`` alternates device and chain indices and ends on a chain:
        ``[2, 0]`` is the first chain of the track's third device. Empty or
        None is the track itself.
        """
        container = self._get_any_track(track_index, track_type)
        path = list(chain_path or [])
        if len(path) % 2:
            raise ValueError(
                "chain_path must alternate device and chain indices and end on a "
                "chain, e.g. [2, 0]; got %r" % (chain_path,)
            )
        for depth in range(0, len(path), 2):
            device_index, chain_index = path[depth], path[depth + 1]
            for step in (device_index, chain_index):
                if isinstance(step, bool) or not isinstance(step, int):
                    raise TypeError("chain_path entries must be integers, got %r" % (step,))
            devices = container.devices
            if device_index < 0 or device_index >= len(devices):
                raise IndexError(
                    "Device index %d out of range (%d devices)" % (device_index, len(devices))
                )
            device = devices[device_index]
            if not getattr(device, "can_have_chains", False):
                raise ValueError("Device '%s' is not a rack; it has no chains" % device.name)
            chains = getattr(device, "chains")
            if chain_index < 0 or chain_index >= len(chains):
                raise IndexError(
                    "Chain index %d out of range on '%s' (%d chains)"
                    % (chain_index, device.name, len(chains))
                )
            container = chains[chain_index]
        return container

    def _insert_device(
        self, track_index, device_name, index=-1, track_type="track", chain_path=None
    ):
        """Insert one of Live's built-in devices by name, without the browser."""
        name = str(device_name or "").strip()
        if not name:
            raise ValueError("device_name is required, e.g. 'Reverb' or 'Drift'")
        container = self._chain_container(track_index, track_type, chain_path)
        count = len(container.devices)
        index = int(index)
        if index != -1 and not 0 <= index <= count:
            raise IndexError("index must be -1 (the end) or 0..%d, got %d" % (count, index))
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
                "%s Use the name Live shows for a built-in device (plug-ins and "
                "presets go through load_instrument_or_effect)%s."
                % (str(e), "; this Live is %s" % edition if edition else "")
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

    def _duplicate_device(self, track_index, device_index, track_type="track", device_path=None):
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
        track_index,
        device_index,
        target_track_index,
        target_position=-1,
        track_type="track",
        device_path=None,
        target_track_type="track",
        target_chain_path=None,
    ):
        """Move a device within its track, or to another track or rack chain."""
        _, _, device = self._device_container(track_index, device_index, track_type, device_path)
        target = self._chain_container(target_track_index, target_track_type, target_chain_path)
        count = len(target.devices)
        position = count if target_position in (None, -1) else int(target_position)
        if not 0 <= position <= count:
            raise IndexError(
                "target_position must be -1 (the end) or 0..%d, got %d" % (count, position)
            )
        name = device.name
        new_index = self._song.move_device(device, target, position)
        return {
            "moved": name,
            "device_index": new_index,
            "devices": self._summarize_devices(target.devices),
        }
