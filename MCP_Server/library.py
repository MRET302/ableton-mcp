"""Read-only search of the database behind Live's browser.

Live indexes every file its browser can show in a SQLite file,
``Live-files-<schema>.db``: names, folders, tags, and for each audio file a
64-number description of its sound, which Live's own "Show Similar Files" uses.
This module reads it directly, so it needs neither the Remote Script nor a
running Live.

What it relies on, measured on Live 12.4 (schema 12300):

- ``files`` is a tree through ``parent_id``, rooted at "/" (or a Windows drive).
  ``ancestors`` holds every (file, folder above it) pair.
- ``places`` are the folders the browser lists, and ``files.place_id`` the place
  a file is in. A file in no place belongs to something the browser doesn't show,
  such as a second Live installation's own Core Library.
- Live's library-wide views leave out files whose lowest ``flags`` bit is clear.
- A tag is a ``files`` row of type ``keyw``, nested under its category.
- ``fe_values.data`` is a 12-byte header (version 18, count 64, 0) and 64
  little-endian float32s. Euclidean distance ranks similarity. ``hash`` is a
  fingerprint of those numbers, so equal hashes mean "sounds the same to Live",
  not "same audio": in one library's browser, 69 of the 74 groups with equal hashes
  were recordings of different lengths, such as a long and a short version of a hit.
- ``search_aggregation`` needs a tokenizer that only Live has; it is not used.

The database is opened ``immutable``: no locks and no writes, so Live can't be
disturbed. The price is that changes still in Live's write-ahead log are not
seen; every result then carries a ``staleness_note``.

Adapted from Producer Pal (https://github.com/adamjmurray/producer-pal),
Copyright (c) 2025-2026 Adam Murray and Producer Pal contributors, MIT License.
See THIRD_PARTY_NOTICES.md.
"""

from __future__ import annotations

import difflib
import filecmp
import math
import os
import re
import sqlite3
import struct
import sys
import unicodedata
from collections import defaultdict
from collections.abc import Generator, Iterable, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from typing import Any, Literal, cast

DATABASE_DIR_ENV = "ABLETON_LIVE_DATABASE_DIR"
MAX_LIMIT = 200

Kind = Literal["audio", "midi", "clip", "preset", "rack", "groove", "live_set", "max_device", "any"]
Sort = Literal["most_used", "newest", "name"]

_DB_NAME = re.compile(r"Live-files-\d+\.db")
_WINDOWS_DRIVE = re.compile(r"[A-Za-z]:")
_MAX_DEPTH = 64  # guards the parent walk against a cycle in a damaged database
_IMPULSE_RESPONSE = "impulse response"

_VECTOR_VERSION = 18
_VECTOR_FLOATS = 64
_VECTOR_HEADER = struct.pack("<II", _VECTOR_VERSION, _VECTOR_FLOATS)
_VECTOR = struct.Struct(f"<12x{_VECTOR_FLOATS}f")


def _four_cc(code: str) -> int:
    return int.from_bytes(code.encode("ascii"), "big")


_KEYWORD_TYPE = _four_cc("keyw")
# Live's file_kind groups every audio format, so a format not seen yet still counts:
# 4 is uncompressed (WAV, AIFF), 2048 compressed (MP3, Ogg, ...).
_AUDIO_FILE_KINDS = (4, 2048)
_FILE_TYPES: dict[str, int] = {
    "midi": _four_cc("midi"),
    "clip": _four_cc("alc-"),
    "preset": _four_cc("adv-"),
    "rack": _four_cc("adg-"),
    "groove": _four_cc("agr-"),
    "live_set": _four_cc("als-"),
    "max_device": _four_cc("amp-"),
}
_KIND_OF_TYPE = {code: kind for kind, code in _FILE_TYPES.items()}

_ORDER_BY: dict[str, str] = {
    "most_used": "f.use_count DESC, f.mod_date DESC, f.name, f.file_id",
    "newest": "f.mod_date DESC, f.name, f.file_id",
    "name": "f.name COLLATE NOCASE, f.file_id",
}


class LibraryError(Exception):
    """The library can't answer; the message says why and what to do."""


# ── Finding the database ──────────────────────────────────────────────────────


def database_dir() -> Path:
    """The folder of Live's databases on this system, or the override."""
    override = os.environ.get(DATABASE_DIR_ENV)
    if override:
        return Path(override).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Ableton/Live Database"
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / "AppData" / "Local"
        return base / "Ableton" / "Live Database"
    raise LibraryError(
        "Live's library database is only known on macOS and Windows; "
        f"set {DATABASE_DIR_ENV} to the folder holding Live-files-*.db"
    )


def _wal(database: Path) -> Path:
    return database.with_name(f"{database.name}-wal")


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def find_database() -> Path:
    """The files database Live wrote last.

    Each schema version has its own file and an old one stays behind after an
    update, so the newest write (log included), not the highest number, tells
    which Live is in use.
    """
    folder = database_dir()
    try:
        found = [p for p in folder.iterdir() if _DB_NAME.fullmatch(p.name)]
    except OSError:
        found = []
    if not found:
        raise LibraryError(
            f"No Live library database (Live-files-*.db) in {folder}. Start Live once so it "
            f"indexes its library, or set {DATABASE_DIR_ENV} to the folder that holds it"
        )
    return max(found, key=lambda p: (max(_mtime(p), _mtime(_wal(p))), p.name))


def staleness_note(database: Path) -> str | None:
    """A note when Live has written changes that an immutable read can't see."""
    try:
        written = database.stat().st_mtime
        log = _wal(database).stat()
    except OSError:
        return None
    if not log.st_size or log.st_mtime <= written:
        return None
    since = datetime.fromtimestamp(written, UTC).astimezone().isoformat(timespec="minutes")
    return (
        f"Samples added, moved or tagged since {since} may be missing: Live keeps recent "
        "changes in a separate log until it writes them into its database, at the latest on quitting"
    )


# ── Small helpers ─────────────────────────────────────────────────────────────


def _marks(values: Sequence[object]) -> str:
    return ",".join("?" * len(values))


def _page_bounds(limit: int, offset: int) -> tuple[int, int]:
    if limit < 1:
        raise LibraryError("limit must be at least 1")
    if offset < 0:
        raise LibraryError("offset must be 0 or more")
    return min(limit, MAX_LIMIT), offset


def _page(key: str, items: list[Any], total: int, offset: int) -> dict[str, Any]:
    """``total`` always; ``next_offset`` only when more items follow."""
    page: dict[str, Any] = {"total": total, "offset": offset, key: items}
    end = offset + len(items)
    if items and end < total:
        page["next_offset"] = end
    return page


def _like(word: str) -> str:
    escaped = re.sub(r"([%_\\])", r"\\\1", unicodedata.normalize("NFC", word))
    return f"%{escaped.replace('*', '%')}%"


def _decode(data: object) -> tuple[float, ...] | None:
    """The 64 numbers, or None for a layout this module doesn't know."""
    if isinstance(data, bytes) and len(data) == _VECTOR.size and data.startswith(_VECTOR_HEADER):
        return _VECTOR.unpack(data)
    return None


def _unknown_format(data: object) -> LibraryError:
    version = (
        int.from_bytes(data[:4], "little")
        if isinstance(data, bytes) and len(data) >= 4
        else "unreadable"
    )
    return LibraryError(
        f"Live's sound analysis has an unknown format (version {version}, expected "
        f"{_VECTOR_VERSION}); this server needs an update for this version of Live"
    )


def _all_identical(paths: list[Path]) -> bool | None:
    """Whether the files hold the same bytes; None when one can't be read."""
    try:
        if len({p.stat().st_size for p in paths}) > 1:
            return False
        return all(filecmp.cmp(a, b, shallow=False) for a, b in pairwise(paths))
    except OSError:
        return None


class _Tag:
    """One tag: its full name ("Drums/Snare/Rim"), and itself plus the tags under it."""

    def __init__(self, name: str, ids: set[int]) -> None:
        self.name = name
        self.ids = ids

    @property
    def is_impulse_response(self) -> bool:
        return self.name.rsplit("/", 1)[-1].casefold() == _IMPULSE_RESPONSE


# ── The library ───────────────────────────────────────────────────────────────


class Library:
    """Queries over one open database. Get it from :func:`open_library`."""

    def __init__(self, db: sqlite3.Connection, note: str | None = None) -> None:
        self._db = db
        self._note = note
        self._nodes: dict[int, tuple[str, int]] = {}

    def _rows(self, sql: str, params: Iterable[object] = ()) -> list[tuple[Any, ...]]:
        return cast("list[tuple[Any, ...]]", self._db.execute(sql, tuple(params)).fetchall())

    def _noted(self, result: dict[str, Any]) -> dict[str, Any]:
        if self._note:
            result["staleness_note"] = self._note
        return result

    # Paths

    def _node(self, file_id: int) -> tuple[str, int] | None:
        if file_id not in self._nodes:
            rows = self._rows("SELECT name, parent_id FROM files WHERE file_id = ?", [file_id])
            if not rows:
                return None
            self._nodes[file_id] = (rows[0][0] or "", rows[0][1] or 0)
        return self._nodes[file_id]

    def path_of(self, file_id: int) -> str | None:
        """A file's absolute path with "/" separators (Windows accepts them too).

        None when the chain of folders doesn't reach a disk's root.
        """
        names: list[str] = []
        current = file_id
        while current and len(names) < _MAX_DEPTH:
            node = self._node(current)
            if node is None:
                return None
            names.append(node[0])
            current = node[1]
        if current or not names:
            return None
        root = names.pop().rstrip("/\\")
        if root and not _WINDOWS_DRIVE.fullmatch(root):
            return None  # "<keywords>", "<plugins>", ...
        # macOS shows a ":" in a file name as "/", and so does Live's database.
        return "/".join([root, *(name.replace("/", ":") for name in reversed(names))])

    def _child(self, parent_id: int, segment: str) -> int | None:
        name = segment.replace(":", "/")
        composed = unicodedata.normalize("NFC", name)
        rows = self._rows(
            "SELECT file_id FROM files WHERE parent_id = ? AND name COLLATE NOCASE IN (?, ?) "
            "ORDER BY name = ? DESC LIMIT 1",
            [parent_id, name, composed, composed],
        )
        return rows[0][0] if rows else None

    def _descend(self, start: int, segments: Iterable[str]) -> int | None:
        current: int | None = start
        for segment in segments:
            if segment and current is not None:
                current = self._child(current, segment)
        return current

    def _find_absolute(self, path: str) -> int | None:
        root, *segments = path.split("/")
        rows = self._rows(
            "SELECT file_id FROM files WHERE parent_id = 0 AND name COLLATE NOCASE IN (?, ?, ?)",
            [root or "/", f"{root}\\", f"{root}/"],
        )
        return self._descend(rows[0][0], segments) if rows else None

    def find_path(self, path: str) -> int | None:
        """The id of the file or folder at an absolute path, as given or with links resolved."""
        expanded = os.path.expanduser(path.strip())
        if _WINDOWS_DRIVE.match(expanded):
            return self._find_absolute(expanded.replace("\\", "/"))
        if not expanded.startswith("/"):
            return None
        found = self._find_absolute(expanded)
        return found if found is not None else self._find_absolute(os.path.realpath(expanded))

    def _folder(self, folder: str) -> int:
        found = self.find_path(folder)
        if found is None:
            # Not a path on disk: a place by its browser name, "User Library/Samples".
            place, *rest = folder.strip().replace("\\", "/").strip("/").split("/")
            rows = self._rows(
                "SELECT file_id FROM places WHERE name = ? COLLATE NOCASE LIMIT 1", [place]
            )
            found = self._descend(rows[0][0], rest) if rows else None
        if found is None:
            places = [r[0] for r in self._rows("SELECT name FROM places WHERE name <> ''")]
            raise LibraryError(
                f"Folder '{folder}' is not in Live's library. Give an absolute path, or start "
                f"from a place in the browser: {', '.join(sorted(places))}"
            )
        return found

    # Tags

    def _tags(self) -> list[_Tag]:
        rows = self._rows(
            "SELECT file_id, name, parent_id FROM files WHERE file_type = ?", [_KEYWORD_TYPE]
        )
        nodes = {i: (str(name), parent) for i, name, parent in rows}
        names: dict[int, str] = {}
        under: defaultdict[int, set[int]] = defaultdict(set)
        for tag_id in nodes:
            parts: list[str] = []
            current = tag_id
            while current in nodes and len(parts) < _MAX_DEPTH:
                under[current].add(tag_id)
                parts.append(nodes[current][0])
                current = nodes[current][1]
            names[tag_id] = "/".join(reversed(parts))
        return [_Tag(name, under[i]) for i, name in names.items()]

    def _resolve_tags(self, wanted: Sequence[str]) -> list[list[_Tag]]:
        """For each wanted tag, the tags it names: "Rim", "Snare/Rim" or a whole category."""
        known = self._tags()
        resolved: list[list[_Tag]] = []
        for tag in wanted:
            tail = "/" + unicodedata.normalize("NFC", tag).strip().strip("/").casefold()
            matches = [t for t in known if f"/{t.name.casefold()}".endswith(tail)]
            if tail == "/" or not matches:
                short = {n: n for t in known for n in (t.name, t.name.rsplit("/", 1)[-1])}
                close = difflib.get_close_matches(tag, list(short), n=5, cutoff=0.5)
                hint = f"; close: {', '.join(close)}" if close else ""
                raise LibraryError(f"No tag '{tag}' in Live's library{hint}. See list_sample_tags")
            resolved.append(matches)
        return resolved

    def _tags_of(self, file_ids: Sequence[int]) -> dict[int, list[str]]:
        tags: defaultdict[int, list[str]] = defaultdict(list)
        for file_id, name in self._rows(
            "SELECT DISTINCT k.file_id, t.name FROM keywords k JOIN files t ON t.file_id = k.keyw_id "
            f"WHERE k.file_id IN ({_marks(file_ids)}) ORDER BY t.name",
            file_ids,
        ):
            tags[file_id].append(name)
        return tags

    # Filters and items

    def _where(
        self,
        *,
        kind: str = "audio",
        query: str | None = None,
        tags: Sequence[str] | None = None,
        folder: str | None = None,
        show_hidden: bool = False,
    ) -> tuple[str, list[object]]:
        """The condition on ``files f`` for a set of filters.

        Without a folder it lists what Live's browser lists: files in one of its
        places, minus those its library-wide views hide. Asking for impulse
        responses shows them, though Live hides most. A folder shows all it holds.
        """
        types = list(_FILE_TYPES.values())
        params: list[object] = []
        audio = f"f.file_kind IN ({_marks(_AUDIO_FILE_KINDS)})"
        if kind == "audio":
            where = [audio]
            params += _AUDIO_FILE_KINDS
        elif kind == "any":
            where = [f"({audio} OR f.file_type IN ({_marks(types)}))"]
            params += [*_AUDIO_FILE_KINDS, *types]
        elif kind in _FILE_TYPES:
            where = ["f.file_type = ?"]
            params.append(_FILE_TYPES[kind])
        else:
            raise LibraryError(f"Unknown kind '{kind}'; use audio, any, {', '.join(_FILE_TYPES)}")

        for word in (query or "").split():
            where.append(r"f.name LIKE ? ESCAPE '\'")
            params.append(_like(word))

        for matches in self._resolve_tags(tags or ()):
            show_hidden = show_hidden or all(t.is_impulse_response for t in matches)
            ids = sorted(set[int]().union(*(t.ids for t in matches)))
            where.append(
                f"f.file_id IN (SELECT file_id FROM keywords WHERE keyw_id IN ({_marks(ids)}))"
            )
            params += ids

        if folder and folder.strip():
            where.append("f.file_id IN (SELECT file_id FROM ancestors WHERE ancestor_id = ?)")
            params.append(self._folder(folder))
        else:
            where.append("f.place_id IN (SELECT file_id FROM places)")
            if not show_hidden:
                where.append("(f.flags & 1) = 1")
        return " AND ".join(where), params

    def _items(self, file_ids: Sequence[int]) -> dict[int, dict[str, Any]]:
        """What a result says about each file."""
        tags = self._tags_of(file_ids)
        items: dict[int, dict[str, Any]] = {}
        for file_id, name, file_type, file_kind in self._rows(
            "SELECT file_id, name, file_type, file_kind FROM files "
            f"WHERE file_id IN ({_marks(file_ids)})",
            file_ids,
        ):
            path = self.path_of(file_id)
            item: dict[str, Any] = {"name": name, "path": path, "tags": tags.get(file_id, [])}
            if file_kind not in _AUDIO_FILE_KINDS:
                item["kind"] = _KIND_OF_TYPE.get(file_type, "other")
            if path is None or not os.path.exists(path):
                item["missing"] = True
            items[file_id] = item
        return items

    # Queries

    def search(
        self,
        *,
        query: str | None = None,
        tags: Sequence[str] | None = None,
        kind: str = "audio",
        folder: str | None = None,
        sort: str = "most_used",
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        limit, offset = _page_bounds(limit, offset)
        if sort not in _ORDER_BY:
            raise LibraryError(f"Unknown sort '{sort}'; use {', '.join(_ORDER_BY)}")
        where, params = self._where(kind=kind, query=query, tags=tags, folder=folder)
        total = self._rows(f"SELECT COUNT(*) FROM files f WHERE {where}", params)[0][0]
        ids = [
            r[0]
            for r in self._rows(
                f"SELECT f.file_id FROM files f WHERE {where} "
                f"ORDER BY {_ORDER_BY[sort]} LIMIT ? OFFSET ?",
                [*params, limit, offset],
            )
        ]
        items = self._items(ids)
        return self._noted(_page("samples", [items[i] for i in ids], total, offset))

    def list_tags(
        self,
        *,
        query: str | None = None,
        folder: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Tags with how many samples a search for that full tag name finds."""
        limit, offset = _page_bounds(limit, offset)
        where, params = self._where(folder=folder, show_hidden=True)
        shown = "1" if folder and folder.strip() else "f.flags & 1"
        visible: defaultdict[int, set[int]] = defaultdict(set)
        hidden: defaultdict[int, set[int]] = defaultdict(set)
        for tag_id, file_id, listed in self._rows(
            f"SELECT k.keyw_id, f.file_id, {shown} FROM files f "
            f"JOIN keywords k ON k.file_id = f.file_id WHERE {where}",
            params,
        ):
            (visible if listed else hidden)[tag_id].add(file_id)

        wanted = (query or "").casefold()
        counted: list[dict[str, Any]] = []
        for tag in self._tags():
            if wanted not in tag.name.casefold():
                continue
            files = set[int]().union(*(visible[i] for i in tag.ids if i in visible))
            if tag.is_impulse_response:
                files = files.union(*(hidden[i] for i in tag.ids if i in hidden))
            if files:
                counted.append({"tag": tag.name, "samples": len(files)})
        counted.sort(key=lambda t: (-t["samples"], t["tag"]))
        return self._noted(_page("tags", counted[offset : offset + limit], len(counted), offset))

    def similar(
        self,
        path: str,
        *,
        tags: Sequence[str] | None = None,
        folder: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict[str, Any]:
        limit, offset = _page_bounds(limit, offset)
        seed_id = self.find_path(path)
        stale = f". {self._note}" if self._note else ""
        if seed_id is None:
            raise LibraryError(
                f"'{path}' is not in Live's library, so Live has no analysis of its sound. Give "
                "the absolute path of a sample in a folder that Live's browser lists" + stale
            )
        seed = self._rows("SELECT hash, data FROM fe_values WHERE file_id = ?", [seed_id])
        if not seed:
            raise LibraryError(f"Live has not analyzed the sound of '{path}'" + stale)
        seed_hash, seed_data = seed[0]
        seed_vector = _decode(seed_data)
        if seed_vector is None:
            raise _unknown_format(seed_data)

        where, params = self._where(tags=tags, folder=folder)
        # Copies of one sound would crowd the list: each is listed once, the seed's never.
        seen = {seed_hash}
        ranked: list[tuple[float, int]] = []
        skipped = 0
        for file_id, sound, data in self._rows(
            "SELECT f.file_id, v.hash, v.data FROM files f JOIN fe_values v ON v.file_id = f.file_id "
            f"WHERE {where} ORDER BY f.file_id",
            params,
        ):
            if sound in seen:
                continue
            vector = _decode(data)
            if vector is None:
                skipped += 1
                continue
            seen.add(sound)
            ranked.append((math.dist(seed_vector, vector), file_id))
        ranked.sort()
        shown = ranked[offset : offset + limit]
        items = self._items([i for _, i in shown])
        samples = [{**items[i], "distance": round(d, 3)} for d, i in shown]
        result = _page("samples", samples, len(ranked), offset)
        if skipped:
            result["skipped_unknown_format"] = skipped
        return self._noted(result)

    def duplicates(
        self,
        *,
        query: str | None = None,
        tags: Sequence[str] | None = None,
        folder: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict[str, Any]:
        limit, offset = _page_bounds(limit, offset)
        where, params = self._where(query=query, tags=tags, folder=folder)
        by_sound: defaultdict[int, list[int]] = defaultdict(list)
        compared = 0
        unknown: list[object] = []
        for file_id, sound, data in self._rows(
            "SELECT f.file_id, v.hash, v.data FROM files f JOIN fe_values v ON v.file_id = f.file_id "
            f"WHERE {where} ORDER BY f.file_id",
            params,
        ):
            if _decode(data) is None:
                unknown.append(data)
                continue
            compared += 1
            by_sound[sound].append(file_id)
        if unknown and not compared:
            raise _unknown_format(unknown[0])
        # Stable sort: equal sizes stay in the database's order, so pages never overlap.
        groups = sorted((g for g in by_sound.values() if len(g) > 1), key=len, reverse=True)
        shown = groups[offset : offset + limit]
        described: list[dict[str, Any]] = []
        for group in shown:
            items = self._items(group)
            members = [items[i] for i in group]
            entry: dict[str, Any] = {"count": len(group), "samples": members}
            if not any("missing" in m for m in members):
                entry["identical_files"] = _all_identical([Path(m["path"]) for m in members])
            described.append(entry)
        result = _page("groups", described, len(groups), offset)
        result["compared"] = compared
        if unknown:
            result["skipped_unknown_format"] = len(unknown)
        return self._noted(result)


@contextmanager
def open_library() -> Generator[Library]:
    """Open the database for one request. Never locks or writes it."""
    database = find_database()
    note = staleness_note(database)
    db: sqlite3.Connection | None = None
    try:
        # as_uri percent-encodes the path, so "?" and "#" in it are safe.
        db = sqlite3.connect(f"{database.absolute().as_uri()}?mode=ro&immutable=1", uri=True)
        yield Library(db, note)
    except sqlite3.Error as e:
        raise LibraryError(
            f"Could not read Live's library database ({e}). If Live was writing to it, try again; "
            "otherwise this version of Live may store its library differently"
        ) from e
    finally:
        if db is not None:
            db.close()
