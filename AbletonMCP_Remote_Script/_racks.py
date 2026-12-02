"""Racks and drum racks: chains, drum pads, macros and variations."""

from ._base import SurfaceBase


class RacksMixin(SurfaceBase):
    # ── Rack / drum-rack implementations ──────────────────────────────────────
    #
    # Rack-specific members (chains, drum_pads, variations, ...) live on
    # RackDevice, a subclass the base Device type doesn't statically expose, so
    # they're reached via getattr — same duck-typed pattern as the Simpler tools.

    def _get_rack(self, track_index, device_index, track_type="track", device_path=None):
        device = self._get_device(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        if not device.can_have_chains:
            raise Exception("Device '%s' is not a rack" % device.name)
        return device

    def _get_chain(
        self, track_index, device_index, chain_index, track_type="track", device_path=None
    ):
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        chains = getattr(rack, "chains")
        if chain_index < 0 or chain_index >= len(chains):
            raise IndexError("Chain index out of range")
        return chains[chain_index]

    def _get_drum_pad(
        self, track_index, device_index, pad_note, track_type="track", device_path=None
    ):
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        if not rack.can_have_drum_pads:
            raise Exception("Device '%s' is not a drum rack" % rack.name)
        pads = getattr(rack, "drum_pads")
        if pad_note < 0 or pad_note >= len(pads):
            raise IndexError("Pad note out of range (0-127)")
        return pads[pad_note]

    def _get_rack_chains(self, track_index, device_index, track_type="track", device_path=None):
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        chains = []
        for i, chain in enumerate(getattr(rack, "chains")):
            chains.append(
                {
                    "index": i,
                    "name": chain.name,
                    "mute": chain.mute,
                    "solo": chain.solo,
                    "color": chain.color,
                    # Extend this rack's device_path with [chain index, device
                    # index] to address one of these.
                    "devices": self._summarize_devices(chain.devices),
                }
            )
        return {
            "track_index": track_index,
            "track_type": track_type,
            "device_path": device_path,
            "device_index": device_index,
            "rack_name": rack.name,
            "chains": chains,
        }

    def _get_drum_pads(self, track_index, device_index, track_type="track", device_path=None):
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        if not rack.can_have_drum_pads:
            raise Exception("Device '%s' is not a drum rack" % rack.name)
        pads = []
        for pad in getattr(rack, "visible_drum_pads"):
            pads.append(
                {
                    "note": pad.note,
                    "name": pad.name,
                    "mute": pad.mute,
                    "solo": pad.solo,
                    "has_chains": len(pad.chains) > 0,
                }
            )
        return {"track_index": track_index, "device_index": device_index, "drum_pads": pads}

    def _set_chain_mute(
        self, track_index, device_index, chain_index, mute, track_type="track", device_path=None
    ):
        chain = self._get_chain(
            track_index, device_index, chain_index, track_type=track_type, device_path=device_path
        )
        chain.mute = bool(mute)
        return {"chain_index": chain_index, "mute": chain.mute}

    def _set_chain_solo(
        self, track_index, device_index, chain_index, solo, track_type="track", device_path=None
    ):
        chain = self._get_chain(
            track_index, device_index, chain_index, track_type=track_type, device_path=device_path
        )
        chain.solo = bool(solo)
        return {"chain_index": chain_index, "solo": chain.solo}

    def _set_chain_name(
        self, track_index, device_index, chain_index, name, track_type="track", device_path=None
    ):
        chain = self._get_chain(
            track_index, device_index, chain_index, track_type=track_type, device_path=device_path
        )
        chain.name = name
        return {"chain_index": chain_index, "name": chain.name}

    def _set_chain_color(
        self, track_index, device_index, chain_index, color, track_type="track", device_path=None
    ):
        chain = self._get_chain(
            track_index, device_index, chain_index, track_type=track_type, device_path=device_path
        )
        chain.color = int(color)
        return {"chain_index": chain_index, "color": chain.color}

    def _set_chain_volume(
        self, track_index, device_index, chain_index, value, track_type="track", device_path=None
    ):
        chain = self._get_chain(
            track_index, device_index, chain_index, track_type=track_type, device_path=device_path
        )
        chain.mixer_device.volume.value = float(value)
        return {"chain_index": chain_index, "volume": chain.mixer_device.volume.value}

    def _set_chain_pan(
        self, track_index, device_index, chain_index, pan, track_type="track", device_path=None
    ):
        chain = self._get_chain(
            track_index, device_index, chain_index, track_type=track_type, device_path=device_path
        )
        chain.mixer_device.panning.value = float(pan)
        return {"chain_index": chain_index, "panning": chain.mixer_device.panning.value}

    def _set_drum_pad_mute(
        self, track_index, device_index, pad_note, mute, track_type="track", device_path=None
    ):
        pad = self._get_drum_pad(
            track_index, device_index, pad_note, track_type=track_type, device_path=device_path
        )
        pad.mute = bool(mute)
        return {"pad_note": pad_note, "name": pad.name, "mute": pad.mute}

    def _set_drum_pad_solo(
        self, track_index, device_index, pad_note, solo, track_type="track", device_path=None
    ):
        pad = self._get_drum_pad(
            track_index, device_index, pad_note, track_type=track_type, device_path=device_path
        )
        pad.solo = bool(solo)
        return {"pad_note": pad_note, "name": pad.name, "solo": pad.solo}

    def _randomize_macros(self, track_index, device_index, track_type="track", device_path=None):
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        getattr(rack, "randomize_macros")()
        return {"track_index": track_index, "device_index": device_index, "randomized": True}

    def _get_variations(self, track_index, device_index, track_type="track", device_path=None):
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        return {
            "track_index": track_index,
            "device_index": device_index,
            "variation_count": getattr(rack, "variation_count"),
            "selected_variation_index": getattr(rack, "selected_variation_index"),
        }

    def _store_variation(self, track_index, device_index, track_type="track", device_path=None):
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        getattr(rack, "store_variation")()
        return {"variation_count": getattr(rack, "variation_count")}

    def _recall_variation(
        self, track_index, device_index, variation_index, track_type="track", device_path=None
    ):
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        setattr(rack, "selected_variation_index", int(variation_index))
        getattr(rack, "recall_selected_variation")()
        return {"selected_variation_index": getattr(rack, "selected_variation_index")}

    def _delete_variation(
        self, track_index, device_index, variation_index, track_type="track", device_path=None
    ):
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        setattr(rack, "selected_variation_index", int(variation_index))
        getattr(rack, "delete_selected_variation")()
        return {"variation_count": getattr(rack, "variation_count")}
