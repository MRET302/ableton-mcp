"""Searching the sample library by name, tag, folder and sound.

These read the database behind Live's browser (:mod:`..library`) and send
nothing to Live, so they work while it is closed too.
"""

from typing import Any

from mcp.server.mcpserver import Context

from ..app import tool
from ..library import Kind, Sort, open_library


@tool()
def search_samples(
    ctx: Context,
    query: str | None = None,
    tags: list[str] | None = None,
    kind: Kind = "audio",
    folder: str | None = None,
    sort: Sort = "most_used",
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """
    Search the library in Live's browser by name, tag, kind and folder. Unlike
    search_browser it knows Live's tags and returns file paths: pass an audio
    file's path to load_sample_file, create_audio_clip or find_similar_samples.
    Filters combine; `total` counts every match.

    Parameters:
    - query: Words that must all be in the file name, in any order and case;
      * matches anything
    - tags: Tags the file must all have, e.g. ["Kick", "Analog"]. A category
      ("Drums") matches every tag under it. list_sample_tags lists them.
    - kind: "audio" (default), "midi", "clip" (Live clips), "preset", "rack",
      "groove", "live_set", "max_device" or "any"
    - folder: Only files at any depth in this folder: an absolute path, or a
      path from a place in the browser ("User Library/Samples", a pack's name)
    - sort: "most_used" (default), "newest" or "name"
    - limit: Results per page, at most 200
    - offset: Where the page starts; pass the last result's next_offset

    A file marked `missing` is in Live's database but no longer on disk.
    """
    with open_library() as library:
        return library.search(
            query=query,
            tags=tags,
            kind=kind,
            folder=folder,
            sort=sort,
            limit=limit,
            offset=offset,
        )


@tool()
def list_sample_tags(
    ctx: Context,
    query: str | None = None,
    folder: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """
    List the tags in Live's browser that audio samples carry, most used first,
    with how many samples each finds. Tags are written with their category
    ("Drums/Snare/Rim"); the other sample tools take that or just "Rim".

    Parameters:
    - query: Only tags whose name or category contains this text
    - folder: Only count samples in this folder (as in search_samples)
    - limit: Tags per page, at most 200
    - offset: Where the page starts; pass the last result's next_offset
    """
    with open_library() as library:
        return library.list_tags(query=query, folder=folder, limit=limit, offset=offset)


@tool()
def find_similar_samples(
    ctx: Context,
    file_path: str,
    tags: list[str] | None = None,
    folder: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> dict[str, Any]:
    """
    Find library samples that sound like a given one, nearest first, using the
    sound analysis Live stores for its own similarity search. Each result has a
    `distance` (0 = the same sound; only the order and relative size mean
    anything). Copies of one sound are listed once, and the sample's own copies
    are left out. Fails for a file Live hasn't indexed and analyzed.

    Parameters:
    - file_path: Absolute path of the sample to match
    - tags: Only samples with all these tags (as in search_samples)
    - folder: Only samples in this folder (as in search_samples)
    - limit: Results per page, at most 200
    - offset: Where the page starts; pass the last result's next_offset
    """
    with open_library() as library:
        return library.similar(file_path, tags=tags, folder=folder, limit=limit, offset=offset)


@tool()
def find_duplicate_samples(
    ctx: Context,
    query: str | None = None,
    tags: list[str] | None = None,
    folder: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> dict[str, Any]:
    """
    Find groups of library samples whose sound analysis in Live is the same,
    largest groups first. `identical_files` says whether a group's files are
    byte for byte the same, so only then are they surely copies. When it is
    false they are often variations of one sound (a longer tail, more drive);
    don't delete or swap them without listening. Only samples Live has
    analyzed are compared (`compared` counts them).

    Parameters:
    - query: Only samples with all these words in the name (as in search_samples)
    - tags: Only samples with all these tags (as in search_samples)
    - folder: Only samples in this folder (as in search_samples)
    - limit: Groups per page, at most 200
    - offset: Where the page starts; pass the last result's next_offset
    """
    with open_library() as library:
        return library.duplicates(query=query, tags=tags, folder=folder, limit=limit, offset=offset)
