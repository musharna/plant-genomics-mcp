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

from plant_genomics_mcp import _http, atted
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
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _no_sleep(_s: float) -> None:
        return None

    monkeypatch.setattr(_http.asyncio, "sleep", _no_sleep)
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
