"""Typed stand-ins for Live's integer enums, keyed by musical names.

Live's API takes bare integers for grids, launch modes, warp modes and so on,
and those integers are neither guessable nor consistent between enums. Passing
them through the MCP surface put the burden of remembering the mapping on the
caller, in a docstring — which is exactly where it went wrong: ``quantize_clip``
documented ``5 = 1/16`` when :class:`GridQuantization` 5 is a **half note**, so
the default quantized to a grid 8x coarser than advertised.

Two enums make the hazard concrete. The same musical value has different
integers depending on which property it is being written to::

    1 bar as a global trigger quantization (Quantization)      -> 4
    1 bar as a per-clip launch quantization (ClipLaunchQuantization) -> 5

so a number that is correct in one call is silently wrong in the other.

Each member therefore carries both a musical label (what agents pass and what
Live's own UI shows) and ``live_value``, the integer the Live API wants. Tools
accept the label; the ``live_value`` is applied at the wire boundary. The values
here are transcribed from the ``ableton-live-stubs`` package, not from memory.

The Remote Script cannot import this module — it is a separate package inside
Ableton's interpreter — so it keeps receiving plain integers over the wire.
This module is the single place those integers are named.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Self, cast


class LiveEnum(str, Enum):
    """A string enum whose members also carry the integer Live's API expects.

    Subclass members are declared as ``NAME = ("label", live_int)``. The label
    is the enum's value, so it is what appears in the generated JSON schema and
    what an agent passes; ``live_value`` is what goes over the wire.
    """

    live_value: int

    def __new__(cls, label: str, live_value: int) -> Self:
        obj = str.__new__(cls, label)
        obj._value_ = label
        obj.live_value = live_value
        return obj

    def __str__(self) -> str:
        return self.value


class GridQuantization(LiveEnum):
    """Grid for ``Clip.quantize`` — see :func:`MCP_Server.server.quantize_clip`.

    Note there are no triplet grids here; Live exposes triplets on the
    *launch*/*record* quantization enums but not on the note grid.
    """

    NONE = ("none", 0)
    BARS_8 = ("8 bars", 1)
    BARS_4 = ("4 bars", 2)
    BARS_2 = ("2 bars", 3)
    BAR = ("1 bar", 4)
    HALF = ("1/2", 5)
    QUARTER = ("1/4", 6)
    EIGHTH = ("1/8", 7)
    SIXTEENTH = ("1/16", 8)
    THIRTYSECOND = ("1/32", 9)


class Quantization(LiveEnum):
    """Global clip-trigger quantization (``Song.clip_trigger_quantization``)."""

    NONE = ("none", 0)
    BARS_8 = ("8 bars", 1)
    BARS_4 = ("4 bars", 2)
    BARS_2 = ("2 bars", 3)
    BAR = ("1 bar", 4)
    HALF = ("1/2", 5)
    HALF_TRIPLET = ("1/2T", 6)
    QUARTER = ("1/4", 7)
    QUARTER_TRIPLET = ("1/4T", 8)
    EIGHTH = ("1/8", 9)
    EIGHTH_TRIPLET = ("1/8T", 10)
    SIXTEENTH = ("1/16", 11)
    SIXTEENTH_TRIPLET = ("1/16T", 12)
    THIRTYSECOND = ("1/32", 13)


class ClipLaunchQuantization(LiveEnum):
    """Per-clip launch quantization (``Clip.launch_quantization``).

    Offset by one from :class:`Quantization` because of the extra ``global``
    member at 0 — the reason these are separate types rather than one shared
    enum.
    """

    GLOBAL = ("global", 0)
    NONE = ("none", 1)
    BARS_8 = ("8 bars", 2)
    BARS_4 = ("4 bars", 3)
    BARS_2 = ("2 bars", 4)
    BAR = ("1 bar", 5)
    HALF = ("1/2", 6)
    HALF_TRIPLET = ("1/2T", 7)
    QUARTER = ("1/4", 8)
    QUARTER_TRIPLET = ("1/4T", 9)
    EIGHTH = ("1/8", 10)
    EIGHTH_TRIPLET = ("1/8T", 11)
    SIXTEENTH = ("1/16", 12)
    SIXTEENTH_TRIPLET = ("1/16T", 13)
    THIRTYSECOND = ("1/32", 14)


class RecordingQuantization(LiveEnum):
    """MIDI recording quantization (``Song.midi_recording_quantization``).

    Has the combined grids (``1/8 + 1/8T``) that the other quantization enums
    lack, and no bar-length grids at all.
    """

    NONE = ("none", 0)
    QUARTER = ("1/4", 1)
    EIGHTH = ("1/8", 2)
    EIGHTH_TRIPLET = ("1/8T", 3)
    EIGHTH_AND_TRIPLET = ("1/8 + 1/8T", 4)
    SIXTEENTH = ("1/16", 5)
    SIXTEENTH_TRIPLET = ("1/16T", 6)
    SIXTEENTH_AND_TRIPLET = ("1/16 + 1/16T", 7)
    THIRTYSECOND = ("1/32", 8)


class LaunchMode(LiveEnum):
    """How a clip responds to being launched (``Clip.launch_mode``)."""

    TRIGGER = ("trigger", 0)
    GATE = ("gate", 1)
    TOGGLE = ("toggle", 2)
    REPEAT = ("repeat", 3)


class WarpMode(LiveEnum):
    """Audio time-stretching algorithm (``Clip.warp_mode``)."""

    BEATS = ("beats", 0)
    TONES = ("tones", 1)
    TEXTURE = ("texture", 2)
    REPITCH = ("repitch", 3)
    COMPLEX = ("complex", 4)
    REX = ("rex", 5)
    COMPLEX_PRO = ("complex pro", 6)


class SimplerPlaybackMode(LiveEnum):
    """Simpler's playback mode (``SimplerDevice.playback_mode``)."""

    CLASSIC = ("classic", 0)
    ONE_SHOT = ("one-shot", 1)
    SLICING = ("slicing", 2)


class SlicingStyle(LiveEnum):
    """How Simpler divides a sample into slices (``Sample.slicing_style``)."""

    TRANSIENT = ("transient", 0)
    BEAT = ("beat", 1)
    REGION = ("region", 2)
    MANUAL = ("manual", 3)


class MonitoringState(LiveEnum):
    """Track input monitoring (``Track.current_monitoring_state``)."""

    IN = ("in", 0)
    AUTO = ("auto", 1)
    OFF = ("off", 2)


class SessionRecordStatus(LiveEnum):
    """Session record state, polled while waiting for a capture to finish.

    Internal rather than a tool parameter: the capture code compares the
    Remote Script's reported status against these instead of bare 0/1/2.
    """

    OFF = ("off", 0)
    ON = ("on", 1)
    TRANSITION = ("transition", 2)


class BrowserCategory(str, Enum):
    """Top-level browser sections. Plain strings — Live keys these by name.

    Values must match the attribute names on ``Application.Browser`` exactly,
    since the Remote Script resolves them with ``getattr(browser, name)``.
    """

    ALL = "all"
    INSTRUMENTS = "instruments"
    SOUNDS = "sounds"
    DRUMS = "drums"
    AUDIO_EFFECTS = "audio_effects"
    MIDI_EFFECTS = "midi_effects"
    SAMPLES = "samples"
    PLUGINS = "plugins"
    MAX_FOR_LIVE = "max_for_live"
    PACKS = "packs"
    USER_LIBRARY = "user_library"

    def __str__(self) -> str:
        return self.value


class ViewName(str, Enum):
    """Live view identifiers, spelled exactly as ``Application.View`` wants.

    Not every view can be hidden — see :data:`HIDEABLE_VIEWS`.
    """

    SESSION = "Session"
    ARRANGER = "Arranger"
    BROWSER = "Browser"
    DETAIL = "Detail"
    DETAIL_CLIP = "Detail/Clip"
    DETAIL_DEVICE_CHAIN = "Detail/DeviceChain"

    def __str__(self) -> str:
        return self.value


# Live refuses to hide Session/Arranger (one of them is always showing), so
# hide_view accepts only this subset.
HIDEABLE_VIEWS = frozenset(
    {
        ViewName.BROWSER,
        ViewName.DETAIL,
        ViewName.DETAIL_CLIP,
        ViewName.DETAIL_DEVICE_CHAIN,
    }
)


def coerce[E: Enum](enum_cls: type[E], value: Any) -> E:
    """Return ``value`` as a member of ``enum_cls``, accepting a plain string.

    Tool functions annotate their parameters with these enums, and an MCP client
    goes through Pydantic, which coerces for us. Calling the same function
    directly from Python does not — a raw ``"Session"`` stayed a ``str`` and the
    ``.value`` access blew up with ``'str' object has no attribute 'value'``,
    far from the caller's mistake.

    Coercing rather than merely tolerating keeps the validation: an unknown
    string raises ``ValueError`` listing what is actually accepted.
    """
    if isinstance(value, enum_cls):
        return value
    try:
        return enum_cls(value)
    except ValueError:
        allowed = ", ".join(repr(m.value) for m in enum_cls)
        raise ValueError(
            f"{value!r} is not a valid {enum_cls.__name__}. Expected one of: {allowed}"
        ) from None


# Fields in the Remote Script's replies that carry one of these enums as
# Live's integer. Reads report the label, the same word the setters take.
_READ_FIELDS: dict[str, type[LiveEnum]] = {
    "launch_mode": LaunchMode,
    "launch_quantization": ClipLaunchQuantization,
    "warp_mode": WarpMode,
    "available_warp_modes": WarpMode,
    "monitoring_state": MonitoringState,
    "playback_mode": SimplerPlaybackMode,
    "slicing_style": SlicingStyle,
    "clip_trigger_quantization": Quantization,
    "midi_recording_quantization": RecordingQuantization,
    "session_record_status": SessionRecordStatus,
}


def label_for(enum_cls: type[LiveEnum], live_value: int) -> str | int:
    """The label of Live's integer, or the integer when no member has it."""
    for member in enum_cls:
        if member.live_value == live_value:
            return member.value
    return live_value


def name_enums(value: Any) -> Any:
    """Replace Live's enum integers with their labels, at any depth.

    Only the fields in ``_READ_FIELDS`` change, and only when they hold an
    int (not a bool); everything else is returned as it was.
    """
    if isinstance(value, dict):
        out: dict[Any, Any] = {}
        for key, item in cast(dict[Any, Any], value).items():
            enum_cls = _READ_FIELDS.get(key) if isinstance(key, str) else None
            if enum_cls is not None and isinstance(item, int) and not isinstance(item, bool):
                out[key] = label_for(enum_cls, item)
            elif enum_cls is not None and isinstance(item, list):
                out[key] = [
                    label_for(enum_cls, v) if isinstance(v, int) and not isinstance(v, bool) else v
                    for v in cast(list[Any], item)
                ]
            else:
                out[key] = name_enums(item)
        return out
    if isinstance(value, list):
        return [name_enums(item) for item in cast(list[Any], value)]
    return value
