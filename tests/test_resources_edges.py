"""Edges of the MCP resources that surviving mutants showed no test read (#96)."""

from __future__ import annotations

import dataclasses
import json

import pytest

from plant_genomics_mcp import organisms, resources


def test_the_id_mapping_and_maizegdb_backends_are_listed_live_and_ungated() -> None:
    rows = {r["name"]: r for r in resources._backends_status_payload()}
    seen = {
        name: {k: v for k, v in rows[name].items() if k != "citation"}
        for name in ("uniprot_idmapping", "maizegdb")
    }
    assert seen == {
        "uniprot_idmapping": {
            "name": "uniprot_idmapping",
            "base_url": "https://rest.uniprot.org/idmapping",
            "kind": "live",
            "subscription_gated": False,
        },
        "maizegdb": {
            "name": "maizegdb",
            "base_url": "https://download.maizegdb.org/Pan-genes/B73_gene_xref",
            "kind": "live",
            "subscription_gated": False,
        },
    }


def test_the_coverage_matrix_renders_filled_and_empty_slots_exactly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A filled slot shows its value; an empty one an em-dash, except Europe PMC,
    whose None means "no strip needed" and says so."""
    ath = organisms.ORGANISMS["arabidopsis_thaliana"]
    full = dataclasses.replace(ath, canonical="full_plant", europe_pmc_slug="AT")
    bare = dataclasses.replace(
        ath,
        canonical="bare_plant",
        ensembl_slug="",
        phytozome_int=None,
        string_taxid=None,
        europe_pmc_slug=None,
        kegg_org_code=None,
        atted_release=None,
        gprofiler_id="",
        plantcyc_orgid=None,
    )
    monkeypatch.setattr(organisms, "ORGANISMS", {"full_plant": full, "bare_plant": bare})
    assert resources._coverage_matrix_payload() == (
        "# Organism Coverage Matrix\n"
        "\n"
        "| canonical | scientific | ncbi_taxid | ensembl | phytozome | string | europe_pmc | kegg"
        " | atted | gprofiler | plantcyc |\n"
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
        "| full_plant | Arabidopsis thaliana | 3702 | arabidopsis_thaliana | 167 | 3702 | AT | ath"
        " | Ath-u.c4-0 | athaliana | ARA |\n"
        "| bare_plant | Arabidopsis thaliana | 3702 | — | — | — | None (no strip) | — | — | — | — |\n"
    )


@pytest.mark.asyncio
async def test_a_json_resource_is_sorted_with_a_two_space_indent() -> None:
    out = list(await resources.read_resource(resources.BACKENDS_STATUS_URI))
    payload = resources._backends_status_payload()
    assert out[0].mime_type == "application/json"
    assert out[0].content == json.dumps(payload, sort_keys=True, indent=2)
    # The payload's own key order is not sorted, so sorting is visible.
    assert list(payload[0])[0] == "name"
    assert out[0].content.startswith('[\n  {\n    "base_url": ')
