# pyright: strict
"""``batch``: many commands in one message, one main-thread pass, one undo step.

Wire format (stable; the liveform client depends on it, see docs/batch.md)::

    request params:  {"ops": [{"type": <command>, "params": {...}}, ...],
                      "atomic": true}
    success result:  {"ok": true, "count": n, "results": [<result of op 0>, ...]}

With ``atomic`` (the default) the first failing op stops the batch and the
ops before it are undone; the reply is an error whose ``detail`` says which
op failed and what the rollback did::

    {"status": "error", "message": "...",
     "detail": {"failed": {"index": i, "type": t, "error": "..."},
                "applied": i, "rolled_back": bool, "rollback": "...",
                "irreversible": [indices of applied ops undo cannot revert],
                "results": [results of the applied ops]}}

Without ``atomic`` every op runs; the result is ``{"ok": <no op failed>,
"count", "results" (null for a failed op), "errors": [{"index", "type",
"error"}]}`` and nothing is rolled back.

How the rollback knows it undoes this batch and not the user's last edit:
Live's undo has no history to inspect, and an undo step with no undoable
change in it may not be recorded at all, in which case ``undo`` would revert
whatever the user did before. So the batch marks its own step: it renames the
first scene (every set has one) with a marker before the first op, and on
failure leaves the marker in place, closes the step and undoes until the
marker is gone (an op that loads from Live's browser splits the step). The
scene's name coming back without the marker proves the undo reverted this
step. On success the marker is removed inside the same step. Ops that change
transport, view or selection are not undoable in Live; they are listed under
``irreversible``.

Live keeps some property changes out of the step they were made in: a tempo
change is its own undo entry, merged with an adjacent tempo change (measured
on 12.4.16: a failed batch's undo reverted its rename and its marker, not
its tempo). The marker only proves the batch's step was undone, so the
rollback also remembers the old value of every property an op sets
(``lom_invoke`` with a value, ``set_tempo``), reads each back after the undo,
and sets any that didn't revert. ``rolled_back`` is true only if every one
reads back as before. A property restored that way adds its own undo entry.
"""

from __future__ import annotations

import json
from typing import Any, cast

from ._base import SurfaceBase
from ._introspection import resolve_lom_path
from ._support import Deferred, Params

MAX_BATCH_OPS = 5000

# Commands a batch refuses before running anything: they act on the undo
# history or the batch itself, replace or save the set, touch dialogs, reload
# this script, or need many ticks by design. convert_audio_to_midi is here
# because Live's analysis may take seconds and may finish on a later tick,
# and whether an undo reverts it cleanly is unmeasured.
NOT_BATCHABLE = frozenset(
    [
        "batch",
        "undo",
        "redo",
        "reload_remote_script",
        "new_live_set",
        "save_live_set",
        "press_dialog_button",
        "record_resample",
        "stop_resample",
        "get_events",
        "introspect_api",
        "convert_audio_to_midi",
    ]
)

# Commands whose effect Live's undo does not revert (transport, view,
# selection, preview, recording state). A batch may run them; if it rolls
# back, they are reported as irreversible.
NOT_UNDOABLE = frozenset(
    [
        "fire_clip",
        "stop_clip",
        "fire_scene",
        "start_playback",
        "stop_playback",
        "stop_all_clips",
        "set_current_song_time",
        "jump_to_next_cue",
        "jump_to_prev_cue",
        "select_track",
        "select_scene",
        "select_clip",
        "select_device",
        "show_view",
        "hide_view",
        "set_follow_song",
        "switch_to_arrangement_view",
        "back_to_arrangement",
        "preview_browser_item",
        "stop_preview",
        "set_session_record",
        "trigger_session_record",
        "capture_midi",
    ]
)

# Commands that set one property, by the property's path: the rollback
# remembers its old value (see the module docstring).
PROPERTY_SETTERS: dict[str, str] = {"set_tempo": "song.tempo"}

# Appended to the first scene's name while an atomic batch runs.
ROLLBACK_MARK = " ⁣mcp-batch"


class BatchError(Exception):
    """A failed atomic batch; ``detail`` goes into the error reply."""

    def __init__(self, message: str, detail: dict[str, Any]) -> None:
        super().__init__(message)
        self.detail = detail


class BatchMixin(SurfaceBase):
    def _batch(self, ops: object, atomic: object = True, trace: object = None) -> dict[str, Any]:
        plan = self._plan_batch(ops)
        self._batch_trace = str(trace) if trace else None
        handlers = self._get_command_handlers()
        if not any(handlers[kind].mutates for kind, _ in plan):
            return self._run_batch_reads(plan, bool(atomic))
        if not atomic:
            return self._run_batch_best_effort(plan)
        return self._run_batch_atomic(plan)

    def _run_batch_reads(self, plan: list[tuple[str, Params]], atomic: bool) -> dict[str, Any]:
        """Only reads: no undo step and no marker, so the set is untouched."""
        results: list[Any] = []
        errors: list[dict[str, Any]] = []
        for i, (kind, params) in enumerate(plan):
            try:
                results.append(self._run_op(kind, params))
            except Exception as e:
                failure = {"index": i, "type": kind, "error": str(e)}
                if atomic:
                    raise BatchError(
                        f"batch op {i} ({kind}) failed: {e}. Every op is a read, so nothing needed undoing.",
                        {
                            "failed": failure,
                            "applied": i,
                            "rolled_back": True,
                            "rollback": "none needed: read-only batch",
                            "irreversible": [],
                            "results": results,
                        },
                    ) from e
                results.append(None)
                errors.append(failure)
        if atomic:
            return {"ok": True, "count": len(plan), "results": results}
        return {"ok": not errors, "count": len(plan), "results": results, "errors": errors}

    def _plan_batch(self, ops: object) -> list[tuple[str, Params]]:
        """Check every op before running any: a bad name or shape fails the
        whole batch with nothing applied."""
        if not isinstance(ops, list):
            raise TypeError("ops must be a list of {type, params} objects")
        items = cast("list[object]", ops)
        if not items:
            raise ValueError("ops is empty")
        if len(items) > MAX_BATCH_OPS:
            raise ValueError(f"A batch takes at most {MAX_BATCH_OPS} ops, got {len(items)}")
        handlers = self._get_command_handlers()
        plan: list[tuple[str, Params]] = []
        for i, item in enumerate(items):
            if not isinstance(item, dict):
                raise TypeError(f"op {i} must be an object with type and params")
            op = cast("dict[str, object]", item)
            kind = op.get("type")
            params = op.get("params", {})
            if not isinstance(kind, str) or kind not in handlers:
                raise ValueError(f"op {i}: unknown command {kind!r}")
            if kind in NOT_BATCHABLE or not handlers[kind].main_thread:
                raise ValueError(f"op {i}: {kind} cannot run inside a batch")
            if params is None:
                params = {}
            if not isinstance(params, dict):
                raise TypeError(f"op {i}: params must be an object")
            plan.append((kind, cast("Params", params)))
        return plan

    def _run_op(self, kind: str, params: Params) -> Any:
        result = self._get_command_handlers()[kind].func(params)
        if isinstance(result, Deferred):
            # It already did its first tick of work; let it put things back.
            if result.cleanup is not None:
                result.cleanup(True)
            raise TypeError(
                f"{kind} needs more than one Live tick to finish, which a batch "
                "cannot wait for; send it on its own"
            )
        return result

    def _run_batch_best_effort(self, plan: list[tuple[str, Params]]) -> dict[str, Any]:
        results: list[Any] = []
        errors: list[dict[str, Any]] = []
        song = self._song
        song.begin_undo_step()
        try:
            for i, (kind, params) in enumerate(plan):
                try:
                    results.append(self._run_op(kind, params))
                except Exception as e:
                    results.append(None)
                    errors.append({"index": i, "type": kind, "error": str(e)})
        finally:
            song.end_undo_step()
        return {"ok": not errors, "count": len(plan), "results": results, "errors": errors}

    def _run_batch_atomic(self, plan: list[tuple[str, Params]]) -> dict[str, Any]:
        song = self._song
        scenes = list(song.scenes)
        marker_scene = scenes[0] if scenes else None
        original_name = marker_scene.name if marker_scene is not None else ""
        marked_name = original_name + ROLLBACK_MARK
        results: list[Any] = []
        failure: dict[str, Any] | None = None
        # path -> (owner object, property, value before the batch first set
        # it), in the order first set
        remembered: dict[str, tuple[object, str, object]] = {}
        song.begin_undo_step()
        try:
            if marker_scene is not None:
                marker_scene.name = marked_name
            for i, (kind, params) in enumerate(plan):
                self._trace_op(i, kind, params)
                try:
                    path = self._set_property_path(kind, params)
                    if path is not None and path not in remembered:
                        before = self._read_property(path)
                        if before is not None:
                            remembered[path] = before
                    results.append(self._run_op(kind, params))
                except Exception as e:
                    failure = {"index": i, "type": kind, "error": str(e)}
                    break
            if failure is None and marker_scene is not None and _name(marker_scene) == marked_name:
                marker_scene.name = original_name
        finally:
            song.end_undo_step()
        if failure is None:
            return {"ok": True, "count": len(plan), "results": results}

        applied = failure["index"]
        rolled_back, how = self._roll_back(
            marker_scene, original_name, marked_name, max_undos=2 * applied + 2
        )
        if rolled_back:
            rolled_back, how = self._restore_properties(remembered, how)
        irreversible = [i for i, (kind, _) in enumerate(plan[:applied]) if kind in NOT_UNDOABLE]
        message = f"batch op {applied} ({failure['type']}) failed: {failure['error']}. "
        if rolled_back:
            message += f"The {applied} op(s) before it were undone"
            message += f" ({how})." if how != "undo" else "."
            if irreversible:
                message += f" Ops {irreversible} change transport, view or selection, which undo does not revert."
        else:
            message += f"Rolling back the {applied} op(s) before it failed: {how}"
        raise BatchError(
            message,
            {
                "failed": failure,
                "applied": applied,
                "rolled_back": rolled_back,
                "rollback": how,
                "irreversible": irreversible,
                "results": results,
            },
        )

    def _trace_op(self, index: int, kind: str, params: Params) -> None:
        """With ``trace`` (a file path), write each op there before it runs,
        flushed, so if Live itself crashes the file's last line names the op
        that crashed it."""
        path = getattr(self, "_batch_trace", None)
        if not path:
            return
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{index} {kind} {json.dumps(params, default=str)[:400]}\n")

    def _roll_back(
        self, marker_scene: Any, original_name: str, marked_name: str, max_undos: int = 1
    ) -> tuple[bool, str]:
        """Undo the batch's step and check, by the marker, that it was ours."""
        if marker_scene is None:
            # No scene to mark: an empty step can't be told from a real one,
            # so undoing could revert the user's own last edit. Don't.
            return False, "the set has no scene to mark the undo step with; nothing was undone"
        if _name(marker_scene) != marked_name:
            # An op renamed or deleted the marked scene; undo would still
            # revert the step, but it can't be verified, so it isn't run.
            return (
                False,
                "an op changed the first scene, so the undo step could not be verified; nothing was undone",
            )
        # Some ops split the step: loading from Live's browser closes the
        # open step and records the load as its own entry, so the batch's
        # changes can span several entries, all after the marker's. Undo
        # until the marker is gone: it was the step's first change, so the
        # entry that removes it is the batch's first, and no earlier one is
        # touched. Each op splits at most once on either side, which bounds
        # the loop.
        undos = 0
        name = _name(marker_scene)
        while name != original_name and undos < max_undos:
            try:
                self._song.undo()
            except Exception as e:
                self._restore_name(marker_scene, original_name)
                return False, f"Live's undo raised: {e}"
            undos += 1
            name = _name(marker_scene)
        if name == original_name:
            return True, "undo" if undos == 1 else f"{undos} undos: ops split the undo step"
        self._restore_name(marker_scene, original_name)
        return False, (
            f"after {undos} undos the marker scene reads {name!r}; the batch's step was not undone"
        )

    @staticmethod
    def _set_property_path(kind: str, params: Params) -> str | None:
        """The property an op sets, when it sets exactly one plain property."""
        if kind == "lom_invoke" and "value" in params:
            path = params.get("path")
            return path if isinstance(path, str) else None
        return PROPERTY_SETTERS.get(kind)

    def _read_property(self, path: str) -> tuple[object, str, object] | None:
        """The property's owner, name and value; None if it isn't a plain
        value (an object) or the path fails before the op does."""
        try:
            owner, name, value = resolve_lom_path(self._lom_roots(), path)
        except Exception:
            return None
        if owner is None or not isinstance(value, (bool, int, float, str)):
            return None
        return owner, name, value

    def _restore_properties(
        self, remembered: dict[str, tuple[object, str, object]], how: str
    ) -> tuple[bool, str]:
        """After the undo: put back each remembered property that didn't
        revert, and check them all.

        Properties are held by their owner object, not their path: an undo
        that removes tracks shifts indices, so a path may name another
        object now. An owner the batch created is gone after the undo, and
        Live raises on any access to it (measured); its properties went
        with it, so they are skipped.
        """
        restored: list[str] = []
        wrong: list[str] = []
        for path, (owner, name, before) in reversed(list(remembered.items())):
            now = _value_of(owner, name)
            if now is _GONE or _same(now, before):
                continue  # gone with the undo, or reverted by it
            try:
                setattr(owner, name, before)
                after: object = getattr(owner, name)
            except Exception as e:
                wrong.append(f"{path} (could not set it back: {e})")
                continue
            if _same(after, before):
                restored.append(path)
            else:
                wrong.append(f"{path} (reads {after!r}, was {before!r})")
        if wrong:
            return False, f"{how}; but these did not return to their old values: {', '.join(wrong)}"
        if restored:
            return (
                True,
                f"{how}, then set back {', '.join(restored)}, which Live's undo did not revert",
            )
        return True, how

    @staticmethod
    def _restore_name(scene: Any, name: str) -> None:
        try:
            scene.name = name
        except Exception:
            pass


_GONE = object()


def _value_of(owner: object, name: str) -> object:
    """``owner.name``, or ``_GONE`` when Live raises because the undo
    removed the owner."""
    try:
        return getattr(owner, name)
    except Exception:
        return _GONE


def _same(a: object, b: object) -> bool:
    """Equal, with Live's float32 storage allowed for (98.6 reads back as
    98.59999847)."""
    if isinstance(a, float) or isinstance(b, float):
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return abs(float(a) - float(b)) <= 1e-6 * max(1.0, abs(float(b)))
        return False
    return a == b


def _name(scene: Any) -> str | None:
    try:
        return str(scene.name)
    except Exception:
        return None
