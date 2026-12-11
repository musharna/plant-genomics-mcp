"""Edges of the gene-report Markdown renderer that surviving mutants showed no test read (#96)."""

from __future__ import annotations

from plant_genomics_mcp import synthesis
from plant_genomics_mcp.models import StepRow
from plant_genomics_mcp.synthesis import _render_gene_report_md

_SECTIONS = (
    "annotation",
    "protein",
    "domains",
    "go_annotations",
    "pathways",
    "interactions",
    "xrefs",
    "literature",
)


def _ok(tool: str, result: dict) -> StepRow:
    return StepRow(step=1, tool=tool, status="ok", elapsed_s=0.1, result=result)


def _render(top_n: int = 5, uniprot_names: list[str] | None = None, **rows: StepRow) -> list[str]:
    """Render a dossier whose sections are empty except those given."""
    full = {name: rows.get(name) or _ok(name, {}) for name in _SECTIONS}
    md = _render_gene_report_md(
        "AT1G01010", "Arabidopsis thaliana", "NAC1", full, top_n, uniprot_names
    )
    return md.split("\n")


def test_the_title_lists_every_uniprot_name_comma_separated() -> None:
    lines = _render(uniprot_names=["ANAC001", "NTL1"])
    assert lines[0] == "# NAC1 (UniProt: ANAC001, NTL1) — `AT1G01010`"
    assert _render(uniprot_names=["ANAC001"])[0] == "# NAC1 (UniProt: ANAC001) — `AT1G01010`"


def test_a_location_with_no_strand_reads_as_forward() -> None:
    ann = {"seq_region_name": "1", "start": 3631, "end": 5899}
    assert "*Arabidopsis thaliana* · 1:3,631–5,899 (+)" in _render(
        annotation=_ok("annotation", ann)
    )
    reverse = _render(annotation=_ok("annotation", {**ann, "strand": -1}))
    assert "*Arabidopsis thaliana* · 1:3,631–5,899 (-)" in reverse


def test_a_zero_strand_reads_as_forward() -> None:
    """Only a negative strand is reverse; the lookup record's strand is not
    validated, so a 0 (unstranded) renders as "+"."""
    ann = {"seq_region_name": "1", "start": 3631, "end": 5899}
    zero = _render(annotation=_ok("annotation", {**ann, "strand": 0}))
    assert "*Arabidopsis thaliana* · 1:3,631–5,899 (+)" in zero
    reverse = _render(annotation=_ok("annotation", {**ann, "strand": -1}))
    assert "*Arabidopsis thaliana* · 1:3,631–5,899 (-)" in reverse


def test_a_section_note_sits_after_a_blank_line() -> None:
    row = StepRow(step=1, tool="annotation", status="error", elapsed_s=0.1, error="Ensembl down")
    note = synthesis._section_note(row)
    assert note
    lines = _render(annotation=row)
    at = lines.index(note)
    assert lines[at - 2 : at + 1] == ["*Arabidopsis thaliana*", "", note]


def test_empty_sections_say_so_in_exact_words() -> None:
    lines = _render()
    for message in (
        "_No UniProt record found._",
        "_No GO annotations found._",
        "_No STRING interaction partners found._",
        "_No literature found._",
    ):
        assert message in lines


def test_a_domain_with_no_name_is_a_question_mark_and_its_spans_are_comma_separated() -> None:
    dom = {
        "domains": [
            {"locations": [{"start": 8, "end": 140}, {"start": 200, "end": 260}]},
            {"name": "NAM", "locations": [{"start": 1, "end": 2}]},
        ]
    }
    lines = _render(domains=_ok("domains", dom))
    assert "- **?** [8–140, 200–260]" in lines
    assert "- **NAM** [1–2]" in lines


def test_a_failed_kegg_name_is_named_by_its_id_even_when_the_error_has_colons() -> None:
    kegg = {
        "pathways": [{"id": "ath00010"}, {"id": "ath00020", "name": "TCA"}],
        "errors": ["ath00010: [UpstreamUnavailableError] KEGG: timed out"],
    }
    lines = _render(pathways=_ok("pathways", kegg))
    assert "_1 pathway name unavailable (KEGG fetch failed): ath00010_" in lines
    assert "- `ath00020` TCA" in lines


def test_a_pathway_with_no_name_is_its_bare_id() -> None:
    """kegg.lookup_pathways keeps a pathway whose name fetch failed as name "" (and a
    record with no NAME row parses to ""); the line is the id alone, not a trailing
    space or the text "None"."""
    kegg = {
        "pathways": [
            {"id": "ath00010", "name": "", "pathway_class": ""},
            {"id": "ath00020"},
            {"id": "ath00030", "name": "TCA", "pathway_class": "Metabolism"},
        ],
        "errors": ["ath00010: [UpstreamUnavailableError] KEGG: timed out"],
    }
    lines = _render(pathways=_ok("pathways", kegg))
    assert lines[lines.index("## Pathways (KEGG)") + 1 :][:3] == [
        "- `ath00010`",
        "- `ath00020`",
        "- `ath00030` TCA — Metabolism",
    ]


def test_a_string_partner_with_no_name_or_score_reads_as_question_mark_and_blank() -> None:
    partners = {"partners": [{}, {"preferred_name": "NAC2", "score": 0.9}]}
    lines = _render(interactions=_ok("interactions", partners))
    assert "| ? |  |" in lines
    assert "| NAC2 | 0.9 |" in lines


def test_a_cross_reference_with_no_names_is_question_marks() -> None:
    xrefs = {"xrefs": [{}, {"dbname": "Uniprot_gn", "primary_id": "Q0WV96"}]}
    lines = _render(xrefs=_ok("xrefs", xrefs))
    assert "- ?: ?" in lines
    assert "- Uniprot_gn: Q0WV96" in lines


def test_a_literature_title_loses_only_its_full_stop() -> None:
    hits = {"hits": [{"title": "Light harvesting by LHCX."}, {"title": "Done."}]}
    lines = _render(literature=_ok("literature", hits))
    assert "- **Light harvesting by LHCX**" in lines
    assert "- **Done**" in lines
