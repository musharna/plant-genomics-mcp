"""End-to-end stdio smoke test — spawns the MCP server, drives it as a client.

This is a real-execution check, not a unit test. It verifies that the
``plant-genomics-mcp`` console script:

  1. Accepts the MCP ``initialize`` handshake over stdio.
  2. Advertises every tool via ``list_tools``, all with non-empty
     descriptions and a non-empty ``outputSchema``.
  3. Advertises 3 prompts via ``list_prompts`` with required-arg flags
     preserved on the wire.
  4. Surfaces our differentiated exception type info — invalid input to
     ``plantcyc_locus_info`` produces an error result whose text contains the
     ``[NotFoundError]`` prefix from ``PlantGenomicsError.__str__`` (raised
     before any network call, so this stays network-free / deterministic).

We gate on ``PLANT_GENOMICS_MCP_STDIO_SMOKE=1`` for opt-in. The default
test run skips it (the unit-test layer covers the dispatch logic).

To run:
    PLANT_GENOMICS_MCP_STDIO_SMOKE=1 pytest tests/test_server_stdio.py -v
"""

from __future__ import annotations

import os
import sys

import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.types import INVALID_PARAMS, TextContent

# Opt-in: the smoke test spawns a subprocess, costs ~500ms, and we don't
# want it in the default `pytest -q` run.
pytestmark = pytest.mark.skipif(
    not os.environ.get("PLANT_GENOMICS_MCP_STDIO_SMOKE"),
    reason="set PLANT_GENOMICS_MCP_STDIO_SMOKE=1 to run the stdio smoke test",
)


@pytest.fixture
def server_params() -> StdioServerParameters:
    # Use the current interpreter to spawn the server module. This
    # avoids depending on the console script being on PATH (e.g. when
    # running the test suite from a fresh checkout before `pip install`).
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "plant_genomics_mcp.server"],
    )


@pytest.mark.asyncio
async def test_initialize_and_list_tools(server_params: StdioServerParameters) -> None:
    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.list_tools()
            names = {t.name for t in result.tools}
            assert names == {
                "alphafold_structure",
                "experimental_structures",
                "analyze_locus_synth",
                "arabidopsis_natural_variation",
                "aragwas_associations",
                "atted_coexpression",
                "bar_aiv_interactions",
                "bar_efp_expression",
                "bar_gene_summary",
                "batch_atted_coexpression",
                "batch_bar_aiv_interactions",
                "batch_bar_gene_summary",
                "batch_ensembl_plants_lookup_locus",
                "batch_get_gene_xrefs",
                "batch_gramene_homologs",
                "batch_kegg_pathways",
                "batch_locus_call",
                "batch_locus_go_annotations",
                "batch_locus_literature",
                "batch_phytozome_lookup_locus",
                "batch_resolve_locus_to_uniprot",
                "batch_string_interactions",
                "biological_context_synth",
                "blast_sequence",
                "consensus_homologs",
                "ensembl_plants_assembly",
                "ensembl_plants_lookup_locus",
                "ensembl_plants_paralogs",
                "ensembl_region_query",
                "experimental_interactions",
                "find_homologs_synth",
                "gene_report",
                "get_gene_xrefs",
                "get_sequence",
                "go_enrichment",
                "gene_tree_members",
                "gramene_homologs",
                "interpro_domains",
                "jaspar_motif",
                "kegg_pathways",
                "locus_gene_rifs",
                "locus_go_annotations",
                "locus_literature",
                "locus_plant_ontology",
                "locus_variants",
                "maize_gene_model_translation",
                "entry_members",
                "orthodb_orthologs",
                "panther_family",
                "phytozome_lookup_locus",
                "plantcyc_locus_info",
                "resolve_locus_to_uniprot",
                "string_interactions",
                "tair_locus_info",
                "tf_binding_motifs",
                "uniprot_id_mapping",
                "upstream_release",
                "vep_annotate",
            }, f"got {names}"

            # Every tool publishes an outputSchema (P0.1).
            for tool in result.tools:
                assert tool.description, f"{tool.name} has empty description"
                assert tool.output_schema is not None, f"{tool.name} missing output_schema"
                assert tool.output_schema.get("type") == "object", (
                    f"{tool.name} output_schema not an object: {tool.output_schema}"
                )


@pytest.mark.asyncio
async def test_invalid_locus_surfaces_typed_error(
    server_params: StdioServerParameters,
) -> None:
    """Anti-rot guard for the [ClassName] prefix on PlantGenomicsError.__str__."""
    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(
                "plantcyc_locus_info", arguments={"locus": "AT1G01010<x>"}
            )
            assert result.is_error, "expected error result for invalid locus"
            assert result.content
            block = result.content[0]
            assert isinstance(block, TextContent)
            text = block.text
            # The [ClassName] prefix from errors.PlantGenomicsError.__str__
            # is what lets an LLM client route on failure type.
            assert "[NotFoundError]" in text, f"missing typed prefix in: {text!r}"
            assert "invalid locus" in text


@pytest.mark.asyncio
async def test_a_schema_violating_argument_is_refused_over_the_wire(
    server_params: StdioServerParameters,
) -> None:
    """The #118 crash driven through a real client over real stdio.

    ``organism: 3.5`` is valid JSON-RPC and invalid against the tool's
    advertised ``inputSchema``. The SDK does not check it, so before
    ``server._validate_arguments`` it travelled all the way into
    ``organisms.resolve`` and came back as the unlabelled text ``'float'
    object has no attribute 'strip'``. Network-free: the refusal happens
    before dispatch.
    """
    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(
                "ensembl_plants_lookup_locus",
                arguments={"locus": "AT1G01010", "organism": 3.5},
            )
            assert result.is_error, "expected error result for a schema violation"
            assert result.content
            block = result.content[0]
            assert isinstance(block, TextContent)
            text = block.text
            assert "[InvalidArguments]" in text, f"missing typed prefix in: {text!r}"
            assert "organism" in text, text
            # The pre-fix wire text, named so this cannot pass on it again.
            assert "strip" not in text, text


@pytest.mark.asyncio
async def test_list_prompts_advertises_all_prompts(
    server_params: StdioServerParameters,
) -> None:
    """prompts/list over the wire — discoverable surface for slash-command menus."""
    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.list_prompts()
            names = {p.name for p in result.prompts}
            assert names == {"analyze_locus", "find_homologs", "biological_context"}, f"got {names}"
            by_name = {p.name: p for p in result.prompts}
            # Required-arg flags must round-trip (clients rely on these for UX).
            analyze_args = {a.name: a for a in by_name["analyze_locus"].arguments or []}
            assert analyze_args["locus"].required is True
            assert not analyze_args["organism"].required
            homolog_args = {a.name: a for a in by_name["find_homologs"].arguments or []}
            assert homolog_args["sequence"].required is True
            bio_args = {a.name: a for a in by_name["biological_context"].arguments or []}
            assert bio_args["locus"].required is True
            assert not bio_args["top_n"].required


@pytest.mark.asyncio
async def test_get_prompt_renders_chain(
    server_params: StdioServerParameters,
) -> None:
    """prompts/get — the rendered chain must mention every chained tool."""
    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.get_prompt("analyze_locus", {"locus": "AT1G01010"})
            assert result.description and "AT1G01010" in result.description
            assert len(result.messages) == 1
            msg = result.messages[0]
            assert msg.role == "user"
            assert isinstance(msg.content, TextContent)
            text = msg.content.text
            for tool in (
                "ensembl_plants_lookup_locus",
                "get_gene_xrefs",
                "resolve_locus_to_uniprot",
                "locus_literature",
                "locus_go_annotations",
            ):
                assert tool in text, f"chain missing {tool}"


@pytest.mark.asyncio
async def test_get_biological_context_prompt_renders_chain(
    server_params: StdioServerParameters,
) -> None:
    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.get_prompt("biological_context", {"locus": "AT1G01010"})
            assert result.description and "AT1G01010" in result.description
            content = result.messages[0].content
            assert isinstance(content, TextContent)
            text = content.text
            for tool in (
                "gramene_homologs",
                "kegg_pathways",
                "resolve_locus_to_uniprot",
                "string_interactions",
                "atted_coexpression",
            ):
                assert tool in text, f"chain missing {tool}"


@pytest.mark.asyncio
async def test_get_prompt_unknown_name_surfaces_typed_error(
    server_params: StdioServerParameters,
) -> None:
    """Anti-rot guard for [NotFoundError] prefix on the prompts/get path.

    mcp 2.4.0 began sending any handler exception other than MCPError as a
    bare "Internal server error" (live nightly 50502996489); the server
    re-raises its typed errors as MCPError so the prefix survives.
    """
    from mcp.shared.exceptions import MCPError

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            with pytest.raises(MCPError) as exc_info:
                await session.get_prompt("nonexistent_prompt", {})
            assert "[NotFoundError]" in str(exc_info.value), (
                f"missing typed prefix in: {exc_info.value!r}"
            )
            assert "unknown prompt: 'nonexistent_prompt'" in str(exc_info.value)
            assert exc_info.value.error.code == INVALID_PARAMS
            # The same session still serves a real prompt.
            result = await session.get_prompt("analyze_locus", {"locus": "AT1G01010"})
            assert result.description and "AT1G01010" in result.description


@pytest.mark.asyncio
async def test_read_resource_unknown_uri_names_the_uri(
    server_params: StdioServerParameters,
) -> None:
    """resources/read of an unknown URI says which URI, not "Internal server error"."""
    from mcp.shared.exceptions import MCPError

    from plant_genomics_mcp.resources import CACHE_STATS_URI

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            with pytest.raises(MCPError) as exc_info:
                await session.read_resource("pgmcp://no-such-resource")
            assert "unknown resource URI: pgmcp://no-such-resource" in str(exc_info.value), (
                f"got: {exc_info.value!r}"
            )
            assert exc_info.value.error.code == INVALID_PARAMS
            # The same session still serves a real resource.
            result = await session.read_resource(CACHE_STATS_URI)
            assert result.contents and result.contents[0].uri == CACHE_STATS_URI


@pytest.mark.asyncio
async def test_tool_schemas_use_organism_param(server_params: StdioServerParameters) -> None:
    """v0.9/1.0 contract: every multi-organism tool exposes a single
    'organism' input field accepting string | integer, defaulting to
    'arabidopsis_thaliana'. Old 'species' and 'organism_id' fields must
    not appear anywhere. Tools that are sequence-driven (BLAST,
    find_homologs_synth), Gramene's own cross-species index, or stub
    redirects (TAIR, PlantCyc) are explicitly out of scope. KEGG joined
    the multi-organism set in v1.1.0 T5; ATTED-II joined in v1.1.0 T6
    (7 organisms with frozen release IDs; 5 unsupported organisms raise
    OrganismNotSupported).

    A tool whose identifier IS the organism (ensembl_plants_assembly) is
    held to the opposite rule: organism is required and has no default, so a
    caller who forgets it is refused instead of silently getting
    Arabidopsis's assembly.
    """
    organism_is_identifier = {"ensembl_plants_assembly"}
    organism_aware = {
        "ensembl_plants_assembly",
        "ensembl_plants_lookup_locus",
        "ensembl_plants_paralogs",
        # organism= is the locus='s; gene_tree_id= ignores it (#235).
        "gene_tree_members",
        "get_gene_xrefs",
        "phytozome_lookup_locus",
        "resolve_locus_to_uniprot",
        "locus_literature",
        "locus_go_annotations",
        "locus_plant_ontology",
        "plantcyc_locus_info",
        "alphafold_structure",
        "experimental_structures",
        "interpro_domains",
        # jaspar_motif is matrix_id-keyed, not locus-keyed → deliberately absent
        "tf_binding_motifs",
        # ThaleMine is Arabidopsis-only, but still takes organism= so a caller
        # passing another species gets a typed OrganismNotSupported, not silence.
        "experimental_interactions",
        "locus_gene_rifs",
        "locus_variants",
        "vep_annotate",
        "panther_family",
        "entry_members",
        "orthodb_orthologs",
        "aragwas_associations",
        "arabidopsis_natural_variation",
        "string_interactions",
        "bar_aiv_interactions",
        "kegg_pathways",
        "atted_coexpression",
        "batch_ensembl_plants_lookup_locus",
        "batch_get_gene_xrefs",
        "batch_phytozome_lookup_locus",
        "batch_resolve_locus_to_uniprot",
        "batch_locus_literature",
        "batch_locus_go_annotations",
        "batch_string_interactions",
        "batch_bar_aiv_interactions",
        "batch_kegg_pathways",
        "batch_atted_coexpression",
        "analyze_locus_synth",
        "biological_context_synth",
        "consensus_homologs",
        "gene_report",
        "get_sequence",
        "ensembl_region_query",
        "go_enrichment",
    }
    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.list_tools()
            actual_organism = set()
            for tool in result.tools:
                props = (tool.input_schema or {}).get("properties", {})
                assert "species" not in props, f"{tool.name} still has 'species' in input_schema"
                assert "organism_id" not in props, (
                    f"{tool.name} still has 'organism_id' in input_schema"
                )
                if "organism" in props:
                    actual_organism.add(tool.name)
                    field = props["organism"]
                    assert field.get("type") == ["string", "integer"], (
                        f"{tool.name}.organism type is {field.get('type')!r}, "
                        "expected ['string', 'integer']"
                    )
                    if tool.name in organism_is_identifier:
                        assert "default" not in field, (
                            f"{tool.name}.organism is its identifier; it must not default"
                        )
                        assert "organism" in (tool.input_schema or {}).get("required", []), (
                            f"{tool.name}.organism is its identifier; it must be required"
                        )
                        continue
                    assert field.get("default") == "arabidopsis_thaliana", (
                        f"{tool.name}.organism default is {field.get('default')!r}, "
                        "expected 'arabidopsis_thaliana'"
                    )
            missing = organism_aware - actual_organism
            extra = actual_organism - organism_aware
            assert not missing, f"multi-organism tools missing organism field: {sorted(missing)}"
            assert not extra, (
                f"tools declare organism but aren't in the canonical "
                f"multi-organism set (update this test if intentional): {sorted(extra)}"
            )
