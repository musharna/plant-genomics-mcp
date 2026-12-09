"""The shared output-field factories in ``models`` (#96 mutation survivors).

``link_field``, ``upstream_version_field`` and the three ``total`` factories
write the description, default and required-ness a client reads in each
tool's output schema. Each is pinned twice: through a real tool's
``output_schema`` (what a client sees), and by a direct call, because the
models are built at import and mutmut's fork-after-import run never sees a
mutant of an import-time call; only a direct call reaches it.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic.fields import FieldInfo

from plant_genomics_mcp import server
from plant_genomics_mcp.models import (
    link_field,
    row_capped_total_field,
    total_field,
    unstated_total_field,
    upstream_version_field,
)


def _output(tool_name: str) -> dict[str, Any]:
    (tool,) = [t for t in server.TOOLS if t.name == tool_name]
    schema = tool.output_schema
    assert schema is not None, tool_name
    return schema


def _assert_optional_null(field: FieldInfo) -> None:
    assert field.is_required() is False
    assert field.default is None


# --- link_field ---------------------------------------------------------------


def test_link_field_direct() -> None:
    optional = link_field("entry page")
    assert optional.description == (
        "entry page — a link for the client to open or fetch; no tool on this server dereferences it"
    )
    _assert_optional_null(optional)

    required = link_field("model download", optional=False)
    assert required.description == (
        "model download — a link for the client to open or fetch; "
        "no tool on this server dereferences it"
    )
    assert required.is_required() is True


def test_link_field_in_output_schemas() -> None:
    alphafold = _output("alphafold_structure")
    assert alphafold["properties"]["cif_url"]["description"] == (
        "mmCIF model download URL — a link for the client to open or fetch; "
        "no tool on this server dereferences it"
    )
    assert alphafold["properties"]["cif_url"]["default"] is None
    assert "cif_url" not in alphafold["required"]

    interactions = _output("experimental_interactions")
    assert interactions["properties"]["source_url"]["description"] == (
        "ThaleMine gene report page — a link for the client to open or fetch; "
        "no tool on this server dereferences it"
    )
    assert "source_url" in interactions["required"]


# --- upstream_version_field ---------------------------------------------------

STATED_ALPHAFOLD = (
    "AlphaFold DB release that produced THIS response, as stated by the entry's own "
    "latestVersion (e.g. '6'). null means AlphaFold DB did not state one — never that "
    "no release exists, and never inferred from a separate metadata call, which can "
    "describe a different release than the one that answered."
)


def _assert_always_null(description: str, source: str, backend: str) -> None:
    """The always-null wording, whole: "response — always null", no comma before
    the dash (it read "response, — always null" until the #334 fix)."""
    assert description == (
        f"{source} release that produced THIS response — always null today: this "
        "backend states no release on its responses; "
        f"upstream_release(backend='{backend}') reports the release its own endpoint "
        f"calls current at query time, or why there is none. null means {source} did "
        "not state one — never that no release exists, and never inferred from a "
        "separate metadata call, which can describe a different release than the one "
        "that answered."
    )


def test_upstream_version_field_direct_every_argument_combination() -> None:
    stated = upstream_version_field("AlphaFold DB", "the entry's own latestVersion (e.g. '6')")
    assert stated.description == STATED_ALPHAFOLD
    _assert_optional_null(stated)

    null = upstream_version_field("STRING", None, current_release="string")
    assert null.description is not None
    _assert_always_null(null.description, "STRING", "string")
    _assert_optional_null(null)

    # Both given (legal, used by no model today): a stated release wins and
    # the field does not point at upstream_release.
    both = upstream_version_field("UniProt", "the x-uniprot-release header", current_release="x")
    assert both.description == (
        "UniProt release that produced THIS response, as stated by the x-uniprot-release "
        "header. null means UniProt did not state one — never that no release exists, and "
        "never inferred from a separate metadata call, which can describe a different "
        "release than the one that answered."
    )
    _assert_optional_null(both)

    # Neither: an always-null field that names no upstream_release is refused.
    with pytest.raises(TypeError) as excinfo:
        upstream_version_field("Somewhere", None)
    assert (
        str(excinfo.value)
        == "Somewhere: a field that is always null must name its upstream_release"
    )


def test_upstream_version_field_in_output_schemas() -> None:
    alphafold = _output("alphafold_structure")
    stated = alphafold["properties"]["upstream_version"]
    assert stated["description"] == STATED_ALPHAFOLD
    assert stated["default"] is None
    assert "upstream_version" not in alphafold["required"]

    ensembl = _output("ensembl_plants_lookup_locus")
    null = ensembl["properties"]["upstream_version"]
    _assert_always_null(null["description"], "Ensembl Plants", "ensembl_plants")
    assert null["default"] is None
    assert "upstream_version" not in ensembl["required"]


# --- total factories ----------------------------------------------------------


def test_total_field_direct() -> None:
    field = total_field("rows")
    assert (
        field.description
        == "How many rows exist upstream for this query, all pages (pre-cap) (#123)"
    )
    assert field.is_required() is True


def test_total_field_in_output_schema() -> None:
    literature = _output("locus_literature")
    assert literature["properties"]["total"]["description"] == (
        "How many papers (Europe PMC hitCount) exist upstream for this query, all pages "
        "(pre-cap) (#123)"
    )
    assert "total" in literature["required"]


def test_unstated_total_field_direct() -> None:
    field = unstated_total_field("hits")
    assert field.description == (
        "Always null: the upstream returns the top hits asked for and states no total; "
        "null means unknown, never zero (#123)"
    )
    _assert_optional_null(field)


def test_unstated_total_field_in_output_schema() -> None:
    string = _output("string_interactions")
    total = string["properties"]["total"]
    assert total["description"] == (
        "Always null: the upstream returns the top partners asked for and states no total; "
        "null means unknown, never zero (#123)"
    )
    assert total["default"] is None
    assert "total" not in string["required"]


def test_row_capped_total_field_direct() -> None:
    """Required but nullable: ThaleMine always sends the key, null past its cap."""
    field = row_capped_total_field("partners")
    assert field.description == (
        "How many partners exist upstream for this query, all pages (pre-cap) (#123); null "
        "when ThaleMine held more than the 1,000 rows read, so the count is unknown "
        "(truncated is then true)"
    )
    assert field.is_required() is True


def test_row_capped_total_field_in_output_schema() -> None:
    rifs = _output("locus_gene_rifs")
    assert rifs["properties"]["total"]["description"] == (
        "How many GeneRIFs exist upstream for this query, all pages (pre-cap) (#123); null "
        "when ThaleMine held more than the 1,000 rows read, so the count is unknown "
        "(truncated is then true)"
    )
    assert "total" in rifs["required"]


def test_maizegdb_upstream_version_says_it_is_a_date_without_contradicting_itself() -> None:
    """It read "(MaizeGDB numbers no release). null means ... never that no
    release exists": the field holds the table's Last-Modified date."""
    maize = _output("maize_gene_model_translation")["properties"]["upstream_version"]
    assert maize["description"] == (
        "MaizeGDB release that produced THIS response, as stated by the table's "
        "Last-Modified header, a date: MaizeGDB gives the table no release number. null "
        "means MaizeGDB did not state one — never that no release exists, and never "
        "inferred from a separate metadata call, which can describe a different release "
        "than the one that answered."
    )
    # Positive control: a backend that states a release keeps the plain form.
    uniprot = _output("resolve_locus_to_uniprot")["properties"]["upstream_version"]
    assert uniprot["description"].startswith(
        "UniProt release that produced THIS record, as stated by the upstream's own header "
        "(e.g. '2026_02'). null means UniProt did not state one"
    )
