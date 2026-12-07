"""Edges of the UniProt ID mapping job that surviving mutants showed no test read (#96).

URLs, parameters and messages are literals: a test that rebuilds them from the
module's own constants cannot fail when those change.
"""

from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import _http
from plant_genomics_mcp import uniprot_idmapping as idm
from plant_genomics_mcp.errors import (
    InvalidArguments,
    PlantGenomicsError,
    UpstreamUnavailableError,
)

JOB = "wIsfIEwriB"
RUN = "https://rest.uniprot.org/idmapping/run"
STATUS = f"https://rest.uniprot.org/idmapping/status/{JOB}"
RESULTS = re.compile(
    re.escape(f"https://rest.uniprot.org/idmapping/uniprotkb/results/{JOB}") + r"\?.*"
)
ID = "Zm00001eb326750"


def _row(source: str, accession: str) -> dict:
    return {
        "from": source,
        "to": {"entryType": "UniProtKB unreviewed (TrEMBL)", "primaryAccession": accession},
    }


def _done(httpx_mock: HTTPXMock, *, running: int = 0, rows: list | None = None) -> None:
    """A job that runs ``running`` polls, finishes with a 303, and answers ``rows``."""
    httpx_mock.add_response(url=RUN, method="POST", json={"jobId": JOB})
    for _ in range(running):
        httpx_mock.add_response(url=STATUS, json={"jobStatus": "RUNNING"})
    httpx_mock.add_response(url=STATUS, status_code=303)
    httpx_mock.add_response(url=RESULTS, json={"results": rows or [_row(ID, "A0A804QG68")]})


@pytest.fixture(autouse=True)
def poll_sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Every poll wait is recorded, never slept: a real one cost 0.5 s (#326 review)."""
    sleeps: list[float] = []

    async def _record(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr(idm, "_sleep", _record)
    return sleeps


@pytest.fixture
def _no_retry_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _instant(_s: float) -> None:
        return None

    monkeypatch.setattr(_http.asyncio, "sleep", _instant)


# ---------- input ----------


async def test_refusals_say_what_was_wrong_and_quote_five_bad_ids(httpx_mock: HTTPXMock) -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(InvalidArguments) as empty:
            await idm.map_ids(client, [])
        with pytest.raises(InvalidArguments) as bad:
            await idm.map_ids(client, ["a b", "c,d", "e f", "g h", "i j", "k l"])
        with pytest.raises(InvalidArguments) as five:
            await idm.map_ids(client, ["a b", "c,d", "e f", "g h", "i j"])
        assert httpx_mock.get_requests() == []
        _done(httpx_mock)
        ok = await idm.map_ids(client, [ID])
    assert str(empty.value) == "[InvalidArguments] ids must be a non-empty list of identifiers"
    assert str(bad.value) == (
        "[InvalidArguments] each id is one identifier (letters, digits, . _ : -; no spaces or "
        "commas); not one: 'a b', 'c,d', 'e f', 'g h', 'i j' and 1 more"
    )
    # Exactly five: all of them listed, so no count (#338 review).
    assert str(five.value) == (
        "[InvalidArguments] each id is one identifier (letters, digits, . _ : -; no spaces or "
        "commas); not one: 'a b', 'c,d', 'e f', 'g h', 'i j'"
    )
    assert ok["mapped"] == 1


async def test_500_ids_are_accepted_and_501_refused(httpx_mock: HTTPXMock) -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(InvalidArguments) as over:
            await idm.map_ids(client, [ID] * 501)
        _done(httpx_mock)
        at_cap = await idm.map_ids(client, [ID] * 500)
    assert str(over.value) == "[InvalidArguments] at most 500 ids per call, got 501"
    assert at_cap["count"] == 1  # duplicates collapse after the count is checked


# ---------- request shape ----------


async def test_each_step_asks_for_json_with_its_method_and_a_30_second_timeout(
    httpx_mock: HTTPXMock, poll_sleeps: list[float]
) -> None:
    _done(httpx_mock, running=1)
    async with httpx.AsyncClient() as client:
        await idm.map_ids(client, [ID])
    assert poll_sleeps == [0.5]
    sent = httpx_mock.get_requests()
    assert [(q.method, str(q.url).split("?")[0]) for q in sent] == [
        ("POST", RUN),
        ("GET", STATUS),
        ("GET", STATUS),
        ("GET", f"https://rest.uniprot.org/idmapping/uniprotkb/results/{JOB}"),
    ]
    for q in sent:
        assert q.headers["accept"] == "application/json"
        assert q.extensions["timeout"]["read"] == 30.0
    assert dict(sent[-1].url.params) == {"format": "json", "fields": "accession", "size": "500"}


@pytest.mark.parametrize("step", ["run", "status", "results"])
async def test_a_body_that_is_not_json_or_not_an_object_names_the_service_and_step(
    httpx_mock: HTTPXMock, step: str
) -> None:
    def _to(step_reached: str) -> None:
        httpx_mock.add_response(url=RUN, method="POST", json={"jobId": JOB})
        if step_reached == "run":
            return
        httpx_mock.add_response(url=STATUS, status_code=303)

    errors = []
    for body in ({"text": "oops"}, {"json": [1]}):
        httpx_mock.reset()
        idm._CACHE.clear()
        if step == "run":
            httpx_mock.add_response(url=RUN, method="POST", **body)
        elif step == "status":
            httpx_mock.add_response(url=RUN, method="POST", json={"jobId": JOB})
            httpx_mock.add_response(url=STATUS, **body)
        else:
            _to("status")
            httpx_mock.add_response(url=RESULTS, **body)
        async with httpx.AsyncClient() as client:
            with pytest.raises(PlantGenomicsError) as err:
                await idm.map_ids(client, [ID])
        errors.append(str(err.value))
    assert errors == [
        "[UpstreamUnavailableError] UniProt ID mapping returned non-JSON: oops",
        f"UniProt ID mapping {step} returned list, not an object",
    ]
    # Positive control: the same flow with well-formed bodies maps.
    httpx_mock.reset()
    idm._CACHE.clear()
    _done(httpx_mock)
    async with httpx.AsyncClient() as client:
        assert (await idm.map_ids(client, [ID]))["mapped"] == 1


@pytest.mark.parametrize("step", ["run", "status", "results"])
async def test_an_outage_at_each_step_is_named_for_the_service(
    httpx_mock: HTTPXMock, _no_retry_wait: None, step: str
) -> None:
    down: dict[str, Any] = {"status_code": 500, "text": "down", "is_reusable": True}
    if step == "run":
        httpx_mock.add_response(url=RUN, method="POST", **down)
    else:
        httpx_mock.add_response(url=RUN, method="POST", json={"jobId": JOB})
        if step == "status":
            httpx_mock.add_response(url=STATUS, **down)
        else:
            httpx_mock.add_response(url=STATUS, status_code=303)
            httpx_mock.add_response(url=RESULTS, **down)
    async with httpx.AsyncClient() as client:
        with pytest.raises(
            UpstreamUnavailableError, match=r"^\[UpstreamUnavailableError\] UniProt ID mapping "
        ):
            await idm.map_ids(client, [ID])
        httpx_mock.reset()
        _done(httpx_mock)
        assert (await idm.map_ids(client, [ID]))["mapped"] == 1


async def test_an_unusable_job_id_is_quoted(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=RUN, method="POST", json={"jobId": "a b"})
    async with httpx.AsyncClient() as client:
        with pytest.raises(PlantGenomicsError) as err:
            await idm.map_ids(client, [ID])
        _done(httpx_mock)
        ok = await idm.map_ids(client, [ID])
    assert str(err.value) == "UniProt ID mapping run returned no usable jobId: 'a b'"
    assert ok["mapped"] == 1


# ---------- waiting for the job ----------


async def test_a_303_with_no_body_ends_the_wait(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=RUN, method="POST", json={"jobId": JOB})
    httpx_mock.add_response(url=STATUS, status_code=303, content=b"")
    httpx_mock.add_response(url=RESULTS, json={"results": [_row(ID, "A0A804QG68")]})
    async with httpx.AsyncClient() as client:
        r = await idm.map_ids(client, [ID])
    assert r["results"][0]["accessions"][0]["accession"] == "A0A804QG68"


@pytest.mark.parametrize(
    "statuses",
    [
        [{"jobStatus": "NEW"}, {"jobStatus": "FINISHED"}],
        [{"jobStatus": "RUNNING"}, {"results": []}],
    ],
    ids=["new-then-finished-200", "running-then-results-body"],
)
async def test_new_running_and_a_200_finish_are_read_as_the_job_states(
    httpx_mock: HTTPXMock, poll_sleeps: list[float], statuses: list[dict]
) -> None:
    httpx_mock.add_response(url=RUN, method="POST", json={"jobId": JOB})
    for body in statuses:
        httpx_mock.add_response(url=STATUS, json=body)
    httpx_mock.add_response(url=RESULTS, json={"results": [_row(ID, "A0A804QG68")]})
    async with httpx.AsyncClient() as client:
        r = await idm.map_ids(client, [ID])
    assert r["mapped"] == 1
    assert poll_sleeps == [0.5]  # one wait, after the first (unfinished) poll


async def test_polls_back_off_half_a_second_then_up_to_three(
    httpx_mock: HTTPXMock, poll_sleeps: list[float]
) -> None:
    _done(httpx_mock, running=8)
    async with httpx.AsyncClient() as client:
        await idm.map_ids(client, [ID])
    assert poll_sleeps == [0.5, 1.0, 1.0, 2.0, 2.0, 3.0, 3.0, 3.0]


async def test_a_failed_job_quotes_its_errors_or_its_body_cut_at_300(
    httpx_mock: HTTPXMock,
) -> None:
    errors = [{"message": "x" * 400}]
    httpx_mock.add_response(url=RUN, method="POST", json={"jobId": JOB}, is_reusable=True)
    httpx_mock.add_response(url=STATUS, json={"jobStatus": "ERROR", "errors": errors})
    httpx_mock.add_response(url=STATUS, json={"jobStatus": "FAILED"})
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as with_errors:
            await idm.map_ids(client, [ID])
        with pytest.raises(UpstreamUnavailableError) as bare:
            await idm.map_ids(client, [ID])
        httpx_mock.add_response(url=STATUS, status_code=303)
        httpx_mock.add_response(url=RESULTS, json={"results": [_row(ID, "A0A804QG68")]})
        ok = await idm.map_ids(client, [ID])
    assert str(with_errors.value) == (
        f"[UpstreamUnavailableError] UniProt ID mapping job {JOB} ended 'ERROR': "
        + ("[{'message': '" + "x" * 400)[:300]
    )
    assert str(bare.value) == (
        f"[UpstreamUnavailableError] UniProt ID mapping job {JOB} ended 'FAILED': "
        "{'jobStatus': 'FAILED'}"
    )
    assert ok["mapped"] == 1


async def test_the_deadline_is_reached_at_the_budget_not_after_it(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch, poll_sleeps: list[float]
) -> None:
    """A frozen clock: the first poll lands exactly on the deadline."""
    monkeypatch.setattr(idm, "time", SimpleNamespace(monotonic=lambda: 100.0))
    monkeypatch.setattr(idm, "POLL_BUDGET_S", 0.0)
    httpx_mock.add_response(url=RUN, method="POST", json={"jobId": JOB}, is_reusable=True)
    httpx_mock.add_response(url=STATUS, json={"jobStatus": "RUNNING"})
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as err:
            await idm.map_ids(client, [ID])
        assert poll_sleeps == []
        # Positive control: with budget left, the same poll waits and the job finishes.
        monkeypatch.setattr(idm, "POLL_BUDGET_S", 1.0)
        httpx_mock.add_response(url=STATUS, json={"jobStatus": "RUNNING"})
        httpx_mock.add_response(url=STATUS, status_code=303)
        httpx_mock.add_response(url=RESULTS, json={"results": [_row(ID, "A0A804QG68")]})
        ok = await idm.map_ids(client, [ID])
    assert str(err.value) == (
        f"[UpstreamUnavailableError] UniProt ID mapping job {JOB} still RUNNING after 0 s; "
        "this is not an empty mapping"
    )
    assert ok["mapped"] == 1 and poll_sleeps == [0.5]


# ---------- results ----------


async def test_results_that_are_not_a_list_are_refused(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=RUN, method="POST", json={"jobId": JOB}, is_reusable=True)
    httpx_mock.add_response(url=STATUS, status_code=303, is_reusable=True)
    httpx_mock.add_response(url=RESULTS, json={"results": {}})
    async with httpx.AsyncClient() as client:
        with pytest.raises(PlantGenomicsError) as err:
            await idm.map_ids(client, [ID])
        httpx_mock.add_response(url=RESULTS, json={"results": [_row(ID, "A0A804QG68")]})
        ok = await idm.map_ids(client, [ID])
    assert str(err.value) == "UniProt ID mapping results is dict, not a list"
    assert ok["mapped"] == 1


async def test_twenty_pages_are_read_and_a_twenty_first_is_refused(httpx_mock: HTTPXMock) -> None:
    nxt = {
        "link": f'<https://rest.uniprot.org/idmapping/uniprotkb/results/{JOB}?cursor=c>; rel="next"'
    }
    httpx_mock.add_response(url=RUN, method="POST", json={"jobId": JOB}, is_reusable=True)
    httpx_mock.add_response(url=STATUS, status_code=303, is_reusable=True)
    page = {"results": [_row(ID, "A0A804QG68")]}
    for _ in range(19):
        httpx_mock.add_response(url=RESULTS, json=page, headers=nxt)
    httpx_mock.add_response(url=RESULTS, json=page)
    async with httpx.AsyncClient() as client:
        ok = await idm.map_ids(client, [ID])
        idm._CACHE.clear()
        for _ in range(20):
            httpx_mock.add_response(url=RESULTS, json=page, headers=nxt)
        with pytest.raises(PlantGenomicsError) as err:
            await idm.map_ids(client, [ID])
    assert ok["mapped"] == 1
    assert str(err.value) == (
        f"UniProt ID mapping job {JOB} has more than 10000 rows; send fewer ids per call"
    )


def test_a_row_without_from_and_an_accession_is_refused_and_quoted_to_120_chars() -> None:
    long_row = {"from": 5, "to": {"primaryAccession": "P12345"}, "pad": "y" * 200}
    cases = {
        "x": "UniProt ID mapping row is not {from, to: {...}}: x",
        "z" * 200: "UniProt ID mapping row is not {from, to: {...}}: " + "z" * 120,
        str(long_row): "UniProt ID mapping row lacks from or primaryAccession: "
        + str(long_row)[:120],
    }
    rows = ["x", "z" * 200, long_row]
    for row, expected in zip(rows, cases.values(), strict=True):
        with pytest.raises(PlantGenomicsError) as err:
            idm._accession(row)
        assert str(err.value) == expected
    with pytest.raises(PlantGenomicsError, match="lacks from or primaryAccession"):
        idm._accession({"from": ID, "to": {}})
    assert idm._accession(_row(ID, "P12345")) == (
        ID,
        {"accession": "P12345", "entry_type": "UniProtKB unreviewed (TrEMBL)", "reviewed": False},
    )


def test_an_incomplete_answer_names_five_unanswered_and_five_unasked_ids_and_counts_the_rest() -> (
    None
):
    queries = ["a", "b", "c", "d", "e", "f"]
    with pytest.raises(PlantGenomicsError) as unanswered:
        idm._account({"rows": [], "failed": []}, queries)
    with pytest.raises(PlantGenomicsError) as five_unanswered:
        idm._account({"rows": [], "failed": []}, queries[:5])
    extra = [_row(q, "P12345") for q in ["s", "t", "u", "v", "w", "x"]]
    with pytest.raises(PlantGenomicsError) as unasked:
        idm._account({"rows": extra, "failed": ["a"]}, ["a"])
    with pytest.raises(PlantGenomicsError) as five_unasked:
        idm._account({"rows": extra[:5], "failed": ["a"]}, ["a"])
    # A capped list says it is capped (#338 review); exactly five needs no count.
    assert str(unanswered.value) == (
        "UniProt ID mapping answered neither mapped nor failed for ['a', 'b', 'c', 'd', 'e'] "
        "and 1 more"
    )
    assert str(five_unanswered.value) == (
        "UniProt ID mapping answered neither mapped nor failed for ['a', 'b', 'c', 'd', 'e']"
    )
    assert str(unasked.value) == (
        "UniProt ID mapping answered neither mapped nor failed for [] "
        "and mapped ids never sent ['s', 't', 'u', 'v', 'w'] and 1 more"
    )
    assert str(five_unasked.value) == (
        "UniProt ID mapping answered neither mapped nor failed for [] "
        "and mapped ids never sent ['s', 't', 'u', 'v', 'w']"
    )
    complete = idm._account({"rows": [_row("a", "P12345")], "failed": ["b"]}, ["a", "b"])
    assert [r["status"] for r in complete] == ["mapped", "unmapped"]


# ---------- the cache and the envelope ----------


async def test_the_cache_tells_different_ids_and_source_databases_apart(
    httpx_mock: HTTPXMock,
) -> None:
    async with httpx.AsyncClient() as client:
        _done(httpx_mock, rows=[_row("Zm00001eb000001", "P11111")])
        first = await idm.map_ids(client, ["Zm00001eb000001"])
        _done(httpx_mock, rows=[_row("Zm00001eb000002", "P22222")])
        other_id = await idm.map_ids(client, ["Zm00001eb000002"])
        _done(httpx_mock, rows=[_row("Zm00001eb000001", "P33333")])
        other_db = await idm.map_ids(client, ["Zm00001eb000001"], from_db="Araport")
        again = await idm.map_ids(client, ["Zm00001eb000001"])
    assert [
        r["results"][0]["accessions"][0]["accession"] for r in (first, other_id, other_db, again)
    ] == [
        "P11111",
        "P22222",
        "P33333",
        "P11111",
    ]
    assert sum(q.url == RUN for q in httpx_mock.get_requests()) == 3


async def test_an_obsolete_count_that_is_not_an_integer_is_dropped(httpx_mock: HTTPXMock) -> None:
    async with httpx.AsyncClient() as client:
        for count in ("3", 3):
            idm._CACHE.clear()
            httpx_mock.add_response(url=RUN, method="POST", json={"jobId": JOB})
            httpx_mock.add_response(url=STATUS, status_code=303)
            httpx_mock.add_response(
                url=RESULTS, json={"results": [_row(ID, "A0A804QG68")], "obsoleteCount": count}
            )
            r = await idm.map_ids(client, [ID])
            assert r["obsolete_count"] == (None if count == "3" else 3)
