"""Pieces every handler module shares: the command record, number checks, and
the deferred result for work that needs more of Live's ticks."""

# pyright: strict
import math
from collections.abc import Callable
from typing import Any, NamedTuple

# A command's parameters, as the request's JSON object decoded them.
Params = dict[str, Any]


# A single command handler: the callable that runs it (taking the params dict),
# whether it changes the Live set (and so gets its own undo step), how long to
# wait for it, and whether it runs on Live's main thread. Every command that
# touches the Live API must: the API is not safe to touch from the socket
# thread, even for reads. Only get_events, which reads the event journal and
# may wait for it, runs on the socket thread.
class Command(NamedTuple):
    func: Callable[[Params], Any]
    mutates: bool
    timeout: float
    main_thread: bool


def finite_number(value: object, name: str, minimum: float, maximum: float) -> float:
    """``value`` as a float within [minimum, maximum], or a clear error.

    Live clamps or rejects out-of-range values with errors that don't name the
    parameter, and NaN or infinity can be accepted silently, so check first.
    """
    if isinstance(value, bool):
        raise TypeError(f"{name} must be a number, not a boolean")
    try:
        number = float(value)  # pyright: ignore[reportArgumentType]  # checked below
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number, got {value!r}")
    if math.isnan(number) or math.isinf(number):
        raise ValueError(f"{name} must be finite")
    if not minimum <= number <= maximum:
        raise ValueError(f"{name} must be between {minimum:g} and {maximum:g}, got {number:g}")
    return number


# Live's accepted ranges.
TEMPO_RANGE = (20.0, 999.0)
SIGNATURE_DENOMINATORS = (1, 2, 4, 8, 16)


class Deferred:
    """A handler result that needs more of Live's ticks to finish.

    Some Live state only settles on a later tick: after ``current_song_time``
    is set, ``set_or_delete_cue`` still acts at the old playhead in the same
    tick. A handler that must wait returns ``Deferred(step)``; the dispatcher
    calls ``step()`` once per tick until it returns something other than
    ``WAIT``, which becomes the command's result. ``cleanup(failed)`` runs
    once at the end either way (``failed`` true on an error or on running out
    of ticks), to put back anything the handler changed along the way.
    """

    def __init__(
        self,
        step: Callable[[], Any],
        cleanup: Callable[[bool], None] | None = None,
        max_ticks: int = 20,
    ) -> None:
        self.step = step
        self.cleanup = cleanup
        self.max_ticks = max_ticks


# Returned by a Deferred step that is still waiting for Live.
WAIT: object = object()
