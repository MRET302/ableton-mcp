"""Tests for the measurement modules ported from upstream's ``MCP_Server/ears``.

Known-answer tests (BS.1770 coefficients, 997 Hz sine loudness, true peak,
pink/white tilt, synthetic swing) are ported from upstream ``tests/test_ears.py``
and pointed at our modules; the rest check how the ported pieces surface in
our :func:`MCP_Server.audio.analysis.analyze` result. Every signal is
synthesised here; no audio files are committed.
"""

import json

import pytest

np = pytest.importorskip("numpy")
sf = pytest.importorskip("soundfile")
signal = pytest.importorskip("scipy.signal")

from MCP_Server.audio import RICH_AVAILABLE, analysis
from MCP_Server.audio import groove as gv
from MCP_Server.audio import loudness as ld
from MCP_Server.audio import spectrum as sp
from MCP_Server.audio import stereo as st
from MCP_Server.audio import tonal as tn
from MCP_Server.audio.loading import load_audio

SR = 48000

requires_rich = pytest.mark.skipif(not RICH_AVAILABLE, reason="needs the 'audio' extra")


# ------------------------------------------------------------------ helpers


def sine(freq, dur, sr=SR, amp=1.0, phase=0.0):
    t = np.arange(round(dur * sr)) / sr
    return amp * np.sin(2 * np.pi * freq * t + phase)


def pink_noise(n, seed=0, peak=0.5):
    rng = np.random.default_rng(seed)
    spec = np.fft.rfft(rng.normal(size=n))
    k = np.arange(spec.size, dtype=float)
    k[0] = 1.0
    y = np.fft.irfft(spec / np.sqrt(k), n)
    return y / np.max(np.abs(y)) * peak


def hat_clicks(swing=50.0, bpm=120.0, bars=16, sr=SR, seed=3):
    """Short high-passed noise clicks on every 16th; off-16ths delayed for ``swing`` %."""
    rng = np.random.default_rng(seed)
    s16 = 60.0 / bpm / 4.0
    y = np.zeros(int((bars * 16 * s16 + 1.0) * sr))
    sos = signal.butter(4, 6000, btype="high", fs=sr, output="sos")
    length = int(0.004 * sr)
    env = np.exp(-np.arange(length) / (0.001 * sr))
    for k in range(bars * 16):
        t = k * s16 + ((swing - 50.0) / 100.0 * 2.0 * s16 if k % 2 else 0.0)
        i = round(t * sr)
        y[i : i + length] += 0.5 * signal.sosfilt(sos, rng.normal(size=length) * env)
    return y


def kick_track(bpm=120.0, bars=16, sr=SR):
    """60 Hz decaying sine bursts on every beat."""
    beat = 60.0 / bpm
    y = np.zeros(int((bars * 4 * beat + 1.0) * sr))
    tt = np.arange(int(0.3 * sr)) / sr
    kick = 0.8 * np.sin(2 * np.pi * 60 * tt) * np.exp(-tt / 0.08)
    for b in range(bars * 4):
        i = round(b * beat * sr)
        y[i : i + kick.size] += kick
    return y


def tones(midis, dur, amp=0.1, sr=SR):
    return sum(sine(440.0 * 2 ** ((m - 69) / 12), dur, sr, amp) for m in midis)


def write(tmp_path, name, x, sr=SR, subtype="FLOAT"):
    path = tmp_path / name
    sf.write(str(path), x, sr, subtype=subtype)
    return str(path)


def assert_plain_json(obj, path="result"):
    """Only dict/list/str/int/float/bool/None: no numpy scalar types anywhere."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            assert isinstance(k, str), f"{path}: non-str key {k!r}"
            assert_plain_json(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            assert_plain_json(v, f"{path}[{i}]")
    else:
        assert obj is None or type(obj) in (str, int, float, bool), f"{path}: {type(obj).__name__}"


# ------------------------------------------------------------------ loading


@pytest.mark.parametrize(
    ("ext", "subtype"),
    [("wav", "PCM_16"), ("wav", "PCM_24"), ("wav", "FLOAT"), ("aiff", "PCM_16"), ("aif", "PCM_24")],
)
def test_load_audio_formats(tmp_path, ext, subtype):
    x = np.c_[sine(440, 1.0, amp=0.5), sine(660, 1.0, amp=0.25)]
    path = tmp_path / f"t.{ext}"
    sf.write(str(path), x, SR, subtype=subtype, format="AIFF" if ext.startswith("aif") else None)
    y, sr = load_audio(path)
    assert sr == SR and y.dtype == np.float64 and y.shape == x.shape
    assert np.max(np.abs(y - x)) < 1e-3

    part, _ = load_audio(path, start_s=0.25, end_s=0.75)
    assert part.shape == (SR // 2, 2)
    assert np.allclose(part, y[SR // 4 : 3 * SR // 4])


def test_load_audio_mono_and_errors(tmp_path):
    path = tmp_path / "mono.wav"
    sf.write(str(path), sine(440, 0.5, amp=0.5), SR)
    y, _ = load_audio(path)
    assert y.shape == (SR // 2, 1)

    with pytest.raises(ValueError, match="not found"):
        load_audio(tmp_path / "missing.wav")
    empty = tmp_path / "empty.wav"
    empty.write_bytes(b"")
    with pytest.raises(ValueError, match="empty"):
        load_audio(empty)
    zero = tmp_path / "zero.wav"
    sf.write(str(zero), np.zeros((0, 2)), SR)
    with pytest.raises(ValueError):
        load_audio(zero)
    with pytest.raises(ValueError):
        load_audio(path, start_s=5.0)
    with pytest.raises(ValueError, match="nonnegative"):
        load_audio(path, start_s=-1.0)


def test_load_audio_refuses_unsupported_rates():
    from MCP_Server.audio.loading import check_bounds

    with pytest.raises(ValueError, match="sample rate"):
        check_bounds(100, 2, 4000)
    with pytest.raises(ValueError, match="limit"):
        check_bounds(SR * 3600, 2, SR)


@requires_rich
def test_aiff_is_analyzed_by_both_tiers(tmp_path):
    """Live's Core Library is mostly .aif; the stdlib basic tier cannot open it."""
    x = np.c_[sine(440, 2.0, amp=0.5), sine(440, 2.0, amp=0.5)]
    path = tmp_path / "loop.aif"
    sf.write(str(path), x, SR, subtype="PCM_24", format="AIFF")

    res = analysis.analyze(str(path))

    assert "error" not in res
    assert res["channels"] == 2 and res["sample_rate"] == SR and res["bit_depth"] == 24
    assert res["duration_s"] == pytest.approx(2.0)
    assert res["peak_dbfs"] == pytest.approx(-6.02, abs=0.01)
    assert res["rich_available"] is True and "rich_error" not in res
    assert res["lufs_integrated"] is not None


def test_float_wav_basic_tier_falls_back_to_soundfile(tmp_path):
    path = write(tmp_path, "float.wav", sine(1000, 1.0, amp=0.25))
    assert "error" in analysis.analyze_basic(path)  # stdlib wave: unknown format 3

    res = analysis.analyze(path, rich=False, offset_seconds=0.5)

    assert res["bit_depth"] == 32
    assert res["duration_s"] == pytest.approx(0.5)
    assert res["peak_dbfs"] == pytest.approx(-12.04, abs=0.01)
    assert res["leading_silence_s"] == pytest.approx(0.0, abs=1e-3)


# ------------------------------------------------------------------ loudness


def test_k_weighting_matches_bs1770_48k_coefficients():
    sos = ld.k_weighting_sos(48000)
    assert np.allclose(
        sos[0, :3], [1.53512485958697, -2.69169618940638, 1.19839281085285], atol=1e-8
    )
    assert np.allclose(sos[0, 4:], [-1.69065929318241, 0.73248077421585], atol=1e-8)
    assert np.allclose(sos[1, :3], [1.0, -2.0, 1.0])
    assert np.allclose(sos[1, 4:], [-1.99004745483398, 0.99007225036621], atol=1e-8)


@pytest.mark.parametrize("sr", [44100, 48000, 96000])
def test_997hz_sine_loudness(sr):
    s = sine(997, 10.0, sr)
    assert ld.integrated_loudness(np.c_[s, s], sr) == pytest.approx(0.0, abs=0.1)
    assert ld.integrated_loudness(np.c_[s, np.zeros_like(s)], sr) == pytest.approx(-3.01, abs=0.1)


@pytest.mark.parametrize("sr", [44100, 48000])
def test_integrated_loudness_matches_pyloudnorm(sr):
    pyln = pytest.importorskip("pyloudnorm")
    rng = np.random.default_rng(sr)
    for i, level in enumerate((0.02, 0.1, 0.3)):
        x = rng.normal(0, level, (sr * 6 + 777 * i, 2))
        if i == 2:  # add a quiet tail so the relative gate actually removes blocks
            x[-2 * sr :] *= 0.01
        ours = ld.integrated_loudness(x, sr)
        ref = pyln.Meter(sr).integrated_loudness(x)
        assert ours == pytest.approx(ref, abs=0.1)


def test_gating_and_loudness_range():
    # 10 s at -20 dBFS then 10 s 12 dB quieter: LRA should be close to 12 LU.
    rng = np.random.default_rng(5)
    loud = rng.normal(0, 0.1, (10 * SR, 2))
    quiet = loud * 10 ** (-12 / 20)
    rep = ld.measure(np.vstack([loud, quiet]), SR)
    assert rep["loudness_range_lu"] == pytest.approx(12.0, abs=1.0)
    assert rep["short_term_max_lufs"] >= rep["integrated_lufs"]
    # Silence is gated out entirely.
    silent = ld.measure(np.zeros((SR * 4, 2)), SR)
    assert silent["integrated_lufs"] is None and silent["loudness_range_lu"] is None


def test_true_peak_intersample():
    n = np.arange(SR)
    x = np.sin(np.pi / 2 * n + np.pi / 4)  # fs/4, 45 deg: samples sit at +/-0.707
    rep = ld.measure(x[:, None], SR)
    assert rep["sample_peak_dbfs"] == pytest.approx(-3.01, abs=0.05)
    assert rep["true_peak_dbtp"] - rep["sample_peak_dbfs"] == pytest.approx(3.0, abs=0.5)


def test_level_figures_for_sine():
    rep = ld.measure(sine(1000, 2.0, amp=0.5)[:, None], SR)
    assert rep["sample_peak_dbfs"] == pytest.approx(-6.02, abs=0.01)
    assert rep["rms_dbfs"] == pytest.approx(-9.03, abs=0.01)
    assert rep["crest_db"] == pytest.approx(3.01, abs=0.02)


@requires_rich
def test_analyze_reports_bs1770_loudness(tmp_path):
    s = sine(997, 4.0, amp=0.5)
    res = analysis.analyze(write(tmp_path, "tone.wav", np.c_[s, s]))
    # Full-scale 997 Hz stereo sine is 0 LUFS; half amplitude is -6.02.
    assert res["lufs_available"] is True
    assert res["lufs_integrated"] == pytest.approx(-6.02, abs=0.1)
    assert res["lufs_short_term_max"] == pytest.approx(-6.02, abs=0.1)
    assert res["loudness_range_lu"] == pytest.approx(0.0, abs=0.1)
    assert res["true_peak_dbtp"] == pytest.approx(-6.02, abs=0.1)


# ------------------------------------------------------------------ stereo


def test_stereo_identical_and_inverted():
    x = pink_noise(4 * SR, 9)
    same = st.analyze_stereo(np.c_[x, x], SR)
    assert same["stereo_width_db"] < -60
    assert same["stereo_bands"]["low"]["correlation"] == pytest.approx(1.0, abs=1e-3)
    assert same["low_end_mono_compatible"] is True

    inv = st.analyze_stereo(np.c_[x, -x], SR)
    assert inv["stereo_width_db"] > 60
    assert inv["stereo_bands"]["low"]["correlation"] == pytest.approx(-1.0, abs=1e-3)
    assert inv["low_end_mono_compatible"] is False


def test_stereo_band_widths():
    # Mono low end, decorrelated top end.
    rng = np.random.default_rng(4)
    low = signal.sosfilt(signal.butter(4, 100, fs=SR, output="sos"), rng.normal(size=4 * SR))
    hp = signal.butter(4, 6000, "high", fs=SR, output="sos")
    hl, hr = (signal.sosfilt(hp, rng.normal(size=4 * SR)) for _ in range(2))
    bands = st.analyze_stereo(np.c_[low + hl, low + hr], SR)["stereo_bands"]
    assert bands["low"]["correlation"] > 0.95
    assert bands["high"]["width_db"] == pytest.approx(0.0, abs=1.0)
    assert bands["low"]["width_db"] < -20


@requires_rich
def test_phasey_low_end_is_reported_and_mono_has_no_bands(tmp_path):
    x = pink_noise(4 * SR, 9)
    res = analysis.analyze(write(tmp_path, "inv.wav", np.c_[x, -x]))
    assert res["low_end_mono_compatible"] is False
    assert any("phase" in w for w in res["warnings"])

    mono = analysis.analyze(write(tmp_path, "mono.wav", x))
    assert "stereo_bands" not in mono
    assert mono["effectively_mono"] is True


# ------------------------------------------------------------------ spectrum


def test_tilt_sign_convention():
    # PSD slope: pink = -3 dB/oct, white = 0 dB/oct (negative = darker).
    pink = sp.analyze_spectrum(pink_noise(20 * SR, 11), SR)
    white = sp.analyze_spectrum(np.random.default_rng(12).normal(0, 0.1, 20 * SR), SR)
    assert pink["tilt_db_per_oct"] == pytest.approx(-3.0, abs=1.0)
    assert white["tilt_db_per_oct"] == pytest.approx(0.0, abs=0.5)
    # Pink has equal energy per octave, so the octave band values are flat.
    assert len(pink["octave_bands"]) == 10
    octs = [o["db"] for o in list(pink["octave_bands"].values())[1:9]]
    assert max(octs) - min(octs) < 1.0


def test_silence_has_no_tilt():
    res = sp.analyze_spectrum(np.zeros(2 * SR), SR)
    assert res["tilt_db_per_oct"] is None
    assert all(o["db"] is None for o in res["octave_bands"].values())


# ------------------------------------------------------------------ groove


@pytest.mark.parametrize("swing", [58.0, 50.0])
def test_swing_in_high_band(swing):
    hb = gv.analyze_groove(hat_clicks(swing), SR, 120.0)["high_band"]
    assert hb["onsets"] == pytest.approx(256, abs=4)
    assert hb["swing_percent"] == pytest.approx(swing, abs=2.0)
    assert abs(hb["on16_mean_ms"]) < 3.0
    assert hb["timing_spread_ms"] < 3.0


def test_swing_with_beat_offset():
    y = np.concatenate([np.zeros(int(0.3 * SR)), hat_clicks(62.0, bars=8)])
    hb = gv.analyze_groove(y, SR, 120.0, beat_offset_s=0.3)["high_band"]
    assert hb["swing_percent"] == pytest.approx(62.0, abs=2.0)


def test_swing_is_immune_to_render_latency():
    # Whole render 12 ms late (latency, or a downbeat guessed slightly early).
    y = np.concatenate([np.zeros(int(0.012 * SR)), hat_clicks(58.0, bars=8)])
    hb = gv.analyze_groove(y, SR, 120.0)["high_band"]
    assert hb["on16_mean_ms"] == pytest.approx(12.0, abs=1.5)  # latency is visible...
    assert hb["swing_percent"] == pytest.approx(58.0, abs=2.0)  # ...but swing ignores it
    assert hb["swing_percent_raw_grid"] == pytest.approx(58.0 + 12.0 / 250.0 * 100.0, abs=2.0)


def test_too_few_off_sixteenths_give_no_swing():
    # Live run, 2026-11-29: straight hats with one stray off-16th reported 26.7 % swing.
    s16 = 60.0 / 120.0 / 4.0
    times = np.array([k * 2 * s16 for k in range(16)] + [5 * s16 - 0.03])
    stats = gv.grid_stats(times, 120.0, 0.0)
    assert stats["off16_count"] == 1
    assert stats["swing_percent"] is None
    assert stats["swing_percent_raw_grid"] is None
    assert stats["timing_spread_ms"] is not None  # the rest is still measured


def test_kick_grid_offset():
    g = gv.analyze_groove(kick_track(), SR, 120.0)
    assert g["low_band"]["onsets"] == pytest.approx(64, abs=2)
    assert abs(g["kick_grid_offset_ms"]) < 5.0


# ------------------------------------------------------------------ tonal


def test_c_major_triad_key():
    # C-E-G across octaves (root doubled in the bass, as voiced in practice).
    tonal = tn.analyze_tonal(tones([36, 48, 52, 55, 60, 64, 67, 72, 76, 79], 8.0), SR)
    assert len(tonal["key_candidates"]) == 3
    top = tonal["key_candidates"][0]
    assert (top["key"], top["mode"]) == ("C", "major")
    assert "chords_per_bar" not in tonal  # needs bpm


def test_a_minor_key():
    # A-C-E-G with A as the bass root.
    top = tn.analyze_tonal(tones([45, 57, 60, 64, 67, 69, 72, 76, 79], 8.0), SR)
    assert (top["key_candidates"][0]["key"], top["key_candidates"][0]["mode"]) == ("A", "minor")


def test_chord_vocabulary():
    progression = [
        [48, 60, 64, 67, 71],
        [45, 57, 60, 64, 67],
        [43, 55, 59, 62, 65],
        [50, 62, 65, 69],
        [48, 60, 65, 67],
        [47, 59, 62, 65],
    ]
    y = np.concatenate([tones(p, 2.0) for p in progression])
    chords = tn.analyze_tonal(y, SR, bpm=120)["chords_per_bar"]
    assert [c["chord"] for c in chords] == ["Cmaj7", "Am7", "G7", "Dm", "Csus4", "Bdim"]


def test_best_chord_template_direct():
    chroma = np.zeros(12)
    chroma[[9, 0, 4]] = 1.0  # A C E
    assert tn.best_chord(chroma)[0] == "Am"
    assert tn.best_chord(np.zeros(12)) == (None, 0.0)


# ------------------------------------------------------------------ analyze() integration


@requires_rich
def test_bpm_adds_groove_and_chords_and_result_is_plain_json(tmp_path):
    hats = hat_clicks(56.0, bars=4)
    y = hats + tones([45, 57, 60, 64], hats.size / SR)
    res = analysis.analyze(write(tmp_path, "groove.wav", np.c_[y, 0.9 * y]), bpm=120)

    json.dumps(res, allow_nan=False)
    assert_plain_json(res)
    assert res["groove"]["bpm"] == 120.0
    assert res["groove"]["high_band"]["swing_percent"] == pytest.approx(56.0, abs=2.0)
    assert res["chords_per_bar"][0]["chord"] == "Am"
    assert len(res["key_candidates"]) == 3
    # Our original fields are all still there.
    for key in ("key_name", "key_confidence", "bands", "band_energy", "stereo_width"):
        assert key in res


@requires_rich
def test_without_bpm_there_is_no_grid_section(tmp_path):
    res = analysis.analyze(write(tmp_path, "k.wav", kick_track(bars=2)))
    assert "groove" not in res and "chords_per_bar" not in res


@pytest.mark.parametrize("bpm", [0, 10, 1000, float("nan"), True])
def test_invalid_bpm_is_refused(tmp_path, bpm):
    path = write(tmp_path, "s.wav", sine(440, 0.5), subtype="PCM_16")
    with pytest.raises(ValueError, match="bpm"):
        analysis.analyze(path, bpm=bpm)


@requires_rich
def test_true_peak_and_crest_warnings(tmp_path):
    hot = analysis.analyze(write(tmp_path, "hot.wav", np.c_[sine(997, 3.0), sine(997, 3.0)]))
    assert any("true peak" in w.lower() for w in hot["warnings"])
    assert any("heavily limited" in w.lower() for w in hot["warnings"])

    rng = np.random.default_rng(1)
    noise = rng.normal(0, 0.05, 3 * SR)
    clean = np.c_[noise, noise]
    assert analysis.analyze(write(tmp_path, "clean.wav", clean))["warnings"] == []


def test_dc_offset_is_warned_about_and_kept_out_of_the_sub_band(tmp_path):
    tone = sine(440, 3.0, amp=0.3)
    plain = analysis.analyze(write(tmp_path, "plain.wav", np.c_[tone, tone]))
    offset = analysis.analyze(write(tmp_path, "dc.wav", np.c_[tone + 0.02, tone + 0.02]))
    assert any("DC offset" in w for w in offset["warnings"])
    assert not any("DC offset" in w for w in plain["warnings"])
    if RICH_AVAILABLE:
        # The offset adds no sub energy.
        assert offset["bands"]["sub"]["fraction"] == pytest.approx(
            plain["bands"]["sub"]["fraction"], abs=1e-3
        )


# ------------------------------------------------------------------ compare


def test_compare_reports_tilt_delta_and_summary():
    a = {"rms_dbfs": -20.0, "tilt_db_per_oct": -3.0}
    b = {"rms_dbfs": -20.0, "tilt_db_per_oct": -4.5}
    out = analysis.compare_analyses(a, b)
    assert out["spectral"]["tilt_db_per_oct"]["delta"] == -1.5
    assert any("1.5 dB/oct darker" in line for line in out["summary"])

    small = analysis.compare_analyses(a, {"rms_dbfs": -20.0, "tilt_db_per_oct": -3.2})
    assert not any("dB/oct" in line for line in small["summary"])


def test_compare_reports_new_loudness_and_stereo_band_fields():
    a = {
        "rms_dbfs": -20.0,
        "true_peak_dbtp": -3.0,
        "loudness_range_lu": 6.0,
        "stereo_bands": {"low": {"width_db": -40.0}, "mid": {"width_db": -12.0}, "high": None},
        "low_end_mono_compatible": True,
    }
    b = {
        "rms_dbfs": -20.0,
        "true_peak_dbtp": 0.5,
        "loudness_range_lu": 4.0,
        "stereo_bands": {"low": {"width_db": -10.0}, "mid": {"width_db": -12.0}, "high": None},
        "low_end_mono_compatible": False,
    }
    out = analysis.compare_analyses(a, b)
    assert out["level"]["true_peak_dbtp"]["delta"] == 3.5
    assert out["level"]["loudness_range_lu"]["delta"] == -2.0
    assert out["stereo"]["low_width_db"]["delta"] == 30.0
    assert "high_width_db" not in out["stereo"]
    assert any("mono-compatible" in f for f in out["flags"])
