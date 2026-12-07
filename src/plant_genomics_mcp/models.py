"""Pydantic output models for MCP tool ``outputSchema`` generation.

These models exist to publish a JSON schema that MCP clients can validate
against and that authoring tools (Smithery, registry indexers) can read.
They are NOT used to validate or transform the wire payload at runtime —
backend functions still return plain dicts so the existing tests stay
unchanged and so an unexpected upstream field never raises on the user.

To extend: add a new model + register it in ``server.TOOLS`` via
``outputSchema=Model.model_json_schema()``.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# Issue #136: structures, logos and entry pages are URLs no tool dereferences;
# every URL-valued output field says so (tests/test_link_fields.py).
LINK_NOTE = "a link for the client to open or fetch; no tool on this server dereferences it"


def link_field(what: str, *, optional: bool = True) -> Any:
    """A URL-valued output field, described as the link it is (issue #136)."""
    description = f"{what} — {LINK_NOTE}"
    if optional:
        return Field(default=None, description=description)
    return Field(description=description)


def upstream_version_field(
    source: str, stated_by: str | None, *, current_release: str | None = None
) -> Any:
    """The ``upstream_version`` field every chain tool carries (issue #121).

    A release is reported only when the ANSWERING request or response states
    it: a response header (UniProt, InterPro), a release pinned in the request
    itself (Gramene ``/v69/``, ATTED ``db=``) or a field of the payload
    (AlphaFold ``latestVersion``). A separate ``/info`` call is a DIFFERENT
    request that may describe a different release, so it is never consulted.
    ``stated_by=None`` documents a backend that states nothing (headers probed
    live 2026-09-22): the field is then always null, and a single-key pass over
    every tool still reads it uniformly instead of finding it missing. Such a
    field must name its ``current_release`` backend: the ``upstream_release``
    tool reports what that backend's own release endpoint says now, or why
    there is none (gap provenance-null-rate).
    """
    if stated_by is None and current_release is None:
        raise TypeError(f"{source}: a field that is always null must name its upstream_release")
    # Each form carries its own lead-in: a shared ", " before the always-null
    # form's dash read "response, — always null" (#334).
    how = (
        f", as stated by {stated_by}"
        if stated_by
        else (
            " — always null today: this backend states no release on its responses; "
            f"upstream_release(backend='{current_release}') reports the release its own "
            "endpoint calls current at query time, or why there is none"
        )
    )
    return Field(
        default=None,
        description=(
            f"{source} release that produced THIS response{how}. null means "
            f"{source} did not state one — never that no release exists, and never "
            "inferred from a separate metadata call, which can describe a different "
            "release than the one that answered."
        ),
    )


def total_field(counts: str) -> Any:
    """``total``: how many exist upstream (issue #123, one name on every list tool)."""
    return Field(
        description=f"How many {counts} exist upstream for this query, all pages (pre-cap) (#123)"
    )


def unstated_total_field(counts: str) -> Any:
    """``total`` for an upstream that ranks a top-N and states no total."""
    return Field(
        default=None,
        description=(
            f"Always null: the upstream returns the top {counts} asked for and states "
            "no total; null means unknown, never zero (#123)"
        ),
    )


RETURNED_DESCRIPTION = "Rows in this payload (#123)"
ROW_CAPPED_TRUNCATED_DESCRIPTION = (
    "True when more exist upstream than came back: the list was capped, or "
    "ThaleMine held more rows than the 1,000 read (then total is null)"
)


def row_capped_total_field(counts: str) -> Any:
    """``total`` for ThaleMine, which reads at most 1,000 rows and states no total."""
    return Field(
        description=(
            f"How many {counts} exist upstream for this query, all pages (pre-cap) "
            "(#123); null when ThaleMine held more than the 1,000 rows read, so the "
            "count is unknown (truncated is then true)"
        )
    )


NEXT_CURSOR_DESCRIPTION = (
    "Pass back as cursor= to get the rows after this page; null on the last page. "
    "Opaque, and bound to this tool and query (#123)"
)
TRUNCATED_DESCRIPTION = "True when total > returned: more exist upstream than came back (#123)"
UNKNOWN_TRUNCATED_DESCRIPTION = "Always null: without a stated total, truncation is unknown (#123)"


class EnsemblPlantsLocus(BaseModel):
    """Ensembl Plants ``/lookup/id/{locus}`` response.

    Ensembl returns a documented core set plus engine-internal fields that
    vary by assembly. We model the stable ones and let the rest through so
    a future Ensembl release that adds a field doesn't break clients.
    """

    model_config = ConfigDict(extra="allow")

    # Required: only the two fields the endpoint guarantees on success.
    # Everything else is Optional so a sparse / future Ensembl payload
    # never produces an "Output validation error" for the user.
    id: str = Field(description="Locus identifier, e.g. AT1G01010")
    organism: str = Field(description="Plant organism canonical slug, e.g. arabidopsis_thaliana")

    object_type: str | None = Field(default=None, description='Usually "Gene"')
    biotype: str | None = Field(default=None, description="protein_coding, lncRNA, miRNA, ...")
    display_name: str | None = Field(default=None, description="Human-readable gene symbol")
    description: str | None = Field(default=None)
    seq_region_name: str | None = Field(default=None, description="Chromosome / contig name")
    start: int | None = Field(default=None)
    end: int | None = Field(default=None)
    strand: int | None = Field(default=None, description="1 forward, -1 reverse")
    assembly_name: str | None = Field(default=None, description="e.g. TAIR10")
    db_type: str | None = Field(default=None, description='Usually "core"')
    logic_name: str | None = Field(default=None, description="Source annotation pipeline")
    source: str | None = Field(default=None)
    canonical_transcript: str | None = Field(default=None)
    upstream_version: str | None = upstream_version_field(
        "Ensembl Plants", None, current_release="ensembl_plants"
    )


class GeneXrefEntry(BaseModel):
    """One row from Ensembl ``/xrefs/id`` — a single external-DB link.

    ``extra="allow"`` keeps any new Ensembl field (e.g. ``ensembl_object_type``
    on newer assemblies) from raising on output validation.
    """

    model_config = ConfigDict(extra="allow")

    dbname: str | None = Field(default=None, description="e.g. Uniprot_gn, EntrezGene")
    db_display_name: str | None = Field(default=None, description="Human-readable DB name")
    primary_id: str | None = Field(default=None, description="The identifier in the foreign DB")
    display_id: str | None = Field(default=None)
    description: str | None = Field(default=None)
    info_type: str | None = Field(default=None, description="DIRECT, DEPENDENT, etc.")
    info_text: str | None = Field(default=None)
    version: str | None = Field(default=None)
    synonyms: list[str] | None = Field(default=None)


class GeneXrefs(BaseModel):
    """Ensembl ``/xrefs/id/{locus}`` wrapper.

    The MCP outputSchema must be ``type=object`` at the root, but Ensembl
    returns a top-level array. We wrap with metadata + the raw array + a
    ``by_db`` rollup so chain consumers don't need to walk the list to
    find a specific cross-reference (e.g. UniProt accession).
    """

    model_config = ConfigDict(extra="forbid")

    locus: str
    organism: str
    count: int = Field(description="Number of xref records returned")
    xrefs: list[GeneXrefEntry] = Field(description="Raw Ensembl xref records")
    by_db: dict[str, list[str]] = Field(
        description="dbname → primary_ids[]; e.g. {'Uniprot_gn': ['Q0WV96']}",
    )


class EnsemblSequence(BaseModel):
    """Ensembl ``/sequence/id/{locus}`` response — a fetched sequence.

    The fetch half of the lookup → fetch → BLAST loop: ``sequence`` feeds
    straight into ``blast_sequence``.
    """

    model_config = ConfigDict(extra="forbid")

    locus: str
    organism: str = Field(description="Resolved canonical organism slug")
    type: Literal["genomic", "cds", "cdna", "protein"] = Field(
        description="Sequence type requested"
    )
    length: int = Field(description="Sequence length (residues for protein, bases otherwise)")
    sequence: str = Field(description="The sequence string; feed to blast_sequence")
    molecule: str | None = Field(default=None, description='"dna" or "protein"')
    ensembl_id: str | None = Field(default=None, description="Resolved Ensembl stable id")
    description: str | None = Field(default=None)
    version: int | None = Field(default=None, description="Ensembl sequence version")


class RegionFeature(BaseModel):
    """One feature from Ensembl ``/overlap/region``.

    ``extra="allow"`` keeps assembly-specific fields (e.g. ``gene_id``,
    ``canonical_transcript``) from raising on output validation.
    """

    model_config = ConfigDict(extra="allow")

    id: str | None = Field(default=None, description="Feature stable id, e.g. AT1G01020")
    feature_type: str | None = Field(default=None, description="gene, transcript, cds, exon")
    biotype: str | None = Field(default=None)
    external_name: str | None = Field(default=None, description="Gene symbol, e.g. ARV1")
    description: str | None = Field(default=None)
    seq_region_name: str | None = Field(default=None)
    start: int | None = Field(default=None)
    end: int | None = Field(default=None)
    strand: int | None = Field(default=None, description="1 forward, -1 reverse")
    source: str | None = Field(default=None)
    assembly_name: str | None = Field(default=None)


class EnsemblRegionFeatures(BaseModel):
    """Ensembl ``/overlap/region/{species}/{region}`` wrapper.

    Ensembl returns a top-level array; we wrap it with query metadata + a
    count so the MCP outputSchema stays ``type=object``.
    """

    model_config = ConfigDict(extra="forbid")

    organism: str
    region: str = Field(description="seq_region:start-end, e.g. 1:3000-10000")
    feature: str = Field(description="Feature type queried")
    count: int = Field(description="Number of overlapping features returned")
    features: list[RegionFeature] = Field(description="Raw Ensembl overlap records")


class UniProtLocus(BaseModel):
    """Normalized UniProtKB record for a single locus.

    Mirrors the dict shape returned by ``uniprot.lookup_locus`` /
    ``uniprot._normalize``. We model only the fields we surface — the
    full upstream record is not echoed, since clients can re-fetch
    ``https://rest.uniprot.org/uniprotkb/{accession}.json`` if needed.
    """

    model_config = ConfigDict(extra="forbid")

    locus_query: str = Field(description="The locus identifier the user asked about")
    primaryAccession: str = Field(description="UniProt accession, e.g. Q0WV96")
    uniProtkbId: str = Field(description="UniProtKB ID, e.g. NAC1_ARATH")
    entryType: str = Field(description="e.g. 'UniProtKB reviewed (Swiss-Prot)' or '... (TrEMBL)'")
    reviewed: bool = Field(description="True if Swiss-Prot (curated)")
    recommendedName: str | None = Field(default=None, description="Recommended protein name")
    geneNames: list[str] = Field(default_factory=list, description="Gene symbols, e.g. ['NAC001']")
    organism: str | None = Field(default=None, description="Scientific name")
    taxonId: int | None = Field(default=None, description="NCBI taxonomy ID")
    sequenceLength: int | None = Field(default=None, description="Protein length in residues")
    web_url: str | None = link_field("Browser URL for the UniProt entry")
    upstream_version: str | None = Field(
        default=None,
        description=(
            "UniProt release that produced THIS record, as stated by the "
            "upstream's own header (e.g. '2026_02'). null means UniProt did "
            "not state one — never that no release exists, and never inferred "
            "from a separate metadata call, which can describe a different "
            "release than the one that answered."
        ),
    )


class PhytozomeLocus(BaseModel):
    """Phytozome BioMart gene row.

    BioMart's TSV is untyped — numeric fields land as strings here and we
    preserve the wire representation rather than guess casts.
    """

    model_config = ConfigDict(extra="forbid")

    organism_name: str
    gene_name: str
    chromosome: str
    gene_start: str = Field(description="String — BioMart TSV is untyped")
    gene_end: str = Field(description="String — BioMart TSV is untyped")
    strand: str = Field(description='String — typically "1" or "-1"')
    description: str


class LiteratureHit(BaseModel):
    """One Europe PMC ``/search`` result row, projected to a fixed field set.

    Europe PMC's ``resultType=core`` rows carry ~50 fields; we surface the
    subset useful for LLM clients (identifiers, citation, OA status, abstract).
    ``extra="allow"`` keeps any new upstream field from raising on validation.
    """

    model_config = ConfigDict(extra="allow")

    id: str | None = Field(default=None, description="Europe PMC record ID")
    source: str | None = Field(default=None, description="MED, PMC, PPR, AGR, ...")
    pmid: str | None = Field(default=None)
    pmcid: str | None = Field(default=None)
    doi: str | None = Field(default=None)
    title: str | None = Field(default=None)
    authorString: str | None = Field(default=None, description="Comma-separated author list")
    journalTitle: str | None = Field(default=None)
    pubYear: int | None = Field(default=None, description="Publication year")
    firstPublicationDate: str | None = Field(default=None, description="ISO date")
    citedByCount: int | None = Field(default=None)
    isOpenAccess: bool | None = Field(default=None, description="Open access (upstream Y/N)")
    hasPDF: bool | None = Field(default=None, description="A PDF is available (upstream Y/N)")
    abstractText: str | None = Field(default=None)
    web_url: str | None = link_field("europepmc.org article URL")


class LocusLiterature(BaseModel):
    """Europe PMC ``/search`` wrapper for a locus query."""

    model_config = ConfigDict(extra="forbid")

    next_cursor: str | None = Field(default=None, description=NEXT_CURSOR_DESCRIPTION)
    total: int = total_field("papers (Europe PMC hitCount)")
    truncated: bool = Field(description=TRUNCATED_DESCRIPTION)

    locus: str
    organism: str
    query: str = Field(description="Final query string sent to Europe PMC")
    hitCount: int = Field(description="Total hits available upstream (may exceed returned)")
    returned: int = Field(description=RETURNED_DESCRIPTION)
    abstracts_included: bool = Field(
        default=True,
        description=(
            "False when include_abstract=False was passed, in which case every "
            "abstractText is null because it was not requested — not because "
            "the article lacks one. Abstracts are ~67% of this payload."
        ),
    )
    hits: list[LiteratureHit]
    upstream_version: str | None = upstream_version_field(
        "Europe PMC", None, current_release="europe_pmc"
    )


class GoAnnotation(BaseModel):
    """One QuickGO ``/annotation/search`` row, projected to a fixed field set.

    ``extra="allow"`` keeps any new QuickGO field from raising on validation
    (the upstream record has ~18 fields; we drop verbose ones).
    """

    model_config = ConfigDict(extra="allow")

    geneProductId: str | None = Field(default=None, description="e.g. UniProtKB:Q0WV96")
    symbol: str | None = Field(default=None, description="Gene symbol, e.g. NAC001")
    qualifier: str | None = Field(default=None, description="enables, involved_in, located_in, ...")
    goId: str | None = Field(default=None, description="GO term ID, e.g. GO:0000976")
    goName: str | None = Field(default=None, description="Human-readable GO term name")
    goAspect: str | None = Field(
        default=None,
        description="molecular_function | biological_process | cellular_component",
    )
    goEvidence: str | None = Field(default=None, description="3-letter code, e.g. IPI, IDA")
    evidenceCode: str | None = Field(default=None, description="ECO ontology ID")
    reference: str | None = Field(default=None, description="e.g. PMID:30356219")
    assignedBy: str | None = Field(default=None, description="Source DB, e.g. TAIR, UniProt")
    taxonId: int | None = Field(default=None, description="NCBI taxonomy ID")
    taxonName: str | None = Field(default=None, description="Scientific name")
    date: str | None = Field(default=None, description="YYYYMMDD string")
    withFrom: list[dict[str, Any]] | None = Field(
        default=None,
        description="Connected cross-refs from QuickGO",
    )


class LocusGoAnnotations(BaseModel):
    """QuickGO annotation search wrapper for a plant locus.

    The locus is first resolved to a UniProt accession via the same logic
    as ``resolve_locus_to_uniprot``, then handed to QuickGO. ``by_aspect``
    groups annotations by GO aspect with goId-level dedup so a chain
    consumer can see the high-level term set without the per-evidence
    repetition.
    """

    model_config = ConfigDict(extra="forbid")

    next_cursor: str | None = Field(default=None, description=NEXT_CURSOR_DESCRIPTION)
    total: int = total_field("GO annotations (QuickGO numberOfHits)")

    locus: str
    uniprot_accession: str = Field(description="UniProt accession used to query QuickGO")
    numberOfHits: int = Field(description="Total annotations available upstream")
    returned: int = Field(description=RETURNED_DESCRIPTION)
    truncated: bool = Field(description="True when numberOfHits exceeds returned (raise `limit`)")
    annotations: list[GoAnnotation]
    by_aspect: dict[str, list[dict[str, str]]] = Field(
        description="aspect → [{goId, goName}, ...], deduped on goId, over annotations[] only",
    )
    by_aspect_deduped_on: Literal["goId"] = Field(
        description="The key by_aspect collapses annotations[] on: a dedup, not a truncation",
    )
    with_from_included: bool = Field(
        default=True,
        description=(
            "False when withFrom was not asked for (gene_report's GO section), in "
            "which case every withFrom is null because it was left out — not "
            "because the annotation has no partner or source cross-ref."
        ),
    )
    taxon_name_included: bool = Field(
        default=True,
        description=(
            "False when QuickGO failed the search that asks for taxonName and "
            "answered the same search without it: every taxonName is then null "
            "because it could not be had, not because the annotation has no "
            "taxon. taxonId is still given."
        ),
    )
    taxon_name_missing_because: str | None = Field(
        default=None,
        description="QuickGO's failure, quoted, when taxon_name_included is false; else null",
    )
    upstream_version: str | None = upstream_version_field(
        "QuickGO", None, current_release="quickgo"
    )


class PlantOntologyAnnotation(BaseModel):
    """One Planteome GOlr annotation row, projected to a fixed field set.

    ``extra="allow"`` keeps any additional GOlr field from raising on
    validation (the upstream doc carries ~50 fields; we keep the core).
    """

    model_config = ConfigDict(extra="allow")

    term_id: str | None = Field(default=None, description="Annotation class id, e.g. PO:0009005")
    term_name: str | None = Field(default=None, description="Human-readable term name")
    ontology: str | None = Field(default=None, description="Namespace: PO | TO | PECO | GO")
    aspect: str | None = Field(default=None, description="Ontology aspect code, e.g. A / G")
    evidence: str | None = Field(default=None, description="Evidence code, e.g. IEP, IDA")
    taxon: str | None = Field(default=None, description="e.g. NCBITaxon:3702")
    taxon_label: str | None = Field(default=None, description="Scientific name")
    reference: list[str] | str | None = Field(default=None, description="Supporting reference(s)")
    assigned_by: str | None = Field(default=None, description="Curating source, e.g. TAIR, Gramene")
    bioentity_label: str | None = Field(default=None, description="Gene symbol / label")


class LocusPlantOntology(BaseModel):
    """Planteome PO/TO annotation wrapper for a plant locus.

    The locus is matched across Planteome's searchable bioentity fields and
    filtered to the organism's NCBI taxon. ``by_ontology`` groups annotations
    by namespace (PO / TO / PECO / GO) with term_id-level dedup so a client
    can see the term set per ontology without per-evidence repetition. GO
    terms may appear here too, but ``locus_go_annotations`` is the dedicated
    GO tool; this one's value is the plant-specific PO / TO / PECO namespaces.
    """

    model_config = ConfigDict(extra="forbid")

    total: int = total_field("annotations (Planteome numFound)")
    truncated: bool = Field(description=TRUNCATED_DESCRIPTION)

    locus: str
    organism: str = Field(description="Canonical organism slug")
    taxon: str = Field(description="NCBI taxon filter applied, e.g. NCBITaxon:3702")
    numberOfHits: int = Field(description="Total annotations available upstream")
    returned: int = Field(description=RETURNED_DESCRIPTION)
    annotations: list[PlantOntologyAnnotation]
    by_ontology: dict[str, list[dict[str, str]]] = Field(
        description="namespace → [{term_id, term_name}, ...], deduped on term_id",
    )


class GoEnrichmentTerm(BaseModel):
    """One enriched term from g:Profiler g:GOSt over a gene set.

    ``extra="allow"`` keeps any additional g:Profiler statistic (e.g.
    ``goshv``, ``effective_domain_size``) from raising on output validation.
    """

    model_config = ConfigDict(extra="allow")

    source: str | None = Field(default=None, description="GO:BP | GO:MF | GO:CC | KEGG")
    term_id: str | None = Field(default=None, description="Term accession, e.g. GO:0007623")
    name: str | None = Field(default=None, description="Human-readable term name")
    description: str | None = Field(default=None)
    p_value: float | None = Field(default=None, description="g:SCS-corrected significance")
    significant: bool | None = Field(default=None)
    term_size: int | None = Field(default=None, description="Genes annotated to the term")
    query_size: int | None = Field(default=None, description="Mapped genes in the query domain")
    intersection_size: int | None = Field(
        default=None, description="Query genes annotated to the term"
    )
    precision: float | None = Field(default=None)
    recall: float | None = Field(default=None)


class GoEnrichmentResult(BaseModel):
    """g:Profiler g:GOSt over-representation wrapper for a gene list.

    ``enriched`` is capped at ``top_n`` (sorted by p-value); ``total_terms``
    is the pre-cap count. ``unmapped`` lists query loci g:Profiler could not
    recognize — surfaced rather than silently dropped so a locus-namespace
    mismatch is visible.
    """

    model_config = ConfigDict(extra="forbid")

    organism: str = Field(description="Canonical organism slug")
    gprofiler_id: str = Field(description="g:Profiler organism ID used, e.g. athaliana")
    sources: list[str] = Field(description="Annotation sources queried")
    query_size: int = Field(description="Number of loci submitted")
    mapped: int = Field(description="Loci g:Profiler recognized")
    unmapped: list[str] = Field(description="Loci g:Profiler could not map")
    total_terms: int = Field(description="Significant terms before the top_n cap")
    returned: int = Field(description="Terms in enriched[] after the top_n cap")
    enriched: list[GoEnrichmentTerm]


class BlastHit(BaseModel):
    """One row from the BLAST text-report "significant alignments" table.

    The Text-format report gives us accession + description + bit score +
    e-value + identity per hit; richer per-alignment data lives in the
    trailing ALIGNMENTS section and is preserved in ``raw_report_excerpt``.
    """

    model_config = ConfigDict(extra="forbid")

    accession: str = Field(description="NCBI accession, e.g. Q9FLJ2.1 / NP_001185207.1")
    description: str = Field(description="Subject description from the BLAST report")
    bit_score: float | str = Field(
        description="Bit score — float when parseable, raw string otherwise"
    )
    evalue: float | str = Field(
        description="E-value — float when parseable, raw string otherwise (e.g. '0.0')"
    )
    identity: str | None = Field(
        default=None,
        description=(
            'Percent identity from the summary table (e.g. "66%"). Kept as '
            "string because NCBI ships the literal % suffix; None on legacy "
            "reports that omit the Ident column."
        ),
    )


class BlastResult(BaseModel):
    """NCBI BLAST URLAPI search result wrapper.

    Async-submit + poll + fetch is hidden behind a single tool call. The
    server emits ``notifications/progress`` during polling. ``rid`` is
    returned so the client can re-poll independently if needed.
    ``raw_report_excerpt`` is capped at 50 KB to keep the wire payload
    bounded; ``raw_report_truncated`` flags whether more remains upstream.
    """

    model_config = ConfigDict(extra="forbid")

    total: int | None = unstated_total_field("hits")
    returned: int = Field(description=RETURNED_DESCRIPTION)
    truncated: bool | None = Field(default=None, description=UNKNOWN_TRUNCATED_DESCRIPTION)

    rid: str = Field(description="NCBI BLAST request ID — re-usable via fetch_result()")
    program: str = Field(description="blastn | blastp | blastx | tblastn | tblastx")
    database: str = Field(description="NCBI BLAST database, e.g. swissprot, core_nt")
    status: str = Field(description='Always "READY" when this object is returned')
    hitCount: int = Field(description="Number of rows parsed from the alignment summary")
    hits: list[BlastHit] = Field(description="Top alignments, sorted by BLAST default order")
    raw_report_excerpt: str = Field(description="First 50 KB of the FORMAT_TYPE=Text report")
    raw_report_truncated: bool = Field(description="True if the upstream report exceeded the cap")
    elapsed_seconds: float = Field(description="Wall-clock from submit to READY")


class BatchEnvelope(BaseModel):
    """Shared response shape for every ``batch_*`` tool.

    All batch tools fan out per-locus calls and produce the same envelope:
    successes land in ``results`` keyed on the input locus; PlantGenomicsError
    failures land in ``errors`` with the ``[ClassName] message`` prefix the
    single-locus tools already use. ``count`` is the number of distinct loci
    (the input de-duplicated), which ``len(results) + len(errors)`` equals
    by construction.
    """

    model_config = ConfigDict(extra="forbid")

    tool: str = Field(description="The batch tool name, e.g. batch_resolve_locus_to_uniprot")
    count: int = Field(
        description=(
            "Number of distinct loci queried, returned (== len(results) + "
            "len(errors)). The input list is de-duplicated first, so this is "
            "LOWER than the number of loci you sent if you sent a duplicate — "
            "that is de-duplication, not a dropped locus."
        )
    )
    results: dict[str, dict[str, Any]] = Field(
        description="locus → per-locus result dict (same shape as the single-locus tool)",
    )
    errors: dict[str, str] = Field(
        description="locus → '[ClassName] message' for PlantGenomicsError failures",
    )


class PlantCycReaction(BaseModel):
    """One reaction catalyzed by a locus's gene product (PlantCyc/PMN)."""

    model_config = ConfigDict(extra="allow")

    id: str | None = Field(default=None, description="Reaction frame id, e.g. RXN-7775")
    name: str | None = Field(default=None, description="Reaction common name, if the frame has one")


class PlantCycPathway(BaseModel):
    """One PlantCyc/PMN pathway the locus participates in."""

    model_config = ConfigDict(extra="allow")

    id: str | None = Field(default=None, description="Pathway frame id, e.g. PWY-6787")
    name: str | None = Field(
        default=None, description="Pathway common name, e.g. flavonoid biosynthesis"
    )


class PlantCycLocusInfo(BaseModel):
    """PlantCyc / PMN metabolic annotation for a locus.

    Walks gene → enzyme → reactions → pathways in the organism's PGDB via the
    free BioCyc web-services API. ``found=False`` with empty lists when the
    locus has no metabolic annotation (e.g. a non-enzymatic gene like a
    transcription factor) — this is a normal result, not an error.
    ``reaction_count`` is the true total even when the returned lists are
    capped (see ``plantcyc.MAX_REACTIONS`` / ``MAX_PATHWAYS``). ``pathway_count``
    is too, except that pathways are read from the first ``MAX_REACTIONS``
    reactions only, so past that cap it is null: unknown, never a subset's count.
    """

    model_config = ConfigDict(extra="forbid")

    locus: str
    organism: str = Field(description="Canonical organism slug")
    orgid: str = Field(description="PlantCyc PGDB org id, e.g. ARA (AraCyc)")
    found: bool = Field(description="True if the locus resolved to a metabolic gene")
    gene_frame: str | None = Field(default=None, description="Resolved PGDB gene frame id")
    gene_common_name: str | None = Field(default=None, description="Gene common name in the PGDB")
    enzymes: list[str] = Field(description="Product monomer (enzyme) frame ids")
    reactions: list[PlantCycReaction]
    pathways: list[PlantCycPathway]
    reaction_count: int = Field(description="Total distinct reactions (pre-cap)")
    pathway_count: int | None = Field(
        description=(
            "Total distinct pathways (pre-cap); null (unknown) when the gene catalyzes "
            "more reactions than are walked for pathways"
        )
    )


class AlphaFoldStructure(BaseModel):
    """AlphaFold DB predicted-structure summary for a locus (via UniProt).

    The locus is resolved to a UniProt accession, then AlphaFold's prediction
    API is queried. ``found=False`` (with null fields) means the accession has
    no deposited model — a normal outcome, not an error. The full model
    coordinates are not inlined; ``cif_url`` / ``pdb_url`` link to them.
    """

    model_config = ConfigDict(extra="forbid")

    locus: str
    accession: str = Field(description="Resolved UniProt accession")
    found: bool = Field(description="True if a predicted model exists")
    model_entity_id: str | None = Field(default=None, description="e.g. AF-Q9SZ92-F1")
    mean_plddt: float | None = Field(
        default=None, description="Global mean pLDDT confidence (0–100)"
    )
    plddt_bands: dict[str, float | None] | None = Field(
        default=None, description="Fraction of residues per confidence band"
    )
    plddt_band_ranges: dict[str, list[int]] = Field(
        description=(
            "Band -> [lower, upper] pLDDT on the 0-100 scale, per EMBL-EBI: very_low <50, "
            "low 50-70, confident 70-90, very_high >90"
        ),
    )
    latest_version: int | None = Field(default=None, description="Latest AlphaFold model version")
    model_created: str | None = Field(default=None, description="Model creation date (ISO 8601)")
    residue_range: dict[str, int | None] | None = Field(
        default=None, description="Modelled residue span {start, end}"
    )
    organism: str | None = Field(default=None, description="Organism scientific name")
    gene: str | None = Field(default=None, description="Gene name from UniProt")
    description: str | None = Field(default=None, description="UniProt protein description")
    cif_url: str | None = link_field("mmCIF model download URL")
    pdb_url: str | None = link_field("PDB model download URL")
    pae_image_url: str | None = link_field("Predicted-aligned-error image URL")
    upstream_version: str | None = upstream_version_field(
        "AlphaFold DB", "the entry's own latestVersion (e.g. '6')"
    )


class InterProDomain(BaseModel):
    """One InterPro entry (domain / family / signature) on a protein."""

    model_config = ConfigDict(extra="allow")

    accession: str | None = Field(default=None, description="Member/InterPro accession")
    name: str | None = Field(default=None, description="Entry name")
    type: str | None = Field(
        default=None, description="domain / family / homologous_superfamily / …"
    )
    source_database: str | None = Field(default=None, description="pfam / cdd / panther / …")
    interpro: str | None = Field(
        default=None, description="Integrated InterPro accession, if any (else null)"
    )
    go_terms: list[dict[str, Any]] | None = Field(
        default=None, description="Associated GO terms, if the entry carries any"
    )
    locations: list[dict[str, int]] = Field(
        default_factory=list, description="Residue spans [{start, end}]"
    )


class InterProDomains(BaseModel):
    """InterPro domain / family architecture for a locus (via UniProt).

    The locus is resolved to a UniProt accession, then InterPro's per-protein
    entries are fetched (Pfam appears as ``source_database == "pfam"`` among the
    rows). ``found=True`` with an empty ``domains`` list means the protein has
    no annotated entries — distinct from an unresolvable locus, which errors.
    ``domain_count`` is the true total even when the row list is page-capped.
    """

    model_config = ConfigDict(extra="forbid")

    total: int = total_field("InterPro entries on this protein")
    returned: int = Field(description=RETURNED_DESCRIPTION)

    locus: str
    accession: str = Field(description="Resolved UniProt accession")
    found: bool = Field(description="True once the locus resolved to a UniProt entry")
    domain_count: int = Field(description="Total InterPro entries (pre-cap)")
    truncated: bool = Field(description="True if the row list was page-capped (< domain_count)")
    domains: list[InterProDomain]
    count_by_type: dict[str, int] = Field(description="Rollup of entry count by type")
    upstream_version: str | None = Field(
        default=None,
        description=(
            "InterPro release that produced THIS response, as stated by the "
            "upstream's own header (e.g. '109.0'). null means InterPro did not "
            "state one — never that no release exists, and never inferred from "
            "a separate metadata call, which can describe a different release "
            "than the one that answered."
        ),
    )


class ExperimentalStructures(BaseModel):
    """PDBe experimentally-solved structures for a locus (via UniProt).

    The locus is resolved to a UniProt accession, then PDBe's ``best_structures``
    mapping is queried (ranked best-first). ``found=False`` (empty list) means no
    deposited structure — the common plant case (a 404), not an error.
    Complements ``AlphaFoldStructure`` (the predicted view). ``structure_count``
    (= ``total``) counts per-chain rows before the cap; ``entry_count`` counts
    distinct PDB entries.
    """

    model_config = ConfigDict(extra="forbid")

    total: int = total_field("PDBe best_structures rows (one per chain)")
    returned: int = Field(description=RETURNED_DESCRIPTION)
    entry_count: int = Field(
        description="Distinct PDB entries among the rows; structure_count counts chains (#123)"
    )

    locus: str
    accession: str = Field(description="Resolved UniProt accession")
    found: bool = Field(description="True if any experimental structure is deposited")
    structure_count: int = Field(
        description="PDBe rows, pre-cap — one per CHAIN, not per entry (see entry_count)"
    )
    truncated: bool = Field(description="True if the structure list was capped")
    structures: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Best-first {pdb_id, chain_id, experimental_method, resolution, coverage, …}",
    )
    upstream_version: str | None = upstream_version_field("PDBe", None, current_release="pdbe")


class TfBindingMotif(BaseModel):
    """One JASPAR transcription-factor binding profile."""

    model_config = ConfigDict(extra="allow")

    matrix_id: str | None = Field(default=None, description="JASPAR profile id, e.g. MA0570.1")
    name: str | None = Field(default=None, description="TF name as curated by JASPAR")
    collection: str | None = Field(default=None, description="CORE / PBM / UNVALIDATED / …")
    base_id: str | None = Field(default=None, description="Version-less profile id, e.g. MA0570")
    version: int | None = Field(default=None, description="JASPAR release version of the profile")
    tf_class: list[str] | None = Field(
        default=None, description="Structural class, e.g. ['Basic leucine zipper factors (bZIP)']"
    )
    tf_family: list[str] | None = Field(default=None, description="TF family, e.g. ['MYB-related']")
    data_type: str | None = Field(
        default=None, description="Assay the profile derives from: SELEX / ChIP-seq / PBM / DAP-seq"
    )
    consensus: str | None = Field(
        default=None,
        description="IUPAC consensus derived from the PFM, e.g. 'AAATATCT' (the Evening Element)",
    )
    length: int | None = Field(default=None, description="Motif width in bases")
    uniprot_ids: list[str] = Field(
        default_factory=list, description="UniProt accessions JASPAR attributes the profile to"
    )
    pubmed_ids: list[str] = Field(default_factory=list, description="Supporting PubMed IDs")
    sequence_logo: str | None = link_field("URL of the SVG sequence logo")
    web_url: str | None = link_field("JASPAR profile page")


class TfBindingMotifs(BaseModel):
    """JASPAR TF binding motifs for a locus (via UniProt).

    JASPAR is indexed by TF *name* and its search is fuzzy, so candidates are
    retrieved by gene symbol and then identity-checked against the resolved
    UniProt accession. Only confirmed profiles appear in ``motifs``; fuzzy hits
    that belong to a *different* gene are quarantined in ``name_only_matches``
    and must not be attributed to this locus. ``found=False`` means no curated
    profile — the gene is not a TF, or its family is unprofiled for the species.
    """

    model_config = ConfigDict(extra="forbid")

    total: int = total_field("UniProt-confirmed JASPAR profiles")
    returned: int = Field(description=RETURNED_DESCRIPTION)

    locus: str
    accession: str = Field(description="Resolved UniProt accession")
    tax_id: int = Field(description="NCBI taxid the JASPAR search was scoped to")
    gene_names_searched: list[str] = Field(
        default_factory=list, description="Gene symbols used as JASPAR search keys"
    )
    found: bool = Field(
        description=(
            "True if any profile was UniProt-confirmed for this locus. False with "
            "unchecked_candidates > 0 means none was confirmed among those checked"
        )
    )
    motif_count: int = Field(description="Total confirmed profiles (pre-cap)")
    truncated: bool = Field(description="True if the motif list was capped")
    motifs: list[TfBindingMotif] = Field(
        default_factory=list, description="UniProt-confirmed binding profiles"
    )
    name_only_matches: list[dict[str, Any]] = Field(
        default_factory=list,
        description=(
            "Name-similarity hits belonging to a DIFFERENT gene "
            "[{matrix_id, name, uniprot_ids}] — not this locus's motifs"
        ),
    )
    unchecked_candidates: int = Field(
        description=(
            "Name-search matches whose record was not fetched for the UniProt identity "
            "check (at most 25 are checked, exact-name matches and their other versions "
            "first)"
        )
    )
    upstream_version: str | None = upstream_version_field("JASPAR", None, current_release="jaspar")


class JasparMotif(TfBindingMotif):
    """A single JASPAR profile including its raw position-frequency matrix.

    The drill-down companion to ``TfBindingMotifs``, which carries the derived
    consensus but not the matrix itself.
    """

    model_config = ConfigDict(extra="allow")

    species: list[dict[str, Any]] = Field(
        default_factory=list, description="Source species [{tax_id, name}]"
    )
    pfm: dict[str, list[float]] | None = Field(
        default=None, description="Position-frequency matrix: per-base count vectors keyed A/C/G/T"
    )


class InteractionPartner(BaseModel):
    """One interaction partner with its aggregated experimental evidence."""

    model_config = ConfigDict(extra="allow")

    partner_locus: str = Field(description="AGI locus of the interacting gene")
    partner_symbol: str | None = Field(default=None, description="Partner gene symbol, if named")
    interaction_types: list[str] = Field(
        default_factory=list, description="Interaction classes observed: physical and/or genetic"
    )
    relationship_types: list[str] = Field(
        default_factory=list,
        description="PSI-MI relationship terms, e.g. 'direct interaction', 'physical association'",
    )
    detection_methods: list[str] = Field(
        default_factory=list,
        description="Experimental methods, e.g. 'two hybrid', 'pull down', 'genetic interference'",
    )
    pubmed_ids: list[str] = Field(
        default_factory=list, description="PubMed IDs of the publications reporting this pair"
    )
    sources: list[str] = Field(
        default_factory=list, description="Source databases: BioGRID, IntAct, PSI-MI"
    )
    evidence_count: int = Field(
        description="Number of distinct evidence records supporting this pair"
    )


class ExperimentalInteractions(BaseModel):
    """Curated experimental interaction partners for a locus (ThaleMine).

    Distinct from ``string_interactions`` (predicted / text-mined, scored) and
    ``bar_aiv_interactions`` (GRN paper references for Arabidopsis): every
    partner here is backed by a named detection method and a publication.
    ThaleMine returns one row per evidence record, so rows are aggregated to one
    entry per partner. ``found=False`` means the gene is real but has no curated
    interaction on record — an unknown locus raises NotFoundError instead.
    """

    model_config = ConfigDict(extra="forbid")

    total: int | None = row_capped_total_field("interaction partners")
    returned: int = Field(description=RETURNED_DESCRIPTION)

    locus: str
    gene_symbol: str | None = Field(default=None, description="Gene symbol from ThaleMine")
    organism: str = Field(description="Canonical organism slug (Arabidopsis only)")
    found: bool = Field(description="True if any curated interaction exists for this locus")
    partner_count: int = Field(
        description="Total distinct partners (pre-cap); a lower bound when total is null"
    )
    evidence_count: int = Field(
        description=(
            "Total evidence records across all partners (pre-cap) — counted "
            "over every partner upstream, not only the partners listed here; "
            "a lower bound when total is null"
        )
    )
    truncated: bool = Field(description=ROW_CAPPED_TRUNCATED_DESCRIPTION)
    partners: list[InteractionPartner] = Field(
        default_factory=list, description="Partners ordered by evidence count, descending"
    )
    source_url: str = link_field("ThaleMine gene report page", optional=False)


class GeneRif(BaseModel):
    """One curated GeneRIF statement with its supporting publication."""

    model_config = ConfigDict(extra="allow")

    annotation: str = Field(description="One-sentence curated statement of gene function")
    pubmed_id: str | None = Field(default=None, description="PubMed ID the statement is drawn from")
    time_stamp: str | None = Field(default=None, description="Curation timestamp, if recorded")


class GeneRifs(BaseModel):
    """Curated GeneRIF functional statements for a locus (ThaleMine).

    GeneRIFs are one-sentence, manually curated statements of what a gene does,
    each anchored to the publication that demonstrated it — citable functional
    context that GO terms and raw abstracts do not provide directly. Upstream
    order is preserved because ThaleMine supplies no meaningful ranking.
    """

    model_config = ConfigDict(extra="forbid")

    total: int | None = row_capped_total_field("GeneRIFs")
    returned: int = Field(description=RETURNED_DESCRIPTION)

    locus: str
    gene_symbol: str | None = Field(default=None, description="Gene symbol from ThaleMine")
    organism: str = Field(description="Canonical organism slug (Arabidopsis only)")
    found: bool = Field(description="True if the gene has at least one GeneRIF")
    rif_count: int = Field(description="Total GeneRIFs (pre-cap); a lower bound when total is null")
    truncated: bool = Field(description=ROW_CAPPED_TRUNCATED_DESCRIPTION)
    gene_rifs: list[GeneRif] = Field(
        default_factory=list, description="Curated statements in upstream order"
    )
    source_url: str = link_field("ThaleMine gene report page", optional=False)


class LocusVariants(BaseModel):
    """Natural variants overlapping a locus's genomic span (Ensembl /overlap).

    The locus is resolved to its coordinates, then EVA/dbSNP-sourced variants
    overlapping the gene are listed. ``variant_count`` is the true overlap total;
    ``variants`` is capped for payload size, with ``truncated`` set when capped.
    """

    model_config = ConfigDict(extra="forbid")

    total: int = total_field("variants overlapping the gene")
    returned: int = Field(description=RETURNED_DESCRIPTION)

    locus: str
    organism: str = Field(description="Resolved Ensembl species slug")
    region: str = Field(description="Queried gene span, e.g. '1:33666-37840'")
    gene_start: int | None = Field(default=None, description="Gene span start (1-based)")
    gene_end: int | None = Field(default=None, description="Gene span end (1-based)")
    variant_count: int = Field(description="Total overlapping variants (pre-cap)")
    truncated: bool = Field(description="True if the variant list was capped")
    variants: list[dict[str, Any]] = Field(
        default_factory=list, description="Per-variant {id, source, consequence_type, alleles, …}"
    )


class VepAnnotation(BaseModel):
    """Ensembl VEP consequence prediction for a variant (region + allele).

    Variant-first, not locus-first: the caller supplies the region and allele.
    ``found=False`` when Ensembl reports no overlapping feature.
    """

    model_config = ConfigDict(extra="forbid")

    organism: str = Field(description="Resolved Ensembl species slug")
    region: str = Field(description="Ensembl region, e.g. '1:10000-10000:1'")
    allele: str = Field(description="Alternate allele, e.g. 'C'")
    found: bool = Field(description="True if VEP returned an overlapping feature")
    input: str | None = Field(default=None, description="VEP echo of the parsed input")
    most_severe_consequence: str | None = Field(default=None, description="Most severe SO term")
    assembly_name: str | None = Field(default=None, description="Assembly the call is against")
    seq_region_name: str | None = Field(default=None)
    start: int | None = Field(default=None)
    end: int | None = Field(default=None)
    allele_string: str | None = Field(default=None)
    transcript_consequences: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Per-transcript {gene_id, transcript_id, consequence_terms, impact, sift_*, …}",
    )


class PantherFamily(BaseModel):
    """PANTHER protein-family classification for a locus.

    ``found=False`` (with null/empty fields) means PANTHER could not map the
    locus — a normal outcome, not an error. A mapped locus (``found=True``) can
    still carry null family and subfamily fields: PANTHER knows the gene and may
    annotate GO terms for it, but assigns it no family (seen live 2026-09-25 for
    an Arabidopsis mitochondrial locus).
    """

    model_config = ConfigDict(extra="forbid")

    locus: str
    found: bool = Field(
        description="True if PANTHER mapped the locus; the family fields can still be null"
    )
    accession: str | None = Field(default=None, description="PANTHER mapped accession")
    family_id: str | None = Field(
        default=None,
        description="PANTHER family id, e.g. PTHR12802; null when PANTHER assigns no family",
    )
    family_name: str | None = Field(default=None)
    subfamily_id: str | None = Field(
        default=None,
        description=(
            "e.g. PTHR12802:SF176; null when PANTHER assigns no subfamily, which is "
            "PANTHER's answer, not a failed lookup"
        ),
    )
    subfamily_name: str | None = Field(default=None)
    go_molecular_function: list[dict[str, Any]] = Field(default_factory=list)
    go_biological_process: list[dict[str, Any]] = Field(default_factory=list)
    go_cellular_component: list[dict[str, Any]] = Field(default_factory=list)
    protein_class: list[dict[str, Any]] = Field(default_factory=list)
    pathways: list[dict[str, Any]] = Field(default_factory=list)
    upstream_version: str | None = upstream_version_field(
        "PANTHER", "the answer's search.product.version"
    )


class EntryMember(BaseModel):
    """One UniProt protein carrying an InterPro / Pfam / PANTHER entry."""

    model_config = ConfigDict(extra="forbid")

    accession: str = Field(description="UniProt accession, e.g. Q84WU6")
    reviewed: bool = Field(description="True if Swiss-Prot (curated)")
    symbol: str | None = Field(default=None, description="First gene symbol, e.g. ARF1")
    protein_name: str | None = Field(default=None)
    locus: str | None = Field(
        default=None,
        description=(
            "The gene locus this server's locus tools accept (AGI, RAP, IWGSC …). "
            "null when UniProt cross-references the protein to no gene, e.g. an "
            "old cDNA submission; never guessed from the symbol."
        ),
    )
    loci: list[str] = Field(default_factory=list, description="Every locus from the winning source")
    locus_source: Literal["EnsemblPlants", "Araport", "TAIR", "ordered_locus_name"] | None = Field(
        default=None, description="UniProt field the locus came from"
    )


class EntryMembers(BaseModel):
    """Every protein in one organism that carries a family/domain entry."""

    model_config = ConfigDict(extra="forbid")

    entry: str = Field(description="The entry asked about, e.g. IPR010525")
    entry_database: Literal["interpro", "pfam", "panther"]
    organism: str
    taxid: int
    reviewed_only: bool
    query: str = Field(description="The UniProt query that produced this answer")
    total: int = total_field("proteins matching the UniProt query")
    returned: int = Field(description=RETURNED_DESCRIPTION)
    truncated: bool = Field(description="True when more members follow next_cursor")
    next_cursor: str | None = Field(
        default=None, description="Pass back as cursor= for the next page; null on the last"
    )
    members: list[EntryMember]
    upstream_version: str | None = upstream_version_field(
        "UniProt", "its X-UniProt-Release header (e.g. '2026_02')"
    )


class GeneTreeMember(BaseModel):
    """One leaf of an Ensembl Compara (plants) gene tree."""

    model_config = ConfigDict(extra="forbid")

    locus: str = Field(description="Gene id as the locus tools accept it, e.g. AT1G19850")
    protein_id: str | None = Field(default=None, description="The leaf's protein/translation id")
    organism: str | None = Field(
        description="Canonical organism slug; null for a species outside this server's 12"
    )
    species: str = Field(description="Compara's scientific name for the leaf's taxon")
    taxid: int = Field(description="The NCBI taxid Compara tags the leaf with")


class GeneTreeMembers(BaseModel):
    """The member genes of one gene tree, optionally one organism's."""

    model_config = ConfigDict(extra="forbid")

    gene_tree_id: str = Field(
        description=(
            "The tree answered, e.g. EPlGT00940000167082: the id asked for, or "
            "the tree Ensembl holds the locus in now"
        )
    )
    locus: str | None = Field(
        default=None, description="The member locus asked by; null when asked by gene_tree_id"
    )
    organism: str | None = Field(
        default=None, description="The organism of locus; null when asked by gene_tree_id"
    )
    target_organism: str | None = Field(description="The organism filter; null = every species")
    total: int = total_field("members after the organism filter")
    returned: int = Field(description=RETURNED_DESCRIPTION)
    truncated: bool = Field(description="True when limit cut members off")
    members: list[GeneTreeMember]
    upstream_version: str | None = upstream_version_field(
        "Ensembl", None, current_release="ensembl_plants"
    )


class EnsemblParalog(BaseModel):
    """One paralogue Ensembl Compara (plants) records for the queried gene."""

    model_config = ConfigDict(extra="forbid")

    locus: str = Field(description="The paralogue's gene id as the locus tools accept it")
    type: str = Field(
        description=(
            "Compara's category: within_species_paralog (related by a duplication "
            "in the gene tree) or other_paralog (Ensembl's 'ancient paralogues', "
            "inferred across a super tree, so the two genes can sit in different "
            "gene trees)"
        )
    )
    taxonomy_level: str | None = Field(
        description="The taxon at the duplication Compara places, e.g. Viridiplantae"
    )
    perc_id: float | None = Field(
        description="Percent of the paralogue's residues identical in the alignment"
    )
    perc_pos: float | None = Field(
        description="Percent of the paralogue's residues similar in the alignment"
    )
    protein_id: str | None = Field(description="The paralogue's protein/translation id")


class EnsemblParalogs(BaseModel):
    """The paralogues Ensembl Compara (plants) records for one locus."""

    model_config = ConfigDict(extra="forbid")

    locus: str = Field(description="The locus asked about")
    organism: str = Field(description="Canonical organism slug")
    found: bool = Field(
        description=(
            "False when Compara keeps no homology record for this gene at all "
            "(e.g. a non-coding gene); true otherwise, even with no paralogue"
        )
    )
    total: int = total_field("paralogues")
    returned: int = Field(description=RETURNED_DESCRIPTION)
    truncated: bool = Field(description="True when limit cut paralogues off")
    counts_by_type: dict[str, int] = Field(description="Paralogues per type, counted before limit")
    paralogs: list[EnsemblParalog] = Field(description="Closest first (perc_id descending)")
    upstream_version: str | None = upstream_version_field(
        "Ensembl", None, current_release="ensembl_plants"
    )


class EnsemblAssemblyRegion(BaseModel):
    """One top-level seq-region of an Ensembl assembly."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="The seq-region name, as ensembl_region_query's region takes it")
    length: int = Field(description="Length in bases; /overlap/region refuses a start past it")
    coord_system: str | None = Field(
        description=(
            "Ensembl's coordinate-system label (chromosome, scaffold, supercontig, "
            "primary_assembly); it differs between assemblies, so in_karyotype, not "
            "this, says which regions are chromosomes"
        )
    )
    in_karyotype: bool = Field(description="True when the assembly's karyotype lists this region")


class EnsemblAssembly(BaseModel):
    """An organism's Ensembl assembly and its top-level seq-regions."""

    model_config = ConfigDict(extra="forbid")

    organism: str = Field(description="Canonical organism slug")
    assembly_name: str | None = Field(description="Assembly name, e.g. TAIR10, IRGSP-1.0")
    assembly_accession: str | None = Field(description="INSDC assembly accession (GCA_...)")
    assembly_date: str | None = Field(
        description="Assembly date as Ensembl gives it (YYYY-MM); null when Ensembl gives none"
    )
    karyotype: list[str] = Field(description="The chromosomes, in Ensembl's karyotype order")
    total: int = total_field("top-level regions")
    returned: int = Field(description=RETURNED_DESCRIPTION)
    truncated: bool = Field(description="True when limit cut regions off")
    regions: list[EnsemblAssemblyRegion] = Field(
        description="Karyotype regions first, in karyotype order; then the rest, longest first"
    )
    upstream_version: str | None = upstream_version_field(
        "Ensembl", None, current_release="ensembl_plants"
    )


class UpstreamRelease(BaseModel):
    """The release a backend's own endpoint calls current (gap provenance-null-rate)."""

    model_config = ConfigDict(extra="forbid")

    backend: str = Field(description="The backend asked about")
    release: str | None = Field(
        description=(
            "The release its own endpoint calls current at query time — a DIFFERENT "
            "request from any data call, so not proof of the release that answered "
            "one. null when the backend publishes no data release (see reason)"
        )
    )
    components: dict[str, str] = Field(
        description="The release's parts by name, e.g. QuickGO annotation + go dates; {} when null"
    )
    endpoints: list[str] = Field(
        description=(
            "Full URLs of the release endpoints read, as provenance; [] when the "
            "backend publishes none — " + LINK_NOTE
        )
    )
    observed_at: str = Field(description="UTC time the endpoints were read (ISO 8601)")
    reason: str = Field(description="What the value is, or why there is none")


class OrthoDbOrthologs(BaseModel):
    """OrthoDB ortholog group + cross-species member genes for a locus.

    ``found=False`` means the locus maps to no Viridiplantae ortholog group.
    ``organism_count`` is the true cluster total even when members are capped.

    ``organism`` is an echo of the request, NOT a property of the result: the
    search keys on the locus id at the Viridiplantae level, so the group comes
    back the same whichever organism was declared.
    """

    model_config = ConfigDict(extra="forbid")

    next_cursor: str | None = Field(default=None, description=NEXT_CURSOR_DESCRIPTION)
    total: int = total_field("members (all organisms, or target_organism when given)")
    returned: int = Field(description=RETURNED_DESCRIPTION)

    locus: str
    organism: str = Field(
        description=(
            "Canonical organism as requested — echoed, not inferred from the hit. "
            "Does not scope the search (see class docstring)"
        )
    )
    found: bool = Field(description="True if the locus maps to an ortholog group")
    group: dict[str, Any] | None = Field(
        default=None, description="Group metadata {id, name, evolutionary_rate, level_name, …}"
    )
    organism_count: int = Field(
        description=(
            "Number of member organisms in the whole ortholog group (pre-cap) "
            "— the true cluster total, unaffected by the member cap below"
        )
    )
    member_count: int = Field(description="Member genes before the cap (pre-cap; = total)")
    truncated: bool = Field(description="True if the member list was capped")
    members: list[dict[str, Any]] = Field(
        default_factory=list, description="Per-gene {organism, gene_id, xref, description}"
    )
    target_organism: str | None = Field(
        default=None,
        description="Canonical organism the members were filtered to, when target_organism was passed",
    )
    member_count_all_organisms: int | None = Field(
        default=None,
        description="Whole-group member total (pre-filter, pre-cap); present only when filtered",
    )
    upstream_version: str | None = upstream_version_field(
        "OrthoDB", "the release pinned in every request path (/v12/)"
    )


class AraGwasAssociations(BaseModel):
    """AraGWAS GWAS associations for an Arabidopsis locus.

    Arabidopsis-only. ``association_count`` is the true total even when the row
    list is page-capped.
    """

    model_config = ConfigDict(extra="forbid")

    next_cursor: str | None = Field(default=None, description=NEXT_CURSOR_DESCRIPTION)
    total: int = total_field("associations")

    locus: str
    organism: str = Field(description="Always arabidopsis_thaliana")
    found: bool = Field(description="True once the associations endpoint returned 200")
    association_count: int = Field(description="Total associations (pre-cap)")
    returned: int = Field(description="Associations returned (post page-cap)")
    truncated: bool = Field(description="True if pagination was capped")
    associations: list[dict[str, Any]] = Field(
        default_factory=list,
        description=(
            "Per-hit {score, maf, mac, over_bonferroni, over_fdr, over_permutation, snp{…}, "
            "study{…, thresholds}}. score is -log10(p); study.thresholds holds that study's "
            "bonferroni_threshold05/01, bh_threshold and permutation_threshold on the same "
            "scale, which over_bonferroni / over_fdr / over_permutation compare score against"
        ),
    )
    upstream_version: str | None = upstream_version_field(
        "AraGWAS", None, current_release="aragwas"
    )


class ArabidopsisNaturalVariation(BaseModel):
    """1001 Genomes natural-variation SNP effects for an Arabidopsis locus.

    Arabidopsis-only. ``variant_count`` is the true row total even when capped.
    """

    model_config = ConfigDict(extra="forbid")

    next_cursor: str | None = Field(default=None, description=NEXT_CURSOR_DESCRIPTION)
    total: int = total_field("variant effects")

    locus: str
    organism: str = Field(description="Always arabidopsis_thaliana")
    found: bool = Field(description="True once the effects endpoint returned 200")
    transcript: str = Field(description="Transcript-scoped gene id used (e.g. AT1G01060.1)")
    region: str | None = Field(default=None, description="Genomic span, e.g. 'Chr1:33666..37840'")
    variant_count: int = Field(description="Total effect rows (pre-cap)")
    returned: int = Field(description="Effect rows returned (post-cap)")
    truncated: bool = Field(description="True if the effect list was capped")
    variants: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Per-effect {chr, position, accession_id, effect, impact, amino_acid_change, …}",
    )


class GrameneHomolog(BaseModel):
    """One ortholog/paralog entry from Gramene compara.

    Gramene's ``fl=homology`` projection groups homologs by category and
    only emits target loci (as strings), plus a single gene_tree_id at the
    record level. Per-row taxon, identity, protein ID, dn/ds, and
    goc_score are NOT exposed by this endpoint, so we deliberately omit
    those fields rather than carry always-None placeholders.
    """

    model_config = ConfigDict(extra="allow")

    target_locus: str | None = Field(default=None)
    type: str | None = Field(
        default=None,
        description=(
            "Gramene homology category, as upstream names it, e.g. ortholog_one2one, "
            "ortholog_many2many, syntenic_ortholog_one2one, within_species_paralog, "
            "homoeolog_one2one (wheat). homology_type='ortholog' keeps the categories "
            "whose name contains 'ortholog', 'paralog' those containing 'paralog'"
        ),
    )
    gene_tree_id: str | None = Field(
        default=None,
        description=(
            "Gramene gene-tree ID (shared across all homologs in the record). "
            "Gramene's release, not rest.ensembl.org's: a tree rebuilt since has "
            "another id there, so gene_tree_members takes locus= instead"
        ),
    )
    organism: str | None = Field(
        default=None,
        description=(
            "Gramene species slug of target_locus; present with with_organism or "
            "target_organism, null when Gramene has no record for the locus"
        ),
    )


class GrameneHomologs(BaseModel):
    """Gramene compara homology response wrapper."""

    model_config = ConfigDict(extra="forbid")

    next_cursor: str | None = Field(default=None, description=NEXT_CURSOR_DESCRIPTION)
    returned: int = Field(description=RETURNED_DESCRIPTION)

    locus: str
    release: str = Field(description="Gramene release identifier, e.g. v69")
    total: int = total_field("homologs (after any target_organism filter)")
    truncated: bool = Field(
        default=False,
        description="True when the row list was capped (< total); pass limit= to change the cap",
    )
    homologs: list[GrameneHomolog]
    target_organism: str | None = Field(
        default=None,
        description="Canonical organism the rows were filtered to, when target_organism was passed",
    )
    total_all_organisms: int | None = Field(
        default=None,
        description="Homolog total before the organism filter; present only when filtered",
    )
    excluded_categories: dict[str, int] = Field(
        description=(
            "Homologs Gramene returned that homology_type left out, counted per "
            "category (e.g. {'within_species_paralog': 3, 'homoeolog_one2one': 2} "
            "under 'ortholog'); empty under 'all'. Counted over every organism, "
            "before any target_organism filter"
        ),
    )
    upstream_version: str | None = upstream_version_field(
        "Gramene", "the release pinned in the request path (e.g. 'v69'); same value as release"
    )


class KeggPathway(BaseModel):
    """One KEGG pathway entry."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(description="KEGG pathway ID, e.g. ath04075")
    name: str = Field(description="Pathway name from KEGG NAME line")
    pathway_class: str = Field(description="Hierarchical category from KEGG CLASS line")


class KeggPathways(BaseModel):
    """KEGG pathway-membership response wrapper."""

    model_config = ConfigDict(extra="forbid")

    locus: str
    organism: str = Field(description="Resolved canonical organism slug, e.g. arabidopsis_thaliana")
    kegg_gene_id: str = Field(description='e.g. "ath:at1g01010"')
    entrez_gene_id: str | None = Field(
        default=None,
        description="Entrez Gene ID from the non-Arabidopsis KEGG↔Entrez bridge; absent for ath.",
    )
    pathways: list[KeggPathway]
    errors: list[str] = Field(
        default_factory=list,
        description="Per-pathway step-2 failures (kept inline so the call doesn't abort)",
    )
    upstream_version: str | None = upstream_version_field("KEGG", None, current_release="kegg")


class BarGeneSummary(BaseModel):
    """BAR ThaleMine + GAIA-aliases response for an Arabidopsis locus.

    Merges ``/thalemine/gene_information/{locus}`` (TAIR curator summary +
    Araport11 computational description, positional row under an
    InterMine envelope) with ``/gaia/aliases/{locus}`` (NCBI Gene ID +
    cross-DB synonyms: RefSeq, UniProt, locus-model IDs). Arabidopsis
    only — ThaleMine carries only taxon 3702.

    Replaces the v0.9 ``tair_locus_info`` subscription-gated stub for
    Arabidopsis Curator Summary lookup (BAR is keyless and a Global Core
    Biodata Resource as of 2023).
    """

    model_config = ConfigDict(extra="forbid")

    locus: str
    agi: str | None = Field(
        default=None,
        description='AGI primary identifier echoed by ThaleMine, e.g. "AT1G01010"',
    )
    symbol: str | None = Field(default=None, description='Gene symbol, e.g. "NAC001"')
    full_name: str | None = Field(default=None, description="Gene name from ThaleMine")
    tair_locus_id: str | None = Field(
        default=None,
        description='TAIR locus ID from Gene.secondaryIdentifier, e.g. "locus:2200935"',
    )
    synonyms: list[str] = Field(
        default_factory=list,
        description="TAIR aliases (CSV from Gene.tairAliases, split on commas + stripped)",
    )
    computational_description: str | None = Field(
        default=None,
        description="Gene.tairComputationalDescription — Araport11-sourced computed description",
    )
    curator_summary: str | None = Field(
        default=None,
        description="Gene.tairCuratorSummary — the TAIR-curated functional summary prose",
    )
    brief_description: str | None = Field(
        default=None,
        description="Gene.briefDescription — short blurb (often same as full_name)",
    )
    tair_short_description: str | None = Field(
        default=None,
        description="Gene.tairShortDescription — TAIR-specific short description",
    )
    ncbi_gene_id: str | None = Field(
        default=None,
        description="NCBI Gene ID from /gaia/aliases/ — None if BAR has no NCBI cross-ref",
    )
    aliases: list[str] = Field(
        default_factory=list,
        description=(
            "Cross-DB aliases from /gaia/aliases/ (RefSeq accessions, UniProt accessions, "
            "TIGR locus-model IDs, and TAIR aliases). Empty list if /gaia degraded."
        ),
    )
    species: Literal["arabidopsis_thaliana"]
    source_url: str = link_field("ThaleMine endpoint URL for traceability", optional=False)


class BarEfpEcotype(BaseModel):
    """One ecotype row from BAR's world-eFP natural-variation expression view."""

    model_config = ConfigDict(extra="allow")

    code: str = Field(description='Ecotype numeric code, e.g. "111"')
    name: str = Field(
        description=(
            'Ecotype name + provenance, e.g. "Bay-0 (CS6608) from Bayreuth, Germany". '
            "Stripped at first <br> so the leading label is uncluttered; climate "
            "fragments live in the upstream source URL."
        ),
    )
    samples: list[str] = Field(
        default_factory=list,
        description='Replicate sample IDs, e.g. ["ATGE_111_A", "ATGE_111_B"]',
    )
    ctrl_samples: list[str] = Field(
        default_factory=list,
        description="Control sample IDs used by BAR to compute relative expression",
    )
    values: dict[str, float] = Field(
        default_factory=dict,
        description="Per-replicate expression values; keys match `samples`",
    )
    mean: float | None = Field(
        default=None,
        description="Mean of `values`; None if no replicates",
    )
    position: dict[str, str] | None = Field(
        default=None,
        description='Collection lat/lng, e.g. {"lat": "49.95", "lng": "11.57"}',
    )
    source: str | None = Field(
        default=None,
        description="Upstream TairObject URL for the bio_sample_collection record",
    )


class BarEfpExpression(BaseModel):
    """BAR world-eFP natural-variation expression response wrapper.

    Wraps ``/microarray_gene_expression/world_efp/arabidopsis/{locus}``. The
    world-eFP view returns expression across ~36 Arabidopsis ecotypes (Bay-0,
    Col-0, Cvi-1, Ler-2, ...) with per-replicate values, control samples for
    each ecotype, and collection coordinates. Arabidopsis only.
    """

    model_config = ConfigDict(extra="forbid")

    locus: str
    probeset: str | None = Field(
        default=None,
        description="Microarray probeset ID, uniform across ecotypes for one gene",
    )
    ecotype_count: int = Field(description="Number of ecotype rows in `ecotypes`")
    ecotypes: list[BarEfpEcotype]
    species: Literal["arabidopsis_thaliana"]
    source_url: str = link_field("BAR world-eFP endpoint URL for traceability", optional=False)


class BarAIVPaper(BaseModel):
    """One curated GRN paper row from BAR AIV Arabidopsis lane.

    From ``/interactions/get_paper_by_agi/{locus}``: each entry is a yeast
    one-hybrid / ChIP / curated TF-target study referencing the queried AGI
    as a node. `tags` is pipe-split into a list of ``"name:type"`` items
    (e.g. ``"PLT3:Gene"``, ``"auxin:Misc"``, ``"wound:Condition"``).
    """

    model_config = ConfigDict(extra="allow")

    source_id: int | None = Field(default=None, description="BAR internal study ID")
    pmid: str | None = Field(default=None, description='PubMed ID, e.g. "29462363"')
    title: str | None = Field(default=None, description="Study title with citation")
    image_url: str | None = link_field("BAR-hosted thumbnail of the GRN network diagram")
    comments: str | None = Field(default=None, description="BAR curator commentary on the study")
    cyjs_layout: str | None = Field(
        default=None,
        description="Cytoscape.js layout config (JSON string) for the GRN view",
    )
    tags: list[str] = Field(
        default_factory=list,
        description='Pipe-split "name:type" tags, e.g. ["PLT3:Gene", "auxin:Misc"]',
    )


class BarAIVPartner(BaseModel):
    """One predicted PPI partner row from BAR AIV Rice lane.

    From ``/interactions/rice/{locus}``: each entry is a predicted
    protein-protein interaction where ``protein_1`` is the queried locus
    and ``protein_2`` is the partner. ``partner_locus`` is derived as the
    non-queried side for ergonomic access.
    """

    model_config = ConfigDict(extra="allow")

    partner_locus: str | None = Field(
        default=None,
        description="MSU LOC_Os* locus of the predicted interactor",
    )
    protein_1: str | None = Field(default=None, description="First protein in the pair")
    protein_2: str | None = Field(default=None, description="Second protein in the pair")
    pcc: float | None = Field(
        default=None,
        description="Pearson correlation of co-expression evidence (range -1 to 1)",
    )
    total_hits: int | None = Field(default=None, description="Count of supporting evidence hits")
    num_species: int | None = Field(
        default=None,
        description="Species count supporting the prediction (BAR upstream field: Num_species)",
    )
    quality: int | None = Field(
        default=None,
        description="BAR-internal evidence quality score (upstream: Quality)",
    )


class BarAIVInteractions(BaseModel):
    """BAR AIV response wrapper — interactions for Arabidopsis or rice.

    The two BAR AIV lanes return completely different shapes, so this
    envelope uses ``kind`` as a discriminator:

      ``kind="grn_papers"``      → ``papers`` list populated, ``partners`` empty
                                   (Arabidopsis, curated GRN references)
      ``kind="ppi_predictions"`` → ``partners`` list populated, ``papers`` empty
                                   (Rice, predicted PPI pairs with PCC)

    Other organisms in the registry have no AIV lane — the underlying
    backend raises ``OrganismNotSupported`` before this model is built.
    """

    model_config = ConfigDict(extra="forbid")

    locus: str
    organism: Literal["arabidopsis_thaliana", "oryza_sativa"]
    kind: Literal["grn_papers", "ppi_predictions"] = Field(
        description="Discriminator: grn_papers (Arabidopsis) or ppi_predictions (rice)",
    )
    count: int = Field(description="Total rows returned (len of papers or partners)")
    papers: list[BarAIVPaper] = Field(
        default_factory=list,
        description="GRN paper refs (populated when kind=grn_papers)",
    )
    partners: list[BarAIVPartner] = Field(
        default_factory=list,
        description="PPI predictions (populated when kind=ppi_predictions)",
    )
    source_url: str = link_field("BAR AIV endpoint URL for traceability", optional=False)


class StringPartner(BaseModel):
    """One STRING interaction-partner row."""

    model_config = ConfigDict(extra="allow")

    string_id: str | None = Field(default=None, description='e.g. "3702.AT3G15500.1"')
    preferred_name: str | None = Field(default=None, description="Human-readable gene symbol")
    score: float | None = Field(default=None, description="Combined STRING confidence [0,1]")
    escore: float | None = Field(default=None, description="Experimental sub-score")
    dscore: float | None = Field(default=None, description="Database sub-score")
    tscore: float | None = Field(default=None, description="Textmining sub-score")
    pscore: float | None = Field(default=None, description="Predicted (homology) sub-score")


class StringInteractions(BaseModel):
    """STRING interaction-partners response wrapper."""

    model_config = ConfigDict(extra="forbid")

    total: int | None = unstated_total_field("partners")
    returned: int = Field(description=RETURNED_DESCRIPTION)
    truncated: bool | None = Field(default=None, description=UNKNOWN_TRUNCATED_DESCRIPTION)

    query: str = Field(description="The locus or accession the user passed")
    accession: str = Field(description="UniProt accession actually queried at STRING")
    organism: str = Field(description="Plant organism canonical slug, e.g. arabidopsis_thaliana")
    partners: list[StringPartner]
    upstream_version: str | None = upstream_version_field("STRING", None, current_release="string")


class CoexNeighbor(BaseModel):
    """One ATTED-II co-expression neighbor entry (API v5)."""

    model_config = ConfigDict(extra="allow")

    locus: str | None = Field(
        default=None,
        description="Target locus (first element of upstream 'other_id' list)",
    )
    entrez_gene_id: int | None = Field(
        default=None,
        description="NCBI Entrez gene ID (upstream 'gene' field)",
    )
    score: float = Field(
        description=(
            "Coexpression score in the release's own index, named by the "
            "response's score_type; higher = stronger coexpression"
        ),
    )
    z_score: float | None = Field(
        default=None,
        description=(
            "ATTED-II z-score; higher = stronger coexpression. Null unless "
            "score_type is 'z' (Ath-u.c4-0); read score for every release"
        ),
    )


class AttedCoexpression(BaseModel):
    """ATTED-II coexpression response wrapper."""

    model_config = ConfigDict(extra="forbid")

    total: int | None = unstated_total_field("coexpression neighbours")
    returned: int = Field(description=RETURNED_DESCRIPTION)
    truncated: bool | None = Field(default=None, description=UNKNOWN_TRUNCATED_DESCRIPTION)

    locus: str
    atted_release: str = Field(
        description="ATTED-II DB identifier, e.g. Ath-u.c4-0 (release version included)",
    )
    score_type: str = Field(
        description=(
            "The coexpression index every neighbour's score is in, as ATTED-II "
            "declares it: 'z' for Ath-u.c4-0, 'LSmr' (logit score) for the "
            "other releases"
        ),
    )
    neighbors: list[CoexNeighbor]
    upstream_version: str | None = upstream_version_field(
        "ATTED-II", "the db= pinned in the request (e.g. 'Ath-u.c4-0'); same value as atted_release"
    )


class StepRow(BaseModel):
    """One backend call inside a synthesis envelope.

    ``status="ok"`` populates ``result`` — unless the orchestrator carries the
    payload elsewhere in the envelope (``gene_report`` keeps it once, under
    ``result.sections``), in which case the row is the audit trail alone and
    ``result`` is None. ``status="error"`` populates ``error`` with the
    existing ``[ExceptionClass] message`` wire format from
    ``errors.PlantGenomicsError.__str__``. ``status="skipped"`` populates
    ``error`` with a human-readable skip reason (e.g. phase 1 failed).
    """

    model_config = ConfigDict(extra="forbid")

    step: int = Field(description="1-indexed position in the orchestrator's execution order")
    tool: str = Field(description="Backend tool name, e.g. ensembl_plants_lookup_locus")
    status: Literal["ok", "error", "skipped"]
    elapsed_s: float | None = Field(
        default=None,
        description=(
            "Per-step wall time: every awaited backend call is timed on its own, "
            "including inside a phase-2 gather. None only for rows that never "
            "ran (skipped, or a phase-0 pre-call validation failure); "
            "SynthesisEnvelope.elapsed_s carries the orchestrator total."
        ),
    )
    result: dict | list | None = Field(
        default=None,
        description='Backend payload when status="ok"; None otherwise',
    )
    error: str | None = Field(
        default=None,
        description='"[ExceptionClass] message" when status="error"; skip reason when "skipped"',
    )

    @model_validator(mode="after")
    def _check_status_coherence(self) -> StepRow:
        if self.status == "ok":
            if self.error is not None:
                raise ValueError("status='ok' requires error is None")
        elif self.status == "error":
            if self.error is None or self.result is not None:
                raise ValueError("status='error' requires error is not None and result is None")
        elif self.status == "skipped":  # noqa: SIM102 — parallel guard-clause branches
            if self.error is None or self.result is not None:
                raise ValueError("status='skipped' requires error is not None and result is None")
        return self


class SynthesisEnvelope(BaseModel):
    """Composed result of a synthesis orchestrator.

    ``result`` is ``None`` when the root (phase 1) step errored — the
    failure is recorded in ``steps[0]`` and phase-2 steps carry
    ``status="skipped"``.
    """

    model_config = ConfigDict(extra="forbid")

    tool: str = Field(description="Synthesis tool name, e.g. analyze_locus_synth")
    input: dict = Field(description="Echoed input arguments")
    started_at: str = Field(description="ISO 8601 UTC timestamp")
    elapsed_s: float = Field(description="Total orchestrator wall time")
    steps: list[StepRow] = Field(description="Per-backend execution rows")
    result: dict | None = Field(
        default=None,
        description="Composed cross-source result; None if root step failed",
    )
    failed_steps: list[int] = Field(
        default_factory=list,
        description=(
            'Step numbers whose status is "error". Non-empty means the result is '
            "partial: the call succeeded, so it is not an error result, but these "
            "backends failed and their sections are missing; each step's error says why."
        ),
    )

    @model_validator(mode="after")
    def _derive_failed_steps(self) -> SynthesisEnvelope:
        # A failed step was visible only in its own row's status, so a dossier
        # whose root lookup failed read as a whole answer (2026-11-10). Derived
        # here so no orchestrator can forget it; a given value must agree.
        failed = [s.step for s in self.steps if s.status == "error"]
        if "failed_steps" in self.model_fields_set and self.failed_steps != failed:
            raise ValueError(
                f"failed_steps {self.failed_steps} disagrees with the steps' statuses ({failed})"
            )
        self.failed_steps = failed
        return self


class MaizeTranslationRow(BaseModel):
    """One queried gene model and what MaizeGDB's table says it translates to."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(description="The queried gene model, in MaizeGDB's letter case")
    status: Literal["mapped", "no_counterpart", "not_in_table"] = Field(
        description=(
            "mapped: targets lists one or more models; no_counterpart: the table "
            "lists the model with no counterpart in the other assembly; "
            "not_in_table: the table does not list it, so this source says nothing"
        )
    )
    targets: list[str] = Field(
        description="Models in the other assembly, in MaizeGDB's order; [] unless mapped"
    )


class MaizeTranslationSource(BaseModel):
    """Which file answered: enough to tell one release of the table from another."""

    model_config = ConfigDict(extra="forbid")

    url: str = link_field("The table read", optional=False)
    last_modified: str | None = Field(description="The file's Last-Modified header")
    sha256: str = Field(description="sha256 of the file as downloaded")
    rows: int = Field(description="Source models the table lists")
    rows_without_counterpart: int = Field(description="Of those, models with no target")


class MaizeGeneTranslation(BaseModel):
    """MaizeGDB's B73 gene-model translation for a batch of IDs."""

    model_config = ConfigDict(extra="forbid")

    direction: Literal["v4_to_v5", "v5_to_v4"]
    from_assembly: str = Field(description="RefGen_v4 or RefGen_v5")
    to_assembly: str = Field(description="RefGen_v5 or RefGen_v4")
    count: int = Field(description="Distinct IDs queried (duplicates collapsed)")
    mapped: int = Field(description="Results with status mapped")
    no_counterpart: int = Field(description="Results with status no_counterpart")
    not_in_table: int = Field(description="Results with status not_in_table")
    results: list[MaizeTranslationRow]
    source: MaizeTranslationSource
    upstream_version: str | None = upstream_version_field(
        "MaizeGDB",
        "the table's Last-Modified header, a date: MaizeGDB gives the table no release number",
    )


class IdMappingAccession(BaseModel):
    """One UniProtKB entry an ID maps to."""

    model_config = ConfigDict(extra="forbid")

    accession: str = Field(description="UniProtKB primary accession")
    entry_type: str | None = Field(
        description="UniProt's entryType, e.g. 'UniProtKB unreviewed (TrEMBL)'"
    )
    reviewed: bool = Field(description="True for a Swiss-Prot (reviewed) entry")


class IdMappingRow(BaseModel):
    """One queried ID and every UniProtKB entry it maps to."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(description="The queried ID, as sent")
    status: Literal["mapped", "unmapped"] = Field(
        description="unmapped: UniProt listed the ID in failedIds (it maps to no entry)"
    )
    accessions: list[IdMappingAccession] = Field(description="Every entry, in UniProt's order")


class UniProtIdMapping(BaseModel):
    """UniProt's ID mapping service for a batch of IDs: every entry per ID."""

    model_config = ConfigDict(extra="forbid")

    from_db: str = Field(description="UniProt's name for the source database")
    to_db: str = Field(description="Always UniProtKB")
    count: int = Field(description="Distinct IDs queried (duplicates collapsed)")
    mapped: int = Field(description="Results with status mapped")
    unmapped: int = Field(description="Results with status unmapped")
    obsolete_count: int | None = Field(
        description="UniProt's obsoleteCount for the job: mapped entries now obsolete"
    )
    results: list[IdMappingRow]
    upstream_version: str | None = upstream_version_field("UniProt", "the x-uniprot-release header")
