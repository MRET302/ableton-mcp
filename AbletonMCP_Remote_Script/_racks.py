# pyright: strict
"""Racks and drum racks: chains, drum pads, macros and variations."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from ._base import SurfaceBase
from ._support import finite_number

if TYPE_CHECKING:
    from Live.Chain import Chain
    from Live.DrumChain import DrumChain
    from Live.DrumPad import DrumPad
    from Live.RackDevice import RackDevice


def _drum_chain_fields(chain: object) -> dict[str, Any]:
    """A Drum Rack chain's receive note, play note and choke group; {} for
    chains of other racks, which have none."""
    if not hasattr(chain, "in_note"):
        return {}
    drum = cast("DrumChain", chain)
    return {"in_note": drum.in_note, "out_note": drum.out_note, "choke_group": drum.choke_group}


class RacksMixin(SurfaceBase):
    # ── Rack / drum-rack implementations ──────────────────────────────────────
    #
    # Rack-specific members (chains, drum_pads, variations, ...) live on
    # RackDevice, a subclass the base Device type doesn't statically expose, so
    # _get_rack casts to it once can_have_chains has been checked.

    def _get_rack(
        self,
        track_index: int,
        device_index: int,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> RackDevice:
        device = self._get_device(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        if not device.can_have_chains:
            raise Exception(f"Device '{device.name}' is not a rack")
        return cast("RackDevice", device)

    def _get_chain(
        self,
        track_index: int,
        device_index: int,
        chain_index: int,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> Chain:
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        chains = rack.chains
        if chain_index < 0 or chain_index >= len(chains):
            raise IndexError("Chain index out of range")
        return chains[chain_index]

    def _get_drum_pad(
        self,
        track_index: int,
        device_index: int,
        pad_note: int,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> DrumPad:
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        if not rack.can_have_drum_pads:
            raise Exception(f"Device '{rack.name}' is not a drum rack")
        pads = rack.drum_pads
        if pad_note < 0 or pad_note >= len(pads):
            raise IndexError("Pad note out of range (0-127)")
        return pads[pad_note]

    def _get_rack_chains(
        self,
        track_index: int,
        device_index: int,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        chains: list[dict[str, Any]] = []
        for i, chain in enumerate(rack.chains):
            chains.append(
                {
                    "index": i,
                    "name": chain.name,
                    "mute": chain.mute,
                    "solo": chain.solo,
                    "color": chain.color,
                    **_drum_chain_fields(chain),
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
            "visible_macro_count": self._safe_song_property_of(rack, "visible_macro_count", None),
            "has_macro_mappings": self._safe_song_property_of(rack, "has_macro_mappings", None),
            "macros_mapped": list(self._safe_song_property_of(rack, "macros_mapped", []) or []),
            "chains": chains,
            "return_chains": [
                {
                    "index": i,
                    "name": chain.name,
                    "devices": self._summarize_devices(chain.devices),
                }
                for i, chain in enumerate(self._safe_song_property_of(rack, "return_chains", []))
            ],
        }

    def _get_drum_pads(
        self,
        track_index: int,
        device_index: int,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        if not rack.can_have_drum_pads:
            raise Exception(f"Device '{rack.name}' is not a drum rack")
        pads: list[dict[str, Any]] = []
        for pad in rack.visible_drum_pads:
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
        self,
        track_index: int,
        device_index: int,
        chain_index: int,
        mute: bool,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        chain = self._get_chain(
            track_index, device_index, chain_index, track_type=track_type, device_path=device_path
        )
        chain.mute = bool(mute)
        return {"chain_index": chain_index, "mute": chain.mute}

    def _set_chain_solo(
        self,
        track_index: int,
        device_index: int,
        chain_index: int,
        solo: bool,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        chain = self._get_chain(
            track_index, device_index, chain_index, track_type=track_type, device_path=device_path
        )
        chain.solo = bool(solo)
        return {"chain_index": chain_index, "solo": chain.solo}

    def _set_chain_name(
        self,
        track_index: int,
        device_index: int,
        chain_index: int,
        name: str,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        chain = self._get_chain(
            track_index, device_index, chain_index, track_type=track_type, device_path=device_path
        )
        chain.name = name
        return {"chain_index": chain_index, "name": chain.name}

    def _set_chain_color(
        self,
        track_index: int,
        device_index: int,
        chain_index: int,
        color: int,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        chain = self._get_chain(
            track_index, device_index, chain_index, track_type=track_type, device_path=device_path
        )
        chain.color = int(color)
        return {"chain_index": chain_index, "color": chain.color}

    def _set_chain_volume(
        self,
        track_index: int,
        device_index: int,
        chain_index: int,
        value: float,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        chain = self._get_chain(
            track_index, device_index, chain_index, track_type=track_type, device_path=device_path
        )
        chain.mixer_device.volume.value = float(value)
        return {"chain_index": chain_index, "volume": chain.mixer_device.volume.value}

    def _set_chain_pan(
        self,
        track_index: int,
        device_index: int,
        chain_index: int,
        pan: float,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        chain = self._get_chain(
            track_index, device_index, chain_index, track_type=track_type, device_path=device_path
        )
        chain.mixer_device.panning.value = float(pan)
        return {"chain_index": chain_index, "panning": chain.mixer_device.panning.value}

    def _set_drum_pad_mute(
        self,
        track_index: int,
        device_index: int,
        pad_note: int,
        mute: bool,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        pad = self._get_drum_pad(
            track_index, device_index, pad_note, track_type=track_type, device_path=device_path
        )
        pad.mute = bool(mute)
        return {"pad_note": pad_note, "name": pad.name, "mute": pad.mute}

    def _set_drum_pad_solo(
        self,
        track_index: int,
        device_index: int,
        pad_note: int,
        solo: bool,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        pad = self._get_drum_pad(
            track_index, device_index, pad_note, track_type=track_type, device_path=device_path
        )
        pad.solo = bool(solo)
        return {"pad_note": pad_note, "name": pad.name, "solo": pad.solo}

    def _randomize_macros(
        self,
        track_index: int,
        device_index: int,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        rack.randomize_macros()
        return {"track_index": track_index, "device_index": device_index, "randomized": True}

    def _get_variations(
        self,
        track_index: int,
        device_index: int,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        return {
            "track_index": track_index,
            "device_index": device_index,
            "variation_count": rack.variation_count,
            "selected_variation_index": rack.selected_variation_index,
        }

    def _store_variation(
        self,
        track_index: int,
        device_index: int,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        rack.store_variation()
        return {"variation_count": rack.variation_count}

    def _recall_variation(
        self,
        track_index: int,
        device_index: int,
        variation_index: int,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        rack.selected_variation_index = int(variation_index)
        rack.recall_selected_variation()
        return {"selected_variation_index": rack.selected_variation_index}

    def _delete_variation(
        self,
        track_index: int,
        device_index: int,
        variation_index: int,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        rack.selected_variation_index = int(variation_index)
        rack.delete_selected_variation()
        return {"variation_count": rack.variation_count}

    def _set_drum_chain(
        self,
        track_index: int,
        device_index: int,
        chain_index: int,
        in_note: int | None = None,
        out_note: int | None = None,
        choke_group: int | None = None,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        """Set a Drum Rack chain's receive note (-1 = all), play note and
        choke group (0 = none, 1-16)."""
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        if not rack.can_have_drum_pads:
            raise Exception(f"Device '{rack.name}' is not a Drum Rack")
        chain = self._get_chain(
            track_index, device_index, chain_index, track_type=track_type, device_path=device_path
        )
        drum = cast("DrumChain", chain)
        if in_note is not None:
            drum.in_note = _note(in_note, "in_note", allow_all=True)
        if out_note is not None:
            drum.out_note = _note(out_note, "out_note")
        if choke_group is not None:
            if isinstance(choke_group, bool) or not 0 <= int(choke_group) <= 16:
                raise ValueError("choke_group must be 0 (none) to 16")
            drum.choke_group = int(choke_group)
        return {"chain_index": chain_index, "name": drum.name, **_drum_chain_fields(drum)}

    def _insert_rack_chain(
        self,
        track_index: int,
        device_index: int,
        index: int = -1,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        """Add an empty chain to a rack, at ``index`` or (-1) at the end."""
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        count = len(rack.chains)
        if index != -1 and not 0 <= index <= count:
            raise IndexError(f"Chain index {index} out of range (0-{count}, or -1 to append)")
        rack.insert_chain(index)
        position = count if index == -1 else index
        return {
            "rack_name": rack.name,
            "chain_index": position,
            "chain_count": len(rack.chains),
        }

    def _set_visible_macros(
        self,
        track_index: int,
        device_index: int,
        count: int,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        """Show this many macro knobs (Live allows 1 to 16)."""
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        target = int(finite_number(count, "count", 1, 16))
        for _ in range(16):
            current = int(rack.visible_macro_count)
            if current == target:
                break
            if current < target:
                rack.add_macro()
            else:
                rack.remove_macro()
        return {"rack_name": rack.name, "visible_macro_count": int(rack.visible_macro_count)}

    def _copy_drum_pad(
        self,
        track_index: int,
        device_index: int,
        source_note: int,
        destination_note: int,
        track_type: str | None = "track",
        device_path: list[int] | None = None,
    ) -> dict[str, Any]:
        """Copy a Drum Rack pad (its chains and devices) onto another pad."""
        rack = self._get_rack(
            track_index, device_index, track_type=track_type, device_path=device_path
        )
        if not rack.can_have_drum_pads:
            raise Exception(f"'{rack.name}' is not a Drum Rack")
        source = _note(source_note, "source_note")
        destination = _note(destination_note, "destination_note")
        rack.copy_pad(source, destination)
        pad = rack.drum_pads[destination]
        return {
            "rack_name": rack.name,
            "source_note": source,
            "destination_note": destination,
            "destination_name": pad.name,
            "chain_count": len(pad.chains),
        }


def _note(value: int, name: str, allow_all: bool = False) -> int:
    """A MIDI note 0-127 (or -1 for "all notes" where Live allows it)."""
    low = -1 if allow_all else 0
    if isinstance(value, bool) or not low <= int(value) <= 127:
        raise ValueError(f"{name} must be {low} to 127")
    return int(value)
