"""QuickGO edges the mutation run (#96) found unread."""

from __future__ import annotations

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import quickgo
from plant_genomics_mcp.errors import UpstreamUnavailableError
from tests.test_quickgo import _SEARCH_URL, _SEARCH_URL_NO_TAXON_NAME, _ann

_BASE = "https://www.ebi.ac.uk/QuickGO/services/annotation/search"


def _url(limit: int, page: int | None = None) -> str:
    tail = "" if page is None else f"&page={page}"
    return f"{_BASE}?geneProductId=Q0WV96&limit={limit}&includeFields=goName%2CtaxonName{tail}"


@pytest.mark.asyncio
async def test_a_results_field_that_is_not_a_list_is_refused_naming_its_type(
    httpx_mock: HTTPXMock,
) -> None:
    for url in (_SEARCH_URL, _SEARCH_URL, _SEARCH_URL_NO_TAXON_NAME, _SEARCH_URL_NO_TAXON_NAME):
        httpx_mock.add_response(url=url, json={"numberOfHits": 1, "results": {"goId": "GO:1"}})
    rows = [_ann("GO:0006355", "biological_process")]
    httpx_mock.add_response(url=_SEARCH_URL, json={"numberOfHits": 1, "results": rows})
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as refused:
            await quickgo.lookup_by_uniprot(client, "Q0WV96")
        good = await quickgo.lookup_by_uniprot(client, "Q0WV96")
    assert str(refused.value) == (
        "[UpstreamUnavailableError] QuickGO /annotation/search answered 200 twice without "
        "a readable result (results is not a list: dict); this is not a count of zero"
    )
    assert (good["numberOfHits"], good["returned"]) == (1, 1)


@pytest.mark.asyncio
async def test_a_row_without_an_aspect_skips_only_itself_and_a_missing_name_is_empty(
    httpx_mock: HTTPXMock,
) -> None:
    """The rollup reads past a row it cannot place; a term QuickGO sent with
    no goName is listed with an empty name, not a made-up one."""
    rows = [
        _ann("GO:0000000", "molecular_function", goAspect=None),
        _ann("GO:0003700", "molecular_function"),
        _ann("GO:0006355", "biological_process", goName=None),
    ]
    httpx_mock.add_response(url=_SEARCH_URL, json={"numberOfHits": 3, "results": rows})
    async with httpx.AsyncClient() as client:
        result = await quickgo.lookup_by_uniprot(client, "Q0WV96")
    assert result["by_aspect"] == {
        "molecular_function": [{"goId": "GO:0003700", "goName": "term GO:0003700"}],
        "biological_process": [{"goId": "GO:0006355", "goName": ""}],
    }


@pytest.mark.asyncio
async def test_a_limit_of_one_asks_for_one_and_below_one_is_raised_to_one(
    httpx_mock: HTTPXMock,
) -> None:
    rows = [_ann("GO:0006355", "biological_process")]
    httpx_mock.add_response(url=_url(1), json={"numberOfHits": 4, "results": rows})
    async with httpx.AsyncClient() as client:
        one = await quickgo.lookup_by_uniprot(client, "Q0WV96", limit=1)
        zero = await quickgo.lookup_by_uniprot(client, "Q0WV96", limit=0)
    assert (one["returned"], one["truncated"]) == (1, True)
    assert zero == one
    assert [str(r.url) for r in httpx_mock.get_requests()] == [_url(1)]


@pytest.mark.asyncio
async def test_the_last_page_is_not_flagged_truncated(httpx_mock: HTTPXMock) -> None:
    """Page 2 of 4 hits at 2 per page holds hits 3-4: nothing is left after it."""
    first = [_ann("GO:0006355", "biological_process"), _ann("GO:0005634", "cellular_component")]
    last = [_ann("GO:0003700", "molecular_function"), _ann("GO:0003677", "molecular_function")]
    httpx_mock.add_response(url=_url(2), json={"numberOfHits": 4, "results": first})
    httpx_mock.add_response(url=_url(2, page=2), json={"numberOfHits": 4, "results": last})
    async with httpx.AsyncClient() as client:
        one = await quickgo.lookup_by_uniprot(client, "Q0WV96", limit=2)
        two = await quickgo.lookup_by_uniprot(client, "Q0WV96", limit=2, cursor=one["next_cursor"])
    assert (one["total"], one["returned"], one["truncated"]) == (4, 2, True)
    assert (two["total"], two["returned"], two["truncated"]) == (4, 2, False)
    assert two["next_cursor"] is None


@pytest.mark.asyncio
async def test_the_reason_a_taxon_name_is_missing_is_stated_whole(httpx_mock: HTTPXMock) -> None:
    rows = [_ann("GO:0006355", "biological_process")]
    healthy = f"{_BASE}?geneProductId=P93024&limit=50&includeFields=goName%2CtaxonName"
    httpx_mock.add_response(url=healthy, json={"numberOfHits": 1, "results": rows})
    httpx_mock.add_response(url=_SEARCH_URL, status_code=500)
    httpx_mock.add_response(
        url=_SEARCH_URL_NO_TAXON_NAME, json={"numberOfHits": 1, "results": rows}
    )
    async with httpx.AsyncClient() as client:
        full = await quickgo.lookup_by_uniprot(client, "P93024")
        degraded = await quickgo.lookup_by_uniprot(client, "Q0WV96")
    assert full["taxon_name_missing_because"] is None
    assert degraded["taxon_name_missing_because"] == (
        "QuickGO failed the search that asks for taxonName ([UpstreamUnavailableError] "
        "QuickGO /annotation/search exhausted 1 retries (last HTTP 500)) "
        "and answered the same search without it"
    )


def test_each_aspect_dedupes_its_own_terms() -> None:
    """A term listed under two aspects is kept under both; one shared set
    dropped it from the second."""
    rows = [
        {"goAspect": "biological_process", "goId": "GO:1", "goName": "one"},
        {"goAspect": "biological_process", "goId": "GO:1", "goName": "one"},
        {"goAspect": "molecular_function", "goId": "GO:1", "goName": "one"},
        {"goAspect": "molecular_function", "goId": "GO:2", "goName": "two"},
    ]
    assert quickgo._rollup_by_aspect(rows) == {
        "biological_process": [{"goId": "GO:1", "goName": "one"}],
        "molecular_function": [
            {"goId": "GO:1", "goName": "one"},
            {"goId": "GO:2", "goName": "two"},
        ],
    }
