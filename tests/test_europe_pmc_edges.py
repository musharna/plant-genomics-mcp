"""Europe PMC edges the mutation run (#96) found unread.

A refusal's text is the caller's only account of what Europe PMC sent, so each
is pinned whole, next to the readable page the same client is then answered.
"""

from __future__ import annotations

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import europe_pmc
from plant_genomics_mcp.errors import NotFoundError, UpstreamUnavailableError
from tests.test_europe_pmc import _AT1G01010_URL, _LIVE_HIT

_GOOD = {"hitCount": 1, "resultList": {"result": [_LIVE_HIT]}}
# Past the 120 characters a refusal quotes, so the cut is visible.
_PAD = "p" * 200


def _refusal(problem: str) -> str:
    return (
        "[UpstreamUnavailableError] Europe PMC /search answered 200 twice without a "
        f"readable result ({problem}); this is not a count of zero"
    )


@pytest.mark.parametrize(
    ("body", "problem"),
    [
        ([1], "non-dict payload: list"),
        (
            {"hitCount": "3", "pad": _PAD},
            f"no integer hitCount in {str({'hitCount': '3', 'pad': _PAD})[:120]}",
        ),
        # No resultList at all: refused as unreadable, not an AttributeError.
        ({"hitCount": 1}, "no resultList.result list in {'hitCount': 1}"),
        (
            {"hitCount": 1, "resultList": {"result": "x"}, "pad": _PAD},
            "no resultList.result list in "
            + str({"hitCount": 1, "resultList": {"result": "x"}, "pad": _PAD})[:120],
        ),
    ],
)
@pytest.mark.asyncio
async def test_an_unreadable_search_body_is_refused_saying_what_it_was(
    httpx_mock: HTTPXMock, body: object, problem: str
) -> None:
    httpx_mock.add_response(url=_AT1G01010_URL, json=body)
    httpx_mock.add_response(url=_AT1G01010_URL, json=body)
    httpx_mock.add_response(url=_AT1G01010_URL, json=_GOOD)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as err:
            await europe_pmc.lookup_locus(client, "AT1G01010")
        good = await europe_pmc.lookup_locus(client, "AT1G01010")
    assert str(err.value) == _refusal(problem)
    assert good["hitCount"] == 1 and good["hits"][0]["pmid"] == "38318967"


@pytest.mark.parametrize("flag", ["isOpenAccess", "hasPDF"])
@pytest.mark.asyncio
async def test_a_flag_that_is_neither_y_nor_n_is_refused_by_name(
    httpx_mock: HTTPXMock, flag: str
) -> None:
    bad = {"hitCount": 1, "resultList": {"result": [{**_LIVE_HIT, flag: "maybe"}]}}
    httpx_mock.add_response(url=_AT1G01010_URL, json=bad)
    httpx_mock.add_response(url=_AT1G01010_URL, json=bad)
    httpx_mock.add_response(url=_AT1G01010_URL, json=_GOOD)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as err:
            await europe_pmc.lookup_locus(client, "AT1G01010")
        good = await europe_pmc.lookup_locus(client, "AT1G01010")
    assert str(err.value) == _refusal(f"Europe PMC {flag} is neither 'Y' nor 'N': 'maybe'")
    assert (good["hits"][0]["isOpenAccess"], good["hits"][0]["hasPDF"]) == (True, True)


@pytest.mark.parametrize(("mark", "paged"), [("", False), ("AoE=", True)])
@pytest.mark.asyncio
async def test_an_empty_cursor_mark_ends_the_paging(
    httpx_mock: HTTPXMock, mark: str, paged: bool
) -> None:
    """Hits remain (50 > 1), so only the mark decides; an empty one is no next page."""
    httpx_mock.add_response(
        url=_AT1G01010_URL,
        json={"hitCount": 50, "nextCursorMark": mark, "resultList": {"result": [_LIVE_HIT]}},
    )
    async with httpx.AsyncClient() as client:
        out = await europe_pmc.lookup_locus(client, "AT1G01010")
    assert (out["next_cursor"] is not None) is paged, out["next_cursor"]


@pytest.mark.asyncio
async def test_a_size_below_one_asks_for_one(httpx_mock: HTTPXMock) -> None:
    one = _AT1G01010_URL.replace("pageSize=10", "pageSize=1")
    assert one != _AT1G01010_URL
    httpx_mock.add_response(url=one, json=_GOOD)
    async with httpx.AsyncClient() as client:
        out = await europe_pmc.lookup_locus(client, "AT1G01010", size=0)
    assert out["hitCount"] == 1


@pytest.mark.asyncio
async def test_an_invalid_locus_is_refused_naming_europe_pmc(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_AT1G01010_URL, json=_GOOD)
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError) as err:
            await europe_pmc.lookup_locus(client, "AT1G 01010")
        good = await europe_pmc.lookup_locus(client, "AT1G01010")
    assert str(err.value) == (
        "[NotFoundError] Europe PMC: invalid locus 'AT1G 01010' (must match ^[A-Za-z0-9._-]+\\Z)"
    )
    assert good["hitCount"] == 1
