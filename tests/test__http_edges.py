"""``_http`` behavior surviving mutants showed no test observed (#96).

mutmut 3.8.1 over ``plant_genomics_mcp._http``, re-run locally 2026-12-04: a
cursor field checked after one the cursor lacks, a zero offset, the 512-byte
window and BOM strip of the interposed-HTML check, a Retry-After of 0 or under
a second, and the length an upstream's text is cut to in each message could
each change with every test green.
"""

from __future__ import annotations

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import _http
from plant_genomics_mcp.errors import (
    InvalidArguments,
    PlantGenomicsError,
    UpstreamUnavailableError,
)
from tests.test__http import _record_sleeps

# ---------- decode_cursor ----------


def test_every_named_field_is_checked_even_after_one_the_cursor_lacks() -> None:
    forged = _http.encode_cursor("t", {}, {"b": "x"})
    with pytest.raises(InvalidArguments, match="cursor is not one this server issued"):
        _http.decode_cursor("t", {}, forged, fields={"a": int, "b": int})
    # Positive control: the same cursor with an int is read.
    good = _http.encode_cursor("t", {}, {"b": 3})
    assert _http.decode_cursor("t", {}, good, fields={"a": int, "b": int}) == {"b": 3}


def test_an_offset_of_zero_is_a_position_and_a_negative_one_is_not() -> None:
    zero = _http.encode_cursor("t", {}, {"offset": 0})
    assert _http.decode_cursor("t", {}, zero, fields={"offset": int}) == {"offset": 0}
    negative = _http.encode_cursor("t", {}, {"offset": -1})
    with pytest.raises(InvalidArguments):
        _http.decode_cursor("t", {}, negative, fields={"offset": int})


# ---------- _is_interposed_html ----------


def _resp(body: bytes) -> httpx.Response:
    return httpx.Response(200, content=body)


def test_html_is_recognised_within_the_first_512_bytes_only() -> None:
    # "<html" ends at byte 512: seen.
    assert _http._is_interposed_html(_resp(b" " * 507 + b"<html><body>"))
    # One byte later it ends at 513, past the window: not seen.
    assert not _http._is_interposed_html(_resp(b" " * 508 + b"<html><body>"))


def test_only_a_byte_order_mark_is_stripped_before_the_html_check() -> None:
    assert _http._is_interposed_html(_resp(b"\xef\xbb\xbf<!DOCTYPE html><html>"))
    assert not _http._is_interposed_html(_resp(b"XX<html>"))


# ---------- request_with_retry ----------


@pytest.mark.asyncio
@pytest.mark.parametrize(("header", "expected"), [("0", 0.0), ("0.5", 0.5)])
async def test_a_retry_after_of_zero_or_under_a_second_is_honoured(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch, header: str, expected: float
) -> None:
    sleeps = _record_sleeps(monkeypatch)
    url = "https://example.test/retry-after-small"
    httpx_mock.add_response(url=url, status_code=503, headers={"Retry-After": header})
    httpx_mock.add_response(url=url, json={"ok": True})
    async with httpx.AsyncClient() as client:
        resp = await _http.request_with_retry(client, "GET", url, service="example")
    assert resp.json() == {"ok": True}
    assert sleeps == [expected]


@pytest.mark.asyncio
async def test_a_403_message_carries_the_first_200_characters_of_the_body(
    httpx_mock: HTTPXMock,
) -> None:
    url = "https://example.test/forbidden"
    httpx_mock.add_response(url=url, status_code=403, text="a" * 300)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as err:
            await _http.request_with_retry(client, "GET", url, service="example")
    assert str(err.value).endswith("example → HTTP 403: " + "a" * 200)
    # Positive control: a short body is quoted whole.
    httpx_mock.add_response(url=url, status_code=403, text="short")
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError, match="example → HTTP 403: short$"):
            await _http.request_with_retry(client, "GET", url, service="example")
    # And the same URL answering 200 is returned, not refused.
    httpx_mock.add_response(url=url, json={"ok": True})
    async with httpx.AsyncClient() as client:
        assert (
            await _http.request_with_retry(client, "GET", url, service="example")
        ).status_code == 200


@pytest.mark.asyncio
async def test_an_exhausted_404_message_carries_the_first_200_characters_of_the_body(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    _record_sleeps(monkeypatch)
    url = "https://example.test/gone"
    httpx_mock.add_response(url=url, status_code=404, text="b " * 150, is_reusable=True)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as err:
            await _http.request_with_retry(client, "GET", url, service="example")
    # Whitespace is collapsed first, then the text is cut to 200 characters.
    collapsed = " ".join(("b " * 150).split())
    assert str(err.value).endswith(f"(HTTP 404: {collapsed[:200]})")
    assert len(collapsed) > 200
    # Positive control: a short body is quoted whole.
    httpx_mock.reset()
    httpx_mock.add_response(url=url, status_code=404, text="short", is_reusable=True)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError, match=r"\(HTTP 404: short\)$"):
            await _http.request_with_retry(client, "GET", url, service="example")
    # And the same URL answering 200 is returned, not refused.
    httpx_mock.reset()
    httpx_mock.add_response(url=url, json={"ok": True})
    async with httpx.AsyncClient() as client:
        assert (
            await _http.request_with_retry(client, "GET", url, service="example")
        ).status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [520, 521, 522, 523, 524, 525, 526, 530])
async def test_a_cloudflare_origin_error_is_retried_then_reads_as_an_outage(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    """MaizeGDB down behind Cloudflare answered 522 and 523 in the 2026-12-21
    live nightly; untyped and not retried, both read as regressions."""
    sleeps = _record_sleeps(monkeypatch)
    url = "https://example.test/origin-down"
    page = "<!doctype html><title>temporarily unavailable</title>"
    httpx_mock.add_response(url=url, status_code=status, text=page, is_reusable=True)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as err:
            await _http.request_with_retry(client, "GET", url, service="example")
    assert str(err.value).endswith(f"example exhausted 3 retries (last HTTP {status})")
    assert err.value.status == status
    assert sleeps == [1.0, 2.0]
    # Positive control: an origin back on the second try is an answer.
    httpx_mock.reset()
    httpx_mock.add_response(url=url, status_code=status, text=page)
    httpx_mock.add_response(url=url, json={"ok": True})
    async with httpx.AsyncClient() as client:
        resp = await _http.request_with_retry(client, "GET", url, service="example")
    assert resp.json() == {"ok": True}
    # A 5xx that is no outage is still refused on the first answer.
    httpx_mock.reset()
    httpx_mock.add_response(url=url, status_code=501, text="not implemented")
    async with httpx.AsyncClient() as client:
        with pytest.raises(PlantGenomicsError, match="example → HTTP 501") as other:
            await _http.request_with_retry(client, "GET", url, service="example")
    assert not isinstance(other.value, UpstreamUnavailableError)


# ---------- messages that quote a body or an error ----------


def test_a_read_fault_is_named_with_its_first_160_characters() -> None:
    assert _http._fault(ValueError("x" * 300)) == "ValueError: " + "x" * 160


def test_a_shape_refusal_quotes_the_body_up_to_its_cap() -> None:
    body = {"k": "y" * 300}
    with pytest.raises(_http.UnreadableBody) as count_err:
        _http.expect_count("count")(body)
    assert count_err.value.args[0] == "no integer 'count' in " + str(body)[:200]
    with pytest.raises(_http.UnreadableBody) as fields_err:
        _http.expect_fields(results=list)(body)
    assert fields_err.value.args[0] == "no list 'results' in " + str(body)[:120]
    # Positive control: bodies with the count and the field pass.
    assert _http.expect_count("count")({"count": 1}) == {"count": 1}
    assert _http.expect_fields(results=list)({"results": []}) == {"results": []}


# ---------- expect_page ----------


def test_a_page_shape_checks_the_count_then_names_the_rows_key_it_refuses() -> None:
    """AraGWAS and InterPro build their page shape at import, so mutmut's
    trampoline never ran ``expect_page`` under a mutant (#96: 8 survivors).
    Calling it here, at test time, is what lets a test see it."""
    page = _http.expect_page("count", "results")
    # Positive control: a page with an integer count and object rows is read.
    good = {"count": 2, "results": [{"a": 1}, {}]}
    assert page(good) is good
    assert page({"count": 0, "results": []}) == {"count": 0, "results": []}
    cases: list[tuple[object, str]] = [
        ({"results": []}, "no integer 'count' in {'results': []}"),
        ([], "list, not an object"),
        ({"count": 1}, "'results': NoneType, not a list"),
        ({"count": 1, "results": {"a": 1}}, "'results': dict, not a list"),
        ({"count": 2, "results": [{}, "x"]}, "'results': row 1 is str, not an object"),
    ]
    for value, detail in cases:
        with pytest.raises(_http.UnreadableBody) as err:
            page(value)
        assert err.value.args == (detail,)
