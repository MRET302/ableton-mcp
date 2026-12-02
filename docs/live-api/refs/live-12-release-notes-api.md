# Live 12.x API-relevant release notes

Source: Ableton Live 12 release notes, https://www.ableton.com/en/release-notes/live-12/ (fetched 2026-11-30; the newest entry is 12.4.16, dated October 30, 2026).
Your target is **12.4.7** (October 22, 2026). Anything listed under 12.4.15 or later is **newer than your Live**.

Most of these notes say "Max for Live API" or "LOM". The Python `Live` module exposes the same objects, so they generally apply to Remote Scripts too. The two columns on the right show whether each member appears in the other reference files:
- `LOM 12.4.5` means lom.json (the Cycling '74 docs, which say they cover Live 12.4.5).
- `stubs 12.3.6` means docstring_dump.json (runtime introspection of Live 12.3.6).

## Added LOM/API members, by version

| Live | Change (as worded in the release notes) | LOM 12.4.5 | stubs 12.3.6 |
|---|---|---|---|
| 12.0.5 | New get/set/observe `Song.scale_mode` property | yes | yes |
| 12.0.5 | `Track.back_to_arranger` (gso), the single-track version of `Song.back_to_arranger` | yes | yes |
| 12.0.5 | New `LooperDevice` properties: record, overdub, play, stop, clear, undo, half_speed/double_speed, half_length/double_length, record_length_index/record_length_list, overdub_after_record, loop_length, tempo | see lom.json LooperDevice | see dump |
| 12.0.5 | "Updated LOM documentation to the state of Live 12.0.x." | | |
| 12.0.5 | Faster API calls that take large dictionaries (e.g. `apply_note_modifications`) | | |
| 12.1 | `LooperDevice.export_to_clip_slot(clip_slot_id)` exports Looper content to an empty clip slot | yes | yes |
| 12.1 | Tuning System properties exposed at `live_set tuning_system` (TuningSystem class) | yes | yes |
| 12.1 | live.path now resolves GroovePool.grooves, MaxDevice.audio_outputs/audio_inputs/midi_outputs/midi_inputs and Track.arrangement_clips (previously errored) | | |
| 12.1 | **Embedded Python updated to 3.11.6.** Remote scripts shipped as .pyc must be recompiled | | |
| 12.1.10 | `Track.create_midi_clip(start_time, length)` creates empty Arrangement MIDI clips | yes | yes |
| 12.2 | `Clip.start_time` is now observable | yes | yes |
| 12.2 | `DeviceParameter.display_value` (the value as shown in the UI) | yes | yes |
| 12.2 | Take Lane clips are accessible. `create_audio_clip` / `create_midi_clip` were added (TakeLane) | yes | yes |
| 12.3 | `Track.insert_device` / `Chain.insert_device(name[, index])` insert native devices by browser name (no M4L devices or plug-ins) | yes (since 12.3) | yes |
| 12.3 | `RackDevice.insert_chain([index])` | yes (since 12.3) | yes |
| 12.3 | `DrumChain.in_note` get/set/observe (-1 = All Notes) | yes (since 12.3) | yes |
| 12.3 | Device A/B compare. The LOM marks these since 12.3: `Device.can_compare_ab`, `Device.is_using_compare_preset_b`, `Device.save_preset_to_compare_ab_slot` | yes | yes |
| 12.4 | `SimplerDevice.replace_sample(absolute_path)` | yes | **no** (added after 12.3.6) |
| 12.4.3 | "Max for Live can now open or close plug-in editor windows via the LOM." This is `PluginDevice.is_editor_open` (get/set/observe) in the LOM docs | yes | **no** |
| 12.4.3 | `Song.get_current_smpte_song_time()` now respects tempo automation | | |
| **12.4.15** (newer than 12.4.7) | New Clip properties: `root_note`, `scale_name`, `scale_mode`, `scale_intervals` | **no** | **no** |
| **12.4.15** (newer than 12.4.7) | Fix: LOM properties were not accessible for `CcControlDevice` | | |

## API-relevant bug fixes

- 12.1.5: Fixed a crash when the `looping` and `warping` properties were set from the same event.
- 12.2.5: Fixed a crash when zooming the Arrangement View **via the Python API** while renaming a locator.
- 12.3: Fixed a crash when calling `duplicate_clip_to_arrangement` on a track (M4L API).
- 12.3.2: Fixed an M4L API issue that made Live lag or freeze.
- 12.4: Fixed a crash in `duplicate_clip_to_arrangement` with an Arrangement clip when the target track was the source track.
- 12.4: Fixed an issue where changing a track's solo state through the Live API also changed the highlighted track.
- 12.4: Fixed a crash when creating Arrangement clips with `create_audio_clip` / `create_midi_clip`.
- 12.4.3: Fixed an "Invalid Syntax" error from `getinfo` on a live.object referencing Song.View.
- 12.4.15: Fixed a crash when a clip or its track was deleted while an M4L device observed the clip's `start_time`.

## Related, but not API members

- 12.0: The LOM path of clip slots, clips, tracks, scenes, devices, parameters, chains and pads can be copied from their context menus. New live.map and live.modulate~ objects.
- 12.0: Push 2 now uses the Push 3 technology instead of a remote script; `-Push2UseLegacyScript` in Options.txt brings the script back.
- 12.4: The bundled Max is 9.1.4, with new parameter visibility modes "Visible" and "Visible (Not Stored)".

## Version stamps of the reference files

- lom.json: Cycling '74 LOM docs, which state "This document refers to Ableton Live version 12.4.5". https://docs.cycling74.com/apiref/lom/
- docstring_dump.json: PhotonicVelocity/LiveAPI stubs, generated from **Live 12.3.6** runtime introspection (also on PyPI as `ableton-live-stubs` 12.3.6.post8). https://github.com/PhotonicVelocity/LiveAPI
- docstring_dump_makedoc_12.2.5.json: isfopo/LiveAPI_MakeDoc `build/12.2.5/Live.xml`, in Hanz Petrov's API_MakeDoc XML format, from **Live 12.2.5** (Python 3.11.6). https://github.com/isfopo/LiveAPI_MakeDoc
- NSUSpray/Live_API_Doc (https://github.com/NSUSpray/Live_API_Doc), which you named, stops at **Live 11.0.0** (last push 2022-02-01), so I did not use it.
- abletonosc.json: ideoforms/AbletonOSC, commit 0ca68214bd62c9b5cb641ca34006cfd70ba94430. Its README says it needs Live 11 or later. https://github.com/ideoforms/AbletonOSC
