"""JASPAR behavior surviving mutants showed no test observed (#96).

mutmut 3.8.1 over ``plant_genomics_mcp.jaspar``, re-run locally 2026-12-04: a
consensus base that is enriched but not the top, or at exactly the 0.25 floor;
five projected fields; the request's method, Accept header and timeout; an
unknown base id answered 404 by ``versions/``; the search page range; the check
order of an exact name; the counts of an empty answer; the refusal messages;
what ``lookup_locus`` hands UniProt and the taxid it reads back; a search row
without a matrix id; and a candidate JASPAR no longer has could each change
with every test green.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import jaspar, uniprot
from plant_genomics_mcp.errors import NotFoundError, PlantGenomicsError, UpstreamUnavailableError
from tests.test_jaspar import _DETAIL, _fake_uniprot

# Literals, not the module's constants (#310 review).
_API = "https://jaspar.elixir.no/api/v1/matrix"
_NOT_FOUND = {"detail": "Not found."}


def _search(name: str, tax_id: int = 3702, page: int | None = None) -> str:
    url = f"{_API}/?search={name}&tax_id={tax_id}&page_size=500"
    return url if page is None else f"{url}&page={page}"


# ---------- _consensus / _project ----------


def test_a_consensus_keeps_every_enriched_base_down_to_the_floor() -> None:
    # C is enriched (0.4) without being the top base: A or C, IUPAC M.
    assert jaspar._consensus({"A": [6], "C": [4], "G": [0], "T": [0]}) == "M"
    # C and G sit exactly at 0.25: kept, A or C or G, IUPAC V.
    assert jaspar._consensus({"A": [2], "C": [1], "G": [1], "T": [0]}) == "V"
    # Below the floor a base is left out.
    assert jaspar._consensus({"A": [8], "C": [2], "G": [0], "T": [0]}) == "A"


def test_a_projected_matrix_carries_every_surfaced_field() -> None:
    assert jaspar._project(_DETAIL) == {
        "matrix_id": "MA0570.1",
        "name": "ABF1",
        "collection": "CORE",
        "base_id": "MA0570",
        "version": 1,
        "tf_class": ["Basic leucine zipper factors (bZIP)"],
        "tf_family": ["Group A"],
        "data_type": "SELEX",
        "consensus": "ACG",
        "length": 3,
        "uniprot_ids": ["Q9M7Q5"],
        "pubmed_ids": ["10636868"],
        "sequence_logo": "https://jaspar.elixir.no/static/logos/svg/MA0570.1.svg",
        "web_url": "https://jaspar.elixir.no/matrix/MA0570.1/",
    }


# ---------- lookup_matrix ----------


@pytest.mark.asyncio
async def test_a_matrix_is_asked_for_as_json_by_get_within_thirty_seconds(
    httpx_mock: HTTPXMock,
) -> None:
    httpx_mock.add_response(url=f"{_API}/MA0570.1/", json=_DETAIL)
    async with httpx.AsyncClient() as client:
        await jaspar.lookup_matrix(client, "MA0570.1")
    (req,) = httpx_mock.get_requests()
    assert req.method == "GET"
    assert req.headers["Accept"] == "application/json"
    assert req.extensions["timeout"]["read"] == 30.0


@pytest.mark.asyncio
async def test_an_invalid_matrix_id_is_refused_in_jaspars_name(httpx_mock: HTTPXMock) -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError, match=r"^\[NotFoundError\] JASPAR: invalid matrix id"):
            await jaspar.lookup_matrix(client, "MA0570.1<x>")
    assert httpx_mock.get_requests() == []
    httpx_mock.add_response(url=f"{_API}/MA0570.1/", json=_DETAIL)
    async with httpx.AsyncClient() as client:
        assert (await jaspar.lookup_matrix(client, "MA0570.1"))["matrix_id"] == "MA0570.1"


@pytest.mark.asyncio
async def test_a_base_id_versions_answers_404_for_is_not_found(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=f"{_API}/MA9999/versions/", status_code=404, json=_NOT_FOUND)
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError, match=r"JASPAR has no matrix with id='MA9999'$"):
            await jaspar.lookup_matrix(client, "MA9999")
    # Positive control: a base id with versions resolves to its newest.
    httpx_mock.add_response(
        url=f"{_API}/MA0570/versions/",
        json={"results": [{"matrix_id": "MA0570.1", "version": 1}]},
    )
    httpx_mock.add_response(url=f"{_API}/MA0570.1/", json=_DETAIL)
    async with httpx.AsyncClient() as client:
        assert (await jaspar.lookup_matrix(client, "MA0570"))["matrix_id"] == "MA0570.1"


# ---------- _search_candidates ----------


@pytest.mark.asyncio
async def test_the_search_reads_page_one_then_page_two(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=_search("ABF1"), json={"results": [{"matrix_id": "A"}], "next": "more"}
    )
    httpx_mock.add_response(url=_search("ABF1", page=2), json={"results": [{"matrix_id": "B"}]})
    async with httpx.AsyncClient() as client:
        rows = await jaspar._search_candidates(client, "ABF1", 3702)
    assert [r["matrix_id"] for r in rows] == ["A", "B"]
    assert len(httpx_mock.get_requests()) == 2


@pytest.mark.asyncio
async def test_the_search_reads_up_to_ten_pages_and_refuses_an_eleventh(
    httpx_mock: HTTPXMock,
) -> None:
    def page(n: int, more: bool) -> None:
        url = _search("CO") if n == 1 else _search("CO", page=n)
        body: dict[str, Any] = {"results": [{"matrix_id": f"M{n}"}]}
        if more:
            body["next"] = "more"
        httpx_mock.add_response(url=url, json=body)

    for n in range(1, 10):
        page(n, more=n < 9)
    async with httpx.AsyncClient() as client:
        rows = await jaspar._search_candidates(client, "CO", 3702)
    # Positive control: nine pages, the last without a next link, are read whole.
    assert len(rows) == 9

    httpx_mock.reset()
    jaspar._CACHE.clear()
    for n in range(1, 11):
        page(n, more=True)
    async with httpx.AsyncClient() as client:
        with pytest.raises(
            PlantGenomicsError, match=r"JASPAR search 'CO' still had a next page after 10 pages$"
        ):
            await jaspar._search_candidates(client, "CO", 3702)
    assert len(httpx_mock.get_requests()) == 10


# ---------- _check_order ----------


def test_an_exact_name_is_checked_before_its_renamed_versions() -> None:
    renamed = {"matrix_id": "MA1005.3", "name": "ERF082", "base_id": "MA1005"}
    exact = {"matrix_id": "MA1005.1", "name": "ERF3", "base_id": "MA1005"}
    other = {"matrix_id": "MA2000.1", "name": "XYZ", "base_id": "MA2000"}
    ordered = jaspar._check_order([other, renamed, exact], ["erf3"])
    assert [r["matrix_id"] for r in ordered] == ["MA1005.1", "MA1005.3", "MA2000.1"]


# ---------- lookup_locus ----------


@pytest.mark.asyncio
async def test_a_gene_without_a_name_counts_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(uniprot, "lookup_locus", _fake_uniprot("A0A123", genes=[]))
    async with httpx.AsyncClient() as client:
        r = await jaspar.lookup_locus(client, "AT1G49720")
    assert (r["found"], r["total"], r["returned"], r["truncated"], r["unchecked_candidates"]) == (
        False,
        0,
        0,
        False,
        0,
    )


@pytest.mark.asyncio
async def test_an_invalid_locus_is_refused_in_jaspars_name(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(uniprot, "lookup_locus", _fake_uniprot("A0A123", genes=[]))
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError, match=r"^\[NotFoundError\] JASPAR: invalid locus"):
            await jaspar.lookup_locus(client, "AT1G49720<x>")
        assert (await jaspar.lookup_locus(client, "AT1G49720"))["locus"] == "AT1G49720"
    assert httpx_mock.get_requests() == []


@pytest.mark.asyncio
async def test_uniprot_is_asked_with_the_callers_client_and_organism_and_its_taxid_wins(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[object, str]] = []

    async def _lookup(client: object, locus: str, organism: str = "") -> dict[str, Any]:
        seen.append((client, organism))
        return {"primaryAccession": "B4FAKE", "geneNames": ["ABF1"], "taxonId": 4558}

    monkeypatch.setattr(uniprot, "lookup_locus", _lookup)
    httpx_mock.add_response(url=_search("ABF1", tax_id=4558), json={"results": []})
    async with httpx.AsyncClient() as client:
        r = await jaspar.lookup_locus(client, "Zm00001d000001", organism="zea_mays")
        assert seen == [(client, "zea_mays")]
    # The record's taxid (sorghum), not the one zea_mays would give (4577).
    assert r["tax_id"] == 4558


@pytest.mark.asyncio
async def test_a_search_row_without_a_matrix_id_is_not_a_candidate(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(uniprot, "lookup_locus", _fake_uniprot("Q9M7Q5"))
    rows = [{"name": "ABF1"}, {"matrix_id": "MA0570.1"}, {"matrix_id": "MA0570.1", "name": "x"}]
    httpx_mock.add_response(url=_search("ABF1"), json={"results": rows})
    httpx_mock.add_response(url=f"{_API}/MA0570.1/", json=_DETAIL)
    async with httpx.AsyncClient() as client:
        r = await jaspar.lookup_locus(client, "AT1G49720")
    assert [m["matrix_id"] for m in r["motifs"]] == ["MA0570.1"]
    assert r["unchecked_candidates"] == 0
    assert len(httpx_mock.get_requests()) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["MA0570/versions", "..", "MA0570.1?x=1"])
async def test_a_search_row_whose_id_is_not_a_jaspar_id_is_never_fetched(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch, bad: str
) -> None:
    # Spliced into the detail path, ``MA0570/versions`` asked the versions
    # endpoint and stored the answer under its cache key, unchecked by its shape.
    monkeypatch.setattr(uniprot, "lookup_locus", _fake_uniprot("Q9M7Q5"))
    rows = [{"matrix_id": bad}, {"matrix_id": "MA0570.1"}]
    httpx_mock.add_response(url=_search("ABF1"), json={"results": rows})
    httpx_mock.add_response(url=f"{_API}/MA0570.1/", json=_DETAIL)
    async with httpx.AsyncClient() as client:
        r = await jaspar.lookup_locus(client, "AT1G49720")
    # Positive control: the row with a JASPAR id is still fetched and found.
    assert [m["matrix_id"] for m in r["motifs"]] == ["MA0570.1"]
    assert [str(q.url) for q in httpx_mock.get_requests()] == [_search("ABF1"), f"{_API}/MA0570.1/"]


@pytest.mark.asyncio
async def test_a_versions_row_whose_id_is_not_a_jaspar_id_is_an_outage_and_not_stored(
    httpx_mock: HTTPXMock,
) -> None:
    # The newest row's id is spliced into the detail path: ``MA0570/versions``
    # was answered from this very versions entry, read as a matrix.
    bad = {"results": [{"matrix_id": "MA0570/versions", "version": 2}]}
    httpx_mock.add_response(url=f"{_API}/MA0570/versions/", json=bad)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as e:
            await jaspar.lookup_matrix(client, "MA0570")
    assert str(e.value) == (
        "[UpstreamUnavailableError] JASPAR /api/v1/matrix/MA0570/versions/ returned unexpected"
        " payload: versions row 0 matrix_id is 'MA0570/versions', not a JASPAR id"
    )
    # Positive control: nothing was stored, so the next call asks again and resolves.
    good = {"results": [{"matrix_id": "MA0570.1", "version": 1}]}
    httpx_mock.add_response(url=f"{_API}/MA0570/versions/", json=good)
    httpx_mock.add_response(url=f"{_API}/MA0570.1/", json=_DETAIL)
    async with httpx.AsyncClient() as client:
        assert (await jaspar.lookup_matrix(client, "MA0570"))["matrix_id"] == "MA0570.1"
    assert len(httpx_mock.get_requests()) == 3


@pytest.mark.asyncio
async def test_a_candidate_jaspar_no_longer_has_does_not_hide_the_ones_after_it(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(uniprot, "lookup_locus", _fake_uniprot("Q9M7Q5"))
    rows = [{"matrix_id": "MA9999.1"}, {"matrix_id": "MA0570.1"}]
    httpx_mock.add_response(url=_search("ABF1"), json={"results": rows})
    httpx_mock.add_response(url=f"{_API}/MA9999.1/", status_code=404, json=_NOT_FOUND)
    httpx_mock.add_response(url=f"{_API}/MA0570.1/", json=_DETAIL)
    async with httpx.AsyncClient() as client:
        r = await jaspar.lookup_locus(client, "AT1G49720")
    assert r["found"] is True
    assert [m["matrix_id"] for m in r["motifs"]] == ["MA0570.1"]
