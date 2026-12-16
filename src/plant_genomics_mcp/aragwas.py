"""AraGWAS association client — Arabidopsis locus → GWAS hits.

AraGWAS (aragwas.1001genomes.org) is a curated catalog of genome-wide
association study hits across the Arabidopsis 1001 Genomes panel. Its
per-gene endpoint returns every significant SNP association overlapping a
locus, each carrying effect size (score), minor-allele frequency, the SNP's
predicted molecular effect, and the phenotype/study it came from.

Arabidopsis-only by construction — the panel is *A. thaliana* accessions — so
any other organism raises ``OrganismNotSupported``. A valid AGI locus with no
associations returns ``found=True`` with an empty list. An unknown locus makes
the upstream 500, like an outage; AraGWAS's gene search tells them apart, so
it is ``NotFoundError`` and an outage stays ``UpstreamUnavailableError``.

Endpoint (paginated via ``links.next``):
    https://aragwas.1001genomes.org/api/genes/{AGI}/associations/
"""

from __future__ import annotations

import re
from typing import Any

import httpx

from plant_genomics_mcp import _http, cache, organisms, validators
from plant_genomics_mcp.errors import (
    NotFoundError,
    OrganismNotSupported,
    PlantGenomicsError,
    UpstreamUnavailableError,
)

BASE_URL = "https://aragwas.1001genomes.org"
DEFAULT_TIMEOUT = 30.0
MAX_RETRIES = 3

# Rows per answer. The default is one upstream page: at the old 100-row default
# every Arabidopsis answer in the ARF dossier was 36-40k tokens, over Claude
# Code's 25k default cap on its own (22 of 22 loci, 2026-09-27). Rows come
# strongest first; ``next_cursor`` resumes at the first row not returned.
DEFAULT_LIMIT = 25
MAX_LIMIT = 100

# Follow at most this many upstream pages per answer: AraGWAS honours
# ``?limit=`` (checked live, 100 rows on one page), so this only bounds an
# upstream that pages shorter than asked. ``association_count`` always reports
# the true total (from the API ``count``) even when page-capped.
MAX_PAGES = 4

_CACHE = cache.TTLCache()


def _resolve_limit(limit: int | None) -> int:
    """Clamp a caller's ``limit`` into ``1..MAX_LIMIT`` (gramene's rule): a
    non-positive limit is nonsense, not a request for everything."""
    if limit is None:
        return DEFAULT_LIMIT
    return max(1, min(int(limit), MAX_LIMIT))


_PAGE = _http.expect_page("count", "results")


def _page_shape(value: object) -> dict[str, Any]:
    """A page read the way :func:`lookup_locus` reads it, before the store.

    A row whose ``snp``, ``study`` or ``phenotype``, or a page whose ``links``,
    was not an object leaked a raw ``AttributeError`` from the projection,
    after the page was stored (#96). The locus only picks an annotation, so
    any locus reads the row.
    """
    page = _PAGE(value)
    for assoc in page["results"]:
        _project(assoc, "")
    # The next page is asked for at the offset read so far, so a page that names
    # one but holds no rows would ask for itself again.
    if (page.get("links") or {}).get("next") and not page["results"]:
        raise _http.UnreadableBody("a page naming a next page held no rows")
    return page


async def _get(client: httpx.AsyncClient, url: str) -> dict[str, Any]:
    """GET one AraGWAS page (cached by full URL), returning the parsed dict."""
    return await _http.cached_get(
        client,
        _CACHE,
        url,
        service="AraGWAS associations",
        headers={"Accept": "application/json"},
        timeout=DEFAULT_TIMEOUT,
        max_retries=MAX_RETRIES,
        # Checked before the store: read afterwards, a page without its count
        # was stored first and failed the call for the whole TTL.
        shape=_page_shape,
    )


async def _has_gene(client: httpx.AsyncClient, locus: str) -> bool | None:
    """Whether AraGWAS's gene search lists ``locus``; ``None`` if it cannot say.

    Every per-gene endpoint answers a gene AraGWAS does not have with a 500
    (live 2026-09-30, AT1G99990), so a failed lookup is either. The search
    answers 200 either way: the gene, or ``[]``. It matches by prefix
    ('AT1G0101' lists AT1G01010), so only the gene's own id counts.
    """
    try:
        rows = await _http.cached_get(
            client,
            _CACHE,
            f"{BASE_URL}/api/genes/autocomplete/?term={locus}",
            service="AraGWAS gene search",
            headers={"Accept": "application/json"},
            timeout=DEFAULT_TIMEOUT,
            max_retries=MAX_RETRIES,
            shape=_http.object_rows,
        )
    except PlantGenomicsError:
        # Any failure: a 429 or 403 here raised its own class and replaced
        # the outage it was asked about (PR #220 review).
        return None
    return any(row.get("id") == locus for row in rows)


def _annotation_for(snp: dict[str, Any], locus: str) -> dict[str, Any]:
    """Pick the SNP annotation for this gene (else the first), else empty."""
    anns = [a for a in snp.get("annotations") or [] if isinstance(a, dict)]
    for a in anns:
        if a.get("geneName") == locus:
            return a
    return anns[0] if anns else {}


# Issue #137: AraGWAS stores study.name as a one-element Python tuple repr,
# "('As75_raw_Full imputed genotype_amm',)" (live, 2026-09-22). Anchored,
# no nested quantifiers: one quote, anything but that quote, the same quote.
_TUPLE_REPR = re.compile(r"^\((['\"])([^'\"]*)\1,\)\Z")


def _study_name(name: Any) -> Any:
    """Unwrap AraGWAS's tuple-repr study name; anything else comes back as sent."""
    if isinstance(name, str):
        match = _TUPLE_REPR.match(name)
        if match:
            return match.group(2)
    return name


def _thresholds(study: dict[str, Any]) -> dict[str, Any]:
    """The study's own significance thresholds, keyed by AraGWAS's names.

    Same -log10(p) scale as ``score``: bonferroni_threshold05 is
    -log10(0.05 / total_associations) (checked live against the study's own
    total). over_bonferroni / over_fdr / over_permutation are ``score`` against
    bonferroni_threshold05 / bh_threshold / permutation_threshold.
    """
    out: dict[str, Any] = {}
    for item in study.get("thresholds") or []:
        if isinstance(item, dict) and isinstance(item.get("name"), str):
            out[item["name"]] = item.get("value")
    return out


def _project(assoc: dict[str, Any], locus: str) -> dict[str, Any]:
    """Project one AraGWAS association to the surfaced field set."""
    snp = assoc.get("snp") or {}
    ann = _annotation_for(snp, locus)
    study = assoc.get("study") or {}
    pheno = study.get("phenotype") or {}
    return {
        "score": assoc.get("score"),
        "maf": assoc.get("maf"),
        "mac": assoc.get("mac"),
        "over_bonferroni": assoc.get("overBonferroni"),
        "over_fdr": assoc.get("overFDR"),
        "over_permutation": assoc.get("overPermutation"),
        "snp": {
            "chr": snp.get("chr"),
            "position": snp.get("position"),
            "ref": snp.get("ref"),
            "alt": snp.get("alt"),
            "coding": snp.get("coding"),
            "gene": snp.get("geneName"),
            "effect": ann.get("effect"),
            "impact": ann.get("impact"),
            "amino_acid_change": ann.get("aminoAcidChange"),
            "transcript": ann.get("transcriptId"),
        },
        "study": {
            "name": _study_name(study.get("name")),
            "method": study.get("method"),
            "phenotype": pheno.get("name"),
            "phenotype_description": pheno.get("description"),
            "thresholds": _thresholds(study),
        },
    }


async def lookup_locus(
    client: httpx.AsyncClient,
    locus: str,
    organism: str | int = organisms.DEFAULT_ORGANISM,
    cursor: str | None = None,
    limit: int | None = None,
) -> dict[str, Any]:
    """Fetch AraGWAS GWAS associations for an Arabidopsis locus.

    ``limit`` caps the rows (default ``DEFAULT_LIMIT``, clamped to
    ``1..MAX_LIMIT``). ``cursor`` is a ``next_cursor`` from the previous call
    (#123); it resumes at AraGWAS's own ``offset``, whatever ``limit`` either
    call used.

    Raises ``OrganismNotSupported`` for any non-Arabidopsis organism (the panel
    is *A. thaliana* only). Follows pagination up to ``MAX_PAGES``;
    ``association_count`` is the true total even when the row list is capped.
    """
    canonical = organisms.resolve(organism).canonical
    if canonical != "arabidopsis_thaliana":
        raise OrganismNotSupported(
            backend="aragwas", organism=canonical, supported=["arabidopsis_thaliana"]
        )
    locus = validators.assert_valid_agi(locus, backend="AraGWAS")
    query = {"locus": locus}
    position = _http.decode_cursor("aragwas_associations", query, cursor, fields={"offset": int})
    offset: int = position.get("offset", 0)
    cap = _resolve_limit(limit)
    first = f"{BASE_URL}/api/genes/{locus}/associations/?limit={cap}"
    url: str | None = f"{first}&offset={offset}" if offset else first
    associations: list[dict[str, Any]] = []
    total = 0
    pages = 0
    read = offset
    while url and pages < MAX_PAGES and len(associations) < cap:
        try:
            page = await _get(client, url)
        except UpstreamUnavailableError as outage:
            # A 500 on the first page: the gene is unknown, or AraGWAS is down.
            if pages == 0 and outage.status == 500 and await _has_gene(client, locus) is False:
                raise NotFoundError(f"AraGWAS has no gene {locus!r}") from outage
            raise
        total = _http.stated_count(page, "count", service="AraGWAS associations")
        associations.extend(_project(assoc, locus) for assoc in page["results"])
        read += len(page["results"])
        links = page.get("links") or {}
        next_url = links.get("next")
        # The link says only that more rows follow; the next page is asked for
        # on this locus's own URL at the offset read so far (the link's own
        # form, live 2026-12-13), never at the link. Followed, a same-host link
        # could name another endpoint, the gene search ``_has_gene`` reads, and
        # store this page under its cache key past its shape (#96); off-host it
        # was an SSRF vector (audit L5). Only a same-host link means more:
        # ``startswith(BASE_URL + "/")`` is a host match, not a bare prefix,
        # which would also take ``https://aragwas.1001genomes.org.evil.example/``.
        more = isinstance(next_url, str) and next_url.startswith(BASE_URL + "/")
        url = f"{first}&offset={read}" if more else None
        pages += 1
    # An upstream page longer than asked is cut here; the cursor below resumes
    # at the first row not returned, so the cut rows come next, not never.
    associations = associations[:cap]
    return {
        "locus": locus,
        "organism": canonical,
        "found": True,
        "association_count": total,
        **_http.counted(total, associations, offset=offset),
        # total>offset+returned is the usual signal (the count is always stated:
        # stated_count raises on a null or absent one). A still-set next link
        # covers a count lower than the pages behind it, so more rows are never
        # reported as none (audit L3).
        "truncated": total > offset + len(associations) or url is not None,
        "next_cursor": _http.encode_cursor(
            "aragwas_associations", query, {"offset": offset + len(associations)}
        )
        if total > offset + len(associations) or url is not None
        else None,
        "associations": associations,
        # Issue #121: uniform key; null because this backend states no release on
        # the answering response (headers probed live 2026-09-22).
        "upstream_version": None,
    }
