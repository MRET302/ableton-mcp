"""The Arrangement: its view, arrangement clips, cue points and locators."""

import os

from ._base import SurfaceBase
from ._support import WAIT, Deferred, finite_number


class ArrangementMixin(SurfaceBase):
    # ── Arrangement view implementations ──────────────────────────────────────

    def _switch_to_arrangement_view(self):
        """Switch Ableton's main window to the Arrangement view"""
        try:
            self.application().view.show_view("Arranger")
            return {"view": "Arranger"}
        except Exception as e:
            self.log_message("Error switching to arrangement view: " + str(e))
            raise

    def _set_current_song_time(self, time_val):
        """Move the arrangement playhead to a position in beats"""
        try:
            self._song.current_song_time = float(time_val)
            # Live applies the write on the next tick; echo the intended value
            # rather than reading back the (still-moving / pre-change) playhead.
            return {"current_song_time": float(time_val)}
        except Exception as e:
            self.log_message("Error setting current song time: " + str(e))
            raise

    def _get_arrangement_clips(self, track_index):
        """Return all clips placed in the Arrangement timeline for a track.

        Each clip dict contains:
          name, start_time, end_time, length, color,
          is_midi_clip, is_audio_clip, is_playing
        """
        try:
            track = self._get_track(track_index)
            clips = []

            # track.arrangement_clips is available in Live 11 / 12
            for index, clip in enumerate(track.arrangement_clips):
                clips.append(
                    {
                        "index": index,
                        "name": clip.name,
                        "start_time": clip.start_time,
                        "end_time": clip.end_time,
                        "length": clip.length,
                        "color": clip.color,
                        "is_midi_clip": clip.is_midi_clip,
                        "is_audio_clip": clip.is_audio_clip,
                        "is_playing": clip.is_playing,
                    }
                )

            return {
                "track_index": track_index,
                "track_name": track.name,
                "clip_count": len(clips),
                "clips": clips,
            }
        except Exception as e:
            self.log_message("Error getting arrangement clips: " + str(e))
            raise

    def _set_arrangement_clip_name(self, track_index, clip_index, name):
        """Rename an Arrangement clip, by its index in get_arrangement_clips."""
        if not isinstance(name, str):
            raise TypeError("name must be a string")
        track = self._get_track(track_index)
        clips = list(track.arrangement_clips)
        if clip_index < 0 or clip_index >= len(clips):
            raise IndexError(
                "Arrangement clip index %d out of range (%d clips on track %d)"
                % (clip_index, len(clips), track_index)
            )
        clip = clips[clip_index]
        clip.name = name
        return {
            "track_index": track_index,
            "clip_index": clip_index,
            "name": clip.name,
            "start_time": clip.start_time,
        }

    def _duplicate_session_clip_to_arrangement(self, track_index, clip_index, destination_time):
        """Copy a Session-view clip into the Arrangement timeline.

        Uses the real Live API:
          track.duplicate_clip_to_arrangement(clip, destination_time)

        Available in Live 11 / 12.  destination_time is in beats from the
        start of the arrangement.
        """
        try:
            track = self._get_track(track_index)
            clip_slot = self._get_clip_slot(track_index, clip_index)

            if not clip_slot.has_clip:
                raise Exception(
                    "No clip in slot " + str(clip_index) + " on track " + str(track_index)
                )

            clip = clip_slot.clip

            # Duplicate to arrangement at the requested beat position
            track.duplicate_clip_to_arrangement(clip, float(destination_time))

            return {
                "success": True,
                "track_index": track_index,
                "track_name": track.name,
                "clip_name": clip.name,
                "destination_time": destination_time,
            }
        except Exception as e:
            self.log_message("Error duplicating clip to arrangement: " + str(e))
            raise

    # ── Deep clip editing implementations ─────────────────────────────────────

    def _create_arrangement_midi_clip(self, track_index, start_time, length):
        track = self._get_track(track_index)
        clip = track.create_midi_clip(float(start_time), float(length))
        return {
            "track_index": track_index,
            "start_time": float(start_time),
            "length": float(length),
            "name": clip.name,
        }

    def _create_arrangement_audio_clip(self, track_index, path, position):
        if not path or not os.path.isabs(path):
            raise ValueError("Audio file path must be absolute")
        track = self._get_track(track_index)
        clip = track.create_audio_clip(path, float(position))
        return {"track_index": track_index, "position": float(position), "name": clip.name}

    # ── Cue points / groove / scale / master & returns implementations ────────

    def _get_cue_points(self):
        cues = []
        for i, cue in enumerate(self._song.cue_points):
            cues.append({"index": i, "name": cue.name, "time": cue.time})
        return {"cue_count": len(cues), "cue_points": cues}

    def _jump_to_next_cue(self):
        self._song.jump_to_next_cue()
        return {"current_song_time": self._song.current_song_time}

    def _jump_to_prev_cue(self):
        self._song.jump_to_prev_cue()
        return {"current_song_time": self._song.current_song_time}

    def _set_or_delete_cue(self):
        self._song.set_or_delete_cue()
        return {"cue_count": len(self._song.cue_points)}

    def _create_locator(self, time_beats, name=None):
        """Create (or rename) the locator at ``time_beats``, without the playhead race.

        ``set_or_delete_cue`` acts at the playhead Live had at the start of the
        tick, so moving the playhead and toggling in one go marks the old spot
        (or deletes a locator there). This moves the playhead, waits until Live
        reports it at the target, toggles, waits for the new cue to appear,
        names it, and puts the playhead back. A locator already at the target
        is renamed instead of toggled, so this never deletes one.
        """
        target = finite_number(time_beats, "time", 0.0, 1e7)
        if name is not None and (not isinstance(name, str) or len(name) > 256):
            raise ValueError("Locator name must be a string of at most 256 characters")
        song = self._song
        if song.is_playing:
            raise ValueError("Stop playback before creating a locator (the playhead moves)")

        def at_target(cue):
            return abs(cue.time - target) < 1e-3

        existing = [cue for cue in song.cue_points if at_target(cue)]
        if len(existing) > 1:
            raise ValueError("Several locators already sit at beat %g" % target)
        if existing:
            if name is not None:
                existing[0].name = name
            return {"time": existing[0].time, "name": existing[0].name, "created": False}

        original_time = float(song.current_song_time)
        before = list(song.cue_points)
        progress = {"toggled": False}

        def step():
            if song.is_playing:
                raise RuntimeError("Playback started while creating the locator")
            if not progress["toggled"]:
                if abs(song.current_song_time - target) >= 1e-3:
                    return WAIT
                if any(at_target(cue) for cue in song.cue_points):
                    raise RuntimeError("A locator appeared at beat %g meanwhile" % target)
                song.set_or_delete_cue()
                progress["toggled"] = True
                return WAIT
            new = [
                cue
                for cue in song.cue_points
                if at_target(cue) and all(cue is not b for b in before)
            ]
            if not new:
                return WAIT
            if len(new) > 1:
                raise RuntimeError("Cannot tell which new locator is ours")
            if name is not None:
                new[0].name = name
            return {"time": new[0].time, "name": new[0].name, "created": True}

        def cleanup(_failed):
            # Only move the playhead back if nobody else has moved it.
            if not song.is_playing and abs(song.current_song_time - target) < 1e-3:
                song.current_song_time = original_time

        song.current_song_time = target
        return Deferred(step, cleanup)

    def _delete_arrangement_range(self, track_index, start_time, end_time):
        """Delete every arrangement clip overlapping [start_time, end_time).

        Arrangement editing was write-only: clips could be created and
        duplicated but never removed, so any structural mistake was permanent
        without going into the GUI by hand. Live exposes Track.delete_clip for
        exactly this.
        """
        track = self._get_track(track_index)
        start = float(start_time)
        end = float(end_time)
        doomed = []
        for clip in track.arrangement_clips:
            # Overlap test, not containment: a clip straddling the boundary
            # still has to go or the hole is not clean.
            if clip.start_time < end and clip.end_time > start:
                doomed.append(clip)
        deleted = []
        for clip in doomed:
            deleted.append({"start_time": clip.start_time, "end_time": clip.end_time})
            track.delete_clip(clip)
        return {
            "track_index": track_index,
            "start_time": start,
            "end_time": end,
            "deleted_count": len(deleted),
            "deleted": deleted,
        }

    # ── Live API additions (docs/live-api/findings-12.4.16.md) ────────────────

    def _back_to_arrangement(self):
        """Press "Back to Arrangement".

        Launching a Session clip latches each track it plays on to the Session;
        while latched, that track's Arrangement clips stay silent, and stopping
        clips or the transport does not unlatch it. Waits until Live applies it.
        """
        song = self._song
        was_latched = bool(song.back_to_arranger)
        song.back_to_arranger = False

        def settled():
            if song.back_to_arranger:
                return WAIT
            still = [
                i
                for i, track in enumerate(song.tracks)
                if self._safe_song_property_of(track, "back_to_arranger", False)
            ]
            return {
                "back_to_arranger": False,
                "was_latched": was_latched,
                "tracks_still_latched": still,
            }

        return Deferred(settled)
