"""OrthoDB behavior surviving mutants showed no test observed (#96).

mutmut 3.8.1 over ``plant_genomics_mcp.orthodb``, re-run locally 2026-12-04:
the target-organism answer's ``found``, paging and cursor, the member fields,
a gene row that is not an object, a 403 rate refusal, a group answer that is
not an object and the edges of the shared-match refusal could each change
with every test green.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import _http, orthodb
from plant_genomics_mcp.errors import (
    InvalidArguments,
    NotFoundError,
    PlantGenomicsError,
    UpstreamUnavailableError,
)
from tests.test_orthodb import (
    _GID,
    _GROUP,
    _GROUP_URL,
    _ORTHO,
    _ORTHO_URL,
    _SEARCH_URL,
    _ortho_with,
)

_ONE = {"status": "ok", "count": "1", "data": [_GID]}


def _mock(httpx_mock: HTTPXMock, ortho: dict[str, Any]) -> None:
    httpx_mock.add_response(url=_SEARCH_URL, json=_ONE)
    httpx_mock.add_response(url=_GROUP_URL, json=_GROUP)
    httpx_mock.add_response(url=_ORTHO_URL, json=ortho)


@pytest.mark.asyncio
async def test_a_target_answer_is_found_and_pages_with_its_own_cursor(
    httpx_mock: HTTPXMock,
) -> None:
    ortho = _ortho_with([("Abrus precatorius", 2), ("Oryza sativa", 3)])
    _mock(httpx_mock, ortho)
    async with httpx.AsyncClient() as client:
        first = await orthodb.lookup_locus(
            client, "AT1G01060", "arabidopsis", limit=2, target_organism="rice"
        )
        assert first["found"] is True
        assert first["group"]["name"] == "LHY protein"
        assert [m["gene_id"] for m in first["members"]] == ["3", "4"]
        assert (first["total"], first["returned"], first["truncated"]) == (3, 2, True)
        # The cursor continues this query, from the third rice member.
        second = await orthodb.lookup_locus(
            client,
            "AT1G01060",
            "arabidopsis",
            limit=2,
            target_organism="rice",
            cursor=first["next_cursor"],
        )
        assert [m["gene_id"] for m in second["members"]] == ["5"]
        assert (second["total"], second["returned"], second["truncated"]) == (3, 1, False)
        assert second["next_cursor"] is None
        # A target page's cursor does not continue the unfiltered list.
        with pytest.raises(InvalidArguments):
            await orthodb.lookup_locus(
                client, "AT1G01060", "arabidopsis", limit=2, cursor=first["next_cursor"]
            )


@pytest.mark.asyncio
async def test_a_member_carries_its_xref_and_description_past_a_non_object_gene(
    httpx_mock: HTTPXMock,
) -> None:
    ortho = {
        "status": "ok",
        "data": [
            {
                "organism": {"name": "Abrus precatorius"},
                "genes": [
                    "unexpected-non-dict-gene",
                    {"gene_id": {"id": "1", "param": "3816_0:0021f1"}, "description": "LHY"},
                ],
            }
        ],
    }
    _mock(httpx_mock, ortho)
    async with httpx.AsyncClient() as client:
        r = await orthodb.lookup_locus(client, "AT1G01060", "arabidopsis")
    assert r["members"] == [
        {
            "organism": "Abrus precatorius",
            "gene_id": "1",
            "xref": "3816_0:0021f1",
            "description": "LHY",
        }
    ]
    assert r["member_count"] == 1


@pytest.mark.asyncio
async def test_no_group_counts_nothing(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_SEARCH_URL, json={"status": "ok", "data": None})
    async with httpx.AsyncClient() as client:
        r = await orthodb.lookup_locus(client, "AT1G01060", "arabidopsis")
    assert (r["found"], r["member_count"], r["total"], r["truncated"]) == (False, 0, 0, False)


@pytest.mark.asyncio
async def test_a_rate_refusal_is_asked_again(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _no_sleep(_s: float) -> None:
        return None

    monkeypatch.setattr(_http.asyncio, "sleep", _no_sleep)
    httpx_mock.add_response(
        url=_SEARCH_URL,
        status_code=403,
        text="<html>Your query was rejected.<li> too high request rate</li>",
    )
    _mock(httpx_mock, _ORTHO)
    async with httpx.AsyncClient() as client:
        r = await orthodb.lookup_locus(client, "AT1G01060", "arabidopsis")
    assert r["found"] is True
    assert len(httpx_mock.get_requests()) == 4


@pytest.mark.asyncio
async def test_a_group_answer_that_is_not_an_object_is_refused(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_SEARCH_URL, json=_ONE)
    httpx_mock.add_response(url=_GROUP_URL, json={"status": "ok", "data": []}, is_reusable=True)
    httpx_mock.add_response(url=_ORTHO_URL, json=_ORTHO, is_optional=True)
    async with httpx.AsyncClient() as client:
        with pytest.raises(PlantGenomicsError, match="not an ok answer with its data"):
            await orthodb.lookup_locus(client, "AT1G01060", "arabidopsis")
    # Positive control: the group as an object is read.
    httpx_mock.reset()
    orthodb._CACHE.clear()
    _mock(httpx_mock, _ORTHO)
    async with httpx.AsyncClient() as client:
        assert (await orthodb.lookup_locus(client, "AT1G01060", "arabidopsis"))["found"] is True


@pytest.mark.asyncio
async def test_an_invalid_locus_is_refused_in_orthodbs_name(httpx_mock: HTTPXMock) -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError, match=r"^\[NotFoundError\] OrthoDB: invalid locus"):
            await orthodb.lookup_locus(client, "AT1G01060<x>", "arabidopsis")
    assert httpx_mock.get_requests() == []
    _mock(httpx_mock, _ORTHO)
    async with httpx.AsyncClient() as client:
        assert (await orthodb.lookup_locus(client, "AT1G01060", "arabidopsis"))["found"] is True


# ---------- _refuse_shared_match ----------


def test_two_groups_are_refused_and_an_unnamed_one_is_listed_bare() -> None:
    search = {"count": "2", "bigdata": ["not-an-object", {"id": "A", "name": "Alpha"}]}
    with pytest.raises(InvalidArguments) as err:
        orthodb._refuse_shared_match("ARF1", search, ["A", "B"])
    assert "'ARF1' matches 2 OrthoDB ortholog groups at level 33090 (Viridiplantae): " in str(
        err.value
    )
    assert "A (Alpha), B. Pass" in str(err.value)
    assert "listed)" not in str(err.value)
    # Positive control: one group with a count that is not a number answers.
    assert orthodb._refuse_shared_match("ARF1", {"count": "n/a"}, ["A"]) is None


def test_a_stated_count_above_the_list_says_how_many_are_listed() -> None:
    with pytest.raises(InvalidArguments, match=r"matches 14 .*\(first 1 listed\)"):
        orthodb._refuse_shared_match("ARF1", {"count": "14"}, ["A"])
    assert orthodb._refuse_shared_match("ARF1", {"count": "1"}, ["A"]) is None


@pytest.mark.asyncio
async def test_a_cluster_whose_genes_are_not_a_list_is_refused_naming_the_type(
    httpx_mock: HTTPXMock,
) -> None:
    bad = {"status": "ok", "data": [{"organism": {"name": "Oryza sativa"}, "genes": {"g": 1}}]}
    httpx_mock.add_response(url=_SEARCH_URL, json=_ONE)
    httpx_mock.add_response(url=_GROUP_URL, json=_GROUP)
    httpx_mock.add_response(url=_ORTHO_URL, json=bad, is_reusable=True)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as refused:
            await orthodb.lookup_locus(client, "AT1G01060", "arabidopsis")
    assert str(refused.value) == (
        "[UpstreamUnavailableError] OrthoDB /v12/orthologs answered 200 twice without a "
        "readable result (genes is dict, not a list); this is not a count of zero"
    )
    # Positive control: clusters listing their genes are read.
    httpx_mock.reset()
    orthodb._CACHE.clear()
    _mock(httpx_mock, _ORTHO)
    async with httpx.AsyncClient() as client:
        r = await orthodb.lookup_locus(client, "AT1G01060", "arabidopsis")
    assert r["member_count"] == 2


@pytest.mark.asyncio
async def test_an_answer_that_is_not_ok_is_quoted_to_120_chars(httpx_mock: HTTPXMock) -> None:
    # str(body) opens with the 32 chars "{'status': 'error', 'message': '",
    # so [:120] ends on the last "m" and one more char would show the "n".
    failed = {"status": "error", "message": "m" * 88 + "no"}
    httpx_mock.add_response(url=_SEARCH_URL, json=failed, is_reusable=True)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as refused:
            await orthodb.lookup_locus(client, "AT1G01060", "arabidopsis")
    assert str(refused.value) == (
        "[UpstreamUnavailableError] OrthoDB /v12/search answered 200 twice without a "
        "readable result (not an ok answer with its data: {'status': 'error', 'message': '"
        + "m" * 88
        + "); this is not a count of zero"
    )
    # Positive control: an ok answer is read.
    httpx_mock.reset()
    orthodb._CACHE.clear()
    _mock(httpx_mock, _ORTHO)
    async with httpx.AsyncClient() as client:
        assert (await orthodb.lookup_locus(client, "AT1G01060", "arabidopsis"))["found"] is True
