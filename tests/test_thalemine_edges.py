"""ThaleMine behavior surviving mutants showed no test observed (#96).

mutmut 3.8.1 over ``plant_genomics_mcp.thalemine``, re-run locally 2026-12-04:
the whole query XML each tool sends, the request's method and timeout, the
wrong-payload messages, a gene symbol, partner symbol, PubMed id or time stamp
that is not a string, an evidence value that is empty or not a string, the
refusal messages, ``found`` with one row, and the interactions report URL could
each change with every test green.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import thalemine
from plant_genomics_mcp.errors import NotFoundError, PlantGenomicsError

LOCUS = "AT5G11260"
# Literals, not the module's view constants (#310 review).
_INTERACTION_XML = (
    '<query model="genomic" view="Gene.primaryIdentifier Gene.symbol '
    "Gene.interactions.participant2.primaryIdentifier Gene.interactions.participant2.symbol "
    "Gene.interactions.details.type Gene.interactions.details.relationshipType "
    "Gene.interactions.details.experiment.interactionDetectionMethods.name "
    "Gene.interactions.details.experiment.publication.pubMedId "
    'Gene.interactions.details.dataSets.name">'
    '<join path="Gene.interactions" style="OUTER"/>'
    f'<constraint path="Gene.primaryIdentifier" op="=" value="{LOCUS}"/></query>'
)
_RIF_XML = (
    '<query model="genomic" view="Gene.primaryIdentifier Gene.symbol Gene.geneRifs.annotation '
    'Gene.geneRifs.publication.pubMedId Gene.geneRifs.timeStamp">'
    '<join path="Gene.geneRifs" style="OUTER"/>'
    f'<constraint path="Gene.primaryIdentifier" op="=" value="{LOCUS}"/></query>'
)
_INT_ROW = [LOCUS, "HY5", "AT2G32950", "COP1", "physical", "direct", "two hybrid", "1", "BioGRID"]
_RIF_ROW = [LOCUS, "HY5", "HY5 binds light-responsive promoters.", "9755158", "2010-01-01"]


def _payload(rows: list[list[Any]]) -> dict[str, Any]:
    return {"results": rows}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tool", "xml", "row"),
    [
        ("lookup_interactions", _INTERACTION_XML, _INT_ROW),
        ("lookup_gene_rifs", _RIF_XML, _RIF_ROW),
    ],
)
async def test_each_tool_sends_its_whole_query_by_get_within_thirty_seconds(
    httpx_mock: HTTPXMock, tool: str, xml: str, row: list[Any]
) -> None:
    httpx_mock.add_response(json=_payload([row]))
    async with httpx.AsyncClient() as client:
        await getattr(thalemine, tool)(client, LOCUS)
    (req,) = httpx_mock.get_requests()
    assert parse_qs(urlparse(str(req.url)).query)["query"] == [xml]
    assert req.method == "GET"
    assert req.extensions["timeout"]["read"] == 30.0


@pytest.mark.asyncio
async def test_the_wrong_payload_messages_name_what_came_back(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(json=[])
    async with httpx.AsyncClient() as client:
        with pytest.raises(
            PlantGenomicsError, match=r"ThaleMine query returned unexpected payload: list$"
        ):
            await thalemine.lookup_gene_rifs(client, LOCUS)
        httpx_mock.add_response(json={"views": []})
        with pytest.raises(
            PlantGenomicsError, match=r"ThaleMine query returned no 'results' list$"
        ):
            await thalemine.lookup_gene_rifs(client, LOCUS)
        # Positive control: a results list is read.
        httpx_mock.add_response(json=_payload([_RIF_ROW]))
        assert (await thalemine.lookup_gene_rifs(client, LOCUS))["found"] is True


@pytest.mark.asyncio
async def test_fields_that_are_not_strings_are_null(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(json=_payload([[LOCUS, 5, "statement", 9755158, 20100101]]))
    async with httpx.AsyncClient() as client:
        r = await thalemine.lookup_gene_rifs(client, LOCUS)
    assert r["gene_symbol"] is None
    assert r["gene_rifs"] == [{"annotation": "statement", "pubmed_id": None, "time_stamp": None}]
    # One GeneRIF is found.
    assert (r["found"], r["rif_count"]) == (True, 1)


@pytest.mark.asyncio
async def test_a_partner_with_one_evidence_row_is_found_and_its_odd_values_dropped(
    httpx_mock: HTTPXMock,
) -> None:
    row = [LOCUS, "HY5", "AT2G32950", 7, "physical", "", None, 9755158, "BioGRID"]
    httpx_mock.add_response(json=_payload([row]))
    async with httpx.AsyncClient() as client:
        r = await thalemine.lookup_interactions(client, LOCUS)
    assert (r["found"], r["partner_count"]) == (True, 1)
    assert r["partners"] == [
        {
            "partner_locus": "AT2G32950",
            "partner_symbol": None,
            "interaction_types": ["physical"],
            "relationship_types": [],
            "detection_methods": [],
            "pubmed_ids": [],
            "sources": ["BioGRID"],
            "evidence_count": 1,
        }
    ]
    assert r["source_url"] == (
        "https://bar.utoronto.ca/thalemine/portal.do?externalids=AT5G11260&class=Gene"
    )


def test_evidence_roll_ups_keep_only_non_empty_strings() -> None:
    assert thalemine._uniq(["b", "", None, "a", "b"]) == ["a", "b"]
    assert thalemine._uniq([5, "a"]) == ["a"]


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", ["lookup_interactions", "lookup_gene_rifs"])
async def test_refusals_name_thalemine_and_the_locus(httpx_mock: HTTPXMock, tool: str) -> None:
    lookup = getattr(thalemine, tool)
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError, match=r"^\[NotFoundError\] ThaleMine: invalid locus"):
            await lookup(client, f"{LOCUS}<x>")
        assert httpx_mock.get_requests() == []
        httpx_mock.add_response(json=_payload([]))
        with pytest.raises(
            NotFoundError, match=r"ThaleMine has no gene with primaryIdentifier='AT5G11260'$"
        ):
            await lookup(client, LOCUS)
        # Positive control: the gene's row is read.
        thalemine._CACHE.clear()
        row = _INT_ROW if tool == "lookup_interactions" else _RIF_ROW
        httpx_mock.add_response(json=_payload([row]))
        assert (await lookup(client, LOCUS))["found"] is True
