"""Schema-contract invariants over the live ``server.TOOLS`` registry.

These are fast, no-subprocess assertions on the tool catalog itself (not the
stdio transport). They lock in the uniform reject-unknown-args contract added
in the v1.6.0 audit remediation (finding P4): every advertised tool — both the
synthesis tools (which already set it) and the single-locus/batch tools — must
declare ``additionalProperties: false`` so a misspelled or spurious arg key
(e.g. ``organsim=``, or an ``organism=`` sent to a tool that does not accept
it) is rejected at the boundary rather than silently dropped by the
``args.get(...)`` dispatcher.

Also locks the annotation contract: every advertised tool must declare
``readOnlyHint``/``openWorldHint`` and a display ``title``. Hosts treat an
OMITTED annotation block as destructive + open-world, so a tool added without
one silently regains the confirmation friction the annotations removed.
"""

from __future__ import annotations

import contextlib

import pytest

from plant_genomics_mcp import blast, server, synthesis
from plant_genomics_mcp.errors import UpstreamUnavailableError


def test_all_tools_have_object_input_schema() -> None:
    assert server.TOOLS, "tool catalog is empty"
    for tool in server.TOOLS:
        schema = tool.input_schema or {}
        assert schema.get("type") == "object", (
            f"{tool.name} input_schema is not type=object: {schema.get('type')!r}"
        )


def test_every_tool_rejects_unknown_args() -> None:
    """P4: uniform ``additionalProperties: false`` across the whole surface."""
    offenders = [
        tool.name
        for tool in server.TOOLS
        if (tool.input_schema or {}).get("additionalProperties") is not False
    ]
    assert not offenders, (
        "these tools omit additionalProperties:false and would silently accept "
        f"unknown args: {offenders}"
    )


def test_every_tool_declares_annotations() -> None:
    """No tool may ship without behaviour hints — hosts default them to destructive."""
    offenders = [tool.name for tool in server.TOOLS if tool.annotations is None]
    assert not offenders, (
        "these tools omit annotations and hosts will assume they are "
        f"destructive + open-world: {offenders}"
    )


def test_whole_catalog_is_read_only_and_open_world() -> None:
    """Every backend is an external public database we only ever read from."""
    for tool in server.TOOLS:
        annotations = tool.annotations
        assert annotations is not None  # covered by the test above
        assert annotations.read_only_hint is True, f"{tool.name} is not marked read-only"
        assert annotations.destructive_hint is False, f"{tool.name} is marked destructive"
        assert annotations.open_world_hint is True, (
            f"{tool.name} is not marked open-world despite hitting an external API"
        )


def _non_idempotent() -> set[str]:
    return {
        str(tool.name)
        for tool in server.TOOLS
        if tool.annotations is not None and tool.annotations.idempotent_hint is False
    }


def test_non_idempotent_tools_are_the_ones_that_submit_blast_jobs() -> None:
    """Each BLAST submission enqueues a NEW rate-limited job at NCBI (Put -> RID).

    blast_sequence submits directly; find_homologs_synth and consensus_homologs
    run it as a step; batch_locus_call can run consensus_homologs per locus.
    Every other tool is a plain lookup that can be repeated freely. If this
    set grows, the new tool needs the same deliberate justification.
    """
    assert _non_idempotent() == {
        "blast_sequence",
        "find_homologs_synth",
        "consensus_homologs",
        "batch_locus_call",
    }


def test_batch_locus_call_is_non_idempotent_if_any_tool_it_runs_is() -> None:
    members = _non_idempotent() & set(server.BATCHABLE_LOCUS_TOOLS)
    assert members, "positive control: consensus_homologs is batchable and submits BLAST"
    assert "batch_locus_call" in _non_idempotent(), (
        f"batch_locus_call can run {sorted(members)} but is marked idempotent"
    )


_BLAST_PROBES = [
    ("blast_sequence", {"sequence": "MEDQVGFGFRPNDEELVGHYLRNK"}),
    ("find_homologs_synth", {"sequence": "MEDQVGFGFRPNDEELVGHYLRNK"}),
    ("consensus_homologs", {"locus": "AT1G01010"}),
    ("batch_locus_call", {"tool": "consensus_homologs", "loci": ["AT1G01010"], "args": {}}),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("name", "args"), _BLAST_PROBES, ids=[n for n, _ in _BLAST_PROBES])
async def test_a_tool_that_submits_a_blast_job_is_marked_non_idempotent(
    name, args, monkeypatch, httpx_mock
) -> None:
    """Drive the real dispatch path; every upstream but BLAST's Put is stubbed.

    httpx_mock is requested so any unstubbed upstream call fails instead of
    reaching the network.
    """
    submitted: list[str] = []

    async def fake_submit(*_a, **_k):
        submitted.append(name)
        raise UpstreamUnavailableError("probe: BLAST submit reached")

    async def uniprot_record(*_a, **_k):
        return {"primaryAccession": "Q0WV96"}

    async def protein(*_a, **_k):
        return "MEDQVGFGFRPNDEELVGHYLRNK"

    async def no_homologs(*_a, **_k):
        return {"homologs": []}

    async def no_enrichment(*_a, **_k):
        return {}

    monkeypatch.setattr(blast, "submit", fake_submit)
    monkeypatch.setattr(synthesis.uniprot, "lookup_locus", uniprot_record)
    monkeypatch.setattr(synthesis.uniprot, "fetch_sequence", protein)
    monkeypatch.setattr(synthesis.gramene, "lookup_homologs", no_homologs)
    monkeypatch.setattr(synthesis.gramene, "fetch_homolog_enrichment_batch", no_enrichment)

    with contextlib.suppress(UpstreamUnavailableError):
        await server._dispatch(name, args)

    assert submitted == [name], f"positive control: {name} never reached blast.submit"
    (tool,) = [t for t in server.TOOLS if t.name == name]
    assert tool.annotations is not None
    assert tool.annotations.idempotent_hint is False, (
        f"{name} submits a new NCBI BLAST job per call but is marked idempotent"
    )


def test_every_tool_has_a_unique_display_title() -> None:
    missing = [tool.name for tool in server.TOOLS if not tool.title]
    assert not missing, f"these tools have no display title: {missing}"
    titles = [tool.title for tool in server.TOOLS if tool.title]
    duplicates = sorted({t for t in titles if titles.count(t) > 1})
    assert not duplicates, f"display titles must disambiguate tools: {duplicates}"


def test_coverage_names_the_registry_organisms_in_order() -> None:
    """TOOLS is built at import, so mutmut's trampoline never ran ``_coverage``
    under a mutant (#96: 7 survivors); a direct call at test time does."""
    assert server._coverage("atted_release") == (
        "Covers: arabidopsis_thaliana, glycine_max, medicago_truncatula, oryza_sativa, "
        "solanum_lycopersicum, vitis_vinifera, zea_mays. Any other organism raises "
        "OrganismNotSupported before any request (both the single and batch forms)."
    )
