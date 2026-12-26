# pyright: strict
"""Editing what is already in the Arrangement: clear a range, split, trim and
move clips, and write a track's automation lanes.

Live's API has no call for any of these. They rest on two things Live does
when a clip lands on others in the Arrangement:

- it cuts what is under it, as when a clip is dragged there. A blank clip put
  over a span and deleted again leaves the span empty and the clips at its
  edges trimmed (``_blank``);
- a copied *Session* clip's automation is written into the track's lanes over
  the copy's span, and stays when the copy is deleted (``_stamp``). Copying an
  Arrangement clip writes no automation.

A clip that has to survive while something else covers its place is copied
past the end of the song first (``_beyond``), and back after. That copy keeps
what the API can't read back, such as per-note expression.

The way of working comes from Producer Pal (https://github.com/adamjmurray/
producer-pal, MIT, Copyright (c) 2025-2026 Adam Murray and contributors),
whose notes measured it; the code here is our own.
"""

from __future__ import annotations

import os
import tempfile
import wave
from collections.abc import Generator
from contextlib import contextmanager
from itertools import pairwise
from typing import TYPE_CHECKING, Any, cast

from ._base import SurfaceBase
from ._clips import envelope_parameter, write_envelope
from ._support import finite_number

if TYPE_CHECKING:
    from Live.Clip import Clip
    from Live.Track import Track

# Live rounds clip edges; a leftover shorter than this can't be deleted.
EDGE = 1e-3
MAX_BEAT = 1_576_800.0


def _overlaps(clip: Clip, start: float, end: float) -> bool:
    return clip.start_time < end - EDGE and clip.end_time > start + EDGE


def _silence() -> str:
    """A second of silence on disk, for blank clips on audio tracks."""
    path = os.path.join(tempfile.gettempdir(), "ableton-mcp-silence.wav")
    if not os.path.exists(path):
        partial = f"{path}.{os.getpid()}"
        with wave.open(partial, "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(44100)
            f.writeframes(b"\0\0" * 44100)
        os.replace(partial, path)
    return path


class ArrangementEditMixin(SurfaceBase):
    # ── What the edits are made of ───────────────────────────────────────────

    def _editable_track(self, track_index: int) -> Track:
        track = self._get_track(track_index)
        if track.is_foldable:
            raise ValueError(f"'{track.name}' is a group track: it has no Arrangement clips")
        if self._safe_song_property_of(track, "is_frozen", False):
            raise ValueError(f"'{track.name}' is frozen: unfreeze it to edit its clips")
        return track

    def _clip_starting_at(self, track: Track, clip_start: object) -> Clip:
        start = finite_number(clip_start, "clip_start", 0.0, MAX_BEAT)
        for clip in track.arrangement_clips:
            if abs(clip.start_time - start) < EDGE:
                return clip
        starts = ", ".join(f"{c.start_time:g}" for c in track.arrangement_clips)
        raise ValueError(
            f"No Arrangement clip starts at beat {start:g} on '{track.name}' "
            f"(clips start at: {starts or 'none'})"
        )

    @staticmethod
    def _beyond(track: Track, edited_to: float = 0.0) -> float:
        """A beat past everything on the track, take lanes included, and past
        ``edited_to``, where the edit under way ends."""
        ends = [edited_to, *(c.end_time for c in track.arrangement_clips)]
        for lane in track.take_lanes:
            ends += [c.end_time for c in lane.arrangement_clips]
        return float(int(max(ends)) + 8)

    @contextmanager
    def _scratch_clip(self, track: Track, length: float) -> Generator[Clip]:
        """A blank Session clip ``length`` beats long on ``track``, removed
        afterwards (with the scene, if one had to be added for it)."""
        song = self._song
        slot = next(
            (s for s in track.clip_slots if not s.has_clip),
            None,
        )
        scene = None
        if slot is None:
            scene = song.create_scene(-1)
            slot = list(track.clip_slots)[-1]
        try:
            if track.has_midi_input:
                slot.create_clip(length)
                clip = slot.clip
            else:
                slot.create_audio_clip(_silence())
                clip = slot.clip
                # Only a warped clip's automation is written; unlooped, its end
                # may lie past the file's.
                clip.warping = True
                clip.looping = False
                clip.loop_end = length
                clip.end_marker = length
            yield clip
        finally:
            if slot.has_clip:
                slot.delete_clip()
            if scene is not None:
                song.delete_scene(list(song.scenes).index(scene))

    def _blank(self, track: Track, start: float, end: float) -> None:
        """Empty ``start``..``end``: clips inside go, those across an edge are
        cut there. Automation stays."""
        if end - start < EDGE or not any(_overlaps(c, start, end) for c in track.arrangement_clips):
            return
        if track.has_midi_input:
            track.delete_clip(track.create_midi_clip(start, end - start))
            return
        with self._scratch_clip(track, end - start) as scratch:
            track.delete_clip(track.duplicate_clip_to_arrangement(scratch, start))

    @staticmethod
    def _describe_clip(clip: Clip) -> dict[str, Any]:
        return {"name": clip.name, "start_time": clip.start_time, "end_time": clip.end_time}

    @staticmethod
    def _put_back(track: Track, parked: list[tuple[Clip, dict[str, Any]]]) -> list[str]:
        """Copy each parked clip back where it was. One that can't be stays
        where it is parked; what is wrong is returned, so the rest go back."""
        lost: list[str] = []
        for copy, was in parked:
            try:
                track.duplicate_clip_to_arrangement(copy, was["start_time"])
                track.delete_clip(copy)
            except Exception as e:
                lost.append(f"'{was['name']}' from beat {was['start_time']:g} ({e})")
        return lost

    # ── Commands ─────────────────────────────────────────────────────────────

    def _clear_arrangement_range(
        self, track_index: int, start_time: object, end_time: object
    ) -> dict[str, Any]:
        """Empty a span of a track, cutting the clips across its edges."""
        track = self._editable_track(track_index)
        start = finite_number(start_time, "start_time", 0.0, MAX_BEAT)
        end = finite_number(end_time, "end_time", 0.0, MAX_BEAT)
        if end - start < EDGE:
            raise ValueError(f"end_time ({end:g}) must be after start_time ({start:g})")
        self._blank(track, start, end)
        left = [c for c in track.arrangement_clips if _overlaps(c, start, end)]
        if left:
            raise RuntimeError(f"Live left {len(left)} clip(s) between beats {start:g} and {end:g}")
        return {"track_index": track_index, "start_time": start, "end_time": end}

    def _trim_arrangement_clip(
        self,
        track_index: int,
        clip_start: object,
        start_time: object = None,
        end_time: object = None,
    ) -> dict[str, Any]:
        """Cut a clip's start, end or both, in place."""
        track = self._editable_track(track_index)
        clip = self._clip_starting_at(track, clip_start)
        old_start, old_end = clip.start_time, clip.end_time
        start = (
            old_start
            if start_time is None
            else finite_number(start_time, "start_time", 0.0, MAX_BEAT)
        )
        end = old_end if end_time is None else finite_number(end_time, "end_time", 0.0, MAX_BEAT)
        if start < old_start - EDGE or end > old_end + EDGE:
            raise ValueError(
                f"The clip spans beats {old_start:g} to {old_end:g}: a trim can only shorten it"
            )
        if end - start < EDGE:
            raise ValueError("Nothing of the clip would be left")
        self._blank(track, end, old_end)
        self._blank(track, old_start, start)
        return {
            "track_index": track_index,
            **self._describe_clip(self._clip_starting_at(track, start)),
        }

    def _split_arrangement_clip(
        self, track_index: int, clip_start: object, at: object
    ) -> dict[str, Any]:
        """Split a clip at one or more beats of the Arrangement."""
        track = self._editable_track(track_index)
        clip = self._clip_starting_at(track, clip_start)
        start, end = clip.start_time, clip.end_time
        if not isinstance(at, list) or not at:
            raise ValueError("at must be a list of beats")
        cuts = sorted({finite_number(b, "at", 0.0, MAX_BEAT) for b in cast("list[object]", at)})
        outside = [b for b in cuts if not start + EDGE < b < end - EDGE]
        if outside:
            raise ValueError(
                f"Can't split at {', '.join(f'{b:g}' for b in outside)}: "
                f"the clip spans beats {start:g} to {end:g}"
            )
        edges = [start, *cuts, end]
        if any(b - a < EDGE for a, b in pairwise(edges)):
            raise ValueError("Two split points are at the same beat")
        # The whole clip past the end; each later piece is a copy of it cut
        # down there, then put back.
        whole = track.duplicate_clip_to_arrangement(clip, self._beyond(track))
        try:
            self._blank(track, cuts[0], end)
            for a, b in pairwise(edges[1:]):
                at_beat = self._beyond(track)
                track.duplicate_clip_to_arrangement(whole, at_beat)
                self._blank(track, at_beat + b - start, at_beat + end - start)
                self._blank(track, at_beat, at_beat + a - start)
                piece = self._clip_starting_at(track, at_beat + a - start)
                track.duplicate_clip_to_arrangement(piece, a)
                track.delete_clip(piece)
        except Exception as e:
            raise RuntimeError(
                f"Splitting stopped ({e}). The whole clip is kept at beat {whole.start_time:g}"
            ) from e
        track.delete_clip(whole)
        pieces = [self._describe_clip(self._clip_starting_at(track, a)) for a in edges[:-1]]
        return {"track_index": track_index, "clips": pieces}

    def _move_arrangement_clip(
        self,
        track_index: int,
        clip_start: object,
        to: object,
        to_track_index: int | None = None,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        """Move a clip in time, or to another track of its kind."""
        source = self._editable_track(track_index)
        clip = self._clip_starting_at(source, clip_start)
        target_index = track_index if to_track_index is None else to_track_index
        target = self._editable_track(target_index)
        start = finite_number(to, "to", 0.0, MAX_BEAT)
        length = clip.end_time - clip.start_time
        if clip.is_midi_clip != bool(target.has_midi_input):
            kind = "MIDI" if clip.is_midi_clip else "audio"
            raise ValueError(f"'{target.name}' can't hold an {kind} clip")
        same = target_index == track_index
        if same and abs(clip.start_time - start) < EDGE:
            return {"track_index": target_index, **self._describe_clip(clip)}
        under = [
            c
            for c in target.arrangement_clips
            if _overlaps(c, start, start + length)
            and not (same and abs(c.start_time - clip.start_time) < EDGE)
        ]
        if under and not overwrite:
            listed = ", ".join(f"'{c.name}' at {c.start_time:g}" for c in under)
            raise ValueError(f"Other clips are there ({listed}); pass overwrite to cut them")
        # By way of the end of the song, so a move onto part of its own old
        # place doesn't cut the original before it is copied.
        parked = target.duplicate_clip_to_arrangement(clip, self._beyond(target, start + length))
        source.delete_clip(clip)
        self._blank(target, start, start + length)
        target.duplicate_clip_to_arrangement(parked, start)
        target.delete_clip(parked)
        return {
            "track_index": target_index,
            **self._describe_clip(self._clip_starting_at(target, start)),
        }

    def _write_arrangement_automation(
        self, track_index: int, start_time: object, end_time: object, lanes: object
    ) -> dict[str, Any]:
        """Write one or more of a track's automation lanes over a span.

        Point times are beats of the Arrangement. Over the span each lane is
        replaced; outside it nothing changes, and where the span ends the lane
        steps back to what it was. The clips there are moved aside and put
        back (new clip objects, same content).
        """
        track = self._editable_track(track_index)
        start = finite_number(start_time, "start_time", 0.0, MAX_BEAT)
        end = finite_number(end_time, "end_time", 0.0, MAX_BEAT)
        if end - start < EDGE:
            raise ValueError(f"end_time ({end:g}) must be after start_time ({start:g})")
        if not isinstance(lanes, list) or not lanes:
            raise ValueError("lanes must be a list of {points, and the parameter}")
        plan: list[tuple[Any, list[dict[str, Any]], str, int]] = []
        for i, item in enumerate(cast("list[dict[str, Any]]", lanes)):
            param = envelope_parameter(self, track_index, item)
            if item.get("mixer") is not None and not track.has_audio_output:
                # Measured: the lane goes when the stamp does
                raise ValueError(
                    f"'{track.name}' makes no sound yet, and Live keeps no mixer automation "
                    "on such a track: add its instrument first"
                )
            points = [
                {**p, "time": finite_number(p.get("time"), "time", start, end) - start}
                for p in cast("list[dict[str, Any]]", item.get("points") or [])
            ]
            if not points:
                raise ValueError(f"lane {i} ({param.name}) has no points")
            if any(param is other or param == other for other, *_ in plan):
                raise ValueError(f"{param.name} is in the list twice")
            state = int(self._safe_song_property_of(param, "automation_state", 0))
            plan.append((param, points, str(item.get("shape", "ramp")), state))

        parked: list[tuple[Clip, dict[str, Any]]] = []
        written: list[dict[str, Any]] = []
        with self._scratch_clip(track, end - start) as scratch:
            for param, points, shape, _ in plan:
                write_envelope(scratch, param, points, shape)
            for clip in [c for c in track.arrangement_clips if _overlaps(c, start, end)]:
                was = self._describe_clip(clip)
                parked.append(
                    (track.duplicate_clip_to_arrangement(clip, self._beyond(track, end)), was)
                )
                track.delete_clip(clip)
            try:
                stamp = track.duplicate_clip_to_arrangement(scratch, start)
                follows = not self._safe_song_property_of(track, "back_to_arranger", False)
                for param, points, _, state in plan:
                    now = int(self._safe_song_property_of(param, "automation_state", 0))
                    written.append(
                        {
                            "parameter": param.name,
                            "point_count": len(points),
                            # A lane that was there already, or a track playing
                            # its Session clips, can't tell.
                            "written": bool(now) if follows and not state else None,
                        }
                    )
                track.delete_clip(stamp)
            finally:
                lost = self._put_back(track, parked)
        if lost:
            raise RuntimeError(f"Some clips didn't go back to their place: {'; '.join(lost)}")
        for _, was in parked:
            back = self._describe_clip(self._clip_starting_at(track, was["start_time"]))
            if back["name"] != was["name"] or abs(back["end_time"] - was["end_time"]) > EDGE:
                raise RuntimeError(f"A clip didn't come back as it was: {was} is now {back}")
        refused = [w["parameter"] for w in written if w["written"] is False]
        if refused:
            raise RuntimeError(
                f"Live wrote no automation for {', '.join(refused)}. Options > Lock Envelopes "
                "does that: switch it off in Live and try again"
            )
        return {
            "track_index": track_index,
            "start_time": start,
            "end_time": end,
            "lanes": written,
            "clips_put_back": len(parked),
        }
