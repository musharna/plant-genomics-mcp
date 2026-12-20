"""Server handlers and argument checks the mutation run (#96) found unread.

The resource, prompt and stdio handlers were reached only by the opt-in stdio
smoke test (a subprocess, run in CI but not by mutmut), so these drive them
in-process. Messages are pinned whole: a refusal is the caller's only
diagnostic, and an ``in`` check passes on a garbled one.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from mcp import Client, ClientSession
from mcp.shared.exceptions import MCPError
from mcp.shared.memory import create_client_server_memory_streams
from mcp.types import INVALID_PARAMS, ErrorData

from plant_genomics_mcp import prompts, quickgo, resources, server, uniprot
from plant_genomics_mcp.errors import InvalidArguments

# ---------- resources and prompts, through a client ----------

# Both are built from the organism registry alone, so a second read is identical.
_STATIC = ["pgmcp://organisms/coverage", "pgmcp://organisms/phytozome"]


@pytest.mark.asyncio
async def test_resources_are_listed_and_read_through_a_client() -> None:
    async with Client(server.server) as client:
        listed = await client.list_resources()
        read = {uri: await client.read_resource(uri) for uri in _STATIC}
    assert [(str(r.uri), r.mime_type) for r in listed.resources] == [
        ("pgmcp://cache/stats", "application/json"),
        ("pgmcp://organisms/phytozome", "application/json"),
        ("pgmcp://backends/status", "application/json"),
        ("pgmcp://organisms/coverage", "text/markdown"),
    ]
    for uri, result in read.items():
        [direct] = list(await resources.read_resource(uri))
        [content] = result.contents
        assert str(content.uri) == uri
        assert content.mime_type == direct.mime_type
        assert content.text == direct.content  # type: ignore[union-attr]
    assert (
        read["pgmcp://organisms/coverage"]
        .contents[0]
        .text.startswith(  # type: ignore[union-attr]
            "# Organism Coverage Matrix"
        )
    )


@pytest.mark.asyncio
async def test_prompts_are_listed_and_rendered_through_a_client() -> None:
    args = {"locus": "AT1G01010"}
    async with Client(server.server) as client:
        listed = await client.list_prompts()
        rendered = await client.get_prompt("analyze_locus", args)
    assert [p.name for p in listed.prompts] == [
        "analyze_locus",
        "find_homologs",
        "biological_context",
    ]
    direct = await prompts.get_prompt("analyze_locus", args)
    # The client adds serverInfo under meta; the rest is what the prompt module rendered.
    assert rendered.model_dump(exclude={"meta"}) == direct.model_dump(exclude={"meta"})
    assert "AT1G01010" in rendered.messages[0].content.text  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_prompt_and_resource_refusals_reach_the_client_whole() -> None:
    # mcp 2.4.0 sends any handler exception other than MCPError as a bare
    # "Internal server error" (live nightly 50502996489), so both handlers raise
    # MCPError with the message themselves.
    async with Client(server.server) as client:
        with pytest.raises(MCPError) as prompt_refusal:
            await client.get_prompt("nope", {})
        with pytest.raises(MCPError) as resource_refusal:
            await client.read_resource("pgmcp://nope")
        # The same session still serves both.
        await client.get_prompt("analyze_locus", {"locus": "AT1G01010"})
        await client.read_resource(_STATIC[0])
    assert prompt_refusal.value.error == ErrorData(
        code=INVALID_PARAMS, message="[NotFoundError] unknown prompt: 'nope'"
    )
    assert resource_refusal.value.error == ErrorData(
        code=INVALID_PARAMS, message="unknown resource URI: pgmcp://nope"
    )


@pytest.mark.asyncio
async def test_the_stdio_entry_point_serves_the_tool_catalog(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``_serve`` over memory streams in place of stdin/stdout."""
    async with create_client_server_memory_streams() as (client_streams, server_streams):

        @contextlib.asynccontextmanager
        async def fake_stdio() -> AsyncIterator[Any]:
            yield server_streams

        monkeypatch.setattr(server, "stdio_server", fake_stdio)
        serving = asyncio.create_task(server._serve())

        async def answered(call: Any) -> Any:
            """``call``'s result, or the error that stopped the server first (no hang)."""
            work = asyncio.ensure_future(call)
            done, _ = await asyncio.wait({work, serving}, return_when=asyncio.FIRST_COMPLETED)
            if work in done:
                return work.result()
            work.cancel()
            serving.result()  # re-raises the server's own error
            raise AssertionError("_serve returned without answering")

        try:
            async with ClientSession(*client_streams) as session:
                init = await answered(session.initialize())
                tools = await answered(session.list_tools())
        finally:
            if not serving.done():
                serving.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await serving
    assert init.server_info.name == "plant-genomics-mcp"
    assert sorted(t.name for t in tools.tools) == sorted(str(t.name) for t in server.TOOLS)


# ---------- argument checks ----------


def _nest(levels: int) -> Any:
    value: Any = 1
    for _ in range(levels):
        value = [value]
    return value


def test_depth_is_checked_past_a_scalar_sibling() -> None:
    """The scalar is popped first; the walk must go on to its nested sibling."""
    assert server._MAX_ARGUMENT_DEPTH == 32
    assert server._exceeds_depth([_nest(32), 1]) is True
    assert server._exceeds_depth([_nest(31), 1]) is False


def test_schema_refusals_name_the_path_or_only_the_message() -> None:
    with pytest.raises(InvalidArguments) as nested:
        server._validate_arguments("batch_ensembl_plants_lookup_locus", {"loci": ["AT1G01010", 5]})
    with pytest.raises(InvalidArguments) as top:
        server._validate_arguments("locus_go_annotations", {})
    assert str(nested.value) == (
        "[InvalidArguments] batch_ensembl_plants_lookup_locus: loci/1: 5 is not of type 'string'"
    )
    assert (
        str(top.value) == "[InvalidArguments] locus_go_annotations: 'locus' is a required property"
    )
    server._validate_arguments("locus_go_annotations", {"locus": "AT1G01010"})


def test_a_bad_omit_switch_names_every_accepted_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PLANT_GENOMICS_MCP_OMIT_OUTPUT_SCHEMAS", "maybe")
    with pytest.raises(ValueError) as bad:
        server.omit_output_schemas()
    assert str(bad.value) == (
        "PLANT_GENOMICS_MCP_OMIT_OUTPUT_SCHEMAS must be one of 1/true/yes/on or "
        "0/false/no/off, got 'maybe'"
    )
    monkeypatch.setenv("PLANT_GENOMICS_MCP_OMIT_OUTPUT_SCHEMAS", "yes")
    assert server.omit_output_schemas() is True


# ---------- batch_locus_call ----------


@pytest.mark.asyncio
async def test_batch_locus_call_refusals_are_exact_and_a_valid_batch_dispatches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def refused(tool: str, shared: dict[str, Any]) -> str:
        with pytest.raises(InvalidArguments) as err:
            await server._batch_locus_call(None, tool, ["AT1G01010"], shared)
        return str(err.value)

    assert await refused("blast_sequence", {}) == (
        "[InvalidArguments] batch_locus_call: 'blast_sequence' is not a locus-keyed tool"
    )
    assert await refused("locus_go_annotations", {"cursor": "x", "locus": "y"}) == (
        "[InvalidArguments] batch_locus_call: args may not carry locus, cursor"
    )
    # The deprecated alias is renamed before validation, so it meets the batch's own locus.
    assert await refused("string_interactions", {"locus_or_accession": "x"}) == (
        "[InvalidArguments] string_interactions: pass 'locus' or its deprecated alias "
        "'locus_or_accession', not both"
    )

    sent: list[tuple[str, dict[str, Any]]] = []

    async def dispatch(name: str, args: dict[str, Any], client: Any = None) -> dict[str, Any]:
        sent.append((name, args))
        return {"locus": args["locus"]}

    monkeypatch.setattr(server, "_dispatch", dispatch)
    out = await server._batch_locus_call(
        None,
        "locus_go_annotations",
        ["AT1G01010", "AT1G01020"],
        {"limit": 5},
    )
    assert sorted(sent, key=lambda s: s[1]["locus"]) == [
        ("locus_go_annotations", {"limit": 5, "locus": "AT1G01010"}),
        ("locus_go_annotations", {"limit": 5, "locus": "AT1G01020"}),
    ]
    assert out["count"] == 2 and out["errors"] == {}, out


# ---------- locus_go_annotations ----------


@pytest.mark.asyncio
async def test_locus_go_annotations_passes_organism_limit_and_cursor_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, Any, tuple[Any, ...], dict[str, Any]]] = []

    async def lookup_locus(client: Any, *a: Any, **kw: Any) -> dict[str, Any]:
        calls.append(("uniprot", client, a, kw))
        return {"primaryAccession": "Q9XYZ1"}

    async def lookup_by_uniprot(client: Any, *a: Any, **kw: Any) -> dict[str, Any]:
        calls.append(("quickgo", client, a, kw))
        return {"accession": a[0], "annotations": []}

    monkeypatch.setattr(uniprot, "lookup_locus", lookup_locus)
    monkeypatch.setattr(quickgo, "lookup_by_uniprot", lookup_by_uniprot)
    async with httpx.AsyncClient() as client:
        out = await server._dispatch(
            "locus_go_annotations",
            {"locus": "LOC_Os01g01010", "organism": "oryza_sativa", "limit": 7, "cursor": "c1"},
            client,
        )
    assert calls == [
        ("uniprot", client, ("LOC_Os01g01010",), {"organism": "oryza_sativa"}),
        ("quickgo", client, ("Q9XYZ1",), {"limit": 7, "cursor": "c1"}),
    ]
    assert out == {"locus": "LOC_Os01g01010", "accession": "Q9XYZ1", "annotations": []}
