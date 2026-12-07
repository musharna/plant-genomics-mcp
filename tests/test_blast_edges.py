"""Edges of the BLAST client that surviving mutants showed no test read (#96).

Messages are literals: a test that rebuilds them from the module's own
constants cannot fail when those change.
"""

from __future__ import annotations

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import _http, blast, progress
from plant_genomics_mcp.errors import UpstreamUnavailableError
from tests.test_blast import RESULT_REPORT, _poll_clock, _searchinfo_response

_URL = "https://blast.ncbi.nlm.nih.gov/Blast.cgi"


@pytest.fixture(autouse=True)
def _no_retry_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _instant(_s: float) -> None:
        return None

    monkeypatch.setattr(_http.asyncio, "sleep", _instant)


async def test_every_progress_message_is_read_whole(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PLANT_GENOMICS_MCP_NCBI_EMAIL", raising=False)
    sent: list[str | None] = []

    async def _send(_p: float, _t: float | None, message: str | None) -> None:
        sent.append(message)

    _poll_clock(httpx_mock, monkeypatch, 30, ["WAITING", "READY"])
    token = progress.set_reporter(progress.Reporter(_send))
    try:
        async with httpx.AsyncClient() as client:
            result = await blast.blast_sequence(client, "MNSAKQ", max_wait=300.0)
    finally:
        progress.reset_reporter(token)
    assert sent == [
        "BLAST: PLANT_GENOMICS_MCP_NCBI_EMAIL is not set — using a placeholder address. "
        "NCBI may throttle or block requests without a real contact email; set the env var "
        "to your operator address before production use.",
        "BLAST submitted — RID=RIDQ, RTOE=30s (program=blastp, db=swissprot)",
        "BLAST RID=RIDQ WAITING (30s/300s)",
        "BLAST RID=RIDQ READY after 90s",
    ]
    assert result["hitCount"] == 3


async def test_the_still_waiting_error_is_read_whole(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    _poll_clock(httpx_mock, monkeypatch, 27439, ["WAITING"] * 3 + ["READY"])
    httpx_mock.add_response(method="POST", url=_URL, text="    RID = RIDR\n    RTOE = 0\n")
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as err:
            await blast.blast_sequence(client, "MNSAKQ", poll_interval=60.0, max_wait=180.0)
        # Positive control: a search READY inside its budget is the answer.
        ready = await blast.blast_sequence(client, "MNSAKQ", max_wait=300.0)
    assert (ready["rid"], ready["hitCount"]) == ("RIDR", 3)
    assert str(err.value) == (
        "[UpstreamUnavailableError] BLAST RID=RIDQ still WAITING after max_wait=180s "
        "(last poll at 180s; NCBI estimated RTOE=27439s) — retry the call, which submits a "
        "new search (blast_sequence takes a larger max_wait); NCBI's page for this RID: "
        f"{_URL}?CMD=Get&RID=RIDQ"
    )


@pytest.mark.parametrize(
    ("call", "name"),
    [(blast.poll_status, "Get(SearchInfo)"), (blast.fetch_result, "Get(Text)")],
    ids=["poll", "fetch"],
)
async def test_an_outage_names_the_request_and_its_rid(
    httpx_mock: HTTPXMock, call: object, name: str
) -> None:
    for _ in range(3):
        httpx_mock.add_response(method="GET", status_code=503)
    httpx_mock.add_response(method="GET", text=_searchinfo_response("READY"))
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as err:
            await call(client, "RID42")  # type: ignore[operator]
        # Positive control: the next answer is read.
        assert await call(client, "RID42")  # type: ignore[operator]
    assert str(err.value) == (
        f"[UpstreamUnavailableError] BLAST {name} RID=RID42 exhausted 3 retries (last HTTP 503)"
    )


async def test_the_text_report_is_read_when_served_as_html(httpx_mock: HTTPXMock) -> None:
    """NCBI serves Get(Text) as an HTML document; it is the payload, not an
    interposed page. _http decides on the body, not the header, so the body is
    one: live, Get(Text) answered text/html opening ``<!DOCTYPE html PUBLIC``,
    which _http's check reads as an interposed page (RID HCURM1AV016,
    2026-12-07). A plain-text body here passed with allow_html off (#345 review)."""
    page = (
        '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN" '
        '"http://www.w3.org/TR/xhtml1/DTD/xhtml1-transitional.dtd">\n'
        f"<html><body><pre>\n{RESULT_REPORT}</pre></body></html>\n"
    )
    httpx_mock.add_response(
        method="GET", text=page, headers={"content-type": "text/html; charset=UTF-8"}
    )
    async with httpx.AsyncClient() as client:
        report = await blast.fetch_result(client, "RID42")
    assert report == page
    # The hits inside it are read.
    assert [h["accession"] for h in blast._parse_hit_table(report)] == [
        "Q9FLJ2.1",
        "Q9FKA0.1",
        "Q9FLR3.1",
    ]


def test_a_put_answer_without_a_rid_is_quoted_to_200() -> None:
    body = "x" * 300
    with pytest.raises(UpstreamUnavailableError) as err:
        blast._parse_put_response(body)
    assert blast._parse_put_response("    RID = R1\n    RTOE = 5\n") == ("R1", 5)
    assert str(err.value) == (
        "[UpstreamUnavailableError] BLAST Put response missing RID — first 200 chars: " + "x" * 200
    )


def test_an_indented_description_header_is_not_a_hit() -> None:
    """The header check strips leading space: an indented header row has five
    tokens and would otherwise read as a hit named 'Description'."""
    report = (
        "Sequences producing significant alignments:\n"
        "   Description  Max Score  E value\n"
        "Q9FLJ2.1 NAC domain protein 100  204  8e-65  66%\n"
    )
    assert blast._parse_hit_table(report) == [
        {
            "accession": "Q9FLJ2.1",
            "description": "NAC domain protein 100",
            "bit_score": 204.0,
            "evalue": 8e-65,
            "identity": "66%",
        }
    ]


async def test_a_cap_that_cuts_a_character_leaves_a_replacement_mark(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The excerpt is cut in bytes; a character the cut splits is replaced,
    not raised as UnicodeDecodeError."""
    report = RESULT_REPORT + "é" * 10
    monkeypatch.setattr(blast, "RAW_REPORT_CAP_BYTES", len(RESULT_REPORT.encode()) + 1)
    # Only for its fake clock and instant sleep: the answers it registers are
    # dropped, and this search's own are registered below.
    _poll_clock(httpx_mock, monkeypatch, 0, ["READY"])
    httpx_mock.reset()
    httpx_mock.add_response(method="POST", url=_URL, text="    RID = RIDE\n    RTOE = 0\n")
    httpx_mock.add_response(method="GET", text=_searchinfo_response("READY"))
    httpx_mock.add_response(method="GET", text=report)
    async with httpx.AsyncClient() as client:
        result = await blast.blast_sequence(client, "MNSAKQ", max_wait=300.0)
    assert result["raw_report_excerpt"] == RESULT_REPORT + "�"
    assert result["raw_report_truncated"] is True
    assert result["hitCount"] == 3
