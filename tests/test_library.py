"""The sample-library tools against a small database with Live's schema."""

import asyncio
import os
import sqlite3
import struct
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from MCP_Server import library
from MCP_Server import tools as _tools  # noqa: F401  (registers the tools)
from MCP_Server.app import mcp
from MCP_Server.library import LibraryError, open_library

SCHEMA = """
CREATE TABLE files (file_id INTEGER PRIMARY KEY, parent_id INTEGER, file_type INTEGER,
  file_kind INTEGER DEFAULT 0, mod_date INTEGER DEFAULT 0, name TEXT,
  use_count INTEGER DEFAULT 0, place_id INTEGER NOT NULL DEFAULT 0, flags INTEGER DEFAULT 1027);
CREATE TABLE ancestors (file_id INTEGER, ancestor_id INTEGER);
CREATE TABLE places (file_id INTEGER, folder_kind INTEGER, name TEXT);
CREATE TABLE keywords (file_id INTEGER, keyw_id INTEGER);
CREATE TABLE fe_values (file_id INTEGER, data BLOB, hash INTEGER);
"""


def vector(first: float, version: int = 18) -> bytes:
    return struct.pack("<III64f", version, 64, 0, first, *[1.0] * 63)


class Builder:
    """Writes the fixture database, and the files it lists under ``root``."""

    def __init__(self, database: Path, root: Path) -> None:
        self.database = database
        self.root = root
        self.db = sqlite3.connect(database)
        self.db.executescript(SCHEMA)
        self.next_id = 1
        self.parents: dict[int, int] = {}

    def add(self, parent: int, name: str, code: str = "fldr", kind: int = 512, **cols) -> int:
        file_id = self.next_id
        self.next_id += 1
        self.parents[file_id] = parent
        row = {
            "file_id": file_id,
            "parent_id": parent,
            "name": name,
            "file_type": int.from_bytes(code.encode(), "big"),
            "file_kind": kind,
            **cols,
        }
        self.db.execute(
            f"INSERT INTO files ({','.join(row)}) VALUES ({','.join('?' * len(row))})",
            list(row.values()),
        )
        while parent:
            self.db.execute("INSERT INTO ancestors VALUES (?, ?)", (file_id, parent))
            parent = self.parents[parent]
        return file_id

    def folders(self, path: Path) -> int:
        current = self.add(0, "/")
        for part in path.parts[1:]:
            current = self.add(current, part)
        return current

    def tag(self, parent: int, name: str) -> int:
        return self.add(parent, name, "keyw", 0)

    def sample(self, parent, name, place, *, tags=(), sound=None, content=b"x", version=18, **cols):
        file_id = self.add(parent, name, "wav-", 4, place_id=place, **cols)
        self.db.executemany("INSERT INTO keywords VALUES (?, ?)", [(file_id, t) for t in tags])
        if sound is not None:
            self.db.execute(
                "INSERT INTO fe_values VALUES (?, ?, ?)",
                (file_id, vector(sound, version), int(sound * 1000) - 2**62),
            )
        if content is not None:
            names = [name.replace("/", ":")]
            while parent and parent != self.top:
                names.append(
                    self.db.execute("SELECT name FROM files WHERE file_id=?", (parent,)).fetchone()[
                        0
                    ]
                )
                parent = self.parents[parent]
            path = self.root.joinpath(*reversed(names))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        return file_id

    top = 0


@pytest.fixture
def lib(tmp_path, monkeypatch) -> Builder:
    folder = tmp_path / "Live Database"
    folder.mkdir()
    root = (tmp_path / "disk").resolve()
    root.mkdir()
    monkeypatch.setenv(library.DATABASE_DIR_ENV, str(folder))
    b = Builder(folder / "Live-files-12300.db", root)
    b.top = b.folders(root)
    user = b.add(b.top, "User Library")
    b.db.execute("INSERT INTO places VALUES (?, 1, 'User Library')", (user,))
    drums = b.add(user, "Drums")
    deep = b.add(drums, "Deep")
    other = b.add(b.top, "Other Live")  # in no place: the browser doesn't list it

    tags = b.add(0, "<keywords>")
    t_drums = b.tag(tags, "Drums")
    kick = b.tag(t_drums, "Kick")
    t_type = b.tag(tags, "Type")
    shot = b.tag(t_type, "One Shot")
    ir = b.tag(t_type, "Impulse Response")
    b.tag(tags, "Unused")

    b.sample(drums, "Kick Deep 808.wav", user, tags=[kick, shot], sound=0.0, use_count=3)
    b.sample(drums, "Kick Hard.wav", user, tags=[kick], sound=5.0, mod_date=9)
    b.sample(deep, "Sub 100%.wav", user, tags=[t_drums], sound=2.0)
    b.sample(deep, "Kick copy.wav", user, tags=[kick], sound=0.0)
    b.sample(deep, "Hard longer.wav", user, sound=5.0, content=b"xx")
    b.sample(user, "Gone.wav", user, sound=8.0, content=None)
    b.sample(user, "Hall.wav", user, tags=[ir], flags=1026)
    b.sample(other, "Kick elsewhere.wav", 0, tags=[kick], sound=1.0)
    b.add(user, "Kick Rack.adg", "adg-", 32, place_id=user)
    b.db.commit()
    yield b
    b.db.close()


def names(result, key="samples"):
    return [s["name"] for s in result[key]]


def test_search_lists_what_the_browser_lists(lib):
    with open_library() as db:
        result = db.search(sort="name")
    assert names(result) == [
        "Gone.wav",
        "Hard longer.wav",
        "Kick copy.wav",
        "Kick Deep 808.wav",
        "Kick Hard.wav",
        "Sub 100%.wav",
    ]
    assert result["total"] == 6
    assert "next_offset" not in result
    assert "staleness_note" not in result
    by_name = {s["name"]: s for s in result["samples"]}
    kick = by_name["Kick Deep 808.wav"]
    assert kick["path"] == str(lib.root / "User Library/Drums/Kick Deep 808.wav")
    assert Path(kick["path"]).is_file()
    assert kick["tags"] == ["Kick", "One Shot"]
    assert "missing" not in kick
    assert by_name["Gone.wav"]["missing"] is True


def test_search_by_name_tag_kind_and_sort(lib):
    with open_library() as db:
        assert names(db.search(query="808 kick")) == ["Kick Deep 808.wav"]
        assert names(db.search(query="k*hard")) == ["Kick Hard.wav"]
        assert names(db.search(query="100%")) == ["Sub 100%.wav"]
        assert names(db.search(query="_")) == []
        assert names(db.search(tags=["kick", "one shot"])) == ["Kick Deep 808.wav"]
        assert db.search(tags=["Drums"])["total"] == 4  # the category and the tags in it
        assert db.search(tags=["Drums/Kick"])["total"] == 3
        assert names(db.search(tags=["Impulse Response"])) == ["Hall.wav"]
        racks = db.search(kind="rack")["samples"]
        assert [(r["name"], r["kind"]) for r in racks] == [("Kick Rack.adg", "rack")]
        assert db.search(query="kick", kind="any")["total"] == 4
        assert names(db.search(limit=1)) == ["Kick Deep 808.wav"]
        assert names(db.search(sort="newest", limit=1)) == ["Kick Hard.wav"]


def test_folder_is_recursive_and_shows_everything_in_it(lib):
    with open_library() as db:
        assert db.search(folder=str(lib.root / "User Library/Drums"))["total"] == 5
        assert db.search(folder="user library/Drums/Deep/")["total"] == 3
        assert db.search(folder="User Library")["total"] == 7  # Hall.wav too
        assert names(db.search(folder=str(lib.root / "Other Live"))) == ["Kick elsewhere.wav"]
        with pytest.raises(LibraryError, match=r"Folder 'Nope'.*User Library"):
            db.search(folder="Nope")


def test_pages_cover_every_match_once(lib):
    seen, offset = [], 0
    with open_library() as db:
        while offset is not None:
            page = db.search(limit=4, offset=offset)
            assert page["total"] == 6
            seen += names(page)
            offset = page.get("next_offset")
        assert len(seen) == len(set(seen)) == 6
        assert names(db.search(offset=50)) == []
        with pytest.raises(LibraryError, match="limit"):
            db.search(limit=0)
        with pytest.raises(LibraryError, match="offset"):
            db.search(offset=-1)


def test_an_unknown_tag_suggests_close_ones(lib):
    with open_library() as db, pytest.raises(LibraryError, match="No tag 'Kik'.*Kick"):
        db.search(tags=["Kik"])


def test_tag_counts_match_what_a_search_finds(lib):
    with open_library() as db:
        result = db.list_tags()
        counts = {t["tag"]: t["samples"] for t in result["tags"]}
        assert counts["Drums"] == 4
        assert "Unused" not in counts
        for tag, count in counts.items():
            assert db.search(tags=[tag])["total"] == count, tag
        assert [t["tag"] for t in db.list_tags(query="kick")["tags"]] == ["Drums/Kick"]
        first = db.list_tags(limit=1)
        assert first["total"] == len(counts)
        assert first["next_offset"] == 1


def test_similar_ranks_by_distance_and_drops_copies(lib):
    seed = str(lib.root / "User Library/Drums/Kick Deep 808.wav")
    with open_library() as db:
        result = db.similar(seed)
        assert [(s["name"], s["distance"]) for s in result["samples"]] == [
            ("Sub 100%.wav", 2.0),
            ("Kick Hard.wav", 5.0),
            ("Gone.wav", 8.0),
        ]
        assert names(db.similar(seed, tags=["Kick"])) == ["Kick Hard.wav"]
        assert names(db.similar(seed, folder="User Library/Drums/Deep")) == [
            "Sub 100%.wav",
            "Hard longer.wav",
        ]
        page = db.similar(seed, limit=1, offset=1)
        assert (names(page), page["total"], page["next_offset"]) == (["Kick Hard.wav"], 3, 2)


def test_similar_accepts_a_path_through_a_link(lib, tmp_path):
    link = tmp_path / "link"
    link.symlink_to(lib.root / "User Library")
    with open_library() as db:
        assert db.similar(str(link / "Drums/Kick Hard.wav"))["total"] == 3


def test_similar_says_why_a_seed_is_unusable(lib):
    with open_library() as db:
        with pytest.raises(LibraryError, match="not in Live's library"):
            db.similar(str(lib.root / "nope.wav"))
        with pytest.raises(LibraryError, match="not in Live's library"):
            db.similar("Kick Hard.wav")
        with pytest.raises(LibraryError, match="has not analyzed"):
            db.similar(str(lib.root / "User Library/Hall.wav"))


def test_an_unknown_vector_format_is_an_error_not_a_guess(lib):
    lib.sample(lib.top, "New.wav", 0, sound=3.0, version=19)
    lib.db.commit()
    with open_library() as db, pytest.raises(LibraryError, match="version 19, expected 18"):
        db.similar(str(lib.root / "New.wav"))

    lib.db.execute("UPDATE fe_values SET data = ? WHERE hash = ?", (vector(5, 19), 5000 - 2**62))
    lib.db.commit()
    with open_library() as db:
        result = db.similar(str(lib.root / "User Library/Drums/Kick Deep 808.wav"))
        assert result["skipped_unknown_format"] == 2
        assert db.duplicates()["skipped_unknown_format"] == 2

    lib.db.execute("UPDATE fe_values SET data = ?", (vector(5, 19),))
    lib.db.commit()
    with open_library() as db, pytest.raises(LibraryError, match="version 19"):
        db.duplicates()


def test_duplicates_say_whether_the_files_are_identical(lib):
    with open_library() as db:
        result = db.duplicates()
        assert result["total"] == 2
        assert result["compared"] == 6
        assert [(names(g), g["identical_files"]) for g in result["groups"]] == [
            (["Kick Deep 808.wav", "Kick copy.wav"], True),
            (["Kick Hard.wav", "Hard longer.wav"], False),
        ]
        assert db.duplicates(limit=1)["next_offset"] == 1
        assert db.duplicates(folder="User Library/Drums/Deep")["total"] == 0
        assert db.duplicates(query="kick")["total"] == 1


def test_windows_paths(lib):
    drive = lib.add(0, "C:\\")
    folder = lib.add(drive, "Samples")
    lib.sample(folder, "Win.wav", 0, sound=9.0, content=None)
    lib.db.commit()
    with open_library() as db:
        assert db.search(folder="C:\\Samples")["samples"][0]["path"] == "C:/Samples/Win.wav"
        assert db.similar("c:\\samples\\win.wav")["total"] == 4


@pytest.mark.skipif(os.name == "nt", reason="':' can't be in a Windows file name")
def test_a_colon_in_a_file_name(lib):
    lib.sample(lib.top, "Loop 1/2.wav", 0, sound=9.0)  # stored with "/", as Finder shows it
    lib.db.commit()
    path = str(lib.root / "Loop 1:2.wav")
    with open_library() as db:
        item = next(
            s for s in db.search(folder=str(lib.root))["samples"] if s["name"] == "Loop 1/2.wav"
        )
        assert item["path"] == path
        assert "missing" not in item
        assert db.similar(path)["total"] == 4


def test_a_newer_log_adds_a_staleness_note(lib):
    wal = Path(f"{lib.database}-wal")
    wal.write_bytes(b"pending")
    written = lib.database.stat().st_mtime
    os.utime(wal, (written + 60, written + 60))
    with open_library() as db:
        assert "may be missing" in db.search()["staleness_note"]
        with pytest.raises(LibraryError, match="may be missing"):
            db.similar(str(lib.root / "nope.wav"))
    os.utime(wal, (written - 60, written - 60))
    with open_library() as db:
        assert "staleness_note" not in db.search()


def test_the_database_live_wrote_last_wins(lib):
    old = lib.database.with_name("Live-files-99999.db")
    old.write_bytes(b"")
    os.utime(old, (1, 1))
    assert library.find_database() == lib.database


def test_reading_leaves_the_database_untouched(lib):
    before = lib.database.read_bytes()
    listing = sorted(lib.database.parent.iterdir())
    with open_library() as db:
        db.search()
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            db._db.execute("DELETE FROM files")
    assert lib.database.read_bytes() == before
    assert sorted(lib.database.parent.iterdir()) == listing


def test_a_missing_or_foreign_database_is_explained(tmp_path, monkeypatch):
    monkeypatch.setenv(library.DATABASE_DIR_ENV, str(tmp_path / "none"))
    with pytest.raises(ToolError, match="No Live library database"):
        asyncio.run(mcp.call_tool("search_samples", {}))
    monkeypatch.setenv(library.DATABASE_DIR_ENV, str(tmp_path))
    sqlite3.connect(tmp_path / "Live-files-1.db").close()
    with pytest.raises(ToolError, match="Could not read Live's library database"):
        asyncio.run(mcp.call_tool("search_samples", {}))


def test_default_folder_per_platform(monkeypatch):
    monkeypatch.delenv(library.DATABASE_DIR_ENV, raising=False)
    monkeypatch.setattr(library.sys, "platform", "darwin")
    assert library.database_dir().parts[-3:] == (
        "Application Support",
        "Ableton",
        "Live Database",
    )
    monkeypatch.setattr(library.sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", "/local")
    assert library.database_dir() == Path("/local/Ableton/Live Database")
    monkeypatch.setattr(library.sys, "platform", "linux")
    with pytest.raises(LibraryError, match="ABLETON_LIVE_DATABASE_DIR"):
        library.database_dir()


def test_the_tools_are_read_only_and_return_structured_results(lib):
    hints = {t.name: t.annotations for t in asyncio.run(mcp.list_tools())}
    seed = str(lib.root / "User Library/Drums/Kick Hard.wav")
    calls = {
        "search_samples": {"tags": ["Kick"]},
        "list_sample_tags": {},
        "find_similar_samples": {"file_path": seed},
        "find_duplicate_samples": {},
    }
    for name, arguments in calls.items():
        assert hints[name].read_only_hint is True
        assert hints[name].destructive_hint is False
        assert asyncio.run(mcp.call_tool(name, arguments)).structured_content["total"] > 0
