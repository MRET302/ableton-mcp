"""Tests for A/B audio comparison (no Ableton needed).

The dict-level tests (:func:`compare_analyses`) run everywhere; the file-level
ones synthesize real WAVs and are skipped without the optional audio extra.
"""

import math
import struct
import wave

import pytest

from MCP_Server.audio import RICH_AVAILABLE, analysis

_NOTABLE = analysis._NOTABLE_DB


def _write_wav(path, framerate, frames_int16, channels=1):
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(framerate)
        wf.writeframes(b"".join(struct.pack("<h", v) for v in frames_int16))


def _tone(framerate, seconds, hz, amplitude):
    n = int(framerate * seconds)
    return [int(amplitude * 32767 * math.sin(2 * math.pi * hz * i / framerate)) for i in range(n)]


# ── compare_analyses: pure dict math, always runs ────────────────────────────


def _basic(rms_dbfs, peak_dbfs=-3.0, **extra):
    result = {
        "rms_dbfs": rms_dbfs,
        "peak_dbfs": peak_dbfs,
        "crest_factor_db": peak_dbfs - rms_dbfs,
        "clipped": False,
        "silent": False,
    }
    result.update(extra)
    return result


def test_identical_analyses_report_no_notable_difference():
    a = _basic(-12.0)
    result = analysis.compare_analyses(a, dict(a))

    assert result["level"]["rms_dbfs"]["delta"] == 0.0
    assert result["level"]["gain_match_db"] == 0.0
    assert result["summary"] == ["No notable differences (all deltas below ~1 dB)."]


def test_level_delta_and_gain_match_are_opposite_signs():
    # B is 3 dB louder, so matching it back to A means turning it DOWN 3 dB.
    result = analysis.compare_analyses(_basic(-12.0), _basic(-9.0))

    assert result["level"]["rms_dbfs"]["delta"] == 3.0
    assert result["level"]["gain_match_db"] == -3.0
    assert any("3.0 dB louder overall" in line for line in result["summary"])


def test_pure_gain_change_reports_no_tonal_change():
    """The core guard: +3 dB on everything must not read as a tonal shift."""
    bands_a = {name: {"dbfs": -20.0, "fraction": 0.16} for name in analysis._BAND_LABELS}
    bands_b = {name: {"dbfs": -17.0, "fraction": 0.16} for name in analysis._BAND_LABELS}

    result = analysis.compare_analyses(_basic(-12.0, bands=bands_a), _basic(-9.0, bands=bands_b))

    for band in result["bands"].values():
        assert band["delta_db"] == 3.0  # raw delta sees the gain
        assert band["relative_delta_db"] == 0.0  # gain-matched sees no tone change
    assert not any("hotter" in line or "thinner" in line for line in result["summary"])


def test_tonal_change_survives_gain_matching_and_is_ranked():
    bands_a = {name: {"dbfs": -20.0, "fraction": 0.16} for name in analysis._BAND_LABELS}
    bands_b = dict(bands_a)
    bands_b["low_mid"] = {"dbfs": -15.0, "fraction": 0.30}  # +5 dB of mud
    bands_b["high"] = {"dbfs": -22.0, "fraction": 0.10}  # -2 dB of air

    result = analysis.compare_analyses(_basic(-12.0, bands=bands_a), _basic(-12.0, bands=bands_b))

    assert result["bands"]["low_mid"]["relative_delta_db"] == 5.0
    assert result["bands"]["high"]["relative_delta_db"] == -2.0
    assert result["bands"]["mid"]["relative_delta_db"] == 0.0
    # Biggest move first, and it names the band in words.
    assert "low-mid" in result["summary"][0]
    assert "+5.0 dB hotter" in result["summary"][0]


def test_new_clipping_is_flagged():
    result = analysis.compare_analyses(
        _basic(-12.0), _basic(-2.0, peak_dbfs=0.0, clipped=True), label_b="after"
    )

    assert any("CLIPS" in flag for flag in result["flags"])
    assert "CLIPS" in result["summary"][0]  # flags lead the summary


def test_resolved_clipping_and_new_silence_are_flagged():
    fixed = analysis.compare_analyses(_basic(-2.0, clipped=True), _basic(-12.0))
    assert any("no longer does" in flag for flag in fixed["flags"])

    muted = analysis.compare_analyses(_basic(-12.0), _basic(-120.0, silent=True))
    assert any("SILENT" in flag for flag in muted["flags"])


def test_negative_correlation_flags_phase_problem():
    result = analysis.compare_analyses(
        _basic(-12.0, stereo_correlation=0.9), _basic(-12.0, stereo_correlation=-0.4)
    )

    assert any("phase problem" in flag for flag in result["flags"])


def test_crest_factor_drop_is_described_as_compression():
    a = _basic(-12.0, peak_dbfs=-2.0)  # crest 10
    b = _basic(-12.0, peak_dbfs=-6.0)  # crest 6

    result = analysis.compare_analyses(a, b)

    assert result["level"]["crest_factor_db"]["delta"] == -4.0
    assert any("more compressed" in line for line in result["summary"])


def test_labels_appear_in_summary_text():
    result = analysis.compare_analyses(
        _basic(-12.0), _basic(-6.0), label_a="reference", label_b="my mix"
    )

    assert any("my mix" in line for line in result["summary"])
    assert result["labels"] == {"a": "reference", "b": "my mix"}


def test_missing_rich_tier_degrades_without_crashing():
    """Basic-only analyses still compare; rich-only sections are simply absent."""
    result = analysis.compare_analyses(_basic(-12.0), _basic(-6.0))

    assert "level" in result
    assert "bands" not in result
    assert "stereo" not in result
    assert result["summary"]


def test_analysis_error_propagates():
    result = analysis.compare_analyses({"error": "Empty or invalid WAV"}, _basic(-12.0))

    assert "error" in result
    assert "analysis of a failed" in result["error"]


# ── compare: end-to-end over real files ──────────────────────────────────────


def test_compare_reads_two_files_and_reports_level_difference(tmp_path):
    fr = 8000
    quiet, loud = tmp_path / "quiet.wav", tmp_path / "loud.wav"
    _write_wav(quiet, fr, _tone(fr, 1.0, 220, 0.1))
    _write_wav(loud, fr, _tone(fr, 1.0, 220, 0.4))

    result = analysis.compare(str(quiet), str(loud), rich=False)

    assert result["paths"] == {"a": str(quiet), "b": str(loud)}
    # 0.1 -> 0.4 amplitude is +12 dB.
    assert result["level"]["rms_dbfs"]["delta"] == pytest.approx(12.0, abs=0.2)
    assert result["level"]["gain_match_db"] == pytest.approx(-12.0, abs=0.2)


@pytest.mark.skipif(not RICH_AVAILABLE, reason="requires the 'audio' extra")
def test_compare_detects_a_real_spectral_difference(tmp_path):
    """A low tone vs a high tone must differ in the bands, gain-matched."""
    fr = 22050
    low, high = tmp_path / "low.wav", tmp_path / "high.wav"
    _write_wav(low, fr, _tone(fr, 1.0, 120, 0.3))  # in the "bass" band
    _write_wav(high, fr, _tone(fr, 1.0, 3000, 0.3))  # in the "high_mid" band

    result = analysis.compare(str(low), str(high))

    assert result["bands"]["bass"]["relative_delta_db"] < -_NOTABLE
    assert result["bands"]["high_mid"]["relative_delta_db"] > _NOTABLE
    assert any("high-mid" in line for line in result["summary"])


# ── Regressions from the 2026-07-26 live field test ──────────────────────────


def test_key_change_is_not_claimed_on_low_confidence_estimates():
    """F1: a pure gain change was reported as 'F# minor -> G minor'.

    Krumhansl-Schmuckler always returns *a* key, so on percussive material the
    estimate flips between neighbouring keys run to run. Field confidences were
    0.567-0.605.
    """
    a = _basic(-12.0, key_name="F# minor", key_confidence=0.567)
    b = _basic(-9.0, key_name="G minor", key_confidence=0.605)

    result = analysis.compare_analyses(a, b)

    assert result["tonal"]["key_reliable"] is False
    assert not any("Key differs" in line for line in result["summary"])
    # The estimates are still reported, with the confidence that discredits them.
    assert result["tonal"]["a_key"] == "F# minor"
    assert result["tonal"]["a_key_confidence"] == 0.567


def test_key_change_is_still_reported_when_both_estimates_are_confident():
    a = _basic(-12.0, key_name="A minor", key_confidence=0.88)
    b = _basic(-12.0, key_name="C major", key_confidence=0.91)

    result = analysis.compare_analyses(a, b)

    assert result["tonal"]["key_reliable"] is True
    line = next(line for line in result["summary"] if "Key differs" in line)
    assert "0.88" in line and "0.91" in line  # confidence is shown, not hidden


def test_missing_confidence_is_treated_as_unreliable():
    """Basic-tier analyses have no key_confidence; don't guess."""
    a = _basic(-12.0, key_name="A minor")
    b = _basic(-12.0, key_name="C major")

    result = analysis.compare_analyses(a, b)

    assert result["tonal"]["key_reliable"] is False
    assert not any("Key differs" in line for line in result["summary"])


def test_filter_sweep_is_reported_even_when_every_band_is_quiet():
    """F2: a cleared filter envelope gave 'No notable differences'.

    The six bands all sat under 1 dB while the centroid moved 3537 -> 3326 Hz
    and rolloff 7412 -> 6873 — the summary was built without ever reading its
    own spectral block.
    """
    bands = {name: {"dbfs": -20.0, "fraction": 0.16} for name in analysis._BAND_LABELS}
    a = _basic(-12.0, bands=bands, spectral_centroid_hz=3537.4)
    b = _basic(-12.0, bands=bands, spectral_centroid_hz=3325.7)

    result = analysis.compare_analyses(a, b)

    line = next(line for line in result["summary"] if "centroid" in line)
    assert "darker" in line
    assert "3537" in line and "3326" in line


def test_gain_change_alone_does_not_report_a_brightness_shift():
    """The other side of F2: 2.8 Hz of centroid drift must stay quiet."""
    a = _basic(-12.0, spectral_centroid_hz=3537.4)
    b = _basic(-9.0, spectral_centroid_hz=3540.2)

    result = analysis.compare_analyses(a, b)

    assert not any("centroid" in line for line in result["summary"])


def test_non_wav_file_gets_a_message_that_names_the_format(tmp_path):
    """F6: `.aif` reported "file does not start with RIFF id", which reads as
    corruption. Live's Core Library is full of .aif and get_clip_file_path hands
    those paths straight back."""
    aif = tmp_path / "loop.aif"
    aif.write_bytes(b"FORM\x00\x00\x00\x12AIFF" + b"\x00" * 16)

    result = analysis.analyze_basic(str(aif))

    assert "Only WAV is supported" in result["error"]
    assert ".aif" in result["error"]


def test_corrupt_wav_still_reports_the_underlying_problem(tmp_path):
    broken = tmp_path / "broken.wav"
    broken.write_bytes(b"not a wav at all")

    result = analysis.analyze_basic(str(broken))

    assert "Not a readable WAV" in result["error"]


# ── Section-window analysis (added 2026-07-27 for structural comparison) ─────


def _two_halves(path, fr=22050):
    """2 s of 200 Hz then 2 s of 3000 Hz — halves are trivially distinguishable."""
    frames = [math.sin(2 * math.pi * 200 * i / fr) * 0.4 for i in range(fr * 2)]
    frames += [math.sin(2 * math.pi * 3000 * i / fr) * 0.4 for i in range(fr * 2)]
    _write_wav(path, fr, [int(v * 32767) for v in frames])


@pytest.mark.skipif(not RICH_AVAILABLE, reason="requires the 'audio' extra")
def test_offset_isolates_a_section(tmp_path):
    """Without an offset every measurement had to start at the top of the file,
    so a specific passage (a breakdown, a chorus) could not be measured."""
    path = tmp_path / "two.wav"
    _two_halves(path)

    first = analysis.analyze(str(path), max_seconds=2.0)
    second = analysis.analyze(str(path), offset_seconds=2.0, max_seconds=2.0)

    assert first["spectral_centroid_hz"] < 800
    assert second["spectral_centroid_hz"] > 2000
    assert second["offset_s"] == 2.0
    assert first["duration_s"] == pytest.approx(2.0, abs=0.05)


def test_offset_shortens_the_measured_window(tmp_path):
    """Basic tier honours the offset too, not just the rich tier."""
    path = tmp_path / "two.wav"
    _two_halves(path)

    whole = analysis.analyze_basic(str(path))
    tail = analysis.analyze_basic(str(path), offset_seconds=3.0)

    assert whole["duration_s"] == pytest.approx(4.0, abs=0.05)
    assert tail["duration_s"] == pytest.approx(1.0, abs=0.05)


@pytest.mark.skipif(not RICH_AVAILABLE, reason="requires the 'audio' extra")
def test_compare_can_align_two_different_passages(tmp_path):
    """The point: line up your bar 20 against a reference's bar 20 without
    slicing either file first."""
    path = tmp_path / "two.wav"
    _two_halves(path)

    result = analysis.compare(str(path), str(path), offset_a=0.0, offset_b=2.0, max_seconds=2.0)

    assert result["bands"]["high_mid"]["relative_delta_db"] > 20
    assert result["bands"]["bass"]["relative_delta_db"] < -20


def test_both_clipped_is_flagged():
    """Comparing two clipped renders measures distortion; say so."""
    result = analysis.compare_analyses(
        _basic(-6.0, peak_dbfs=0.0, clipped=True), _basic(-5.0, peak_dbfs=0.0, clipped=True)
    )
    assert any("Both" in f and "CLIP" in f for f in result["flags"])
