"""Untrusted tool arguments are checked against the schema the server advertises.

Every tool in ``server.TOOLS`` ships a full JSON Schema — property types,
``required``, ``additionalProperties: False`` — and nothing enforced it. The
mcp SDK's lowlevel ``Server`` does not validate ``arguments`` against a tool's
``inputSchema`` before handing them to the call handler, so a JSON value of
the wrong shape reached helpers annotated ``str | int`` and crashed on
whatever they touched first.

The nightly fuzz (issue #118) found one instance: ``organism: 3.5`` raising
``AttributeError: 'float' object has no attribute 'strip'`` out of
``organisms.resolve``. The instance is not the mechanism — the same hole was
open on every string field, because ``validators.assert_valid_locus``,
``assert_valid_agi``, ``assert_valid_jaspar_matrix_id`` and
``assert_no_path_metachars`` all raise a bare ``TypeError`` on a non-``str``.
Guarding ``resolve`` alone would have closed one door in a corridor.

So the check lives at the boundary the untrusted arguments cross,
``server._call_tool``, and is driven by each tool's own declared schema: a
tool added later inherits it by declaring a schema, not by remembering a
guard. ``_dispatch`` is deliberately left unguarded — it is the trusted
in-process entry point, and its ``unknown tool`` contract is asserted in
tests/test_server_dispatch.py.

Each test below pairs the refusal with the legitimate call in the same test:
a validator that refused everything would satisfy a one-sided assertion.
"""

from __future__ import annotations

import socket
from typing import Any, cast

import pytest
from jsonschema import Draft202012Validator
from mcp import types

from plant_genomics_mcp import batch, ensembl_plants, server, string_db
from tests.test_progress_bridge import _Ctx, _params, _RecordingSession

# The tool used for the behavioural tests: two declared properties, one
# required string and one optional ``["string", "integer"]`` — the exact
# shape the fuzz crash arrived through.
TOOL = "ensembl_plants_lookup_locus"


async def _call(name: str, arguments: dict[str, Any]) -> types.CallToolResult:
    """Drive the real call handler, the way a client's request reaches it."""
    ctx = _Ctx(session=_RecordingSession(), meta={})
    return await server._call_tool(cast(Any, ctx), _params(name, arguments))


def _text(result: types.CallToolResult) -> str:
    """The single text block of a result, checked as the wire contract has it."""
    assert len(result.content) == 1
    block = result.content[0]
    assert block.type == "text"
    return block.text


@pytest.fixture
def recorded_backend(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    """Record every backend call so "never reached the backend" is assertable."""
    calls: list[tuple[str, dict[str, Any]]] = []

    async def ok(client: Any, locus: str, **kwargs: Any) -> dict[str, Any]:
        calls.append((locus, kwargs))
        return {"locus": locus}

    monkeypatch.setattr(ensembl_plants, "lookup_locus", ok)
    return calls


# A JSON value can decode to any of these; none of them is a string or an
# integer, and every one of them reached ``organisms.resolve`` before this.
# ``True`` is here because JSON Schema does not count a boolean as an integer
# even though Python's ``isinstance(True, int)`` does — the old code returned
# OrganismNotFound for it by accident, not by design.
@pytest.mark.parametrize("bad_organism", [3.5, None, [1, 2], {"a": 1}, True])
@pytest.mark.asyncio
async def test_a_wrong_typed_argument_is_refused_before_any_backend_runs(
    bad_organism: Any, recorded_backend: list[tuple[str, dict[str, Any]]]
) -> None:
    """Issue #118's crash, at the boundary it actually arrives through.

    The assertion is not "an error came back" — a leaked ``AttributeError``
    also comes back as an error result, which is exactly how this shipped.
    It is that the error carries the documented ``[ClassName]`` prefix, names
    the tool and the offending field, and that no backend ran.
    """
    err = await _call(TOOL, {"locus": "AT1G01010", "organism": bad_organism})

    assert err.is_error is True
    text = _text(err)
    assert text.startswith("[InvalidArguments] "), text
    assert TOOL in text and "organism" in text, text
    # The old failure mode, spelled out so this cannot pass on it again.
    assert "strip" not in text and "AttributeError" not in text, text
    assert recorded_backend == []

    # Positive control, same test: the identical call with a value the schema
    # allows reaches the backend untouched.
    res = await _call(TOOL, {"locus": "AT1G01010", "organism": "oryza_sativa"})
    assert not res.is_error, _text(res)
    assert recorded_backend == [("AT1G01010", {"organism": "oryza_sativa"})]


@pytest.mark.asyncio
async def test_a_missing_required_argument_names_the_argument(
    recorded_backend: list[tuple[str, dict[str, Any]]],
) -> None:
    """``args["locus"]`` used to raise ``KeyError``, which reaches the client
    as the bare text ``'locus'`` — no type, no tool, no hint."""
    err = await _call(TOOL, {})

    assert err.is_error is True
    text = _text(err)
    assert text.startswith("[InvalidArguments] "), text
    assert "locus" in text, text
    assert recorded_backend == []

    res = await _call(TOOL, {"locus": "AT1G01010"})
    assert not res.is_error, _text(res)
    assert recorded_backend == [("AT1G01010", {"organism": "arabidopsis_thaliana"})]


@pytest.mark.asyncio
async def test_an_undeclared_argument_is_refused_rather_than_ignored(
    recorded_backend: list[tuple[str, dict[str, Any]]],
) -> None:
    """A typo in an optional argument silently ran against the default.

    ``organsim`` is not ``organism``: every schema here declares
    ``additionalProperties: False``, so the call is a contract violation, but
    before enforcement it ran happily and answered about Arabidopsis.
    """
    err = await _call(TOOL, {"locus": "AT1G01010", "organsim": "oryza_sativa"})

    assert err.is_error is True
    text = _text(err)
    assert text.startswith("[InvalidArguments] "), text
    assert "organsim" in text, text
    assert recorded_backend == []

    res = await _call(TOOL, {"locus": "AT1G01010", "organism": "oryza_sativa"})
    assert not res.is_error, _text(res)
    assert recorded_backend == [("AT1G01010", {"organism": "oryza_sativa"})]


def test_every_advertised_tool_has_an_enforceable_schema() -> None:
    """Coverage lock: the guard is only as wide as the schema registry.

    A tool added to ``TOOLS`` without a strict schema would be dispatched with
    unchecked arguments and no test would notice, so the three properties the
    enforcement leans on are asserted for all of them here.
    """
    assert {tool.name for tool in server.TOOLS} == set(server._TOOL_SCHEMAS)
    assert len(server.TOOLS) == len(server._TOOL_SCHEMAS) > 0

    for tool in server.TOOLS:
        schema = tool.input_schema
        Draft202012Validator.check_schema(schema)
        assert schema.get("additionalProperties") is False, tool.name
        # The Anthropic Messages API refuses a top-level combinator with a 400
        # that fails every request carrying the tool list, not just this tool.
        assert not {"oneOf", "anyOf", "allOf"} & set(schema), tool.name
        if tool.name in _EITHER_OF:
            assert schema["required"] == [], tool.name
            assert _EITHER_OF[tool.name] <= set(schema["properties"]), tool.name
        else:
            assert schema.get("required"), tool.name


# Tools named by either of two arguments. JSON Schema can only say "exactly
# one" with a top-level oneOf (refused above), so the backend says it, before
# any request: see the test below.
_EITHER_OF: dict[str, set[str]] = {"gene_tree_members": {"gene_tree_id", "locus"}}


@pytest.mark.parametrize(
    "arguments", [{}, {"gene_tree_id": "EPlGT00940000167082", "locus": "AT1G01010"}]
)
@pytest.mark.asyncio
async def test_an_either_of_tool_refuses_neither_and_both_before_any_request(
    arguments: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """``required: []`` lets these past the schema check, so the refusal is
    the backend's: typed, naming both arguments, and before the wire.
    Positive control, same test: one of them alone is served."""
    sent: list[str] = []

    async def fake_get(client: Any, path: str, *a: Any, **kw: Any) -> dict[str, Any]:
        sent.append(path)
        return {"id": "EPlGT01160000455820", "members": []}

    monkeypatch.setattr(ensembl_plants, "_get", fake_get)
    err = await _call("gene_tree_members", arguments)

    assert err.is_error is True
    text = _text(err)
    assert text.startswith("[InvalidArguments] "), text
    assert "gene_tree_id" in text and "locus" in text, text
    assert sent == []

    res = await _call("gene_tree_members", {"locus": "AT1G01010"})
    assert not res.is_error, _text(res)
    assert sent == ["/genetree/member/id/arabidopsis_thaliana/AT1G01010"]


@pytest.mark.parametrize("tool", server.TOOLS, ids=lambda t: str(t.name))
@pytest.mark.asyncio
async def test_no_tool_accepts_an_undeclared_argument(tool: types.Tool) -> None:
    """The same refusal, driven through all 50 schemas.

    Safe to run without mocking any backend: every schema declares required
    properties, so each of these calls is refused during validation and
    nothing dispatches. If that ever stops being true this test starts making
    live network calls and the schema lock above fails first, by design.
    """
    err = await _call(str(tool.name), {"__not_a_declared_argument__": 1})

    assert err.is_error is True
    assert _text(err).startswith("[InvalidArguments] "), _text(err)


@pytest.mark.asyncio
async def test_the_real_dispatch_arm_refuses_the_value_instead_of_crashing_in_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real execution: no backend stub, the arm a client's call actually runs.

    The mocked tests above cannot see issue #118's crash — with a stub in
    place the float sailed through to the stub and the call *succeeded*. The
    crash lived one layer deeper, inside the real ``ensembl_plants`` arm,
    where ``organisms.resolve(3.5)`` raised ``AttributeError`` and
    ``_call_tool`` returned it as the bare text ``'float' object has no
    attribute 'strip'`` — an error result, so a test asserting only
    ``is_error`` passes on the bug.

    Sockets are blocked so this can never become a live call: a well-formed
    call that got past validation fails at the socket instead of going to
    Ensembl. That is the positive control below — the legitimate call must
    fail for a *different* reason than the malformed one, which is what
    proves validation let it through rather than refusing everything. httpx
    runs its transport inside a TaskGroup, so the guard's own message is
    wrapped by the time it reaches the wire; the load-bearing assertion is
    that the failure is not an ``InvalidArguments`` refusal.
    """

    def _no_network(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", _no_network)

    err = await _call(TOOL, {"locus": "AT1G01010", "organism": 3.5})
    assert err.is_error is True
    text = _text(err)
    assert text.startswith("[InvalidArguments] "), text
    assert "strip" not in text and "network access attempted" not in text, text

    passed = await _call(TOOL, {"locus": "AT1G01010", "organism": "oryza_sativa"})
    assert passed.is_error is True
    assert not _text(passed).startswith("[InvalidArguments] "), _text(passed)


@pytest.mark.asyncio
async def test_an_unknown_tool_still_reports_itself_as_unknown() -> None:
    """Validation must not swallow the unknown-tool path.

    There is no schema to check an unknown name against; the call has to fall
    through to ``_dispatch``, whose ``unknown tool:`` message is the contract
    tests/test_server_dispatch.py pins.
    """
    err = await _call("not_a_real_tool", {"locus": "AT1G01010"})

    assert err.is_error is True
    assert "unknown tool: not_a_real_tool" in _text(err)


@pytest.mark.parametrize(
    ("tool", "module", "attr", "new", "old", "value"),
    [
        (
            "string_interactions",
            string_db,
            "lookup_partners",
            "locus",
            "locus_or_accession",
            "AT1G19850",
        ),
        (
            "batch_string_interactions",
            batch,
            "batch_string_interactions",
            "loci",
            "loci_or_accessions",
            ["AT1G19850"],
        ),
    ],
)
@pytest.mark.asyncio
async def test_string_takes_the_shared_name_and_still_its_deprecated_one(
    tool: str,
    module: Any,
    attr: str,
    new: str,
    old: str,
    value: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#129: ``locus`` / ``loci`` like every other tool, advertised as required;
    the pre-#129 name is mapped onto it before validation, not advertised."""
    calls: list[Any] = []

    async def rec(client: Any, ident: Any, **kwargs: Any) -> dict[str, Any]:
        calls.append(ident)
        return {"stub": True}

    monkeypatch.setattr(module, attr, rec)
    schema = server._TOOL_SCHEMAS[tool]
    assert schema["required"] == [new] and old not in schema["properties"]

    for name in (new, old):
        res = await _call(tool, {name: value})
        assert not res.is_error, _text(res)
    assert calls == [value, value]

    err = await _call(tool, {new: value, old: value})
    assert err.is_error is True
    assert _text(err).startswith("[InvalidArguments] ") and "not both" in _text(err)
    assert calls == [value, value]


# ---------- audit 2026-09-22 L12: every batch states its size bounds ----------

_BATCH_TOOLS = [t for t in server.TOOLS if str(t.name).startswith("batch_")]


@pytest.mark.parametrize("tool", _BATCH_TOOLS, ids=lambda t: str(t.name))
def test_every_batch_schema_bounds_its_loci_both_ways(tool: types.Tool) -> None:
    """Four batch schemas were typed inline instead of reusing _LOCI_SCHEMA and
    dropped ``minItems``, so ``loci: []`` passed the schema gate and failed
    later inside ``batch._bound`` as an untyped error. Every batch now states
    what the code enforces: 1..MAX_BATCH."""
    loci = tool.input_schema["properties"]["loci"]
    assert loci.get("minItems") == 1, tool.name
    assert loci.get("maxItems") == batch.MAX_BATCH, tool.name


@pytest.mark.asyncio
async def test_an_empty_batch_is_refused_as_an_argument(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    async def fake(client: Any, loci: list[str], **_: Any) -> dict[str, Any]:
        calls.append(loci)
        return {"tool": "kegg_pathways", "count": len(loci), "results": {}, "errors": {}}

    monkeypatch.setattr(batch, "batch_kegg_pathways", fake)
    err = await _call("batch_kegg_pathways", {"loci": []})
    assert err.is_error is True
    assert _text(err).startswith("[InvalidArguments] "), _text(err)
    # Positive control: one locus is a batch.
    ok = await _call("batch_kegg_pathways", {"loci": ["AT1G01010"]})
    assert ok.is_error is not True, _text(ok)
    assert calls == [["AT1G01010"]]


# ---------- issue #229: a deeply nested value is refused, not a RecursionError ----------


def _nested(levels: int) -> Any:
    """A JSON value with exactly ``levels`` container levels (0 = a scalar)."""
    value: Any = 1
    for _ in range(levels):
        value = {"x": value}
    return value


def _described_depth(schema: dict[str, Any]) -> int:
    """How many container levels deep a value this schema accepts can be."""
    depths = [0]
    for sub in schema.get("properties", {}).values():
        depths.append(1 + _described_depth(sub))
    if isinstance(schema.get("items"), dict):
        depths.append(1 + _described_depth(schema["items"]))
    for key in ("anyOf", "oneOf", "allOf"):
        depths.extend(_described_depth(sub) for sub in schema.get(key, []))
    return max(depths)


@pytest.mark.parametrize("levels", [server._MAX_ARGUMENT_DEPTH + 1, 20000])
@pytest.mark.asyncio
async def test_a_deeply_nested_argument_is_refused_as_an_argument(
    levels: int, recorded_backend: list[tuple[str, dict[str, Any]]]
) -> None:
    """Issue #229: jsonschema builds its message with ``repr(instance)``, which
    recurses once per level, so a deep value escaped ``_validate_arguments`` as
    a bare ``RecursionError`` and reached the client as the unlabelled text
    ``maximum recursion depth exceeded``. The fuzz saw it from ~9975 levels
    inside pytest, i.e. the old failure point moved with the caller's stack.
    """
    deep = {"locus": "AT1G01010", "organism": _nested(levels)}
    with pytest.raises(server.InvalidArguments) as refused:
        server._validate_arguments(TOOL, deep)
    assert "organism" in str(refused.value), refused.value

    err = await _call(TOOL, deep)
    assert err.is_error is True
    text = _text(err)
    assert text.startswith("[InvalidArguments] "), text
    assert TOOL in text and "organism" in text, text
    assert "recursion" not in text, text
    # The refusal names the bound; it does not echo the value back.
    assert len(text) < 200, text
    assert recorded_backend == []

    # Positive control, same test: the legitimate call is untouched.
    res = await _call(TOOL, {"locus": "AT1G01010", "organism": "oryza_sativa"})
    assert not res.is_error, _text(res)
    assert recorded_backend == [("AT1G01010", {"organism": "oryza_sativa"})]


def test_a_value_at_the_depth_cap_still_gets_the_schema_error() -> None:
    """The bound is exactly ``_MAX_ARGUMENT_DEPTH``: one level less is judged
    by the schema as before (here a type error), not by the depth check."""
    at_cap = {"locus": "AT1G01010", "organism": _nested(server._MAX_ARGUMENT_DEPTH)}
    with pytest.raises(server.InvalidArguments) as refused:
        server._validate_arguments(TOOL, at_cap)
    assert "is not of type" in str(refused.value), refused.value

    server._validate_arguments(
        "batch_locus_call",
        {
            "tool": TOOL,
            "loci": ["AT1G01010"],
            "args": {"organism": "oryza_sativa"},
        },
    )


def test_the_depth_cap_sits_above_every_argument_a_schema_describes() -> None:
    """The cap must never refuse a legitimate call. ``batch_locus_call.args`` is
    free-form at its own level but is re-validated against the inner tool's
    schema, so it is as deep as one level plus the deepest inner tool."""
    inner = max(
        _described_depth(schema)
        for name, schema in server._TOOL_SCHEMAS.items()
        if name != "batch_locus_call"
    )
    deepest = max(inner, 1 + inner)
    assert 0 < deepest < server._MAX_ARGUMENT_DEPTH, deepest


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
@pytest.mark.parametrize("field", ["poll_interval", "max_wait", "expect"])
def test_a_non_finite_number_is_refused_at_the_boundary(field: str, value: float) -> None:
    """Fuzz issue 261: JSON Schema's ``minimum`` and ``exclusiveMinimum`` are
    comparisons, False for NaN, so ``poll_interval: NaN`` passed validation and
    reached ``asyncio.sleep``. An infinite ``max_wait`` passes them too. No
    tool takes a non-finite number, so the boundary refuses one in any field.
    Positive control, same test: the same field finite is accepted."""
    with pytest.raises(server.InvalidArguments, match=f"blast_sequence: {field}: not a finite"):
        server._validate_arguments("blast_sequence", {"sequence": "MKV", field: value})
    finite = {"poll_interval": 60.0, "max_wait": 300.0, "expect": 1e-3}[field]
    server._validate_arguments("blast_sequence", {"sequence": "MKV", field: finite})


@pytest.mark.parametrize("field", ["loci", "background"])
def test_go_enrichment_gene_lists_are_bounded_by_the_backend_cap(field: str) -> None:
    """The gene lists had no ``maxItems``, so a list past g:Profiler's
    ``MAX_QUERY`` cap passed the advertised schema and was refused only inside
    the backend; an empty ``loci`` passed it too. Positive control, same test:
    a list at the cap is accepted."""
    from plant_genomics_mcp import gprofiler

    at_cap = [f"AT1G{i:05d}" for i in range(gprofiler.MAX_QUERY)]
    base = {"loci": ["AT1G01010"]}
    server._validate_arguments("go_enrichment", {**base, field: at_cap})
    with pytest.raises(server.InvalidArguments, match=f"go_enrichment: {field}: .* too long"):
        server._validate_arguments("go_enrichment", {**base, field: [*at_cap, "AT1G99999"]})
    if field == "loci":
        with pytest.raises(
            server.InvalidArguments, match="go_enrichment: loci: .* should be non-empty"
        ):
            server._validate_arguments("go_enrichment", {"loci": []})
