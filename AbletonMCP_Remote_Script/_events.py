# pyright: strict
"""The event journal: changes Live reported through listeners, for ``get_events``."""

import threading
import time
from collections.abc import Iterable, Sized
from typing import Any, cast

# Longest get_events may wait for a change, in seconds.
MAX_EVENT_WAIT = 30.0


# What the event journal follows. Song and view properties are listened to
# once; track properties (and the track list itself, "song.tracks") are
# rebound whenever the track list changes.
# current_song_time and the meters are left out: they change on every tick.
SONG_EVENTS = (
    "is_playing",
    "tempo",
    "signature_numerator",
    "signature_denominator",
    "loop",
    "loop_start",
    "loop_length",
    "record_mode",
    "session_record",
    "arrangement_overdub",
    "metronome",
    "back_to_arranger",
    "root_note",
    "scale_name",
    "clip_trigger_quantization",
    "swing_amount",
    "groove_amount",
    "return_tracks",
    "scenes",
    "cue_points",
    "appointed_device",
)
VIEW_EVENTS = ("selected_track", "selected_scene", "detail_clip", "selected_parameter")
TRACK_EVENTS = (
    "name",
    "mute",
    "solo",
    "arm",
    "playing_slot_index",
    "fired_slot_index",
    "back_to_arranger",
    "devices",
    "arrangement_clips",
    "current_monitoring_state",
)
MIXER_EVENTS = ("volume", "panning")


def event_value(value: object) -> object:
    """A listener's new value as JSON: plain values as they are, Live objects
    by name, Live lists by length."""
    if value is None or isinstance(value, (bool, str, float)):
        return value
    if isinstance(value, int):
        return int(value)  # Live enums are int subclasses
    name: object = getattr(value, "name", None)
    if isinstance(name, str):
        return name
    try:
        return len(cast(Sized, value))  # Live lists; anything else raises TypeError
    except TypeError:
        return str(value)


class EventJournal:
    """Changes Live reported through listeners, for ``get_events``.

    Listener callbacks run on Live's main thread and only record here;
    ``get_events`` reads from a socket thread and may wait, so every access
    goes through one condition. A change to something already in the journal
    replaces the older entry: a fader drag is one event, not hundreds. The
    journal keeps the newest ``limit`` keys; a reader whose cursor is older
    than the oldest dropped entry is told it missed some.
    """

    def __init__(self, limit: int = 512) -> None:
        self.epoch = f"{int(time.time() * 1000):x}"
        self._limit = limit
        self._cond = threading.Condition()
        self._seq = 0
        self._dropped_through = 0
        self._latest: dict[
            str, dict[str, Any]
        ] = {}  # key -> event, in seq order (re-inserted on change)

    def record(self, key: str, event: dict[str, Any]) -> None:
        with self._cond:
            self._seq += 1
            self._latest.pop(key, None)
            event = dict(event)
            event["key"] = key
            event["seq"] = self._seq
            event["time"] = time.time()
            self._latest[key] = event
            while len(self._latest) > self._limit:
                oldest = next(iter(self._latest))
                self._dropped_through = self._latest.pop(oldest)["seq"]
            self._cond.notify_all()

    def since(
        self,
        cursor: int | None = None,
        kinds: Iterable[str] | None = None,
        timeout: float | None = 0.0,
        epoch: str | None = None,
    ) -> dict[str, Any]:
        """Events after ``cursor``, waiting up to ``timeout`` seconds for one.

        A ``cursor`` of None starts watching: no events, just the current
        cursor. ``kinds`` keeps only events whose kind starts with one of
        the given prefixes ("song.", "track.mute"). A cursor from another
        ``epoch`` (the script restarted since) counts from the start, and
        ``reset`` says so.
        """
        reset = epoch is not None and epoch != self.epoch
        if reset and cursor is not None:
            cursor = 0
        timeout = max(0.0, min(float(timeout or 0.0), MAX_EVENT_WAIT))
        prefixes = tuple(kinds) if kinds else None
        deadline = time.time() + timeout
        with self._cond:
            while True:
                if cursor is None:
                    events: list[dict[str, Any]] = []
                    break
                events = [
                    e
                    for e in self._latest.values()
                    if e["seq"] > cursor and (prefixes is None or e["kind"].startswith(prefixes))
                ]
                remaining = deadline - time.time()
                if events or remaining <= 0:
                    break
                self._cond.wait(remaining)
            return {
                "epoch": self.epoch,
                "cursor": self._seq,
                "events": events,
                "missed_some": cursor is not None and cursor < self._dropped_through,
                "reset": reset,
            }
