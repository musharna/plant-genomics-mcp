"""Gramene behavior surviving mutants showed no test observed (#96).

mutmut 3.8.1 over ``plant_genomics_mcp.gramene``, re-run locally 2026-12-04:
a malformed xref entry before a good one, an empty accession, enrichment rows
that are unknown, nameless or not objects, the messages of a refused locus or
answer, a gene tree or category that is not the expected type, the client used
for ``with_organism``, and the second page of a ``target_organism`` answer
could each change with every test green.
"""

from __future__ import annotations

import re
from typing import Any

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import gramene
from plant_genomics_mcp.errors import NotFoundError, PlantGenomicsError, UpstreamUnavailableError

_HOMOLOGY_URL = "https://data.gramene.org/v69/genes?idList=AT1G19850&fl=homology"
_ENRICH = re.compile(r"https://data\.gramene\.org/v69/genes\?idList=.*&rows=\d+$")


def _homology(genes: Any, gene_tree: Any = None) -> list[dict[str, Any]]:
    tree = {"id": "GT1"} if gene_tree is None else gene_tree
    return [{"homology": {"gene_tree": tree, "homologous_genes": genes}}]


# ---------- _pick_uniprot_acc ----------


def test_a_malformed_xref_entry_does_not_hide_the_ones_after_it() -> None:
    trembl = {"db": "Uniprot/SPTREMBL", "ids": ["T1"]}
    assert gramene._pick_uniprot_acc(["not-an-object", trembl]) == "T1"
    assert gramene._pick_uniprot_acc([{"db": "Uniprot/SWISSPROT", "ids": None}, trembl]) == "T1"
    assert gramene._pick_uniprot_acc([{"db": 5, "ids": ["P1"]}, trembl]) == "T1"
    # An empty accession is not an accession.
    assert gramene._pick_uniprot_acc([{"db": "Uniprot/SWISSPROT", "ids": ["", "P1"]}]) == "P1"


# ---------- fetch_homolog_enrichment_batch ----------


@pytest.mark.asyncio
async def test_enrichment_keeps_to_the_loci_asked_and_names_only_a_named_species(
    httpx_mock: HTTPXMock,
) -> None:
    body = [
        {"_id": "UNASKED", "system_name": "zea_mays"},
        {"_id": "A", "system_name": ""},
        {"_id": "B", "system_name": 5},
        {"_id": "C", "system_name": "oryza_sativa"},
    ]
    httpx_mock.add_response(url=_ENRICH, json=body)
    async with httpx.AsyncClient() as client:
        out = await gramene.fetch_homolog_enrichment_batch(client, ["A", "B", "C"])
    assert out == {
        "A": {"uniprot_acc": None, "system_name": None},
        "B": {"uniprot_acc": None, "system_name": None},
        "C": {"uniprot_acc": None, "system_name": "oryza_sativa"},
    }


@pytest.mark.asyncio
async def test_an_enrichment_row_that_is_not_an_object_is_refused(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_ENRICH, json=["A"], is_reusable=True)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError, match="row 0 is str, not an object"):
            await gramene.fetch_homolog_enrichment_batch(client, ["A"])
    # Positive control: the row as an object is read.
    httpx_mock.reset()
    httpx_mock.add_response(url=_ENRICH, json=[{"_id": "A", "system_name": "zea_mays"}])
    async with httpx.AsyncClient() as client:
        out = await gramene.fetch_homolog_enrichment_batch(client, ["A"])
    assert out["A"]["system_name"] == "zea_mays"


# ---------- lookup_homologs: refusals ----------


@pytest.mark.asyncio
async def test_an_invalid_locus_is_refused_in_grameness_name(httpx_mock: HTTPXMock) -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError, match=r"^\[NotFoundError\] Gramene: invalid locus"):
            await gramene.lookup_homologs(client, "AT1G19850<x>")
    assert httpx_mock.get_requests() == []
    httpx_mock.add_response(url=_HOMOLOGY_URL, json=_homology({"ortholog_one2one": ["A"]}))
    async with httpx.AsyncClient() as client:
        out = await gramene.lookup_homologs(client, "AT1G19850")
    assert out["locus"] == "AT1G19850"


@pytest.mark.asyncio
async def test_a_locus_without_a_record_is_named_with_the_release(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_HOMOLOGY_URL, json=[])
    async with httpx.AsyncClient() as client:
        with pytest.raises(
            NotFoundError,
            match=r"^\[NotFoundError\] Gramene: no record for locus AT1G19850 in v69$",
        ):
            await gramene.lookup_homologs(client, "AT1G19850")
    gramene._CACHE.clear()
    httpx_mock.add_response(url=_HOMOLOGY_URL, json=_homology({"ortholog_one2one": ["A"]}))
    async with httpx.AsyncClient() as client:
        assert (await gramene.lookup_homologs(client, "AT1G19850"))["total"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("record", "message"),
    [
        ({"homology": ["x"]}, "homology field is not a dict for AT1G19850: list"),
        (
            {"homology": {"homologous_genes": ["x"]}},
            "homologous_genes is not a dict for AT1G19850: list",
        ),
    ],
)
async def test_a_homology_field_of_the_wrong_type_is_named_with_its_type(
    httpx_mock: HTTPXMock, record: dict[str, Any], message: str
) -> None:
    httpx_mock.add_response(url=_HOMOLOGY_URL, json=[record])
    async with httpx.AsyncClient() as client:
        with pytest.raises(PlantGenomicsError, match=rf"Gramene: {message}$"):
            await gramene.lookup_homologs(client, "AT1G19850")
    gramene._CACHE.clear()
    httpx_mock.add_response(url=_HOMOLOGY_URL, json=_homology({"ortholog_one2one": ["A"]}))
    async with httpx.AsyncClient() as client:
        assert (await gramene.lookup_homologs(client, "AT1G19850"))["total"] == 1


# ---------- lookup_homologs: reading the answer ----------


@pytest.mark.asyncio
async def test_a_gene_tree_that_is_not_an_object_has_no_id(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=_HOMOLOGY_URL, json=_homology({"ortholog_one2one": ["A"]}, gene_tree=["GT1"])
    )
    async with httpx.AsyncClient() as client:
        out = await gramene.lookup_homologs(client, "AT1G19850")
    assert out["homologs"] == [
        {"target_locus": "A", "type": "ortholog_one2one", "gene_tree_id": None}
    ]


@pytest.mark.asyncio
async def test_a_category_that_is_not_a_list_does_not_hide_the_ones_after_it(
    httpx_mock: HTTPXMock,
) -> None:
    genes = {"ortholog_odd": "not-a-list", "ortholog_one2one": ["A"]}
    httpx_mock.add_response(url=_HOMOLOGY_URL, json=_homology(genes))
    async with httpx.AsyncClient() as client:
        out = await gramene.lookup_homologs(client, "AT1G19850")
    assert [h["target_locus"] for h in out["homologs"]] == ["A"]


@pytest.mark.asyncio
async def test_with_organism_asks_gramene_through_the_callers_client(
    httpx_mock: HTTPXMock,
) -> None:
    """The existing #130 test replaces ``_get``, so the client it passes on was never used."""
    httpx_mock.add_response(url=_HOMOLOGY_URL, json=_homology({"ortholog_one2one": ["A"]}))
    httpx_mock.add_response(url=_ENRICH, json=[{"_id": "A", "system_name": "zea_mays"}])
    async with httpx.AsyncClient() as client:
        out = await gramene.lookup_homologs(client, "AT1G19850", with_organism=True)
    assert out["homologs"][0]["organism"] == "zea_mays"
    assert len(httpx_mock.get_requests()) == 2


@pytest.mark.asyncio
async def test_a_target_organism_answer_pages_with_its_own_offset(httpx_mock: HTTPXMock) -> None:
    loci = ["Z1", "R1", "R2", "R3"]
    httpx_mock.add_response(
        url=_HOMOLOGY_URL, json=_homology({"ortholog_one2one": loci}), is_reusable=True
    )
    names = [
        {"_id": lo, "system_name": "oryza_sativa" if lo[0] == "R" else "zea_mays"} for lo in loci
    ]
    httpx_mock.add_response(url=_ENRICH, json=names, is_reusable=True)
    async with httpx.AsyncClient() as client:
        first = await gramene.lookup_homologs(client, "AT1G19850", limit=2, target_organism="rice")
        second = await gramene.lookup_homologs(
            client, "AT1G19850", limit=2, target_organism="rice", cursor=first["next_cursor"]
        )
    assert [h["target_locus"] for h in first["homologs"]] == ["R1", "R2"]
    assert (first["total"], first["returned"], first["truncated"]) == (3, 2, True)
    assert [h["target_locus"] for h in second["homologs"]] == ["R3"]
    assert (second["total"], second["returned"], second["truncated"]) == (3, 1, False)
    assert second["next_cursor"] is None
