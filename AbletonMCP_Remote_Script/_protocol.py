# pyright: strict
"""The wire protocol: where the server listens and how a request is parsed."""

import json
import os
from typing import Any, cast

# Constants for socket communication
DEFAULT_PORT = 9877
# Loopback only by default: anyone who can reach this port can drive Live.
# Set ABLETON_MCP_HOST (e.g. "0.0.0.0") to expose it deliberately.
HOST = os.environ.get("ABLETON_MCP_HOST", "127.0.0.1")
# A single request larger than this is refused and the connection closed.
MAX_REQUEST_BYTES = 16 * 1024 * 1024


def parse_request(buffer: bytes | bytearray) -> dict[str, Any] | None:
    """Parse one request from the bytes received so far.

    Returns the command dict, or None when the buffer is a valid prefix of a
    request that is still arriving. Raises ValueError (TypeError for a JSON
    value that is not an object) when the bytes can never become a valid
    request, so the caller can drop the connection instead of waiting forever.
    """
    if len(buffer) > MAX_REQUEST_BYTES:
        raise ValueError(f"Request exceeds {MAX_REQUEST_BYTES} bytes")
    try:
        text = buffer.decode("utf-8")
    except UnicodeDecodeError as e:
        # Only a sequence cut off at the very end is "still arriving".
        if e.end == len(buffer) and e.reason == "unexpected end of data":
            return None
        raise ValueError("Request is not valid UTF-8")
    try:
        command: object = json.loads(text)
    except ValueError as e:
        msg: str = getattr(e, "msg", "")
        pos: int = getattr(e, "pos", 0)
        if (
            msg.startswith("Unterminated string")
            or pos >= len(text.rstrip())
            # A "\uXXXX" escape cut off by the end of a read.
            or (msg.startswith("Invalid \\uXXXX escape") and pos >= len(text) - 6)
        ):
            return None
        raise ValueError("Malformed request JSON: " + str(e))
    if not isinstance(command, dict):
        raise TypeError("Request must be a JSON object")
    return cast("dict[str, Any]", command)


def may_be_complete(buffer: bytes | bytearray, chunk: bytes | bytearray) -> bool:
    """Whether parsing ``buffer`` (which ends with ``chunk``) is worth trying.

    Parsing on every chunk re-decodes and re-scans everything received so far,
    which is quadratic for a large request. A complete request is a JSON object
    and so ends in "}", so only a chunk ending that way can complete it. Bytes
    that cannot start an object, and an oversized buffer, are parsed at once so
    they are still rejected immediately.
    """
    if len(buffer) > MAX_REQUEST_BYTES or chunk.rstrip()[-1:] == b"}":
        return True
    return bytes(buffer[:64]).lstrip()[:1] not in (b"{", b"")


_DECODER = json.JSONDecoder()
_WHITESPACE = b" \t\r\n"


def split_requests(buffer: bytes | bytearray) -> tuple[list[dict[str, Any]], bytes]:
    """Every complete request at the start of ``buffer``, and the bytes left.

    A client may send the next request before the reply to the previous one
    arrives (pipelining), so one read can hold several JSON objects back to
    back, the last perhaps cut short. The leftover bytes are the start of a
    request still arriving. Raises like :func:`parse_request` on bytes that
    can never become a request.
    """
    if len(buffer) > MAX_REQUEST_BYTES:
        raise ValueError(f"Request exceeds {MAX_REQUEST_BYTES} bytes")
    data = bytes(buffer).lstrip(_WHITESPACE)
    requests: list[dict[str, Any]] = []
    while data:
        if data[:1] != b"{":
            raise ValueError("Malformed request JSON: a request must be a JSON object")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as e:
            if e.end != len(data) or e.reason != "unexpected end of data":
                raise ValueError("Request is not valid UTF-8")
            # A character cut off at the end: decode what precedes it.
            text = data[: e.start].decode("utf-8")
        try:
            value, end = _DECODER.raw_decode(text)
        except ValueError:
            # Not one complete object yet; parse_request tells "still
            # arriving" from "never valid" (and raises for the latter).
            if parse_request(data) is not None:
                raise ValueError("Malformed request JSON")  # complete yet undecodable
            break
        if not isinstance(value, dict):
            raise TypeError("Request must be a JSON object")
        requests.append(cast("dict[str, Any]", value))
        data = text[end:].encode("utf-8").lstrip(_WHITESPACE)
    return requests, data
