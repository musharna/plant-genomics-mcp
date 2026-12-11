"""What go_enrichment sends g:Profiler, its bounds and its cache (#96).

Surviving mutants (mutmut 3.8.1, re-run locally 2026-12-04) showed no test
read the request options, so flipping ``no_iea`` (whether electronic GO
annotations count) or the threshold method changed every enrichment with
every test green.
"""

from __future__ import annotations

import json

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import gprofiler

PROFILE_URL = f"{gprofiler.BASE_URL}{gprofiler.PROFILE_PATH}"


def _payload(*rows: dict) -> dict:
    return {"result": list(rows), "meta": {"genes_metadata": {"failed": []}}}


def _row(native: str, p_value: float | None) -> dict:
    row = {"source": "GO:BP", "native": native, "name": native, "p_value": p_value}
    if p_value is None:
        del row["p_value"]
    return row


@pytest.mark.asyncio
async def test_the_request_states_every_option_that_changes_the_answer(
    httpx_mock: HTTPXMock,
) -> None:
    httpx_mock.add_response(method="POST", url=PROFILE_URL, json=_payload())
    async with httpx.AsyncClient() as client:
        await gprofiler.go_enrichment(client, ["AT1G01010"], user_threshold=0.01)
    (req,) = httpx_mock.get_requests()
    assert json.loads(req.content) == {
        "organism": "athaliana",
        "query": ["AT1G01010"],
        "sources": ["GO:BP", "GO:MF", "GO:CC", "KEGG"],
        "user_threshold": 0.01,
        "significance_threshold_method": "g_SCS",
        "no_evidences": True,
        "no_iea": False,  # electronically inferred (IEA) annotations are counted
    }
    assert req.headers["Accept"] == "application/json"
    assert req.headers["Content-Type"] == "application/json"
    # httpx sets Content-Type for a JSON body itself, so a misspelled header
    # name went on the wire beside it unseen (#96): the full set is pinned.
    assert sorted(req.headers.keys()) == [
        "accept",
        "accept-encoding",
        "connection",
        "content-length",
        "content-type",
        "host",
        "user-agent",
    ]
    assert req.extensions["timeout"]["read"] == 60.0


@pytest.mark.asyncio
async def test_the_threshold_excludes_zero_and_includes_one(httpx_mock: HTTPXMock) -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(ValueError, match=r"user_threshold must be in \(0, 1\]"):
            await gprofiler.go_enrichment(client, ["AT1G01010"], user_threshold=0.0)
    assert httpx_mock.get_requests() == []
    httpx_mock.add_response(method="POST", url=PROFILE_URL, json=_payload())
    async with httpx.AsyncClient() as client:
        await gprofiler.go_enrichment(client, ["AT1G01010"], user_threshold=1.0)
    assert json.loads(httpx_mock.get_requests()[0].content)["user_threshold"] == 1.0


@pytest.mark.asyncio
@pytest.mark.parametrize("top_n", [0, 1])
async def test_top_n_below_two_returns_one_term(httpx_mock: HTTPXMock, top_n: int) -> None:
    httpx_mock.add_response(
        method="POST", url=PROFILE_URL, json=_payload(_row("GO:A", 1e-3), _row("GO:B", 1e-5))
    )
    async with httpx.AsyncClient() as client:
        out = await gprofiler.go_enrichment(client, ["AT1G01010"], top_n=top_n)
    assert [t["term_id"] for t in out["enriched"]] == ["GO:B"]


@pytest.mark.asyncio
async def test_a_query_of_exactly_the_cap_is_sent(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(method="POST", url=PROFILE_URL, json=_payload())
    query = [f"GENE{i}" for i in range(10_000)]
    async with httpx.AsyncClient() as client:
        await gprofiler.go_enrichment(client, query)
    assert len(json.loads(httpx_mock.get_requests()[0].content)["query"]) == 10_000


def test_a_term_without_a_p_value_sorts_last() -> None:
    """Without the "missing last" key the sort compared None with a float."""
    terms = gprofiler._terms([_row("GO:NONE", None), _row("GO:LATE", 0.5), _row("GO:EARLY", 1e-9)])
    assert [t["term_id"] for t in terms] == ["GO:EARLY", "GO:LATE", "GO:NONE"]


@pytest.mark.asyncio
async def test_a_bad_background_is_named_as_the_background(httpx_mock: HTTPXMock) -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(ValueError, match=r"^background must hold only strings"):
            await gprofiler.go_enrichment(client, ["AT1G01010"], background=["AT1G01020", 7])
    assert httpx_mock.get_requests() == []
    # Positive control (#305 review): the same list without the number is sent.
    httpx_mock.add_response(method="POST", url=PROFILE_URL, json=_payload())
    async with httpx.AsyncClient() as client:
        await gprofiler.go_enrichment(client, ["AT1G01010"], background=["AT1G01020"])
    assert json.loads(httpx_mock.get_requests()[0].content)["background"] == ["AT1G01020"]


@pytest.mark.asyncio
async def test_an_answer_is_cached_per_query(httpx_mock: HTTPXMock) -> None:
    """Never reading the cache, or keying it without the request body (so every
    query shared one answer), both survived."""
    httpx_mock.add_response(method="POST", url=PROFILE_URL, json=_payload(_row("GO:A", 1e-4)))
    httpx_mock.add_response(method="POST", url=PROFILE_URL, json=_payload(_row("GO:B", 1e-4)))
    async with httpx.AsyncClient() as client:
        a1 = await gprofiler.go_enrichment(client, ["AT1G01010"])
        a2 = await gprofiler.go_enrichment(client, ["AT1G01010"])
        b = await gprofiler.go_enrichment(client, ["AT2G46830"])
    assert [t["term_id"] for t in a1["enriched"]] == ["GO:A"]
    assert a2["enriched"] == a1["enriched"]
    assert [t["term_id"] for t in b["enriched"]] == ["GO:B"]
    assert len(httpx_mock.get_requests()) == 2
