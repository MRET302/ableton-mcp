"""Live's listeners, which feed the event journal (see ``_events``)."""

from ._base import SurfaceBase
from ._events import MIXER_EVENTS, SONG_EVENTS, TRACK_EVENTS, VIEW_EVENTS, event_value


class ListenersMixin(SurfaceBase):
    # ── Event journal: Live's listeners ───────────────────────────────────────

    def _start_event_listeners(self):
        """Listen to the song, its view, and every track (main thread only)."""
        song = self._song
        for prop in SONG_EVENTS:
            self._listen(self._song_listeners, song, prop, "song." + prop)
        for prop in VIEW_EVENTS:
            self._listen(self._song_listeners, song.view, prop, "view." + prop)
        self._bind_track_listeners()

    def _listen(self, bucket, subject, prop, kind, key=None, extra=None, after=None):
        """Record ``subject.prop``'s new value under ``kind`` when Live reports it."""
        add = getattr(subject, "add_%s_listener" % prop, None)
        if add is None:
            return
        key = key or kind
        extra = extra or {}

        def changed():
            try:
                value = event_value(getattr(subject, prop))
            except Exception:
                value = None  # e.g. "arm" on a group track raises
            event = {"kind": kind, "value": value}
            event.update(extra)
            self._events.record(key, event)
            if after is not None:
                after()

        try:
            add(changed)
            bucket.append((subject, prop, changed))
        except Exception as e:
            self.log_message("Could not listen to %s: %s" % (key, e))

    def _bind_track_listeners(self):
        self._track_rebind_pending = False
        self._remove_listeners(self._track_listeners)
        for i, track in enumerate(self._song.tracks):
            extra = {"track_index": i, "track_name": track.name}
            for prop in TRACK_EVENTS:
                if prop == "arm" and not getattr(track, "can_be_armed", False):
                    continue
                self._listen(
                    self._track_listeners,
                    track,
                    prop,
                    "track." + prop,
                    key="track[%d].%s" % (i, prop),
                    extra=extra,
                )
            mixer = track.mixer_device
            for prop in MIXER_EVENTS:
                param = getattr(mixer, prop, None)
                if param is not None:
                    self._listen(
                        self._track_listeners,
                        param,
                        "value",
                        "track." + prop,
                        key="track[%d].%s" % (i, prop),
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

    def _schedule_track_rebind(self):
        if self._track_rebind_pending:
            return
        self._track_rebind_pending = True
        self.schedule_message(1, self._bind_track_listeners)

    def _remove_listeners(self, bucket):
        while bucket:
            subject, prop, callback = bucket.pop()
            try:
                remove = getattr(subject, "remove_%s_listener" % prop)
                has = getattr(subject, "%s_has_listener" % prop)
                if has(callback):
                    remove(callback)
            except Exception:
                pass  # the subject (a deleted track) is gone already
