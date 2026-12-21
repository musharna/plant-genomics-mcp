"""QuickGO REST client — async httpx wrapper around www.ebi.ac.uk/QuickGO.

QuickGO is EBI's Gene Ontology annotation browser. Free, no API key. We
query the ``/annotation/search`` endpoint with a UniProt accession as
``geneProductId``. QuickGO doesn't index plant locus identifiers
(AT1G01010, Os01g0100100, ...) directly — those must first be resolved
to a UniProt accession via ``plant_genomics_mcp.uniprot.lookup_locus``.

We request the documented ``goName`` and ``taxonName`` includeFields so
the wire payload carries human-readable labels alongside the GO IDs. When
QuickGO fails the search that asks for ``taxonName`` but answers the same
search without it, the answer is returned with the name left out and the
payload says so (see ``_WITH_TAXON_NAME_TRIES``).
Endpoint docs: https://www.ebi.ac.uk/QuickGO/api/index.html.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any, TypeVar

import httpx

from plant_genomics_mcp import _http, cache
from plant_genomics_mcp.errors import InvalidArguments, RateLimitError, UpstreamUnavailableError

BASE_URL = "https://www.ebi.ac.uk/QuickGO/services"
DEFAULT_TIMEOUT = 30.0
MAX_RETRIES = 3
DEFAULT_LIMIT = 50
MAX_LIMIT = 100  # QuickGO documents a 100/page upper bound on /search
# QuickGO can fail every search that asks for taxonName while answering the
# same search without it: a 500 "Failed to fetch REST response due to:
# TimeoutException" after 16-20 s with the field, a 200 in under a second
# without (4 of 4 and 2 of 2, plant and human accessions alike). So the search
# with the name gets one try before the search without it is sent; three
# tries would spend most of a minute first, longer than a caller waits.
_WITH_TAXON_NAME_TRIES = 1
# Even one try cost 16-20 s on every uncached call while QuickGO was failing
# them all. So once the search without the name answers after the search with
# it failed, the search with it is skipped for this long, module-wide; then it
# is tried again. A 429 does not count: it says nothing about the name.
TAXON_NAME_FAILURE_TTL_S = 600.0
# The skip window's clock; tests swap in a fake.
_clock = time.monotonic


class _FailureMemo:
    """The last failure of the search with taxonName, until it expires."""

    def __init__(self) -> None:
        # When it failed and why, as one value: they are set and cleared together.
        self._failure: tuple[float, str] | None = None

    def record(self, reason: str) -> None:
        self._failure = (_clock(), reason)

    def active(self) -> str | None:
        """Why the search with the name is being skipped, or None to try it."""
        if self._failure is None:
            return None
        failed_at, reason = self._failure
        age = _clock() - failed_at
        if age >= TAXON_NAME_FAILURE_TTL_S:
            self._failure = None
            return None
        return (
            f"QuickGO failed the search that asks for taxonName {age:.0f} s ago "
            f"({reason}), so the search without it was sent instead; the "
            f"search with it is tried again {TAXON_NAME_FAILURE_TTL_S - age:.0f} s from now"
        )

    def clear(self) -> None:
        self._failure = None


_TAXON_NAME_FAILURE = _FailureMemo()

# Per-module response cache. See plant_genomics_mcp.cache for env knobs.
_CACHE = cache.TTLCache()
_T = TypeVar("_T")


# Fields we surface from each annotation row. QuickGO returns ~18 fields per
# row; we drop verbose ones (`id`, `name`, `synonyms`, `targetSets`,
# `extensions`) and keep the GO-centric core.
_ANN_FIELDS = (
    "geneProductId",
    "symbol",
    "qualifier",
    "goId",
    "goName",
    "goAspect",
    "goEvidence",
    "evidenceCode",
    "reference",
    "assignedBy",
    "taxonId",
    "taxonName",
    "date",
    "withFrom",
)


def _search_shape(raw: object) -> dict[str, Any]:
    """An /annotation/search body stating ``numberOfHits`` with a ``results`` list.

    Both checked before the store: a count read afterwards was read from a
    stored body, so one without it failed the call for the whole TTL, and a
    missing ``results`` read as no annotations. Every live answer carries
    both, zero included (2026-09-28).
    """
    body = _http.expect_count("numberOfHits")(raw)
    results = body.get("results")
    if not isinstance(results, list):
        raise _http.UnreadableBody(f"results is not a list: {type(results).__name__}")
    # A row that is not an object was skipped while numberOfHits and the
    # cursor still counted it (#96). The rows are read here, rollup included,
    # so a field of the wrong type fails before the store; what is stored is
    # this reading, so each row is projected once per fetch.
    try:
        rows = _http.object_rows(results)
    except _http.UnreadableBody as e:
        raise _http.UnreadableBody(f"results: {e.args[0]}") from None
    annotations = [_normalize(r) for r in rows]
    return {
        "numberOfHits": body["numberOfHits"],
        "annotations": annotations,
        "by_aspect": _rollup_by_aspect(annotations),
    }


async def _get(
    client: httpx.AsyncClient,
    path: str,
    params: dict[str, Any] | None = None,
    *,
    shape: Callable[[object], _T],
    tries: int = MAX_RETRIES,
) -> _T:
    """GET a QuickGO endpoint with retry on 429/5xx."""
    return await _http.cached_get(
        client,
        _CACHE,
        f"{BASE_URL}{path}",
        service=f"QuickGO {path}",
        params=params,
        headers={"Accept": "application/json"},
        timeout=DEFAULT_TIMEOUT,
        max_retries=tries,
        shape=shape,
    )


def _normalize(row: dict[str, Any]) -> dict[str, Any]:
    """Project a QuickGO annotation row to the surfaced field set."""
    return {k: row.get(k) for k in _ANN_FIELDS}


def _rollup_by_aspect(annotations: list[dict[str, Any]]) -> dict[str, list[dict[str, str]]]:
    """Group annotations by GO aspect, deduping on goId.

    Each annotation row appears once per (goId, evidence_code, reference)
    triple — a single GO term can have multiple supporting annotations.
    The aspect rollup collapses these so an LLM client can see "the term
    set" at a glance without the evidence-level repetition.
    """
    seen: dict[str, set[str]] = {}
    grouped: dict[str, list[dict[str, str]]] = {}
    for ann in annotations:
        aspect = ann.get("goAspect")
        go_id = ann.get("goId")
        if not aspect or not go_id:
            continue
        bucket = seen.setdefault(aspect, set())
        if go_id in bucket:
            continue
        bucket.add(go_id)
        grouped.setdefault(aspect, []).append({"goId": go_id, "goName": ann.get("goName") or ""})
    return grouped


async def lookup_by_uniprot(
    client: httpx.AsyncClient,
    accession: str,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    include_with_from: bool = True,
) -> dict[str, Any]:
    """Fetch GO annotations for a UniProt accession.

    ``include_with_from=False`` nulls every ``withFrom`` (the partner or
    source cross-refs behind an IPI/ISS/IEA call), about two thirds of an
    IPI row, and the payload's ``with_from_included`` says it was left out.

    ``cursor`` is a ``next_cursor`` from the previous page (#123); it resumes
    at QuickGO's own 1-based ``page``. ``by_aspect`` rolls up THIS page.

    ``taxon_name_included`` is false when QuickGO failed the search that
    asks for ``taxonName`` and answered the one without it: every
    ``taxonName`` is then null because it could not be had, ``taxonId`` is
    still there, and ``taxon_name_missing_because`` quotes the failure. If
    the search without it fails too, that failure is raised. For
    ``TAXON_NAME_FAILURE_TTL_S`` after such a failure (not a 429) every call
    sends only the search without the name, and says so the same way.

    ``limit`` is clamped to [1, MAX_LIMIT]. Returns a dict with raw
    ``annotations[]`` plus a ``by_aspect`` rollup keyed on GO aspect
    (molecular_function / biological_process / cellular_component).
    """
    limit = max(1, min(limit, MAX_LIMIT))
    query = {"accession": accession, "limit": limit}
    position = _http.decode_cursor("locus_go_annotations", query, cursor, fields={"page": int})
    page: int = position.get("page", 1)
    if page < 1:  # QuickGO counts pages from 1; this server never issues 0
        raise InvalidArguments("locus_go_annotations: cursor is not one this server issued")

    params: dict[str, Any] = {
        "geneProductId": accession,
        "limit": limit,
        "includeFields": "goName,taxonName",
    }
    if page > 1:
        params["page"] = page
    without_name = {**params, "includeFields": "goName"}
    taxon_name_missing_because = _TAXON_NAME_FAILURE.active()
    if taxon_name_missing_because is not None:
        # The search with the name failed within TAXON_NAME_FAILURE_TTL_S:
        # skip its 16-20 s; a failure here is QuickGO down, and is raised.
        raw = await _get(client, "/annotation/search", params=without_name, shape=_search_shape)
    else:
        try:
            raw = await _get(
                client,
                "/annotation/search",
                params=params,
                shape=_search_shape,
                tries=_WITH_TAXON_NAME_TRIES,
            )
        except (UpstreamUnavailableError, RateLimitError) as with_name:
            # Only an answer to the search without the name shows the name was
            # the part that failed; if this fails too, QuickGO is down and its
            # error is the one raised. A 429 is caught as well: one try means it
            # was not retried above, and this search keeps its retries and waits
            # as QuickGO asks.
            raw = await _get(client, "/annotation/search", params=without_name, shape=_search_shape)
            taxon_name_missing_because = (
                f"QuickGO failed the search that asks for taxonName ({with_name}) "
                "and answered the same search without it"
            )
            if not isinstance(with_name, RateLimitError):
                _TAXON_NAME_FAILURE.record(str(with_name))
    # The cache hands out a copy (cache.TTLCache.get), so nulling withFrom
    # below leaves the stored page as read.
    annotations = raw["annotations"]
    if not include_with_from:
        for ann in annotations:
            ann["withFrom"] = None
    total = _http.stated_count(raw, "numberOfHits", service="QuickGO /annotation/search")
    return {
        "uniprot_accession": accession,
        "numberOfHits": total,
        # Issue #132: 51 upstream / 50 returned shipped with no flag.
        **_http.counted(total, annotations, offset=(page - 1) * limit),
        "next_cursor": _http.encode_cursor("locus_go_annotations", query, {"page": page + 1})
        if total > (page - 1) * limit + len(annotations)
        else None,
        "annotations": annotations,
        "by_aspect": raw["by_aspect"],
        # Issue #132: the rollup is a dedup of annotations[], not a cut of it;
        # say so in the payload, not only in the tool description.
        "by_aspect_deduped_on": "goId",
        # A null withFrom must not read as "no partner": say whether it was asked.
        "with_from_included": include_with_from,
        # Nor a null taxonName as "QuickGO names no taxon": say when it could not be had.
        "taxon_name_included": taxon_name_missing_because is None,
        "taxon_name_missing_because": taxon_name_missing_because,
        # Issue #121: uniform key; null because this backend states no release on
        # the answering response (headers probed live 2026-09-22).
        "upstream_version": None,
    }
