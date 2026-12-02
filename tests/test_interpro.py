"""Tests for the InterPro protein-domain backend.

Two tiers (mirrors the alphafold / quickgo pattern):
  1. Unit tests with mocked HTTP via pytest-httpx. ``lookup_by_uniprot`` is
     tested against a mocked paginated ``/entry/all/protein/uniprot`` endpoint
     (incl. a ``next`` page follow + cap); ``lookup_locus`` is tested with
     ``uniprot.lookup_locus`` monkeypatched.
  2. Live integration tests gated by PLANT_GENOMICS_MCP_LIVE=1.
"""

from __future__ import annotations

import os
from typing import Any

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import _http, interpro, uniprot
from plant_genomics_mcp.errors import NotFoundError, PlantGenomicsError, UpstreamUnavailableError

LIVE = os.environ.get("PLANT_GENOMICS_MCP_LIVE") == "1"
live_only = pytest.mark.skipif(not LIVE, reason="set PLANT_GENOMICS_MCP_LIVE=1 to run")

_URL = f"{interpro.BASE_URL}/interpro/api/entry/all/protein/uniprot/Q9SZ92/"


def _row(
    accession: str, name: str, db: str, typ: str, integrated: str | None, start: int, end: int
):
    return {
        "metadata": {
            "accession": accession,
            "name": name,
            "source_database": db,
            "type": typ,
            "integrated": integrated,
            "go_terms": None,
        },
        "proteins": [{"entry_protein_locations": [{"fragments": [{"start": start, "end": end}]}]}],
    }


_PAGE = {
    "count": 2,
    "next": None,
    "previous": None,
    "results": [
        _row("PF01633", "Choline kinase", "pfam", "domain", "IPR002575", 40, 300),
        _row("cd05157", "Ethanolamine kinase", "cdd", "domain", None, 38, 336),
    ],
}


def _fake_uniprot(acc: str | None):
    async def _lookup(client, locus, organism="arabidopsis"):  # noqa: ANN001, ARG001
        if acc is None:
            raise NotFoundError(f"no UniProt entry for {locus!r}")
        return {"primaryAccession": acc, "uniProtkbId": "CK3_ARATH"}

    return _lookup


# ---------- mocked unit tests: lookup_by_uniprot ----------


@pytest.mark.asyncio
async def test_lookup_by_uniprot_full(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_URL, json=_PAGE)
    async with httpx.AsyncClient() as client:
        r = await interpro.lookup_by_uniprot(client, "Q9SZ92")
    assert r["found"] is True
    assert r["accession"] == "Q9SZ92"
    assert r["domain_count"] == 2
    assert len(r["domains"]) == 2
    first = r["domains"][0]
    assert first["accession"] == "PF01633"
    assert first["name"] == "Choline kinase"
    assert first["source_database"] == "pfam"
    assert first["type"] == "domain"
    assert first["interpro"] == "IPR002575"
    assert first["locations"] == [{"start": 40, "end": 300}]
    assert r["count_by_type"] == {"domain": 2}
    assert r["truncated"] is False  # count == returned


@pytest.mark.asyncio
async def test_lookup_by_uniprot_empty_is_found_true(httpx_mock: HTTPXMock) -> None:
    """A protein with no annotated domains → found=True, empty list (not error).

    Audit 2026-09-22 M4: this used to mock ``200 {"count": 0, ...}``, a body
    InterPro never sends, so it passed while the real answer failed. InterPro
    says "no entries" with HTTP 204, an empty body and its release header
    (live 2026-09-22, .../protein/uniprot/A0A0A0A0A0/)."""
    httpx_mock.add_response(
        url=_URL,
        status_code=204,
        content=b"",
        headers={"content-type": "application/json", "InterPro-Version": "110.0"},
    )
    async with httpx.AsyncClient() as client:
        r = await interpro.lookup_by_uniprot(client, "Q9SZ92")
    assert r["found"] is True
    assert r["domain_count"] == 0
    assert r["domains"] == []
    assert r["count_by_type"] == {}
    assert r["upstream_version"] == "110.0"


@pytest.mark.asyncio
async def test_a_204_is_an_answer_only_where_the_caller_says_so(httpx_mock: HTTPXMock) -> None:
    """The opt-in is scoped: for any other upstream a 204 stays an error, since
    its caller would parse an empty body. Positive control: InterPro's opt-in."""
    from plant_genomics_mcp import _http

    httpx_mock.add_response(url="https://example.org/x", status_code=204, is_reusable=True)
    async with httpx.AsyncClient() as client:
        with pytest.raises(PlantGenomicsError, match="HTTP 204"):
            await _http.request_with_retry(client, "GET", "https://example.org/x", service="x")
        resp = await _http.request_with_retry(
            client, "GET", "https://example.org/x", service="x", no_content_ok=True
        )
    assert resp.status_code == 204


@pytest.mark.asyncio
async def test_lookup_by_uniprot_follows_next_page(httpx_mock: HTTPXMock) -> None:
    """Pagination: a `next` URL is followed and results are concatenated."""
    page2_url = f"{interpro.BASE_URL}/interpro/api/entry/all/protein/uniprot/Q9SZ92/?page=2"
    page1 = {
        "count": 3,
        "next": page2_url,
        "previous": None,
        "results": [_row("PF01633", "Choline kinase", "pfam", "domain", "IPR002575", 40, 300)],
    }
    page2 = {
        "count": 3,
        "next": None,
        "previous": None,
        "results": [
            _row("G3DSA:3.30", "Kinase-like", "cathgene3d", "homologous_superfamily", None, 1, 340),
            _row("PTHR100", "Choline/ethanolamine kinase", "panther", "family", None, 1, 346),
        ],
    }
    httpx_mock.add_response(url=_URL, json=page1)
    httpx_mock.add_response(url=page2_url, json=page2)
    async with httpx.AsyncClient() as client:
        r = await interpro.lookup_by_uniprot(client, "Q9SZ92")
    assert len(r["domains"]) == 3
    assert r["count_by_type"] == {"domain": 1, "homologous_superfamily": 1, "family": 1}
    assert r["truncated"] is False


@pytest.mark.asyncio
async def test_lookup_by_uniprot_page_cap_truncates(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MAX_PAGES bounds the request count; domain_count keeps the true total and
    truncated flags the cap (audit L1/T2)."""
    monkeypatch.setattr(interpro, "MAX_PAGES", 1)
    page1 = {
        "count": 5,
        "next": f"{interpro.BASE_URL}/interpro/api/entry/all/protein/uniprot/Q9SZ92/?page=2",
        "previous": None,
        "results": [_row("PF01633", "Choline kinase", "pfam", "domain", "IPR002575", 40, 300)],
    }
    # Only page 1 is mocked — if the cap were ignored, the page-2 fetch would
    # fail the test with an unmocked request.
    httpx_mock.add_response(url=_URL, json=page1)
    async with httpx.AsyncClient() as client:
        r = await interpro.lookup_by_uniprot(client, "Q9SZ92")
    assert r["domain_count"] == 5
    assert len(r["domains"]) == 1
    assert r["truncated"] is True


@pytest.mark.asyncio
async def test_lookup_by_uniprot_malformed_raises(httpx_mock: HTTPXMock) -> None:
    """Positive control, same request and cache: the well-formed answer that
    follows the two refused ones is served, so neither was stored."""
    httpx_mock.add_response(url=_URL, json=["not", "a", "dict"])
    httpx_mock.add_response(url=_URL, json=["not", "a", "dict"])
    httpx_mock.add_response(url=_URL, json=_PAGE)
    async with httpx.AsyncClient() as client:
        with pytest.raises(
            UpstreamUnavailableError,
            match=r"answered 200 twice without a readable result \(list, not an object\)",
        ):
            await interpro.lookup_by_uniprot(client, "Q9SZ92")
        assert len(httpx_mock.get_requests(url=_URL)) == 2
        r = await interpro.lookup_by_uniprot(client, "Q9SZ92")
    assert r["domains"][0]["accession"] == "PF01633"
    assert len(httpx_mock.get_requests(url=_URL)) == 3


# InterPro's answer when its database is overloaded (MySQL 1040, "too many
# connections"), verbatim from live 404s and 200s on 2026-09-28.
_OVERLOADED = {"Error": 1040}


async def _no_sleep(_seconds: float) -> None:
    pass


@pytest.mark.asyncio
async def test_an_overloaded_404_is_an_outage_not_a_missing_protein(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """InterPro answers an absent protein with 204; its 404 ``{"Error":1040}``
    was read as NotFoundError, telling a caller the protein had no record."""
    monkeypatch.setattr(_http.asyncio, "sleep", _no_sleep)
    for _ in range(3):
        httpx_mock.add_response(url=_URL, status_code=404, json=_OVERLOADED)
    httpx_mock.add_response(url=_URL, json=_PAGE)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError, match=r"HTTP 404: \{\"Error\":1040\}"):
            await interpro.lookup_by_uniprot(client, "Q9SZ92")
        # Positive control, same cache: once InterPro answers, so does the call.
        r = await interpro.lookup_by_uniprot(client, "Q9SZ92")
    assert (r["found"], r["domain_count"]) == (True, 2)
    assert len(httpx_mock.get_requests(url=_URL)) == 4


@pytest.mark.asyncio
async def test_an_overloaded_200_is_asked_again_and_never_stored(httpx_mock: HTTPXMock) -> None:
    """The same answer on a 200 was stored before its missing count was read,
    so the call failed for the whole TTL without asking InterPro again."""
    for _ in range(2):
        httpx_mock.add_response(url=_URL, json=_OVERLOADED)
    httpx_mock.add_response(url=_URL, json=_PAGE)
    async with httpx.AsyncClient() as client:
        with pytest.raises(
            UpstreamUnavailableError,
            match=r"answered 200 twice without a readable result "
            r"\(no integer 'count' in \{'Error': 1040\}\)",
        ):
            await interpro.lookup_by_uniprot(client, "Q9SZ92")
        r = await interpro.lookup_by_uniprot(client, "Q9SZ92")
        assert (r["found"], r["domain_count"]) == (True, 2)
        assert len(httpx_mock.get_requests(url=_URL)) == 3

        # One overloaded answer then a page: the second ask answers the call.
        other = _URL.replace("Q9SZ92", "Q0WV96")
        httpx_mock.add_response(url=other, json=_OVERLOADED)
        httpx_mock.add_response(url=other, json=_PAGE)
        r = await interpro.lookup_by_uniprot(client, "Q0WV96")
    assert (r["found"], r["domain_count"]) == (True, 2)
    assert len(httpx_mock.get_requests(url=other)) == 2


# ---------- mocked unit tests: lookup_locus (uniprot monkeypatched) ----------


@pytest.mark.asyncio
async def test_lookup_locus_wraps_with_locus(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(uniprot, "lookup_locus", _fake_uniprot("Q9SZ92"))
    httpx_mock.add_response(url=_URL, json=_PAGE)
    async with httpx.AsyncClient() as client:
        r = await interpro.lookup_locus(client, "AT4G09760", "arabidopsis")
    assert r["locus"] == "AT4G09760"
    assert r["accession"] == "Q9SZ92"
    assert r["domain_count"] == 2


@pytest.mark.asyncio
async def test_lookup_locus_unresolvable_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(uniprot, "lookup_locus", _fake_uniprot(None))
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError):
            await interpro.lookup_locus(client, "NOSUCHLOCUS", "arabidopsis")


# ---------- live integration (real-execution check) ----------


@live_only
@pytest.mark.asyncio
async def test_live_arabidopsis_has_domains() -> None:
    """Real InterPro call — AT4G09760 (Q9SZ92) has ≥1 domain incl. a pfam row."""
    async with httpx.AsyncClient() as client:
        r = await interpro.lookup_locus(client, "AT4G09760", "arabidopsis")
    assert r["found"] is True
    assert r["domain_count"] >= 1
    assert any(d["source_database"] == "pfam" for d in r["domains"])


@pytest.mark.asyncio
async def test_upstream_version_survives_a_cache_hit(httpx_mock: HTTPXMock) -> None:
    """The warm path must report the release it was fetched under.

    This is the regression worth guarding: cache the payload but not the
    header, and the SAME query reports 109.0 when cold and null when warm —
    the same answer described two different ways depending on timing. Only one
    HTTP response is mocked, so the second call is served from cache.
    """
    interpro._CACHE.clear()
    httpx_mock.add_response(
        url=("https://www.ebi.ac.uk/interpro/api/entry/all/protein/uniprot/Q0WV96/"),
        json={"count": 0, "results": [], "next": None},
        headers={"InterPro-Version": "109.0"},
    )
    async with httpx.AsyncClient() as client:
        cold = await interpro.lookup_by_uniprot(client, "Q0WV96")
        warm = await interpro.lookup_by_uniprot(client, "Q0WV96")

    assert cold["upstream_version"] == "109.0"
    assert warm["upstream_version"] == "109.0", "cache hit dropped the release"
    assert len(httpx_mock.get_requests()) == 1, "second call was not served from cache"


@pytest.mark.asyncio
async def test_upstream_version_is_none_when_interpro_states_none(
    httpx_mock: HTTPXMock,
) -> None:
    """Positive control for the negative: absence is reported honestly."""
    interpro._CACHE.clear()
    httpx_mock.add_response(
        url=("https://www.ebi.ac.uk/interpro/api/entry/all/protein/uniprot/Q0WV97/"),
        json={"count": 0, "results": [], "next": None},
    )
    async with httpx.AsyncClient() as client:
        r = await interpro.lookup_by_uniprot(client, "Q0WV97")
    assert r["upstream_version"] is None


# ---------- #96 mutation survivors: the page cap and the tool path ----------


@pytest.mark.asyncio
async def test_the_page_cap_is_the_number_of_pages_fetched(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """At MAX_PAGES=1 a page counter stuck at 1, or one counting two a page,
    still fetches one page; at 3 either fetches a different number."""
    monkeypatch.setattr(interpro, "MAX_PAGES", 3)
    urls = [_URL] + [f"{_URL}?page={n}" for n in range(2, 6)]
    for n in range(3):
        httpx_mock.add_response(
            url=urls[n],
            json={
                "count": 5,
                "next": urls[n + 1],
                "previous": urls[n - 1] if n else None,
                "results": [_row(f"PF0000{n}", f"d{n}", "pfam", "domain", None, 1, 10)],
            },
        )
    async with httpx.AsyncClient() as client:
        r = await interpro.lookup_by_uniprot(client, "Q9SZ92")
    assert [str(req.url) for req in httpx_mock.get_requests()] == urls[:3]
    assert [d["accession"] for d in r["domains"]] == ["PF00000", "PF00001", "PF00002"]
    assert (r["domain_count"], r["truncated"]) == (5, True)


@pytest.mark.asyncio
async def test_the_locus_and_organism_reach_uniprot_as_given(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[object, ...]] = []

    async def _lookup(client, locus, organism="arabidopsis_thaliana"):  # noqa: ANN001
        calls.append((client, locus, organism))
        return {"primaryAccession": "Q9SZ92"}

    monkeypatch.setattr(uniprot, "lookup_locus", _lookup)
    httpx_mock.add_response(url=_URL, json=_PAGE)
    async with httpx.AsyncClient() as client:
        r = await interpro.lookup_locus(client, "Os01g0100100", organism="oryza_sativa")
        assert calls == [(client, "Os01g0100100", "oryza_sativa")]
    assert (r["locus"], r["accession"], r["found"]) == ("Os01g0100100", "Q9SZ92", True)


@pytest.mark.asyncio
async def test_an_invalid_locus_is_refused_in_interpro_s_name(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(uniprot, "lookup_locus", _fake_uniprot("Q9SZ92"))
    httpx_mock.add_response(url=_URL, json=_PAGE)
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError, match=r"InterPro: invalid locus 'AT1G01010/x'"):
            await interpro.lookup_locus(client, "AT1G01010/x")
        # Positive control: a valid locus goes through.
        assert (await interpro.lookup_locus(client, "AT4G09760"))["found"] is True


# Q9SZ92's cd05157 row, verbatim (live, 2026-09-28).
_LIVE_ROW: dict[str, Any] = {
    "metadata": {
        "accession": "cd05157",
        "name": "Euykaryotic Ethanolamine kinase",
        "source_database": "cdd",
        "type": "domain",
        "integrated": None,
        "member_databases": None,
        "go_terms": None,
    },
    "proteins": [
        {
            "accession": "q9sz92",
            "protein_length": 346,
            "source_database": "reviewed",
            "organism": "3702",
            "in_alphafold": True,
            "entry_protein_locations": [
                {
                    "fragments": [{"start": 38, "end": 336, "dc-status": "CONTINUOUS"}],
                    "representative": False,
                    "model": "cd05157",
                    "score": 0,
                }
            ],
        }
    ],
}

# A page whose rows are not all objects, or that has no row list (#96): the
# reader skipped such a row, so the answer held fewer domains than the page
# sent, and a page without ``results`` read as a protein with none.
_BAD_PAGES = {
    "a row that is not an object": (
        {"count": 2, "next": None, "previous": None, "results": [_LIVE_ROW, "x"]},
        "'results': row 1 is str, not an object",
    ),
    "no row list": ({"count": 2, "next": None}, "'results': NoneType, not a list"),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(_BAD_PAGES))
async def test_a_page_with_unreadable_rows_is_refused_not_shortened(
    httpx_mock: HTTPXMock, case: str
) -> None:
    """Refused after one more ask and never stored. Positive control, same
    cache: the verbatim live row is then answered."""
    bad, problem = _BAD_PAGES[case]
    httpx_mock.add_response(url=_URL, json=bad)
    httpx_mock.add_response(url=_URL, json=bad)
    httpx_mock.add_response(
        url=_URL, json={"count": 1, "next": None, "previous": None, "results": [_LIVE_ROW]}
    )
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as err:
            await interpro.lookup_by_uniprot(client, "Q9SZ92")
        assert str(err.value) == (
            "[UpstreamUnavailableError] InterPro entry/protein answered 200 twice without "
            f"a readable result ({problem}); this is not a count of zero"
        )
        r = await interpro.lookup_by_uniprot(client, "Q9SZ92")
    assert [(d["accession"], d["locations"]) for d in r["domains"]] == [
        ("cd05157", [{"start": 38, "end": 336}])
    ]
    assert len(httpx_mock.get_requests()) == 3


@pytest.mark.asyncio
async def test_a_next_link_off_the_interpro_api_is_not_followed(httpx_mock: HTTPXMock) -> None:
    """``next`` is fetched as given, so a page naming another host (or scheme)
    would send the next request there and merge its rows into the answer.
    Such a page is unreadable: asked once more, then an outage, and the foreign
    URL is never requested. Positive control: a ``next`` on InterPro's own API
    is followed and its rows merged."""
    foreign = {**_PAGE, "next": "http://evil.example/steal"}
    httpx_mock.add_response(url=_URL, json=foreign)
    httpx_mock.add_response(url=_URL, json=foreign)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError, match="next"):
            await interpro.lookup_by_uniprot(client, "Q9SZ92")
    assert not httpx_mock.get_requests(url="http://evil.example/steal")

    other = f"{interpro.BASE_URL}/interpro/api/entry/all/protein/uniprot/Q9SZ93/"
    own_next = f"{other}?page=2"
    httpx_mock.add_response(url=other, json={**_PAGE, "count": 4, "next": own_next})
    httpx_mock.add_response(url=own_next, json={**_PAGE, "count": 4})
    async with httpx.AsyncClient() as client:
        r = await interpro.lookup_by_uniprot(client, "Q9SZ93")
    assert r["domain_count"] == 4
    assert len(r["domains"]) == 4
