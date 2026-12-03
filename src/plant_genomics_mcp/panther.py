"""PANTHER protein-family client — locus → family / subfamily + GO + protein class.

PANTHER (pantherdb.org) classifies proteins into evolutionary families and
subfamilies, each carrying curated GO terms (by aspect), a PANTHER protein
class, and pathways. Its ``geneinfo`` service takes a native gene identifier
plus an NCBI ``organism`` taxid and returns the family assignment directly — no
UniProt hop needed. Plant loci (AT1G01060, Os01g0100100, …) map natively.

The ``organism`` taxid is NOT always the species taxid: barley is indexed under
the subspecies taxid 112509, so we route through
``organisms.panther_taxid_for`` (see the ``panther_taxid`` registry slot).

A gene PANTHER cannot map returns ``found=False`` (a normal outcome); a mapped
gene can still have no family, and then its family fields are null.

Endpoint (https only — http 301-redirects via Cloudflare):
    https://pantherdb.org/services/oai/pantherdb/geneinfo
        ?geneInputList={locus}&organism={taxid}
"""

from __future__ import annotations

from typing import Any

import httpx

from plant_genomics_mcp import _http, cache, organisms, validators
from plant_genomics_mcp.errors import (
    PlantGenomicsError,
    UpstreamUnavailableError,
)

BASE_URL = "https://pantherdb.org"
DEFAULT_TIMEOUT = 30.0
MAX_RETRIES = 3

_CACHE = cache.TTLCache()

# PANTHER encodes each annotation block's kind in its ``content`` field. The
# three GO aspects use the aspect root-term accession; protein class and pathway
# use ANNOT_TYPE ids.
_GO_ASPECTS = {
    "GO:0003674": "go_molecular_function",
    "GO:0008150": "go_biological_process",
    "GO:0005575": "go_cellular_component",
}
_PROTEIN_CLASS = "ANNOT_TYPE_ID_PANTHER_PC"
_PATHWAY = "ANNOT_TYPE_ID_PANTHER_PATHWAY"


def _as_list(x: Any) -> list[Any]:
    """Normalize PANTHER's obj-or-array fields to a list."""
    if x is None:
        return []
    return x if isinstance(x, list) else [x]


def _empty(locus: str) -> dict[str, Any]:
    """Result for a gene PANTHER could not map."""
    return {
        "locus": locus,
        "found": False,
        "accession": None,
        "family_id": None,
        "family_name": None,
        "subfamily_id": None,
        "subfamily_name": None,
        "go_molecular_function": [],
        "go_biological_process": [],
        "go_cellular_component": [],
        "protein_class": [],
        "pathways": [],
        # Issue #121: uniform key; lookup_locus fills it from the answer's
        # ``search.product.version`` (_release), null when the answer states none.
        "upstream_version": None,
    }


def _release(search: dict[str, Any]) -> str | None:
    """The PANTHER release the answer states in ``search.product.version``.

    Every geneinfo answer, mapped or not, carries ``product: {source, version}``
    (live 2026-09-26: ``{"source": "PANTHERDB", "version": 19}``). An absent
    product or version is null (not stated); a value of any other shape raises,
    because a release read from a payload we no longer understand is a guess.
    """
    product = search.get("product")
    if product is None:
        return None
    if not isinstance(product, dict):
        raise PlantGenomicsError(
            f"PANTHER geneinfo product is {type(product).__name__}, expected an object"
        )
    version = product.get("version")
    if version is None:
        return None
    if isinstance(version, bool) or not isinstance(version, (int, str)) or not str(version).strip():
        raise PlantGenomicsError(f"PANTHER geneinfo product.version is unusable: {version!r}")
    return str(version).strip()


def _terms(block: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract ``[{id, name}]`` from one annotation block."""
    out: list[dict[str, Any]] = []
    ann_list = block.get("annotation_list") or {}
    for ann in _as_list(ann_list.get("annotation")):
        if isinstance(ann, dict):
            out.append({"id": ann.get("id"), "name": ann.get("name")})
    return out


def _project(locus: str, gene: dict[str, Any]) -> dict[str, Any]:
    """Project one mapped PANTHER gene to the surfaced field set."""
    result = _empty(locus)
    result["found"] = True
    result["accession"] = gene.get("accession")
    result["family_id"] = gene.get("family_id")
    result["family_name"] = gene.get("family_name")
    result["subfamily_id"] = gene.get("sf_id")
    result["subfamily_name"] = gene.get("sf_name")
    ann_types = (gene.get("annotation_type_list") or {}).get("annotation_data_type")
    for block in _as_list(ann_types):
        if not isinstance(block, dict):
            continue
        content = block.get("content")
        if content in _GO_ASPECTS:
            result[_GO_ASPECTS[content]] = _terms(block)
        elif content == _PROTEIN_CLASS:
            result["protein_class"] = _terms(block)
        elif content == _PATHWAY:
            result["pathways"] = _terms(block)
    return result


def _read(locus: str, search: dict[str, Any]) -> dict[str, Any]:
    """The answer one ``search`` block gives for ``locus``.

    Run before the store too: an ``annotation_type_list``, ``annotation_list``
    or ``mapped_genes`` that was not an object leaked a raw ``AttributeError``
    after the store, and a ``gene`` that was not an object read as unmapped,
    ``found: false`` (#96).
    """
    release = _release(search)
    mapped = search.get("mapped_genes") or {}
    gene = mapped.get("gene")
    if isinstance(gene, list):
        gene = gene[0] if gene else None
    if gene is not None and not isinstance(gene, dict):
        raise _http.UnreadableBody(f"mapped_genes.gene is {type(gene).__name__}, not an object")
    result = _project(locus, gene) if gene is not None else _empty(locus)
    result["upstream_version"] = release
    return result


async def lookup_locus(
    client: httpx.AsyncClient,
    locus: str,
    organism: str | int = organisms.DEFAULT_ORGANISM,
) -> dict[str, Any]:
    """Fetch PANTHER family / GO classification for a locus.

    Resolves ``organism`` to its PANTHER taxid (raising ``OrganismNotSupported``
    for an organism absent from PANTHER). Returns ``found=False`` when PANTHER
    cannot map the locus. A mapped locus keeps ``found=True`` even when PANTHER
    assigns it no family, so its family and subfamily fields are null.
    """
    locus = validators.assert_valid_locus(locus, backend="PANTHER")
    taxid = organisms.panther_taxid_for(organism)
    path = "/services/oai/pantherdb/geneinfo"
    params = {"geneInputList": locus, "organism": taxid}
    key = cache.make_key("GET", BASE_URL, path, params)
    cached = _CACHE.get(key)
    if cached is None:
        resp = await _http.request_with_retry(
            client,
            "GET",
            f"{BASE_URL}{path}",
            service="PANTHER geneinfo",
            params=params,
            headers={"Accept": "application/json"},
            timeout=DEFAULT_TIMEOUT,
            max_retries=MAX_RETRIES,
        )
        body = _http.json_body(resp, "PANTHER geneinfo")
        # Checked before it is stored: a body stored first was served back
        # as the same failure for the whole TTL without asking again (#96).
        if not isinstance(body, dict):
            raise PlantGenomicsError(
                f"PANTHER geneinfo returned unexpected payload: {type(body).__name__}"
            )
        # Every answer names the gene in ``search.mapped_genes`` or
        # ``search.unmapped_list`` (live, 2026-09-28); ``{}`` names neither and
        # was read as unmapped: ``found: false``.
        search = body.get("search")
        if not isinstance(search, dict) or not (
            "mapped_genes" in search or "unmapped_list" in search
        ):
            raise UpstreamUnavailableError(
                f"PANTHER geneinfo answered without mapped_genes or unmapped_list "
                f"({str(body)[:120]}); this is not an unmapped gene"
            )
        with _http.reading("PANTHER geneinfo"):
            _read(locus, search)  # read as below, before the store
        _CACHE.set(key, body)
        cached = body
    return _read(locus, cached["search"])
