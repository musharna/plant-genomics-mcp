"""ATTED-II coexpression backend — async httpx wrapper around atted.jp.

ATTED-II is the Tohoku/Yamagata-hosted plant coexpression database.
Returns co-expressed gene neighbors with a coexpression score (higher =
stronger coexpression). Free, no API key.

We use API v5 (canonical docs https://atted.jp/static/help/API.shtml,
last updated 2024-01-25). The DB string (e.g. ``Ath-u.c4-0`` for
Arabidopsis, ``Osa-u.c1-0`` for rice) selects the per-organism release
and is resolved through ``organisms.atted_release_for`` — v1.1.0
BREAKING dropped the module-level ``ATTED_RELEASE`` constant. Within a
release, data is frozen — 24h cache TTL is conservative.

The main atted.jp site is JS-gated, but ``/api5/`` returns plain JSON.
Set a friendly User-Agent header.

Live response shape:
    {request: {...},
     result_set: [{entrez_gene_id: int,
                   type: "z",
                   results: [{gene: int, other_id: [locus_str], z: float}, ...],
                   other_id: locus_str}]}

``type`` names the key each row carries its score under, and it is not the
same in every release: ``z`` for Ath-u.c4-0, ``LSmr`` for Osa-, Zma-, Sly-,
Gma-, Vvi- and Mtr-u.c1-0 (live, 2026-09-25). Reading ``z`` alone returned a
null score for every organism but Arabidopsis, so the score is read under
the key the result set declares.

We assume a single query gene per call and project ``result_set[0].results``
into a flat list of neighbors.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

import httpx

from plant_genomics_mcp import __version__, _http, cache, organisms, validators
from plant_genomics_mcp.errors import (
    NotFoundError,
    PlantGenomicsError,
)

BASE_URL = "https://atted.jp"
API_PATH = "/api5/"
DEFAULT_TIMEOUT = 30.0
MAX_RETRIES = 3
CACHE_TTL_SECONDS = 86400.0  # 24h — ATTED-II releases are versioned + frozen.

DEFAULT_TOP_N = 25
MAX_TOP_N = 300

_CACHE = cache.TTLCache(default_ttl=CACHE_TTL_SECONDS)
_T = TypeVar("_T")


def _user_agent() -> str:
    return f"plant-genomics-mcp/{__version__}"


async def _get(
    client: httpx.AsyncClient,
    path: str,
    params: dict[str, Any] | None = None,
    *,
    shape: Callable[[object], _T],
) -> _T:
    return await _http.cached_get(
        client,
        _CACHE,
        f"{BASE_URL}{path}",
        service=f"ATTED-II {path}",
        params=params,
        headers={"Accept": "application/json", "User-Agent": _user_agent()},
        timeout=DEFAULT_TIMEOUT,
        max_retries=MAX_RETRIES,
        shape=shape,
    )


def _normalize(row: dict[str, Any], score_type: str = "z") -> dict[str, Any]:
    """Project one ATTED-II result row → flat neighbor dict.

    Input row shape: ``{"gene": <entrez_int>, "other_id": [locus_str], <score_type>: float}``
    The ``other_id`` field is a list; we take the first entry as the
    canonical locus and tolerate missing/empty cases. ``score`` is the value
    under ``score_type``, the key its result set declares; ``z_score`` keeps
    its old meaning and is null unless the release scores by ``z``.
    """
    if score_type not in row:
        raise PlantGenomicsError(
            f"ATTED-II row for gene {row.get('gene')!r} has no {score_type!r} score, "
            f"the key its result set declares (row keys: {sorted(row)})"
        )
    other_id = row.get("other_id") or []
    locus = other_id[0] if isinstance(other_id, list) and other_id else None
    # Issue #137: ATTED-II spells AGIs 'At2g44830'; every other tool and TAIR
    # itself use 'AT2G44830'. Only AGIs are recased — a rice RAP id
    # ('Os08g0520550') is mixed-case by convention and comes back as sent.
    if isinstance(locus, str) and validators.AGI_RE.match(locus):
        locus = locus.upper()
    return {
        "locus": locus,
        "entrez_gene_id": row.get("gene"),
        "score": row[score_type],
        "z_score": row.get("z"),
    }


def _answer_shape(value: object) -> dict[str, Any]:
    """An ATTED-II answer carries its ``result_set``, or says why not in ``error``.

    A gene outside the release answers 200 ``{"error": "... is not included in
    the database.", "status_code": 404}`` (live, 2026-09-28). ``{}`` says
    neither, and was read as "not in the release".
    """
    body = _http.expect_object(value)
    result_set = body.get("result_set")
    if not isinstance(result_set, list) and not isinstance(body.get("error"), str):
        raise _http.UnreadableBody(f"neither a result_set nor an error in {str(body)[:120]}")
    # A result_set or results of another type read as "not in the release",
    # and a row that was not an object was dropped from the ranking (#96).
    if result_set is not None and not isinstance(result_set, list):
        raise _http.UnreadableBody(f"result_set is {type(result_set).__name__}, not a list")
    if not result_set:
        return body
    first = result_set[0]
    if not isinstance(first, dict):
        raise _http.UnreadableBody(f"result_set[0] is {type(first).__name__}, not an object")
    results = first.get("results")
    if results is None:
        return body
    try:
        rows = _http.object_rows(results)
    except _http.UnreadableBody as e:
        raise _http.UnreadableBody(f"result_set[0].results: {e.args[0]}") from None
    if not rows:
        return body
    # Everything lookup_coexpression reads is checked here, before the store
    # (#297 review): a missing score key used to fail after caching, as the
    # base error, for the whole TTL.
    score_type = first.get("type")
    if not isinstance(score_type, str) or not score_type:
        raise _http.UnreadableBody(f"result_set[0] declares no score type (type={score_type!r})")
    for i, row in enumerate(rows):
        if score_type not in row:
            raise _http.UnreadableBody(
                f"result_set[0].results: row {i} has no {score_type!r} score "
                f"(row keys: {sorted(row)})"
            )
    return body


async def lookup_coexpression(
    client: httpx.AsyncClient,
    locus: str,
    *,
    organism: str | int,
    top_n: int = DEFAULT_TOP_N,
) -> dict[str, Any]:
    """Fetch ATTED-II co-expression neighbors for a plant locus.

    v1.1.0 BREAKING: ``organism`` is keyword-only and required. The
    ATTED-II release identifier (e.g. ``Ath-u.c4-0`` for Arabidopsis,
    ``Osa-u.c1-0`` for rice) is resolved via
    ``organisms.atted_release_for(organism)``; organisms not covered by
    ATTED-II (wheat, sorghum, barley, poplar, brachypodium as of the
    2026-05-24 probe) raise :class:`OrganismNotSupported` before any
    HTTP fires.
    """
    release = organisms.atted_release_for(organism)
    locus = validators.assert_valid_locus(locus, backend="ATTED-II")
    top_n = max(1, min(top_n, MAX_TOP_N))
    raw = await _get(
        client,
        API_PATH,
        params={"gene": locus, "topN": top_n, "db": release},
        shape=_answer_shape,
    )
    # Issue #140: an empty answer here is NOT "a gene with zero neighbours" —
    # a top-N ranking of every gene in the release is never empty for a gene
    # that is in it. ATTED-II says so itself for AT1G34170 (live, 2026-09-22):
    # "The entrez gene ID "840316" is not included in the database."
    not_in_release = (
        f"ATTED-II: {locus} is not in the {release} co-expression release "
        "(no neighbour ranking exists for it there)"
    )
    result_set = raw.get("result_set") or []
    if not isinstance(result_set, list) or not result_set:
        raise NotFoundError(not_in_release)
    first = result_set[0]
    if not isinstance(first, dict):
        raise PlantGenomicsError(
            f"ATTED-II {API_PATH}: result_set[0] not a dict ({type(first).__name__})"
        )
    rows = first.get("results") or []
    if not isinstance(rows, list) or not rows:
        raise NotFoundError(not_in_release)
    score_type = first.get("type")
    if not isinstance(score_type, str) or not score_type:
        raise PlantGenomicsError(
            f"ATTED-II {API_PATH}: result_set[0] declares no score type "
            f"(type={score_type!r}) for {locus} in {release}"
        )
    neighbors = [_normalize(r, score_type) for r in rows]  # all objects: _answer_shape
    return {
        "locus": locus,
        "atted_release": release,
        "score_type": score_type,
        # A top-N ranking over the whole release: ATTED states no total.
        **_http.counted(None, neighbors),
        "neighbors": neighbors,
        # Issue #121: db= is pinned in the request, so this is the release that
        # answered by construction; kept under atted_release too for callers.
        "upstream_version": release,
    }
