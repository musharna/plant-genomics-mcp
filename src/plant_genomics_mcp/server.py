"""MCP server entry point — exposes plant genomics tools over stdio.

This dispatch ships fifty-eight tools: forty single-call tools (one locus,
a genomic region, a variant, a gene set, a sequence, an ID list or a family
id), thirteen batch variants that fan out per-locus calls in parallel, and
five cross-source synthesis tools that compose the live backends:

  - ``ensembl_plants_lookup_locus``       — Ensembl Plants REST (live)
  - ``get_gene_xrefs``                    — Ensembl Plants xrefs (live)
  - ``phytozome_lookup_locus``            — Phytozome BioMart (live)
  - ``resolve_locus_to_uniprot``          — UniProt KB search (live)
  - ``uniprot_id_mapping``                — UniProt ID mapping job: a batch of IDs → every UniProtKB entry (live)
  - ``maize_gene_model_translation``      — MaizeGDB B73 RefGen_v4 ↔ v5 gene-model table (live, pinned by sha256)
  - ``locus_literature``                  — Europe PMC search (live)
  - ``locus_go_annotations``              — QuickGO GO annotations (live, locus→UniProt→QuickGO)
  - ``locus_plant_ontology``              — Planteome PO/TO/PECO annotations (live, per-locus by taxon)
  - ``go_enrichment``                     — g:Profiler GO+KEGG over-representation over a gene LIST (live)
  - ``blast_sequence``                    — NCBI BLAST URLAPI (live, async Put/Get polling)
  - ``gramene_homologs``                  — Gramene v69 homology (live, ortholog/paralog + gene_tree_id)
  - ``gene_tree_members``                 — every gene in a locus's (or a gene_tree_id's) tree, optionally one organism's (live, Ensembl Compara)
  - ``ensembl_plants_paralogs``           — a locus's paralogues, incl. the ancient ones Gramene drops (live, Ensembl Compara)
  - ``ensembl_plants_assembly``           — an organism's assembly: seq-region names + lengths (live, Ensembl /info/assembly)
  - ``upstream_release``                  — the release a backend's own endpoint calls current, for backends whose answers state none (live)
  - ``kegg_pathways``                     — KEGG pathway memberships (live, multi-organism via ``organism=``)
  - ``string_interactions``               — STRING-DB first-neighbor partners (live, per-channel scores)
  - ``atted_coexpression``                — ATTED-II coexpression (live; z for Ath, LSmr elsewhere)
  - ``bar_gene_summary``                  — BAR ThaleMine + GAIA aliases (live, Arabidopsis curator summary)
  - ``bar_efp_expression``                — BAR world-eFP natural-variation expression (live, ~36 Arabidopsis ecotypes)
  - ``bar_aiv_interactions``              — BAR AIV interactions (live, Arabidopsis GRN paper refs / Rice predicted PPI pairs)
  - ``tair_locus_info``                   — alias of ``bar_gene_summary`` (TAIR REST is subscription-gated; BAR mirrors the curator data)
  - ``plantcyc_locus_info``               — PlantCyc/PMN metabolism (live, gene→enzyme→reactions→pathways)
  - ``alphafold_structure``               — AlphaFold DB predicted structure (live, locus→UniProt→model + pLDDT)
  - ``experimental_structures``           — PDBe experimentally-solved structures (live, locus→UniProt→best PDB entries)
  - ``interpro_domains``                  — InterPro domain/family architecture (live, locus→UniProt→domains; Pfam incl.)
  - ``tf_binding_motifs``                 — JASPAR TF binding motifs (live, locus→UniProt→UniProt-confirmed profiles + consensus)
  - ``jaspar_motif``                      — one JASPAR profile by matrix id incl. the raw PFM (live)
  - ``experimental_interactions``         — ThaleMine curated PPI w/ detection method + PMID (live, BioGRID/IntAct; Arabidopsis-only)
  - ``locus_gene_rifs``                   — ThaleMine curated GeneRIF functional statements (live, Arabidopsis-only)
  - ``locus_variants``                    — Ensembl natural variants overlapping a locus (live, EVA/dbSNP; 12 organisms)
  - ``vep_annotate``                      — Ensembl VEP variant-consequence prediction (live, region+allele; SIFT/PolyPhen)
  - ``panther_family``                    — PANTHER protein family/subfamily + GO + protein class (live, 12 organisms)
  - ``entry_members``                     — every protein carrying an InterPro/Pfam/PANTHER entry in one organism, with loci (live, UniProt)
  - ``orthodb_orthologs``                 — OrthoDB ortholog group + cross-species members (live, Viridiplantae; 12 organisms)
  - ``aragwas_associations``              — AraGWAS GWAS hits per locus (live, Arabidopsis-only)
  - ``arabidopsis_natural_variation``     — 1001 Genomes natural-variation SNP effects per locus (live, Arabidopsis-only)
  - ``get_sequence``                      — Ensembl /sequence/id genomic/cds/cdna/protein FASTA (live; feeds blast_sequence)
  - ``ensembl_region_query``              — genes/features overlapping a genomic interval via Ensembl /overlap/region (live)
  - ``batch_ensembl_plants_lookup_locus`` — Ensembl Plants POST /lookup/id (one round-trip)
  - ``batch_get_gene_xrefs``              — gather over get_gene_xrefs
  - ``batch_phytozome_lookup_locus``      — gather over phytozome_lookup_locus
  - ``batch_resolve_locus_to_uniprot``    — gather over resolve_locus_to_uniprot
  - ``batch_locus_literature``            — gather over locus_literature
  - ``batch_locus_go_annotations``        — gather over locus_go_annotations
  - ``batch_gramene_homologs``            — gather over gramene_homologs
  - ``batch_kegg_pathways``               — gather over kegg_pathways
  - ``batch_string_interactions``         — gather over string_interactions
  - ``batch_atted_coexpression``          — gather over atted_coexpression
  - ``batch_bar_gene_summary``            — gather over bar_gene_summary
  - ``batch_bar_aiv_interactions``        — gather over bar_aiv_interactions
  - ``batch_locus_call``                  — gather over any locus-keyed tool (#131)
  - ``analyze_locus_synth``               — v0.8 synthesis: Ensembl + UniProt + xrefs + literature + GO in one envelope
  - ``find_homologs_synth``               — v0.8 synthesis: BLAST + per-hit UniProt resolution
  - ``biological_context_synth``          — v0.8 synthesis: UniProt + Gramene + KEGG + STRING + ATTED + consensus_partners
  - ``consensus_homologs``                — v0.8 synthesis: cross-source ranking (Gramene + BLAST agreement)
  - ``gene_report``                       — v0.9 synthesis: one-shot Markdown gene dossier (annotation+xrefs+protein+domains+GO+KEGG+STRING+literature)

``tair_locus_info`` is a silent alias of ``bar_gene_summary`` — the TAIR REST
API is subscription-gated (Phoenix Bioinformatics), but BAR ThaleMine mirrors
the same curator data for free. ``plantcyc_locus_info`` is a live PlantCyc/PMN
metabolism client (v1.13): the earlier "subscription-gated" stub was a
misclassification — the BioCyc web-services API is free (re-probed 2026-07-19).

Batch tools share an envelope shape ``{tool, count, results, errors}`` so a
chain consumer can route by typed prefix the same way it does for the
single-locus tools. Capped at ``batch.MAX_BATCH = 50`` loci per call.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import math
import os
from typing import Any

import httpx
from jsonschema import Draft202012Validator
from jsonschema.exceptions import best_match
from mcp import types
from mcp.server import Server, ServerRequestContext
from mcp.server.stdio import stdio_server
from mcp.shared.exceptions import MCPError

from plant_genomics_mcp import (
    __version__,
    alphafold,
    aragwas,
    atted,
    bar,
    batch,
    blast,
    ensembl_plants,
    ensembl_variation,
    europe_pmc,
    gprofiler,
    gramene,
    interpro,
    jaspar,
    kegg,
    maizegdb,
    onekg,
    organisms,
    orthodb,
    panther,
    pdbe,
    phytozome,
    plantcyc,
    planteome,
    progress,
    prompts,
    quickgo,
    releases,
    resources,
    string_db,
    synthesis,
    tair,
    thalemine,
    uniprot,
    uniprot_idmapping,
)
from plant_genomics_mcp.errors import InvalidArguments, PlantGenomicsError
from plant_genomics_mcp.models import (
    AlphaFoldStructure,
    ArabidopsisNaturalVariation,
    AraGwasAssociations,
    AttedCoexpression,
    BarAIVInteractions,
    BarEfpExpression,
    BarGeneSummary,
    BatchEnvelope,
    BlastResult,
    EnsemblAssembly,
    EnsemblParalogs,
    EnsemblPlantsLocus,
    EnsemblRegionFeatures,
    EnsemblSequence,
    EntryMembers,
    ExperimentalInteractions,
    ExperimentalStructures,
    GeneRifs,
    GeneTreeMembers,
    GeneXrefs,
    GoEnrichmentResult,
    GrameneHomologs,
    InterProDomains,
    JasparMotif,
    KeggPathways,
    LocusGoAnnotations,
    LocusLiterature,
    LocusPlantOntology,
    LocusVariants,
    MaizeGeneTranslation,
    OrthoDbOrthologs,
    PantherFamily,
    PhytozomeLocus,
    PlantCycLocusInfo,
    StringInteractions,
    SynthesisEnvelope,
    TfBindingMotifs,
    UniProtIdMapping,
    UniProtLocus,
    UpstreamRelease,
    VepAnnotation,
)


def _build_reporter(ctx: ServerRequestContext) -> progress.Reporter | None:
    """Construct a progress reporter from the MCP request context.

    Returns ``None`` if (a) the client did not pass a ``progress_token``, or
    (b) the session isn't reachable. The HTTP helpers fall back to no-op
    behavior when no reporter is installed, so this never has to raise.

    1.x read the context off the server via a contextvar
    (``server.request_context``), which could raise LookupError outside a
    request. 2.x passes it to the handler instead, so the caller always has
    one and the LookupError branch is gone. The meta key is also
    ``progress_token`` now, not ``progressToken`` — and because
    RequestParamsMeta is a TypedDict, meta is a plain dict at runtime, so
    this reads by key rather than by attribute.
    """
    meta = getattr(ctx, "meta", None)
    token = meta.get("progress_token") if isinstance(meta, dict) else None
    if token is None:
        return None
    session = ctx.session

    async def _send(p: float, t: float | None, m: str | None) -> None:
        await session.send_progress_notification(
            progress_token=token,
            progress=p,
            total=t,
            message=m,
        )

    return progress.Reporter(_send)


# ---- EDAM ontology tags -----------------------------------------------------
# Attached via _meta on each Tool so registry indexers (Smithery, Glama,
# bio.tools) can categorize. Default operation is 2422 (Data retrieval)
# with the topic pair (Plant biology, Gene structure).
_EDAM = {
    "edam": {
        "operation": ["operation_2422"],  # Data retrieval
        "topic": ["topic_0780", "topic_0114"],  # Plant biology, Gene structure
    },
}

# Literature tool overrides the topic to Bibliography (topic_3068).
_EDAM_LITERATURE = {
    "edam": {
        "operation": ["operation_2422"],
        "topic": ["topic_0780", "topic_3068"],  # Plant biology, Literature and language
    },
}

# GO annotations tool — operation_0306 (Text mining) + topic_0085 (Functional, regulatory
# and non-coding RNA).
_EDAM_GO = {
    "edam": {
        "operation": ["operation_2422"],  # Data retrieval
        "topic": ["topic_0780", "topic_0085"],  # Plant biology, Functional genomics
    },
}

# BLAST tool — operation_0292 (Sequence alignment) + topic_0182 (Sequence analysis).
_EDAM_BLAST = {
    "edam": {
        "operation": ["operation_0292"],  # Sequence alignment
        "topic": ["topic_0182", "topic_0080"],  # Sequence analysis, Sequence sites
    },
}

# Synthesis tools compose multiple backends and don't fit a single EDAM
# operation, so we list all three operations the orchestrator covers.
# Topic stays on Plant biology + Functional genomics — the synthesis
# layer is most often used for functional context.
_EDAM_SYNTHESIS = {
    "edam": {
        "operation": [
            "operation_0224",  # Query and retrieval
            "operation_2424",  # Comparison
            "operation_2422",  # Data retrieval
        ],
        "topic": ["topic_0780", "topic_0085"],  # Plant biology, Functional genomics
    },
}


# ---- shared schema fragments ------------------------------------------------

_LOCI_SCHEMA = {
    "type": "array",
    "items": {"type": "string"},
    "minItems": 1,
    "maxItems": batch.MAX_BATCH,
    "description": (
        f"List of locus identifiers (1–{batch.MAX_BATCH}). "
        "Successes land in results[locus]; PlantGenomicsError failures in errors[locus]."
    ),
}

_BATCH_OUTPUT = BatchEnvelope.model_json_schema()


# ---- tool annotations -------------------------------------------------------
# Every tool in this catalog is a read-only lookup against an external public
# database: none mutates state the caller owns, and every result depends on
# upstream data outside our control (openWorld). Hosts treat OMITTED
# annotations as destructive + open-world, so declaring the hints explicitly
# removes needless confirmation friction. Per spec, destructiveHint and
# idempotentHint are only strictly meaningful when readOnlyHint is false; they
# are set anyway for clients that surface them regardless.

_READ_ONLY = types.ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=True,
)

# BLAST is the one exception to idempotency. NCBI's URLAPI is asynchronous
# (Put → RID → poll), so each call enqueues a NEW search job upstream even
# though the search itself only reads — and NCBI rate-limits submissions.
# Tell hosts not to retry freely any tool that submits one: blast_sequence,
# find_homologs_synth and consensus_homologs (a BLAST step each), and
# batch_locus_call (which can run consensus_homologs per locus).
_READ_ONLY_NON_IDEMPOTENT = types.ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=False,
    open_world_hint=True,
)


# ---- tool catalog -----------------------------------------------------------


def _coverage(field: str) -> str:
    """The organisms a backend covers, from the registry (issue #139).

    Typed lists drifted: kegg_pathways said only Arabidopsis resolved while
    its own refusal listed seven organisms and rice answered.
    """
    covered = ", ".join(sorted(organisms._supported_for(field)))
    return (
        f"Covers: {covered}. Any other organism raises OrganismNotSupported "
        "before any request (both the single and batch forms)."
    )


TOOLS: list[types.Tool] = [
    types.Tool(
        name="ensembl_plants_lookup_locus",
        title="Ensembl Plants: Locus Metadata",
        description=(
            "Fetch metadata for a plant locus identifier from Ensembl Plants. "
            "Defaults to arabidopsis_thaliana; pass organism= for other plant "
            "species (oryza_sativa, zea_mays, ...). Locus is the TAIR-style "
            "identifier (e.g. AT1G01010 for Arabidopsis NAC001)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "e.g. AT1G01010 (Arabidopsis), Os01g0100100 (rice)",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=EnsemblPlantsLocus.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="get_gene_xrefs",
        title="Gene Cross-References",
        description=(
            "Fetch cross-database references (UniProt, NCBI Gene, TAIR, "
            "ArrayExpress, …) for a plant locus from Ensembl Plants. "
            "Defaults to arabidopsis_thaliana; pass organism= for other "
            "Ensembl Plants species. Returns count + raw xref list + a "
            "by_db rollup keyed on Ensembl's dbname (e.g. 'Uniprot_gn', "
            "'EntrezGene') for fast lookup of a single foreign identifier."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "e.g. AT1G01010 (Arabidopsis), Os01g0100100 (rice)",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=GeneXrefs.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="get_sequence",
        title="Gene / CDS / Protein Sequence",
        description=(
            "Fetch a locus's sequence from Ensembl Plants. seq_type is one of "
            "genomic / cds / cdna / protein (default protein — the "
            "canonical-transcript product). Closes the lookup → fetch → BLAST "
            "loop: feed the returned `sequence` straight to blast_sequence "
            "(protein for blastp, cds/cdna for blastn). Defaults to "
            "arabidopsis_thaliana; pass organism= for other plant species."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "e.g. AT1G01010 (Arabidopsis), Os01g0100100 (rice)",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
                "seq_type": {
                    "type": "string",
                    "enum": ["genomic", "cds", "cdna", "protein"],
                    "default": "protein",
                    "description": "Sequence type to fetch",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=EnsemblSequence.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="ensembl_region_query",
        title="Genomic Region → Features",
        description=(
            "List features overlapping a genomic interval via Ensembl Plants "
            "/overlap/region. region is the seq-region name (chromosome / "
            "contig, e.g. '1'); start and end are 1-based inclusive. feature is "
            "one of gene / transcript / cds / exon (default gene). Answers "
            "'what genes are in this QTL interval / assembly window' without a "
            "per-locus lookup. Ensembl caps the span — oversized regions error. "
            "ensembl_plants_assembly lists an organism's region names and their "
            "lengths; a region outside that list, or a start past its length, "
            "is an error here. "
            "Defaults to arabidopsis_thaliana; pass organism= for other species."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "region": {
                    "type": "string",
                    "description": "seq-region name (chromosome / contig), e.g. '1' or 'Chr1'",
                },
                "start": {"type": "integer", "minimum": 1, "description": "1-based start"},
                "end": {"type": "integer", "minimum": 1, "description": "1-based inclusive end"},
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
                "feature": {
                    "type": "string",
                    "enum": ["gene", "transcript", "cds", "exon"],
                    "default": "gene",
                    "description": "Feature type to return",
                },
            },
            "required": ["region", "start", "end"],
            "additionalProperties": False,
        },
        output_schema=EnsemblRegionFeatures.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="phytozome_lookup_locus",
        title="Phytozome: Locus Metadata",
        description=(
            "Fetch a gene record from Phytozome BioMart "
            "(phytozome-next.jgi.doe.gov). Defaults to arabidopsis_thaliana; "
            "pass organism= for other Phytozome proteomes (slug, scientific/common "
            "name, or NCBI taxid — e.g. glycine_max, sorghum_bicolor). Locus is "
            "the source-genome gene name (e.g. AT1G01010, Glyma.01G000100). "
            "Returns organism_name, gene_name, chromosome, gene_start, gene_end, "
            "strand, description."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "e.g. AT1G01010 (Arabidopsis), Glyma.01G000100 (soybean)",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=PhytozomeLocus.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="resolve_locus_to_uniprot",
        title="Resolve Locus → UniProt",
        description=(
            "Resolve a plant locus to its canonical UniProtKB record. Prefers "
            "reviewed (Swiss-Prot) entries; falls back to unreviewed (TrEMBL) "
            "when no curated record exists (common for non-Arabidopsis plants). "
            "organism accepts a canonical slug, scientific/common name, or "
            "NCBI taxid (default arabidopsis_thaliana; e.g. oryza_sativa, "
            "zea_mays). A gene symbol answers only when it names one locus; a "
            "symbol shared by several loci (ARF1) is InvalidArguments listing "
            "them. "
            "Returns primaryAccession, uniProtkbId, entryType, recommendedName, "
            "geneNames, organism, taxonId, sequenceLength, web_url (a link for "
            "the client to open; no tool on this server retrieves it). This is "
            "the protein-side entry point — pair with InterPro / AlphaFold / "
            "Reactome / structural-bio tools."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "e.g. AT1G01010 (Arabidopsis), Os01g0100100 (rice)",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=UniProtLocus.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="uniprot_id_mapping",
        title="UniProt: ID Mapping (batch, every entry)",
        description=(
            "Map a batch of gene, transcript or protein IDs to EVERY UniProtKB "
            "entry UniProt's own ID mapping service returns, one job for the "
            "whole batch. Use it when a question asks for all accessions, or for "
            "many IDs at once: resolve_locus_to_uniprot returns one entry per "
            "locus (its best search hit), so a gene with several entries loses "
            "the rest. from_db names the IDs' source as UniProt does: "
            "Ensembl_Genomes for plant gene IDs such as maize Zm00001eb, rice "
            "Os01g, wheat TraesCS (the default), Ensembl_Genomes_Transcript, "
            "Ensembl_Genomes_Protein, or Araport for Arabidopsis AGIs. Each ID "
            "comes back mapped (accessions, each with entry_type and reviewed) "
            "or unmapped (UniProt lists it as failed: it maps to no entry). "
            f"Up to {uniprot_idmapping.MAX_IDS} IDs per call; duplicates are "
            "collapsed. upstream_version is the UniProt release. Maize RefGen_v4 "
            "IDs (Zm00001d) are not in UniProt: translate them first with "
            "maize_gene_model_translation."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": uniprot_idmapping.MAX_IDS,
                    "description": "IDs from from_db, e.g. ['Zm00001eb326750', 'Zm00001eb181120']",
                },
                "from_db": {
                    "type": "string",
                    "enum": list(uniprot_idmapping.FROM_DBS),
                    "default": "Ensembl_Genomes",
                    "description": "UniProt's name for the IDs' source database",
                },
            },
            "required": ["ids"],
            "additionalProperties": False,
        },
        output_schema=UniProtIdMapping.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="maize_gene_model_translation",
        title="MaizeGDB: B73 v4 ↔ v5 Gene-Model Translation",
        description=(
            "Translate maize B73 gene-model IDs between RefGen_v4 (Zm00001d) and "
            "RefGen_v5 (Zm00001eb) with MaizeGDB's published translation table. "
            "UniProt and Ensembl Plants know only v5 IDs, so a v4 ID answers "
            "nothing there until it is translated. direction v4_to_v5 (default) "
            "or v5_to_v4. Each ID comes back mapped (targets: one, or several "
            "when the model split or merged), no_counterpart (MaizeGDB lists it "
            "with no model in the other assembly: report it as unmappable), or "
            "not_in_table (MaizeGDB does not list it, so this source says "
            "nothing about it). Gene-model IDs only, no transcript suffix; up to "
            f"{maizegdb.MAX_IDS} per call. source gives the table's URL (a link "
            "for the client to open; no tool on this server retrieves it), its "
            "Last-Modified date and sha256, so an answer can be tied to one "
            "release of the table."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": maizegdb.MAX_IDS,
                    "description": "Gene-model IDs, e.g. ['Zm00001d022051'] for v4_to_v5",
                },
                "direction": {
                    "type": "string",
                    "enum": list(maizegdb.DIRECTIONS),
                    "default": "v4_to_v5",
                    "description": "v4_to_v5 (Zm00001d → Zm00001eb) or v5_to_v4",
                },
            },
            "required": ["ids"],
            "additionalProperties": False,
        },
        output_schema=MaizeGeneTranslation.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="locus_literature",
        title="Literature (Europe PMC)",
        description=(
            "Search Europe PMC for literature mentioning a plant locus. "
            "Free, no API key. Returns up to `size` results (default 10, "
            "capped at 25) with title, authors, journal, year, DOI, PMID, "
            "open-access status, citation count, abstract, and the article's "
            "web_url (a link for the client to open; no tool on this server "
            "retrieves it). For "
            "non-Arabidopsis species the species common name is appended "
            "to the query to disambiguate locus IDs (rice, maize, ...). "
            "Pair with resolve_locus_to_uniprot or ensembl_plants_lookup_locus "
            "to ground the locus before fanning out to the literature."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "e.g. AT1G01010 (Arabidopsis), Os01g0100100 (rice)",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
                "size": {
                    "type": "integer",
                    "description": "Max results (1–25, default 10)",
                    "default": europe_pmc.DEFAULT_PAGE_SIZE,
                    "minimum": 1,
                    "maximum": europe_pmc.MAX_PAGE_SIZE,
                },
                "include_abstract": {
                    "type": "boolean",
                    "default": True,
                    "description": (
                        "Set false to null out abstractText, which is ~67% of this "
                        "payload. The response echoes 'abstracts_included' so a null "
                        "abstract is not mistaken for an article that has none."
                    ),
                },
                "cursor": {
                    "type": "string",
                    "description": "next_cursor from the previous page; omit for the first (#123)",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=LocusLiterature.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM_LITERATURE,
    ),
    types.Tool(
        name="locus_go_annotations",
        title="GO Annotations",
        description=(
            "Fetch Gene Ontology annotations for a plant locus from QuickGO "
            "(EBI). Free, no API key. The locus is first resolved to a "
            "UniProt accession via the same logic as resolve_locus_to_uniprot, "
            "then QuickGO is queried by geneProductId. Returns annotations[] "
            "with goId/goName/goAspect/qualifier/evidence + a by_aspect rollup "
            "({molecular_function: [{goId, goName}, ...], biological_process: "
            "[...], cellular_component: [...]}) deduped on goId so the "
            "high-level term set is one read away; by_aspect_deduped_on "
            "names that key in the payload. truncated is true when "
            "numberOfHits exceeds returned — raise limit (max 100). "
            "taxon_name_included is false when QuickGO could not supply "
            "taxonName for this answer (taxonId is still given)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "e.g. AT1G01010 (Arabidopsis), Os01g0100100 (rice)",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
                "limit": {
                    "type": "integer",
                    "description": "Max annotations from QuickGO (1–100, default 50)",
                    "default": quickgo.DEFAULT_LIMIT,
                    "minimum": 1,
                    "maximum": quickgo.MAX_LIMIT,
                },
                "cursor": {
                    "type": "string",
                    "description": "next_cursor from the previous page; omit for the first (#123)",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=LocusGoAnnotations.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM_GO,
    ),
    types.Tool(
        name="locus_plant_ontology",
        title="Plant Ontology (PO/TO) Terms",
        description=(
            "Fetch Plant Ontology (PO) + Trait Ontology (TO) + experimental-"
            "condition (PECO) annotations for a plant locus from Planteome "
            "(browser.planteome.org, AmiGO2/GOlr; free, no API key). "
            "Complements locus_go_annotations: QuickGO serves GO (species-"
            "agnostic), Planteome serves the plant-specific ontologies — PO "
            "(anatomy + developmental stage), TO (traits). The locus is matched "
            "across Planteome's searchable bioentity fields and filtered by the "
            "organism's NCBI taxon. Returns annotations[] (term_id / term_name / "
            "ontology / aspect / evidence / reference) + a by_ontology rollup "
            "({PO: [{term_id, term_name}, ...], TO: [...], PECO: [...]}) deduped "
            "on term_id. Planteome names genes by these locus ids for "
            "arabidopsis, rice, wheat and tomato only; other organisms are "
            "refused, and a gene Planteome has no record of is not found. "
            "Defaults to arabidopsis_thaliana; pass organism= for other species."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "e.g. AT1G01010 (Arabidopsis), Os01g0100100 (rice)",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
                "limit": {
                    "type": "integer",
                    "description": "Max annotations from Planteome (1–200, default 100)",
                    "default": planteome.DEFAULT_LIMIT,
                    "minimum": 1,
                    "maximum": planteome.MAX_LIMIT,
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=LocusPlantOntology.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM_GO,
    ),
    types.Tool(
        name="go_enrichment",
        title="GO / KEGG Enrichment (gene list)",
        description=(
            "GO + KEGG over-representation analysis for a gene LIST via g:Profiler "
            "g:GOSt (biit.cs.ut.ee/gprofiler; free, no API key). Unlike "
            "locus_go_annotations (one locus → its terms), this answers 'what is my "
            "gene SET enriched for?' — the dominant question for a differential-"
            "expression or co-expression cluster. loci is the query gene list (e.g. "
            "AT-codes for Arabidopsis, RAP-DB IDs for rice). sources defaults to "
            "GO:BP/GO:MF/GO:CC + KEGG; user_threshold is the g:SCS-corrected "
            "significance cutoff (default 0.05). Optional background sets a custom "
            "statistical domain (default: all annotated genes). Returns enriched[] "
            "(term_id/name/p_value/intersection_size/…, capped at top_n by p-value) "
            "plus unmapped[] — query loci g:Profiler could not recognize, surfaced "
            "so a locus-namespace mismatch is visible. Defaults to "
            "arabidopsis_thaliana; pass organism= for any of the 12 species."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "loci": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": gprofiler.MAX_QUERY,
                    "description": "Query gene set, e.g. ['AT2G46830', 'AT1G01060', ...]",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
                "sources": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["GO:BP", "GO:MF", "GO:CC", "KEGG"]},
                    "description": "Annotation sources to test (default: all four)",
                },
                "background": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": gprofiler.MAX_QUERY,
                    "description": "Optional custom statistical background gene set",
                },
                "user_threshold": {
                    "type": "number",
                    "description": "Significance cutoff, g:SCS-corrected (default 0.05)",
                    "default": gprofiler.DEFAULT_THRESHOLD,
                    "exclusiveMinimum": 0,
                    "maximum": 1,
                },
                "top_n": {
                    "type": "integer",
                    "description": "Max terms returned, sorted by p-value (1–200, default 50)",
                    "default": gprofiler.DEFAULT_TOP_N,
                    "minimum": 1,
                    "maximum": gprofiler.MAX_TOP_N,
                },
            },
            "required": ["loci"],
            "additionalProperties": False,
        },
        output_schema=GoEnrichmentResult.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM_GO,
    ),
    types.Tool(
        name="gramene_homologs",
        title="Gramene Homologs",
        description=(
            "Fetch orthologs and paralogs for a plant locus from Gramene compara "
            "(data.gramene.org v69). Default homology_type='ortholog'; pass "
            "'paralog' for in-species duplicates or 'all' for everything. "
            "'ortholog' includes syntenic_ortholog_* rows; homoeologs "
            "(polyploid subgenome copies) come back only under 'all', and "
            "excluded_categories counts every category the filter left out. "
            "Returns target_locus + homology category (type) + shared gene_tree_id "
            "per hit (Gramene's tree id; for the tree's members pass the locus to "
            "gene_tree_members). Rows carry no taxon unless with_organism=true (adds "
            "'organism' per row) or target_organism is given, which filters to "
            "one organism before the cap and adds 'organism' per row. "
            "Paralogs here are within_species_paralog only: Gramene drops "
            "Compara's other_paralog ('ancient paralogues'); "
            "ensembl_plants_paralogs lists both. "
            "Pair with resolve_locus_to_uniprot for protein-level enrichment and "
            "with blast_sequence for sequence similarity discovery."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "e.g. AT1G01010 (Arabidopsis), Os01g0100100 (rice)",
                },
                "homology_type": {
                    "type": "string",
                    "enum": ["ortholog", "paralog", "all"],
                    "description": "Filter on homology kind",
                    "default": "ortholog",
                },
                "target_organism": {
                    "type": ["string", "integer"],
                    "description": (
                        "Keep only homologs in this organism (slug, scientific/common "
                        "name, or NCBI taxid), filtered BEFORE the cap so a hub gene's "
                        "rice or wheat orthologs cannot be pushed past 'limit' by other "
                        "species. Adds 'organism' to every row and 'total_all_organisms'."
                    ),
                },
                "with_organism": {
                    "type": "boolean",
                    "default": False,
                    "description": (
                        "Add 'organism' (Gramene species slug, null when unknown) to "
                        "every row without filtering; one extra call per 100 rows (#130)"
                    ),
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": gramene.MAX_HOMOLOGS,
                    "default": gramene.MAX_HOMOLOGS,
                    "description": (
                        "Max homolog rows to return. 'total' always reports the true "
                        "pre-cap count and 'truncated' says whether the cap bit."
                    ),
                },
                "cursor": {
                    "type": "string",
                    "description": "next_cursor from the previous page; omit for the first (#123)",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=GrameneHomologs.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="kegg_pathways",
        title="KEGG Pathways",
        description=(
            "Fetch KEGG pathway memberships for a plant locus from "
            "rest.kegg.jp. Returns a list of pathway IDs + names + KEGG "
            "category classes the locus participates in. Pairs with "
            "locus_go_annotations for the GO-level functional view. "
            f"{_coverage('kegg_org_code')} Non-Arabidopsis loci are bridged to "
            "the NCBI Entrez Gene ID KEGG indexes (returned as entrez_gene_id). "
            "A gene KEGG knows with no pathway memberships is an ok answer "
            "with pathways=[]; a gene KEGG has no record of raises "
            "NotFoundError. KEGG v118+ is case-sensitive on the locus: pass "
            "AGI loci as uppercase."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "Arabidopsis AGI locus, e.g. AT1G01010 (case preserved verbatim — KEGG v118+ is case-sensitive)",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug, scientific or common name, or NCBI taxid; see the tool description for which KEGG covers",
                    "default": "arabidopsis_thaliana",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=KeggPathways.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="bar_gene_summary",
        title="BAR: Gene Summary",
        description=(
            "Fetch the BAR (Bio-Analytic Resource, U Toronto) merged "
            "ThaleMine + GAIA-aliases summary for an Arabidopsis locus. "
            "Returns the TAIR curator summary + Araport11 computational "
            "description from /thalemine/gene_information/ together with "
            "the NCBI Gene ID and cross-DB aliases (RefSeq, UniProt, "
            "TIGR locus-model IDs) from /gaia/aliases/. Arabidopsis only — "
            "ThaleMine carries taxon 3702 plus yeast/human for ortholog "
            "cross-reference. BAR is keyless and a Global Core Biodata "
            "Resource (2023); replaces the v0.9 subscription-gated "
            "tair_locus_info stub for the curator-summary use case."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "Arabidopsis AGI locus, e.g. AT1G01010",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=BarGeneSummary.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="bar_efp_expression",
        title="BAR: eFP Expression",
        description=(
            "Fetch BAR/eFP world-map natural-variation expression for an "
            "Arabidopsis locus. Wraps the world-eFP view at "
            "/microarray_gene_expression/world_efp/arabidopsis/{locus} — "
            "returns expression across ~36 ecotypes (Bay-0, Col-0, Cvi-1, "
            "Ler-2, ...) with per-replicate values, control samples, "
            "collection lat/lng, and a per-ecotype mean computed client-"
            "side. Arabidopsis only. BAR is keyless and a Global Core "
            "Biodata Resource (2023)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "Arabidopsis AGI locus, e.g. AT1G01010",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=BarEfpExpression.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="bar_aiv_interactions",
        title="BAR: Predicted Interactions",
        description=(
            "Fetch BAR AIV (Arabidopsis Interactions Viewer) interactions "
            "for an Arabidopsis or rice locus. Dispatches by organism: "
            "Arabidopsis returns curated GRN paper refs from "
            "/interactions/get_paper_by_agi/{locus} (PubMed ID, title, "
            "image URL, comments, pipe-split tags; the image is a link for the "
            "client to fetch, no tool on this server retrieves it); rice "
            "returns predicted "
            "PPI partners from /interactions/rice/{locus} with Pearson "
            "co-expression r (pcc), evidence hits, and quality score. "
            "The `kind` field discriminates the response shape "
            "(grn_papers vs ppi_predictions). Rice requires the MSU "
            "LOC_Os* locus format — RAP-DB Os*g* is rejected upstream. "
            "Only Arabidopsis and rice are supported by AIV; other "
            "organisms raise OrganismNotSupported."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "AGI locus (AT1G01010) for Arabidopsis or MSU locus (LOC_Os01g01080) for rice",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "arabidopsis_thaliana or oryza_sativa — slug, scientific/common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=BarAIVInteractions.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="string_interactions",
        title="STRING: Interaction Network",
        description=(
            "Fetch protein-protein interaction partners from STRING-DB "
            "(string-db.org). Accepts either a UniProt accession or a "
            "locus identifier. A locus goes to STRING's own resolver, except "
            "for wheat, whose STRING proteins carry no locus alias: a wheat "
            "locus is resolved via UniProt first. "
            "Defaults to arabidopsis_thaliana; pass organism= for other "
            "plant species (slug, scientific/common name, or NCBI taxid). "
            "Returns first-neighbor partners with the combined STRING score "
            "plus per-channel sub-scores (experimental, database, "
            "textmining, predicted). The argument was called "
            "locus_or_accession before #129; that name is still accepted, "
            "deprecated."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "Locus (AT1G01010) or UniProt accession (Q0WV96)",
                },
                "limit": {
                    "type": "integer",
                    "description": "Number of partners to return",
                    "default": 20,
                    "minimum": 1,
                    "maximum": 500,
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=StringInteractions.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="tair_locus_info",
        title="TAIR-Style Locus Summary",
        description=(
            "Fetch the TAIR curator-vetted Arabidopsis locus summary. Served "
            "via BAR/ThaleMine (U Toronto, Global Core Biodata Resource 2023) "
            "since TAIR's free per-locus REST API is gated behind a paid "
            "Phoenix Bioinformatics subscription. Returns TAIR curator summary "
            "+ Araport11 computational description + NCBI Gene ID + cross-DB "
            "aliases (RefSeq, UniProt, TIGR locus-model IDs). Arabidopsis "
            "only. Alias of bar_gene_summary."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "Arabidopsis AGI locus, e.g. AT1G01010",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=BarGeneSummary.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="plantcyc_locus_info",
        title="PlantCyc: Metabolic Pathways",
        description=(
            "Fetch metabolic annotation for a locus from PlantCyc / the Plant "
            "Metabolic Network (pmn.plantcyc.org; free BioCyc web-services API, "
            "no key). Walks gene → enzyme → catalyzed reactions → PlantCyc "
            "pathways in the organism's PGDB, returning enzymes[] + reactions[] "
            "(id/name) + pathways[] (id/name) — the metabolic-pathway view KEGG "
            "and GO don't provide. A non-enzymatic gene (e.g. a transcription "
            "factor) returns found=false with empty lists, not an error. "
            "reaction_count is the true total even when the lists are capped; "
            "pathway_count is too, or null (unknown) when the gene catalyzes more "
            "reactions than are walked for pathways. 11 organisms have a PGDB (arabidopsis, rice, "
            "maize, soybean, grape, poplar, tomato, barley, sorghum, medicago, "
            "brachypodium); wheat is not yet mapped. Defaults to "
            "arabidopsis_thaliana (AraCyc, the best-curated); pass organism= "
            "for other species."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "e.g. AT3G51240 (Arabidopsis), Os11g0530600 (rice RAP-DB)",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=PlantCycLocusInfo.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="alphafold_structure",
        title="AlphaFold: Predicted Structure",
        description=(
            "Fetch the AlphaFold DB predicted-structure summary for a locus "
            "(alphafold.ebi.ac.uk; free, no key). Resolves the locus → UniProt "
            "accession, then returns the predicted model's global mean pLDDT "
            "confidence, the per-band pLDDT distribution with each band's pLDDT "
            "range (plddt_band_ranges), modelled residue span, latest model "
            "version, and mmCIF / PDB / PAE download URLs — links for the client "
            "to fetch; no tool on this server retrieves them. A valid "
            "protein with no deposited model returns found=false (a normal "
            "outcome, not an error); a locus with no UniProt entry raises a "
            "typed NotFoundError. Works for all 12 organisms (UniProt-keyed). "
            "Complements resolve_locus_to_uniprot (sequence-level) with the "
            "structure-level view. Defaults to arabidopsis_thaliana; pass "
            "organism= for other species."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "e.g. AT4G09760 (Arabidopsis), Os01g0100100 (rice RAP-DB)",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=AlphaFoldStructure.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="experimental_structures",
        title="PDBe: Experimental Structures",
        description=(
            "Fetch experimentally-solved (X-ray / cryo-EM / NMR) protein "
            "structures for a locus from PDBe (www.ebi.ac.uk/pdbe; free, no key). "
            "Resolves the locus → UniProt accession, then returns PDBe's "
            "best_structures mapping ranked best-first: per entry the PDB id, "
            "chain, experimental method, resolution, coverage, and modelled "
            "residue span. Most plant proteins have NO deposited structure — that "
            "returns found=false (a normal outcome, not an error); a locus with no "
            "UniProt entry raises a typed NotFoundError. structure_count is the "
            "true total even when the list is capped. Complements "
            "alphafold_structure (the predicted view). Works for all 12 organisms "
            "(UniProt-keyed). Defaults to arabidopsis_thaliana; pass organism= for "
            "other species."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "e.g. AT4G09760 (Arabidopsis), Os01g0100100 (rice RAP-DB)",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=ExperimentalStructures.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="tf_binding_motifs",
        title="JASPAR: TF Binding Motifs",
        description=(
            "Fetch curated transcription-factor DNA binding motifs for a locus "
            "from JASPAR (jaspar.elixir.no; free, no key) — the cis-regulatory "
            "view. Resolves the locus → UniProt accession + gene symbol, "
            "searches JASPAR by symbol scoped to the organism's taxid, then "
            "CONFIRMS each candidate by matching the accession against the "
            "profile's uniprot_ids. Returns per motif the JASPAR matrix id, TF "
            "class/family, assay type (SELEX / ChIP-seq / PBM / DAP-seq), an "
            "IUPAC consensus derived from the position-frequency matrix (e.g. "
            "CACGTG, the G-box/ABRE core), motif length, PubMed refs, and the "
            "SVG sequence_logo and JASPAR web_url — links for the client to "
            "fetch; no tool on this server retrieves them. IMPORTANT: JASPAR's name search is fuzzy, so "
            "name-similarity hits belonging to a DIFFERENT gene are returned "
            "separately in name_only_matches and must NOT be attributed to this "
            "locus; only `motifs` is UniProt-confirmed. found=false with "
            "unchecked_candidates=0 means the gene has no curated profile (not a "
            "TF, or its family is unprofiled for that species) — a normal "
            "outcome, not an error. At most 25 candidates are checked (exact-name "
            "matches and their other versions first); unchecked_candidates > 0 "
            "means found=false covers only those checked. Use "
            "jaspar_motif to retrieve the raw matrix for any matrix_id. "
            "Coverage is Arabidopsis-heavy (1236 profiles) and thin elsewhere "
            "(maize 131, soybean 91, wheat 58, tomato 51, rice 10; Brachypodium "
            "and sorghum have none). Defaults to arabidopsis_thaliana; pass "
            "organism= for other species."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "e.g. AT2G46830 (Arabidopsis CCA1), Os01g0100100 (rice RAP-DB)",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=TfBindingMotifs.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="jaspar_motif",
        title="JASPAR: Motif Matrix",
        description=(
            "Fetch one JASPAR binding profile by matrix id, including its raw "
            "position-frequency matrix (PFM: per-base count vectors keyed "
            "A/C/G/T) plus TF class/family, assay type, source species, UniProt "
            "accessions, PubMed refs, IUPAC consensus, and the sequence-logo "
            "URL (a link for the client to fetch; no tool on this server "
            "retrieves it). The drill-down companion to tf_binding_motifs, which returns "
            "the derived consensus but not the matrix. Accepts a versioned id "
            "(MA0570.1) or a bare base id (MA0570, which resolves to the newest "
            "version). Unknown ids raise a typed NotFoundError."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "matrix_id": {
                    "type": "string",
                    "description": "JASPAR profile id, e.g. MA0570.1 or MA0570 (latest version)",
                },
            },
            "required": ["matrix_id"],
            "additionalProperties": False,
        },
        output_schema=JasparMotif.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="experimental_interactions",
        title="ThaleMine: Experimental Interactions",
        description=(
            "Fetch CURATED EXPERIMENTAL protein/genetic interaction partners for "
            "an Arabidopsis locus from ThaleMine (BAR's InterMine instance; free, "
            "no key), sourced from BioGRID, IntAct and PSI-MI. Unlike "
            "string_interactions (predicted / text-mined, scored) and "
            "bar_aiv_interactions (which returns GRN *paper references* for "
            "Arabidopsis, not partner pairs), every partner here carries the "
            "actual experimental provenance: detection method (two hybrid, pull "
            "down, genetic interference, ...), PSI-MI relationship type, physical "
            "vs genetic class, source database, and the PubMed IDs that reported "
            "it. ThaleMine emits one row per evidence record, so rows are "
            "aggregated to one entry per partner with evidence_count as a crude "
            "support signal; partners are ordered by that count. found=false "
            "means the gene is real but has no curated interaction on record — a "
            "normal outcome; an unknown locus raises a typed NotFoundError. "
            "Arabidopsis only (ThaleMine carries genes for taxon 3702; other "
            "organisms raise OrganismNotSupported)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "AGI locus, e.g. AT5G11260 (HY5)",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid. ThaleMine supports Arabidopsis only.",
                    "default": "arabidopsis_thaliana",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=ExperimentalInteractions.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="locus_gene_rifs",
        title="GeneRIF Functional Statements",
        description=(
            "Fetch curated GeneRIF functional statements for an Arabidopsis locus "
            "from ThaleMine (free, no key). A GeneRIF is a one-sentence, manually "
            "curated statement of what the gene does, each anchored to the PubMed "
            "ID of the publication that demonstrated it — dense, directly citable "
            "functional context that GO terms (locus_go_annotations) and raw "
            "abstracts (locus_literature) do not provide. Well-studied genes have "
            "many: HY5 (AT5G11260) has 114. Upstream order is preserved because "
            "ThaleMine supplies no meaningful ranking, so `truncated` means later "
            "statements were cut, not that they were less relevant. found=false "
            "means the gene exists but has no GeneRIF; an unknown locus raises a "
            "typed NotFoundError. Arabidopsis only."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "AGI locus, e.g. AT5G11260 (HY5)",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid. ThaleMine supports Arabidopsis only.",
                    "default": "arabidopsis_thaliana",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=GeneRifs.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="interpro_domains",
        title="InterPro: Protein Domains",
        description=(
            "Fetch the InterPro domain / family architecture for a locus "
            "(www.ebi.ac.uk/interpro; free, no key). Resolves the locus → "
            "UniProt accession, then returns the protein's InterPro entries — "
            "each with accession, name, type (domain / family / "
            "homologous_superfamily / …), source_database (Pfam appears here as "
            "source_database='pfam', not a separate tool), the integrated "
            "InterPro accession, and residue spans — plus a count_by_type "
            "rollup. A protein with no annotated domains returns found=true with "
            "an empty list; a locus with no UniProt entry raises a typed "
            "NotFoundError. domain_count is the true total even when the row "
            "list is page-capped. Works for all 12 organisms (UniProt-keyed). "
            "Defaults to arabidopsis_thaliana; pass organism= for other species."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "e.g. AT4G09760 (Arabidopsis), Os01g0100100 (rice RAP-DB)",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=InterProDomains.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="locus_variants",
        title="Known Variants",
        description=(
            "List natural (germline) variants overlapping a locus's genomic span "
            "via Ensembl (rest.ensembl.org; free, no key). Resolves the locus → "
            "gene coordinates, then returns EVA/dbSNP-sourced SNPs and indels with "
            "id, source, consequence class, alleles, and clinical significance. "
            "variant_count is the true overlap total; the variant list is capped "
            "for payload size with truncated flagged. Opens the variation axis "
            "(distinct from get_sequence / ensembl_region_query). Works for all 12 "
            "organisms. Defaults to arabidopsis_thaliana; pass organism= for other "
            "species."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "e.g. AT1G01010 (Arabidopsis), Os01g0100100 (rice RAP-DB)",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": ensembl_variation.MAX_VARIANTS,
                    "default": ensembl_variation.MAX_VARIANTS,
                    "description": (
                        "Max variant rows to return. 'variant_count' always reports the true pre-cap "
                        "total and 'truncated' says whether the cap bit."
                    ),
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=LocusVariants.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="vep_annotate",
        title="VEP: Variant Effect",
        description=(
            "Predict a variant's molecular consequences with Ensembl VEP "
            "(rest.ensembl.org; free, no key). Variant-first (not locus-first): "
            "supply an Ensembl region (chr:start-end:strand, e.g. '1:10000-10000:1') "
            "and an alternate allele (e.g. 'C'); returns the most-severe "
            "consequence plus one row per overlapping transcript (consequence "
            "terms, IMPACT, and SIFT when the variant is coding-missense; the "
            "polyphen fields stay null, as Ensembl runs PolyPhen for human only). "
            "found=false when Ensembl reports no overlapping feature. Works for all "
            "12 organisms. Defaults to arabidopsis_thaliana; pass organism= for "
            "other species."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "region": {
                    "type": "string",
                    "description": "Ensembl region chr:start-end:strand, e.g. '1:10000-10000:1'",
                },
                "allele": {
                    "type": "string",
                    "description": "Alternate allele, e.g. 'C' (or 'A/C', an insertion, etc.)",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
            },
            "required": ["region", "allele"],
            "additionalProperties": False,
        },
        output_schema=VepAnnotation.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="panther_family",
        title="PANTHER: Protein Family",
        description=(
            "Fetch the PANTHER protein-family classification for a locus "
            "(pantherdb.org; free, no key). Returns the PANTHER family and "
            "subfamily (id + name) plus curated GO terms grouped by aspect "
            "(molecular_function / biological_process / cellular_component), the "
            "PANTHER protein class, and pathways. found=false when PANTHER cannot "
            "map the locus; a mapped locus can still have a null family or "
            "subfamily, which means PANTHER assigns it none. Complements the sequence-homology tools "
            "(gramene_homologs / consensus_homologs) with an evolutionary-family "
            "view. Works for all 12 organisms. Defaults to arabidopsis_thaliana; "
            "pass organism= for other species."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "e.g. AT1G01060 (Arabidopsis), Os01g0100100 (rice RAP-DB)",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=PantherFamily.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="entry_members",
        title="Family / Domain Members",
        description=(
            "List every protein in one organism that carries an InterPro, Pfam or "
            "PANTHER entry, with the gene locus each maps to — the reverse of "
            "interpro_domains / panther_family (entry -> genes, not gene -> "
            "entries). One UniProt query (rest.uniprot.org; free, no key). Each "
            "member gives accession, symbol and locus; locus is the id the "
            "locus-keyed tools accept, or null when UniProt links the protein to "
            "no gene (e.g. an old cDNA submission). reviewed_only=true (default) "
            "keeps Swiss-Prot entries: complete for Arabidopsis and rice, empty "
            "for most other crops, so pass reviewed_only=false there. total is "
            "UniProt's count across all pages; when truncated=true, pass "
            "next_cursor back as cursor= for the next page. An entry absent from "
            "the organism is ok with total 0. Defaults to arabidopsis_thaliana."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "entry": {
                    "type": "string",
                    "pattern": "^(IPR\\d{6}|PF\\d{5}|PTHR\\d{5})$",
                    "description": "InterPro (IPR010525), Pfam (PF06507) or PANTHER family (PTHR31384)",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
                "reviewed_only": {
                    "type": "boolean",
                    "description": "Only Swiss-Prot (curated) proteins",
                    "default": True,
                },
                "page_size": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 500,
                    "default": 100,
                },
                "cursor": {
                    "type": "string",
                    "description": "next_cursor from the previous page; omit for the first",
                },
            },
            "required": ["entry"],
            "additionalProperties": False,
        },
        output_schema=EntryMembers.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="gene_tree_members",
        title="Gene Tree Members",
        description=(
            "List the member genes of an Ensembl Compara (plants) gene tree "
            "(rest.ensembl.org /genetree; free, no key). Name the tree by locus= "
            "(any member gene, with organism=) and Ensembl finds the tree that "
            "gene is in now, or by gene_tree_id=; exactly one. A gramene_homologs "
            "gene_tree_id comes from an older Compara release and may not exist "
            "here, so prefer locus=. Each member gives the "
            "locus (the id the locus-keyed tools accept), protein_id, species "
            "and taxid, and organism (the canonical slug, or null for a species "
            "outside this server's 12). target_organism= keeps one organism's "
            "members; "
            "omit it for every species. total counts members before limit; "
            "truncated=true when limit cut some off. gene_tree_id in the answer "
            "is the tree served. An unknown tree id, or a locus in no tree, is a "
            "not-found error."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "gene_tree_id": {
                    "type": "string",
                    "pattern": "^EPlGT\\d{14}$",
                    "description": "e.g. EPlGT00940000167082. Omit when passing locus.",
                },
                "locus": {
                    "type": "string",
                    "description": "Any member gene, e.g. AT1G01010; Ensembl finds its current tree. Omit when passing gene_tree_id.",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "default": "arabidopsis_thaliana",
                    "description": "The organism of locus — canonical slug, scientific or common name, or NCBI taxid.",
                },
                "target_organism": {
                    "type": ["string", "integer"],
                    "description": "Keep one organism's members — canonical slug, scientific or common name, or NCBI taxid. Omit for every species.",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 1000,
                    "default": 100,
                },
            },
            # Exactly one of gene_tree_id or locus, enforced by the backend: a
            # top-level oneOf/anyOf gets the whole tool list refused with a 400
            # by the Anthropic Messages API, not just this tool.
            "required": [],
            "additionalProperties": False,
        },
        output_schema=GeneTreeMembers.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="ensembl_plants_paralogs",
        title="Ensembl Plants: Paralogs",
        description=(
            "List the paralogues Ensembl Compara (plants) records for a plant "
            "locus (rest.ensembl.org /homology, type=paralogues; free, no key). "
            "Each row gives the paralogue's locus, its type — "
            "within_species_paralog, or other_paralog: Ensembl's 'ancient "
            "paralogues', inferred across a super tree, so the two genes can "
            "sit in different gene trees — the taxonomy_level of the "
            "duplication, perc_id/perc_pos and protein_id, closest first. "
            "gramene_homologs carries only within_species_paralog, so a gene "
            "can have paralogues here and none there. A paralogue list is not "
            "a family list: other_paralog can name a gene outside the family "
            "(AT2G23390, an acyl-CoA N-acyltransferase-like gene, is an "
            "other_paralog of the ARFs); test membership with "
            "interpro_domains. An empty list means Compara records no "
            "paralogue, not that the gene is single-copy (FLS2, AT5G46330, "
            "has none). found=false when Compara keeps no homology record for "
            "the gene at all (e.g. a non-coding gene); an id Ensembl does not "
            "know is a not-found error. total and counts_by_type count before "
            "limit; truncated=true when limit cut some off."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "e.g. AT1G19850 (Arabidopsis), Os04g0519700 (rice)",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 1000,
                    "default": 100,
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=EnsemblParalogs.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="ensembl_plants_assembly",
        title="Ensembl Plants: Assembly",
        description=(
            "Describe an organism's Ensembl assembly (rest.ensembl.org "
            "/info/assembly; free, no key): assembly name, GCA accession and "
            "date, the karyotype, and every top-level seq-region with its "
            "length. The names are the region values ensembl_region_query "
            "takes, and a start past a region's length is refused there, so "
            "a region walk can be planned before the first call. Karyotype "
            "regions come first, in karyotype order, then unplaced scaffolds "
            "and contigs, longest first. Names are Ensembl's: tomato's "
            "chromosomes are CM001064.4 and so on, not '1'. coord_system labels "
            "differ between assemblies (chromosome, scaffold, supercontig, "
            "primary_assembly), so in_karyotype, not coord_system, says which "
            "regions are chromosomes. total counts every region before limit; "
            "truncated=true when limit cut some off (soybean has over 1,100)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 2000,
                    "default": 100,
                },
            },
            "required": ["organism"],
            "additionalProperties": False,
        },
        output_schema=EnsemblAssembly.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="upstream_release",
        title="Upstream Release",
        description=(
            "Report the release a backend's own release endpoint calls current, "
            "for the backends whose answers state none (their tools' "
            "upstream_version is always null). It is read by a SEPARATE request "
            "at query time, so it is not proof of the release that answered any "
            "one call: read it before and after a run, and equal values mean no "
            "release changed in between. Never cached. ensembl_plants: the "
            "Ensembl Genomes release (e.g. '63'); string: the STRING release "
            "('12.0'); quickgo: the GO annotation load date and the GO ontology "
            "date; jaspar: the newest ACTIVE release (several are active at "
            "once); kegg: the pathway and genes last-update dates (KEGG has no "
            "release number). pdbe, aragwas and europe_pmc publish no data "
            "release: release is null and reason says why. Backends whose "
            "answers state or pin their release (UniProt, InterPro, PANTHER, "
            "AlphaFold, Gramene, ATTED-II, OrthoDB) are not listed: read "
            "upstream_version on their answers instead."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "backend": {
                    "type": "string",
                    "enum": list(releases.BACKENDS),
                    "description": "The backend whose current release to read",
                },
            },
            "required": ["backend"],
            "additionalProperties": False,
        },
        output_schema=UpstreamRelease.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="orthodb_orthologs",
        title="OrthoDB: Orthologs",
        description=(
            "Resolve a locus to its OrthoDB ortholog group and cross-species "
            "member genes (data.orthodb.org; free, no key). Searches at the "
            "Viridiplantae level, then returns the group metadata (name, "
            "evolutionary rate) and member genes grouped by organism (organism, "
            "gene id, description). organism_count is the true cluster total; the "
            "member list is capped with truncated flagged. found=false when the "
            "locus maps to no ortholog group; a symbol that matches several groups "
            "(ARF1) is refused with the candidate groups named. Works for all 12 "
            "organisms. NOTE: "
            "unlike the other locus tools, organism= does NOT scope the search — "
            "the group is resolved from the locus id alone at the Viridiplantae "
            "level, and organism is only validated and echoed back. Passing a "
            "mismatched organism therefore still returns the locus's real group. "
            "target_organism= DOES filter: it keeps only that organism's members, "
            "before the cap, so a 2,000-member group cannot hide rice or wheat "
            "behind 'limit'."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "e.g. AT1G01060 (Arabidopsis), Os01g0100100 (rice RAP-DB)",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid. Validated and echoed only: it does NOT scope the OrthoDB search, which keys on the locus id at the Viridiplantae level",
                    "default": "arabidopsis_thaliana",
                },
                "target_organism": {
                    "type": ["string", "integer"],
                    "description": (
                        "Keep only this organism's members (slug, scientific/common "
                        "name, or NCBI taxid), filtered BEFORE the cap. Adds "
                        "'member_count_all_organisms' for the whole group."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": orthodb.MAX_MEMBERS,
                    "default": orthodb.MAX_MEMBERS,
                    "description": (
                        "Max ortholog member rows to return. 'member_count' always reports the true pre-cap "
                        "total and 'truncated' says whether the cap bit."
                    ),
                },
                "cursor": {
                    "type": "string",
                    "description": "next_cursor from the previous page; omit for the first (#123)",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=OrthoDbOrthologs.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="aragwas_associations",
        title="AraGWAS: GWAS Associations",
        description=(
            "Fetch AraGWAS genome-wide association study hits for an Arabidopsis "
            "locus (aragwas.1001genomes.org; free, no key). Returns each "
            "significant SNP association overlapping the gene with its score "
            "(-log10 p), minor-allele frequency, the SNP's predicted molecular effect "
            "(impact, amino-acid change), and the phenotype/study it came from, "
            "including the study's own significance thresholds on the score's "
            "scale (study.thresholds), which the over_bonferroni / over_fdr / "
            "over_permutation flags are taken against. "
            f"Rows come strongest first, {aragwas.DEFAULT_LIMIT} per answer by default "
            f"(limit, up to {aragwas.MAX_LIMIT}); next_cursor resumes at the first row "
            "not returned. association_count is the true total even when page-capped. "
            "ARABIDOPSIS-ONLY — any other organism raises OrganismNotSupported. "
            "Defaults to arabidopsis_thaliana."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "Arabidopsis AGI locus, e.g. AT1G01060",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Arabidopsis only (the 1001 Genomes panel is A. thaliana)",
                    "default": "arabidopsis_thaliana",
                },
                "limit": {
                    "type": "integer",
                    "description": (
                        f"Max associations, strongest first (1–{aragwas.MAX_LIMIT}, "
                        f"default {aragwas.DEFAULT_LIMIT})"
                    ),
                    "default": aragwas.DEFAULT_LIMIT,
                    "minimum": 1,
                    "maximum": aragwas.MAX_LIMIT,
                },
                "cursor": {
                    "type": "string",
                    "description": "next_cursor from the previous page; omit for the first (#123)",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=AraGwasAssociations.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="arabidopsis_natural_variation",
        title="1001 Genomes: Natural Variation",
        description=(
            "Fetch 1001 Genomes natural-variation SNP effects for an Arabidopsis "
            "locus (tools.1001genomes.org; free, no key) — the variation observed "
            "across 1135 resequenced natural accessions. Returns per-SNP effect "
            "rows (chromosome, position, accession id, effect, impact, amino-acid "
            "change, transcript) plus the gene's genomic span. variant_count is the "
            "true row total even when capped. ARABIDOPSIS-ONLY — any other organism "
            "raises OrganismNotSupported. Defaults to arabidopsis_thaliana."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "Arabidopsis AGI locus, e.g. AT1G01060 (a bare AGI is transcript-scoped to .1)",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Arabidopsis only (the 1001 Genomes panel is A. thaliana)",
                    "default": "arabidopsis_thaliana",
                },
                "cursor": {
                    "type": "string",
                    "description": "next_cursor from the previous page; omit for the first (#123)",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=ArabidopsisNaturalVariation.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="batch_ensembl_plants_lookup_locus",
        title="Batch: Ensembl Plants Locus Metadata",
        description=(
            "Batch variant of ensembl_plants_lookup_locus. Uses Ensembl's "
            "native POST /lookup/id endpoint — one HTTP round-trip for "
            f"up to {batch.MAX_BATCH} loci, materially cheaper than N "
            "parallel GETs. Successes in results[] with the same shape as "
            "the single-locus tool. "
            "Retries 429/5xx via the shared `_http` helper (Retry-After "
            "capped at 60 s). Misses (loci with no record) still land in "
            "`errors[]` with the `[NotFoundError]` prefix; the whole batch "
            "only fails when the retry budget is exhausted."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "loci": _LOCI_SCHEMA,
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
            },
            "required": ["loci"],
            "additionalProperties": False,
        },
        output_schema=_BATCH_OUTPUT,
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="batch_get_gene_xrefs",
        title="Batch: Gene Cross-References",
        description=(
            "Batch variant of get_gene_xrefs. Fans out per-locus xref "
            f"lookups over Ensembl Plants in parallel (up to {batch.MAX_BATCH} "
            "loci). Each results[locus] is the full single-locus shape "
            "(count + xrefs[] + by_db rollup)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "loci": _LOCI_SCHEMA,
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
            },
            "required": ["loci"],
            "additionalProperties": False,
        },
        output_schema=_BATCH_OUTPUT,
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="batch_phytozome_lookup_locus",
        title="Batch: Phytozome Locus Metadata",
        description=(
            "Batch variant of phytozome_lookup_locus. Fans out per-locus "
            f"BioMart queries in parallel (up to {batch.MAX_BATCH} loci). "
            "Each results[locus] is the full single-locus row "
            "(organism_name, gene_name, chromosome, start/end/strand, description)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "loci": _LOCI_SCHEMA,
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
            },
            "required": ["loci"],
            "additionalProperties": False,
        },
        output_schema=_BATCH_OUTPUT,
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="batch_resolve_locus_to_uniprot",
        title="Batch: Resolve Locus → UniProt",
        description=(
            "Batch variant of resolve_locus_to_uniprot. Fans out per-locus "
            "UniProtKB searches in parallel (up to "
            f"{batch.MAX_BATCH} loci). Each results[locus] is the full "
            "single-locus record (primaryAccession + uniProtkbId + entryType "
            "+ geneNames + organism + sequenceLength + web_url + …)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "loci": _LOCI_SCHEMA,
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
            },
            "required": ["loci"],
            "additionalProperties": False,
        },
        output_schema=_BATCH_OUTPUT,
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="batch_locus_literature",
        title="Batch: Literature",
        description=(
            "Batch variant of locus_literature. Fans out per-locus Europe PMC "
            f"searches in parallel (up to {batch.MAX_BATCH} loci). Each "
            "results[locus] is the full single-locus payload (query + "
            "hitCount + returned + hits[])."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "loci": _LOCI_SCHEMA,
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
                "size": {
                    "type": "integer",
                    "description": "Max results per locus (1–25, default 10)",
                    "default": europe_pmc.DEFAULT_PAGE_SIZE,
                    "minimum": 1,
                    "maximum": europe_pmc.MAX_PAGE_SIZE,
                },
            },
            "required": ["loci"],
            "additionalProperties": False,
        },
        output_schema=_BATCH_OUTPUT,
        annotations=_READ_ONLY,
        _meta=_EDAM_LITERATURE,
    ),
    types.Tool(
        name="blast_sequence",
        title="BLAST: Sequence Search (NCBI)",
        description=(
            "Run a BLAST sequence-similarity search against NCBI BLAST URLAPI. "
            "Async Put/Get under the hood — submits the query, polls the RID "
            "(honoring NCBI's per-RID 60s floor), and returns the parsed top "
            "hits + raw text report excerpt. Programs: blastn / blastp / "
            "blastx / tblastn / tblastx. Database defaults to swissprot for "
            "protein programs, core_nt for nucleotide. Emits "
            "notifications/progress on each poll. A search still queued at "
            "max_wait (default 10 min) raises [UpstreamUnavailableError]; no "
            "tool takes its RID, so retry the call with a larger max_wait (a new "
            "search). The error gives the RID's NCBI web page. Set "
            "PLANT_GENOMICS_MCP_NCBI_EMAIL to identify the "
            "request per NCBI etiquette."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "sequence": {
                    "type": "string",
                    "description": "Raw or FASTA-formatted query sequence.",
                    "maxLength": 1_000_000,
                },
                "program": {
                    "type": "string",
                    "enum": ["blastn", "blastp", "blastx", "tblastn", "tblastx"],
                    "description": "BLAST program — default blastp.",
                    "default": "blastp",
                },
                "database": {
                    "type": "string",
                    "description": (
                        "NCBI BLAST database slug (e.g. swissprot, core_nt, "
                        "refseq_protein). Defaults to swissprot for protein "
                        "programs and core_nt for nucleotide programs."
                    ),
                },
                "hitlist_size": {
                    "type": "integer",
                    "description": "Max hits to return (default 10).",
                    "default": 10,
                    "minimum": 1,
                    "maximum": 100,
                },
                "expect": {
                    "type": "number",
                    "description": "E-value threshold (default 10).",
                    "default": 10.0,
                    "exclusiveMinimum": 0,
                },
                "megablast": {
                    "type": "boolean",
                    "description": "Enable megablast (blastn only). Default false.",
                    "default": False,
                },
                "poll_interval": {
                    "type": "number",
                    "description": "Seconds between polls; at least NCBI's per-RID 60s floor.",
                    "default": blast.DEFAULT_POLL_INTERVAL,
                    "minimum": blast.MIN_POLL_INTERVAL,
                },
                "max_wait": {
                    "type": "number",
                    "description": (
                        "Max seconds to wait for the search to finish, poll time "
                        "included, before raising UpstreamUnavailableError with "
                        "the RID preserved (default 600). The first poll waits at "
                        f"least {blast.MIN_CONTACT_INTERVAL:.0f}s after the submit "
                        "(NCBI's minimum contact interval), whatever max_wait is."
                    ),
                    "default": blast.DEFAULT_MAX_WAIT,
                    "exclusiveMinimum": 0,
                },
            },
            "required": ["sequence"],
            "additionalProperties": False,
        },
        output_schema=BlastResult.model_json_schema(),
        annotations=_READ_ONLY_NON_IDEMPOTENT,
        _meta=_EDAM_BLAST,
    ),
    types.Tool(
        name="batch_locus_go_annotations",
        title="Batch: GO Annotations",
        description=(
            "Batch variant of locus_go_annotations. Two-stage fanout — each "
            "locus is resolved to UniProt and then queried in QuickGO. Per-locus "
            "NotFoundError from either stage lands in errors[] with the typed "
            "prefix preserved. Capped at "
            f"{batch.MAX_BATCH} loci."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "loci": _LOCI_SCHEMA,
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
                "limit": {
                    "type": "integer",
                    "description": "Max annotations per locus from QuickGO (1–100, default 50)",
                    "default": quickgo.DEFAULT_LIMIT,
                    "minimum": 1,
                    "maximum": quickgo.MAX_LIMIT,
                },
            },
            "required": ["loci"],
            "additionalProperties": False,
        },
        output_schema=_BATCH_OUTPUT,
        annotations=_READ_ONLY,
        _meta=_EDAM_GO,
    ),
    types.Tool(
        name="batch_gramene_homologs",
        title="Batch: Gramene Homologs",
        description=(
            "Batch version of gramene_homologs. Up to 50 loci per call; "
            "shares the homology_type filter across all loci. Returns the "
            "standard batch envelope (count + results dict + errors dict)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "loci": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": 50,
                    "description": "List of locus identifiers (max 50)",
                },
                "homology_type": {
                    "type": "string",
                    "enum": ["ortholog", "paralog", "all"],
                    "default": "ortholog",
                },
                "target_organism": {
                    "type": ["string", "integer"],
                    "description": (
                        "Keep only homologs in this organism (slug, scientific/common "
                        "name, or NCBI taxid), filtered BEFORE the cap so a hub gene's "
                        "rice or wheat orthologs cannot be pushed past 'limit' by other "
                        "species. Adds 'organism' to every row and 'total_all_organisms'."
                    ),
                },
                "with_organism": {
                    "type": "boolean",
                    "default": False,
                    "description": (
                        "Add 'organism' (Gramene species slug, null when unknown) to "
                        "every row without filtering; one extra call per 100 rows (#130)"
                    ),
                },
            },
            "required": ["loci"],
            "additionalProperties": False,
        },
        output_schema=BatchEnvelope.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="batch_kegg_pathways",
        title="Batch: KEGG Pathways",
        description=(
            f"Batch version of kegg_pathways. Up to 50 loci per call. {_coverage('kegg_org_code')}"
        ),
        input_schema={
            "type": "object",
            "properties": {
                "loci": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": 50,
                },
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug, scientific or common name, or NCBI taxid; see the tool description for which KEGG covers",
                    "default": "arabidopsis_thaliana",
                },
            },
            "required": ["loci"],
            "additionalProperties": False,
        },
        output_schema=BatchEnvelope.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="batch_bar_gene_summary",
        title="Batch: BAR Gene Summary",
        description=(
            "Batch variant of bar_gene_summary. Fans out per-locus BAR "
            "ThaleMine + GAIA-aliases calls in parallel (up to "
            f"{batch.MAX_BATCH} loci). Each results[locus] is the full "
            "single-locus payload (curator summary, computational "
            "description, NCBI Gene ID, cross-DB aliases). Arabidopsis only."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "loci": _LOCI_SCHEMA,
            },
            "required": ["loci"],
            "additionalProperties": False,
        },
        output_schema=_BATCH_OUTPUT,
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="batch_bar_aiv_interactions",
        title="Batch: BAR Predicted Interactions",
        description=(
            "Batch variant of bar_aiv_interactions. Fans out per-locus "
            "BAR AIV calls in parallel (up to "
            f"{batch.MAX_BATCH} loci); all loci in a single call share "
            "the same organism. Each results[locus] is the full single-"
            "locus payload (kind=grn_papers for Arabidopsis with `papers` "
            "list, kind=ppi_predictions for rice with `partners` list)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "loci": _LOCI_SCHEMA,
                "organism": {
                    "type": ["string", "integer"],
                    "description": "arabidopsis_thaliana or oryza_sativa — slug, scientific/common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
            },
            "required": ["loci"],
            "additionalProperties": False,
        },
        output_schema=_BATCH_OUTPUT,
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="batch_string_interactions",
        title="Batch: STRING Interactions",
        description=(
            "Batch version of string_interactions. Up to 50 inputs per call. "
            "The argument was called loci_or_accessions before #129; that "
            "name is still accepted, deprecated."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "loci": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": 50,
                },
                "limit": {"type": "integer", "default": 20, "minimum": 1, "maximum": 500},
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
            },
            "required": ["loci"],
            "additionalProperties": False,
        },
        output_schema=BatchEnvelope.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="atted_coexpression",
        title="ATTED-II: Coexpression",
        description=(
            "Fetch co-expressed gene neighbors from ATTED-II (atted.jp, "
            "API v5) for a plant locus. Returns top_n neighbors with "
            "target locus + NCBI Entrez gene ID + score (higher = "
            "stronger coexpression), in the index the release declares "
            "as score_type: 'z' for Ath-u.c4-0, 'LSmr' (logit score) for "
            "the other releases. The ATTED-II release "
            "(e.g. Ath-u.c4-0 for Arabidopsis, Osa-u.c1-0 for rice) is "
            f"resolved per-organism. {_coverage('atted_release')} A locus "
            "that is not in the organism's release raises NotFoundError. "
            "Pairs with string_interactions to "
            "surface high-confidence functional partners (interactors "
            "that are also coexpressed)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {
                    "type": "string",
                    "description": "Plant locus, e.g. AT1G01010 (Arabidopsis) or Os01g0100100 (rice)",
                },
                "organism": {
                    "type": ["string", "integer"],
                    "default": "arabidopsis_thaliana",
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                },
                "top_n": {
                    "type": "integer",
                    "default": 25,
                    "minimum": 1,
                    "maximum": 300,
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=AttedCoexpression.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="batch_atted_coexpression",
        title="Batch: ATTED-II Coexpression",
        description=(
            "Batch version of atted_coexpression. Up to 50 loci per call. "
            f"{_coverage('atted_release')}"
        ),
        input_schema={
            "type": "object",
            "properties": {
                "loci": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": 50,
                },
                "organism": {
                    "type": ["string", "integer"],
                    "default": "arabidopsis_thaliana",
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                },
                "top_n": {"type": "integer", "default": 25, "minimum": 1, "maximum": 300},
            },
            "required": ["loci"],
            "additionalProperties": False,
        },
        output_schema=BatchEnvelope.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM,
    ),
    types.Tool(
        name="analyze_locus_synth",
        title="Synthesis: Locus Overview",
        description=(
            "Synthesis: one-call equivalent of the analyze_locus prompt. "
            "Resolves a locus through Ensembl Plants and UniProt in parallel, "
            "then fans out to xrefs, Europe PMC, and QuickGO. Returns a "
            "SynthesisEnvelope with per-step status and a reconciled summary "
            "flagging cross-source name/accession disagreements. result is null "
            "only when neither Ensembl nor UniProt resolves the locus; if one "
            "fails, its record is null, its step is in failed_steps, and the "
            "rest is returned."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {"type": "string", "description": "Locus name, e.g. AT1G01010"},
                "organism": {
                    "type": ["string", "integer"],
                    "default": "arabidopsis_thaliana",
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=SynthesisEnvelope.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM_SYNTHESIS,
    ),
    types.Tool(
        name="find_homologs_synth",
        title="Synthesis: Homolog Search",
        description=(
            "Synthesis: one-call equivalent of the find_homologs prompt. "
            "Runs BLAST then resolves UniProt-shaped subject accessions via "
            "the batch UniProt helper. Returns ranked hits each annotated with "
            "their UniProt record (null if the subject is not a UniProt "
            "accession, UniProt has no entry for it, or the lookup failed) and "
            "uniprot_error: null unless the lookup failed, then the "
            "'[ExceptionClass] message' of the failure."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "sequence": {
                    "type": "string",
                    "description": "Query sequence (protein or nucleotide)",
                    "maxLength": 1_000_000,
                },
                "program": {
                    "type": "string",
                    "enum": ["blastn", "blastp", "blastx", "tblastn", "tblastx"],
                    "default": "blastp",
                },
                "top_n": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
            },
            "required": ["sequence"],
            "additionalProperties": False,
        },
        output_schema=SynthesisEnvelope.model_json_schema(),
        annotations=_READ_ONLY_NON_IDEMPOTENT,
        _meta=_EDAM_SYNTHESIS,
    ),
    types.Tool(
        name="biological_context_synth",
        title="Synthesis: Biological Context",
        description=(
            "Synthesis: one-call equivalent of the biological_context prompt. "
            "Resolves UniProt accession, then fans out to Gramene homologs, "
            "KEGG pathways, STRING-DB partners, and ATTED-II coexpression in "
            "parallel. Adds a consensus_partners ranking that merges STRING + "
            "ATTED scores per gene. STRING 12.5 names partners by UniProt "
            "accession, so one extra UniProt query maps them to loci first "
            "(step map_string_partners_to_loci); partners with no locus are "
            "left out and listed in consensus_unmapped_string_partners. If that "
            "mapping fails, consensus_partners is null and "
            "consensus_partners_note is 'identifier_spaces_differ'."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {"type": "string"},
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
                "top_n": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=SynthesisEnvelope.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM_SYNTHESIS,
    ),
    types.Tool(
        name="consensus_homologs",
        title="Synthesis: Consensus Homologs",
        description=(
            "Synthesis: cross-source homology consensus. Resolves UniProt + "
            "FASTA sequence, then runs Gramene homology calls and NCBI BLAST "
            "in parallel. Dedupes hits by UniProt accession and scores "
            "by n_sources * mean_identity — Gramene contributes identity=1.0, "
            "BLAST contributes pident/100. The query's own UniProt entry (BLAST's "
            "self-hit) is not listed."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {"type": "string"},
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
                "top_n": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=SynthesisEnvelope.model_json_schema(),
        annotations=_READ_ONLY_NON_IDEMPOTENT,
        _meta=_EDAM_SYNTHESIS,
    ),
    types.Tool(
        name="gene_report",
        title="Synthesis: Gene Report (Markdown dossier)",
        description=(
            "Synthesis: one-shot 'tell me about this gene' dossier. Resolves a "
            "locus through Ensembl Plants + UniProt, then fans out to "
            "cross-references, KEGG pathways, STRING interactors, Europe PMC "
            "literature, and QuickGO GO terms. Returns a SynthesisEnvelope whose "
            "result.markdown is a rendered Markdown gene dossier (the headline "
            "output) alongside a structured result.sections mirror; each "
            "backend payload appears once, under sections, while steps[] carries "
            "status and per-step timing only. The literature section carries no "
            "abstracts (abstracts_included: false) and the GO section no withFrom "
            "(with_from_included: false); locus_literature and "
            "locus_go_annotations return them. result.gene_names labels the "
            "Ensembl and UniProt gene names separately when they differ. Any "
            "single backend failure degrades that section to an 'Unavailable' "
            "note; the rest of the dossier still renders."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "locus": {"type": "string", "description": "Locus name, e.g. AT1G01010"},
                "organism": {
                    "type": ["string", "integer"],
                    "description": "Plant organism — accepts canonical slug (arabidopsis_thaliana), scientific or common name, or NCBI taxid",
                    "default": "arabidopsis_thaliana",
                },
                "top_n": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 50,
                    "default": 10,
                    "description": "Caps GO terms, pathways, interactors, xrefs, and papers per section",
                },
            },
            "required": ["locus"],
            "additionalProperties": False,
        },
        output_schema=SynthesisEnvelope.model_json_schema(),
        annotations=_READ_ONLY,
        _meta=_EDAM_SYNTHESIS,
    ),
]

# #131: one batch form for every tool keyed by a single locus, rather than a
# batch_* per tool. Derived from the schemas above, so a locus tool added
# later is batchable without touching this.
BATCHABLE_LOCUS_TOOLS: tuple[str, ...] = tuple(
    sorted(
        str(tool.name)
        for tool in TOOLS
        if tool.input_schema.get("required") == ["locus"]
        and not str(tool.name).startswith("batch_")
    )
)
# Refused inside `args`: the batch supplies `locus`, and a cursor continues
# one locus's list, so it cannot apply to every locus in the batch.
_BATCH_CALL_RESERVED = ("locus", "cursor")

TOOLS.append(
    types.Tool(
        name="batch_locus_call",
        title="Batch: Any Locus Tool",
        description=(
            "Run one locus-keyed tool over up to 50 loci in one call (#131). "
            "'tool' names any tool whose only required argument is 'locus' "
            "(interpro_domains, alphafold_structure, panther_family, "
            "orthodb_orthologs, gene_report, ...); 'args' holds that tool's "
            "other arguments, shared by every locus and checked against its "
            "schema once before any call. Returns the standard batch envelope: "
            "results keyed by locus, each exactly what the single tool returns, "
            "and per-locus errors. The dedicated batch_* tools remain."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "tool": {"type": "string", "enum": list(BATCHABLE_LOCUS_TOOLS)},
                "loci": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": batch.MAX_BATCH,
                    "description": f"Locus identifiers (max {batch.MAX_BATCH})",
                },
                "args": {
                    "type": "object",
                    "default": {},
                    "description": (
                        "The tool's arguments other than 'locus' (and not 'cursor'), "
                        'e.g. {"organism": "oryza_sativa"}'
                    ),
                },
            },
            "required": ["tool", "loci"],
            "additionalProperties": False,
        },
        output_schema=BatchEnvelope.model_json_schema(),
        annotations=_READ_ONLY_NON_IDEMPOTENT,
        _meta=_EDAM,
    )
)


# ---- argument validation ----------------------------------------------------
# Every tool above declares a complete JSON Schema, and nothing enforced it:
# the mcp SDK's lowlevel Server passes a call's `arguments` straight to the
# handler, so `inputSchema` was documentation that clients were trusted to
# have read. A JSON value of the wrong type therefore reached backends
# annotated `str | int` and failed as whatever raw Python error they touched
# first (issue #118, found by the nightly fuzz: `organism: 3.5` ->
# `AttributeError: 'float' object has no attribute 'strip'` out of
# organisms.resolve, with `locus` and `matrix_id` equally exposed through the
# validators module).
#
# Validating here — one place, driven by each tool's own declared schema — is
# what makes the advertised contract true for every tool at once, including
# tools added later. The draft is pinned rather than inferred from `$schema`
# (these schemas do not declare one) so a jsonschema upgrade cannot quietly
# change which keywords bind.
_TOOL_SCHEMAS: dict[str, dict[str, Any]] = {str(tool.name): tool.input_schema for tool in TOOLS}
_TOOL_VALIDATORS: dict[str, Draft202012Validator] = {
    name: Draft202012Validator(schema) for name, schema in _TOOL_SCHEMAS.items()
}

# Issue #229: jsonschema builds each error message with repr(instance), and
# repr recurses once per nesting level, so a deep enough argument raised
# RecursionError out of the validator instead of InvalidArguments — at a depth
# that moved with the caller's stack. No schema here describes an argument
# more than a few levels deep (tests/test_tool_argument_validation.py pins the
# cap above all of them), so depth is bounded before jsonschema sees the
# value. The walk is iterative: a recursive check would fail the same way.
_MAX_ARGUMENT_DEPTH = 32


def _exceeds_depth(value: Any) -> bool:
    """True if ``value`` has more than ``_MAX_ARGUMENT_DEPTH`` container levels."""
    stack: list[tuple[Any, int]] = [(value, 0)]
    while stack:
        node, depth = stack.pop()
        if isinstance(node, dict):
            children: Any = node.values()
        elif isinstance(node, list):
            children = node
        else:
            continue
        if depth >= _MAX_ARGUMENT_DEPTH:
            return True
        stack.extend((child, depth + 1) for child in children)
    return False


def _non_finite(value: Any) -> bool:
    """True if ``value`` holds a NaN or infinite float at any depth."""
    # Every node is read once from a list that only grows, so the walk ends
    # when no node adds more. A ``while stack: stack.pop()`` walk ran forever
    # if the pop was lost, a hang no test can fail on, only time out (#96).
    nodes: list[Any] = [value]
    for node in nodes:
        if isinstance(node, float) and not math.isfinite(node):
            return True
        if isinstance(node, dict):
            nodes.extend(node.values())
        elif isinstance(node, list):
            nodes.extend(node)
    return False


def _validate_arguments(name: str, arguments: dict[str, Any]) -> None:
    """Refuse a tool call whose arguments violate the tool's declared schema.

    An unknown tool name has no schema to check against and falls through
    untouched: ``_dispatch`` owns that case (``unknown tool: <name>``) and
    tests/test_server_dispatch.py pins the message.

    ``best_match`` picks one error out of the iterator so the text is a single
    stable sentence rather than a dump whose shape depends on how many
    keywords the call violated.
    """
    validator = _TOOL_VALIDATORS.get(name)
    if validator is None:
        return
    for key, value in arguments.items():
        if _exceeds_depth(value):
            raise InvalidArguments(
                f"{name}: {key}: nested deeper than {_MAX_ARGUMENT_DEPTH} levels"
            )
        # JSON Schema's minimum / maximum are comparisons, all False for NaN, so
        # a NaN passed every bound (fuzz #261: poll_interval reached
        # asyncio.sleep). No tool takes a non-finite number.
        if _non_finite(value):
            raise InvalidArguments(f"{name}: {key}: not a finite number")
    error = best_match(validator.iter_errors(arguments))
    if error is None:
        return
    field = "/".join(str(part) for part in error.absolute_path)
    detail = f"{field}: {error.message}" if field else error.message
    raise InvalidArguments(f"{name}: {detail}")


# Renamed arguments (#129): old name -> the name the schema advertises. Mapped
# before validation, so the schema lists only the new name (required, as every
# other tool's is) while callers of the old one keep working.
_DEPRECATED_ARGUMENTS: dict[str, dict[str, str]] = {
    "string_interactions": {"locus_or_accession": "locus"},
    "batch_string_interactions": {"loci_or_accessions": "loci"},
}


def _rename_deprecated_arguments(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """``arguments`` with each deprecated name moved to its current one."""
    renames = _DEPRECATED_ARGUMENTS.get(name, {})
    out = dict(arguments)
    for old, new in renames.items():
        if old not in out:
            continue
        if new in out:
            raise InvalidArguments(
                f"{name}: pass {new!r} or its deprecated alias {old!r}, not both"
            )
        out[new] = out.pop(old)
    return out


# mcp 2.x removed the @server.list_tools() / @server.call_tool() decorator
# family. Handlers are constructor arguments now (see the Server(...) call at
# the bottom of this module), they take (ctx, params) instead of unpacked
# arguments, and each must return a *Result object — a bare list is rejected.
# The server object therefore has to be constructed AFTER these are defined.


# Output schemas are about two thirds of the bytes in ``tools/list``. A client
# that loads every definition before its first call pays for all of them, so
# this switch leaves them out. Off unless set; results are unchanged.
OMIT_OUTPUT_SCHEMAS_ENV = "PLANT_GENOMICS_MCP_OMIT_OUTPUT_SCHEMAS"
_SWITCH_ON = ("1", "true", "yes", "on")
_SWITCH_OFF = ("", "0", "false", "no", "off")


def omit_output_schemas() -> bool:
    """Whether ``tools/list`` leaves out each tool's ``outputSchema``.

    Unset is off. A value that is neither on nor off raises: a typo that read
    as either would change what every client is told without saying so.
    """
    raw = os.environ.get(OMIT_OUTPUT_SCHEMAS_ENV)
    if raw is None:
        return False
    value = raw.strip().lower()
    if value in _SWITCH_ON:
        return True
    if value in _SWITCH_OFF:
        return False
    raise ValueError(
        f"{OMIT_OUTPUT_SCHEMAS_ENV} must be one of {'/'.join(_SWITCH_ON)} or "
        f"0/false/no/off, got {raw!r}"
    )


def check_startup_env() -> None:
    """Refuse to start on a switch value that cannot be read (both transports)."""
    try:
        omit_output_schemas()
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc


async def _list_tools(
    ctx: ServerRequestContext,
    params: types.PaginatedRequestParams | None,
) -> types.ListToolsResult:
    if not omit_output_schemas():
        return types.ListToolsResult(tools=TOOLS)
    # Copies: TOOLS keeps its schemas for the next request and for the tests
    # that check every result against them.
    return types.ListToolsResult(
        tools=[tool.model_copy(update={"output_schema": None}) for tool in TOOLS]
    )


# ---- resources --------------------------------------------------------------
# Read-only metadata surface (cache stats, supported organisms, backend status).
# See plant_genomics_mcp.resources for the URI catalog and payload builders.


async def _list_resources(
    ctx: ServerRequestContext,
    params: types.PaginatedRequestParams | None,
) -> types.ListResourcesResult:
    return types.ListResourcesResult(resources=resources.RESOURCES)


async def _read_resource(
    ctx: ServerRequestContext,
    params: types.ReadResourceRequestParams,
) -> types.ReadResourceResult:
    # 1.x accepted the SDK's ReadResourceContents helper straight back; 2.x
    # wants wire types, so map onto TextResourceContents here. Every resource
    # we serve is text (JSON or markdown) — bytes would need BlobResourceContents.
    # mcp >= 2.4 sends only an MCPError's message to the client; any other
    # exception reaches it as a bare "Internal server error", so an unknown
    # URI is refused here, before the read, as MCPError.
    if params.uri not in {resource.uri for resource in resources.RESOURCES}:
        raise MCPError(code=types.INVALID_PARAMS, message=f"unknown resource URI: {params.uri}")
    contents = await resources.read_resource(params.uri)
    return types.ReadResourceResult(
        contents=[
            types.TextResourceContents(
                uri=params.uri,
                mime_type=item.mime_type,
                text=item.content if isinstance(item.content, str) else item.content.decode(),
            )
            for item in contents
        ]
    )


# ---- prompts ----------------------------------------------------------------
# Parameterized natural-language workflows (analyze_locus, find_homologs).
# See plant_genomics_mcp.prompts for the catalog and renderers.


async def _list_prompts(
    ctx: ServerRequestContext,
    params: types.PaginatedRequestParams | None,
) -> types.ListPromptsResult:
    return types.ListPromptsResult(prompts=prompts.PROMPTS)


async def _get_prompt(
    ctx: ServerRequestContext,
    params: types.GetPromptRequestParams,
) -> types.GetPromptResult:
    # mcp >= 2.4 sends only an MCPError's message to the client; re-raise ours
    # as one so the [NotFoundError] prefix still reaches it.
    try:
        return await prompts.get_prompt(params.name, params.arguments)
    except PlantGenomicsError as exc:
        raise MCPError(code=types.INVALID_PARAMS, message=str(exc)) from exc


# ---- dispatch ---------------------------------------------------------------


async def _resolve_then_go_annotations(
    client: httpx.AsyncClient,
    locus: str,
    organism: str | int,
    limit: int,
    cursor: str | None = None,
) -> dict[str, Any]:
    """Locus → UniProt accession → QuickGO annotations.

    Propagates NotFoundError from either step — a locus with no UniProt
    entry can't be queried in QuickGO, so the caller gets a typed error
    rather than an empty result that hides the resolution failure.
    """
    up = await uniprot.lookup_locus(client, locus, organism=organism)
    accession = up["primaryAccession"]
    go = await quickgo.lookup_by_uniprot(client, accession, limit=limit, cursor=cursor)
    # Issue #132: pass QuickGO's answer through whole. A hand-copied key
    # list here dropped every field added to it later (upstream_version).
    return {"locus": locus, **go}


async def _dispatch(
    name: str, args: dict[str, Any], client: httpx.AsyncClient | None = None
) -> Any:
    """Run tool ``name``; on ``client`` when given (left open), else on a client of its own.

    ``batch_locus_call`` passes its own client to each per-locus call: one
    client per locus opened N+1 connection pools for a batch of N.
    """
    async with (
        contextlib.nullcontext(client) if client is not None else httpx.AsyncClient()
    ) as client:
        match name:
            case "ensembl_plants_lookup_locus":
                return await ensembl_plants.lookup_locus(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                )
            case "get_gene_xrefs":
                return await ensembl_plants.lookup_xrefs(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                )
            case "get_sequence":
                return await ensembl_plants.get_sequence(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                    seq_type=args.get("seq_type", "protein"),
                )
            case "ensembl_region_query":
                return await ensembl_plants.region_query(
                    client,
                    args["region"],
                    args["start"],
                    args["end"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                    feature=args.get("feature", "gene"),
                )
            case "go_enrichment":
                return await gprofiler.go_enrichment(
                    client,
                    args["loci"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                    sources=args.get("sources"),
                    background=args.get("background"),
                    user_threshold=args.get("user_threshold", gprofiler.DEFAULT_THRESHOLD),
                    top_n=args.get("top_n", gprofiler.DEFAULT_TOP_N),
                )
            case "phytozome_lookup_locus":
                return await phytozome.lookup_locus(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                )
            case "resolve_locus_to_uniprot":
                return await uniprot.lookup_locus(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                )
            case "uniprot_id_mapping":
                return await uniprot_idmapping.map_ids(
                    client,
                    args["ids"],
                    from_db=args.get("from_db", "Ensembl_Genomes"),
                )
            case "maize_gene_model_translation":
                return await maizegdb.translate_gene_models(
                    client,
                    args["ids"],
                    direction=args.get("direction", "v4_to_v5"),
                )
            case "locus_literature":
                return await europe_pmc.lookup_locus(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                    size=args.get("size", europe_pmc.DEFAULT_PAGE_SIZE),
                    include_abstract=args.get("include_abstract", True),
                    cursor=args.get("cursor"),
                )
            case "locus_go_annotations":
                return await _resolve_then_go_annotations(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                    limit=args.get("limit", quickgo.DEFAULT_LIMIT),
                    cursor=args.get("cursor"),
                )
            case "locus_plant_ontology":
                return await planteome.lookup_locus(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                    limit=args.get("limit", planteome.DEFAULT_LIMIT),
                )
            case "tair_locus_info":
                # Silent upgrade (Wave A.6.8): delegates to bar.gene_summary.
                # MCP tool name preserved; body now returns real BAR/ThaleMine
                # curator summary instead of a subscription_required stub.
                return await tair.lookup_locus(client, args["locus"])
            case "plantcyc_locus_info":
                # v1.13: real PMN metabolic annotation (was a subscription-gated
                # stub; the API is free — see plant_genomics_mcp.plantcyc docstring).
                return await plantcyc.lookup_locus(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                )
            case "alphafold_structure":
                return await alphafold.lookup_locus(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                )
            case "experimental_structures":
                return await pdbe.lookup_locus(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                )
            case "interpro_domains":
                return await interpro.lookup_locus(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                )
            case "tf_binding_motifs":
                return await jaspar.lookup_locus(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                )
            case "jaspar_motif":
                return await jaspar.lookup_matrix(client, args["matrix_id"])
            case "experimental_interactions":
                return await thalemine.lookup_interactions(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                )
            case "locus_gene_rifs":
                return await thalemine.lookup_gene_rifs(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                )
            case "locus_variants":
                return await ensembl_variation.locus_variants(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                    limit=args.get("limit"),
                )
            case "vep_annotate":
                return await ensembl_variation.vep_annotate(
                    client,
                    args["region"],
                    args["allele"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                )
            case "panther_family":
                return await panther.lookup_locus(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                )
            case "entry_members":
                return await uniprot.entry_members(
                    client,
                    args["entry"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                    reviewed_only=args.get("reviewed_only", True),
                    page_size=args.get("page_size", uniprot.ENTRY_MEMBERS_DEFAULT_PAGE),
                    cursor=args.get("cursor"),
                )
            case "gene_tree_members":
                return await ensembl_plants.gene_tree_members(
                    client,
                    args.get("gene_tree_id"),
                    locus=args.get("locus"),
                    organism=args.get("organism", "arabidopsis_thaliana"),
                    target_organism=args.get("target_organism"),
                    limit=args.get("limit", ensembl_plants.GENE_TREE_MEMBERS_DEFAULT_LIMIT),
                )
            case "ensembl_plants_paralogs":
                return await ensembl_plants.paralogs(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                    limit=args.get("limit", ensembl_plants.PARALOGS_DEFAULT_LIMIT),
                )
            case "ensembl_plants_assembly":
                # The organism is this tool's identifier: required, positional.
                return await ensembl_plants.assembly(
                    client,
                    args["organism"],
                    limit=args.get("limit", ensembl_plants.ASSEMBLY_DEFAULT_LIMIT),
                )
            case "upstream_release":
                return await releases.upstream_release(client, args["backend"])
            case "orthodb_orthologs":
                return await orthodb.lookup_locus(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                    limit=args.get("limit"),
                    target_organism=args.get("target_organism"),
                    cursor=args.get("cursor"),
                )
            case "aragwas_associations":
                return await aragwas.lookup_locus(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                    cursor=args.get("cursor"),
                    limit=args.get("limit", aragwas.DEFAULT_LIMIT),
                )
            case "arabidopsis_natural_variation":
                return await onekg.lookup_locus(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                    cursor=args.get("cursor"),
                )
            case "batch_ensembl_plants_lookup_locus":
                return await batch.batch_ensembl_plants_lookup_locus(
                    client,
                    args["loci"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                )
            case "batch_get_gene_xrefs":
                return await batch.batch_get_gene_xrefs(
                    client,
                    args["loci"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                )
            case "batch_phytozome_lookup_locus":
                return await batch.batch_phytozome_lookup_locus(
                    client,
                    args["loci"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                )
            case "batch_resolve_locus_to_uniprot":
                return await batch.batch_resolve_locus_to_uniprot(
                    client,
                    args["loci"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                )
            case "batch_locus_literature":
                return await batch.batch_locus_literature(
                    client,
                    args["loci"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                    size=args.get("size", europe_pmc.DEFAULT_PAGE_SIZE),
                )
            case "blast_sequence":
                return await blast.blast_sequence(
                    client,
                    args["sequence"],
                    program=args.get("program", "blastp"),
                    database=args.get("database"),
                    hitlist_size=args.get("hitlist_size", 10),
                    expect=args.get("expect", 10.0),
                    megablast=args.get("megablast", False),
                    poll_interval=args.get("poll_interval", blast.DEFAULT_POLL_INTERVAL),
                    max_wait=args.get("max_wait", blast.DEFAULT_MAX_WAIT),
                )
            case "batch_locus_go_annotations":
                return await batch.batch_locus_go_annotations(
                    client,
                    args["loci"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                    limit=args.get("limit", quickgo.DEFAULT_LIMIT),
                )
            case "batch_kegg_pathways":
                return await batch.batch_kegg_pathways(
                    client,
                    args["loci"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                )
            case "bar_gene_summary":
                return await bar.gene_summary(client, args["locus"])
            case "batch_bar_gene_summary":
                return await batch.batch_bar_gene_summary(client, args["loci"])
            case "bar_efp_expression":
                return await bar.efp_expression(client, args["locus"])
            case "bar_aiv_interactions":
                return await bar.aiv_interactions(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                )
            case "batch_bar_aiv_interactions":
                return await batch.batch_bar_aiv_interactions(
                    client,
                    args["loci"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                )
            case "batch_string_interactions":
                return await batch.batch_string_interactions(
                    client,
                    args["loci"],
                    limit=args.get("limit", string_db.DEFAULT_LIMIT),
                    organism=args.get("organism", "arabidopsis_thaliana"),
                )
            case "batch_gramene_homologs":
                return await batch.batch_gramene_homologs(
                    client,
                    args["loci"],
                    homology_type=args.get("homology_type", "ortholog"),
                    target_organism=args.get("target_organism"),
                    with_organism=args.get("with_organism", False),
                )
            case "kegg_pathways":
                return await kegg.lookup_pathways(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                )
            case "string_interactions":
                return await string_db.lookup_partners(
                    client,
                    args["locus"],
                    limit=args.get("limit", string_db.DEFAULT_LIMIT),
                    organism=args.get("organism", "arabidopsis_thaliana"),
                )
            case "atted_coexpression":
                return await atted.lookup_coexpression(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                    top_n=args.get("top_n", atted.DEFAULT_TOP_N),
                )
            case "batch_atted_coexpression":
                return await batch.batch_atted_coexpression(
                    client,
                    args["loci"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                    top_n=args.get("top_n", atted.DEFAULT_TOP_N),
                )
            case "gramene_homologs":
                return await gramene.lookup_homologs(
                    client,
                    args["locus"],
                    homology_type=args.get("homology_type", "ortholog"),
                    limit=args.get("limit"),
                    target_organism=args.get("target_organism"),
                    cursor=args.get("cursor"),
                    with_organism=args.get("with_organism", False),
                )
            case "analyze_locus_synth":
                env = await synthesis.analyze_locus_synth(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                )
                return env.model_dump()
            case "find_homologs_synth":
                env = await synthesis.find_homologs_synth(
                    client,
                    args["sequence"],
                    program=args.get("program", "blastp"),
                    top_n=args.get("top_n", 10),
                )
                return env.model_dump()
            case "biological_context_synth":
                env = await synthesis.biological_context_synth(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                    top_n=args.get("top_n", 10),
                )
                return env.model_dump()
            case "consensus_homologs":
                env = await synthesis.consensus_homologs(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                    top_n=args.get("top_n", 10),
                )
                return env.model_dump()
            case "gene_report":
                env = await synthesis.gene_report(
                    client,
                    args["locus"],
                    organism=args.get("organism", "arabidopsis_thaliana"),
                    top_n=args.get("top_n", 10),
                )
                return env.model_dump()
            case "batch_locus_call":
                return await _batch_locus_call(
                    client, args["tool"], args["loci"], args.get("args") or {}
                )
            case _:
                raise ValueError(f"unknown tool: {name}")


async def _batch_locus_call(
    client: httpx.AsyncClient, tool: str, loci: list[str], shared: dict[str, Any]
) -> dict[str, Any]:
    """``tool`` once per locus through the same path a single call takes.

    The shared arguments are renamed and validated against ``tool``'s own
    schema before the fan-out, so a bad argument is one refusal, not one
    copied error per locus (the #139 lesson for batch forms).
    """
    if tool not in BATCHABLE_LOCUS_TOOLS:
        raise InvalidArguments(f"batch_locus_call: {tool!r} is not a locus-keyed tool")
    reserved = [key for key in _BATCH_CALL_RESERVED if key in shared]
    if reserved:
        raise InvalidArguments(f"batch_locus_call: args may not carry {', '.join(reserved)}")
    loci = batch._bound(loci)
    calls = {
        locus: _rename_deprecated_arguments(tool, {**shared, "locus": locus}) for locus in loci
    }
    _validate_arguments(tool, calls[loci[0]])
    results, errors = await batch._gather(loci, lambda locus: _dispatch(tool, calls[locus], client))
    return batch._envelope(tool, loci, results, errors)


async def _call_tool(
    ctx: ServerRequestContext,
    params: types.CallToolRequestParams,
) -> types.CallToolResult:
    """Run the dispatcher and wrap its dict in a CallToolResult.

    Under 1.x this returned the dict bare and the SDK built both
    ``structuredContent`` (= the dict) and a ``content[]`` of TextContent(JSON)
    for backwards compat. 2.x hands that job to us, so both halves are
    constructed here — dropping either one silently changes what clients see.

    The error path is the migration's real hazard. 1.x routed a raised
    PlantGenomicsError through the SDK's outer ``except Exception``, which
    turned it into ``_make_error_result(str(exc))``; 2.x removed that
    conversion, so an uncaught exception would escape as a protocol-level
    crash instead of the documented ``is_error`` result. Catching it here
    preserves the wire contract that tests/test_server_stdio.py asserts:
    PlantGenomicsError.__str__ prepends ``[ClassName]``, so the failure type
    survives into the payload.

    If the client passed a ``progress_token`` in the request meta, install a
    Reporter on the contextvar so the HTTP helpers (retry loops + BioMart
    POST) emit ``notifications/progress`` messages over the active session.
    """
    name = params.name
    arguments = params.arguments or {}
    reporter = _build_reporter(ctx)
    try:
        # Before dispatch: the arguments are untrusted JSON and the SDK has
        # not checked them against the schema we advertise (see
        # _validate_arguments). InvalidArguments is a PlantGenomicsError, so
        # it leaves through the same labelled error path as everything else.
        arguments = _rename_deprecated_arguments(name, arguments)
        _validate_arguments(name, arguments)
        if reporter is None:
            payload = await _dispatch(name, arguments)
        else:
            token = progress.set_reporter(reporter)
            try:
                payload = await _dispatch(name, arguments)
            finally:
                progress.reset_reporter(token)
    except Exception as exc:
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=str(exc))],
            is_error=True,
        )
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(payload))],
        structured_content=payload,
    )


# ---- server object ----------------------------------------------------------
# Constructed down here, not at the top of the module, because mcp 2.x takes
# the handlers as constructor arguments and they have to exist first.
# server_http.py imports this name, so it stays module-level.
#
# `version=` is load-bearing, not decorative: when it is omitted the SDK
# substitutes its OWN package version into `serverInfo.version`
# (`server_version=self.version if self.version else pkg_version("mcp")`),
# so every client's initialize handshake reports the mcp SDK's version
# instead of ours. Both transports share this object, so supplying it here
# is the single place that fixes stdio and Streamable HTTP together —
# and it is what makes the "authenticated callers can read __version__
# from the initialize handshake" contract in server_http.healthz true.
server: Server = Server(
    "plant-genomics-mcp",
    version=__version__,
    on_list_tools=_list_tools,
    on_list_resources=_list_resources,
    on_read_resource=_read_resource,
    on_list_prompts=_list_prompts,
    on_get_prompt=_get_prompt,
    on_call_tool=_call_tool,
)


# ---- entrypoint -------------------------------------------------------------


async def _serve() -> None:
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main() -> None:
    check_startup_env()
    asyncio.run(_serve())


if __name__ == "__main__":
    main()
