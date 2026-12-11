"""BLAST behavior surviving mutants showed no test observed (#96).

mutmut 3.8.1 over ``plant_genomics_mcp.blast``, re-run locally 2026-12-04:
the poll and fetch requests' parameters, the RID the orchestrator passes on,
the hit-table parser's edges, megablast's default and the timing fields
could each change with every test green.
"""

from __future__ import annotations

import asyncio

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import blast
from tests.test_blast import RESULT_REPORT, _put_response, _searchinfo_response

HTML = {"Content-Type": "text/html; charset=UTF-8"}


# ---------- _parse_hit_table ----------

_EDGE_REPORT = """Sequences producing significant alignments:                       (Bits)  Value  Ident

Description                         Max Score  Total Score  E value  Ident
--- ---------- ------- ------- -----
Q1.1 Short=ONE  204  8e-65  66%
too short
Q2.1 Full=TWO words here  n/a  N/A  50%
Q3.1 RecName: Full=THREE  99  1e-20  41%"""


def test_the_hit_table_reads_every_row_after_headers_and_rules() -> None:
    """``continue`` -> ``break`` after a header or rule row, ``<`` -> ``<=``
    on the five-token minimum, the description slice, the non-numeric
    fallbacks, and the cut at a missing ALIGNMENTS (which then dropped the
    report's last character, the final hit's ``%``) all survived."""
    hits = blast._parse_hit_table(_EDGE_REPORT)
    assert hits == [
        {
            "accession": "Q1.1",
            "description": "Short=ONE",
            "bit_score": 204.0,
            "evalue": 8e-65,
            "identity": "66%",
        },
        {
            "accession": "Q2.1",
            "description": "Full=TWO words here",
            "bit_score": "n/a",
            "evalue": "N/A",
            "identity": "50%",
        },
        {
            "accession": "Q3.1",
            "description": "RecName: Full=THREE",
            "bit_score": 99.0,
            "evalue": 1e-20,
            "identity": "41%",
        },
    ]


def test_the_description_keeps_its_first_word() -> None:
    first = blast._parse_hit_table(RESULT_REPORT)[0]
    assert first["description"] == "RecName: Full=NAC domain-containing protein 100; Shor..."


def test_hit_like_lines_without_the_marker_are_not_hits() -> None:
    """``idx == -1`` -> ``== +1`` / ``== -2`` survived: the existing
    no-block test had no row that could parse."""
    # Longer than the marker, so a wrong "not found" check slices into it.
    text = "No hits were found for this query on this database today.\n"
    row = "Q1.1 Short=ONE  204  8e-65  66%\n"
    assert blast._parse_hit_table(text + row) == []
    # Positive control (#306 review): the same row under the marker is a hit.
    marker = "Sequences producing significant alignments:\n"
    assert [h["accession"] for h in blast._parse_hit_table(text + marker + row)] == ["Q1.1"]


def test_the_table_starts_at_the_first_marker_even_if_a_hit_repeats_it() -> None:
    """The marker is read where it first occurs: a hit whose description holds
    the same phrase is a hit, not a second start (#96; that NCBI prints the
    phrase once is a format claim, so the behavior is pinned here)."""
    report = (
        "Sequences producing significant alignments:\n"
        "Q1.1 Short=ONE  204  8e-65  66%\n"
        "Q2.1 Sequences producing significant alignments: x  99  1e-20  41%\n"
        "Q3.1 Short=THREE  50  2e-05  30%\n"
    )
    assert [(h["accession"], h["description"]) for h in blast._parse_hit_table(report)] == [
        ("Q1.1", "Short=ONE"),
        ("Q2.1", "Sequences producing significant alignments: x"),
        ("Q3.1", "Short=THREE"),
    ]


def test_the_table_ends_at_the_first_alignments_heading() -> None:
    """Everything after the first ALIGNMENTS line is alignment text, even if
    the heading recurs; its ``>`` description lines have five tokens and would
    otherwise read as hits (#96)."""
    report = (
        "Sequences producing significant alignments:\n"
        "Q1.1 Short=ONE  204  8e-65  66%\n"
        "ALIGNMENTS\n"
        ">Q1.1 RecName: Full=NAC domain-containing protein 100; Short=ANAC100;\n"
        "ALIGNMENTS\n"
    )
    assert [h["accession"] for h in blast._parse_hit_table(report)] == ["Q1.1"]


# ---------- poll_status / fetch_result requests ----------


@pytest.mark.asyncio
async def test_a_poll_asks_ncbi_for_the_search_info_of_its_rid(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(method="GET", text=_searchinfo_response("READY"), headers=HTML)
    async with httpx.AsyncClient() as client:
        assert await blast.poll_status(client, "RID42") == "READY"
    (req,) = httpx_mock.get_requests()
    p = req.url.params
    assert (p["CMD"], p["RID"], p["FORMAT_OBJECT"]) == ("Get", "RID42", "SearchInfo")
    assert req.extensions["timeout"]["read"] == 60.0


@pytest.mark.asyncio
async def test_the_result_is_fetched_as_text_for_its_rid(httpx_mock: HTTPXMock) -> None:
    """Not pinned: whether a READY report's body opens as an HTML page, which
    is what makes ``allow_html=True`` load-bearing here. No scripted search
    reached READY on 2026-12-04 (four RIDs WAITING for 1-4 h)."""
    httpx_mock.add_response(method="GET", text=RESULT_REPORT)
    async with httpx.AsyncClient() as client:
        assert await blast.fetch_result(client, "RID42") == RESULT_REPORT
    (req,) = httpx_mock.get_requests()
    p = req.url.params
    assert (p["CMD"], p["RID"], p["FORMAT_TYPE"]) == ("Get", "RID42", "Text")
    assert req.extensions["timeout"]["read"] == 60.0


# ---------- blast_sequence ----------


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """A clock that starts far from zero and moves only with sleeps, each
    sleep taking 0.06 s longer than asked; the sleeps are recorded."""
    now = [1000.0]
    slept: list[float] = []

    async def _sleep(seconds: float) -> None:
        slept.append(seconds)
        now[0] += seconds + 0.06

    monkeypatch.setattr(asyncio, "sleep", _sleep)
    monkeypatch.setattr(blast, "_clock", lambda: now[0])
    return slept


@pytest.mark.asyncio
async def test_the_rid_ncbi_returned_is_the_one_polled_and_fetched(
    httpx_mock: HTTPXMock, clock: list[float]
) -> None:
    """``poll_status(client, None)``, ``fetch_result(client, None)``,
    ``_clock() + started`` and ``round(elapsed, 2)`` all survived."""
    httpx_mock.add_response(
        method="POST", url=blast.BASE_URL, text=_put_response("RID789", rtoe=12)
    )
    httpx_mock.add_response(method="GET", text=_searchinfo_response("READY"))
    httpx_mock.add_response(method="GET", text=RESULT_REPORT)
    async with httpx.AsyncClient() as client:
        out = await blast.blast_sequence(client, "MNSAKQ", program="blastp", max_wait=300.0)
    gets = [r for r in httpx_mock.get_requests() if r.method == "GET"]
    assert [r.url.params["RID"] for r in gets] == ["RID789", "RID789"]
    assert clock == [12.0]
    assert out["elapsed_seconds"] == 12.1  # 12.06 s on this clock, to one decimal


@pytest.mark.asyncio
async def test_only_an_estimate_over_the_budget_is_announced(
    httpx_mock: HTTPXMock, clock: list[float], monkeypatch: pytest.MonkeyPatch
) -> None:
    notes: list[str] = []

    async def _note(message: str) -> None:
        notes.append(message)

    monkeypatch.setattr(blast.progress, "notify", _note)
    for rid, rtoe in (("RID1", 300), ("RID2", 301)):
        httpx_mock.add_response(
            method="POST", url=blast.BASE_URL, text=_put_response(rid, rtoe=rtoe)
        )
        httpx_mock.add_response(method="GET", text=_searchinfo_response("READY"))
        httpx_mock.add_response(method="GET", text=RESULT_REPORT)
    async with httpx.AsyncClient() as client:
        # An estimate equal to the budget is waited out, with no notice.
        await blast.blast_sequence(client, "MNSAKQ", program="blastp", max_wait=300.0)
        assert clock == [300.0]
        assert not any("longer than max_wait" in n for n in notes)
        # Positive control (#306 review): one second over is announced, and the
        # first poll comes at the per-RID floor instead.
        await blast.blast_sequence(client, "MNSAKQ", program="blastp", max_wait=300.0)
    assert clock == [300.0, 60.0]
    assert (
        "BLAST RID=RID2: NCBI estimates RTOE=301s, longer than max_wait=300s; "
        "polling every 60s until max_wait"
    ) in notes


@pytest.mark.asyncio
async def test_blastn_runs_without_megablast_unless_asked(
    httpx_mock: HTTPXMock, clock: list[float]
) -> None:
    for _ in range(2):
        httpx_mock.add_response(
            method="POST", url=blast.BASE_URL, text=_put_response("RIDN", rtoe=0)
        )
        httpx_mock.add_response(method="GET", text=_searchinfo_response("READY"))
        httpx_mock.add_response(method="GET", text=RESULT_REPORT)
    async with httpx.AsyncClient() as client:
        await blast.blast_sequence(client, "ACGTACGT", program="blastn", max_wait=300.0)
        await blast.blast_sequence(
            client, "ACGTACGT", program="blastn", max_wait=300.0, megablast=True
        )
    puts = [r for r in httpx_mock.get_requests() if r.method == "POST"]
    assert [b"MEGABLAST=on" in r.content for r in puts] == [False, True]


@pytest.mark.asyncio
async def test_a_report_of_exactly_the_cap_is_not_truncated(
    httpx_mock: HTTPXMock, clock: list[float], monkeypatch: pytest.MonkeyPatch
) -> None:
    report = RESULT_REPORT
    monkeypatch.setattr(blast, "RAW_REPORT_CAP_BYTES", len(report.encode("utf-8")))
    httpx_mock.add_response(method="POST", url=blast.BASE_URL, text=_put_response("RIDC", rtoe=0))
    httpx_mock.add_response(method="GET", text=_searchinfo_response("READY"))
    httpx_mock.add_response(method="GET", text=report)
    async with httpx.AsyncClient() as client:
        out = await blast.blast_sequence(client, "MNSAKQ", program="blastp", max_wait=300.0)
    assert out["raw_report_truncated"] is False
    assert out["raw_report_excerpt"] == report
    # Positive control (#306 review): one byte over the cap is truncated.
    monkeypatch.setattr(blast, "RAW_REPORT_CAP_BYTES", len(report.encode("utf-8")) - 1)
    httpx_mock.add_response(method="POST", url=blast.BASE_URL, text=_put_response("RIDD", rtoe=0))
    httpx_mock.add_response(method="GET", text=_searchinfo_response("READY"))
    httpx_mock.add_response(method="GET", text=report)
    async with httpx.AsyncClient() as client:
        out = await blast.blast_sequence(client, "MNSAKQ", program="blastp", max_wait=300.0)
    assert out["raw_report_truncated"] is True
    assert out["raw_report_excerpt"] == report[:-1]
