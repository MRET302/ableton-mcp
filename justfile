# AbletonMCP dev tasks. Run `just` (or `just --list`) to see all recipes.

# The Remote Script file that gets copied into Ableton.
remote_script := "AbletonMCP_Remote_Script/__init__.py"
# Folder name created inside Ableton's Remote Scripts directory.
remote_name := "AbletonMCP"

# List available recipes
default:
    @just --list

# Install project + dev dependencies into the uv venv
install:
    uv sync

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

# Everything CI should run
check: fmt-check lint typecheck test

# Copy the Remote Script into Ableton's MIDI Remote Scripts folder.
#
# With no argument it auto-detects a macOS location. Override for any OS by
# passing the folder as a positional argument:
#   just install-remote "/path/to/User Remote Scripts"
install-remote dir="":
    #!/usr/bin/env bash
    set -euo pipefail
    dest="{{ dir }}"
    if [ -z "$dest" ]; then
        # 1) Modern, version-independent user location.
        if [ -d "$HOME/Music/Ableton/User Library" ]; then
            dest="$HOME/Music/Ableton/User Library/Remote Scripts"
        else
            # 2) Fall back to the newest "Live XX" preferences folder.
            shopt -s nullglob
            candidates=("$HOME/Library/Preferences/Ableton/Live "*/"User Remote Scripts")
            if [ ${#candidates[@]} -gt 0 ]; then
                dest="${candidates[${#candidates[@]} - 1]}"
            fi
        fi
    fi
    if [ -z "$dest" ]; then
        echo "Could not auto-detect an Ableton Remote Scripts folder." >&2
        echo "Pass one explicitly, e.g.:" >&2
        echo "  just install-remote dir=\"\$HOME/Music/Ableton/User Library/Remote Scripts\"" >&2
        exit 1
    fi
    target="$dest/{{ remote_name }}"
    mkdir -p "$target"
    cp "{{ remote_script }}" "$target/__init__.py"
    echo "Installed Remote Script -> $target/__init__.py"
    echo "In Ableton: Settings -> Link, Tempo & MIDI -> Control Surface -> {{ remote_name }} (Input/Output: None)."

# Remove the Remote Script from Ableton's folder (mirror of install-remote).
uninstall-remote dir="":
    #!/usr/bin/env bash
    set -euo pipefail
    dest="{{ dir }}"
    if [ -z "$dest" ]; then
        if [ -d "$HOME/Music/Ableton/User Library" ]; then
            dest="$HOME/Music/Ableton/User Library/Remote Scripts"
        else
            shopt -s nullglob
            candidates=("$HOME/Library/Preferences/Ableton/Live "*/"User Remote Scripts")
            if [ ${#candidates[@]} -gt 0 ]; then
                dest="${candidates[${#candidates[@]} - 1]}"
            fi
        fi
    fi
    target="${dest:-}/{{ remote_name }}"
    if [ -n "${dest:-}" ] && [ -d "$target" ]; then
        rm -rf "$target"
        echo "Removed $target"
    else
        echo "Nothing to remove at: ${target:-<unknown>}"
    fi
