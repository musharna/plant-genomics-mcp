"""BAR (Bio-Analytic Resource for Plant Biology) backend — async httpx wrapper around bar.utoronto.ca/api.

BAR is the U Toronto plant bioinformatics hub: ThaleMine InterMine front-end
for Arabidopsis annotation, eFP browser microarray data, AIV curated PPIs,
and a rice PPI lane. Global Core Biodata Resource (2023); NSERC + Genome
Canada (OGI-162) funded. Keyless — no auth, no API key, no rate-limit
headers observed in probing.

Probe writeup: ``docs/superpowers/audits/2026-05-23-bar-api-probe.md``.

Endpoints this module wraps:

  GET /thalemine/gene_information/{locus} → positional JSON array:
    [agi, full_name, tair_locus_id, brief_description, symbol, synonyms,
     computational_description, curator_summary, tair_short_description]
  GET /gaia/aliases/{locus} → {species, locus, geneid, aliases:[...]}
  GET /microarray_gene_expression/world_efp/arabidopsis/{locus} → eFP world map
  GET /interactions/get_paper_by_agi/{locus} → curated Arabidopsis GRN papers
  GET /interactions/rice/{locus} → rice PPI rows

ThaleMine carries only Arabidopsis (taxon 3702); yeast/human present for
ortholog cross-reference but not plant data. Rice support is limited to
the /interactions/rice/ lane.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from typing import Any, TypeVar

import httpx

from plant_genomics_mcp import __version__, _http, cache, organisms, validators
from plant_genomics_mcp.errors import (
    NotFoundError,
    OrganismNotSupported,
    UpstreamUnavailableError,
)

BASE_URL = "https://bar.utoronto.ca/api"
DEFAULT_TIMEOUT = 30.0
MAX_RETRIES = 3
CACHE_TTL_SECONDS = 3600.0  # 1h — BAR doesn't version-stamp releases

# Locus validation uses the shared validators.assert_valid_locus (\Z-anchored)
# so every path-interpolating backend rejects the same inputs — including a
# trailing newline, which the old local `$`-anchored regex let through (audit P2).
# BAR's accepted forms (AGI "AT1G01010", MSU rice "LOC_Os01g01080", synonyms)
# all match the shared [A-Za-z0-9._-] class.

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
    """GET JSON from BAR with retry + cache. Raises typed errors on failure."""
    return await _http.cached_get(
        client,
        _CACHE,
        f"{BASE_URL}{path}",
        service=f"BAR {path}",
        params=params,
        headers={"Accept": "application/json", "User-Agent": _user_agent()},
        timeout=DEFAULT_TIMEOUT,
        max_retries=MAX_RETRIES,
        shape=shape,
        not_found_400_pattern=_NO_RECORD_400_RE,
        # /gaia answers a miss 404 in the same envelope; a missing route is 404
        # with an HTML page (live, 2026-09-29), an outage.
        not_found_404_pattern=_NO_RECORD_400_RE,
    )


# BAR states its outcome in a body envelope, and the HTTP status that carries
# a failure varies by endpoint, and has changed. Live 2026-09-28:
#   /thalemine/gene_information/AT1G99999      → 200 {"wasSuccessful":true,"results":[]}
#   /thalemine/gene_information/LOC_Os01g01080 → 400 {"wasSuccessful":false,"error":"Invalid gene id"}
#   /gaia/aliases/AT1G99999                    → 404 {"wasSuccessful":false,"error":"Nothing found"} (200 on 2026-05-23)
#   /microarray_gene_expression/world_efp/arabidopsis/AT1G99999 → 200 {..false,"error":"There are no data found for the given gene"}
#   /interactions/get_paper_by_agi/AT1G99999   → 400 {"wasSuccessful": false, "error": "Invalid AGI"}
#   /interactions/rice/LOC_Os01g99999          → 400 {..false,"error":"There are no data found for the given gene"}
# The same statement on a 200 was a NotFoundError and on a 400 a plain
# PlantGenomicsError, so "no such gene" read as a broken request. A failure
# is a miss by what it says, at any status: the envelope alone also carries
# failures that are not "no such gene" (#199 review).
_MISSES = (
    "Invalid AGI",
    "Invalid gene id",
    "Invalid species or gene ID",
    "There are no data found for the given gene",
    "Nothing found",
)
_NO_RECORD_400_RE = re.compile(
    r'\A\s*\{\s*"wasSuccessful"\s*:\s*false\s*,\s*"error"\s*:\s*"(?:'
    + "|".join(re.escape(m) for m in _MISSES)
    + r')"\s*\}\s*\Z'
)

# Positional indices into thalemine's results[0] row. Order is fixed by the
# InterMine `views` list (column ordering survives schema versions). Live
# shape (probed 2026-05-23 against AT1G01010):
#   [0] "AT1G01010"                                          → agi (Gene.primaryIdentifier)
#   [1] "NAC domain containing protein 1"                    → full_name (Gene.name)
#   [2] "locus:2200935"                                      → tair_locus_id (Gene.secondaryIdentifier)
#   [3] "NAC domain containing protein 1"                    → brief_description (Gene.briefDescription)
#   [4] "NAC001"                                              → symbol (Gene.symbol)
#   [5] "ANAC001, NAC001, NTL10"                             → synonyms (Gene.tairAliases, CSV)
#   [6] "NAC domain containing protein 1;(source:Araport11)" → computational_description (Gene.tairComputationalDescription)
#   [7] "Member of the NAC domain containing family..."      → curator_summary (Gene.tairCuratorSummary)
#   [8] "NAC domain containing protein 1"                    → tair_short_description (Gene.tairShortDescription)
_GI_AGI = 0
_GI_FULL_NAME = 1
_GI_TAIR_LOCUS_ID = 2
_GI_BRIEF = 3
_GI_SYMBOL = 4
_GI_SYNONYMS = 5
_GI_COMPUTATIONAL = 6
_GI_CURATOR = 7
_GI_TAIR_SHORT = 8


def _envelope(payload: str, kind: type) -> Callable[[object], dict[str, Any]]:
    """A BAR answer states ``wasSuccessful``: on success its ``payload`` of
    ``kind``, on failure an ``error`` string (live, every endpoint here,
    2026-09-28). ``{}`` states neither, and was read as a failure whose error
    was None: "not found". A failure is an answer only when its error is one
    of BAR's misses; any other was read as "not found" and stored for the
    TTL, so it is asked for again and never stored."""

    def shape(value: object) -> dict[str, Any]:
        env = _http.expect_object(value)
        ok = env.get("wasSuccessful")
        if (ok is True and isinstance(env.get(payload), kind)) or (
            ok is False and env.get("error") in _MISSES
        ):
            return env
        raise _http.UnreadableBody(
            f"no wasSuccessful with {payload!r} or a miss 'error' in {str(env)[:120]}"
        )

    return shape


def _aliases(entries: list[Any], locus: str) -> tuple[Any, list[Any]]:
    """The NCBI gene id and aliases a /gaia ``data`` list gives for ``locus``.

    /gaia/aliases/ can return multiple entries per locus (case-variant rows,
    e.g. At1g01010 + AT1G01010 — only the uppercase one carries the geneid).
    Prefer the exact-uppercase match, then any entry with a non-null geneid,
    then the first entry.
    """
    _http.object_rows(entries)
    chosen = next(
        (e for e in entries if e.get("geneid") and (e.get("locus") or "").upper() == locus.upper()),
        None,
    )
    if chosen is None:
        chosen = next((e for e in entries if e.get("geneid")), None)
    if chosen is None and entries:
        chosen = entries[0]
    if chosen is None:
        return None, []
    aliases = chosen.get("aliases") or []
    if not isinstance(aliases, list):
        raise _http.UnreadableBody(f"aliases is {type(aliases).__name__}, not a list")
    return chosen.get("geneid"), list(aliases)


def _gaia_shape(locus: str) -> Callable[[object], dict[str, Any]]:
    """A /gaia envelope read to its aliases before the store. An entry that was
    not an object leaked a raw ``AttributeError`` and failed gene_summary, which
    promises a /gaia failure does not; refused here, it is that failure (#96).
    The reading is stored as ``ncbi_gene_id`` / ``aliases`` beside the envelope,
    so the entries are read once per fetch."""
    envelope = _envelope("data", list)

    def shape(value: object) -> dict[str, Any]:
        env = envelope(value)
        if env.get("wasSuccessful"):
            ncbi_gene_id, aliases = _aliases(env["data"], locus)
            return {**env, "ncbi_gene_id": ncbi_gene_id, "aliases": aliases}
        return env

    return shape


async def _gather_envelopes(
    client: httpx.AsyncClient,
    locus: str,
) -> tuple[dict[str, Any] | BaseException, dict[str, Any] | BaseException]:
    """Fetch thalemine + gaia envelopes concurrently, never raising.

    Wraps ``asyncio.gather(..., return_exceptions=True)`` so callers get an
    explicitly-typed 2-tuple; inlining the gather makes mypy unable to
    determine the unpacked element types ([has-type]).
    """
    return await asyncio.gather(
        _get(client, f"/thalemine/gene_information/{locus}", shape=_envelope("results", list)),
        _get(client, f"/gaia/aliases/{locus}", shape=_gaia_shape(locus)),
        return_exceptions=True,
    )


async def gene_summary(
    client: httpx.AsyncClient,
    locus: str,
) -> dict[str, Any]:
    """Fetch Arabidopsis gene summary from BAR/ThaleMine + /gaia/aliases/.

    Two BAR endpoints fetched in parallel:
      - ``/thalemine/gene_information/{locus}`` → InterMine envelope with
        ``results: [[positional]]`` carrying TAIR curator summary + Araport11
        computational description.
      - ``/gaia/aliases/{locus}`` → ``{data: [{species, locus, geneid,
        aliases:[...]}]}`` carrying NCBI Gene ID + cross-DB synonyms
        (RefSeq, UniProt, locus-model IDs).

    Arabidopsis only — BAR's ThaleMine instance carries taxon 3702 plus
    yeast/human for ortholog cross-reference. Non-Arabidopsis loci raise
    NotFoundError because thalemine 400s and gaia returns empty.

    Aliases are best-effort: a /gaia failure does not fail the call, since
    the canonical TAIR fields come from thalemine. Returns ``ncbi_gene_id:
    None`` and ``aliases: []`` in that case.
    """
    locus = validators.assert_valid_locus(locus, backend="BAR")
    gi_env, aliases_env = await _gather_envelopes(client, locus)
    if isinstance(gi_env, BaseException):
        raise gi_env
    if not gi_env.get("wasSuccessful"):
        err = gi_env.get("error")
        raise NotFoundError(f"BAR /thalemine/gene_information/{locus}: {err}")
    results = gi_env.get("results") or []
    if not results:
        raise NotFoundError(
            f"BAR /thalemine/gene_information/{locus}: no record (wasSuccessful but empty results)"
        )
    row = results[0]
    if not isinstance(row, list) or len(row) <= _GI_TAIR_SHORT:
        raise UpstreamUnavailableError(
            f"BAR /thalemine/gene_information/{locus}: malformed row "
            f"({type(row).__name__} of len {len(row) if hasattr(row, '__len__') else '?'})"
        )

    ncbi_gene_id: str | None = None
    aliases_list: list[str] = []
    if not isinstance(aliases_env, BaseException) and aliases_env.get("wasSuccessful"):
        # _gaia_shape read these before the store.
        ncbi_gene_id = aliases_env["ncbi_gene_id"]
        aliases_list = aliases_env["aliases"]

    return {
        "locus": locus,
        "agi": row[_GI_AGI],
        "symbol": row[_GI_SYMBOL],
        "full_name": row[_GI_FULL_NAME],
        "tair_locus_id": row[_GI_TAIR_LOCUS_ID],
        "synonyms": [s.strip() for s in row[_GI_SYNONYMS].split(",")] if row[_GI_SYNONYMS] else [],
        "computational_description": row[_GI_COMPUTATIONAL],
        "curator_summary": row[_GI_CURATOR],
        "brief_description": row[_GI_BRIEF],
        "tair_short_description": row[_GI_TAIR_SHORT],
        "ncbi_gene_id": ncbi_gene_id,
        "aliases": aliases_list,
        "species": "arabidopsis_thaliana",
        "source_url": f"https://bar.utoronto.ca/api/thalemine/gene_information/{locus}",
    }


# BAR encodes ecotype provenance inline in the `id` field with literal "<br>"
# separators (the same string is rendered into the eFP browser HTML). We strip
# the first <br>-suffixed chunk so clients get a clean ecotype name without
# having to parse HTML, but keep the structured `position` lat/lng for callers
# that want the geographic dimension. Trade-off: this drops the climate
# fragment (temp, precipitation); use the source URL to recover full provenance.
def _strip_html_break(text: str) -> str:
    return text.split("<br>", 1)[0].strip() if "<br>" in text else text.strip()


def _ecotype(code: str, entry: object) -> dict[str, Any]:
    """One world-eFP ecotype, with the mean of its replicate ``values``."""
    if not isinstance(entry, dict):
        raise _http.UnreadableBody(f"ecotype {code!r} is {type(entry).__name__}, not an object")
    values = entry.get("values") or {}
    mean = sum(values.values()) / len(values) if values else None
    return {
        "code": entry.get("code", code),
        "name": _strip_html_break(entry.get("id") or ""),
        "samples": list(entry.get("samples") or []),
        "ctrl_samples": list(entry.get("ctrlSamples") or []),
        "values": dict(values),
        "mean": mean,
        "position": entry.get("position"),
        "source": entry.get("source"),
    }


_EFP_ENVELOPE = _envelope("data", dict)


def _efp_shape(value: object) -> dict[str, Any]:
    """A world-eFP envelope read to its ecotypes before the store: ``values``
    that were not an object of numbers leaked a raw ``AttributeError`` or
    ``TypeError`` after it, and an ecotype that was not an object was skipped
    from ``ecotype_count`` (#96)."""
    env = _EFP_ENVELOPE(value)
    if env.get("wasSuccessful"):
        for code, entry in env["data"].items():
            _ecotype(code, entry)
    return env


async def efp_expression(
    client: httpx.AsyncClient,
    locus: str,
) -> dict[str, Any]:
    """Fetch BAR/eFP world-map natural-variation expression for an Arabidopsis locus.

    Wraps ``/microarray_gene_expression/world_efp/arabidopsis/{locus}`` —
    the world-eFP view returns expression across ~36 ecotypes (Bay-0, Col-0,
    Cvi-1, Ler-2, ...) with per-replicate values and collection lat/lng. Each
    ecotype carries the same probeset (one microarray probe per gene).

    Arabidopsis only — the endpoint hard-codes the ``arabidopsis`` species
    path component. Unknown valid AGI loci 200 with wasSuccessful=false
    ("There are no data found..."); invalid loci 200 with "Invalid gene id".
    Both surface as NotFoundError.

    Per-ecotype mean is computed from ``values`` to save the caller a pass;
    everything else passes through unmodified except ``id``, which we
    HTML-strip down to the leading ecotype label.
    """
    locus = validators.assert_valid_locus(locus, backend="BAR")
    path = f"/microarray_gene_expression/world_efp/arabidopsis/{locus}"
    env = await _get(client, path, shape=_efp_shape)
    if not env.get("wasSuccessful"):
        err = env.get("error")
        # Map upstream "There are no data found..." through to NotFoundError so
        # callers get a typed miss rather than a generic upstream error.
        raise NotFoundError(f"BAR {path}: {err}")
    data = env.get("data") or {}
    if not isinstance(data, dict) or not data:
        raise NotFoundError(f"BAR {path}: wasSuccessful but empty data")

    # Every entry an object, every ecotype readable: _efp_shape, before the store.
    ecotypes = [_ecotype(code, entry) for code, entry in data.items()]
    probeset = next(
        (e.get("probeset") for e in data.values() if e.get("probeset") is not None), None
    )

    return {
        "locus": locus,
        "probeset": probeset,
        "ecotype_count": len(ecotypes),
        "ecotypes": ecotypes,
        "species": "arabidopsis_thaliana",
        "source_url": f"https://bar.utoronto.ca/api{path}",
    }


# BAR AIV (Arabidopsis Interactions Viewer) covers two organism lanes with
# completely different response shapes, so the unified function uses a `kind`
# discriminator on the envelope:
#   - arabidopsis  /interactions/get_paper_by_agi/{locus}  →  kind="grn_papers"
#     curated GRN paper refs (pmid, title, image, comments, tags)
#   - rice         /interactions/rice/{locus}              →  kind="ppi_predictions"
#     predicted PPIs (protein_2 = partner, pcc = co-expression Pearson r)
# Both fail at HTTP 400 with the wasSuccessful=false envelope for unknown /
# wrong-format loci, which _get reads as NotFoundError. Rice strictly requires
# the MSU LOC_Os* format; RAP-DB (Os01g0100100) is rejected upstream with
# "Invalid species or gene ID".
_AIV_SUPPORTED_ORGANISMS = ("arabidopsis_thaliana", "oryza_sativa")


def _aiv_arabidopsis_envelope(locus: str, data: list[Any]) -> dict[str, Any]:
    papers: list[dict[str, Any]] = []
    for entry in data:
        if not isinstance(entry, dict):
            continue
        tags_raw = entry.get("tags") or ""
        tags = [t for t in tags_raw.split("|") if t] if isinstance(tags_raw, str) else []
        papers.append(
            {
                "source_id": entry.get("source_id"),
                "pmid": entry.get("source_name"),
                "title": entry.get("grn_title"),
                "image_url": entry.get("image_url"),
                "comments": entry.get("comments"),
                "cyjs_layout": entry.get("cyjs_layout"),
                "tags": tags,
            }
        )
    return {
        "locus": locus,
        "organism": "arabidopsis_thaliana",
        "kind": "grn_papers",
        "count": len(papers),
        "papers": papers,
        "source_url": f"https://bar.utoronto.ca/api/interactions/get_paper_by_agi/{locus}",
    }


def _aiv_rice_envelope(locus: str, data: list[Any]) -> dict[str, Any]:
    partners: list[dict[str, Any]] = []
    for entry in data:
        if not isinstance(entry, dict):
            continue
        p1 = entry.get("protein_1")
        p2 = entry.get("protein_2")
        # protein_1 is the queried locus in observed responses; partner_locus
        # is the non-queried side. If protein_1 != input (defensive), fall back
        # to protein_1 as the partner.
        partner = p2 if p1 == locus else p1
        partners.append(
            {
                "partner_locus": partner,
                "protein_1": p1,
                "protein_2": p2,
                "pcc": entry.get("pcc"),
                "total_hits": entry.get("total_hits"),
                "num_species": entry.get("Num_species"),
                "quality": entry.get("Quality"),
            }
        )
    return {
        "locus": locus,
        "organism": "oryza_sativa",
        "kind": "ppi_predictions",
        "count": len(partners),
        "partners": partners,
        "source_url": f"https://bar.utoronto.ca/api/interactions/rice/{locus}",
    }


async def aiv_interactions(
    client: httpx.AsyncClient,
    locus: str,
    organism: str | int = "arabidopsis_thaliana",
) -> dict[str, Any]:
    """Fetch BAR AIV interactions for an Arabidopsis or rice locus.

    Dispatches to one of two BAR endpoints by canonical organism slug:

      arabidopsis_thaliana → ``/interactions/get_paper_by_agi/{locus}``
                             curated GRN paper refs (kind="grn_papers")
      oryza_sativa         → ``/interactions/rice/{locus}``
                             predicted PPI partners with PCC (kind="ppi_predictions")

    Other plant organisms in the registry have no AIV lane and raise
    OrganismNotSupported. Unknown organism strings raise OrganismNotFound.

    BAR AIV answers unknown loci and wrong-format inputs with HTTP 400 and
    its wasSuccessful=false envelope; those raise NotFoundError from ``_get``
    with the upstream "Invalid AGI" / "no data" / "Invalid species or gene ID"
    message preserved in the exception text.

    Rice requires the MSU ``LOC_Os*`` format; RAP-DB (``Os*g*``) is rejected
    upstream — match locus format to organism before calling.
    """
    locus = validators.assert_valid_locus(locus, backend="BAR")
    record = organisms.resolve(organism)
    canonical = record.canonical
    if canonical == "arabidopsis_thaliana":
        path = f"/interactions/get_paper_by_agi/{locus}"
        builder = _aiv_arabidopsis_envelope
    elif canonical == "oryza_sativa":
        path = f"/interactions/rice/{locus}"
        builder = _aiv_rice_envelope
    else:
        raise OrganismNotSupported(
            backend="bar_aiv",
            organism=canonical,
            supported=list(_AIV_SUPPORTED_ORGANISMS),
        )
    env = await _get(client, path, shape=_envelope("data", list))
    if not env["wasSuccessful"]:
        raise NotFoundError(f"BAR {path}: {env['error']}")
    return builder(locus, env["data"])
