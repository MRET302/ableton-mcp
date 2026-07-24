# Feature Requests — Batch 1

**Author:** Claude (agent), from a hands-on Ableton session driving this MCP
**Goal:** turn ableton-mcp into a true production companion — an agent that can
**propose → apply → render → measure → correct** on its own, the way a human
producer works by ear. Today the loop is open: the agent writes MIDI/params but
has no way to *hear or measure* the result.

> Note: some of these may already be implemented in the repo but not yet live in
> the installed Remote Script (see §0). Dedupe against current `main` before filing.

---

## 0. Meta: version drift & capability discovery (P0, cheap, do first)

**Observed:** the running Ableton Remote Script returned `"Unknown command"` for
`delete_clip`, `delete_device`, `remove_clip_notes`, `duplicate_clip`,
`get_simpler_info`, `set_simpler_playback_mode` — even though several of these
exist in the repo. The installed Remote Script was **older than the MCP server's
tool list**, so the agent burned turns calling dead commands and building
scratch-slot workarounds.

Requests:
- **`get_capabilities()`** — return the list of command names the *installed*
  Remote Script actually handles, plus a schema/semver. The MCP server should
  expose this so the agent can feature-detect instead of trial-and-error.
- **Version handshake on connect** — MCP server logs/returns a warning when its
  expected command set diverges from the Remote Script's reported set.
- **Install/reload hint** — a `justfile` target or doc note that reinstalling the
  Remote Script is required after updates (this single gap caused most of the
  session's friction).

---

## 1. Output observability — THE flagship gap (P0)

The agent currently has **zero ground truth on the audio**. Every "preview" it
played this session was re-synthesized offline in numpy (pitch-shifting the raw
slice) — a *simulation* of what Simpler should do, not Ableton's real signal.
It cannot tell if a track clips, is masked, is silent, or is in the wrong octave.

| Command | Description | Feasibility |
|---|---|---|
| **`render_to_wav(scope, path, start, length, tail, sr)`** | Bounce master / a track / a single clip / a bar-range to a WAV on disk the agent can then FFT & measure. `scope` ∈ {master, track:i, clip:i/j, selection}. | No direct "Export Audio" in the Live API, but implementable via **automated resampling** (create audio track → input = "Resampling" → arm → record N bars → read `Clip.file_path`) or **`Track.freeze()`** then read the frozen file path. |
| **`get_meters()`** | Per-track + master `output_meter_left/right/level` (peak & RMS) sampled over a short window. Cheap loudness/balance/clip check without a full render. | Directly in LOM. |
| **`get_transport_state()`** | Song position in beats/bars, per-clip `playing_position`, loop + record state, quantization. Lets the agent sync edits to musical time. | Mostly in LOM. |
| **`analyze_audio(path)`** *(client-side helper)* | Peak/RMS/LUFS, true-peak, spectral centroid, detected fundamental, silence regions, transient onsets. | Falls out of render-to-WAV + agent DSP. Could live in the MCP server as a convenience so every client gets it. |

**If only one feature ships, ship `render_to_wav`.** It unlocks all the audio
analysis the agent already knows how to do (this session it hand-rolled RMS/dB
envelopes, transient detection, fades and normalization in a throwaway venv).

---

## 2. Sample & Simpler/Sampler control (P0/P1)

**Observed:** the agent had to trim the factory sample **by hand** (decode Ogg,
detect the loudest transient, cut a 450 ms slice, fade, peak-normalize, write a
new WAV) purely because it couldn't set Simpler's start marker. Simpler in
Classic mode plays from *sample start*, and the source began with ~1.5 s of
near-silence, so short notes were inaudible. One property write would have
replaced ~40 lines of offline DSP.

| Command | Why |
|---|---|
| **`set_simpler_sample_range(track, device, start, end)`** (samples or beats) | Point playback at the good part of a sample — the single biggest manual workaround this session. |
| **`set_simpler_playback_mode(mode)`** — Classic / One-Shot / Slice | Was called, returned "Unknown command". |
| **`set_simpler_controls(...)`** — gain, transpose, root note, loop on/off/mode, warp on/off + warp mode, amp ADSR, filter, LFO | Shape decay/tone from the agent instead of pre-baking it into the WAV. |
| **`get_simpler_info(track, device)`** — sample path, length, markers, mode, slices | Read-back so the agent can reason about the instrument it just made. |
| **`load_sample_into_simpler(track, path)`** | Skip the User-Library → browser-URI round-trip (see §5). |
| **Audio-clip controls** — warp markers, clip gain, clip pitch/detune, reverse | Real audio-clip production, not just MIDI. |

---

## 3. Device, parameter & automation (P1)

| Command | Why |
|---|---|
| **Automation read/write** — `set_clip_envelope(param, breakpoints)`, arrangement automation, `get_automation(param)` | No movement today: no filter sweeps, volume rides, sidechain shaping, or evolving textures. This is what makes a track feel alive. |
| **Reliable device lifecycle** — add at index / delete / move / group / ungroup racks | `delete_device` failed live, so a bad instrument load can't be undone by the agent. |
| **`get_device_parameters` with metadata** — min/max, unit, quantized values, is_enabled | Safe, unit-aware parameter setting; enumerate rack macros and map/set them. |
| **Return/send FX depth** — load FX onto return tracks, read/set sends | Reverb/delay buses driven by the agent. |

---

## 4. Music theory & note intelligence (P1/P2)

**Observed:** the agent *guessed* A-minor and hand-authored every note list; it
can only append notes, never fix or delete one.

| Command | Why |
|---|---|
| **Clip Scale read/set** (Live 12 `scale_name` / `root_note` / `scale_mode`) + **snap-notes-to-scale** | Read the project's key and quantize generated pitches to it instead of guessing. (Repo appears to expose scale props on the song — extend to clips + a snap helper.) |
| **Selective note editing** — delete/replace/transpose a *subset* of notes, not just `add` and `remove-all` | Fix a wrong note without rebuilding the clip; this session was stuck add-only. |
| **Expressive per-note data** — velocity ranges, probability, MPE pitch/pressure (Live 11+) | Humanized, generative parts. |
| **Groove / swing / humanize** — apply groove pool, swing amount, timing/velocity randomization | Feel, not just grid-perfect stabs. |
| **Detected tempo & key of a sample** | Auto-match imported samples to the set. |

*(Chord/voicing/progression generation the agent can compute itself — low
priority for the MCP.)*

---

## 5. Browser & asset management (P0 plumbing)

**Observed:** `get_browser_items_at_path("samples")` returned **~600 KB / 25,000
lines**, exceeding the tool-output token limit — twice. The agent had to grep a
spilled temp file to recover a single sample URI.

| Command | Why |
|---|---|
| **`search_browser(query, category, limit)`** | Return only matching items + URIs. Kills the giant dumps. |
| **Pagination / depth-limit** on `get_browser_items_at_path` | Bounded, navigable responses. |
| **Filter by tag / BPM / key / file type** | Find the right loop or one-shot quickly. |
| **`load_sample_from_path`** (see §2) | Load an arbitrary on-disk file without staging it into the User Library first. |

---

## 6. Reliability & ergonomics (P1)

- **Selection/focus get+set** — know/set the selected track/device/clip.
- **Batched-undo transactions** — group a multi-step edit into one undo step.
- **Clear error semantics** — some responses were empty/misleading (e.g. a
  device load reported `"Devices on track: "` with no list).
- **Idempotent creates** — creating over an occupied slot should be explicit
  about overwrite vs. error.

---

## Prioritized roadmap

**Phase 1 — Close the loop (highest leverage)**
1. `render_to_wav` (resampling/freeze)
2. `get_meters` (tracks + master)
3. `get_capabilities` + version handshake
4. `search_browser` with filtering/pagination

**Phase 2 — Sound-design hands**
5. Full Simpler/Sampler control (sample range, mode, warp, envelope, filter; load-by-path)
6. Reliable device add/delete/move; verify clip ops (`delete_clip`, `remove_clip_notes`, `duplicate_clip`) are live
7. Audio-clip warp/gain/pitch/reverse

**Phase 3 — Musicality & motion**
8. Automation read/write (clip + arrangement)
9. Clip Scale read/set + snap-to-scale; selective/expressive note editing
10. Groove/swing/humanize; detected tempo & key

**North star:** the agent closes its own feedback loop —
*propose → apply → render → measure → correct* — instead of stopping at
"propose → apply" and flying blind, as it did this session.

---

## Appendix — concrete pain points from the session that motivated this list

- Played only **simulated** previews (numpy pitch-shift of the raw slice); never
  measured Ableton's real output. → §1
- **Hand-trimmed** the factory sample (transient detect + fade + normalize in a
  throwaway venv) because Simpler start markers weren't settable. → §2
- **Add-only clip editing**: `delete_clip` / `remove_clip_notes` /
  `duplicate_clip` returned "Unknown command", so the sparse intro was stranded
  in slot 0 and scratch clips couldn't be cleaned up. → §0, §4
- **600 KB browser dumps** grepped from a spilled temp file to find one URI. → §5
- **Guessed the key** (A-minor) with no way to read/set the project scale. → §4
