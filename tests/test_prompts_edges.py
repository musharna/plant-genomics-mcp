"""Exact-text pins for the rendered prompts (issue #96 surviving mutants).

The rendered Markdown is what a client shows the model, so every line is
pinned as a literal: a changed word, case, separator or blank line fails.
"""

from __future__ import annotations

import pytest

from plant_genomics_mcp import prompts
from plant_genomics_mcp.errors import NotFoundError

BIO_NOT_FOUND = (
    " If any step returns a `[NotFoundError]`, report which one and continue with the "
    "remaining steps."
)
SYNTH_WITH_ATTED = (
    "Then synthesize: cross-reference the sets (orthologs, interactors, coexpression "
    "neighbors). Interactors that are ALSO in the coexpression neighbor set are "
    "higher-confidence functional partners. Orthologs that recur as interactors across "
    "plant species suggest a conserved functional module."
)
SYNTH_WITHOUT_ATTED = (
    "Then synthesize: cross-reference orthologs from Gramene with the STRING interactor "
    "set. Orthologs that recur as interactors across plant species suggest a conserved "
    "functional module."
)


async def _render(name: str, args: dict[str, str]) -> tuple[str, list[str]]:
    result = await prompts.get_prompt(name, args)
    assert len(result.messages) == 1
    return result.description or "", result.messages[0].content.text.split("\n")


async def test_analyze_locus_header_and_step_lines_render_exactly() -> None:
    _, lines = await _render("analyze_locus", {"locus": "Os01g0100100", "organism": "rice"})
    assert lines[:7] == [
        "Build a complete gene profile for plant locus 'Os01g0100100' (organism: Oryza "
        "sativa). Use this MCP server's tools in this order, passing the same locus + "
        "organism to each:",
        "",
        "1. `ensembl_plants_lookup_locus` with locus='Os01g0100100', organism='oryza_sativa' "
        "— fetch the canonical Ensembl Plants annotation (biotype, location, description).",
        "2. `get_gene_xrefs` with locus='Os01g0100100', organism='oryza_sativa' — list "
        "cross-references (UniProt, NCBI Gene, TAIR, ArrayExpress…) and note the primary "
        "UniProt accession.",
        "3. `resolve_locus_to_uniprot` with locus='Os01g0100100', organism='oryza_sativa' "
        "— fetch the canonical UniProt record (gene names, organism, sequence length, "
        "recommended name).",
        "4. `locus_literature` with locus='Os01g0100100', organism='oryza_sativa', size=10 "
        "— pull recent Europe PMC articles citing this locus.",
        "5. `locus_go_annotations` with locus='Os01g0100100', organism='oryza_sativa' — "
        "list GO term annotations (molecular_function / biological_process / "
        "cellular_component).",
    ]


async def test_analyze_locus_closing_paragraph_renders_exactly() -> None:
    description, lines = await _render("analyze_locus", {"locus": "AT1G01010"})
    assert description == "Full gene profile for AT1G01010 (arabidopsis_thaliana)"
    assert len(lines) == 9
    assert lines[7:] == [
        "",
        "Then summarize: what is this gene, what does its product do, where is it expressed "
        "or active, and what are the 2-3 most-cited papers about it. If any step returns a "
        "`[NotFoundError]`, report which one and continue with the remaining steps — the "
        "locus may exist in one backend but not another.",
    ]


async def test_find_homologs_instruction_lines_render_exactly() -> None:
    """A non-default program reaches both the heading and the blast_sequence call."""
    description, lines = await _render(
        "find_homologs", {"sequence": "MEDQVGFGFRPND", "program": "blastx"}
    )
    assert description == "BLAST homolog search (blastx, 13 chars)"
    assert lines[:5] == [
        "Find homologs for the supplied query sequence using NCBI BLAST (program: blastx).",
        "",
        "1. Call `blast_sequence` with program='blastx', hitlist_size=10, and the sequence "
        "below. Wait for the search to complete (the tool emits `notifications/progress` "
        "per poll). If the call raises `[UpstreamUnavailableError]` with an RID, the search "
        "exceeded `max_wait`; retry once with a larger `max_wait` and report the RID.",
        "2. For each of the top 3 hits, extract the accession and description. If the "
        "accession looks like a UniProt entry (e.g. `P12345`, `Q9LIV2`), call "
        "`resolve_locus_to_uniprot` with `locus=<accession>` to enrich it. Otherwise note "
        "it for the user as a non-UniProt hit (RefSeq, GenBank, …).",
        "3. Summarize: what protein/sequence family does the query belong to, what species "
        "are represented in the top hits, and how strong is the best hit (bit score + "
        "e-value).",
    ]


async def test_find_homologs_query_block_fences_fasta_verbatim() -> None:
    _, lines = await _render("find_homologs", {"sequence": ">q1\nMEDQVGF\nGFRPND"})
    assert lines[0] == (
        "Find homologs for the supplied query sequence using NCBI BLAST (program: blastp)."
    )
    assert lines[2].startswith("1. Call `blast_sequence` with program='blastp', hitlist_size=10,")
    assert lines[5:] == ["", "Query sequence:", "```", ">q1", "MEDQVGF", "GFRPND", "```"]


async def test_biological_context_arabidopsis_numbers_five_steps_from_one() -> None:
    description, lines = await _render("biological_context", {"locus": "AT1G01010", "top_n": "25"})
    assert description == (
        "Biological-context profile for AT1G01010 (arabidopsis_thaliana, top_n=25)"
    )
    assert lines[2:8] == [
        "1. `gramene_homologs` with locus='AT1G01010', homology_type='ortholog' — retrieve "
        "orthologs across plant species from Gramene compara.",
        "2. `kegg_pathways` with locus='AT1G01010', organism='arabidopsis_thaliana' — list "
        "KEGG pathway memberships.",
        "3. `resolve_locus_to_uniprot` with locus='AT1G01010', "
        "organism='arabidopsis_thaliana' — fetch the canonical UniProt accession (needed "
        "for STRING).",
        "4. `string_interactions` with locus=<accession from the previous step>, "
        "organism='arabidopsis_thaliana', limit=25 — fetch first-neighbor protein-protein "
        "interactors (STRING combined + per-channel sub-scores).",
        "5. `atted_coexpression` with locus='AT1G01010', organism='arabidopsis_thaliana', "
        "top_n=25 — fetch co-expression neighbors from ATTED-II.",
        "",
    ]


async def test_biological_context_wheat_renders_whole_message_exactly() -> None:
    """Neither KEGG nor ATTED covers wheat: header, blank, 3 steps, blank, synthesis."""
    _, lines = await _render(
        "biological_context", {"locus": "TraesCS1A02G000100", "organism": "wheat"}
    )
    assert lines == [
        "Build a biological-context profile for plant locus 'TraesCS1A02G000100' "
        "(organism: Triticum aestivum). Use this MCP server's tools in this order:",
        "",
        "1. `gramene_homologs` with locus='TraesCS1A02G000100', homology_type='ortholog' — "
        "retrieve orthologs across plant species from Gramene compara.",
        "2. `resolve_locus_to_uniprot` with locus='TraesCS1A02G000100', "
        "organism='triticum_aestivum' — fetch the canonical UniProt accession (needed for "
        "STRING).",
        "3. `string_interactions` with locus=<accession from the previous step>, "
        "organism='triticum_aestivum', limit=10 — fetch first-neighbor protein-protein "
        "interactors (STRING combined + per-channel sub-scores).",
        "",
        SYNTH_WITHOUT_ATTED + BIO_NOT_FOUND,
    ]


@pytest.mark.parametrize(
    ("organism", "locus", "steps", "synthesis"),
    [
        (
            "arabidopsis_thaliana",
            "AT1G01010",
            5,
            SYNTH_WITH_ATTED + " Flag any KEGG pathway that contains multiple interactors "
            "or coexpression partners — that is a candidate functional context for the locus.",
        ),
        (
            "barley",
            "HORVU.MOREX.r3.1HG0000090",
            4,
            SYNTH_WITHOUT_ATTED + " Flag any KEGG pathway that contains multiple interactors "
            "— that is a candidate functional context for the locus.",
        ),
        ("tomato", "Solyc01g005000", 4, SYNTH_WITH_ATTED),
        ("wheat", "TraesCS1A02G000100", 3, SYNTH_WITHOUT_ATTED),
    ],
    ids=["kegg+atted", "kegg-only", "atted-only", "neither"],
)
async def test_biological_context_synthesis_follows_backend_coverage(
    organism: str, locus: str, steps: int, synthesis: str
) -> None:
    """The KEGG flag names only the partner sets the chain gathered."""
    _, lines = await _render("biological_context", {"locus": locus, "organism": organism})
    assert [ln[:3] for ln in lines[2 : 2 + steps]] == [f"{i}. " for i in range(1, steps + 1)]
    assert lines[2 + steps :] == ["", synthesis + BIO_NOT_FOUND]


async def test_missing_required_argument_messages_are_exact() -> None:
    ok_seq = await prompts.get_prompt("find_homologs", {"sequence": "MNSAKQ"})
    assert ok_seq.description == "BLAST homolog search (blastp, 6 chars)"
    with pytest.raises(NotFoundError) as seq_exc:
        await prompts.get_prompt("find_homologs", {"sequence": ""})
    assert str(seq_exc.value) == (
        "[NotFoundError] prompt 'find_homologs': missing required argument 'sequence'"
    )

    ok_bio = await prompts.get_prompt("biological_context", {"locus": "AT1G01010"})
    assert ok_bio.description == (
        "Biological-context profile for AT1G01010 (arabidopsis_thaliana, top_n=10)"
    )
    with pytest.raises(NotFoundError) as bio_exc:
        await prompts.get_prompt("biological_context", {"organism": "rice"})
    assert str(bio_exc.value) == (
        "[NotFoundError] prompt 'biological_context': missing required argument 'locus'"
    )


async def test_biological_context_empty_top_n_falls_back_to_ten() -> None:
    """An empty top_n is treated as omitted (MCP clients send "" for a blank field)."""
    explicit, _ = await _render("biological_context", {"locus": "AT1G01010", "top_n": "7"})
    assert explicit == "Biological-context profile for AT1G01010 (arabidopsis_thaliana, top_n=7)"
    description, lines = await _render("biological_context", {"locus": "AT1G01010", "top_n": ""})
    assert description == (
        "Biological-context profile for AT1G01010 (arabidopsis_thaliana, top_n=10)"
    )
    assert lines[5] == (
        "4. `string_interactions` with locus=<accession from the previous step>, "
        "organism='arabidopsis_thaliana', limit=10 — fetch first-neighbor protein-protein "
        "interactors (STRING combined + per-channel sub-scores)."
    )
    assert lines[6].split(" — ")[0] == (
        "5. `atted_coexpression` with locus='AT1G01010', organism='arabidopsis_thaliana', top_n=10"
    )
