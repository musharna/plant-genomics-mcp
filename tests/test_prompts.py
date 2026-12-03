"""Tests for the server-defined MCP prompts surface (P2.18)."""

from __future__ import annotations

import re

import pytest

from plant_genomics_mcp import prompts
from plant_genomics_mcp.errors import NotFoundError


def test_prompt_catalog_has_three_entries() -> None:
    names = {p.name for p in prompts.PROMPTS}
    assert names == {
        prompts.ANALYZE_LOCUS,
        prompts.FIND_HOMOLOGS,
        prompts.BIOLOGICAL_CONTEXT,
    }


def test_each_prompt_has_description_and_arguments() -> None:
    for p in prompts.PROMPTS:
        assert p.description
        assert p.arguments
        for arg in p.arguments:
            assert arg.name
            assert arg.description


def test_analyze_locus_marks_locus_required_and_organism_optional() -> None:
    p = next(p for p in prompts.PROMPTS if p.name == prompts.ANALYZE_LOCUS)
    by_name = {a.name: a for a in p.arguments or []}
    assert by_name["locus"].required is True
    # required is None or False is acceptable for optional args
    assert not by_name["organism"].required


def test_find_homologs_marks_sequence_required_and_program_optional() -> None:
    p = next(p for p in prompts.PROMPTS if p.name == prompts.FIND_HOMOLOGS)
    by_name = {a.name: a for a in p.arguments or []}
    assert by_name["sequence"].required is True
    assert not by_name["program"].required


@pytest.mark.asyncio
async def test_get_analyze_locus_renders_chain_with_all_five_tools() -> None:
    result = await prompts.get_prompt(prompts.ANALYZE_LOCUS, {"locus": "AT1G01010"})
    assert result.description
    assert "AT1G01010" in result.description
    assert len(result.messages) == 1
    msg = result.messages[0]
    assert msg.role == "user"
    text = msg.content.text
    assert "AT1G01010" in text
    assert "arabidopsis_thaliana" in text  # default species applied
    for tool in (
        "ensembl_plants_lookup_locus",
        "get_gene_xrefs",
        "resolve_locus_to_uniprot",
        "locus_literature",
        "locus_go_annotations",
    ):
        assert tool in text


@pytest.mark.asyncio
async def test_get_analyze_locus_honors_organism_arg() -> None:
    result = await prompts.get_prompt(
        prompts.ANALYZE_LOCUS,
        {"locus": "Os01g0100100", "organism": "oryza_sativa"},
    )
    text = result.messages[0].content.text
    assert "Os01g0100100" in text
    assert "oryza_sativa" in text
    assert "arabidopsis_thaliana" not in text


@pytest.mark.asyncio
async def test_get_analyze_locus_accepts_organism_alias() -> None:
    """organism='thale cress' resolves to arabidopsis_thaliana; scientific name displayed."""
    result = await prompts.get_prompt(
        prompts.ANALYZE_LOCUS,
        {"locus": "AT1G01010", "organism": "thale cress"},
    )
    text = result.messages[0].content.text
    assert "AT1G01010" in text
    assert "Arabidopsis thaliana" in text  # scientific display name
    assert "arabidopsis_thaliana" in text  # canonical slug in tool calls


@pytest.mark.asyncio
async def test_get_analyze_locus_unknown_organism_raises_typed() -> None:
    from plant_genomics_mcp.errors import NotFoundError as _NotFound

    with pytest.raises(_NotFound, match="OrganismNotFound"):
        await prompts.get_prompt(
            prompts.ANALYZE_LOCUS,
            {"locus": "AT1G01010", "organism": "zucchini"},
        )


@pytest.mark.asyncio
async def test_get_analyze_locus_missing_locus_raises_typed() -> None:
    with pytest.raises(NotFoundError, match="missing required argument 'locus'"):
        await prompts.get_prompt(prompts.ANALYZE_LOCUS, {})


@pytest.mark.asyncio
async def test_get_find_homologs_renders_with_blastp_default() -> None:
    seq = "MEDQVGFGFRPNDEELVGHYLRNKIESQTSRSAIEVDLNK"
    result = await prompts.get_prompt(prompts.FIND_HOMOLOGS, {"sequence": seq})
    assert "blastp" in result.description
    text = result.messages[0].content.text
    assert seq in text
    assert "blast_sequence" in text
    assert "resolve_locus_to_uniprot" in text


@pytest.mark.asyncio
async def test_get_find_homologs_unknown_program_raises_typed() -> None:
    with pytest.raises(NotFoundError, match="program 'blastz' must be one of"):
        await prompts.get_prompt(prompts.FIND_HOMOLOGS, {"sequence": "MNSAKQ", "program": "blastz"})


@pytest.mark.asyncio
async def test_get_unknown_prompt_raises_typed() -> None:
    with pytest.raises(NotFoundError, match="unknown prompt"):
        await prompts.get_prompt("nonexistent", {})


@pytest.mark.asyncio
async def test_get_prompt_accepts_none_arguments() -> None:
    """MCP spec allows arguments to be omitted — should still raise for required args."""
    with pytest.raises(NotFoundError, match="missing required argument"):
        await prompts.get_prompt(prompts.ANALYZE_LOCUS, None)


@pytest.mark.asyncio
async def test_biological_context_renders_chain():
    result = await prompts.get_prompt(prompts.BIOLOGICAL_CONTEXT, {"locus": "AT1G01010"})
    assert "AT1G01010" in result.description
    assert len(result.messages) == 1
    text = result.messages[0].content.text
    for tool in (
        "gramene_homologs",
        "kegg_pathways",
        "resolve_locus_to_uniprot",
        "string_interactions",
        "atted_coexpression",
    ):
        assert tool in text, f"chain missing {tool}"


@pytest.mark.asyncio
async def test_biological_context_top_n_propagates():
    result = await prompts.get_prompt(
        prompts.BIOLOGICAL_CONTEXT, {"locus": "AT1G01010", "top_n": "30"}
    )
    text = result.messages[0].content.text
    assert "limit=30" in text or "top_n=30" in text


@pytest.mark.asyncio
async def test_biological_context_missing_locus_raises():
    with pytest.raises(NotFoundError) as exc:
        await prompts.get_prompt(prompts.BIOLOGICAL_CONTEXT, {})
    assert "[NotFoundError]" in str(exc.value)


@pytest.mark.asyncio
async def test_biological_context_uses_default_top_n_when_omitted():
    """Default DEFAULT_TOP_N (int 10) renders as ``limit=10`` / ``top_n=10`` in the chain."""
    result = await prompts.get_prompt(prompts.BIOLOGICAL_CONTEXT, {"locus": "AT1G01010"})
    text = result.messages[0].content.text
    assert "limit=10" in text
    assert "top_n=10" in text
    assert result.description.endswith("top_n=10)")


@pytest.mark.asyncio
async def test_biological_context_bad_top_n_raises_typed():
    with pytest.raises(NotFoundError, match="top_n 'abc' must be parseable as int"):
        await prompts.get_prompt(prompts.BIOLOGICAL_CONTEXT, {"locus": "AT1G01010", "top_n": "abc"})


@pytest.mark.parametrize("top_n", ["0", "-5", "301", "100000"])
@pytest.mark.asyncio
async def test_biological_context_top_n_outside_the_tools_range_is_refused(top_n: str) -> None:
    """``top_n`` was parsed but never bounded, so the prompt rendered calls
    (``limit=100000``, ``top_n=0``) that the tools it names refuse."""
    # Positive control: the range's own edges render.
    for edge in (1, 300):
        result = await prompts.get_prompt(
            prompts.BIOLOGICAL_CONTEXT, {"locus": "AT1G01010", "top_n": str(edge)}
        )
        assert f"top_n={edge}" in result.messages[0].content.text
    with pytest.raises(NotFoundError, match=f"top_n {int(top_n)} must be between 1 and 300"):
        await prompts.get_prompt(prompts.BIOLOGICAL_CONTEXT, {"locus": "AT1G01010", "top_n": top_n})


def test_biological_context_top_n_range_is_what_both_tools_take() -> None:
    """The bound is the intersection of the two schemas it feeds, read live."""
    from plant_genomics_mcp import server

    props = {t.name: t.input_schema["properties"] for t in server.TOOLS}
    fed = [props["string_interactions"]["limit"], props["atted_coexpression"]["top_n"]]
    assert max(p["minimum"] for p in fed) == prompts.TOP_N_MIN
    assert min(p["maximum"] for p in fed) == prompts.TOP_N_MAX


@pytest.mark.asyncio
async def test_biological_context_marks_locus_required_and_organism_optional() -> None:
    p = next(p for p in prompts.PROMPTS if p.name == prompts.BIOLOGICAL_CONTEXT)
    by_name = {a.name: a for a in p.arguments or []}
    assert by_name["locus"].required is True
    assert not by_name["organism"].required


@pytest.mark.asyncio
async def test_biological_context_arabidopsis_passes_canonical_to_organism_aware_tools() -> None:
    """Default arabidopsis renders the full 5-step chain with organism= on the
    tools that take it (kegg/uniprot/string). gramene_homologs takes only locus
    + homology_type — the Gramene locus already encodes species — so the step-1
    instruction must NOT carry organism= (audit I1)."""
    result = await prompts.get_prompt(prompts.BIOLOGICAL_CONTEXT, {"locus": "AT1G01010"})
    text = result.messages[0].content.text
    assert "organism='arabidopsis_thaliana'" in text
    # Full 5-step chain still present for arabidopsis.
    for tool in ("gramene_homologs", "kegg_pathways", "string_interactions", "atted_coexpression"):
        assert tool in text
    # Regression pin (I1): the gramene step must not instruct callers to pass an
    # organism= the tool does not accept.
    gramene_line = next(ln for ln in text.splitlines() if "gramene_homologs" in ln)
    assert "organism=" not in gramene_line, gramene_line


@pytest.mark.asyncio
async def test_biological_context_gates_kegg_and_atted_on_capability() -> None:
    """KEGG and ATTED steps are gated per-organism on registry capability
    (``kegg_org_code`` / ``atted_release``), INDEPENDENTLY — not on Arabidopsis.

    Fixed 2026-07-24 (bug audit M2): the previous code skipped BOTH for every
    non-Arabidopsis organism and rendered a false "those backends only ship
    Arabidopsis data" note, even though rice/maize/etc. are fully supported.
    The four organisms below exercise all four coverage combinations.
    """

    async def _text(locus: str, organism: str) -> str:
        r = await prompts.get_prompt(
            prompts.BIOLOGICAL_CONTEXT, {"locus": locus, "organism": organism}
        )
        return r.messages[0].content.text

    # rice — covered by BOTH backends → both steps present, false note gone.
    rice = await _text("Os01g0100100", "oryza_sativa")
    assert "oryza_sativa" in rice
    assert "kegg_pathways" in rice
    assert "atted_coexpression" in rice
    assert "only ship Arabidopsis data" not in rice
    assert "omitted" not in rice

    # tomato — ATTED covers it, KEGG does not → ATTED only.
    tomato = await _text("Solyc01g005000", "tomato")
    assert "atted_coexpression" in tomato
    assert "kegg_pathways" not in tomato

    # barley — KEGG bridge covers it, ATTED does not → KEGG only.
    barley = await _text("HORVU.MOREX.r3.1HG0000090", "barley")
    assert "kegg_pathways" in barley
    assert "atted_coexpression" not in barley

    # wheat — neither backend covers it → both absent, no false note, core 3 run.
    wheat = await _text("TraesCS1A02G000100", "wheat")
    assert "kegg_pathways" not in wheat
    assert "atted_coexpression" not in wheat
    assert "only ship Arabidopsis data" not in wheat
    for tool in ("gramene_homologs", "resolve_locus_to_uniprot", "string_interactions"):
        assert tool in wheat


@pytest.mark.parametrize("prompt", [prompts.ANALYZE_LOCUS, prompts.BIOLOGICAL_CONTEXT])
@pytest.mark.asyncio
async def test_every_step_whose_tool_takes_organism_passes_it(prompt: str) -> None:
    """The tool schema is the oracle: a numbered step that names a tool taking
    ``organism`` must pass the caller's organism, or the tool falls back to its
    Arabidopsis default and a rice locus is looked up as Arabidopsis. The GO
    step of analyze_locus and the ATTED step of biological_context omitted it."""
    from plant_genomics_mcp import server

    takes_organism = {
        t.name for t in server.TOOLS if "organism" in (t.input_schema.get("properties") or {})
    }
    result = await prompts.get_prompt(prompt, {"locus": "Os01g0100100", "organism": "rice"})
    text = result.messages[0].content.text
    steps = [line for line in text.splitlines() if re.match(r"\d+\. `\w+`", line)]
    checked = []
    for line in steps:
        tool = re.match(r"\d+\. `(\w+)`", line).group(1)  # type: ignore[union-attr]
        if tool in takes_organism:
            checked.append(tool)
            assert "organism='oryza_sativa'" in line, line
        else:
            assert "organism=" not in line, line  # never pass what a tool cannot take
    # Positive control: the check ran over real steps, organism-taking ones included.
    assert len(checked) >= 3, (steps, checked)


@pytest.mark.asyncio
async def test_biological_context_organism_alias_resolves() -> None:
    """Common name 'rice' resolves to oryza_sativa; scientific name displayed."""
    result = await prompts.get_prompt(
        prompts.BIOLOGICAL_CONTEXT,
        {"locus": "Os01g0100100", "organism": "rice"},
    )
    text = result.messages[0].content.text
    assert "Oryza sativa" in text  # scientific display
    assert "organism='oryza_sativa'" in text  # canonical slug in tool calls


@pytest.mark.asyncio
async def test_biological_context_unknown_organism_raises_typed() -> None:
    with pytest.raises(NotFoundError, match="OrganismNotFound"):
        await prompts.get_prompt(
            prompts.BIOLOGICAL_CONTEXT,
            {"locus": "AT1G01010", "organism": "zucchini"},
        )
