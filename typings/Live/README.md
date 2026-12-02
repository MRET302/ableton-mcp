# Live API stubs

Type stubs for Ableton Live's `Live` module, which exists only inside Live.
They take precedence over the `ableton-live-stubs` dev dependency (pyright
reads `stubPath` first).

Copied from `ableton-live-stubs` 12.3.6.post8
(https://github.com/PhotonicVelocity/LiveAPI, MIT per its package metadata),
then extended to Live 12.4.16 from `docs/live-api/live-12.4.16.json`:

- `Clip.root_note`, `scale_name`, `scale_mode`, `scale_intervals`
- `Envelope.parameter`, `create_event`
- `PluginDevice.is_editor_open`
- `SimplerDevice.replace_sample`
- `Song.sync_parameter_changes`
- `Song.View.mod_mapping_device`, `mod_mapping_parameter`
- `Base.Vector.append`, `extend`

When a newer `ableton-live-stubs` covers 12.4, delete this folder and bump
the dependency; `just api-audit` lists what Live has that the stubs lack.

Corrected: `Clip.automation_envelope`, `Track.View.selected_device` and
`SimplerDevice.sample` return `None` when there is no envelope, no selection
or no sample.
