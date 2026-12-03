"""Tests for the NCBI BLAST URLAPI client.

Two tiers (mirrors the other backend test layout):
  1. Unit tests with mocked HTTP via pytest-httpx (always run).
  2. Live integration test gated by PLANT_GENOMICS_MCP_LIVE=1.

The orchestrator's polling sleep is replaced with a fast no-op so the
mocked tests don't actually sleep 60s/poll — the per-RID floor is a
production-etiquette concern, not a test concern.
"""

from __future__ import annotations

import asyncio
import math
import os
import re
from urllib.parse import parse_qs

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import blast, progress
from plant_genomics_mcp.errors import InvalidArguments, PlantGenomicsError

# Capture the unpatched real sleep BEFORE the autouse _no_sleep fixture
# can replace ``asyncio.sleep`` — the semaphore concurrency test needs
# the event loop to actually yield, not a no-op coroutine.
_REAL_ASYNCIO_SLEEP = asyncio.sleep

LIVE = os.environ.get("PLANT_GENOMICS_MCP_LIVE") == "1"
live_only = pytest.mark.skipif(not LIVE, reason="set PLANT_GENOMICS_MCP_LIVE=1 to run")


PUT_RESPONSE_TEMPLATE = """<!DOCTYPE html>
<html>
<head><title>NCBI BLAST</title></head>
<body>
<form>
<!--QBlastInfoBegin
    RID = {rid}
    RTOE = {rtoe}
QBlastInfoEnd
-->
</form>
</body>
</html>
"""


def _put_response(rid: str = "ABC123XYZ", rtoe: int = 0) -> str:
    return PUT_RESPONSE_TEMPLATE.format(rid=rid, rtoe=rtoe)


def _searchinfo_response(status: str) -> str:
    return f"""<!DOCTYPE html>
<html><body>
<!--QBlastInfoBegin
    Status={status}
QBlastInfoEnd
-->
</body></html>
"""


RESULT_REPORT = """BLASTP 2.15.0+

Query= test sequence
Length=120

                                                                  Score     E
Sequences producing significant alignments:                       (Bits)  Value  Ident

Q9FLJ2.1 RecName: Full=NAC domain-containing protein 100; Shor...  204     8e-65  66%
Q9FKA0.1 RecName: Full=NAC domain-containing protein 92; Short...  199     1e-63  66%
Q9FLR3.1 RecName: Full=NAC domain-containing protein 79; Short...  200     2e-63  64%

ALIGNMENTS
>Q9FLJ2.1 RecName: Full=NAC domain-containing protein 100; Short=ANAC100;
... full alignment text follows ...
"""


# ---------- pure-parser unit tests ----------


def test_parse_put_response_extracts_rid_and_rtoe() -> None:
    rid, rtoe = blast._parse_put_response(_put_response("RID12345", 27))
    assert rid == "RID12345"
    assert rtoe == 27


def test_parse_put_response_missing_rtoe_defaults_to_zero() -> None:
    text = "garbage<!--QBlastInfoBegin\n    RID = ABCDEF\nQBlastInfoEnd-->garbage"
    rid, rtoe = blast._parse_put_response(text)
    assert rid == "ABCDEF"
    assert rtoe == 0


def test_parse_put_response_missing_rid_raises() -> None:
    with pytest.raises(blast.UpstreamUnavailableError, match="missing RID"):
        blast._parse_put_response("no QBlastInfo block here")


@pytest.mark.parametrize(
    "raw,expected",
    [
        (_searchinfo_response("WAITING"), "WAITING"),
        (_searchinfo_response("READY"), "READY"),
        (_searchinfo_response("FAILED"), "FAILED"),
        (_searchinfo_response("UNKNOWN"), "UNKNOWN"),
        ("body with no Status=", "UNKNOWN"),
    ],
)
def test_parse_status_recognizes_all_four_states(raw: str, expected: str) -> None:
    assert blast._parse_status(raw) == expected


def test_parse_hit_table_extracts_accession_evalue_bitscore_and_description() -> None:
    hits = blast._parse_hit_table(RESULT_REPORT)
    assert len(hits) == 3
    first = hits[0]
    assert first["accession"] == "Q9FLJ2.1"
    assert first["bit_score"] == 204.0
    assert first["evalue"] == 8e-65
    assert first["identity"] == "66%"
    assert "NAC domain-containing protein 100" in first["description"]


def test_parse_hit_table_handles_missing_block() -> None:
    assert blast._parse_hit_table("BLASTP report with no hits at all") == []


def test_supported_program_rejects_unknown() -> None:
    with pytest.raises(blast.PlantGenomicsError, match="must be one of"):
        blast._supported_program("blastz")


# ---------- mocked end-to-end orchestrator tests ----------


@pytest.fixture(autouse=True)
def _no_sleep(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Skip the orchestrator's poll-interval sleep so mocked tests don't block 60s+.

    Bypassed for live tests (``test_live_*``) which hit real NCBI and must
    honor the per-RID 60s poll floor — without this gate the autouse mock
    collapses the live polling loop and raises NotFoundError in seconds.

    The poll loop's clock (``blast._clock``) advances by each skipped sleep, so
    the budget still runs out: on the real clock a skipped sleep takes no time
    and a search WAITING forever would poll forever.
    """
    if request.node.name.startswith("test_live_"):
        return
    clock = [0.0]

    async def _instant(seconds: float) -> None:
        clock[0] += seconds

    monkeypatch.setattr(asyncio, "sleep", _instant)
    monkeypatch.setattr(blast, "_clock", lambda: clock[0], raising=False)


@pytest.mark.asyncio
async def test_blast_sequence_submits_polls_once_then_fetches(
    httpx_mock: HTTPXMock,
) -> None:
    """Happy path — Put returns RID, one WAITING poll, then READY, then result."""
    # Put — POST to BASE_URL.
    httpx_mock.add_response(
        method="POST",
        url=blast.BASE_URL,
        text=_put_response("RID789", rtoe=0),
    )
    # First poll — WAITING.
    httpx_mock.add_response(
        method="GET",
        text=_searchinfo_response("WAITING"),
    )
    # Second poll — READY.
    httpx_mock.add_response(
        method="GET",
        text=_searchinfo_response("READY"),
    )
    # FORMAT_TYPE=Text fetch.
    httpx_mock.add_response(
        method="GET",
        text=RESULT_REPORT,
    )
    async with httpx.AsyncClient() as client:
        result = await blast.blast_sequence(
            client,
            "MNSAKQ",
            program="blastp",
            max_wait=300.0,
        )
    assert result["rid"] == "RID789"
    assert result["status"] == "READY"
    assert result["program"] == "blastp"
    assert result["database"] == "swissprot"
    assert result["hitCount"] == 3
    assert result["hits"][0]["accession"] == "Q9FLJ2.1"
    assert result["hits"][0]["identity"] == "66%"
    assert result["raw_report_truncated"] is False
    assert "BLASTP 2.15.0+" in result["raw_report_excerpt"]


@pytest.mark.asyncio
async def test_blast_sequence_status_failed_raises_upstream_unavailable(
    httpx_mock: HTTPXMock,
) -> None:
    httpx_mock.add_response(
        method="POST",
        url=blast.BASE_URL,
        text=_put_response("RIDFAIL", rtoe=0),
    )
    httpx_mock.add_response(
        method="GET",
        text=_searchinfo_response("FAILED"),
    )
    async with httpx.AsyncClient() as client:
        with pytest.raises(blast.UpstreamUnavailableError, match="Status=FAILED"):
            await blast.blast_sequence(client, "MNSAKQ", program="blastp", max_wait=300.0)


@pytest.mark.asyncio
async def test_blast_sequence_status_unknown_raises_not_found(
    httpx_mock: HTTPXMock,
) -> None:
    httpx_mock.add_response(
        method="POST",
        url=blast.BASE_URL,
        text=_put_response("RIDGONE", rtoe=0),
    )
    httpx_mock.add_response(
        method="GET",
        text=_searchinfo_response("UNKNOWN"),
    )
    async with httpx.AsyncClient() as client:
        with pytest.raises(blast.NotFoundError, match="Status=UNKNOWN"):
            await blast.blast_sequence(client, "MNSAKQ", program="blastp", max_wait=300.0)


@pytest.mark.asyncio
async def test_a_search_still_waiting_at_max_wait_is_an_outage_naming_its_rid(
    httpx_mock: HTTPXMock,
) -> None:
    """NCBI still has the search queued, so nothing is missing: it is not
    ``NotFoundError``, which a caller treats as final, but an outage naming the
    RID to re-poll (live 2026-09-30: RID BV98SFXM016 was still WAITING after
    720 s and again a minute later). An expired RID stays not found, below."""
    httpx_mock.add_response(
        method="POST",
        url=blast.BASE_URL,
        text=_put_response("RIDLATE", rtoe=0),
    )
    # Reusable WAITING poll — the orchestrator polls until max_wait elapses.
    httpx_mock.add_response(
        method="GET",
        text=_searchinfo_response("WAITING"),
        is_reusable=True,
    )
    async with httpx.AsyncClient() as client:
        with pytest.raises(
            blast.UpstreamUnavailableError,
            match=r"^\[UpstreamUnavailableError\] BLAST RID=RIDLATE still WAITING after "
            r"max_wait=120s",
        ):
            await blast.blast_sequence(
                client,
                "MNSAKQ",
                program="blastp",
                poll_interval=60.0,
                max_wait=120.0,
            )


# ---------- when the first poll comes (NCBI's per-RID and per-contact floors) ----------


def _poll_clock(
    httpx_mock: HTTPXMock,
    monkeypatch: pytest.MonkeyPatch,
    rtoe: int,
    statuses: list[str],
    poll_seconds: float = 0.0,
) -> tuple[list[float], list[float]]:
    """Mock one search whose polls answer ``statuses`` in turn, on a fake clock.

    ``asyncio.sleep`` advances the clock instead of waiting; each poll records
    the clock it arrived at, then takes ``poll_seconds`` of it. Returns
    (clock, poll times); clock[0] is the total time spent.
    """
    clock = [0.0]
    polls: list[float] = []

    async def _advance(seconds: float) -> None:
        clock[0] += seconds

    def _poll(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("FORMAT_TYPE") == "Text":
            return httpx.Response(200, text=RESULT_REPORT)
        polls.append(clock[0])
        clock[0] += poll_seconds
        return httpx.Response(200, text=_searchinfo_response(statuses[len(polls) - 1]))

    monkeypatch.setattr(asyncio, "sleep", _advance)
    monkeypatch.setattr(blast, "_clock", lambda: clock[0], raising=False)
    httpx_mock.add_response(method="POST", url=blast.BASE_URL, text=_put_response("RIDQ", rtoe))
    httpx_mock.add_callback(_poll, method="GET", is_reusable=True)
    return clock, polls


@pytest.mark.asyncio
async def test_an_estimate_longer_than_max_wait_polls_through_the_budget(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """NCBI's queue gave RTOEs in hours (27,439 s from a control submission).
    The first poll waited min(RTOE, max_wait), so it was also the last: the
    tool slept its whole budget, polled once, slept one more interval and
    raised. The polls now start at the per-RID floor, stop at max_wait, and the
    error carries the RID and the estimate."""
    clock, polls = _poll_clock(httpx_mock, monkeypatch, 27439, ["WAITING"] * 3)
    async with httpx.AsyncClient() as client:
        with pytest.raises(blast.UpstreamUnavailableError) as raised:
            await blast.blast_sequence(client, "MNSAKQ", poll_interval=60.0, max_wait=180.0)
    assert polls == [60.0, 120.0, 180.0]
    assert clock[0] == 180.0  # no sleep after the last poll the budget allows
    message = str(raised.value)
    assert message.startswith("[UpstreamUnavailableError] BLAST RID=RIDQ still WAITING")
    assert "RTOE=27439s" in message

    # Positive control: the same estimate, but NCBI is done by the second
    # poll, so the search returns its hits.
    httpx_mock.reset()
    clock, polls = _poll_clock(httpx_mock, monkeypatch, 27439, ["WAITING", "READY"])
    async with httpx.AsyncClient() as client:
        result = await blast.blast_sequence(client, "MNSAKQ", poll_interval=60.0, max_wait=180.0)
    assert polls == [60.0, 120.0]
    assert result["status"] == "READY"
    assert result["hitCount"] == 3
    assert result["elapsed_seconds"] == 120.0


@pytest.mark.asyncio
async def test_the_still_waiting_error_names_what_a_client_can_do(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The error said "re-poll later via fetch_result()" and the tool
    description "so the client can re-poll", but no MCP tool takes an RID.
    Both now say to retry with a larger max_wait; the RID stays, as NCBI's page."""
    from plant_genomics_mcp import server

    _poll_clock(httpx_mock, monkeypatch, 27439, ["WAITING"] * 3)
    async with httpx.AsyncClient() as client:
        with pytest.raises(blast.UpstreamUnavailableError) as raised:
            await blast.blast_sequence(client, "MNSAKQ", poll_interval=60.0, max_wait=180.0)
    message = str(raised.value)
    assert "re-poll" not in message and "fetch_result" not in message, message
    assert "retry the call" in message and "larger max_wait" in message, message
    assert message.endswith(f"{blast.BASE_URL}?CMD=Get&RID=RIDQ"), message
    # Control: what the caller needs to size a retry is still there.
    assert message.startswith("[UpstreamUnavailableError] BLAST RID=RIDQ still WAITING")
    assert "RTOE=27439s" in message

    (tool,) = [t for t in server.TOOLS if t.name == "blast_sequence"]
    description = tool.description or ""
    assert "re-poll" not in description, description
    assert "larger max_wait" in description, description
    assert "max_wait" in tool.input_schema["properties"]


@pytest.mark.asyncio
async def test_the_budget_counts_the_time_each_poll_takes(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``elapsed`` added up the sleeps only, so a poll that took 25 s went
    uncounted: with max_wait=180 a third poll went out at 230 s, and
    ``elapsed_seconds`` reported 120 for a search READY 170 s in."""
    clock, polls = _poll_clock(httpx_mock, monkeypatch, 27439, ["WAITING"] * 3, poll_seconds=25.0)
    async with httpx.AsyncClient() as client:
        with pytest.raises(blast.UpstreamUnavailableError, match="last poll at 170s"):
            await blast.blast_sequence(client, "MNSAKQ", poll_interval=60.0, max_wait=180.0)
    # Poll 2 is answered at 170 s; a third, at 230 s, would overrun the budget.
    assert polls == [60.0, 145.0]

    # Positive control: READY at the second poll answers, timed on the clock.
    httpx_mock.reset()
    clock, polls = _poll_clock(
        httpx_mock, monkeypatch, 27439, ["WAITING", "READY"], poll_seconds=25.0
    )
    async with httpx.AsyncClient() as client:
        result = await blast.blast_sequence(client, "MNSAKQ", poll_interval=60.0, max_wait=180.0)
    assert polls == [60.0, 145.0]
    assert result["status"] == "READY"
    assert result["elapsed_seconds"] == 170.0


@pytest.mark.asyncio
async def test_the_first_poll_waits_for_an_estimate_that_fits_and_at_least_ten_seconds(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """NCBI asks for no contact more often than once every 10 s; an RTOE of 0
    (or none in the Put response) polled at once."""
    # Positive control: an estimate inside the budget is waited out, as before.
    _clock, polls = _poll_clock(httpx_mock, monkeypatch, 45, ["READY"])
    async with httpx.AsyncClient() as client:
        result = await blast.blast_sequence(client, "MNSAKQ", max_wait=300.0)
    assert polls == [45.0]
    assert result["status"] == "READY"

    httpx_mock.reset()
    _clock, polls = _poll_clock(httpx_mock, monkeypatch, 0, ["READY"])
    async with httpx.AsyncClient() as client:
        result = await blast.blast_sequence(client, "MNSAKQ", max_wait=300.0)
    assert polls == [10.0]  # NCBI: at most one contact every 10 s
    assert result["status"] == "READY"


@pytest.mark.asyncio
async def test_blast_sequence_unknown_program_raises_before_submit(
    httpx_mock: HTTPXMock,
) -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(blast.PlantGenomicsError, match="must be one of"):
            await blast.blast_sequence(client, "MNSAKQ", program="blastz")
    # No HTTP call should have been made.
    assert not httpx_mock.get_requests()


@pytest.mark.asyncio
async def test_blast_sequence_database_defaults_per_program(
    httpx_mock: HTTPXMock,
) -> None:
    """blastn defaults to core_nt; the dispatched POST body carries it."""
    httpx_mock.add_response(
        method="POST",
        url=blast.BASE_URL,
        text=_put_response("RIDNT", rtoe=0),
    )
    httpx_mock.add_response(
        method="GET",
        text=_searchinfo_response("READY"),
    )
    httpx_mock.add_response(
        method="GET",
        text=RESULT_REPORT,
    )
    async with httpx.AsyncClient() as client:
        result = await blast.blast_sequence(
            client,
            "ACGTACGTACGT",
            program="blastn",
            max_wait=120.0,
        )
    assert result["database"] == "core_nt"
    put_request = httpx_mock.get_requests(method="POST")[0]
    # form-encoded body — assert the database param made the trip.
    assert b"DATABASE=core_nt" in put_request.content
    assert b"PROGRAM=blastn" in put_request.content


@pytest.mark.asyncio
async def test_blast_sequence_raw_report_truncated_when_huge(
    httpx_mock: HTTPXMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """raw_report_excerpt is capped; raw_report_truncated flips True."""
    monkeypatch.setattr(blast, "RAW_REPORT_CAP_BYTES", 100)
    big_report = RESULT_REPORT + ("X" * 5_000)
    httpx_mock.add_response(
        method="POST",
        url=blast.BASE_URL,
        text=_put_response("RIDBIG", rtoe=0),
    )
    httpx_mock.add_response(
        method="GET",
        text=_searchinfo_response("READY"),
    )
    httpx_mock.add_response(
        method="GET",
        text=big_report,
    )
    async with httpx.AsyncClient() as client:
        result = await blast.blast_sequence(client, "MNSAKQ", program="blastp", max_wait=300.0)
    assert result["raw_report_truncated"] is True
    assert len(result["raw_report_excerpt"].encode("utf-8")) <= 100


# ---------- Wave B4: semaphore + operator email ----------


def test_identity_params_uses_env_email(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PLANT_GENOMICS_MCP_NCBI_EMAIL", "ops@example.com")
    params = blast._identity_params()
    assert params["email"] == "ops@example.com"
    assert params["tool"] == "plant-genomics-mcp"


def test_identity_params_fallback_is_unmistakable_placeholder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fallback email when env unset must be:
    - a reserved/invalid domain so it cannot route to a real inbox
    - clearly identifying this tool so NCBI ops can pattern-match the
      traffic source if they ever need to.
    """
    monkeypatch.delenv("PLANT_GENOMICS_MCP_NCBI_EMAIL", raising=False)
    params = blast._identity_params()
    assert params["email"].endswith(".invalid"), params["email"]
    assert "plant-genomics-mcp" in params["email"], params["email"]


@pytest.mark.asyncio
async def test_blast_emits_email_warning_when_env_unset(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the operator hasn't set NCBI_EMAIL, ``blast_sequence`` emits a
    progress notification flagging the placeholder — the LLM client surfaces
    it so the operator notices before NCBI throttles them.
    """
    monkeypatch.delenv("PLANT_GENOMICS_MCP_NCBI_EMAIL", raising=False)
    captured: list[str] = []

    async def _send(_progress: float, _total: float | None, message: str | None) -> None:
        if message:
            captured.append(message)

    token = progress.set_reporter(progress.Reporter(_send))
    try:
        httpx_mock.add_response(method="POST", url=blast.BASE_URL, text=_put_response("REM1", 0))
        httpx_mock.add_response(method="GET", text=_searchinfo_response("READY"))
        httpx_mock.add_response(method="GET", text=RESULT_REPORT)
        async with httpx.AsyncClient() as client:
            await blast.blast_sequence(client, "MNSAKQ", program="blastp", max_wait=300.0)
    finally:
        progress.reset_reporter(token)
    assert any("PLANT_GENOMICS_MCP_NCBI_EMAIL" in m for m in captured), captured


@pytest.mark.asyncio
async def test_blast_no_email_warning_when_env_set(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PLANT_GENOMICS_MCP_NCBI_EMAIL", "ops@example.com")
    captured: list[str] = []

    async def _send(_progress: float, _total: float | None, message: str | None) -> None:
        if message:
            captured.append(message)

    token = progress.set_reporter(progress.Reporter(_send))
    try:
        httpx_mock.add_response(method="POST", url=blast.BASE_URL, text=_put_response("REM2", 0))
        httpx_mock.add_response(method="GET", text=_searchinfo_response("READY"))
        httpx_mock.add_response(method="GET", text=RESULT_REPORT)
        async with httpx.AsyncClient() as client:
            await blast.blast_sequence(client, "MNSAKQ", program="blastp", max_wait=300.0)
    finally:
        progress.reset_reporter(token)
    assert not any("PLANT_GENOMICS_MCP_NCBI_EMAIL" in m for m in captured), captured


@pytest.mark.asyncio
async def test_blast_semaphore_caps_concurrent_at_two(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Four parallel ``blast_sequence`` calls — the module-level
    semaphore must hold the in-flight count at <= MAX_CONCURRENT_BLAST.

    Stubs the three HTTP-bound helpers so the test doesn't need
    httpx_mock; the slow_submit stub yields the event loop via the
    captured real ``asyncio.sleep`` so other coroutines actually get
    a chance to enter the critical section.
    """
    assert blast.MAX_CONCURRENT_BLAST == 2
    in_flight = 0
    peak = 0

    async def slow_submit(*_args: object, **_kwargs: object) -> tuple[str, int]:
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        try:
            await _REAL_ASYNCIO_SLEEP(0.05)
        finally:
            in_flight -= 1
        return ("RIDSEM", 0)

    async def fast_poll(*_args: object, **_kwargs: object) -> str:
        return "READY"

    async def fast_fetch(*_args: object, **_kwargs: object) -> str:
        return RESULT_REPORT

    monkeypatch.setattr(blast, "submit", slow_submit)
    monkeypatch.setattr(blast, "poll_status", fast_poll)
    monkeypatch.setattr(blast, "fetch_result", fast_fetch)

    async with httpx.AsyncClient() as client:
        await asyncio.gather(
            *[
                blast.blast_sequence(client, "MNSAKQ", program="blastp", max_wait=10.0)
                for _ in range(4)
            ]
        )
    assert peak <= blast.MAX_CONCURRENT_BLAST, f"peak in-flight={peak} > cap"
    assert peak >= 2, f"semaphore unused — got peak={peak}, expected at least 2"


def test_blast_cap_works_on_a_second_event_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    """The cap was a module-level ``asyncio.Semaphore``, which binds to the first
    loop that waits on it: a second ``asyncio.run`` (a restarted host loop, the
    next test) raised ``RuntimeError: ... is bound to a different event loop``
    for any call that had to queue. Each loop now gets its own cap
    (``_http.UpstreamLimit``), still holding the in-flight count to two."""
    peaks: list[int] = []
    in_flight = 0

    async def slow_submit(*_args: object, **_kwargs: object) -> tuple[str, int]:
        nonlocal in_flight
        in_flight += 1
        peaks.append(in_flight)
        try:
            await _REAL_ASYNCIO_SLEEP(0.02)
        finally:
            in_flight -= 1
        return ("RIDLOOP", 0)

    async def fast_poll(*_args: object, **_kwargs: object) -> str:
        return "READY"

    async def fast_fetch(*_args: object, **_kwargs: object) -> str:
        return RESULT_REPORT

    monkeypatch.setattr(blast, "submit", slow_submit)
    monkeypatch.setattr(blast, "poll_status", fast_poll)
    monkeypatch.setattr(blast, "fetch_result", fast_fetch)

    async def three_at_once() -> list[dict]:
        async with httpx.AsyncClient() as client:
            return await asyncio.gather(
                *[
                    blast.blast_sequence(client, "MNSAKQ", program="blastp", max_wait=10.0)
                    for _ in range(3)
                ]
            )

    for _ in range(2):  # two loops, each with a call that has to queue
        results = asyncio.run(three_at_once())
        assert [r["rid"] for r in results] == ["RIDLOOP"] * 3
    assert max(peaks) == blast.MAX_CONCURRENT_BLAST, peaks


# ---------- live integration (real-execution check) ----------


# NCBI queues scripted searches behind interactive ones, and on most nights its
# estimate (RTOE) ran to hours, so waiting for hits failed every night at any
# budget the nightly can spend. The live check proves our side instead: NCBI
# accepts the Put, its RID and RTOE parse, and a poll answers a status NCBI
# defines. Hits are checked when the search is READY within this budget; three
# polls at the 60 s floor when the estimate is longer.
LIVE_BLAST_MAX_WAIT = 180.0
_STILL_WAITING = re.compile(
    r"^\[UpstreamUnavailableError\] BLAST RID=(?P<rid>[A-Z0-9]+) still WAITING after "
    r"max_wait=\d+s \(last poll at (?P<last>\d+)s; NCBI estimated RTOE=(?P<rtoe>\d+)s\)"
)


@pytest.fixture(scope="module")
def live_blastp() -> dict | blast.UpstreamUnavailableError:
    """One real search, read by both live tests below, so a night sends NCBI one.

    Returns the result when READY within the budget, or the still-WAITING
    error; any other error is raised.
    """
    # First 40 residues of NAC001 / NP_001185207.1 — should hit itself + paralogs.
    query = "MEDQVGFGFRPNDEELVGHYLRNKIESQTSRSAIEVDLNK"

    async def _search() -> dict:
        async with httpx.AsyncClient() as client:
            return await blast.blast_sequence(
                client,
                query,
                program="blastp",
                database="swissprot",
                hitlist_size=5,
                poll_interval=60.0,
                max_wait=LIVE_BLAST_MAX_WAIT,
            )

    try:
        return asyncio.run(_search())
    except blast.UpstreamUnavailableError as err:
        if not _STILL_WAITING.match(str(err)):
            raise
        return err


@live_only
@pytest.mark.timeout(LIVE_BLAST_MAX_WAIT + 120)
def test_live_blastp_search_is_accepted_and_polled(
    live_blastp: dict | blast.UpstreamUnavailableError,
) -> None:
    """NCBI took the search, we read its RID and RTOE, and a poll answered."""
    if isinstance(live_blastp, blast.UpstreamUnavailableError):
        # The message is the product's: RID and RTOE parsed from the Put, and
        # WAITING read from NCBI's poll answer.
        assert _STILL_WAITING.match(str(live_blastp)), str(live_blastp)
        print(f"live BLAST: {live_blastp}")
    else:
        print(f"live BLAST: RID={live_blastp['rid']} READY, {live_blastp['hitCount']} hits")
        assert live_blastp["status"] == "READY"
        assert re.fullmatch(r"[A-Z0-9]+", live_blastp["rid"])


@live_only
def test_live_blastp_hits_parse_when_ready(
    live_blastp: dict | blast.UpstreamUnavailableError,
) -> None:
    """The hit table parses, when NCBI finished inside the budget.

    Skipped, with the RID and estimate in the reason, when it did not: the
    hits were not checked, and the summary's skip table says so.
    """
    if isinstance(live_blastp, blast.UpstreamUnavailableError):
        pytest.skip(f"BLAST hits not checked, the search was not READY in time: {live_blastp}")
    # HITLIST_SIZE reached NCBI: it asked for 5 hits and sent no more.
    assert 1 <= live_blastp["hitCount"] <= 5
    # Top hit should be a NAC-family protein.
    top = live_blastp["hits"][0]
    assert top["accession"]
    assert top["description"]


# ---------- the Put form, read back (#96 mutation survivors) ----------
# NCBI's URL API takes the search as form fields on a POST (CMD=Put, PROGRAM,
# DATABASE, QUERY, HITLIST_SIZE, EXPECT, FORMAT_TYPE, MEGABLAST=on for
# megablast). No test read the form, so a renamed or re-cased field survived.

_EMAIL = "tests@example.org"


def _form(request: httpx.Request) -> dict[str, str]:
    parsed = parse_qs(request.content.decode(), keep_blank_values=True)
    assert all(len(v) == 1 for v in parsed.values()), parsed
    return {k: v[0] for k, v in parsed.items()}


def _put_form(**search: str) -> dict[str, str]:
    return {
        "CMD": "Put",
        "FORMAT_TYPE": "Text",
        **search,
        "tool": blast.TOOL_ID,
        "email": _EMAIL,
    }


@pytest.mark.asyncio
async def test_the_put_form_carries_the_search_as_asked(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PLANT_GENOMICS_MCP_NCBI_EMAIL", _EMAIL)
    httpx_mock.add_response(
        method="POST", url=blast.BASE_URL, text=_put_response("RID1", 7), is_reusable=True
    )
    searches = [
        ("blastn", True, {"MEGABLAST": "on"}),
        # MEGABLAST only for blastn, and only when asked.
        ("blastn", False, {}),
        ("blastp", True, {}),
    ]
    async with httpx.AsyncClient() as client:
        for program, megablast, extra in searches:
            rid_rtoe = await blast.submit(
                client,
                "ACGTACGT",
                program,
                "core_nt",
                hitlist_size=5,
                expect=0.001,
                megablast=megablast,
            )
            assert rid_rtoe == ("RID1", 7)
            request = httpx_mock.get_requests()[-1]
            assert _form(request) == _put_form(
                PROGRAM=program,
                DATABASE="core_nt",
                QUERY="ACGTACGT",
                HITLIST_SIZE="5",
                EXPECT="0.001",
                **extra,
            ), (program, megablast)
            assert request.method == "POST"
            assert request.extensions["timeout"]["read"] == blast.DEFAULT_TIMEOUT


@pytest.mark.asyncio
async def test_blast_sequence_defaults_reach_the_put_form(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PLANT_GENOMICS_MCP_NCBI_EMAIL", _EMAIL)
    httpx_mock.add_response(method="POST", url=blast.BASE_URL, text=_put_response("RID2", 0))
    httpx_mock.add_response(method="GET", text=_searchinfo_response("READY"))
    httpx_mock.add_response(method="GET", text=RESULT_REPORT)
    async with httpx.AsyncClient() as client:
        result = await blast.blast_sequence(client, "MNSAKQ", max_wait=300.0)
    assert result["rid"] == "RID2"
    (put,) = httpx_mock.get_requests(method="POST")
    assert _form(put) == _put_form(
        PROGRAM="blastp",
        DATABASE="swissprot",
        QUERY="MNSAKQ",
        HITLIST_SIZE="10",
        EXPECT="10.0",
    )


@pytest.mark.asyncio
async def test_a_refused_put_is_named_and_the_submission_is_reported(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    httpx_mock.add_response(method="POST", url=blast.BASE_URL, status_code=400, text="bad")
    httpx_mock.add_response(method="POST", url=blast.BASE_URL, text=_put_response("RID3", 12))
    sent: list[str | None] = []

    async def _send(_p: float, _t: float | None, message: str | None) -> None:
        sent.append(message)

    token = progress.set_reporter(progress.Reporter(_send))
    try:
        async with httpx.AsyncClient() as client:
            with pytest.raises(PlantGenomicsError, match=r"^BLAST Put → HTTP 400"):
                await blast.submit(
                    client,
                    "MNSAKQ",
                    "blastp",
                    "swissprot",
                    hitlist_size=10,
                    expect=10.0,
                    megablast=False,
                )
            # Positive control: the next Put is read and reported.
            assert await blast.submit(
                client,
                "MNSAKQ",
                "blastp",
                "swissprot",
                hitlist_size=10,
                expect=10.0,
                megablast=False,
            ) == ("RID3", 12)
    finally:
        progress.reset_reporter(token)
    assert sent[-1] == "BLAST submitted — RID=RID3, RTOE=12s (program=blastp, db=swissprot)"


def test_the_live_search_runs_inside_a_timeout_that_covers_its_budget() -> None:
    """The live search runs in the setup of the first test that asks for it;
    that test's own timeout must cover the search's budget, or pytest-timeout
    kills the search before the tool can say it is still waiting."""
    names = [n for n in globals() if n.startswith("test_live_blastp_")]
    assert names[0] == "test_live_blastp_search_is_accepted_and_polled", names
    marks = [
        m
        for m in getattr(test_live_blastp_search_is_accepted_and_polled, "pytestmark", [])
        if m.name == "timeout"
    ]
    assert marks, "the live BLAST test has no timeout of its own"
    assert marks[0].args[0] > LIVE_BLAST_MAX_WAIT


def test_every_text_a_client_reads_names_the_outage_for_a_slow_search() -> None:
    """The tool's description, each of its parameters and the BLAST prompt are
    what a client reads before calling: none may still promise NotFoundError
    for a search past max_wait (#224 review: the max_wait parameter did)."""
    from plant_genomics_mcp import prompts, server

    tool = next(t for t in server.TOOLS if t.name == "blast_sequence")
    params = {k: v.get("description", "") for k, v in tool.input_schema["properties"].items()}
    prompt = prompts._render_find_homologs("MEDQ", "blastp")
    for where, text in [("tool", tool.description or ""), ("prompt", prompt), *params.items()]:
        assert "NotFoundError" not in text, where
    for text in (tool.description or "", params["max_wait"], prompt):
        assert "UpstreamUnavailableError" in text, text


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["poll_interval", "max_wait", "expect"])
@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
async def test_a_non_finite_number_is_refused_before_any_request(
    httpx_mock: HTTPXMock, field: str, value: float
) -> None:
    """Fuzz issue 261: NaN passed every comparison guard (each is False for
    NaN), so ``poll_interval`` reached ``asyncio.sleep`` as a raw ValueError,
    a NaN ``max_wait`` reported a false "still WAITING" without polling, and
    an infinite one polled forever. Refused before NCBI is asked. Positive
    control, same test: the same field finite runs the whole search."""
    async with httpx.AsyncClient() as client:
        with pytest.raises(InvalidArguments, match=f"{field} must be a finite number"):
            await blast.blast_sequence(client, "MNSAKQ", **{field: value})
        assert httpx_mock.get_requests() == []
        httpx_mock.add_response(method="POST", url=blast.BASE_URL, text=_put_response("RID1"))
        httpx_mock.add_response(method="GET", text=_searchinfo_response("READY"))
        httpx_mock.add_response(method="GET", text=RESULT_REPORT)
        finite = {"poll_interval": 60.0, "max_wait": 300.0, "expect": 1e-3}[field]
        result = await blast.blast_sequence(client, "MNSAKQ", **{field: finite})
    assert result["rid"] == "RID1" and result["status"] == "READY"
