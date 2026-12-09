"""Tests for the JASPAR TF-binding-motif backend.

Two tiers (mirrors the pdbe / interpro pattern):
  1. Unit tests with mocked HTTP via pytest-httpx; ``uniprot.lookup_locus`` is
     monkeypatched for the locus paths.
  2. Live integration tests gated by PLANT_GENOMICS_MCP_LIVE=1 — including the
     two upstream behaviours this backend is built around (fuzzy name search
     returning a different gene, and the 500-on-unknown-base-id defect).
"""

from __future__ import annotations

import os

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import jaspar, uniprot
from plant_genomics_mcp.errors import NotFoundError, PlantGenomicsError

LIVE = os.environ.get("PLANT_GENOMICS_MCP_LIVE") == "1"
live_only = pytest.mark.skipif(not LIVE, reason="set PLANT_GENOMICS_MCP_LIVE=1 to run")

# Real-shaped matrix detail (fields verified live 2026-07-21 against MA0570.1).
_DETAIL = {
    "matrix_id": "MA0570.1",
    "name": "ABF1",
    "collection": "CORE",
    "base_id": "MA0570",
    "version": 1,
    "class": ["Basic leucine zipper factors (bZIP)"],
    "family": ["Group A"],
    "type": "SELEX",
    "species": [{"tax_id": 3702, "name": "Arabidopsis thaliana"}],
    "uniprot_ids": ["Q9M7Q5"],
    "pubmed_ids": ["10636868"],
    "sequence_logo": "https://jaspar.elixir.no/static/logos/svg/MA0570.1.svg",
    # ACG — one unambiguous base per column.
    "pfm": {"A": [10, 0, 0], "C": [0, 10, 0], "G": [0, 0, 10], "T": [0, 0, 0]},
}


def _detail_url(matrix_id: str) -> str:
    return f"{jaspar.BASE_URL}{jaspar.API_PREFIX}/matrix/{matrix_id}/"


def _versions_url(base_id: str) -> str:
    return f"{jaspar.BASE_URL}{jaspar.API_PREFIX}/matrix/{base_id}/versions/"


def _search_url(name: str, tax_id: int = 3702, page_size: int | None = None) -> str:
    ps = jaspar.SEARCH_PAGE_SIZE if page_size is None else page_size
    return (
        f"{jaspar.BASE_URL}{jaspar.API_PREFIX}/matrix/?search={name}&tax_id={tax_id}&page_size={ps}"
    )


def _fake_uniprot(acc: str | None, genes: list[str] | None = None, taxon: int | None = 3702):
    async def _lookup(client, locus, organism="arabidopsis_thaliana"):  # noqa: ANN001, ARG001
        if acc is None:
            raise NotFoundError(f"no UniProt entry for {locus!r}")
        return {
            "primaryAccession": acc,
            "geneNames": ["ABF1"] if genes is None else genes,
            "taxonId": taxon,
        }

    return _lookup


# ---------- _consensus ----------


@pytest.mark.parametrize(
    ("pfm", "expected"),
    [
        ({"A": [10, 0, 0], "C": [0, 10, 0], "G": [0, 0, 10], "T": [0, 0, 0]}, "ACG"),
        # A dominant but C below the 0.25 floor → unambiguous A.
        ({"A": [8], "C": [2], "G": [0], "T": [0]}, "A"),
        # Two bases tie at 0.5 → IUPAC M.
        ({"A": [5], "C": [5], "G": [0], "T": [0]}, "M"),
        # Three bases clear the floor → IUPAC V.
        ({"A": [4], "C": [4], "G": [4], "T": [0]}, "V"),
        # Flat column → N.
        ({"A": [1], "C": [1], "G": [1], "T": [1]}, "N"),
        # Zero-count column → N rather than a division error.
        ({"A": [0], "C": [0], "G": [0], "T": [0]}, "N"),
        # A one-site matrix: a column totalling 1 is a read base, not an empty column.
        ({"A": [1], "C": [0], "G": [0], "T": [0]}, "A"),
        # A zero column mid-matrix is N in its place; the columns after it still read.
        ({"A": [5, 0, 5], "C": [0, 0, 0], "G": [0, 0, 0], "T": [0, 0, 5]}, "ANW"),
    ],
)
def test_consensus_shapes(pfm: dict, expected: str) -> None:
    assert jaspar._consensus(pfm) == expected


@pytest.mark.parametrize(
    "pfm",
    [
        None,
        "not-a-dict",
        {"A": [1], "C": [1], "G": [1]},  # missing T
        {"A": "nope", "C": [1], "G": [1], "T": [1]},  # row not a list
        {"A": ["x"], "C": [1], "G": [1], "T": [1]},  # non-numeric entry
        {"A": [], "C": [], "G": [], "T": []},  # zero width
        {"A": [1, 1], "C": [1], "G": [1], "T": [1]},  # ragged rows
        # Counts float() reads but no count can be: json.loads gives NaN and
        # Infinity, and float() takes "nan" and "inf" (#96 equivalents review).
        {"A": [float("nan")], "C": [1], "G": [1], "T": [1]},
        {"A": ["nan"], "C": [1], "G": [1], "T": [1]},
        {"A": ["inf"], "C": [1], "G": [1], "T": [1]},
        {"A": [-1], "C": [3], "G": [0], "T": [0]},
        {"A": [1e308], "C": [1e308], "G": [0], "T": [0]},  # a column total past float range
    ],
)
def test_consensus_malformed_returns_none(pfm: object) -> None:
    """A missing consensus beats a wrong one — malformed input yields None."""
    assert jaspar._consensus(pfm) is None
    # Positive control: a well-formed one-column matrix is read.
    assert jaspar._consensus({"A": [1], "C": [1], "G": [0], "T": [0]}) == "M"


# ---------- _project ----------


def test_project_full() -> None:
    p = jaspar._project(_DETAIL)
    assert p["matrix_id"] == "MA0570.1"
    assert p["name"] == "ABF1"
    assert p["tf_class"] == ["Basic leucine zipper factors (bZIP)"]
    assert p["tf_family"] == ["Group A"]
    assert p["data_type"] == "SELEX"
    assert p["consensus"] == "ACG"
    assert p["length"] == 3
    assert p["uniprot_ids"] == ["Q9M7Q5"]
    assert p["web_url"] == "https://jaspar.elixir.no/matrix/MA0570.1/"


def test_project_sparse_record() -> None:
    """No matrix_id and no PFM → null web_url / consensus / length, not a crash."""
    p = jaspar._project({})
    assert p["web_url"] is None
    assert p["consensus"] is None
    assert p["length"] is None
    assert p["uniprot_ids"] == []
    assert p["pubmed_ids"] == []


# ---------- fetch_matrix / lookup_matrix ----------


@pytest.mark.asyncio
async def test_fetch_matrix_404_returns_none(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=_detail_url("MA9999.9"), status_code=404, json={"detail": "Not found."}
    )
    async with httpx.AsyncClient() as client:
        assert await jaspar.fetch_matrix(client, "MA9999.9") is None


@pytest.mark.asyncio
async def test_fetch_matrix_malformed_raises(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_detail_url("MA0570.1"), json=["unexpected", "list"])
    async with httpx.AsyncClient() as client:
        with pytest.raises(PlantGenomicsError, match="unexpected payload"):
            await jaspar.fetch_matrix(client, "MA0570.1")


@pytest.mark.asyncio
async def test_lookup_matrix_versioned(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_detail_url("MA0570.1"), json=_DETAIL)
    async with httpx.AsyncClient() as client:
        r = await jaspar.lookup_matrix(client, "MA0570.1")
    assert r["matrix_id"] == "MA0570.1"
    assert r["consensus"] == "ACG"
    assert r["pfm"] == _DETAIL["pfm"]
    assert r["species"] == [{"tax_id": 3702, "name": "Arabidopsis thaliana"}]


@pytest.mark.asyncio
async def test_lookup_matrix_upper_cases_the_id(httpx_mock: HTTPXMock) -> None:
    """``ma0570.1`` passed the shape check, reached JASPAR's case-sensitive
    path as typed and was answered 404, reported as "no such matrix"."""

    def _jaspar(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/matrix/MA0570.1/"):
            return httpx.Response(200, json=_DETAIL)
        return httpx.Response(404, json={"detail": "Not found."})

    httpx_mock.add_callback(_jaspar, is_reusable=True)
    async with httpx.AsyncClient() as client:
        r = await jaspar.lookup_matrix(client, "ma0570.1")
        assert r["matrix_id"] == "MA0570.1"
        assert r["consensus"] == "ACG"
        # Positive control: the id as JASPAR spells it answers the same record.
        assert (await jaspar.lookup_matrix(client, "MA0570.1")) == r
    assert [req.url.path for req in httpx_mock.get_requests()] == [
        f"{jaspar.API_PREFIX}/matrix/MA0570.1/"
    ]


@pytest.mark.asyncio
async def test_lookup_matrix_is_cached(httpx_mock: HTTPXMock) -> None:
    """A repeat fetch is served from the module cache, not a second HTTP call."""
    httpx_mock.add_response(url=_detail_url("MA0570.1"), json=_DETAIL)
    async with httpx.AsyncClient() as client:
        await jaspar.lookup_matrix(client, "MA0570.1")
        await jaspar.lookup_matrix(client, "MA0570.1")
    assert len(httpx_mock.get_requests()) == 1


@pytest.mark.asyncio
async def test_lookup_matrix_invalid_id_raises_before_network() -> None:
    """A path-traversal id is rejected before any HTTP call (no mock registered)."""
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError, match="invalid matrix id"):
            await jaspar.lookup_matrix(client, "../etc/passwd")


@pytest.mark.asyncio
async def test_lookup_matrix_unknown_versioned_id_raises(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=_detail_url("MA9999.9"), status_code=404, json={"detail": "Not found."}
    )
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError, match="no matrix with id"):
            await jaspar.lookup_matrix(client, "MA9999.9")


# ---------- unversioned id → versions/ resolution (routes around the 500 bug) ----------


@pytest.mark.asyncio
async def test_lookup_matrix_unversioned_resolves_newest(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=_versions_url("MA0570"),
        json={
            "count": 3,
            "results": [
                {"matrix_id": "MA0570.1", "version": 1},
                {"matrix_id": "MA0570.3", "version": 3},
                {"matrix_id": "MA0570.2", "version": 2},
            ],
        },
    )
    httpx_mock.add_response(url=_detail_url("MA0570.3"), json={**_DETAIL, "matrix_id": "MA0570.3"})
    async with httpx.AsyncClient() as client:
        r = await jaspar.lookup_matrix(client, "MA0570")
    assert r["matrix_id"] == "MA0570.3"


@pytest.mark.asyncio
async def test_lookup_matrix_unversioned_unknown_is_not_found(httpx_mock: HTTPXMock) -> None:
    """The upstream 500-on-unknown-base-id is never triggered: versions/ answers 200/count-0.

    Regression guard for the defect this indirection exists for — a typo'd base
    id must surface as NotFoundError, not as UpstreamUnavailableError after
    burning the retry budget.
    """
    httpx_mock.add_response(url=_versions_url("MA9999"), json={"count": 0, "results": []})
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError, match="no matrix with id"):
            await jaspar.lookup_matrix(client, "MA9999")
    # One call only: no retry storm.
    assert len(httpx_mock.get_requests()) == 1


@pytest.mark.asyncio
async def test_lookup_matrix_unversioned_malformed_versions_payload(httpx_mock: HTTPXMock) -> None:
    """A versions answer always carries its results list, empty when no version
    matches (live, 2026-09-28); one without it was read as "no matrix with id"."""
    httpx_mock.add_response(url=_versions_url("MA0570"), json={"results": "not-a-list"})
    httpx_mock.add_response(
        url=_versions_url("MA0571"),
        json={"count": 1, "results": [{"matrix_id": "MA0571.1", "version": 1}]},
    )
    httpx_mock.add_response(url=_detail_url("MA0571.1"), json={**_DETAIL, "matrix_id": "MA0571.1"})
    async with httpx.AsyncClient() as client:
        with pytest.raises(PlantGenomicsError, match="unexpected payload: no list 'results'") as e:
            await jaspar.lookup_matrix(client, "MA0570")
        assert not isinstance(e.value, NotFoundError)
        # Positive control: a versions answer with its list resolves.
        assert (await jaspar.lookup_matrix(client, "MA0571"))["matrix_id"] == "MA0571.1"


@pytest.mark.asyncio
async def test_lookup_matrix_unversioned_row_without_matrix_id(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_versions_url("MA0570"), json={"results": [{"version": 1}]})
    async with httpx.AsyncClient() as client:
        with pytest.raises(PlantGenomicsError, match="no matrix_id"):
            await jaspar.lookup_matrix(client, "MA0570")


# ---------- _search_candidates ----------


@pytest.mark.asyncio
async def test_search_candidates_filters_junk(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=_search_url("ABF1"), json={"count": 2, "results": [{"matrix_id": "MA0570.1"}, "junk"]}
    )
    async with httpx.AsyncClient() as client:
        rows = await jaspar._search_candidates(client, "ABF1", 3702)
    assert rows == [{"matrix_id": "MA0570.1"}]


@pytest.mark.asyncio
async def test_search_candidates_non_dict_payload(httpx_mock: HTTPXMock) -> None:
    """A search body that is not an object is an error, not an empty
    candidate list, and is not stored."""
    httpx_mock.add_response(url=_search_url("ABF1"), json=["unexpected"])
    httpx_mock.add_response(url=_search_url("ABF1"), json={"results": []})
    async with httpx.AsyncClient() as client:
        with pytest.raises(
            PlantGenomicsError, match="returned unexpected payload: list, not an object"
        ):
            await jaspar._search_candidates(client, "ABF1", 3702)
        # Positive control: the same search is asked again and answered.
        assert await jaspar._search_candidates(client, "ABF1", 3702) == []


@pytest.mark.asyncio
async def test_search_candidates_results_not_a_list(httpx_mock: HTTPXMock) -> None:
    """A search that matches nothing is ``{"count": 0, "results": []}`` (live,
    2026-09-28); ``results: null`` was read as that no-match."""
    httpx_mock.add_response(url=_search_url("ABF1"), json={"results": None})
    httpx_mock.add_response(url=_search_url("ABF2"), json={"count": 0, "results": []})
    async with httpx.AsyncClient() as client:
        with pytest.raises(PlantGenomicsError, match="unexpected payload: no list 'results'") as e:
            await jaspar._search_candidates(client, "ABF1", 3702)
        assert not isinstance(e.value, NotFoundError)
        # Positive control: the live no-match form is still zero candidates.
        assert await jaspar._search_candidates(client, "ABF2", 3702) == []


# ---------- lookup_locus ----------


@pytest.mark.asyncio
async def test_lookup_locus_confirmed_motif(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(uniprot, "lookup_locus", _fake_uniprot("Q9M7Q5"))
    httpx_mock.add_response(url=_search_url("ABF1"), json={"results": [{"matrix_id": "MA0570.1"}]})
    httpx_mock.add_response(url=_detail_url("MA0570.1"), json=_DETAIL)
    async with httpx.AsyncClient() as client:
        r = await jaspar.lookup_locus(client, "AT1G49720")
    assert r["locus"] == "AT1G49720"
    assert r["accession"] == "Q9M7Q5"
    assert r["tax_id"] == 3702
    assert r["gene_names_searched"] == ["ABF1"]
    assert r["found"] is True
    assert r["motif_count"] == 1
    assert r["truncated"] is False
    assert r["motifs"][0]["matrix_id"] == "MA0570.1"
    assert r["name_only_matches"] == []


@pytest.mark.asyncio
async def test_lookup_locus_quarantines_other_gene(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The load-bearing behaviour: a fuzzy name hit for a DIFFERENT gene never
    lands in ``motifs``.

    Mirrors the live case ``?search=CCA1&tax_id=3702`` → MA1187.1 (RVE4).
    """
    monkeypatch.setattr(uniprot, "lookup_locus", _fake_uniprot("P92973", genes=["CCA1"]))
    httpx_mock.add_response(
        url=_search_url("CCA1"),
        json={"results": [{"matrix_id": "MA0972.1"}, {"matrix_id": "MA1187.1"}]},
    )
    httpx_mock.add_response(
        url=_detail_url("MA0972.1"),
        json={**_DETAIL, "matrix_id": "MA0972.1", "name": "CCA1", "uniprot_ids": ["P92973"]},
    )
    httpx_mock.add_response(
        url=_detail_url("MA1187.1"),
        json={**_DETAIL, "matrix_id": "MA1187.1", "name": "RVE4", "uniprot_ids": ["Q6R0G4"]},
    )
    async with httpx.AsyncClient() as client:
        r = await jaspar.lookup_locus(client, "AT2G46830")
    assert [m["matrix_id"] for m in r["motifs"]] == ["MA0972.1"]
    assert r["motif_count"] == 1
    assert r["name_only_matches"] == [
        {"matrix_id": "MA1187.1", "name": "RVE4", "uniprot_ids": ["Q6R0G4"]}
    ]


@pytest.mark.asyncio
async def test_lookup_locus_no_candidates(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A non-TF gene: search matches nothing → found=False, not an error."""
    monkeypatch.setattr(uniprot, "lookup_locus", _fake_uniprot("Q93V56", genes=["PPA1"]))
    httpx_mock.add_response(url=_search_url("PPA1"), json={"count": 0, "results": []})
    async with httpx.AsyncClient() as client:
        r = await jaspar.lookup_locus(client, "AT1G01050")
    assert r["found"] is False
    assert r["motifs"] == []
    assert r["motif_count"] == 0
    assert r["gene_names_searched"] == ["PPA1"]


@pytest.mark.asyncio
async def test_lookup_locus_no_gene_names(monkeypatch: pytest.MonkeyPatch) -> None:
    """No gene symbol → JASPAR's name index has no key; empty result, no HTTP."""
    monkeypatch.setattr(uniprot, "lookup_locus", _fake_uniprot("A0A123", genes=[]))
    async with httpx.AsyncClient() as client:
        r = await jaspar.lookup_locus(client, "AT1G01010")
    assert r["found"] is False
    assert r["gene_names_searched"] == []


@pytest.mark.asyncio
async def test_lookup_locus_falls_back_to_registry_taxid(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A UniProt record with no taxonId falls back to the organism registry."""
    monkeypatch.setattr(uniprot, "lookup_locus", _fake_uniprot("Q9M7Q5", taxon=None))
    httpx_mock.add_response(url=_search_url("ABF1"), json={"results": []})
    async with httpx.AsyncClient() as client:
        r = await jaspar.lookup_locus(client, "AT1G49720", organism="arabidopsis_thaliana")
    assert r["tax_id"] == 3702


@pytest.mark.asyncio
async def test_lookup_locus_dedupes_across_gene_names(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two symbols hitting the same matrix fetch its detail once."""
    monkeypatch.setattr(uniprot, "lookup_locus", _fake_uniprot("Q9M7Q5", genes=["ABF1", "BZIP35"]))
    httpx_mock.add_response(url=_search_url("ABF1"), json={"results": [{"matrix_id": "MA0570.1"}]})
    httpx_mock.add_response(
        url=_search_url("BZIP35"), json={"results": [{"matrix_id": "MA0570.1"}]}
    )
    httpx_mock.add_response(url=_detail_url("MA0570.1"), json=_DETAIL)
    async with httpx.AsyncClient() as client:
        r = await jaspar.lookup_locus(client, "AT1G49720")
    assert r["motif_count"] == 1
    assert len(httpx_mock.get_requests()) == 3  # 2 searches + 1 detail


@pytest.mark.asyncio
async def test_lookup_locus_skips_vanished_detail(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A candidate whose detail 404s is dropped rather than failing the call."""
    monkeypatch.setattr(uniprot, "lookup_locus", _fake_uniprot("Q9M7Q5"))
    httpx_mock.add_response(url=_search_url("ABF1"), json={"results": [{"matrix_id": "MA0570.9"}]})
    httpx_mock.add_response(
        url=_detail_url("MA0570.9"), status_code=404, json={"detail": "Not found."}
    )
    async with httpx.AsyncClient() as client:
        r = await jaspar.lookup_locus(client, "AT1G49720")
    assert r["found"] is False
    assert r["name_only_matches"] == []


@pytest.mark.asyncio
async def test_lookup_locus_truncates(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(jaspar, "MAX_MOTIFS", 1)
    monkeypatch.setattr(uniprot, "lookup_locus", _fake_uniprot("Q9M7Q5"))
    httpx_mock.add_response(
        url=_search_url("ABF1"),
        json={"results": [{"matrix_id": "MA0570.1"}, {"matrix_id": "MA0570.2"}]},
    )
    httpx_mock.add_response(url=_detail_url("MA0570.1"), json=_DETAIL)
    httpx_mock.add_response(url=_detail_url("MA0570.2"), json={**_DETAIL, "matrix_id": "MA0570.2"})
    async with httpx.AsyncClient() as client:
        r = await jaspar.lookup_locus(client, "AT1G49720")
    assert r["motif_count"] == 2
    assert r["truncated"] is True
    assert len(r["motifs"]) == 1


@pytest.mark.asyncio
async def test_lookup_locus_checks_likely_candidates_first_and_counts_the_rest(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fuzzy name can match more matrices than are identity-checked (live:
    ``?search=ERF1&tax_id=3702`` has 28, ``CO`` 1,149). Only the first page in
    JASPAR's order was checked, so the gene's own matrices past it gave
    ``found=False`` with nothing saying the check was partial. Now every search
    page is read, exact-name matches and their other versions (a newer version
    can be renamed) are checked first, and the unchecked rest is counted.
    Positive control: other-gene matrices that were checked stay name-only."""
    import re

    monkeypatch.setattr(uniprot, "lookup_locus", _fake_uniprot("Q8LDC8", genes=["ERF1"]))
    base = re.escape(f"{jaspar.BASE_URL}{jaspar.API_PREFIX}/matrix/?search=ERF1&tax_id=3702")
    others = [
        {"matrix_id": f"MA9{i:03d}.1", "name": f"ERF{i:03d}", "base_id": f"MA9{i:03d}"}
        for i in range(1, 29)
    ]
    own = [
        {"matrix_id": "MA0567.2", "name": "ERF1", "base_id": "MA0567"},
        {"matrix_id": "MA0567.3", "name": "ERF092", "base_id": "MA0567"},  # renamed version
    ]
    rows = others + own  # the gene's own matrices are 29th and 30th
    next_url = f"{jaspar.BASE_URL}{jaspar.API_PREFIX}/matrix/?page=2&search=ERF1"
    httpx_mock.add_response(
        url=re.compile(base + r"&page_size=\d+$"),
        json={"count": 30, "next": next_url, "results": rows[:25]},
    )
    httpx_mock.add_response(
        url=re.compile(base + r"&page_size=\d+&page=2$"),
        json={"count": 30, "next": None, "results": rows[25:]},
        is_optional=True,
    )
    for row in others:
        httpx_mock.add_response(
            url=_detail_url(row["matrix_id"]),
            json={**_DETAIL, **row, "uniprot_ids": ["P00001"]},
            is_optional=True,
        )
    for row in own:
        httpx_mock.add_response(
            url=_detail_url(row["matrix_id"]),
            json={**_DETAIL, **row, "uniprot_ids": ["Q8LDC8"]},
            is_optional=True,
        )
    async with httpx.AsyncClient() as client:
        r = await jaspar.lookup_locus(client, "AT3G23240")
    assert r["found"] is True, r["motifs"]
    assert [m["matrix_id"] for m in r["motifs"]] == ["MA0567.2", "MA0567.3"]
    assert r["unchecked_candidates"] == 30 - jaspar.MAX_CANDIDATES
    assert len(r["name_only_matches"]) == jaspar.MAX_CANDIDATES - 2
    assert all(n["uniprot_ids"] == ["P00001"] for n in r["name_only_matches"])


@pytest.mark.asyncio
async def test_lookup_locus_says_when_found_false_is_partial(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With more candidates than are checked and none confirmed, ``found=False``
    carries the unchecked count; a complete check reports 0 (positive control)."""
    import re

    search = re.compile(
        re.escape(f"{jaspar.BASE_URL}{jaspar.API_PREFIX}/matrix/?search=ABF1&tax_id=3702")
        + r"&page_size=\d+$"
    )
    monkeypatch.setattr(jaspar, "MAX_CANDIDATES", 1)
    monkeypatch.setattr(uniprot, "lookup_locus", _fake_uniprot("Q9M7Q5"))
    httpx_mock.add_response(
        url=search,
        json={"results": [{"matrix_id": "MA9001.1"}, {"matrix_id": "MA9002.1"}]},
    )
    httpx_mock.add_response(
        url=_detail_url("MA9001.1"), json={**_DETAIL, "matrix_id": "MA9001.1", "uniprot_ids": []}
    )
    async with httpx.AsyncClient() as client:
        r = await jaspar.lookup_locus(client, "AT1G49720")
    assert r["found"] is False
    assert r["unchecked_candidates"] == 1
    monkeypatch.setattr(jaspar, "MAX_CANDIDATES", 2)
    jaspar._CACHE.clear()
    httpx_mock.add_response(
        url=search,
        json={"results": [{"matrix_id": "MA9001.1"}, {"matrix_id": "MA9002.1"}]},
    )
    httpx_mock.add_response(
        url=_detail_url("MA9001.1"), json={**_DETAIL, "matrix_id": "MA9001.1", "uniprot_ids": []}
    )
    httpx_mock.add_response(
        url=_detail_url("MA9002.1"), json={**_DETAIL, "matrix_id": "MA9002.1", "uniprot_ids": []}
    )
    async with httpx.AsyncClient() as client:
        r = await jaspar.lookup_locus(client, "AT1G49720")
    assert r["found"] is False
    assert r["unchecked_candidates"] == 0


@pytest.mark.asyncio
async def test_search_page_naming_a_next_page_with_no_rows_raises(httpx_mock: HTTPXMock) -> None:
    """Paging stops on a missing ``next``; a page that names one but holds no
    rows would loop on nothing, so it is an upstream fault. Positive control: a
    last page without ``next`` returns the rows read so far."""
    httpx_mock.add_response(url=_search_url("ERF1"), json={"count": 5, "next": "x", "results": []})
    async with httpx.AsyncClient() as client:
        with pytest.raises(PlantGenomicsError, match="named a next page but held no rows"):
            await jaspar._search_candidates(client, "ERF1", 3702)
    httpx_mock.add_response(
        url=_search_url("ERF2"), json={"count": 1, "next": None, "results": [{"matrix_id": "M"}]}
    )
    async with httpx.AsyncClient() as client:
        assert await jaspar._search_candidates(client, "ERF2", 3702) == [{"matrix_id": "M"}]


@pytest.mark.asyncio
async def test_lookup_locus_bad_locus_raises_before_network() -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError, match="invalid locus"):
            await jaspar.lookup_locus(client, "AT1G49720/x")


@pytest.mark.asyncio
async def test_lookup_locus_unresolvable_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(uniprot, "lookup_locus", _fake_uniprot(None))
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError):
            await jaspar.lookup_locus(client, "NOSUCHLOCUS")


# ---------- live integration (real-execution check) ----------


@live_only
@pytest.mark.asyncio
async def test_live_abf1_binds_the_g_box() -> None:
    """AT1G49720 (ABF1) must yield a CACGTG-containing consensus — the G-box/ABRE core."""
    async with httpx.AsyncClient() as client:
        r = await jaspar.lookup_locus(client, "AT1G49720")
    assert r["found"] is True
    assert any("CACGTG" in (m["consensus"] or "") for m in r["motifs"])
    assert all("Q9M7Q5" in m["uniprot_ids"] for m in r["motifs"])


@live_only
@pytest.mark.asyncio
async def test_live_cca1_quarantines_fuzzy_hits() -> None:
    """CCA1's search returns other genes' profiles; only P92973 may reach `motifs`."""
    async with httpx.AsyncClient() as client:
        r = await jaspar.lookup_locus(client, "AT2G46830")
    assert all("P92973" in m["uniprot_ids"] for m in r["motifs"])
    assert r["name_only_matches"], "expected JASPAR's fuzzy search to surface other genes"


@live_only
@pytest.mark.asyncio
async def test_live_non_tf_is_graceful() -> None:
    async with httpx.AsyncClient() as client:
        r = await jaspar.lookup_locus(client, "AT1G01050")
    assert r["found"] is False


@live_only
@pytest.mark.asyncio
async def test_live_unknown_base_id_is_not_found_not_outage() -> None:
    """Guards the upstream 500-on-unknown-base-id defect end to end."""
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError):
            await jaspar.lookup_matrix(client, "MA9999")


@live_only
@pytest.mark.asyncio
async def test_live_search_rows_carry_name_and_base_id() -> None:
    """``_check_order`` ranks lean search rows by ``name`` and ``base_id``; the
    unit tests supply those fields themselves, so only a live row can show the
    list endpoint sends them. If it stopped, the ordering would quietly fall
    back to JASPAR's order. ERF3's renamed version (MA1005.3, "ERF082") must
    share its base with the exact-name rows, which is what ranks it early."""
    async with httpx.AsyncClient() as client:
        rows = await jaspar._search_candidates(client, "ERF3", 3702)
    assert rows
    assert all(isinstance(r.get("name"), str) and isinstance(r.get("base_id"), str) for r in rows)
    by_id = {r["matrix_id"]: r for r in rows}
    assert by_id["MA1005.1"]["name"] == "ERF3"
    assert by_id["MA1005.3"]["name"] != "ERF3"
    assert by_id["MA1005.3"]["base_id"] == by_id["MA1005.1"]["base_id"]
    ordered = [r["matrix_id"] for r in jaspar._check_order(rows, ["ERF3"])]
    assert set(ordered[:3]) == {"MA1005.1", "MA1005.2", "MA1005.3"}


@live_only
@pytest.mark.asyncio
async def test_live_check_cap_is_reported() -> None:
    """``CO`` matches over a thousand plant matrices: at most ``MAX_CANDIDATES``
    are checked and the rest are counted, so ``found=False`` reads as partial.
    Positive control: ERF3 finds its renamed version with nothing unchecked."""
    async with httpx.AsyncClient() as client:
        co = await jaspar.lookup_locus(client, "AT5G15840")
        erf3 = await jaspar.lookup_locus(client, "AT1G50640")
    checked = len(co["motifs"]) + len(co["name_only_matches"])
    assert checked <= jaspar.MAX_CANDIDATES
    assert co["unchecked_candidates"] > 0
    assert "MA1005.3" in [m["matrix_id"] for m in erf3["motifs"]]
    assert erf3["unchecked_candidates"] == 0


# ---------- negative caching + version ordering (audit 2026-07-22, M2 / L2) ----------


@pytest.mark.asyncio
async def test_404_is_cached_so_a_repeat_fetch_stays_off_the_wire(
    httpx_mock: HTTPXMock,
) -> None:
    """One mock, two calls: a second request would fail as unexpected."""
    httpx_mock.add_response(
        url=_detail_url("MA9999.9"), status_code=404, json={"detail": "Not found."}
    )
    async with httpx.AsyncClient() as client:
        assert await jaspar.fetch_matrix(client, "MA9999.9") is None
        assert await jaspar.fetch_matrix(client, "MA9999.9") is None
    assert len(httpx_mock.get_requests()) == 1


@pytest.mark.asyncio
async def test_unversioned_resolution_orders_versions_numerically(
    httpx_mock: HTTPXMock,
) -> None:
    """Version 10 must beat version 9 even when upstream sends them as strings.

    A lexicographic compare would pick "9" and silently resolve the id to a
    stale matrix — wrong data, no error.
    """
    httpx_mock.add_response(
        url=_versions_url("MA0570"),
        json={
            "count": 2,
            "results": [
                {"matrix_id": "MA0570.10", "version": "10"},
                {"matrix_id": "MA0570.9", "version": "9"},
            ],
        },
    )
    httpx_mock.add_response(
        url=_detail_url("MA0570.10"), json={**_DETAIL, "matrix_id": "MA0570.10"}
    )
    async with httpx.AsyncClient() as client:
        r = await jaspar.lookup_matrix(client, "MA0570")
    assert r["matrix_id"] == "MA0570.10"


def test_version_key_tolerates_unparseable_values() -> None:
    """A malformed row sorts lowest instead of raising and sinking the lookup."""
    assert jaspar._version_key({"version": "not-a-number"}) == 0
    assert jaspar._version_key({}) == 0
    assert jaspar._version_key({"version": 3}) == 3
