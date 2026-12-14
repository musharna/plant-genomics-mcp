"""AraGWAS behavior surviving mutants showed no test observed (#96).

mutmut 3.8.1 over ``plant_genomics_mcp.aragwas``, re-run locally 2026-12-04: a
page whose ``links`` is not an object, the gene search's Accept header,
timeout and body check, and the backend named in a refused AGI could each
change with every test green.
"""

from __future__ import annotations

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import _http, aragwas
from plant_genomics_mcp.errors import NotFoundError, UpstreamUnavailableError
from tests.test_aragwas import _ASSOC

# Literals, not the module's constants (#310 review).
_FIRST = "https://aragwas.1001genomes.org/api/genes/AT1G01060/associations/?limit=25"
_UNKNOWN = "https://aragwas.1001genomes.org/api/genes/AT1G99990/associations/?limit=25"
_SEARCH = "https://aragwas.1001genomes.org/api/genes/autocomplete/?term=AT1G99990"


@pytest.fixture
def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    """The 500 below is retried with a backoff sleep; skip the wait."""

    async def _sleep(_s: float) -> None:
        return None

    monkeypatch.setattr(_http.asyncio, "sleep", _sleep)


@pytest.mark.asyncio
async def test_a_page_whose_links_is_not_an_object_is_refused(
    httpx_mock: HTTPXMock, _no_sleep: None
) -> None:
    page = {"count": 1, "results": [_ASSOC], "links": "next"}
    httpx_mock.add_response(url=_FIRST, json=page, is_reusable=True)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError, match="AraGWAS associations"):
            await aragwas.lookup_locus(client, "AT1G01060")
    # Positive control: links as an object is read.
    httpx_mock.reset()
    httpx_mock.add_response(url=_FIRST, json={**page, "links": {"next": None}})
    async with httpx.AsyncClient() as client:
        assert (await aragwas.lookup_locus(client, "AT1G01060"))["association_count"] == 1


@pytest.mark.asyncio
async def test_the_gene_search_asks_for_json_within_thirty_seconds(
    httpx_mock: HTTPXMock, _no_sleep: None
) -> None:
    httpx_mock.add_response(url=_UNKNOWN, status_code=500, text="Server Error", is_reusable=True)
    httpx_mock.add_response(url=_SEARCH, json=[])
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError):
            await aragwas.lookup_locus(client, "AT1G99990")
    (search,) = [r for r in httpx_mock.get_requests() if "autocomplete" in str(r.url)]
    assert search.headers["Accept"] == "application/json"
    assert search.extensions["timeout"]["read"] == 30.0
    # Positive control: a gene AraGWAS answers for is read, no search asked.
    httpx_mock.add_response(url=_FIRST, json={"count": 1, "results": [_ASSOC]})
    async with httpx.AsyncClient() as client:
        assert (await aragwas.lookup_locus(client, "AT1G01060"))["association_count"] == 1


@pytest.mark.asyncio
async def test_the_gene_search_names_itself_in_its_retry_notice(
    httpx_mock: HTTPXMock, _no_sleep: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The search's own failures are swallowed, but its retries are announced
    to the caller while the tool runs, under the search's name."""
    notices: list[str] = []

    async def _notify(text: str) -> None:
        notices.append(text)

    monkeypatch.setattr(_http.progress, "notify", _notify)
    httpx_mock.add_response(url=_UNKNOWN, status_code=500, text="Server Error", is_reusable=True)
    httpx_mock.add_response(url=_SEARCH, status_code=503)
    httpx_mock.add_response(url=_SEARCH, json=[])
    async with httpx.AsyncClient() as client:
        # Positive control: the retried search still answers, so it is a miss.
        with pytest.raises(NotFoundError):
            await aragwas.lookup_locus(client, "AT1G99990")
    search = [n for n in notices if "503" in n]
    assert search == ["AraGWAS gene search: HTTP 503, retrying in 1.0s (attempt 2/3)"], notices


@pytest.mark.asyncio
async def test_a_gene_search_that_is_not_a_list_cannot_say_so_the_outage_stands(
    httpx_mock: HTTPXMock, _no_sleep: None
) -> None:
    httpx_mock.add_response(url=_UNKNOWN, status_code=500, text="Server Error", is_reusable=True)
    httpx_mock.add_response(url=_SEARCH, json={"detail": "x"}, is_reusable=True)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError, match="AraGWAS associations") as err:
            await aragwas.lookup_locus(client, "AT1G99990")
    # The outage that stands is the associations request's own 500.
    assert err.value.status == 500
    # Positive control: a search answering [] settles it as not found.
    httpx_mock.reset()
    aragwas._CACHE.clear()
    httpx_mock.add_response(url=_UNKNOWN, status_code=500, text="Server Error", is_reusable=True)
    httpx_mock.add_response(url=_SEARCH, json=[])
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError, match="AraGWAS has no gene 'AT1G99990'"):
            await aragwas.lookup_locus(client, "AT1G99990")


@pytest.mark.asyncio
async def test_an_invalid_agi_is_refused_in_aragwass_name(httpx_mock: HTTPXMock) -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(
            NotFoundError, match=r"^\[NotFoundError\] AraGWAS: 'AT1G0106X' is not a valid"
        ):
            await aragwas.lookup_locus(client, "AT1G0106X")
    assert httpx_mock.get_requests() == []
    httpx_mock.add_response(url=_FIRST, json={"count": 1, "results": [_ASSOC]})
    async with httpx.AsyncClient() as client:
        assert (await aragwas.lookup_locus(client, "AT1G01060"))["locus"] == "AT1G01060"


@pytest.mark.asyncio
async def test_a_next_link_naming_another_endpoint_is_not_fetched(httpx_mock: HTTPXMock) -> None:
    # Followed, a link naming the gene search stored this page under the key
    # ``_has_gene`` reads, past its shape. The link only says more rows follow.
    search = "https://aragwas.1001genomes.org/api/genes/autocomplete/?term=AT1G01060"
    httpx_mock.add_response(
        url=_FIRST, json={"count": 2, "links": {"next": search}, "results": [_ASSOC]}
    )
    httpx_mock.add_response(
        url=f"{_FIRST}&offset=1", json={"count": 2, "links": {"next": None}, "results": [_ASSOC]}
    )
    async with httpx.AsyncClient() as client:
        r = await aragwas.lookup_locus(client, "AT1G01060")
    # Positive control: the second page is still read, on this locus's own URL.
    assert (r["returned"], r["truncated"]) == (2, False)
    assert [str(q.url) for q in httpx_mock.get_requests()] == [_FIRST, f"{_FIRST}&offset=1"]


@pytest.mark.asyncio
async def test_a_page_naming_a_next_page_with_no_rows_is_an_outage_and_not_stored(
    httpx_mock: HTTPXMock,
) -> None:
    # Asked for at the offset read so far, the next page would be this one again.
    empty = {"count": 3, "links": {"next": f"{_FIRST}&offset=25"}, "results": []}
    httpx_mock.add_response(url=_FIRST, json=empty, is_reusable=True)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as e:
            await aragwas.lookup_locus(client, "AT1G01060")
    assert str(e.value) == (
        "[UpstreamUnavailableError] AraGWAS associations answered 200 twice without a readable"
        " result (a page naming a next page held no rows); this is not a count of zero"
    )
    # Positive control: nothing was stored, so the next call asks again and reads it.
    httpx_mock.reset()
    httpx_mock.add_response(url=_FIRST, json={**empty, "links": {"next": None}})
    async with httpx.AsyncClient() as client:
        assert (await aragwas.lookup_locus(client, "AT1G01060"))["association_count"] == 3
