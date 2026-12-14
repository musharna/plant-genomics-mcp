"""InterPro domain client — locus → UniProt → domain / family architecture.

InterPro (www.ebi.ac.uk/interpro) integrates protein signatures from member
databases (Pfam, CDD, PANTHER, CATH-Gene3D, …) into a per-protein domain
architecture. Its REST API is free and needs no key. Plant loci aren't indexed
directly, so we resolve the locus to a UniProt accession via
``plant_genomics_mcp.uniprot.lookup_locus`` (the same seam quickgo/alphafold
use), then fetch the protein's entries.

Pfam is not a separate backend — it appears as ``source_database == "pfam"``
among the returned rows. A protein that exists but has no annotated domains
returns ``found=True`` with an empty ``domains`` list (distinct from a locus
that resolves to no UniProt entry, which propagates ``NotFoundError``).

Endpoint: https://www.ebi.ac.uk/interpro/api/entry/all/protein/uniprot/{acc}/
(paginated: ``{count, next, previous, results[]}``).
"""

from __future__ import annotations

from collections import Counter
from typing import Any

import httpx

from plant_genomics_mcp import _http, cache, organisms, uniprot, validators

BASE_URL = "https://www.ebi.ac.uk"
DEFAULT_TIMEOUT = 30.0
MAX_RETRIES = 3

# Follow at most this many pages of results — a guard against a pathological
# protein with hundreds of signatures fanning out into unbounded requests. The
# true total is always reported via ``domain_count`` even when paging is capped.
MAX_PAGES = 5

_CACHE = cache.TTLCache()

# An absent protein is a 204 (``_page``), never a 404, so no miss pattern is
# passed: a 404 such as ``{"Error":1040}``, MySQL "too many connections" (live
# 2026-09-28), is retried and raised as the outage it is.


def _page(resp: httpx.Response) -> object:
    """One InterPro response as a page.

    Audit 2026-09-22 M4: InterPro answers a protein with no entries with HTTP
    204 and an empty body (live, e.g. A0A0A0A0A0), not 200 ``{"count": 0}``.
    That is a page of zero rows, read as one here instead of failing as an
    HTTP error or a JSON parse of nothing.
    """
    if resp.status_code == 204:
        return {"count": 0, "next": None, "previous": None, "results": []}
    return _http.json_body(resp, "InterPro entry/protein")


async def _get(client: httpx.AsyncClient, url: str) -> dict[str, Any]:
    """GET one InterPro page (cached by full URL), returning the parsed dict."""
    return await _http.cached_get(
        client,
        _CACHE,
        url,
        service="InterPro entry/protein",
        headers={"Accept": "application/json"},
        timeout=DEFAULT_TIMEOUT,
        max_retries=MAX_RETRIES,
        no_content_ok=True,
        parse=_stamped,
        shape=_page_shape,
    )


_PAGE_ROWS = _http.expect_page("count", "results")
_NEXT_PREFIX = f"{BASE_URL}/interpro/api/"


def _on_api(link: str) -> bool:
    """Whether ``link`` is on InterPro's API as httpx will request it.

    httpx collapses ``..`` segments, so a raw prefix check passed
    ``…/interpro/api/../../x``, which was asked for at ``/x`` (#96).
    """
    try:
        return str(httpx.URL(link)).startswith(_NEXT_PREFIX)
    except httpx.InvalidURL:
        return False


def _page_shape(value: object) -> dict[str, Any]:
    """A page whose ``next`` link, if any, stays on InterPro's own API.

    ``lookup_by_uniprot`` fetches ``next`` as given, so a link to another host
    or scheme would send the following request there and merge its rows.
    """
    page = _PAGE_ROWS(value)
    nxt = page.get("next")
    if nxt is not None and not (isinstance(nxt, str) and _on_api(nxt)):
        raise _http.UnreadableBody(f"next link {str(nxt)[:80]!r} is not on {_NEXT_PREFIX}")
    # Rows read as lookup_by_uniprot reads them, before the store: a
    # ``proteins`` or ``metadata`` of the wrong type leaked a raw
    # AttributeError from _project, and a non-string type a TypeError from
    # the per-type count, after the store (#96).
    for row in page["results"]:
        kind = _project(row)["type"]
        if kind is not None and not isinstance(kind, str):
            raise _http.UnreadableBody(f"metadata.type {kind!r} is not a string")
    return page


def _stamped(resp: httpx.Response) -> object:
    """The parsed body, carrying the release the ANSWERING response reported.

    Stashed inside the cached value: cached separately it would be dropped on
    every cache hit, so a warm result would silently claim no version while a
    cold one reported 109.0 — the same answer described two different ways
    depending on timing. InterPro's own payload has no key in this namespace,
    and _project() selects fields explicitly, so it cannot leak into output.
    """
    body = _page(resp)
    if isinstance(body, dict):
        body["_upstream_version"] = _http.upstream_version(resp)
    return body


def _locations(result: dict[str, Any]) -> list[dict[str, int]]:
    """Flatten a result's protein-location fragments to ``[{start, end}]``."""
    out: list[dict[str, int]] = []
    for prot in result.get("proteins") or []:
        for loc in prot.get("entry_protein_locations") or []:
            for frag in loc.get("fragments") or []:
                start, end = frag.get("start"), frag.get("end")
                if start is not None and end is not None:
                    out.append({"start": start, "end": end})
    return out


def _project(result: dict[str, Any]) -> dict[str, Any]:
    """Project one InterPro result row to the surfaced field set."""
    md = result.get("metadata") or {}
    return {
        "accession": md.get("accession"),
        "name": md.get("name"),
        "type": md.get("type"),
        "source_database": md.get("source_database"),
        "interpro": md.get("integrated"),
        "go_terms": md.get("go_terms"),
        "locations": _locations(result),
    }


async def lookup_by_uniprot(client: httpx.AsyncClient, accession: str) -> dict[str, Any]:
    """Fetch InterPro domain / family entries for a UniProt accession.

    Follows pagination up to ``MAX_PAGES``; ``domain_count`` reports the true
    total (from the API's ``count``) even if the row list is page-capped.
    Returns ``found=True`` with an empty list for a protein that has no
    annotated domains. Reusable by synthesis tools with a resolved accession.
    """
    url: str | None = f"{BASE_URL}/interpro/api/entry/all/protein/uniprot/{accession}/"
    domains: list[dict[str, Any]] = []
    total = 0
    pages = 0
    version: str | None = None
    while url and pages < MAX_PAGES:
        page = await _get(client, url)
        if version is None:
            version = page.get("_upstream_version")
        total = _http.stated_count(page, "count", service="InterPro entry/protein")
        domains.extend(_project(result) for result in page["results"])
        url = page.get("next")
        pages += 1
    by_type = Counter(d["type"] for d in domains if d["type"])
    return {
        "accession": accession,
        "found": True,
        "domain_count": total,
        **_http.counted(total, domains),
        "domains": domains,
        "count_by_type": dict(by_type),
        # None means InterPro did not state a release on this response, never
        # that no release exists.
        "upstream_version": version,
    }


async def lookup_locus(
    client: httpx.AsyncClient,
    locus: str,
    organism: str = organisms.DEFAULT_ORGANISM,
) -> dict[str, Any]:
    """Resolve a locus to UniProt, then fetch its InterPro domain architecture.

    Propagates ``NotFoundError`` when the locus has no UniProt entry, mirroring
    the locus→UniProt→QuickGO path.
    """
    locus = validators.assert_valid_locus(locus, backend="InterPro")
    up = await uniprot.lookup_locus(client, locus, organism=organism)
    accession = up["primaryAccession"]
    result = await lookup_by_uniprot(client, accession)
    return {"locus": locus, **result}
