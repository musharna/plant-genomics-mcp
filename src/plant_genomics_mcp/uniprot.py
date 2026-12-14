"""UniProt REST client — async httpx wrapper around ``rest.uniprot.org``.

Resolves a TAIR-style locus (e.g. ``AT1G01010``) to its canonical UniProtKB
record. This is the entry node for any downstream protein-side workflow:
structure prediction (AlphaFold), domain assignment (InterPro), pathway
mapping (Reactome / PlantCyc subscriber path), variant analysis.

Strategy:

1. Search the ``/uniprotkb/search`` endpoint with
   ``gene:{locus} AND organism_id:{taxon} AND reviewed:true``. Reviewed
   = Swiss-Prot, the curated subset.
2. If zero reviewed hits, drop the ``reviewed:true`` filter and retry —
   many plant species (rice, maize, etc.) have only TrEMBL coverage.
3. If still zero hits, raise ``NotFoundError``.

Endpoint is documented at https://www.uniprot.org/help/api_queries. No auth.
Public users get the same rate-limit budget as everyone else; we retry on
429/5xx the same as the Ensembl client.
"""

from __future__ import annotations

import re
from typing import Any

import httpx

from plant_genomics_mcp import _http, cache, organisms, validators
from plant_genomics_mcp.errors import (
    InvalidArguments,
    NotFoundError,
    PlantGenomicsError,
    UpstreamUnavailableError,
)

BASE_URL = "https://rest.uniprot.org"
DEFAULT_TIMEOUT = 30.0
MAX_RETRIES = 3

# An unknown accession is 404 naming "Resource not found", in JSON and FASTA
# alike; a missing route is 404 with an nginx page (live, 2026-09-29), an
# outage, not "no entry".
NO_ENTRY_404_RE = re.compile(r"Resource not found")

# UniProtKB accession syntax — https://www.uniprot.org/help/accession_numbers
# Either the 6-char legacy form (e.g. P12345, Q9LIV2) or the 10-char form
# (e.g. A0A1B2C3D4). We allow an optional trailing `.N` version suffix
# because BLAST text reports emit `Q9FLJ2.1` rather than the bare accession.
# ``\Z``, not ``$``: ``$`` also matches before a trailing newline, so
# ``"Q9LIV2\n"`` passed and was spliced into InterPro/AlphaFold/PDBe paths.
_UNIPROT_ACCESSION_RE = re.compile(
    r"^(?:[OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9](?:[A-Z][A-Z0-9]{2}[0-9]){1,2})\Z"
)


def _looks_like_uniprot_accession(value: str) -> bool:
    """True if ``value`` matches the UniProtKB accession syntax.

    Strips an optional ``.N`` version suffix (BLAST text reports emit
    e.g. ``Q9FLJ2.1``) before matching. Used to dispatch ``lookup_locus``
    between gene-name search and direct-by-accession fetch.
    """
    if not value:
        return False
    # Only a numeric ``.N`` is a version: ``Q0WV96.x`` is not an accession, and
    # cutting at the first dot would read it as one (the prefix-truncation
    # class of audit 2026-09-22 H1).
    base, dot, version = value.partition(".")
    if dot and not version.isdigit():
        return False
    return bool(_UNIPROT_ACCESSION_RE.match(base))


# Per-module response cache. See plant_genomics_mcp.cache for env knobs.
_CACHE = cache.TTLCache()


async def _search(
    client: httpx.AsyncClient,
    query: str,
    *,
    size: int = 1,
) -> list[dict[str, Any]]:
    """Run a single UniProtKB search and return the ``results`` list.

    Retries on 429/5xx with exponential backoff, honors ``Retry-After``.
    Returns an empty list if the search succeeds but matches nothing —
    distinguishing "no hits" from "bad request" is the caller's job.
    """
    params = {"query": query, "format": "json", "size": str(size)}
    key = cache.make_key("GET", BASE_URL, "/uniprotkb/search", params)
    cached = _CACHE.get(key)
    if cached is not None:
        return list(cached)
    resp = await _http.request_with_retry(
        client,
        "GET",
        f"{BASE_URL}/uniprotkb/search",
        service="UniProt search",
        params=params,
        headers={"Accept": "application/json"},
        timeout=DEFAULT_TIMEOUT,
        max_retries=MAX_RETRIES,
    )
    data = _http.json_body(resp, "UniProt search")
    if not isinstance(data, dict):
        raise PlantGenomicsError(
            f"UniProt search returned unexpected payload: {type(data).__name__}"
        )
    # No hits is ``{"results": []}`` (live, 2026-09-28). A body without the
    # list is not zero hits: read as one, ``{}`` became "UniProt has no entry"
    # behind seven tools, and was stored.
    rows = data.get("results")
    if not isinstance(rows, list):
        raise UpstreamUnavailableError(
            f"UniProt search answered without a results list ({str(data)[:120]}); "
            "this is not zero hits"
        )
    # A row that is not an object was stored with the page: row 0 leaked a
    # raw TypeError below, a later one an AttributeError in whichever reader
    # reached it, for the whole TTL (#96). Every live row is one.
    try:
        results = _http.object_rows(rows)
    except _http.UnreadableBody as e:
        raise PlantGenomicsError(
            f"UniProt search returned unexpected payload: {e.args[0]}"
        ) from None
    results = list(results)
    # Carry the release UniProt reported on the response that produced these
    # rows INSIDE the cached value, so a warm hit reports the release it was
    # actually fetched under instead of silently reporting none. Stored on the
    # hit rather than beside it because the cache holds only this list; a
    # sibling entry could expire independently and mismatch its payload.
    if results:
        results[0]["_upstream_version"] = _http.upstream_version(resp)
    # Each row read before the store: a nested field of the wrong type
    # (proteinDescription a list, entryType null) leaked a raw AttributeError
    # from _normalize, after the store, for the whole TTL (#96). The reading
    # is stored on the row, so lookup_locus does not read it again.
    with _http.reading("UniProt search"):
        for row in results:
            row["_normalized"] = _normalize(row, "")
    _CACHE.set(key, results)
    return results


def _normalize(hit: dict[str, Any], locus_query: str) -> dict[str, Any]:
    """Flatten a UniProtKB record into the tool's stable output shape.

    UniProt's JSON is deeply nested. We surface the fields a downstream
    chain step most often needs (accession, ID, recommended name, organism,
    sequence length, gene names) without forcing the caller to walk three
    levels of nested dicts. The full record is NOT included — clients can
    re-fetch from ``https://rest.uniprot.org/uniprotkb/{accession}.json``
    if they need everything.
    """
    accession = hit.get("primaryAccession")
    # Every reader splices it into a path (InterPro, AlphaFold, PDBe, the
    # FASTA fetch) or a query (STRING, QuickGO): one that is not an accession
    # named another endpoint there. Read here, before the store (#96).
    if not (isinstance(accession, str) and _UNIPROT_ACCESSION_RE.match(accession)):
        raise _http.UnreadableBody(f"primaryAccession is {accession!r}, not an accession")
    entry_type = hit.get("entryType", "")
    recommended = (
        hit.get("proteinDescription", {})
        .get("recommendedName", {})
        .get("fullName", {})
        .get("value")
    )
    # This loop owns the ``geneNames: list[str]`` invariant that
    # synthesis._reconcile_analyze consumes (#95): a non-string geneName.value
    # is an upstream contract violation and raises here (→ status="error"
    # step) rather than a TypeError in the reconciler.
    gene_names: list[str] = []
    for g in hit.get("genes", []):
        gn = g.get("geneName", {}).get("value")
        if gn is None:
            continue
        if not isinstance(gn, str):
            raise PlantGenomicsError(
                f"UniProt record {accession!r}: geneName.value must be a string, "
                f"got {type(gn).__name__} {gn!r}"
            )
        if gn:
            gene_names.append(gn)
    organism = hit.get("organism", {})
    sequence = hit.get("sequence", {})
    return {
        "locus_query": locus_query,
        "primaryAccession": accession,
        "uniProtkbId": hit.get("uniProtkbId", ""),
        "entryType": entry_type,
        # Swiss-Prot is the canonical curated marker. Checking for "reviewed"
        # alone false-positives on "unreviewed (TrEMBL)" (substring collision).
        "reviewed": "swiss-prot" in entry_type.lower(),
        "recommendedName": recommended,
        "geneNames": gene_names,
        "organism": organism.get("scientificName"),
        "taxonId": organism.get("taxonId"),
        "sequenceLength": sequence.get("length"),
        "web_url": f"https://www.uniprot.org/uniprotkb/{accession}",
        # UniProt states its release on every response, so this is the release
        # that produced THIS record. None means the header was absent, never
        # that no release exists.
        "upstream_version": hit.get("_upstream_version"),
    }


_ENTRY = _http.expect_fields(primaryAccession=str)


async def _fetch_by_accession(
    client: httpx.AsyncClient,
    accession: str,
) -> dict[str, Any]:
    """The active UniProtKB entry for ``accession``; an inactive one is
    :class:`NotFoundError` with UniProt's reason (see :func:`_active`)."""
    return _active(await _entry_record(client, accession), accession.split(".", 1)[0])


async def _entry_record(
    client: httpx.AsyncClient,
    accession: str,
) -> dict[str, Any]:
    """Fetch a UniProtKB record directly by accession, active or not.

    Strips any trailing ``.N`` version suffix (UniProt's per-accession
    endpoint expects the bare accession, but BLAST text reports emit
    ``Q9FLJ2.1`` etc.). Retries on 429/5xx mirror the search path.
    Raises ``NotFoundError`` on 404, ``RateLimitError`` on persistent 429.
    """
    bare = accession.split(".", 1)[0]
    url = f"{BASE_URL}/uniprotkb/{bare}.json"
    key = cache.make_key("GET", BASE_URL, f"/uniprotkb/{bare}.json", {})
    cached = _CACHE.get(key)
    if cached is not None:
        return dict(cached)
    try:
        resp = await _http.request_with_retry(
            client,
            "GET",
            url,
            service="UniProt accession fetch",
            headers={"Accept": "application/json"},
            timeout=DEFAULT_TIMEOUT,
            max_retries=MAX_RETRIES,
            not_found_404_pattern=NO_ENTRY_404_RE,
            # A merged entry is a 303 whose body is its inactive record.
            see_other_ok=True,
        )
    except NotFoundError:
        raise NotFoundError(f"UniProt has no entry for accession={bare!r}") from None
    # An entry names its accession. ``{}`` passed a dict check, was stored,
    # and answered ``primaryAccession: ''`` for the whole TTL (#96).
    try:
        data = _ENTRY(_http.json_body(resp, "UniProt accession fetch"))
    except _http.UnreadableBody as e:
        raise PlantGenomicsError(
            f"UniProt accession fetch returned unexpected payload: {e.args[0]}"
        ) from None
    data["_upstream_version"] = _http.upstream_version(resp)
    # Nested fields read before the store (#96), and the reading stored with it.
    with _http.reading("UniProt accession fetch"):
        data["_normalized"] = _normalize(data, bare)
    # An inactive record is stored too: it is UniProt's own lasting answer,
    # so a repeat is not asked again. (A 404 above is raised, not stored.)
    _CACHE.set(key, data)
    return data


def _active(entry: dict[str, Any], accession: str) -> dict[str, Any]:
    """``entry``, unless UniProt says it is inactive: then :class:`NotFoundError`.

    A deleted, merged or demerged accession answers 200 with
    ``entryType: Inactive`` and no protein (live 2026-09-30: Q9XXX9,
    DELETED), where one never issued is a 404. It passed as an entry, and
    ``resolve_locus_to_uniprot`` answered it with no name, gene or organism.
    The reason fields are UniProt's ``EntryInactiveReason`` schema.
    """
    if entry.get("entryType") != "Inactive":
        return entry
    raise NotFoundError(
        f"UniProt has no entry for accession={accession!r}: {_inactive_reason(entry)}"
    )


def _inactive_reason(entry: dict[str, Any]) -> str:
    why = entry.get("inactiveReason")
    why = why if isinstance(why, dict) else {}
    kind = why.get("inactiveReasonType")
    if not isinstance(kind, str) or not kind:
        return "the entry is inactive (no reason given)"
    # Live key (2026-09-30); the schema's plural "mergeDemergeTos" is not sent.
    targets = why.get("mergeDemergeTo")
    if isinstance(targets, list) and targets:
        return f"the entry is inactive ({kind} into {', '.join(map(str, targets))})"
    detail = why.get("deletedReason")
    return (
        f"the entry is inactive ({kind}: {detail})" if detail else f"the entry is inactive ({kind})"
    )


async def fetch_sequence(
    client: httpx.AsyncClient,
    accession: str,
) -> str:
    """Fetch the raw amino-acid sequence for a UniProt accession.

    Returns the sequence string (newlines stripped, header line dropped).
    Strips trailing ``.N`` version suffix on the same rationale as
    ``_fetch_by_accession``. Retries on 429/5xx mirror the search path;
    NotFoundError on 404.
    """
    bare = accession.split(".", 1)[0]
    try:
        return await _http.cached_get(
            client,
            _CACHE,
            f"{BASE_URL}/uniprotkb/{bare}.fasta",
            service="UniProt FASTA",
            parse=lambda resp: resp.text,
            shape=_fasta_residues,
            timeout=DEFAULT_TIMEOUT,
            max_retries=MAX_RETRIES,
            not_found_404_pattern=NO_ENTRY_404_RE,
            # A merged entry's FASTA is a 303 with no body: like a deleted
            # entry's empty 200, the entry says why (below).
            see_other_ok=True,
        )
    except NotFoundError:
        raise NotFoundError(f"UniProt has no FASTA for accession={bare!r}") from None
    except UpstreamUnavailableError as unreadable:
        # UniProt answers a deleted entry's FASTA with 200 and no bytes (live
        # 2026-09-30: Q9XXX9), which the body cannot tell from a transient
        # empty answer (#215 review); the entry itself states which.
        try:
            entry = await _entry_record(client, bare)
        except PlantGenomicsError:
            raise unreadable from None
        if entry.get("entryType") != "Inactive":
            raise unreadable from None
        raise NotFoundError(
            f"UniProt has no FASTA for accession={bare!r}: {_inactive_reason(entry)}"
        ) from None


def _fasta_residues(value: object) -> str:
    """The residues of a one-record FASTA body, else :class:`_http.UnreadableBody`.

    The body was stored and returned with only its header lines dropped, so
    a 200 of ``{}`` or ``""`` was the sequence the synthesis tools sent to
    BLAST for the whole TTL (#96). A record is a ``>`` header and residue
    lines of letters only. No bytes at all is unreadable here too, though it
    is also UniProt's answer for a deleted entry: :func:`fetch_sequence`
    asks the entry which it was.
    """
    text = str(value)
    lines = text.splitlines()
    if not lines or not lines[0].startswith(">"):
        raise _http.UnreadableBody(f"no FASTA header in {text[:80]!r}")
    residues = "".join(line.strip() for line in lines[1:])
    if not (residues.isascii() and residues.isalpha()):
        raise _http.UnreadableBody(f"no residues after {lines[0][:80]!r}")
    return residues


async def lookup_locus(
    client: httpx.AsyncClient,
    locus: str,
    organism: str | int = organisms.DEFAULT_ORGANISM,
) -> dict[str, Any]:
    """Resolve a locus OR UniProt accession to its UniProtKB entry.

    Two input shapes are accepted:

    * **Gene/locus name** (TAIR ``AT1G01010``, rice ``Os01g0100100``, …) —
      searches ``/uniprotkb/search`` with ``(gene:{locus} OR
      xref:ensemblplants-{locus}) AND organism_id``.
      Prefers reviewed (Swiss-Prot) hits, falls back to unreviewed (TrEMBL).
    * **UniProt accession** (``Q9LIV2``, ``A0A1B2C3D4``, optionally with a
      trailing ``.N`` version suffix from a BLAST text report) — bypasses
      search and fetches ``/uniprotkb/{accession}.json`` directly. The
      ``organism`` argument is ignored on this path because the
      accession is already organism-scoped.

    ``organism`` accepts a slug (``"arabidopsis_thaliana"``), scientific
    name (``"Arabidopsis thaliana"``), common name, alias, or an explicit
    NCBI taxonomy ID. Resolved via ``organisms.ncbi_taxid_for``. The
    wire-format query field stays ``organism_id:<taxid>`` — UniProt's
    REST API has not renamed it.

    A gene *symbol* (``ARF1``) matches through ``gene:`` too. When the hits
    of the pass that answers name more than one locus and none of them is
    the input, the symbol is shared and ``InvalidArguments`` lists the loci
    instead of answering with whichever hit UniProt ranked first (#128).

    Raises ``NotFoundError`` if the search/fetch returns zero hits.
    """
    # Audit 2026-09-22 L8: the locus is spliced into a Lucene query; unchecked,
    # "X) OR (reviewed:true" rewrote the search. Validated first, as every
    # other locus-keyed backend is (and an AGI recased).
    locus = validators.assert_valid_locus(locus, backend="UniProt")
    if _looks_like_uniprot_accession(locus):
        record = await _fetch_by_accession(client, locus)
        # Read by _normalize before the store and stored with the record.
        return {**record["_normalized"], "locus_query": locus}
    taxid = organisms.ncbi_taxid_for(organism)
    # Issue #138: UniProt carries wheat IWGSC ids (TraesCS3A02G159200) only as
    # EnsemblPlants cross-references, never as gene names, so `gene:` alone
    # missed every wheat locus (live, 2026-09-22: gene: 0 hits, xref: 1).
    # Arabidopsis and rice still answer through `gene:` (ordered-locus names).
    base = f"(gene:{locus} OR xref:ensemblplants-{locus}) AND organism_id:{taxid}"
    # Pass 1: reviewed only (Swiss-Prot).
    results = await _search(client, f"{base} AND reviewed:true", size=SYMBOL_PROBE_SIZE)
    if not results:
        # Pass 2: drop the reviewed filter; TrEMBL is acceptable.
        results = await _search(client, base, size=SYMBOL_PROBE_SIZE)
    if not results:
        raise NotFoundError(f"UniProt has no entry for gene={locus} organism_id={taxid}")
    hit = _refuse_shared_symbol(locus, taxid, results)
    return {**hit["_normalized"], "locus_query": locus}  # read in _search


# Issue #128: `size=1` returned UniProt's first hit for a symbol and hid the
# rest; ARF1 names two reviewed Arabidopsis genes (AT1G59750 auxin response
# factor 1, AT2G47170 ADP-ribosylation factor 1; live, 2026-09-23).
SYMBOL_PROBE_SIZE = 25


def _refuse_shared_symbol(query: str, taxid: int, hits: list[dict[str, Any]]) -> dict[str, Any]:
    """The hit that answers ``query``; raise when ``hits`` span several loci and
    ``query`` is none of them.

    A locus query is recognised by appearing among its hits' loci, so an
    entry that lists the queried locus beside another (a tandem duplicate)
    still answers, and the answer is the first hit that lists it: UniProt's
    first hit can belong to another locus that merely matched the search
    (``hits[0]`` was returned for any hit naming the query). A symbol whose
    hits are all one locus (ARF5: two entries, both AT1G19850) is unambiguous
    and answers with the first.
    """
    loci: list[str] = []
    for hit in hits:
        for value in _member_loci(hit)[0]:
            if value.upper() == query.upper():
                return hit
            if value not in loci:
                loci.append(value)
    if len(loci) > 1:
        more = " (first page of hits only)" if len(hits) >= SYMBOL_PROBE_SIZE else ""
        raise InvalidArguments(
            f"{query!r} is not a locus id and UniProt matches it to {len(loci)} loci in "
            f"organism_id={taxid}{more}: {', '.join(loci)}. Pass one of them as `locus`."
        )
    return hits[0]


# ---- issue #124: entry -> member loci ---------------------------------------

# The entry accessions UniProt can filter on as a cross-reference, and the
# xref database each one lives in. PANTHER subfamilies (PTHR31384:SF10) are
# left out: the colon is Lucene syntax in a query term.
_ENTRY_XREF_DB: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^IPR\d{6}\Z"), "interpro"),
    (re.compile(r"^PF\d{5}\Z"), "pfam"),
    (re.compile(r"^PTHR\d{5}\Z"), "panther"),
)
ENTRY_MEMBERS_DEFAULT_PAGE = 100
ENTRY_MEMBERS_MAX_PAGE = 500  # UniProt's documented /search page ceiling
INTERPRO_ENTRY_API = "https://www.ebi.ac.uk/interpro/api/entry"


async def _assert_entry_exists(client: httpx.AsyncClient, db: str, entry: str) -> None:
    """:class:`NotFoundError` unless InterPro has ``entry`` in ``db``.

    UniProt's xref search answers an entry that was never issued with no
    hits, the same page as a real family without members in the organism, so
    ``entry_members`` answered "0 members" for either. InterPro's entry API
    tells them apart: 200 naming the accession, or 204 (live 2026-09-30:
    PF00069 200, PF99999 204, IPR999999 204, PTHR99999 204). Asked only when
    the page is empty; an entry found is stored.
    """
    url = f"{INTERPRO_ENTRY_API}/{db}/{entry}/"
    key = cache.make_key("GET", url, "", None)
    if _CACHE.get(key) is not None:
        return
    resp = await _http.request_with_retry(
        client,
        "GET",
        url,
        service="InterPro entry",
        headers={"Accept": "application/json"},
        timeout=DEFAULT_TIMEOUT,
        max_retries=MAX_RETRIES,
        no_content_ok=True,
    )
    if resp.status_code == 204:
        raise NotFoundError(f"InterPro has no {db} entry {entry!r}")
    body = _http.json_body(resp, "InterPro entry")
    meta = body.get("metadata") if isinstance(body, dict) else None
    named = meta.get("accession") if isinstance(meta, dict) else None
    if not isinstance(named, str) or named.upper() != entry.upper():
        raise PlantGenomicsError(
            f"InterPro entry answer does not name {entry!r}: {str(body)[:120]}"
        )
    _CACHE.set(key, True)


_MEMBER_FIELDS = (
    "accession,reviewed,gene_primary,gene_oln,protein_name,"
    "xref_ensemblplants,xref_araport,xref_tair"
)
_NEXT_LINK = re.compile(r'<([^<>]*)>;\s*rel="next"')


def _entry_xref_db(entry: str) -> str:
    for pattern, db in _ENTRY_XREF_DB:
        if pattern.match(entry):
            return db
    raise InvalidArguments(
        f"entry_members: {entry!r} is not an InterPro (IPR000000), Pfam (PF00000) or "
        "PANTHER family (PTHR00000) accession"
    )


def _member_loci(hit: dict[str, Any]) -> tuple[list[str], str | None]:
    """The member's locus ids, and which cross-reference they came from.

    Preference is the id the server's own locus tools accept: an EnsemblPlants
    xref's GeneId (rice Os04g0664400, wheat TraesCS1A02G156600), else the
    Araport / TAIR AGI Arabidopsis carries instead, else UniProt's
    ordered-locus name (AGIs recased, as every other tool spells them).
    """
    xrefs = [x for x in hit.get("uniProtKBCrossReferences") or [] if isinstance(x, dict)]

    def _ids(database: str, *, gene_id: bool = False) -> list[str]:
        found: list[str] = []
        for x in xrefs:
            if x.get("database") != database:
                continue
            value = x.get("id")
            if gene_id:
                props = {p.get("key"): p.get("value") for p in x.get("properties") or []}
                value = props.get("GeneId")
            if isinstance(value, str) and value and value not in found:
                found.append(value)
        return found

    for source, loci in (
        ("EnsemblPlants", _ids("EnsemblPlants", gene_id=True)),
        ("Araport", _ids("Araport")),
        ("TAIR", _ids("TAIR")),
    ):
        if loci:
            return loci, source
    ordered: list[str] = []
    for gene in hit.get("genes") or []:
        for name in gene.get("orderedLocusNames") or []:
            value = name.get("value")
            if isinstance(value, str) and value:
                value = value.upper() if validators.AGI_RE.match(value) else value
                if value not in ordered:
                    ordered.append(value)
    return (ordered, "ordered_locus_name") if ordered else ([], None)


def _member(hit: dict[str, Any]) -> dict[str, Any]:
    genes = hit.get("genes") or [{}]
    description = hit.get("proteinDescription") or {}
    name = (description.get("recommendedName") or {}).get("fullName") or {}
    if not name:
        submitted = description.get("submissionNames") or [{}]
        name = submitted[0].get("fullName") or {}
    loci, source = _member_loci(hit)
    return {
        "accession": hit.get("primaryAccession"),
        "reviewed": "reviewed" in str(hit.get("entryType", "")).lower()
        and "unreviewed" not in str(hit.get("entryType", "")).lower(),
        "symbol": (genes[0].get("geneName") or {}).get("value"),
        "protein_name": name.get("value"),
        "locus": loci[0] if loci else None,
        "loci": loci,
        "locus_source": source,
    }


def _next_cursor(link_header: str | None) -> str | None:
    """The cursor UniProt's ``Link: <...>; rel="next"`` carries, or None at the end.

    Only the cursor parameter is kept: the next request is rebuilt against
    BASE_URL, so an upstream link can never redirect this server elsewhere.
    """
    if not link_header:
        return None
    match = _NEXT_LINK.search(link_header)
    if not match:
        return None
    values = httpx.URL(match.group(1)).params.get_list("cursor")
    return values[0] if values else None


async def entry_members(
    client: httpx.AsyncClient,
    entry: str,
    organism: str | int = organisms.DEFAULT_ORGANISM,
    *,
    reviewed_only: bool = True,
    page_size: int = ENTRY_MEMBERS_DEFAULT_PAGE,
    cursor: str | None = None,
) -> dict[str, Any]:
    """UniProt proteins cross-referenced to ``entry`` in ``organism``, with loci.

    Issue #124: nothing on this server went from a family or domain accession
    back to genes. One UniProt query, ``xref:<db>-<entry> AND organism_id``,
    answers it with each member's locus inline. ``total`` is UniProt's own
    count for the query; a page that cannot hold it returns ``next_cursor``,
    passed back unchanged to continue.
    """
    db = _entry_xref_db(entry)
    taxid = organisms.ncbi_taxid_for(organism)
    page_size = max(1, min(page_size, ENTRY_MEMBERS_MAX_PAGE))
    query = f"xref:{db}-{entry} AND organism_id:{taxid}"
    if reviewed_only:
        query += " AND reviewed:true"
    params: dict[str, Any] = {
        "query": query,
        "format": "json",
        "fields": _MEMBER_FIELDS,
        "size": str(page_size),
    }
    # Audit 2026-09-22 M5: UniProt's cursor is a position with no query in it.
    # Bound to entry + organism + filter + page size through the codec the six
    # other cursor tools use (#123), so one passed with another query is refused
    # instead of paging a different list.
    bound = {
        "entry": entry,
        "taxid": taxid,
        "reviewed_only": reviewed_only,
        "page_size": page_size,
    }
    upstream_cursor = _http.decode_cursor(
        "entry_members", bound, cursor, fields={"cursor": str}
    ).get("cursor")
    if upstream_cursor is not None:
        params["cursor"] = upstream_cursor
    key = cache.make_key("GET", BASE_URL, "/uniprotkb/search#members", params)
    page = _CACHE.get(key)
    if page is None:
        resp = await _http.request_with_retry(
            client,
            "GET",
            f"{BASE_URL}/uniprotkb/search",
            service="UniProt search (entry members)",
            params=params,
            headers={"Accept": "application/json"},
            timeout=DEFAULT_TIMEOUT,
            max_retries=MAX_RETRIES,
        )
        header = resp.headers.get("x-total-results")
        stated = int(header) if header is not None and header.isdigit() else header
        total = _http.stated_count(
            {"x-total-results": stated}, "x-total-results", service="UniProt search"
        )
        body = _http.json_body(resp, "UniProt search (entry members)")
        if not isinstance(body, dict):
            raise PlantGenomicsError(
                f"UniProt search (entry members) returned unexpected payload: {type(body).__name__}"
            )
        results = body.get("results")
        if not isinstance(results, list):
            raise PlantGenomicsError(
                f"UniProt search results is not a list: {type(results).__name__}"
            )
        # A row that is not an object was skipped after the store, so a page of
        # them answered "returned: 0" of UniProt's total as complete (#96).
        try:
            _http.object_rows(results)
        except _http.UnreadableBody as e:
            raise PlantGenomicsError(
                f"UniProt search (entry members) returned unexpected payload: {e.args[0]}"
            ) from None
        # Projected before the store: a member whose genes, description or
        # xref properties were the wrong type leaked a raw AttributeError or
        # IndexError from _member, after the store, for the whole TTL (#96).
        with _http.reading("UniProt search (entry members)"):
            members = [_member(hit) for hit in results]
        page = {
            "total": total,
            "members": members,
            "next_cursor": _next_cursor(resp.headers.get("link")),
            "upstream_version": _http.upstream_version(resp),
        }
        _CACHE.set(key, page)
    if page["total"] == 0:
        await _assert_entry_exists(client, db, entry)
    # Copies: the caller's answer must not be the stored page.
    members = [{**m, "loci": list(m["loci"])} for m in page["members"]]
    next_cursor = (
        _http.encode_cursor("entry_members", bound, {"cursor": page["next_cursor"]})
        if page["next_cursor"] is not None
        else None
    )
    return {
        "entry": entry,
        "entry_database": db,
        "organism": organisms.resolve(organism).canonical,
        "taxid": taxid,
        "reviewed_only": reviewed_only,
        "query": query,
        "total": page["total"],
        "returned": len(members),
        "truncated": next_cursor is not None,
        "next_cursor": next_cursor,
        "members": members,
        "upstream_version": page["upstream_version"],
    }


# Accessions per query: 100 OR-ed terms keep the URL near 2 KB.
ACCESSION_LOCI_BATCH = 100


async def accession_loci(client: httpx.AsyncClient, accessions: list[str]) -> dict[str, list[str]]:
    """Each UniProt accession's gene loci, by the preference ``entry_members`` uses.

    STRING 12.5 names partners by UniProt accession while ATTED-II names loci
    (live 2026-12-03), so ``biological_context_synth`` maps one onto the other
    here: one OR-ed search per ``ACCESSION_LOCI_BATCH`` accessions. An accession
    UniProt does not return, or returns with no locus, is absent from the map.
    A string that is not an accession is refused, never sent.
    """
    # Asked by bare accession: UniProt answers ``primaryAccession`` without the
    # ``.N`` version, so a versioned one never matched (#301 review). The map
    # is keyed by the string the caller passed.
    bare_of: dict[str, str] = {}
    for acc in accessions:
        if not isinstance(acc, str) or not _looks_like_uniprot_accession(acc):
            raise InvalidArguments(f"accession_loci: {acc!r} is not a UniProt accession")
        bare_of[acc] = acc.split(".", 1)[0]
    wanted = list(dict.fromkeys(bare_of.values()))
    by_bare: dict[str, list[str]] = {}
    for start in range(0, len(wanted), ACCESSION_LOCI_BATCH):
        batch = wanted[start : start + ACCESSION_LOCI_BATCH]
        params = {
            "query": " OR ".join(f"accession:{a}" for a in batch),
            "format": "json",
            "fields": _MEMBER_FIELDS,
            "size": str(len(batch)),
        }
        key = cache.make_key("GET", BASE_URL, "/uniprotkb/search#loci", params)
        found = _CACHE.get(key)
        if found is None:
            resp = await _http.request_with_retry(
                client,
                "GET",
                f"{BASE_URL}/uniprotkb/search",
                service="UniProt search (accession loci)",
                params=params,
                headers={"Accept": "application/json"},
                timeout=DEFAULT_TIMEOUT,
                max_retries=MAX_RETRIES,
            )
            body = _http.json_body(resp, "UniProt search (accession loci)")
            # Read before the store, as every UniProt answer is (#96).
            with _http.reading("UniProt search (accession loci)"):
                rows = _http.object_rows(_http.expect_object(body).get("results"))
                found = {}
                for hit in rows:
                    hit_acc = hit.get("primaryAccession")
                    loci = _member_loci(hit)[0]
                    if isinstance(hit_acc, str) and hit_acc in batch and loci:
                        found[hit_acc] = loci
            _CACHE.set(key, found)
        by_bare.update(found)
    return {acc: list(by_bare[bare]) for acc, bare in bare_of.items() if bare in by_bare}
