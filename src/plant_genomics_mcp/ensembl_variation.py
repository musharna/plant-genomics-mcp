"""Ensembl variation client — natural variants over a locus, plus VEP.

Two views onto the Ensembl (Plants) variation data at ``rest.ensembl.org``:

* ``locus_variants`` — resolve a gene locus to its genomic span (reusing
  ``ensembl_plants.lookup_locus``), then list the germline variants overlapping
  it via ``/overlap/region/{species}/{region}?feature=variation``. Answers
  "what natural variation sits in this gene" (EVA/dbSNP-sourced SNPs + indels
  with allele, consequence class, and clinical significance).
* ``vep_annotate`` — predict the molecular consequence of an *arbitrary* variant
  via ``/vep/{species}/region/{region}/{allele}`` (SIFT / consequence terms per
  overlapping transcript). Variant-first, not locus-first: the caller supplies
  the region + allele, so this opens a capability the locus tools can't.

Both ride the same REST host and retry policy as ``ensembl_plants``; this module
keeps its own response cache. No auth. 12/12 organisms.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any, TypeVar

import httpx

from plant_genomics_mcp import _http, cache, ensembl_plants, organisms, validators
from plant_genomics_mcp.errors import NotFoundError, PlantGenomicsError

BASE_URL = "https://rest.ensembl.org"
DEFAULT_TIMEOUT = 30.0
MAX_RETRIES = 3

# Cap the variant rows returned from a single gene span. A dense locus in a
# highly-resequenced species (rice / Arabidopsis) can overlap thousands of EVA
# records; ``variant_count`` always reports the true total even when the row
# list is capped and ``truncated`` is set.
MAX_VARIANTS = 500

# Ensembl's "not found" 400 dialect, plus the 400s VEP answers a region or
# allele it cannot read with (live, 2026-12-08): an unknown chromosome ("No
# slice found for location ZZ9"), a bad allele ("Allele must be A,T,G,C or SO
# term [got: QQ]"), an end before the start ("End coord + 1 is less than start
# coord"), an allele that is the reference ("request for consequence of [C]
# matches reference [C]"). Each is the caller's input, refused as the
# metacharacter checks in vep_annotate refuse it; any other 400 stays a plain
# upstream error.
NOT_FOUND_400_RE = re.compile(
    rf"{ensembl_plants.NOT_FOUND_400_RE.pattern}"
    r"|\bNo slice found for location\b"
    r"|\bAllele must be\b"
    r"|\bEnd coord \+ 1 is less than start coord\b"
    r"|\bmatches reference\b",
    re.IGNORECASE,
)

# The region forms VEP reads (live, 2026-12-08): ``name:pos`` (no strand),
# ``name:start-end``, ``name:start..end`` and ``name:start:end``, the last three
# with an optional ``:strand``. Two numbers after the name are always start and
# end, as VEP reads them: ``1:30427672:1`` is start 30427672, end 1, which VEP
# refuses ("End coord + 1 is less than start coord"), not a position on strand
# 1. A position with a strand is ``1:30427672-30427672:1``. VEP answers a position past the region's end with 200,
# reference ``N`` and a made-up consequence (TAIR10 chromosome 1 is 30,427,671
# bp; ``1:30427672-30427672:1/C`` came back ``N/C`` upstream of AT1G80980), so
# the end is checked against the region's length first.
_REGION_RE = re.compile(
    r"(?P<name>[^:]+):(?P<start>[0-9]+)(?:(?:-|\.\.|:)(?P<end>[0-9]+))?(?::-?1)?"
)

_CACHE = cache.TTLCache()
_T = TypeVar("_T")


async def _get(
    client: httpx.AsyncClient,
    path: str,
    params: dict[str, Any] | None = None,
    *,
    shape: Callable[[object], _T],
) -> _T:
    """GET an Ensembl REST endpoint (own cache), returning parsed JSON."""
    return await _http.cached_get(
        client,
        _CACHE,
        f"{BASE_URL}{path}",
        service=f"Ensembl variation {path}",
        params=params,
        headers={"Accept": "application/json"},
        timeout=DEFAULT_TIMEOUT,
        max_retries=MAX_RETRIES,
        not_found_400_pattern=NOT_FOUND_400_RE,
        shape=shape,
    )


def _project_variant(v: dict[str, Any]) -> dict[str, Any]:
    """Project one ``/overlap`` variation feature to the surfaced field set."""
    return {
        "id": v.get("id"),
        "source": v.get("source"),
        "consequence_type": v.get("consequence_type"),
        "alleles": v.get("alleles"),
        "clinical_significance": v.get("clinical_significance"),
        "seq_region_name": v.get("seq_region_name"),
        "start": v.get("start"),
        "end": v.get("end"),
        "strand": v.get("strand"),
    }


def _resolve_limit(limit: int | None) -> int:
    """Clamp a caller's ``limit`` into ``1..MAX_VARIANTS``.

    A non-positive limit is nonsense rather than a request for everything;
    honouring it literally would return an empty list while ``variant_count``
    reported hundreds, which reads as "this gene has no variants".
    """
    if limit is None:
        return MAX_VARIANTS
    return max(1, min(int(limit), MAX_VARIANTS))


async def locus_variants(
    client: httpx.AsyncClient,
    locus: str,
    organism: str | int = organisms.DEFAULT_ORGANISM,
    limit: int | None = None,
) -> dict[str, Any]:
    """List natural variants overlapping a locus's genomic span.

    Resolves the locus to its coordinates via ``ensembl_plants.lookup_locus``
    (propagating ``NotFoundError`` for an unknown locus), then queries
    ``/overlap/region``. ``variant_count`` is the true overlap total; ``variants``
    is capped at ``limit`` (default ``MAX_VARIANTS``) with ``truncated`` flagged
    when the cap bites. A dense locus returns ~28 KB uncapped, so a caller that
    only needs a count-plus-sample can now say so.
    """
    slug = organisms.ensembl_slug_for(organism)
    gene = await ensembl_plants.lookup_locus(client, locus, organism=organism)
    seq_region = gene.get("seq_region_name")
    start, end = gene.get("start"), gene.get("end")
    if seq_region is None or start is None or end is None:
        raise PlantGenomicsError(
            f"Ensembl lookup for {locus} returned no genomic coordinates "
            f"(seq_region_name/start/end); cannot query variants"
        )
    region_str = f"{seq_region}:{start}-{end}"
    raw = await _get(
        client,
        f"/overlap/region/{slug}/{region_str}",
        params={"feature": "variation"},
        shape=_http.object_rows,
    )
    total = len(raw)
    rows = [_project_variant(v) for v in raw[: _resolve_limit(limit)]]
    return {
        "locus": locus,
        "organism": slug,
        "region": region_str,
        "gene_start": start,
        "gene_end": end,
        "variant_count": total,
        # Compared against the rows actually returned, not against the cap,
        # so the count and the flag agree with what the caller is holding.
        **_http.counted(total, rows),
        "variants": rows,
    }


def _project_consequence(c: dict[str, Any]) -> dict[str, Any]:
    """Project one VEP transcript_consequence to the surfaced field set."""
    return {
        "gene_id": c.get("gene_id"),
        "transcript_id": c.get("transcript_id"),
        "biotype": c.get("biotype"),
        "impact": c.get("impact"),
        "consequence_terms": c.get("consequence_terms"),
        "variant_allele": c.get("variant_allele"),
        "sift_prediction": c.get("sift_prediction"),
        "sift_score": c.get("sift_score"),
        "polyphen_prediction": c.get("polyphen_prediction"),
        "polyphen_score": c.get("polyphen_score"),
        "distance": c.get("distance"),
    }


def _vep_shape(raw: object) -> list[dict[str, Any]]:
    """VEP's rows, and the first row's transcript consequences, all objects."""
    rows = _http.object_rows(raw)
    if rows:
        try:
            _http.object_rows(rows[0].get("transcript_consequences") or [])
        except _http.UnreadableBody as e:
            raise _http.UnreadableBody(f"transcript_consequences {e.args[0]}") from None
    return rows


async def _assert_within_region(client: httpx.AsyncClient, slug: str, region: str) -> None:
    """Refuse a region ending past its seq-region's length.

    The length is Ensembl's own (``/info/assembly/{species}/{name}``, which
    resolves synonyms such as ``Chr1`` as VEP does, and answers an unknown name
    with the same "No slice found" 400). An insertion after the last base
    (``start`` = length + 1, ``end`` = length) is inside.
    """
    match = _REGION_RE.fullmatch(region)
    if match is None:
        return
    name = match["name"]
    end = int(match["end"] or match["start"])
    info = await _get(
        client, f"/info/assembly/{slug}/{name}", shape=_http.expect_fields(length=int)
    )
    length: int = info["length"]
    if end > length:
        raise NotFoundError(
            f"Ensembl VEP: region {region!r} ends at {end}, past the end of {name!r} ({length} bp)"
        )


async def vep_annotate(
    client: httpx.AsyncClient,
    region: str,
    allele: str,
    organism: str | int = organisms.DEFAULT_ORGANISM,
) -> dict[str, Any]:
    """Predict a variant's consequences via Ensembl VEP (region + allele form).

    ``region`` is Ensembl's ``chr:start-end:strand`` (e.g. ``"1:10000-10000:1"``)
    and ``allele`` the alternate base(s) (e.g. ``"C"``). Returns the most-severe
    consequence plus one projected row per overlapping transcript (consequence
    terms, IMPACT, and SIFT when the variant is missense in a coding
    transcript). ``polyphen_*`` stay null: Ensembl VEP runs PolyPhen for human
    only (VEP options page, read 2026-09-27; 0 of 10 plant missense rows
    live). ``found=False`` when Ensembl reports no overlapping feature.
    A region or allele Ensembl refuses (unknown chromosome, bad allele, end
    before start, an allele that is the reference) raises ``NotFoundError``
    quoting its reason, and so does a region ending past its chromosome's
    length, which VEP itself answers with a made-up reference ``N``. A region
    in a form VEP reads but this does not parse goes to VEP unchecked.
    """
    if not region or not allele:
        raise ValueError("vep_annotate requires non-empty region and allele")
    validators.assert_no_path_metachars(region, field="region", backend="Ensembl VEP")
    validators.assert_no_path_metachars(allele, field="allele", backend="Ensembl VEP")
    slug = organisms.ensembl_slug_for(organism)
    await _assert_within_region(client, slug, region)
    rows = await _get(client, f"/vep/{slug}/region/{region}/{allele}", shape=_vep_shape)
    if not rows:
        return {
            "organism": slug,
            "region": region,
            "allele": allele,
            "found": False,
            "most_severe_consequence": None,
            "assembly_name": None,
            "transcript_consequences": [],
        }
    entry = rows[0]
    cons = [_project_consequence(c) for c in entry.get("transcript_consequences") or []]
    return {
        "organism": slug,
        "region": region,
        "allele": allele,
        "found": True,
        "input": entry.get("input"),
        "most_severe_consequence": entry.get("most_severe_consequence"),
        "assembly_name": entry.get("assembly_name"),
        "seq_region_name": entry.get("seq_region_name"),
        "start": entry.get("start"),
        "end": entry.get("end"),
        "allele_string": entry.get("allele_string"),
        "transcript_consequences": cons,
    }
