"""1001 Genomes client — Arabidopsis locus → natural SNP variation + effects.

The 1001 Genomes project (tools.1001genomes.org) resequenced 1135 natural
*Arabidopsis thaliana* accessions. Its effects API returns, for a gene, every
SNP effect observed across the panel: the variant's molecular consequence,
impact class, amino-acid change, and which accession carries it.

Arabidopsis-only by construction, so any other organism raises
``OrganismNotSupported``. The gene id is transcript-scoped (``.1`` appended when
the caller passes a bare AGI).

The effects endpoint returns **headerless positional arrays**; the column order
is fixed by the API docs (verified 2026-07-20) and mapped in ``_EFFECT_COLUMNS``.

Two hops:
    /api/v2/gi2coords/TAIR10/{AGI}.1                      → genomic region span
    /api/v1.1/effects.json?type=snps;accs=all;gid={AGI}.1 → per-accession effects
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

import httpx

from plant_genomics_mcp import _http, cache, organisms, validators
from plant_genomics_mcp.errors import OrganismNotSupported

BASE_URL = "https://tools.1001genomes.org"
DEFAULT_TIMEOUT = 30.0
MAX_RETRIES = 3

# Reference annotation for the gene→coords lookup.
ANNOTATION = "TAIR10"

# Cap projected effect rows (a gene × 1135 accessions can be thousands).
# ``variant_count`` reports the true total returned by the API even when capped.
MAX_EFFECTS = 300

# Fixed column order of an effects.json row (per API docs, verified 2026-07-20).
_EFFECT_COLUMNS = (
    "chr",
    "position",
    "accession_id",
    "effect",
    "impact",
    "functional_class",
    "codon_change",
    "amino_acid_change",
    "amino_acid_length",
    "gene",
    "transcript_biotype",
    "gene_coding",
    "transcript",
    "exon_rank",
)

_CACHE = cache.TTLCache()

# An unknown transcript, on the coords hop (live, 2026-09-28):
#   400 {"errors":[{"code":202,"message":"Gene identifier not found: AT1G99999.1"}]}
# read as a plain PlantGenomicsError, "the request is broken". The effects
# hop answers the same transcript with a bare HTML 500, so coords is asked
# first and its answer decides.
_NOT_FOUND_400_RE = re.compile(r'"message"\s*:\s*"Gene identifier not found')


async def _get(
    client: httpx.AsyncClient, url: str, shape: Callable[[object], dict[str, Any]]
) -> dict[str, Any]:
    """GET a 1001 Genomes endpoint (cached by full URL), returning the parsed dict."""
    return await _http.cached_get(
        client,
        _CACHE,
        url,
        service="1001 Genomes",
        headers={"Accept": "application/json"},
        timeout=DEFAULT_TIMEOUT,
        max_retries=MAX_RETRIES,
        shape=shape,
        not_found_400_pattern=_NOT_FOUND_400_RE,
    )


def _project_effect(row: Any) -> dict[str, Any] | None:
    """Map one headerless effects row to named fields (``None`` if not a list)."""
    if not isinstance(row, list):
        return None
    return {col: (row[i] if i < len(row) else None) for i, col in enumerate(_EFFECT_COLUMNS)}


async def lookup_locus(
    client: httpx.AsyncClient,
    locus: str,
    organism: str | int = organisms.DEFAULT_ORGANISM,
    cursor: str | None = None,
) -> dict[str, Any]:
    """Fetch 1001 Genomes natural-variation effects for an Arabidopsis locus.

    ``cursor`` is a ``next_cursor`` from the previous page (#123): the effects
    arrive as one list, so a page is an offset into it.

    Raises ``OrganismNotSupported`` for any non-Arabidopsis organism. A bare AGI
    is transcript-scoped to ``{AGI}.1``. ``variant_count`` is the true row total;
    ``variants`` is capped at ``MAX_EFFECTS`` with ``truncated`` flagged.
    """
    canonical = organisms.resolve(organism).canonical
    if canonical != "arabidopsis_thaliana":
        raise OrganismNotSupported(
            backend="1001genomes", organism=canonical, supported=["arabidopsis_thaliana"]
        )
    locus = validators.assert_valid_agi(locus, backend="1001genomes")
    tx = locus if "." in locus else f"{locus}.1"
    query = {"locus": locus}
    position = _http.decode_cursor(
        "arabidopsis_natural_variation", query, cursor, fields={"offset": int}
    )
    offset: int = position.get("offset", 0)

    # Both answers carry their list (live, 2026-09-28); ``{}`` was read as a
    # transcript with no region and no variants.
    coords = await _get(
        client, f"{BASE_URL}/api/v2/gi2coords/{ANNOTATION}/{tx}", _http.expect_fields(regions=list)
    )
    regions = coords["regions"]
    region = regions[0].get("reg_str") if regions and isinstance(regions[0], dict) else None

    eff = await _get(
        client,
        f"{BASE_URL}/api/v1.1/effects.json?type=snps;accs=all;gid={tx}",
        _http.expect_fields(data=list),
    )
    data = eff["data"]
    total = len(data)
    page = data[offset : offset + MAX_EFFECTS]
    variants = [p for row in page if (p := _project_effect(row)) is not None]
    end = offset + len(page)

    return {
        "locus": locus,
        "organism": canonical,
        "found": True,
        "transcript": tx,
        "region": region,
        "variant_count": total,
        **_http.counted(total, variants, offset=offset),
        "next_cursor": _http.encode_cursor("arabidopsis_natural_variation", query, {"offset": end})
        if total > end
        else None,
        # Past the page, not past the projected rows: a malformed effect row is
        # dropped, not withheld, so it must not read as more to fetch.
        "truncated": total > end,
        "variants": variants,
    }
