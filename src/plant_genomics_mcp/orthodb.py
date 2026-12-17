"""OrthoDB orthology client — locus → ortholog group + cross-species members.

OrthoDB (data.orthodb.org) clusters genes into hierarchical ortholog groups.
For a plant locus we search at the Viridiplantae level (NCBI taxid 33090) to
find the gene's ortholog group, fetch the group's metadata (name, evolutionary
rate), then list its member genes grouped by organism.

The API is free, needs no key, and takes native gene identifiers, so no UniProt
hop is required. A locus with no ortholog group returns ``found=False``.

Three-hop flow (each response cached independently), pinned to one release:
    /v12/search?query={locus}&level=33090   → group id
    /v12/group?id={gid}                       → group metadata
    /v12/orthologs?id={gid}                   → per-organism member clusters
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

import httpx

from plant_genomics_mcp import _http, cache, organisms, validators
from plant_genomics_mcp.errors import InvalidArguments

BASE_URL = "https://data.orthodb.org"
# Every request names the release it asks for, so the release that answered is
# known by construction (upstream_version). Probed live 2026-09-26: /v12/ answers
# exactly as /current/ does, /v11/ answers with different group ids, and an
# unknown release (/v99/) is refused rather than served (a 302 then; a 404 since,
# live 2026-12-17). Bump this
# when OrthoDB publishes a new release; until then results stay on v12.
ORTHODB_RELEASE = "v12"
DEFAULT_TIMEOUT = 30.0
MAX_RETRIES = 3

# OrthoDB serves about one request a second per client and refuses the excess
# with a 403 page naming "too high request rate" (#153). Live probe 2026-09-23,
# 16 searches per width: widths 1 and 2 both ran at 1.0/s with no refusal
# (width 2 only queued, doubling latency); width 4 had 11 of 16 refused and
# width 8 had 12 of 16. One in flight loses nothing and refuses nothing.
_LIMIT = _http.UpstreamLimit(1)
REFUSED_403_RE = re.compile(r"too high request rate")

# Viridiplantae — scope the ortholog search to green plants.
LEVEL = "33090"

# Cap member genes returned; a Viridiplantae group can span hundreds of species.
# ``organism_count`` reports the true cluster total even when members are capped.
MAX_MEMBERS = 100

# Groups the search is asked for. ``limit: 1`` took the first group for a
# symbol several genes share: ARF1 at 33090 is 14 groups, auxin response
# factor first and ADP-ribosylation factor second, while a locus id
# (AT1G59750, Os01g0100100) is one (live, 2026-12-03). Two would show the
# ambiguity; ten lets the refusal name the candidates.
SEARCH_PROBE_SIZE = 10

_CACHE = cache.TTLCache()


def _ok(data: type | None = None) -> Callable[[object], dict[str, Any]]:
    """An OrthoDB answer says ``status: "ok"``, and ``data`` of ``data`` when given.

    Every live answer does (search, group, orthologs; 2026-09-28), and a search
    that matches nothing is ``status: ok`` with ``data: null``. ``{}`` was read
    as that no-match (``found: false``) and as a group with no members.
    """

    def shape(value: object) -> dict[str, Any]:
        body = _http.expect_object(value)
        if body.get("status") != "ok" or (
            data is not None and not isinstance(body.get("data"), data)
        ):
            raise _http.UnreadableBody(f"not an ok answer with its data: {str(body)[:120]}")
        return body

    return shape


_ORTHOLOGS = _ok(list)


def _orthologs_shape(value: object) -> dict[str, Any]:
    """An /orthologs answer read to its members before the store: a cluster
    whose ``organism`` or a gene whose ``gene_id`` was not an object leaked a
    raw ``AttributeError`` from :func:`_members`, after the store (#96)."""
    body = _ORTHOLOGS(value)
    _members(body["data"], 0)
    return body


async def _get(
    client: httpx.AsyncClient,
    path: str,
    params: dict[str, Any],
    shape: Callable[[object], dict[str, Any]],
) -> dict[str, Any]:
    """GET an OrthoDB endpoint (own cache), returning the parsed dict."""
    return await _http.cached_get(
        client,
        _CACHE,
        f"{BASE_URL}{path}",
        service=f"OrthoDB {path}",
        params=params,
        headers={"Accept": "application/json"},
        timeout=DEFAULT_TIMEOUT,
        max_retries=MAX_RETRIES,
        retry_403_pattern=REFUSED_403_RE,
        limit=_LIMIT,
        shape=shape,
    )


def _project_group(data: dict[str, Any]) -> dict[str, Any]:
    """Project the ``/group`` metadata to the surfaced field set."""
    return {
        "id": data.get("id"),
        "public_id": data.get("public_id"),
        "name": data.get("name"),
        "evolutionary_rate": data.get("evolutionary_rate"),
        "level_name": data.get("level_name"),
        "tax_id": data.get("tax_id"),
    }


def _resolve_limit(limit: int | None) -> int:
    """Clamp a caller's ``limit`` into ``1..MAX_MEMBERS``.

    A non-positive limit is nonsense rather than a request for everything;
    returning zero rows beside a non-zero count reads as "no orthologs".
    """
    if limit is None:
        return MAX_MEMBERS
    return max(1, min(int(limit), MAX_MEMBERS))


def _organism_matches(name: str | None, scientific: str) -> bool:
    """OrthoDB names organisms by scientific name, sometimes with a strain or
    group suffix ('Oryza sativa Japonica Group'); match on the prefix,
    case-insensitively, at a word boundary so 'Oryza sativa' cannot take
    'Oryza sativa-like' species that merely share the stem."""
    if not isinstance(name, str):
        return False
    n, s = name.lower(), scientific.lower()
    return n == s or n.startswith(s + " ")


def _next(query: dict[str, Any], total: int, offset: int, rows: list[Any]) -> str | None:
    """The cursor for the rows after this page, or None when none remain."""
    end = offset + len(rows)
    return _http.encode_cursor("orthodb_orthologs", query, {"offset": end}) if total > end else None


def _members(clusters: list[Any], cap: int, offset: int = 0) -> tuple[list[dict[str, Any]], int]:
    """Flatten ortholog clusters to ``[{organism, gene_id, xref, description}]``.

    Returns the capped rows AND the TRUE total member count. The loop no longer
    returns early on reaching the cap: it kept counting nothing after that
    point, so ``member_count`` was the number of rows RETURNED rather than the
    number that exist. A caller seeing ``member_count: 100, truncated: true``
    could not tell whether 101 or 10,000 orthologs existed — the count agreed
    with the list instead of describing the data, which is the same class of
    lying count the 2026-07-25 semantic audit fixed three of.
    """
    out: list[dict[str, Any]] = []
    total = 0
    # :func:`_orthologs_shape` runs this before the store, so every member is
    # projected, in the page or not: an ``organism`` or ``gene_id`` that was
    # not an object leaked a raw AttributeError after the store (#96).
    for cluster in clusters:
        if not isinstance(cluster, dict):
            continue
        org = (cluster.get("organism") or {}).get("name")
        genes = cluster.get("genes") or []
        if not isinstance(genes, list):
            raise _http.UnreadableBody(f"genes is {type(genes).__name__}, not a list")
        for gene in genes:
            if not isinstance(gene, dict):
                continue
            total += 1
            gid = gene.get("gene_id") or {}
            member = {
                "organism": org,
                "gene_id": gid.get("id"),
                "xref": gid.get("param"),
                "description": gene.get("description"),
            }
            if total > offset and len(out) < cap:
                out.append(member)
    return out, total


def _refuse_shared_match(locus: str, search: dict[str, Any], ids: list[Any]) -> None:
    """Raise when the search for ``locus`` matched more than one ortholog group.

    ``count`` is the search's total (a string on the wire, "14"); ``bigdata``
    carries each listed group's name. The first group answered for a symbol
    several genes share, so a caller asking for ARF1 got whichever ranked first.
    """
    raw = search.get("count")
    stated = int(raw) if isinstance(raw, int | str) and str(raw).isdigit() else 0
    count = max(stated, len(ids))
    if count <= 1:
        return
    names = {
        b.get("id"): b.get("name")
        for b in search.get("bigdata") or []
        if isinstance(b, dict) and isinstance(b.get("name"), str)
    }
    listed = ", ".join(f"{i} ({names[i]})" if i in names else str(i) for i in ids)
    more = f" (first {len(ids)} listed)" if count > len(ids) else ""
    raise InvalidArguments(
        f"{locus!r} matches {count} OrthoDB ortholog groups at level {LEVEL} "
        f"(Viridiplantae){more}: {listed}. Pass the locus id of the gene you mean as `locus`."
    )


def _empty(locus: str, organism: str) -> dict[str, Any]:
    return {
        "locus": locus,
        "organism": organism,
        "found": False,
        "group": None,
        "organism_count": 0,
        "member_count": 0,
        **_http.counted(0, []),
        "next_cursor": None,
        "members": [],
        "upstream_version": ORTHODB_RELEASE,
    }


async def lookup_locus(
    client: httpx.AsyncClient,
    locus: str,
    organism: str | int = organisms.DEFAULT_ORGANISM,
    limit: int | None = None,
    target_organism: str | int | None = None,
    cursor: str | None = None,
) -> dict[str, Any]:
    """Resolve a locus to its OrthoDB ortholog group and cross-species members.

    ``cursor`` is a ``next_cursor`` from the previous page (#123): OrthoDB
    answers with the whole group, so pages are offsets into that one answer.

    ``organism`` is validated/echoed (the OrthoDB search keys on the gene id at
    the Viridiplantae level, not a species id). Returns ``found=False`` when the
    locus maps to no ortholog group, and raises ``InvalidArguments`` naming the
    candidate groups when it maps to several (a shared symbol such as ARF1).

    ``limit`` caps the returned members (default ``MAX_MEMBERS``);
    ``member_count`` reports the TRUE pre-cap total and ``truncated`` says
    whether the cap bit.

    ``target_organism`` keeps only the clusters of that organism, BEFORE the
    cap. OrthoDB lists members by organism name, so over a Viridiplantae group
    of ~2,000 members the cap of 100 ended inside 'Lupinus albus' and never
    reached Oryza or Triticum (issue #125). ``member_count`` then counts the
    filtered members and ``member_count_all_organisms`` the whole group;
    ``organism_count`` stays the group's true organism total.
    """
    canonical = organisms.resolve(organism).canonical
    target = organisms.resolve(target_organism) if target_organism else None
    locus = validators.assert_valid_locus(locus, backend="OrthoDB")
    cap = _resolve_limit(limit)
    query = {
        "locus": locus,
        "organism": canonical,
        "target": target.canonical if target else None,
        "limit": cap,
    }
    position = _http.decode_cursor("orthodb_orthologs", query, cursor, fields={"offset": int})
    offset: int = position.get("offset", 0)
    search = await _get(
        client,
        f"/{ORTHODB_RELEASE}/search",
        {"query": locus, "level": LEVEL, "limit": SEARCH_PROBE_SIZE},
        _ok(),
    )
    ids = search.get("data")
    if not isinstance(ids, list) or not ids:
        return _empty(locus, canonical)
    _refuse_shared_match(locus, search, ids)
    gid = ids[0]

    group = await _get(client, f"/{ORTHODB_RELEASE}/group", {"id": gid}, _ok(dict))
    ortho = await _get(client, f"/{ORTHODB_RELEASE}/orthologs", {"id": gid}, _orthologs_shape)
    clusters = ortho["data"]
    if target is None:
        members, member_total = _members(clusters, cap, offset)
        return {
            "locus": locus,
            "organism": canonical,
            "found": True,
            "group": _project_group(group.get("data") or {}),
            "organism_count": len(clusters),
            # TRUE pre-cap total, so a truncated answer still says how much exists.
            "member_count": member_total,
            **_http.counted(member_total, members, offset=offset),
            "next_cursor": _next(query, member_total, offset, members),
            "members": members,
            # Issue #121: the release every request of this answer named.
            "upstream_version": ORTHODB_RELEASE,
        }

    wanted = [
        c
        for c in clusters
        if isinstance(c, dict)
        and _organism_matches((c.get("organism") or {}).get("name"), target.scientific)
    ]
    members, member_total = _members(wanted, cap, offset)
    _, all_total = _members(clusters, 0)
    return {
        "locus": locus,
        "organism": canonical,
        "target_organism": target.canonical,
        "found": True,
        "group": _project_group(group.get("data") or {}),
        "organism_count": len(clusters),
        "member_count": member_total,
        "member_count_all_organisms": all_total,
        **_http.counted(member_total, members, offset=offset),
        "next_cursor": _next(query, member_total, offset, members),
        "members": members,
        "upstream_version": ORTHODB_RELEASE,
    }
