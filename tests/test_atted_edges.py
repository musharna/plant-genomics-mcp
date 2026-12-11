"""ATTED-II behavior surviving mutants showed no test observed (#96).

mutmut 3.8.1 over ``plant_genomics_mcp.atted``, re-run locally 2026-12-04: a
neighbour whose ``other_id`` is empty or a bare string, a ``result_set`` that
is an object beside an error, ``top_n`` below 2, the not-in-release message
and the backend named in a refused locus could each change with every test
green.
"""

from __future__ import annotations

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import __version__, atted
from plant_genomics_mcp.errors import NotFoundError, UpstreamUnavailableError

_URL = "https://atted.jp/api5/?gene=AT1G01010&topN=25&db=Ath-u.c4-0"
_ROW = {"gene": 842367, "other_id": ["At4g36990"], "z": 4.58}
_OK = {"result_set": [{"type": "z", "results": [_ROW]}]}


def test_a_neighbour_without_a_listed_locus_has_none() -> None:
    assert atted._normalize({"gene": 1, "other_id": [], "z": 1.0})["locus"] is None
    assert atted._normalize({"gene": 1, "other_id": "At4g36990", "z": 1.0})["locus"] is None
    # Positive control: a listed locus is read, recased.
    assert atted._normalize(_ROW)["locus"] == "AT4G36990"


@pytest.mark.asyncio
async def test_a_result_set_that_is_an_object_is_refused_even_beside_an_error(
    httpx_mock: HTTPXMock,
) -> None:
    body = {"result_set": {"0": _ROW}, "error": "partial"}
    httpx_mock.add_response(url=_URL, json=body, is_reusable=True)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError, match="result_set is dict, not a list"):
            await atted.lookup_coexpression(client, "AT1G01010", organism="arabidopsis")
    httpx_mock.reset()
    httpx_mock.add_response(url=_URL, json=_OK)
    async with httpx.AsyncClient() as client:
        out = await atted.lookup_coexpression(client, "AT1G01010", organism="arabidopsis")
    assert out["neighbors"][0]["locus"] == "AT4G36990"


@pytest.mark.asyncio
@pytest.mark.parametrize("top_n", [0, 1])
async def test_top_n_below_two_asks_for_one(httpx_mock: HTTPXMock, top_n: int) -> None:
    httpx_mock.add_response(url=_URL.replace("topN=25", "topN=1"), json=_OK)
    async with httpx.AsyncClient() as client:
        out = await atted.lookup_coexpression(
            client, "AT1G01010", organism="arabidopsis", top_n=top_n
        )
    assert out["returned"] == 1


@pytest.mark.asyncio
async def test_a_gene_outside_the_release_is_named_with_the_release(
    httpx_mock: HTTPXMock,
) -> None:
    message = (
        r"^\[NotFoundError\] ATTED-II: AT1G01010 is not in the Ath-u\.c4-0 co-expression "
        r"release \(no neighbour ranking exists for it there\)$"
    )
    httpx_mock.add_response(url=_URL, json={"result_set": []})
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError, match=message):
            await atted.lookup_coexpression(client, "AT1G01010", organism="arabidopsis")
    atted._CACHE.clear()
    httpx_mock.add_response(url=_URL, json={"result_set": [{"type": "z", "results": []}]})
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError, match=message):
            await atted.lookup_coexpression(client, "AT1G01010", organism="arabidopsis")
    # Positive control: with a ranking, it answers.
    atted._CACHE.clear()
    httpx_mock.add_response(url=_URL, json=_OK)
    async with httpx.AsyncClient() as client:
        out = await atted.lookup_coexpression(client, "AT1G01010", organism="arabidopsis")
    assert out["returned"] == 1


@pytest.mark.asyncio
async def test_an_invalid_locus_is_refused_in_atteds_name(httpx_mock: HTTPXMock) -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError, match=r"^\[NotFoundError\] ATTED-II: invalid locus"):
            await atted.lookup_coexpression(client, "AT1G01010<x>", organism="arabidopsis")
    assert httpx_mock.get_requests() == []
    httpx_mock.add_response(url=_URL, json=_OK)
    async with httpx.AsyncClient() as client:
        out = await atted.lookup_coexpression(client, "AT1G01010", organism="arabidopsis")
    assert out["locus"] == "AT1G01010"


@pytest.mark.asyncio
async def test_the_request_names_this_server_as_its_user_agent(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_URL, json=_OK)
    async with httpx.AsyncClient() as client:
        await atted.lookup_coexpression(client, "AT1G01010", organism="arabidopsis")
    (req,) = httpx_mock.get_requests()
    assert req.method == "GET"
    assert req.headers["User-Agent"] == f"plant-genomics-mcp/{__version__}"
    assert req.headers["Accept"] == "application/json"


@pytest.mark.asyncio
async def test_an_answer_with_neither_result_set_nor_error_quotes_120_chars_of_it(
    httpx_mock: HTTPXMock,
) -> None:
    # str(body) opens with the 10 chars "{'note': '", so [:120] ends on the
    # last "a" and one more char would show the "b".
    body = {"note": "a" * 110 + "bcdefghij"}
    httpx_mock.add_response(url=_URL, json=body, is_reusable=True)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as refused:
            await atted.lookup_coexpression(client, "AT1G01010", organism="arabidopsis")
    assert str(refused.value) == (
        "[UpstreamUnavailableError] ATTED-II /api5/ answered 200 twice without a readable "
        "result (neither a result_set nor an error in {'note': '" + "a" * 110 + "); "
        "this is not a count of zero"
    )
    # Positive control: an answer with its result_set is read.
    httpx_mock.reset()
    httpx_mock.add_response(url=_URL, json=_OK)
    async with httpx.AsyncClient() as client:
        out = await atted.lookup_coexpression(client, "AT1G01010", organism="arabidopsis")
    assert out["returned"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("score_type", ["", 7], ids=["empty", "not-a-string"])
async def test_an_empty_or_non_string_score_type_is_refused_as_no_score_type(
    httpx_mock: HTTPXMock, score_type: object
) -> None:
    """Either half of the check alone refuses; under ``and`` both passed, and
    the row check then failed naming a score key no row could carry."""
    bad = {"result_set": [{"type": score_type, "results": [_ROW]}]}
    httpx_mock.add_response(url=_URL, json=bad, is_reusable=True)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as refused:
            await atted.lookup_coexpression(client, "AT1G01010", organism="arabidopsis")
    assert str(refused.value) == (
        "[UpstreamUnavailableError] ATTED-II /api5/ answered 200 twice without a readable "
        f"result (result_set[0] declares no score type (type={score_type!r})); "
        "this is not a count of zero"
    )
    # Positive control: a declared score type is read.
    httpx_mock.reset()
    httpx_mock.add_response(url=_URL, json=_OK)
    async with httpx.AsyncClient() as client:
        out = await atted.lookup_coexpression(client, "AT1G01010", organism="arabidopsis")
    assert out["score_type"] == "z"
    assert out["neighbors"][0]["score"] == 4.58
