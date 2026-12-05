"""split_requests: pipelined requests on the main-thread server's sockets."""

import pytest

from AbletonMCP_Remote_Script._protocol import split_requests


def test_two_whole_requests_and_a_partial_one():
    requests, rest = split_requests(b'{"a":1}{"b":2} {"c":')
    assert requests == [{"a": 1}, {"b": 2}]
    assert rest == b'{"c":'


def test_empty_and_whitespace():
    assert split_requests(b"") == ([], b"")
    assert split_requests(b"  \n") == ([], b"")


def test_multibyte_character_cut_at_the_end_waits():
    whole = '{"n":"ñ"}'.encode()
    requests, rest = split_requests(whole[:-3])  # cut inside "ñ"
    assert requests == []
    assert rest == whole[:-3]
    assert split_requests(whole) == ([{"n": "ñ"}], b"")


def test_non_ascii_after_a_request_keeps_its_bytes():
    requests, rest = split_requests('{"a":1}{"n":"ñ'.encode())
    assert requests == [{"a": 1}]
    assert rest == '{"n":"ñ'.encode()


@pytest.mark.parametrize("bad", [b"[1]", b'{"a":}', b"x", b'{"a":1}]'])
def test_bytes_that_can_never_be_a_request_raise(bad):
    with pytest.raises((ValueError, TypeError)):
        split_requests(bad)
