# pyright: strict
"""Live's listeners, which feed the event journal (see ``_events``)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ._base import Listener, SurfaceBase
from ._events import MIXER_EVENTS, SONG_EVENTS, TRACK_EVENTS, VIEW_EVENTS, event_value


class ListenersMixin(SurfaceBase):
    # ── Event journal: Live's listeners ───────────────────────────────────────

    def _start_event_listeners(self) -> None:
        """Listen to the song, its view, and every track (main thread only)."""
        song = self._song
        for prop in SONG_EVENTS:
            self._listen(self._song_listeners, song, prop, "song." + prop)
        for prop in VIEW_EVENTS:
            self._listen(self._song_listeners, song.view, prop, "view." + prop)
        self._bind_track_listeners()

    def _listen(
        self,
        bucket: list[Listener],
        subject: object,
        prop: str,
        kind: str,
        key: str | None = None,
        extra: dict[str, Any] | None = None,
        after: Callable[[], None] | None = None,
    ) -> None:
        """Record ``subject.prop``'s new value under ``kind`` when Live reports it."""
        add: Callable[[Callable[[], None]], None] | None = getattr(
            subject, f"add_{prop}_listener", None
        )
        if add is None:
            return
        key = key or kind
        extra = extra or {}

        def changed() -> None:
            try:
                value = event_value(getattr(subject, prop))
            except Exception:
                value = None  # e.g. "arm" on a group track raises
            event: dict[str, Any] = {"kind": kind, "value": value}
            event.update(extra)
            self._events.record(key, event)
            if after is not None:
                after()

        try:
            add(changed)
            bucket.append((subject, prop, changed))
        except Exception as e:
            self.log_message(f"Could not listen to {key}: {e}")

    def _bind_track_listeners(self) -> None:
        self._track_rebind_pending = False
        self._remove_listeners(self._track_listeners)
        for i, track in enumerate(self._song.tracks):
            extra: dict[str, Any] = {"track_index": i, "track_name": track.name}
            for prop in TRACK_EVENTS:
                if prop == "arm" and not getattr(track, "can_be_armed", False):
                    continue
                self._listen(
                    self._track_listeners,
                    track,
                    prop,
                    "track." + prop,
                    key=f"track[{i}].{prop}",
                    extra=extra,
                )
            mixer = track.mixer_device
            for prop in MIXER_EVENTS:
                param: object = getattr(mixer, prop, None)
                if param is not None:
                    self._listen(
                        self._track_listeners,
                        param,
                        "value",
                        "track." + prop,
                        key=f"track[{i}].{prop}",
                        extra=extra,
                    )
        # Track indices in the events above are only right until the track
        # list changes, so rebind then (on the next tick: listeners shouldn't
        # be changed from inside a notification).
        self._listen(
            self._track_listeners,
            self._song,
            "tracks",
            "song.tracks",
            after=self._schedule_track_rebind,
        )

    def _schedule_track_rebind(self) -> None:
        if self._track_rebind_pending:
            return
        self._track_rebind_pending = True
        self.schedule_message(1, self._bind_track_listeners)

    def _remove_listeners(self, bucket: list[Listener]) -> None:
        while bucket:
            subject, prop, callback = bucket.pop()
            try:
                remove: Callable[[Callable[[], None]], None] = getattr(
                    subject, f"remove_{prop}_listener"
                )
                has: Callable[[Callable[[], None]], bool] = getattr(subject, f"{prop}_has_listener")
                if has(callback):
                    remove(callback)
            except Exception:
                pass  # the subject (a deleted track) is gone already
