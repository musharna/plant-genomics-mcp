"""run.py's transcript reading: a tool call Claude Code refused is not a call.

Event shapes are copied from a real transcript (2026-12-02 ToolUniverse
head-to-head, mcp h15 run 1): a bare tool name refused with a
``<tool_use_error>``, then the prefixed call that reached the server.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

AGENT_QA = Path(__file__).resolve().parent.parent / "benchmarks" / "agent_qa"
sys.path.insert(0, str(AGENT_QA))

import run  # noqa: E402

TOOLS = ["mcp__plant-genomics__gramene_homologs"]
SERVERS = [{"name": "plant-genomics", "status": "connected"}]


def _transcript(*pairs: tuple[str, object, bool]) -> str:
    """One init event, a (name, result content, is_error) pair per call, a result."""
    events: list[dict] = [
        {"type": "system", "subtype": "init", "tools": TOOLS, "mcp_servers": SERVERS}
    ]
    for i, (name, content, is_error) in enumerate(pairs):
        use = {"type": "tool_use", "id": f"toolu_{i}", "name": name, "input": {}}
        res = {"type": "tool_result", "tool_use_id": f"toolu_{i}", "content": content}
        if is_error:
            res["is_error"] = True
        events.append({"type": "assistant", "message": {"content": [use]}})
        events.append({"type": "user", "message": {"content": [res]}})
    events.append({"type": "result", "result": "ANSWER: 4:1", "total_cost_usd": 0.01})
    return "\n".join(json.dumps(e) for e in events)


REFUSED = (
    "gramene_homologs",
    "<tool_use_error>Error: No such tool available: gramene_homologs</tool_use_error>",
    True,
)
REAL = ("mcp__plant-genomics__gramene_homologs", '{"locus":"AT4G33030","total":1}', False)
UPSTREAM_FAIL = (
    "mcp__plant-genomics__gramene_homologs",
    "[UpstreamUnavailableError] Ensembl exhausted 3 retries",
    True,
)


def test_refused_call_is_not_counted_and_the_real_one_is() -> None:
    t = run.parse_transcript(_transcript(REFUSED, REAL))
    assert t["tool_calls"] == ["mcp__plant-genomics__gramene_homologs"]
    assert t["rejected_calls"] == ["gramene_homologs"]
    assert run.validity("mcp", 0, t) == (True, None)


def test_a_call_that_reached_the_server_and_failed_upstream_still_counts() -> None:
    t = run.parse_transcript(_transcript(UPSTREAM_FAIL, REAL))
    assert t["tool_calls"] == [REAL[0], REAL[0]]
    assert t["rejected_calls"] == []


def test_a_run_with_only_refused_calls_made_no_tool_call() -> None:
    valid = run.parse_transcript(_transcript(REAL))
    assert run.validity("mcp", 0, valid) == (True, None)
    refused_only = run.parse_transcript(_transcript(REFUSED))
    assert run.validity("mcp", 0, refused_only) == (False, "no tool call")
