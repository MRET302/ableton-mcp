# AbletonMCP dev tasks. Run `just` (or `just --list`) to see all recipes.

# The Remote Script package whose modules get copied into Ableton.
remote_script_dir := "AbletonMCP_Remote_Script"
# Folder name created inside Ableton's Remote Scripts directory.
remote_name := "AbletonMCP"

# List available recipes
default:
    @just --list

# Install the project, its dev tools and the audio extra into the uv venv
setup:
    uv sync --extra audio

alias install := setup

# Update the lockfile
lock:
    uv lock

# Run the MCP server
run:
    uv run ableton-mcp

# Format code
fmt:
    uv run ruff format .

# Check formatting without writing changes
fmt-check:
    uv run ruff format --check .

# Lint
lint:
    uv run ruff check .

# Auto-fix lint issues, then format
fix:
    uv run ruff check --fix .
    uv run ruff format .

# Static type-check (MCP server + Remote Script, against the Live API stubs)
typecheck:
    uv run pyright

# Run the test suite (pass extra args through, e.g. `just test -k dispatch`)
test *args:
    uv run pytest {{ args }}

# Audit coverage of the running Live's Python API (Live must be running with
# this checkout's Remote Script). Writes docs/live-api/. Pass --previous
# docs/live-api/live-<old>.json to include what changed since that Live.
api-audit *args:
    uv run python scripts/live_api_audit.py snapshot
    uv run python scripts/live_api_audit.py bundled
    uv run python scripts/live_api_audit.py report {{ args }}

# Probe API candidates in the running Live (docs/live-api/probes.json). This
# CHANGES THE OPEN SET while it runs: it adds scratch tracks and deletes them
# afterwards, so open an empty set first. Pass --only <probe-id> to run one.
api-probe *args:
    uv run python scripts/live_api_audit.py probe {{ args }}
    uv run python scripts/live_api_audit.py report

# Regenerate the capability matrix (docs/live-api/capability-matrix-<ver>.md) from
# capability-map.toml; fails, writing nothing, while a tool or API member has no row.
# `scan-presets` rereads the Core Library presets from the installed Live.
capability-matrix *args:
    uv run python scripts/capability_matrix.py render {{ args }}

# End-to-end check against the running Live (scripts/live_check.py). Live must
# run this checkout's Remote Script (install-remote, then restart Live). It
# CHANGES THE OPEN SET while it runs: open an empty set first.
live-check:
    uv run python scripts/live_check.py

# Give an agent a few jobs in the running Live and grade the set it leaves
# (scripts/agent_check.py). COSTS MODEL USAGE and changes the open set: open an
# empty one first. `just agent-check --list`, or pass job names to run only those.
agent-check *args:
    uv run python scripts/agent_check.py {{ args }}

# Everything CI should run
check: fmt-check lint typecheck test

# Copy the Remote Script into Ableton's User Library "Remote Scripts" folder.
#
# Since Live 10.1.13, Live loads Python control surfaces only from
# "<User Library>/Remote Scripts". The older "Preferences/.../User Remote
# Scripts" folder is not scanned for them, so installing there looks like it
# worked and the script never shows up; this recipe no longer falls back to it.
#
# With no argument it uses the default macOS User Library. If you moved your
# User Library (Settings -> Library), pass its Remote Scripts folder:
#   just install-remote "/path/to/User Library/Remote Scripts"
install-remote dir="":
    #!/usr/bin/env bash
    set -euo pipefail
    dest="{{ dir }}"
    if [ -z "$dest" ]; then
        lib="$HOME/Music/Ableton/User Library"
        if [ ! -d "$lib" ]; then
            echo "No User Library at: $lib" >&2
            echo "Find yours in Live under Settings -> Library, then run:" >&2
            echo "  just install-remote \"/path/to/User Library/Remote Scripts\"" >&2
            exit 1
        fi
        dest="$lib/Remote Scripts"
    fi
    src="{{ remote_script_dir }}"
    target="$dest/{{ remote_name }}"
    mkdir -p "$target"
    # A module the package no longer has must not linger where Live imports from.
    for f in "$target"/*.py; do
        [ -e "$f" ] || continue
        name=$(basename "$f")
        if [ ! -e "$src/$name" ]; then
            rm -f "$f"
            echo "Removed stale $name"
        fi
    done
    count=0
    for f in "$src"/*.py; do
        name=$(basename "$f")
        cp "$f" "$target/$name"
        cmp -s "$f" "$target/$name" || { echo "Copy verification failed: $target/$name" >&2; exit 1; }
        count=$((count + 1))
    done
    # A stale bytecode cache next to the new source is never what you want.
    rm -rf "$target/__pycache__"
    version=$(sed -n 's/^REMOTE_SCRIPT_VERSION = "\(.*\)"/\1/p' "$src/__init__.py")
    echo "Installed Remote Script v$version ($count modules) -> $target"
    echo "If Live already runs AbletonMCP, load it without a restart: reload_remote_script"
    echo "(or use 'just dev'). Otherwise restart Live (toggling the Control Surface does"
    echo "not re-import from disk), then:"
    echo "  Settings -> Link, Tempo & MIDI -> Control Surface -> {{ remote_name }} (Input/Output: None)."

# Watch the Remote Script; on every change install it and hot-reload it into
# the running Live (scripts/dev_reload.py), printing the source hash Live runs.
# A change to AbletonMCP.__init__ or create_instance still needs a Live restart.
# Pass --once to install and reload once.
dev *args:
    uv run python scripts/dev_reload.py {{ args }}

# Remove the Remote Script from Ableton's folder (mirror of install-remote).
uninstall-remote dir="":
    #!/usr/bin/env bash
    set -euo pipefail
    dest="{{ dir }}"
    if [ -z "$dest" ]; then
        dest="$HOME/Music/Ableton/User Library/Remote Scripts"
    fi
    target="$dest/{{ remote_name }}"
    if [ -d "$target" ]; then
        rm -rf "$target"
        echo "Removed $target"
    else
        echo "Nothing to remove at: $target"
    fi

# Build a full track in the running Live (starts a new set; --here builds into the open one)
demo *args:
    uv run python scripts/demo_song.py {{ args }}

# What Teardown instances in Live are measuring (optionally one Tag)
teardown *args:
    uv run python scripts/teardown_read.py {{ args }}

# Measure every Arrangement section with Teardown (tag, seconds per section)
survey *args:
    uv run python scripts/teardown_survey.py {{ args }}
