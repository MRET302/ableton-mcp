"""Audio capture and analysis for the Ableton MCP server.

This package is the "listening" half of the loop: it turns sound coming out of
Live into something an agent can reason about.

Two concerns, deliberately split so either can evolve independently:

- :mod:`sources` — *where audio comes from*. An :class:`~.sources.AudioSource`
  captures a stretch of audio and hands back a path to a WAV on disk. The
  Ableton-driven :class:`~.sources.ResamplingSource` is the working
  implementation (Route A); :class:`~.sources.LoopbackSource` (Route C, a
  virtual audio device) is stubbed for later.
- :mod:`analysis` — *what the audio means*. Given a WAV path it returns
  measurements (peak/RMS/loudness, spectral balance, tempo, onsets) and can
  render a spectrogram image the model can actually look at.

The seam between them is just a filesystem path, so a new capture source never
touches the analyzer and vice versa.
"""

from .analysis import (
    RICH_AVAILABLE,
    analyze,
    analyze_basic,
    compare,
    compare_analyses,
    spectrogram_png,
)
from .sources import AudioSource, LoopbackSource, ResamplingSource

__all__ = [
    "RICH_AVAILABLE",
    "analyze",
    "analyze_basic",
    "compare",
    "compare_analyses",
    "spectrogram_png",
    "AudioSource",
    "LoopbackSource",
    "ResamplingSource",
]
