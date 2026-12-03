"""A malformed upstream body is a typed upstream error, never "not found" (#96).

Audit backlog, 2026-12-02. Four ways a body of the wrong shape escaped:

(a/b) rows that were not objects (or a row narrower than its view) were
      dropped, so the answer was "not found" or short of the stated count;
(c)   reading a nested field of the wrong type leaked a raw ``AttributeError``,
      ``TypeError`` or ``ValueError``, and a forged cursor reached ``int()``;
(d)   the body was stored before it was read, so the failure was served
      from the cache for the whole TTL.

Each test feeds the malformed body, asserts the error class AND its exact
message, and then, with a well-formed body in the same test (positive
control), asserts the call answers and that the bad body was not stored.
"""

from __future__ import annotations

import base64
import json
import socket
from collections.abc import AsyncIterator
from typing import Any, cast

import httpx
import pytest

from plant_genomics_mcp import (
    _http,
    aragwas,
    atted,
    bar,
    ensembl_plants,
    europe_pmc,
    gprofiler,
    gramene,
    interpro,
    jaspar,
    onekg,
    orthodb,
    panther,
    planteome,
    quickgo,
    releases,
    string_db,
    uniprot,
)
from plant_genomics_mcp.errors import InvalidArguments, UpstreamUnavailableError
from tests.test_aragwas import _ASSOC
from tests.test_bar import _EFP_OK, _GAIA_OK, _THALEMINE_OK
from tests.test_ensembl_paralogs import _answer, _paralog
from tests.test_entry_members import ATH
from tests.test_europe_pmc import _one_result
from tests.test_gene_tree_members import _tree
from tests.test_gprofiler import _payload as _gost
from tests.test_gprofiler import _term
from tests.test_interpro import _PAGE as _INTERPRO_PAGE
from tests.test_jaspar import _DETAIL
from tests.test_orthodb import _GID, _GROUP, _ORTHO
from tests.test_panther import _GENE, _resp
from tests.test_planteome import _doc
from tests.test_planteome import _payload as _select
from tests.test_quickgo import _ann
from tests.test_string_db import _partner_row
from tests.test_uniprot import _one_hit


def _twice(service: str, problem: str) -> str:
    return (
        f"[UpstreamUnavailableError] {service} answered 200 twice without a readable "
        f"result ({problem}); this is not a count of zero"
    )


class Upstream:
    """Stands in for ``_http.request_with_retry``: the first route whose URL
    fragment the request contains answers 200 with its body. A request no
    route names fails the test; it is a call the test did not plan for."""

    def __init__(self) -> None:
        self.routes: dict[str, Any] = {}
        self.headers: dict[str, str] = {}
        self.asked: list[str] = []

    async def __call__(self, client: Any, method: str, url: str, **kw: Any) -> httpx.Response:
        for fragment, body in self.routes.items():
            if fragment in url:
                self.asked.append(fragment)
                return httpx.Response(
                    200,
                    content=json.dumps(body).encode(),
                    headers={"content-type": "application/json", **self.headers},
                    request=httpx.Request(method, url),
                )
        raise AssertionError(f"unplanned request: {method} {url}")

    def count(self, fragment: str) -> int:
        return self.asked.count(fragment)


@pytest.fixture
def up(monkeypatch: pytest.MonkeyPatch) -> Upstream:
    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    fake = Upstream()
    monkeypatch.setattr(_http, "request_with_retry", fake)
    return fake


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient() as c:
        yield c


# ---------------------------------------------------------------- (a/b) rows


async def test_jaspar_versions_row_not_an_object_is_an_outage_not_no_matrix(
    up: Upstream, client: httpx.AsyncClient
) -> None:
    up.routes = {"/versions/": {"count": 1, "results": ["MA0570.1"]}, "/MA0570.1/": _DETAIL}
    with pytest.raises(UpstreamUnavailableError) as err:
        await jaspar.lookup_matrix(client, "MA0570")
    assert str(err.value) == (
        "[UpstreamUnavailableError] JASPAR /api/v1/matrix/MA0570/versions/ "
        "returned unexpected payload: row 0 is str, not an object"
    )
    up.routes["/versions/"] = {"count": 1, "results": [{"matrix_id": "MA0570.1", "version": 1}]}
    assert (await jaspar.lookup_matrix(client, "MA0570"))["matrix_id"] == "MA0570.1"
    assert up.count("/versions/") == 2  # the bad body was not stored


_ATTED_ROW = {"gene": 842367, "other_id": ["At4g36990"], "z": 4.58}


@pytest.mark.parametrize(
    ("results", "problem"),
    [
        ({"gene": 842367}, "result_set[0].results: dict, not a list"),
        ([_ATTED_ROW, 7], "result_set[0].results: row 1 is int, not an object"),
    ],
)
async def test_atted_results_of_the_wrong_shape_are_an_outage_not_not_in_release(
    up: Upstream, client: httpx.AsyncClient, results: object, problem: str
) -> None:
    up.routes = {"atted.jp": {"result_set": [{"type": "z", "results": results}]}}
    with pytest.raises(UpstreamUnavailableError) as err:
        await atted.lookup_coexpression(client, "AT1G01010", organism="arabidopsis_thaliana")
    assert str(err.value) == _twice("ATTED-II /api5/", problem)
    up.routes["atted.jp"] = {"result_set": [{"type": "z", "results": [_ATTED_ROW, _ATTED_ROW]}]}
    out = await atted.lookup_coexpression(client, "AT1G01010", organism="arabidopsis_thaliana")
    assert out["returned"] == 2
    assert up.count("atted.jp") == 3


@pytest.mark.parametrize(
    ("result_set", "problem"),
    [
        # #297 review: a later row without the declared key was refused only
        # after the body was stored, as the base error, for the whole TTL.
        (
            [{"type": "z", "results": [_ATTED_ROW, {"gene": 1, "other_id": ["At1g1"]}]}],
            "result_set[0].results: row 1 has no 'z' score (row keys: ['gene', 'other_id'])",
        ),
        ([{"results": [_ATTED_ROW]}], "result_set[0] declares no score type (type=None)"),
        (["not-an-object"], "result_set[0] is str, not an object"),
    ],
)
async def test_atted_a_row_the_projection_cannot_read_is_refused_before_the_store(
    up: Upstream, client: httpx.AsyncClient, result_set: object, problem: str
) -> None:
    up.routes = {"atted.jp": {"result_set": result_set}}
    with pytest.raises(UpstreamUnavailableError) as err:
        await atted.lookup_coexpression(client, "AT1G01010", organism="arabidopsis_thaliana")
    assert str(err.value) == _twice("ATTED-II /api5/", problem)
    up.routes["atted.jp"] = {"result_set": [{"type": "z", "results": [_ATTED_ROW]}]}
    out = await atted.lookup_coexpression(client, "AT1G01010", organism="arabidopsis_thaliana")
    assert out["neighbors"][0]["score"] == 4.58
    assert up.count("atted.jp") == 3  # the bad body was asked twice and not stored


async def test_quickgo_a_row_not_an_object_is_an_outage_not_a_short_page(
    up: Upstream, client: httpx.AsyncClient
) -> None:
    row = _ann("GO:0003700", "molecular_function")
    up.routes = {"/annotation/search": {"numberOfHits": 2, "results": [row, 7]}}
    with pytest.raises(UpstreamUnavailableError) as err:
        await quickgo.lookup_by_uniprot(client, "Q0WV96")
    # The search with taxonName fails, then the one without it: both read the body.
    assert str(err.value) == _twice(
        "QuickGO /annotation/search", "results: row 1 is int, not an object"
    )
    up.routes["/annotation/search"] = {"numberOfHits": 2, "results": [row, row]}
    out = await quickgo.lookup_by_uniprot(client, "Q0WV96")
    assert (out["total"], out["returned"], out["next_cursor"]) == (2, 2, None)


async def test_planteome_a_doc_not_an_object_is_an_outage_not_a_short_page(
    up: Upstream, client: httpx.AsyncClient
) -> None:
    doc = _doc("PO:0009005", "root")
    up.routes = {"/select": _select([doc, 7], num_found=2)}  # type: ignore[list-item]
    with pytest.raises(UpstreamUnavailableError) as err:
        await planteome.lookup_locus(client, "AT1G01010")
    assert str(err.value) == _twice(
        "Planteome /select", "response.docs: row 1 is int, not an object"
    )
    up.routes["/select"] = _select([doc, doc])
    out = await planteome.lookup_locus(client, "AT1G01010")
    assert (out["total"], out["returned"]) == (2, 2)


async def test_gprofiler_a_row_not_an_object_is_an_outage_not_fewer_terms(
    up: Upstream, client: httpx.AsyncClient
) -> None:
    term = _term("GO:BP", "GO:0009733", 1e-5)
    up.routes = {"gost/profile": _gost([term, 7])}  # type: ignore[list-item]
    with pytest.raises(UpstreamUnavailableError) as err:
        await gprofiler.go_enrichment(client, ["AT1G01010", "AT1G01020"])
    assert str(err.value) == (
        "[UpstreamUnavailableError] g:Profiler g:GOSt returned unexpected payload: "
        "row 1 is int, not an object"
    )
    up.routes["gost/profile"] = _gost([term, term])
    out = await gprofiler.go_enrichment(client, ["AT1G01010", "AT1G01020"])
    assert out["total_terms"] == 2


# ----------------------------------------------------- (c) raw read faults


async def test_panther_a_gene_not_an_object_is_an_outage_not_unmapped(
    up: Upstream, client: httpx.AsyncClient
) -> None:
    up.routes = {"geneinfo": _resp({"gene": "AT1G01060"})}
    with pytest.raises(UpstreamUnavailableError) as err:
        await panther.lookup_locus(client, "AT1G01060")
    assert str(err.value) == (
        "[UpstreamUnavailableError] PANTHER geneinfo returned unexpected payload: "
        "mapped_genes.gene is str, not an object"
    )
    up.routes["geneinfo"] = _resp({"gene": _GENE})
    assert (await panther.lookup_locus(client, "AT1G01060"))["found"] is True
    assert up.count("geneinfo") == 2


async def test_panther_an_annotation_list_of_the_wrong_type_is_typed(
    up: Upstream, client: httpx.AsyncClient
) -> None:
    up.routes = {"geneinfo": _resp({"gene": {**_GENE, "annotation_type_list": ["x"]}})}
    with pytest.raises(UpstreamUnavailableError) as err:
        await panther.lookup_locus(client, "AT1G01060")
    assert str(err.value) == (
        "[UpstreamUnavailableError] PANTHER geneinfo returned unexpected payload: "
        "AttributeError: 'list' object has no attribute 'get'"
    )
    up.routes["geneinfo"] = _resp({"gene": _GENE})
    assert (await panther.lookup_locus(client, "AT1G01060"))["family_id"] == "PTHR12802"
    assert up.count("geneinfo") == 2


async def test_orthodb_a_cluster_organism_not_an_object_is_typed(
    up: Upstream, client: httpx.AsyncClient
) -> None:
    good = cast(list[dict[str, Any]], _ORTHO["data"])[1]
    bad = {"status": "ok", "data": [{**good, "organism": "Abrus precatorius"}]}
    up.routes = {
        "/v12/search": {"status": "ok", "data": [_GID]},
        "/v12/group": _GROUP,
        "/v12/orthologs": bad,
    }
    with pytest.raises(UpstreamUnavailableError) as err:
        await orthodb.lookup_locus(client, "AT1G01060")
    assert str(err.value) == _twice(
        "OrthoDB /v12/orthologs", "AttributeError: 'str' object has no attribute 'get'"
    )
    up.routes["/v12/orthologs"] = _ORTHO
    assert (await orthodb.lookup_locus(client, "AT1G01060"))["member_count"] == 2
    assert up.count("/v12/orthologs") == 3


async def test_aragwas_a_snp_not_an_object_is_typed(
    up: Upstream, client: httpx.AsyncClient
) -> None:
    def page(assoc: dict[str, Any]) -> dict[str, Any]:
        return {"count": 1, "links": {"next": None}, "results": [assoc]}

    up.routes = {"associations": page({**_ASSOC, "snp": "chr1:35574"})}
    with pytest.raises(UpstreamUnavailableError) as err:
        await aragwas.lookup_locus(client, "AT1G01060")
    assert str(err.value) == _twice(
        "AraGWAS associations", "AttributeError: 'str' object has no attribute 'get'"
    )
    up.routes["associations"] = page(_ASSOC)
    assert (await aragwas.lookup_locus(client, "AT1G01060"))["returned"] == 1
    assert up.count("associations") == 3


async def test_string_a_null_query_id_is_typed(up: Upstream, client: httpx.AsyncClient) -> None:
    good = _partner_row("3702.Q0WV96", "3702.Q5MK24")
    up.routes = {"interaction_partners": [{**good, "stringId_A": None}]}
    with pytest.raises(UpstreamUnavailableError) as err:
        await string_db.lookup_partners(client, "Q0WV96")
    assert str(err.value) == _twice(
        "STRING /api/json/interaction_partners", "row 0 stringId_A is None, not a string"
    )
    up.routes["interaction_partners"] = [good]
    assert (await string_db.lookup_partners(client, "Q0WV96"))["accession"] == "Q0WV96"


async def test_bar_a_malformed_gaia_part_degrades_the_aliases_not_the_call(
    up: Upstream, client: httpx.AsyncClient
) -> None:
    """gene_summary promises a /gaia failure does not fail the call."""
    up.routes = {
        "/thalemine/gene_information/": _THALEMINE_OK,
        "/gaia/aliases/": {"wasSuccessful": True, "data": [7]},
    }
    out = await bar.gene_summary(client, "AT1G01010")
    assert (out["agi"], out["ncbi_gene_id"], out["aliases"]) == ("AT1G01010", None, [])
    assert up.count("/gaia/aliases/") == 2  # refused, asked again, not stored
    bar._CACHE.clear()
    up.routes["/gaia/aliases/"] = _GAIA_OK
    out = await bar.gene_summary(client, "AT1G01010")
    assert out["ncbi_gene_id"] is not None and "Q0WV96" in out["aliases"]


async def test_bar_efp_values_not_an_object_are_typed(
    up: Upstream, client: httpx.AsyncClient
) -> None:
    first = cast(dict[str, Any], _EFP_OK["data"])["111"]
    bad = {"wasSuccessful": True, "data": {"111": {**first, "values": [6.9, 6.55]}}}
    up.routes = {"/world_efp/": bad}
    with pytest.raises(UpstreamUnavailableError) as err:
        await bar.efp_expression(client, "AT1G01010")
    assert str(err.value) == _twice(
        "BAR /microarray_gene_expression/world_efp/arabidopsis/AT1G01010",
        "AttributeError: 'list' object has no attribute 'values'",
    )
    up.routes["/world_efp/"] = _EFP_OK
    assert (await bar.efp_expression(client, "AT1G01010"))["ecotype_count"] == 2


async def test_interpro_proteins_of_the_wrong_type_are_typed(
    up: Upstream, client: httpx.AsyncClient
) -> None:
    row = cast(list[dict[str, Any]], _INTERPRO_PAGE["results"])[0]
    up.routes = {
        "/protein/uniprot/": {**_INTERPRO_PAGE, "count": 1, "results": [{**row, "proteins": ["x"]}]}
    }
    with pytest.raises(UpstreamUnavailableError) as err:
        await interpro.lookup_by_uniprot(client, "Q9SZ92")
    assert str(err.value) == _twice(
        "InterPro entry/protein", "AttributeError: 'str' object has no attribute 'get'"
    )
    up.routes["/protein/uniprot/"] = _INTERPRO_PAGE
    assert (await interpro.lookup_by_uniprot(client, "Q9SZ92"))["returned"] == 2


async def test_uniprot_members_with_genes_of_the_wrong_type_are_typed(
    up: Upstream, client: httpx.AsyncClient
) -> None:
    up.headers = {"x-total-results": "1"}
    up.routes = {"/uniprotkb/search": {"results": [{**ATH, "genes": ["ARF17"]}]}}
    with pytest.raises(UpstreamUnavailableError) as err:
        await uniprot.entry_members(client, "PF06507", "arabidopsis_thaliana")
    assert str(err.value) == (
        "[UpstreamUnavailableError] UniProt search (entry members) returned unexpected "
        "payload: AttributeError: 'str' object has no attribute 'get'"
    )
    up.routes["/uniprotkb/search"] = {"results": [ATH]}
    out = await uniprot.entry_members(client, "PF06507", "arabidopsis_thaliana")
    assert out["members"][0]["locus"] == "AT1G77850"
    assert up.count("/uniprotkb/search") == 2


async def test_releases_a_jaspar_release_number_that_is_not_a_number_is_typed(
    up: Upstream, client: httpx.AsyncClient
) -> None:
    def rows(number: object) -> dict[str, Any]:
        row = {"year": "2024", "release_number": number, "active": "Yes", "pubmed_id": "1"}
        return {"count": 1, "next": None, "previous": None, "results": [row]}

    up.routes = {"/api/v1/releases/": rows("2024b")}
    with pytest.raises(UpstreamUnavailableError) as err:
        await releases.upstream_release(client, "jaspar")
    assert str(err.value) == (
        "[UpstreamUnavailableError] JASPAR /releases returned unexpected payload: "
        "ValueError: invalid literal for int() with base 10: '2024b'"
    )
    up.routes["/api/v1/releases/"] = rows(10)
    assert (await releases.upstream_release(client, "jaspar"))["release"] == "10"


def _forge(tool: str, query: dict[str, Any], position: dict[str, Any]) -> str:
    raw = json.dumps({"t": tool, "q": query, "p": position}, sort_keys=True)
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


_ARAGWAS_Q = {"locus": "AT1G01060"}
_ORTHODB_Q = {
    "locus": "AT1G01060",
    "organism": "arabidopsis_thaliana",
    "target": None,
    "limit": 10,
}
_ONEKG_Q = {"locus": "AT1G01060"}
_GRAMENE_Q = {"locus": "AT1G01060", "type": "ortholog", "target": None, "limit": 10}
_QUICKGO_Q = {"accession": "Q0WV96", "limit": 100}
_EPMC_Q = {"query": "AT1G01060", "size": 10}

# tool, query, the call, a forged position
_CURSORS: dict[str, tuple[str, dict[str, Any], Any, dict[str, Any]]] = {
    "aragwas": (
        "aragwas_associations",
        _ARAGWAS_Q,
        lambda c, cur: aragwas.lookup_locus(c, "AT1G01060", cursor=cur),
        {"offset": "x"},
    ),
    "orthodb": (
        "orthodb_orthologs",
        _ORTHODB_Q,
        lambda c, cur: orthodb.lookup_locus(c, "AT1G01060", limit=10, cursor=cur),
        {"offset": "x"},
    ),
    "onekg": (
        "arabidopsis_natural_variation",
        _ONEKG_Q,
        lambda c, cur: onekg.lookup_locus(c, "AT1G01060", cursor=cur),
        {"offset": [1]},
    ),
    "gramene": (
        "gramene_homologs",
        _GRAMENE_Q,
        lambda c, cur: gramene.lookup_homologs(c, "AT1G01060", limit=10, cursor=cur),
        {"offset": -5},
    ),
    "quickgo": (
        "locus_go_annotations",
        _QUICKGO_Q,
        lambda c, cur: quickgo.lookup_by_uniprot(c, "Q0WV96", limit=100, cursor=cur),
        {"page": "2"},
    ),
    "quickgo-page-0": (
        "locus_go_annotations",
        _QUICKGO_Q,
        lambda c, cur: quickgo.lookup_by_uniprot(c, "Q0WV96", limit=100, cursor=cur),
        {"page": 0},
    ),
    "europe_pmc": (
        "locus_literature",
        _EPMC_Q,
        lambda c, cur: europe_pmc.lookup_locus(c, "AT1G01060", cursor=cur),
        {"offset": "10", "mark": "AoE"},
    ),
    "europe_pmc-mark": (
        "locus_literature",
        _EPMC_Q,
        lambda c, cur: europe_pmc.lookup_locus(c, "AT1G01060", cursor=cur),
        {"offset": 10, "mark": {"a": 1}},
    ),
}


@pytest.mark.parametrize("case", sorted(_CURSORS))
async def test_a_forged_cursor_is_invalid_arguments_not_a_raw_error(
    case: str, up: Upstream, client: httpx.AsyncClient
) -> None:
    tool, query, call, position = _CURSORS[case]
    with pytest.raises(InvalidArguments) as err:
        await call(client, _forge(tool, query, position))
    assert str(err.value) == f"[InvalidArguments] {tool}: cursor is not one this server issued"
    assert up.asked == []  # refused before any upstream call
    # Positive control: the cursor this server issues for the same query decodes.
    key = next(iter(position))
    issued = _http.encode_cursor(tool, query, {key: 2 if key != "mark" else "AoE"})
    fields = {"offset": int, "page": int, "mark": str}
    assert _http.decode_cursor(tool, query, issued, fields=fields) == {
        key: 2 if key != "mark" else "AoE"
    }


# ------------------------------------------- (d) read before it is stored


async def test_europe_pmc_a_bad_year_is_refused_before_the_store(
    up: Upstream, client: httpx.AsyncClient
) -> None:
    def page(**row: Any) -> dict[str, Any]:
        return {"hitCount": 1, "resultList": {"result": [_one_result(**row)]}}

    up.routes = {"/search": page(pubYear="20x4")}
    with pytest.raises(UpstreamUnavailableError) as err:
        await europe_pmc.lookup_locus(client, "AT1G01060")
    assert str(err.value) == _twice(
        "Europe PMC /search", "Europe PMC pubYear is not a year: '20x4'"
    )
    assert up.count("/search") == 2  # asked again: the first was not stored
    up.routes["/search"] = page()
    assert (await europe_pmc.lookup_locus(client, "AT1G01060"))["hits"][0]["pubYear"] == 2024
    assert up.count("/search") == 3


async def test_ensembl_paralogs_a_perc_id_that_is_not_a_number_is_refused_before_the_store(
    up: Upstream, client: httpx.AsyncClient
) -> None:
    def rows(perc_id: object) -> dict[str, Any]:
        second = _paralog("AT4G30080", "other_paralog", "Viridiplantae", 30.0)
        second["target"]["perc_id"] = perc_id
        first = _paralog("AT1G30330", "within_species_paralog", "Brassicaceae", 60.0)
        return _answer("AT2G28350", [first, second])

    up.routes = {"/homology/id/": rows("high")}
    with pytest.raises(UpstreamUnavailableError) as err:
        await ensembl_plants.paralogs(client, "AT2G28350")
    assert str(err.value) == _twice(
        "Ensembl Plants /homology/id/arabidopsis_thaliana/AT2G28350",
        "row perc_id 'high' is not a number (AT4G30080)",
    )
    up.routes["/homology/id/"] = rows(30.0)
    out = await ensembl_plants.paralogs(client, "AT2G28350")
    assert [p["locus"] for p in out["paralogs"]] == ["AT1G30330", "AT4G30080"]
    assert up.count("/homology/id/") == 3


async def test_ensembl_gene_tree_a_null_species_is_refused_before_the_store(
    up: Upstream, client: httpx.AsyncClient
) -> None:
    tree = _tree()
    leaf = tree["tree"]["children"][0]
    leaf["taxonomy"] = {**leaf["taxonomy"], "scientific_name": None}
    up.routes = {"/genetree/id/": tree}
    with pytest.raises(UpstreamUnavailableError) as err:
        await ensembl_plants.gene_tree_members(client, "EPlGT00940000167082")
    assert str(err.value) == _twice(
        "Ensembl Plants /genetree/id/EPlGT00940000167082",
        f"leaf gene id or species is not a string: {leaf!r:.200}",
    )
    up.routes["/genetree/id/"] = _tree()
    assert (await ensembl_plants.gene_tree_members(client, "EPlGT00940000167082"))["total"] == 5
    assert up.count("/genetree/id/") == 3


async def test_uniprot_search_nested_fields_are_read_before_the_store(
    up: Upstream, client: httpx.AsyncClient
) -> None:
    good = _one_hit()
    bad = {"results": [{**good["results"][0], "proteinDescription": []}]}
    up.routes = {"/uniprotkb/search": bad}
    with pytest.raises(UpstreamUnavailableError) as err:
        await uniprot.lookup_locus(client, "AT1G01010")
    assert str(err.value) == (
        "[UpstreamUnavailableError] UniProt search returned unexpected payload: "
        "AttributeError: 'list' object has no attribute 'get'"
    )
    up.routes["/uniprotkb/search"] = good
    out = await uniprot.lookup_locus(client, "AT1G01010")
    assert out["recommendedName"] == "NAC domain-containing protein 1"
    assert up.count("/uniprotkb/search") == 2
