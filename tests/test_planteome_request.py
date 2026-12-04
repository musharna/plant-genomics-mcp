"""What lookup_locus asks Planteome's Solr, and its rollup's edges (#96).

Surviving mutants (mutmut 3.8.1, re-run locally 2026-12-04) showed no test
read the query parser, fields or response format sent, the existence probe's
path and row count, ``limit`` below 2, a versioned locus for an organism
Planteome names by its versioned id, or a rollup row without a term.
"""

from __future__ import annotations

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import planteome
from tests.test_planteome import _doc, _payload

# Literals, not the module's constants: a test reading the constant the
# request is built from passes whatever the constant becomes (#310 review).
_SELECT = "https://browser.planteome.org/solr/select"
_QF = "bioentity_label_searchable synonym bioentity_name_searchable"


@pytest.mark.asyncio
async def test_the_annotation_query_states_its_parser_fields_and_format(
    httpx_mock: HTTPXMock,
) -> None:
    httpx_mock.add_response(json=_payload([_doc("PO:0009005", "root")]))
    async with httpx.AsyncClient() as client:
        await planteome.lookup_locus(client, "AT1G01010", limit=7)
    (req,) = httpx_mock.get_requests()
    p = req.url.params
    assert req.url.copy_with(query=None) == httpx.URL(_SELECT)
    assert (p["defType"], p["qf"], p["wt"], p["rows"]) == (
        "edismax",
        _QF,
        "json",
        "7",
    )
    assert p.get_list("fq") == ['document_category:"annotation"', 'taxon:"NCBITaxon:3702"']
    assert req.headers["Accept"] == "application/json"


@pytest.mark.asyncio
async def test_the_existence_probe_asks_select_for_no_rows(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(json=_payload([], num_found=0))
    httpx_mock.add_response(json=_payload([], num_found=1))
    async with httpx.AsyncClient() as client:
        out = await planteome.lookup_locus(client, "AT1G01010")
    assert out["annotations"] == []
    probe = httpx_mock.get_requests()[1]
    assert probe.url.copy_with(query=None) == httpx.URL(_SELECT)
    assert probe.url.params["rows"] == "0"


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", [0, 1])
async def test_a_limit_below_two_asks_for_one_row(httpx_mock: HTTPXMock, limit: int) -> None:
    httpx_mock.add_response(json=_payload([_doc("PO:0009005", "root")]))
    async with httpx.AsyncClient() as client:
        await planteome.lookup_locus(client, "AT1G01010", limit=limit)
    assert httpx_mock.get_requests()[0].url.params["rows"] == "1"


@pytest.mark.asyncio
async def test_a_versioned_locus_keeps_its_version_where_planteome_names_genes(
    httpx_mock: HTTPXMock,
) -> None:
    """Only the "unversioned" organisms (tomato) drop the version; the strip
    applied to every organism survived."""
    httpx_mock.add_response(json=_payload([_doc("PO:0009005", "root")]))
    async with httpx.AsyncClient() as client:
        await planteome.lookup_locus(client, "AT1G01010.1")
    q = httpx_mock.get_requests()[0].url.params["q"]
    assert q == '"AT1G01010.1" OR bioentity_label:AT1G01010.1.*'


def test_the_rollup_reads_past_a_row_without_a_term_and_names_a_nameless_term() -> None:
    rows = [
        {"ontology": None, "term_id": "X"},
        {"ontology": "PO", "term_id": "PO:1", "term_name": None},
        {"ontology": "TO", "term_id": "TO:2", "term_name": "height"},
    ]
    assert planteome._rollup_by_ontology(rows) == {
        "PO": [{"term_id": "PO:1", "term_name": ""}],
        "TO": [{"term_id": "TO:2", "term_name": "height"}],
    }
