"""Synthesis mutation survivors (mutmut 3.8.1, baseline 2026-12-07) a test can observe.

Every expected value is a literal, and every message is pinned whole. The
run's other survivors are equivalent, or differ only on inputs no backend sends.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from plant_genomics_mcp import synthesis
from plant_genomics_mcp.errors import PlantGenomicsError, UpstreamUnavailableError


def _patch(
    monkeypatch: pytest.MonkeyPatch, target: str, value: Any = None, exc: Any = None
) -> None:
    async def fake(*_a: Any, **_k: Any) -> Any:
        if exc is not None:
            raise exc
        return value

    monkeypatch.setattr(f"plant_genomics_mcp.synthesis.{target}", fake)


# ---------- _section_note ----------


@pytest.mark.asyncio
async def test_a_backend_failing_with_an_empty_message_reads_no_data_beside_a_named_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The base PlantGenomicsError carries no class prefix, so an empty message
    # makes the step's error "": the section falls back to "no data". STRING
    # failing with a message is the control: its section quotes the message.
    _patch(
        monkeypatch,
        "ensembl_plants.lookup_locus",
        {"id": "AT1G01010", "display_name": "NAC001", "biotype": "protein_coding"},
    )
    _patch(monkeypatch, "uniprot.lookup_locus", {"primaryAccession": "Q0WV96"})
    _patch(monkeypatch, "ensembl_plants.lookup_xrefs", {"xrefs": []})
    _patch(monkeypatch, "kegg.lookup_pathways", exc=PlantGenomicsError(""))
    _patch(
        monkeypatch,
        "string_db.lookup_partners",
        exc=UpstreamUnavailableError("STRING down"),
    )
    _patch(monkeypatch, "europe_pmc.lookup_locus", {"hitCount": 0, "hits": []})
    _patch(monkeypatch, "quickgo.lookup_by_uniprot", {"annotations": []})
    _patch(monkeypatch, "interpro.lookup_by_uniprot", {"domains": []})
    async with httpx.AsyncClient() as client:
        env = await synthesis.gene_report(client, "AT1G01010", top_n=3)
    assert [(s.step, s.status, s.error) for s in env.steps] == [
        (1, "ok", None),
        (2, "ok", None),
        (3, "ok", None),
        (4, "error", ""),
        (5, "error", "[UpstreamUnavailableError] STRING down"),
        (6, "ok", None),
        (7, "ok", None),
        (8, "ok", None),
    ]
    assert env.failed_steps == [4, 5]
    assert env.result is not None
    assert env.result["markdown"] == (
        "# NAC001 — `AT1G01010`\n"
        "\n"
        "*Arabidopsis thaliana* · protein_coding\n"
        "\n"
        "## Protein\n"
        "**Q0WV96**\n"
        "\n"
        "## Protein domains\n"
        "_No annotated protein domains found._\n"
        "\n"
        "## GO annotations\n"
        "_No GO annotations found._\n"
        "\n"
        "## Pathways (KEGG)\n"
        "_Unavailable — no data_\n"
        "\n"
        "## Interaction partners (STRING, top 3)\n"
        "_Unavailable — [UpstreamUnavailableError] STRING down_\n"
        "\n"
        "## Cross-references\n"
        "_No cross-references found._\n"
        "\n"
        "## Literature\n"
        "_No literature found._\n"
    )
