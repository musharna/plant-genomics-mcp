"""What lookup_locus asks PANTHER, its cache and its edges (#96).

Surviving mutants (mutmut 3.8.1, re-run locally 2026-12-04) showed no test
read the request's header or timeout, asked for one locus twice, or sent a
gene list PANTHER left empty.
"""

from __future__ import annotations

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import panther
from plant_genomics_mcp.errors import NotFoundError, PlantGenomicsError, UpstreamUnavailableError
from tests.test_panther import _GENE, _URL, _resp

_URL_B = _URL.replace("AT1G01060", "AT2G46830")
_GENE_B = {**_GENE, "family_id": "PTHR99999"}


@pytest.mark.asyncio
async def test_the_request_asks_for_json_within_the_timeout(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_URL, json=_resp({"gene": _GENE}))
    async with httpx.AsyncClient() as client:
        await panther.lookup_locus(client, "AT1G01060", "arabidopsis")
    (req,) = httpx_mock.get_requests()
    assert req.method == "GET"
    assert req.headers["Accept"] == "application/json"
    assert req.extensions["timeout"]["read"] == 30.0  # a literal: see LESSONS (#310 review)


@pytest.mark.asyncio
async def test_an_answer_is_cached_per_locus(httpx_mock: HTTPXMock) -> None:
    """Never reading the cache, storing nothing, or keying it without the
    params (so every locus shared the first answer) all survived."""
    httpx_mock.add_response(url=_URL, json=_resp({"gene": _GENE}))
    httpx_mock.add_response(url=_URL_B, json=_resp({"gene": _GENE_B}))
    async with httpx.AsyncClient() as client:
        a1 = await panther.lookup_locus(client, "AT1G01060", "arabidopsis")
        a2 = await panther.lookup_locus(client, "AT1G01060", "arabidopsis")
        b = await panther.lookup_locus(client, "AT2G46830", "arabidopsis")
    assert a1["family_id"] == a2["family_id"] == "PTHR12802"
    assert b["family_id"] == "PTHR99999"
    assert len(httpx_mock.get_requests()) == 2


@pytest.mark.asyncio
async def test_an_empty_gene_list_is_unmapped(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_URL, json=_resp({"gene": []}))
    async with httpx.AsyncClient() as client:
        r = await panther.lookup_locus(client, "AT1G01060", "arabidopsis")
    assert r["found"] is False
    assert r["family_id"] is None
    # Positive control (#307 review): a list holding the gene is mapped.
    panther._CACHE.clear()
    httpx_mock.add_response(url=_URL, json=_resp({"gene": [_GENE]}))
    async with httpx.AsyncClient() as client:
        r = await panther.lookup_locus(client, "AT1G01060", "arabidopsis")
    assert r["found"] is True
    assert r["family_id"] == "PTHR12802"


@pytest.mark.asyncio
async def test_an_invalid_locus_is_refused_in_panthers_name(httpx_mock: HTTPXMock) -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError, match=r"^\[NotFoundError\] PANTHER: invalid locus"):
            await panther.lookup_locus(client, "AT1G01060; DROP", "arabidopsis")
    assert httpx_mock.get_requests() == []
    # Positive control: a valid locus is sent.
    httpx_mock.add_response(url=_URL, json=_resp({"gene": _GENE}))
    async with httpx.AsyncClient() as client:
        r = await panther.lookup_locus(client, "AT1G01060", "arabidopsis")
    assert r["found"] is True


@pytest.mark.asyncio
async def test_a_failed_answer_names_its_type_and_shows_the_body(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_URL, json=["unexpected", "list"])
    async with httpx.AsyncClient() as client:
        with pytest.raises(PlantGenomicsError, match=r"unexpected payload: list$"):
            await panther.lookup_locus(client, "AT1G01060", "arabidopsis")
    body = {"search": {"product": {"version": 19}, "note": "x" * 200}}
    httpx_mock.add_response(url=_URL, json=body)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as err:
            await panther.lookup_locus(client, "AT1G01060", "arabidopsis")
    assert f"({str(body)[:120]}); this is not an unmapped gene" in str(err.value)
    # Positive control (#307 review): a payload naming the gene is read.
    httpx_mock.add_response(url=_URL, json=_resp({"gene": _GENE}))
    async with httpx.AsyncClient() as client:
        r = await panther.lookup_locus(client, "AT1G01060", "arabidopsis")
    assert r["found"] is True


@pytest.mark.asyncio
async def test_a_product_that_is_not_an_object_is_named_by_its_type(
    httpx_mock: HTTPXMock,
) -> None:
    body = {"search": {"product": ["PANTHERDB", 19], "mapped_genes": {"gene": _GENE}}}
    httpx_mock.add_response(url=_URL, json=body)
    async with httpx.AsyncClient() as client:
        with pytest.raises(PlantGenomicsError) as refused:
            await panther.lookup_locus(client, "AT1G01060", "arabidopsis")
    # Raised as itself: _http.reading rewraps only unreadable bodies, not this.
    assert type(refused.value) is PlantGenomicsError
    assert str(refused.value) == "PANTHER geneinfo product is list, expected an object"
    # Positive control: a product object gives the release.
    panther._CACHE.clear()
    httpx_mock.add_response(url=_URL, json=_resp({"gene": _GENE}))
    async with httpx.AsyncClient() as client:
        r = await panther.lookup_locus(client, "AT1G01060", "arabidopsis")
    assert r["upstream_version"] == "19"
