"""Synthesis behavior surviving mutants showed no test observed (#96).

mutmut 3.8.1 over ``plant_genomics_mcp.synthesis``, re-run locally 2026-12-04
(``_render_gene_report_md`` is left to the rendering pass): the tool named when
both resolvers fail, the xrefs reconciled against UniProt, the step number of
the STRING-accession map, ``top_n`` reaching both consensus lists, a STRING
accession with no locus or none ATTED-II names, an ATTED-II neighbour listed
twice, a versioned query accession, a BLAST subject that is not UniProt, and
an identity that is not a percentage could each change with every test green.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from plant_genomics_mcp import synthesis
from plant_genomics_mcp.errors import NotFoundError, PlantGenomicsError
from tests.test_synthesis import _blast_result


def _patch(
    monkeypatch: pytest.MonkeyPatch, target: str, value: Any = None, exc: Any = None
) -> None:
    async def fake(*_a: Any, **_k: Any) -> Any:
        if exc is not None:
            raise exc
        return value

    monkeypatch.setattr(f"plant_genomics_mcp.synthesis.{target}", fake)


# ---------- analyze_locus_synth ----------


@pytest.mark.asyncio
async def test_analyze_names_itself_when_no_resolver_finds_the_locus_and_reconciles_xrefs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch(monkeypatch, "ensembl_plants.lookup_locus", exc=NotFoundError("no gene"))
    _patch(monkeypatch, "uniprot.lookup_locus", exc=NotFoundError("no entry"))
    async with httpx.AsyncClient() as client:
        env = await synthesis.analyze_locus_synth(client, "AT1G01010")
    assert (env.tool, env.result) == ("analyze_locus_synth", None)

    # Positive control, and the xrefs reach the reconciliation: they name
    # another accession than UniProt's, which is flagged.
    _patch(monkeypatch, "ensembl_plants.lookup_locus", {"display_name": "NAC001"})
    _patch(monkeypatch, "uniprot.lookup_locus", {"primaryAccession": "Q0WV96"})
    _patch(monkeypatch, "ensembl_plants.lookup_xrefs", {"by_db": {"Uniprot_gn": ["P99999"]}})
    _patch(monkeypatch, "europe_pmc.lookup_locus", {})
    _patch(monkeypatch, "quickgo.lookup_by_uniprot", {})
    async with httpx.AsyncClient() as client:
        env = await synthesis.analyze_locus_synth(client, "AT1G01010")
    assert env.tool == "analyze_locus_synth"
    assert env.result is not None
    assert env.result["reconciled"]["conflict_flags"] == ["uniprot_xref_disagreement"]


# ---------- biological_context_synth ----------


def _bio_backends(monkeypatch: pytest.MonkeyPatch, string: Any, string_exc: Any = None) -> None:
    _patch(monkeypatch, "uniprot.lookup_locus", {"primaryAccession": "Q0WV96"})
    _patch(monkeypatch, "gramene.lookup_homologs", {})
    _patch(monkeypatch, "kegg.lookup_pathways", {})
    _patch(monkeypatch, "string_db.lookup_partners", string, exc=string_exc)
    _patch(
        monkeypatch,
        "atted.lookup_coexpression",
        {"neighbors": [{"locus": "AT2G00002", "score": 3.0}]},
    )
    _patch(monkeypatch, "uniprot.accession_loci", {"Q5MK24": ["AT2G00001"]})


@pytest.mark.asyncio
async def test_the_accession_map_is_step_six_and_top_n_bounds_the_consensus(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _bio_backends(monkeypatch, {"partners": [{"string_id": "3702.Q5MK24", "score": 0.9}]})
    async with httpx.AsyncClient() as client:
        env = await synthesis.biological_context_synth(client, "AT1G01010", top_n=1)
        assert [(s.step, s.status) for s in env.steps][-1] == (6, "ok")
        assert env.result is not None
        # Two partners (one per source); top_n=1 keeps the higher one.
        assert env.result["consensus_partners"] == [
            {
                "target_locus": "AT2G00001",
                "n_sources": 1,
                "combined_score": 0.9,
                "sources": ["string"],
            }
        ]
        # STRING failing: the map is skipped, still as step 6.
        _bio_backends(monkeypatch, None, string_exc=PlantGenomicsError("STRING down"))
        env = await synthesis.biological_context_synth(client, "AT1G01010", top_n=1)
    assert [(s.step, s.status) for s in env.steps][-1] == (6, "skipped")


# ---------- _string_partner_locus / _consensus_partners ----------


def test_a_string_id_that_is_not_a_string_is_named_with_its_type() -> None:
    with pytest.raises(PlantGenomicsError, match="string_id must be a string, got int 5"):
        synthesis._string_partner_locus(5)
    assert synthesis._string_partner_locus("3702.AT3G15500.1") == "AT3G15500"


def test_a_string_accession_with_no_locus_does_not_hide_the_partners_after_it() -> None:
    string = {
        "partners": [
            {"string_id": "3702.Q5MK24", "score": 0.9},
            {"string_id": "3702.AT1B.1", "score": 0.5},
        ]
    }
    out = synthesis._consensus_partners(string, None, top_n=10, string_loci={})
    assert [c["target_locus"] for c in out] == ["AT1B"]


def test_an_accession_whose_loci_atted_does_not_name_takes_its_first_locus() -> None:
    string = {"partners": [{"string_id": "3702.Q5MK24", "score": 0.9}]}
    atted = {"neighbors": [{"locus": "AT9Z", "score": 1.0}]}
    out = synthesis._consensus_partners(
        string, atted, top_n=10, string_loci={"Q5MK24": ["AT9X", "AT9Y"]}
    )
    assert {c["target_locus"] for c in out} == {"AT9X", "AT9Z"}
    # Positive control: a locus ATTED-II does name is preferred.
    out = synthesis._consensus_partners(
        string, atted, top_n=10, string_loci={"Q5MK24": ["AT9X", "AT9Z"]}
    )
    assert [c["target_locus"] for c in out] == ["AT9Z"]


def test_an_atted_neighbour_listed_twice_is_one_source() -> None:
    atted = {"neighbors": [{"locus": "AT1A", "score": 3.0}, {"locus": "AT1A", "score": 1.0}]}
    assert synthesis._consensus_partners(None, atted, top_n=10) == [
        {"target_locus": "AT1A", "n_sources": 1, "combined_score": 0.75, "sources": ["atted"]}
    ]


# ---------- consensus_homologs / _consensus_homologs_compose ----------


def _hit(accession: str, identity: str = "80%") -> dict[str, Any]:
    return {
        "accession": accession,
        "description": "x",
        "bit_score": 100.0,
        "evalue": 1e-20,
        "identity": identity,
    }


def _blast(hits: list[dict[str, Any]]) -> dict[str, Any]:
    return _blast_result(
        {
            "rid": "FAKE",
            "program": "blastp",
            "database": "swissprot",
            "status": "READY",
            "hitCount": len(hits),
            "returned": len(hits),
            "hits": hits,
            "raw_report_excerpt": "",
            "raw_report_truncated": False,
            "elapsed_seconds": 0.0,
        }
    )


@pytest.mark.asyncio
async def test_consensus_homologs_keeps_top_n(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch(monkeypatch, "uniprot.lookup_locus", {"primaryAccession": "Q0WV96"})
    _patch(monkeypatch, "uniprot.fetch_sequence", "MKTAYIAKQR")
    _patch(monkeypatch, "gramene.lookup_homologs", {"homologs": []})
    hits = [_hit("sp|Q5VMS9.1|A_ORYSJ", "90%"), _hit("sp|P12345.1|B_ORYSJ", "70%")]
    _patch(monkeypatch, "blast.blast_sequence", _blast(hits))
    async with httpx.AsyncClient() as client:
        env = await synthesis.consensus_homologs(client, "AT1G01010", top_n=1)
    assert env.result is not None
    assert [c["uniprot_accession"] for c in env.result["consensus"]] == ["Q5VMS9"]


def test_a_versioned_query_accession_still_leaves_the_query_out() -> None:
    blast = {"hits": [_hit("sp|P12345.1|Q_ARATH", "100%"), _hit("sp|Q99999.1|H_ORYSJ")]}
    out = synthesis._consensus_homologs_compose(
        None, blast, None, top_n=10, query_accession="P12345.2"
    )
    assert [c["uniprot_accession"] for c in out] == ["Q99999"]


def test_a_query_accession_with_two_dots_is_cut_at_the_first() -> None:
    """The query is its accession up to the first dot, as BLAST accessions
    are cut, so the self-hit from either source is left out."""
    gramene = {"homologs": [{"target_locus": "AT1G01010"}, {"target_locus": "AT2G00001"}]}
    xref_map: dict[str, dict[str, str | None]] = {
        "AT1G01010": {"uniprot_acc": "P12345", "system_name": "arabidopsis_thaliana"},
        "AT2G00001": {"uniprot_acc": "Q99999", "system_name": "oryza_sativa"},
    }
    blast = {"hits": [_hit("sp|P12345.1|Q_ARATH", "100%")]}
    out = synthesis._consensus_homologs_compose(
        gramene, blast, xref_map, top_n=10, query_accession="P12345.1.2"
    )
    # Positive control: the homolog that is not the query is kept.
    assert [c["uniprot_accession"] for c in out] == ["Q99999"]


def test_a_gramene_homolog_without_a_locus_is_dropped_whatever_the_xref_map_holds() -> None:
    """A missing or empty target_locus is skipped before the xref lookup, so
    no key of the map (even a placeholder-looking one) can name it."""
    gramene = {
        "homologs": [{"target_locus": None}, {"target_locus": ""}, {"target_locus": "AT2G00001"}]
    }
    xref_map: dict[str, dict[str, str | None]] = {
        "XXXX": {"uniprot_acc": "Q11111", "system_name": "zea_mays"},
        "": {"uniprot_acc": "Q22222", "system_name": "zea_mays"},
        "AT2G00001": {"uniprot_acc": "Q99999", "system_name": "oryza_sativa"},
    }
    out = synthesis._consensus_homologs_compose(gramene, None, xref_map, top_n=10)
    # Positive control: the homolog that names its locus is kept.
    assert [c["uniprot_accession"] for c in out] == ["Q99999"]


def test_a_blast_subject_that_is_not_uniprot_does_not_hide_the_hits_after_it() -> None:
    blast = {"hits": [_hit("AT1G01010.1"), _hit("sp|Q99999.1|H_ORYSJ")]}
    out = synthesis._consensus_homologs_compose(None, blast, None, top_n=10)
    assert [c["uniprot_accession"] for c in out] == ["Q99999"]


def test_an_identity_that_is_not_a_percentage_is_unread() -> None:
    assert synthesis._parse_blast_identity_pct("99X") is None
    assert synthesis._parse_blast_identity_pct("99%") == 0.99
