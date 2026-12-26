"""Every command name the Remote Script understands.

The MCP server and the Remote Script are separate processes and cannot share
code, so the set of command names is a contract maintained by hand on both
sides. Spelling it as an enum here means a typo is a NameError at import
time rather than an 'Unknown command' at runtime, and gives the parity test
an exact list to check against the Remote Script's dispatch table instead of
regex-scraping call sites (which silently missed commands sent from outside
``server.py`` — the resample capture path went uncovered that way).

Members are grouped by how the Remote Script dispatches them: read-only
handlers run on the client thread, modifying handlers are marshalled onto
Live's main thread and get a wider socket timeout.
"""

from __future__ import annotations

from enum import Enum


class CommandName(str, Enum):
    """A command in the AbletonMCP socket protocol."""

    # ── Read-only queries (run on the client thread) ──────────────────────
    GET_SESSION_INFO = "get_session_info"
    GET_TRACK_INFO = "get_track_info"
    GET_BROWSER_ITEM = "get_browser_item"
    GET_BROWSER_TREE = "get_browser_tree"
    GET_BROWSER_ITEMS_AT_PATH = "get_browser_items_at_path"
    GET_ARRANGEMENT_CLIPS = "get_arrangement_clips"
    GET_DEVICE_PARAMETERS = "get_device_parameters"
    GET_CLIP_NOTES = "get_clip_notes"
    GET_SCENES = "get_scenes"
    GET_SIMPLER_INFO = "get_simpler_info"
    GET_RACK_CHAINS = "get_rack_chains"
    GET_DRUM_PADS = "get_drum_pads"
    GET_VARIATIONS = "get_variations"
    GET_CUE_POINTS = "get_cue_points"
    GET_RETURN_TRACKS = "get_return_tracks"
    GET_TRACK_ROUTING = "get_track_routing"
    GET_CAPABILITIES = "get_capabilities"
    RELOAD_REMOTE_SCRIPT = "reload_remote_script"
    GET_METERS = "get_meters"
    GET_CLIP_FILE_PATH = "get_clip_file_path"
    GET_TRANSPORT_STATE = "get_transport_state"
    GET_SCALE = "get_scale"
    GET_SELECTION = "get_selection"
    INTROSPECT_API = "introspect_api"
    GET_STORED_DATA = "get_stored_data"
    GET_PERFORMANCE = "get_performance"
    GET_CLIP_INFO = "get_clip_info"
    GET_CLIP_ENVELOPE = "get_clip_envelope"
    # Runs on the Remote Script's socket thread and may wait for a change.
    GET_EVENTS = "get_events"
    GET_TAKE_LANES = "get_take_lanes"
    GET_GROOVES = "get_grooves"
    GET_SET_INFO = "get_set_info"
    SAVE_LIVE_SET = "save_live_set"
    NEW_LIVE_SET = "new_live_set"
    GET_DIALOG = "get_dialog"
    GET_CLIP_ENVELOPES = "get_clip_envelopes"
    PRESS_DIALOG_BUTTON = "press_dialog_button"
    DUPLICATE_SCENE = "duplicate_scene"
    DELETE_RETURN_TRACK = "delete_return_track"
    SET_TRACK_PANNING = "set_track_panning"
    SET_CROSSFADE_ASSIGN = "set_crossfade_assign"
    SET_MASTER_MIXER = "set_master_mixer"
    DUPLICATE_NOTES = "duplicate_notes"
    REMOVE_NOTES_BY_ID = "remove_notes_by_id"
    DUPLICATE_CLIP_REGION = "duplicate_clip_region"
    QUANTIZE_CLIP_PITCH = "quantize_clip_pitch"
    CLEAR_ALL_CLIP_ENVELOPES = "clear_all_clip_envelopes"
    CLEAR_CLIP_ENVELOPE_RANGE = "clear_clip_envelope_range"
    SET_CLIP_RAM_MODE = "set_clip_ram_mode"
    MOVE_WARP_MARKER = "move_warp_marker"
    SET_VISIBLE_MACROS = "set_visible_macros"
    COPY_DRUM_PAD = "copy_drum_pad"
    SET_SIMPLER_OPTIONS = "set_simpler_options"
    SIMPLER_SAMPLE_ACTION = "simpler_sample_action"
    MOVE_SLICE = "move_slice"
    SET_SAMPLE_WARP_SETTINGS = "set_sample_warp_settings"
    GET_PLUGIN_PRESETS = "get_plugin_presets"
    GET_DEVICE_SIDECHAIN = "get_device_sidechain"
    LOM_GET = "lom_get"
    SEARCH_BROWSER = "search_browser"

    # ── State-modifying commands (marshalled onto Live's main thread) ─────
    CREATE_MIDI_TRACK = "create_midi_track"
    SET_TRACK_NAME = "set_track_name"
    CREATE_CLIP = "create_clip"
    CREATE_AUDIO_CLIP = "create_audio_clip"
    ADD_NOTES_TO_CLIP = "add_notes_to_clip"
    SET_CLIP_NAME = "set_clip_name"
    SET_TEMPO = "set_tempo"
    FIRE_CLIP = "fire_clip"
    STOP_CLIP = "stop_clip"
    START_PLAYBACK = "start_playback"
    STOP_PLAYBACK = "stop_playback"
    LOAD_BROWSER_ITEM = "load_browser_item"
    SWITCH_TO_ARRANGEMENT_VIEW = "switch_to_arrangement_view"
    SET_CURRENT_SONG_TIME = "set_current_song_time"
    DUPLICATE_SESSION_CLIP_TO_ARRANGEMENT = "duplicate_session_clip_to_arrangement"
    SET_TRACK_VOLUME = "set_track_volume"
    SET_TRACK_PAN = "set_track_pan"
    SET_TRACK_SEND = "set_track_send"
    SET_TRACK_MUTE = "set_track_mute"
    SET_TRACK_SOLO = "set_track_solo"
    SET_TRACK_ARM = "set_track_arm"
    SET_TRACK_COLOR = "set_track_color"
    SET_DEVICE_PARAMETER = "set_device_parameter"
    SET_DEVICE_PARAMETER_BY_NAME = "set_device_parameter_by_name"
    DELETE_DEVICE = "delete_device"
    CREATE_AUDIO_TRACK = "create_audio_track"
    CREATE_RETURN_TRACK = "create_return_track"
    DELETE_TRACK = "delete_track"
    DUPLICATE_TRACK = "duplicate_track"
    REMOVE_CLIP_NOTES = "remove_clip_notes"
    SET_CLIP_LOOP = "set_clip_loop"
    DUPLICATE_CLIP = "duplicate_clip"
    DELETE_CLIP = "delete_clip"
    QUANTIZE_CLIP = "quantize_clip"
    SET_CLIP_GAIN = "set_clip_gain"
    CREATE_SCENE = "create_scene"
    DELETE_SCENE = "delete_scene"
    FIRE_SCENE = "fire_scene"
    SET_SCENE_NAME = "set_scene_name"
    SET_SCENE_TEMPO = "set_scene_tempo"
    UNDO = "undo"
    REDO = "redo"
    SET_METRONOME = "set_metronome"
    SET_LOOP = "set_loop"
    STOP_ALL_CLIPS = "stop_all_clips"
    CAPTURE_MIDI = "capture_midi"
    SET_TIME_SIGNATURE = "set_time_signature"
    SET_SIMPLER_PLAYBACK_MODE = "set_simpler_playback_mode"
    SLICE_SAMPLE = "slice_sample"
    ADD_SLICE = "add_slice"
    REMOVE_SLICE = "remove_slice"
    CLEAR_SLICES = "clear_slices"
    SET_SAMPLE_GAIN = "set_sample_gain"
    SET_CHAIN_MUTE = "set_chain_mute"
    SET_CHAIN_SOLO = "set_chain_solo"
    SET_CHAIN_NAME = "set_chain_name"
    SET_CHAIN_COLOR = "set_chain_color"
    SET_CHAIN_VOLUME = "set_chain_volume"
    SET_CHAIN_PAN = "set_chain_pan"
    SET_DRUM_PAD_MUTE = "set_drum_pad_mute"
    SET_DRUM_PAD_SOLO = "set_drum_pad_solo"
    RANDOMIZE_MACROS = "randomize_macros"
    STORE_VARIATION = "store_variation"
    RECALL_VARIATION = "recall_variation"
    DELETE_VARIATION = "delete_variation"
    LOAD_SAMPLE_TO_DEVICE = "load_sample_to_device"
    PREVIEW_BROWSER_ITEM = "preview_browser_item"
    STOP_PREVIEW = "stop_preview"
    SELECT_TRACK = "select_track"
    SELECT_SCENE = "select_scene"
    SELECT_CLIP = "select_clip"
    SELECT_DEVICE = "select_device"
    SHOW_VIEW = "show_view"
    HIDE_VIEW = "hide_view"
    SET_FOLLOW_SONG = "set_follow_song"
    SET_SESSION_RECORD = "set_session_record"
    TRIGGER_SESSION_RECORD = "trigger_session_record"
    SET_ARRANGEMENT_OVERDUB = "set_arrangement_overdub"
    SET_OVERDUB = "set_overdub"
    SET_PUNCH = "set_punch"
    SET_RECORD_MODE = "set_record_mode"
    RE_ENABLE_AUTOMATION = "re_enable_automation"
    SET_SESSION_AUTOMATION_RECORD = "set_session_automation_record"
    SET_CLIP_TRIGGER_QUANTIZATION = "set_clip_trigger_quantization"
    SET_MIDI_RECORDING_QUANTIZATION = "set_midi_recording_quantization"
    DELETE_ARRANGEMENT_RANGE = "delete_arrangement_range"
    CREATE_ARRANGEMENT_MIDI_CLIP = "create_arrangement_midi_clip"
    CREATE_ARRANGEMENT_AUDIO_CLIP = "create_arrangement_audio_clip"
    ADD_NOTES_EXTENDED = "add_notes_extended"
    SET_CLIP_PITCH = "set_clip_pitch"
    SET_CLIP_WARPING = "set_clip_warping"
    CROP_CLIP = "crop_clip"
    DUPLICATE_CLIP_LOOP = "duplicate_clip_loop"
    SET_CLIP_COLOR = "set_clip_color"
    SET_CLIP_LAUNCH_QUANTIZATION = "set_clip_launch_quantization"
    SET_CLIP_LAUNCH_MODE = "set_clip_launch_mode"
    SET_CLIP_LEGATO = "set_clip_legato"
    SET_CLIP_ENVELOPE = "set_clip_envelope"
    SET_ARRANGEMENT_CLIP_ENVELOPE = "set_arrangement_clip_envelope"
    SET_CLIP_TEMPO_ENVELOPE = "set_clip_tempo_envelope"
    WRITE_ARRANGEMENT_AUTOMATION = "write_arrangement_automation"
    CLEAR_ARRANGEMENT_RANGE = "clear_arrangement_range"
    SPLIT_ARRANGEMENT_CLIP = "split_arrangement_clip"
    TRIM_ARRANGEMENT_CLIP = "trim_arrangement_clip"
    MOVE_ARRANGEMENT_CLIP = "move_arrangement_clip"
    CLEAR_CLIP_ENVELOPE = "clear_clip_envelope"
    JUMP_TO_NEXT_CUE = "jump_to_next_cue"
    JUMP_TO_PREV_CUE = "jump_to_prev_cue"
    SET_OR_DELETE_CUE = "set_or_delete_cue"
    CREATE_LOCATOR = "create_locator"
    DELETE_LOCATOR = "delete_locator"
    SET_ARRANGEMENT_CLIP_NAME = "set_arrangement_clip_name"
    SET_GROOVE_AMOUNT = "set_groove_amount"
    SET_SWING_AMOUNT = "set_swing_amount"
    SET_SCALE = "set_scale"
    SET_MASTER_VOLUME = "set_master_volume"
    SET_MASTER_PAN = "set_master_pan"
    SET_RETURN_VOLUME = "set_return_volume"
    SET_RETURN_PAN = "set_return_pan"
    SET_TRACK_INPUT_ROUTING = "set_track_input_routing"
    SET_TRACK_OUTPUT_ROUTING = "set_track_output_routing"
    SET_TRACK_MONITORING = "set_track_monitoring"
    SET_GROUP_FOLD = "set_group_fold"
    RECORD_RESAMPLE = "record_resample"
    STOP_RESAMPLE = "stop_resample"
    SET_SIMPLER_SAMPLE_RANGE = "set_simpler_sample_range"
    SET_SIMPLER_WARP = "set_simpler_warp"
    REMOVE_NOTES_RANGE = "remove_notes_range"
    TRANSPOSE_CLIP_NOTES = "transpose_clip_notes"
    LOM_INVOKE = "lom_invoke"
    # Many commands in one main-thread pass and one undo step.
    BATCH = "batch"
    BACK_TO_ARRANGEMENT = "back_to_arrangement"
    INSERT_DEVICE = "insert_device"
    DUPLICATE_DEVICE = "duplicate_device"
    MOVE_DEVICE = "move_device"
    LOAD_SAMPLE_FILE = "load_sample_file"
    SET_STORED_DATA = "set_stored_data"
    ADD_WARP_MARKER = "add_warp_marker"
    REMOVE_WARP_MARKER = "remove_warp_marker"
    MODIFY_NOTES = "modify_notes"
    CREATE_TAKE_LANE = "create_take_lane"
    CREATE_TAKE_LANE_CLIP = "create_take_lane_clip"
    CAPTURE_SCENE = "capture_scene"
    SET_SCENE_TIME_SIGNATURE = "set_scene_time_signature"
    SET_DRUM_CHAIN = "set_drum_chain"
    INSERT_RACK_CHAIN = "insert_rack_chain"
    SET_GROOVE = "set_groove"
    SET_CLIP_GROOVE = "set_clip_groove"
    SET_PLUGIN_PRESET = "set_plugin_preset"
    SET_DEVICE_SIDECHAIN = "set_device_sidechain"
    CONVERT_AUDIO_TO_MIDI = "convert_audio_to_midi"

    def __str__(self) -> str:
        return self.value


# Commands that change Live's state, so the send side can widen its timeout.
# Kept in agreement with the Remote Script's ``main_thread`` flags by
# test_command_parity.
MODIFYING_COMMANDS: frozenset[CommandName] = frozenset(
    {
        CommandName.CREATE_MIDI_TRACK,
        CommandName.SET_TRACK_NAME,
        CommandName.CREATE_CLIP,
        CommandName.CREATE_AUDIO_CLIP,
        CommandName.ADD_NOTES_TO_CLIP,
        CommandName.SET_CLIP_NAME,
        CommandName.SET_TEMPO,
        CommandName.FIRE_CLIP,
        CommandName.STOP_CLIP,
        CommandName.START_PLAYBACK,
        CommandName.STOP_PLAYBACK,
        CommandName.LOAD_BROWSER_ITEM,
        CommandName.SWITCH_TO_ARRANGEMENT_VIEW,
        CommandName.SET_CURRENT_SONG_TIME,
        CommandName.DUPLICATE_SESSION_CLIP_TO_ARRANGEMENT,
        CommandName.SET_TRACK_VOLUME,
        CommandName.SET_TRACK_PAN,
        CommandName.SET_TRACK_SEND,
        CommandName.SET_TRACK_MUTE,
        CommandName.SET_TRACK_SOLO,
        CommandName.SET_TRACK_ARM,
        CommandName.SET_TRACK_COLOR,
        CommandName.SET_DEVICE_PARAMETER,
        CommandName.SET_DEVICE_PARAMETER_BY_NAME,
        CommandName.DELETE_DEVICE,
        CommandName.CREATE_AUDIO_TRACK,
        CommandName.CREATE_RETURN_TRACK,
        CommandName.DELETE_TRACK,
        CommandName.DUPLICATE_TRACK,
        CommandName.REMOVE_CLIP_NOTES,
        CommandName.SET_CLIP_LOOP,
        CommandName.DUPLICATE_CLIP,
        CommandName.DELETE_CLIP,
        CommandName.QUANTIZE_CLIP,
        CommandName.SET_CLIP_GAIN,
        CommandName.CREATE_SCENE,
        CommandName.DELETE_SCENE,
        CommandName.FIRE_SCENE,
        CommandName.SET_SCENE_NAME,
        CommandName.SET_SCENE_TEMPO,
        CommandName.UNDO,
        CommandName.REDO,
        CommandName.SET_METRONOME,
        CommandName.SET_LOOP,
        CommandName.STOP_ALL_CLIPS,
        CommandName.CAPTURE_MIDI,
        CommandName.SET_TIME_SIGNATURE,
        CommandName.SET_SIMPLER_PLAYBACK_MODE,
        CommandName.SLICE_SAMPLE,
        CommandName.ADD_SLICE,
        CommandName.REMOVE_SLICE,
        CommandName.CLEAR_SLICES,
        CommandName.SET_SAMPLE_GAIN,
        CommandName.SET_CHAIN_MUTE,
        CommandName.SET_CHAIN_SOLO,
        CommandName.SET_CHAIN_NAME,
        CommandName.SET_CHAIN_COLOR,
        CommandName.SET_CHAIN_VOLUME,
        CommandName.SET_CHAIN_PAN,
        CommandName.SET_DRUM_PAD_MUTE,
        CommandName.SET_DRUM_PAD_SOLO,
        CommandName.RANDOMIZE_MACROS,
        CommandName.STORE_VARIATION,
        CommandName.RECALL_VARIATION,
        CommandName.DELETE_VARIATION,
        CommandName.LOAD_SAMPLE_TO_DEVICE,
        CommandName.PREVIEW_BROWSER_ITEM,
        CommandName.STOP_PREVIEW,
        CommandName.SELECT_TRACK,
        CommandName.SELECT_SCENE,
        CommandName.SELECT_CLIP,
        CommandName.SELECT_DEVICE,
        CommandName.SHOW_VIEW,
        CommandName.HIDE_VIEW,
        CommandName.SET_FOLLOW_SONG,
        CommandName.SET_SESSION_RECORD,
        CommandName.TRIGGER_SESSION_RECORD,
        CommandName.SET_ARRANGEMENT_OVERDUB,
        CommandName.SET_OVERDUB,
        CommandName.SET_PUNCH,
        CommandName.SET_RECORD_MODE,
        CommandName.RE_ENABLE_AUTOMATION,
        CommandName.SET_SESSION_AUTOMATION_RECORD,
        CommandName.SET_CLIP_TRIGGER_QUANTIZATION,
        CommandName.SET_MIDI_RECORDING_QUANTIZATION,
        CommandName.DELETE_ARRANGEMENT_RANGE,
        CommandName.WRITE_ARRANGEMENT_AUTOMATION,
        CommandName.CLEAR_ARRANGEMENT_RANGE,
        CommandName.SPLIT_ARRANGEMENT_CLIP,
        CommandName.TRIM_ARRANGEMENT_CLIP,
        CommandName.MOVE_ARRANGEMENT_CLIP,
        CommandName.CREATE_ARRANGEMENT_MIDI_CLIP,
        CommandName.CREATE_ARRANGEMENT_AUDIO_CLIP,
        CommandName.ADD_NOTES_EXTENDED,
        CommandName.SET_CLIP_PITCH,
        CommandName.SET_CLIP_WARPING,
        CommandName.CROP_CLIP,
        CommandName.DUPLICATE_CLIP_LOOP,
        CommandName.SET_CLIP_COLOR,
        CommandName.SET_CLIP_LAUNCH_QUANTIZATION,
        CommandName.SET_CLIP_LAUNCH_MODE,
        CommandName.SET_CLIP_LEGATO,
        CommandName.SET_CLIP_ENVELOPE,
        CommandName.SET_ARRANGEMENT_CLIP_ENVELOPE,
        CommandName.SET_CLIP_TEMPO_ENVELOPE,
        CommandName.CLEAR_CLIP_ENVELOPE,
        CommandName.JUMP_TO_NEXT_CUE,
        CommandName.JUMP_TO_PREV_CUE,
        CommandName.SET_OR_DELETE_CUE,
        CommandName.CREATE_LOCATOR,
        CommandName.DELETE_LOCATOR,
        CommandName.SET_ARRANGEMENT_CLIP_NAME,
        CommandName.SET_GROOVE_AMOUNT,
        CommandName.SET_SWING_AMOUNT,
        CommandName.SET_SCALE,
        CommandName.SET_MASTER_VOLUME,
        CommandName.SET_MASTER_PAN,
        CommandName.SET_RETURN_VOLUME,
        CommandName.SET_RETURN_PAN,
        CommandName.SET_TRACK_INPUT_ROUTING,
        CommandName.SET_TRACK_OUTPUT_ROUTING,
        CommandName.SET_TRACK_MONITORING,
        CommandName.SET_GROUP_FOLD,
        CommandName.RECORD_RESAMPLE,
        CommandName.STOP_RESAMPLE,
        CommandName.SET_SIMPLER_SAMPLE_RANGE,
        CommandName.SET_SIMPLER_WARP,
        CommandName.REMOVE_NOTES_RANGE,
        CommandName.TRANSPOSE_CLIP_NOTES,
        CommandName.LOM_INVOKE,
        CommandName.BACK_TO_ARRANGEMENT,
        CommandName.INSERT_DEVICE,
        CommandName.DUPLICATE_DEVICE,
        CommandName.MOVE_DEVICE,
        CommandName.LOAD_SAMPLE_FILE,
        CommandName.SET_STORED_DATA,
        CommandName.ADD_WARP_MARKER,
        CommandName.REMOVE_WARP_MARKER,
        CommandName.MODIFY_NOTES,
        CommandName.CREATE_TAKE_LANE,
        CommandName.CREATE_TAKE_LANE_CLIP,
        CommandName.CAPTURE_SCENE,
        CommandName.SET_SCENE_TIME_SIGNATURE,
        CommandName.SET_DRUM_CHAIN,
        CommandName.INSERT_RACK_CHAIN,
        CommandName.SET_GROOVE,
        CommandName.SET_CLIP_GROOVE,
        CommandName.SET_PLUGIN_PRESET,
        CommandName.SET_DEVICE_SIDECHAIN,
        CommandName.PRESS_DIALOG_BUTTON,
        CommandName.DUPLICATE_SCENE,
        CommandName.DELETE_RETURN_TRACK,
        CommandName.SET_TRACK_PANNING,
        CommandName.SET_CROSSFADE_ASSIGN,
        CommandName.SET_MASTER_MIXER,
        CommandName.DUPLICATE_NOTES,
        CommandName.REMOVE_NOTES_BY_ID,
        CommandName.DUPLICATE_CLIP_REGION,
        CommandName.QUANTIZE_CLIP_PITCH,
        CommandName.CLEAR_ALL_CLIP_ENVELOPES,
        CommandName.CLEAR_CLIP_ENVELOPE_RANGE,
        CommandName.SET_CLIP_RAM_MODE,
        CommandName.MOVE_WARP_MARKER,
        CommandName.SET_VISIBLE_MACROS,
        CommandName.COPY_DRUM_PAD,
        CommandName.SET_SIMPLER_OPTIONS,
        CommandName.SIMPLER_SAMPLE_ACTION,
        CommandName.MOVE_SLICE,
        CommandName.SET_SAMPLE_WARP_SETTINGS,
        CommandName.CONVERT_AUDIO_TO_MIDI,
        CommandName.BATCH,
    }
)
