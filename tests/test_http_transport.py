"""Tests for the streamable-HTTP transport.

Two layers:
  1. Unit — ``build_app`` returns a Starlette app with a ``/mcp`` mount,
     and the env-flag parser handles the truthy/falsey forms.
  2. Real-execution — spin uvicorn on a free port, POST a JSON-RPC
     ``initialize`` + ``tools/list`` against ``/mcp``, assert the tool
     catalog ships back. This is the boundary check — if the manager
     weren't wired correctly we'd get 404 / 500 / a hung connection
     instead of a JSON-RPC envelope.
"""

from __future__ import annotations

import asyncio
import json
import socket
from typing import Any

import httpx
import pytest
import uvicorn
from starlette.applications import Starlette
from starlette.routing import Mount
from starlette.testclient import TestClient

from plant_genomics_mcp import __version__, server_http
from plant_genomics_mcp import server as server_module

# 32-char placeholder satisfying the v1.0.1 fail-closed length floor — used
# wherever a test needs a valid token without caring about the value.
_VALID_TOKEN = "x" * 32
_OMIT_ENV = "PLANT_GENOMICS_MCP_OMIT_OUTPUT_SCHEMAS"


@pytest.fixture(autouse=True)
def _default_http_token(monkeypatch: pytest.MonkeyPatch) -> None:
    """Default-set a valid token for every test in this module.

    v1.0.1 makes build_app() abort if PLANT_GENOMICS_MCP_HTTP_TOKEN is
    missing or <32 chars. Tests that exercise that abort path explicitly
    override via ``monkeypatch.delenv`` or ``monkeypatch.setenv`` with a
    shorter value — both reuse the same per-test monkeypatch instance, so
    their override wins over this default.
    """
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_TOKEN", _VALID_TOKEN)


# ---------- unit ----------


def test_build_app_returns_starlette_with_mcp_mount() -> None:
    app = server_http.build_app()
    assert isinstance(app, Starlette)
    mounts = [r for r in app.routes if isinstance(r, Mount)]
    assert any(r.path == "/mcp" for r in mounts), [r.path for r in mounts]


@pytest.mark.parametrize(
    "raw,default,expected",
    [
        (None, True, True),
        (None, False, False),
        ("1", False, True),
        ("true", False, True),
        ("yes", False, True),
        ("on", False, True),
        ("0", True, False),
        ("false", True, False),
        ("no", True, False),
        ("off", True, False),
        ("", True, False),  # empty string → falsey
    ],
)
def test_env_flag_parses_truthy_and_falsey(
    raw: str | None, default: bool, expected: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    var = "PLANT_GENOMICS_MCP_HTTP_TEST_FLAG_X"
    if raw is None:
        monkeypatch.delenv(var, raising=False)
    else:
        monkeypatch.setenv(var, raw)
    assert server_http._env_flag(var, default) is expected


# ---------- real-execution ----------


def _free_port() -> int:
    """Bind a fresh socket to OS-allocated port, release, return port number."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def test_healthz_returns_status_ok_without_version() -> None:
    """`GET /healthz` returns 200 with status only — no version field.

    Lets external watchers (Uptime Kuma, Diun, curl-in-cron) verify
    liveness without sending a JSON-RPC POST. Version is deliberately
    omitted from the unauthenticated payload (security audit P-1):
    leaking the exact version string to anonymous callers hands them a
    CVE-targeting shortcut. Authenticated callers can read __version__
    from the MCP initialize handshake.
    """
    app = server_http.build_app()
    with TestClient(app) as client:
        resp = client.get("/healthz")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body == {"status": "ok"}, body
    assert "version" not in body


@pytest.mark.asyncio
async def test_http_tools_list_via_real_uvicorn() -> None:
    """End-to-end: real uvicorn → real Starlette → real session manager.

    Drives a stateless MCP handshake (``initialize`` then ``tools/list``)
    over a live HTTP socket. If the mount path, lifespan wiring, or
    JSON-response toggle were wrong we'd never see the tool catalog.
    """
    app = server_http.build_app()
    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    uv_server = uvicorn.Server(config)
    serve_task = asyncio.create_task(uv_server.serve())
    try:
        # Wait up to ~5s for uvicorn to flip its started flag.
        for _ in range(100):
            if uv_server.started:
                break
            await asyncio.sleep(0.05)
        assert uv_server.started, "uvicorn never reported started"

        headers = {
            "Accept": "application/json, text/event-stream",
            "Authorization": f"Bearer {_VALID_TOKEN}",
        }
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=10.0) as client:
            health_resp = await client.get("/healthz")
            assert health_resp.status_code == 200, health_resp.text
            assert health_resp.json() == {"status": "ok"}

            init_payload: dict[str, Any] = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "pgmcp-test", "version": "0.0.1"},
                },
            }
            init_resp = await client.post("/mcp/", json=init_payload, headers=headers)
            assert init_resp.status_code == 200, init_resp.text
            init_body = init_resp.json()
            assert init_body.get("jsonrpc") == "2.0"
            assert "result" in init_body, init_body
            assert init_body["result"]["serverInfo"]["name"] == "plant-genomics-mcp"
            # The other half of the /healthz security tradeoff above: the
            # version is withheld from anonymous callers precisely because
            # authenticated ones can read it here. If `Server()` is ever
            # constructed without `version=`, the SDK silently substitutes
            # its OWN package version and this contract becomes a lie.
            assert init_body["result"]["serverInfo"]["version"] == __version__

            list_payload: dict[str, Any] = {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/list",
            }
            list_resp = await client.post("/mcp/", json=list_payload, headers=headers)
            assert list_resp.status_code == 200, list_resp.text
            list_body = list_resp.json()
            tools = list_body["result"]["tools"]
            names = {t["name"] for t in tools}
            # Spot-check a representative slice of the 14-tool catalog so
            # we'd notice if dispatch got severed from the HTTP path.
            for expected in (
                "ensembl_plants_lookup_locus",
                "phytozome_lookup_locus",
                "resolve_locus_to_uniprot",
                "batch_locus_go_annotations",
            ):
                assert expected in names, names
    finally:
        uv_server.should_exit = True
        try:
            await asyncio.wait_for(serve_task, timeout=5.0)
        except TimeoutError:
            serve_task.cancel()


async def test_the_http_transport_lists_without_output_schemas_when_asked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``PLANT_GENOMICS_MCP_OMIT_OUTPUT_SCHEMAS`` over real uvicorn, raw JSON.

    The key is absent, not ``null``, and the unset list is the control. The
    in-process and stdio halves are in tests/test_omit_output_schemas.py.
    """
    monkeypatch.delenv(_OMIT_ENV, raising=False)
    port = _free_port()
    uv_server = uvicorn.Server(
        uvicorn.Config(server_http.build_app(), host="127.0.0.1", port=port, log_level="error")
    )
    serve_task = asyncio.create_task(uv_server.serve())
    headers = {
        "Accept": "application/json, text/event-stream",
        "Authorization": f"Bearer {_VALID_TOKEN}",
    }

    async def listed(client: httpx.AsyncClient) -> list[dict[str, Any]]:
        resp = await client.post(
            "/mcp/", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, headers=headers
        )
        assert resp.status_code == 200, resp.text
        tools: list[dict[str, Any]] = resp.json()["result"]["tools"]
        return tools

    try:
        for _ in range(100):
            if uv_server.started:
                break
            await asyncio.sleep(0.05)
        assert uv_server.started, "uvicorn never reported started"
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=10.0) as client:
            full = await listed(client)
            monkeypatch.setenv(_OMIT_ENV, "1")
            compact = await listed(client)
    finally:
        uv_server.should_exit = True
        try:
            await asyncio.wait_for(serve_task, timeout=5.0)
        except TimeoutError:
            serve_task.cancel()

    names = [t.name for t in server_module.TOOLS]
    assert [t["name"] for t in full] == names
    assert all(t.get("outputSchema") for t in full)
    assert [t["name"] for t in compact] == names
    assert not any("outputSchema" in t for t in compact)
    assert [t["inputSchema"] for t in compact] == [t["inputSchema"] for t in full]


# ---------- bearer auth (Wave B1) ----------


def test_build_app_raises_systemexit_when_token_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """v1.0.1 contract: HTTP transport refuses to start without a token.

    Closes the v1.0.0 fail-open gap where omitting the env var booted the
    /mcp endpoint with no auth. The audit B1 spec required abort-on-absent;
    v1.0.0 shipped fail-open by mistake and the CHANGELOG over-claimed
    fail-closed. This test pins the corrected behavior at build_app() so
    the security guarantee lives with construction, not just the CLI.
    """
    monkeypatch.delenv("PLANT_GENOMICS_MCP_HTTP_TOKEN", raising=False)
    with pytest.raises(SystemExit):
        server_http.build_app()


def test_build_app_raises_systemexit_when_token_too_short(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Short tokens are rejected — 32-char floor enforces real entropy.

    A 4-char "test" token would technically pass a presence check while
    leaving the endpoint trivially brute-forceable. `openssl rand -hex 32`
    yields 64 chars; the floor is set to half that to stay friendly to
    hand-typed UUIDs (32 hex chars) without inviting toy values.
    """
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_TOKEN", "x" * 31)
    with pytest.raises(SystemExit):
        server_http.build_app()


def test_build_app_succeeds_when_token_meets_min_length(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Boundary: exactly 32 chars satisfies the length floor."""
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_TOKEN", _VALID_TOKEN)
    app = server_http.build_app()
    assert isinstance(app, Starlette)


def test_mcp_requires_bearer_when_token_set_no_header(monkeypatch: pytest.MonkeyPatch) -> None:
    """Token configured + missing Authorization header → 401."""
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_TOKEN", _VALID_TOKEN)
    app = server_http.build_app()
    with TestClient(app) as client:
        resp = client.post(
            "/mcp/",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={"Accept": "application/json, text/event-stream"},
        )
    assert resp.status_code == 401, resp.text


def test_mcp_requires_bearer_when_token_set_wrong_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Token configured + wrong bearer → 401 (constant-time compare)."""
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_TOKEN", _VALID_TOKEN)
    app = server_http.build_app()
    with TestClient(app) as client:
        resp = client.post(
            "/mcp/",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={
                "Accept": "application/json, text/event-stream",
                "Authorization": "Bearer not-the-right-token",
            },
        )
    assert resp.status_code == 401, resp.text


def test_mcp_accepts_correct_bearer_token(monkeypatch: pytest.MonkeyPatch) -> None:
    """Token configured + matching bearer → middleware passes request through.

    We don't drive a full JSON-RPC handshake here — the assertion is
    simply that auth doesn't reject (status != 401), proving the
    middleware accepted the credential and forwarded to the manager.
    """
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_TOKEN", _VALID_TOKEN)
    app = server_http.build_app()
    with TestClient(app) as client:
        resp = client.post(
            "/mcp/",
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            headers={
                "Accept": "application/json, text/event-stream",
                "Authorization": f"Bearer {_VALID_TOKEN}",
            },
        )
    assert resp.status_code != 401, resp.text


@pytest.mark.parametrize("scheme", ["Bearer", "bearer", "BEARER"])
def test_the_bearer_scheme_name_is_case_insensitive(
    monkeypatch: pytest.MonkeyPatch, scheme: str
) -> None:
    """RFC 9110 §11.1: the auth scheme name is case-insensitive, so ``bearer <token>``
    is the same credential; the token itself still has to match exactly."""
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_TOKEN", _VALID_TOKEN)
    app = server_http.build_app()
    headers = {"Accept": "application/json, text/event-stream"}
    body = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
    with TestClient(app) as client:
        ok = client.post(
            "/mcp/", json=body, headers={**headers, "Authorization": f"{scheme} {_VALID_TOKEN}"}
        )
        wrong = client.post(
            "/mcp/",
            json=body,
            headers={**headers, "Authorization": f"{scheme} {_VALID_TOKEN.upper()}x"},
        )
    assert ok.status_code != 401, ok.text
    assert wrong.status_code == 401, wrong.text


def test_healthz_exempt_from_bearer_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    """/healthz must remain open even with auth configured — external
    watchers (Uptime Kuma, Diun, k8s probes) can't carry a bearer token.
    """
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_TOKEN", _VALID_TOKEN)
    app = server_http.build_app()
    with TestClient(app) as client:
        resp = client.get("/healthz")
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "ok"


def test_mcp_rejects_oversized_body_413(monkeypatch: pytest.MonkeyPatch) -> None:
    """POST with Content-Length over the configured cap → 413.

    Defends against memory-exhaustion DoS — a 100 MB JSON payload would
    blow the process before the MCP manager even sees it. We cap at 2 MB
    by default; this test lowers the cap so the 413 fires on a small
    payload without allocating multi-MB strings in the test process.
    """
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_MAX_BODY", "1024")
    app = server_http.build_app()
    oversized = "x" * 4096  # 4 KB body > 1 KB cap
    with TestClient(app) as client:
        resp = client.post(
            "/mcp/",
            content=oversized,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            },
        )
    assert resp.status_code == 413, resp.text


def test_mcp_passes_through_body_under_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    """Default 2 MB cap doesn't reject a normal JSON-RPC payload."""
    monkeypatch.delenv("PLANT_GENOMICS_MCP_HTTP_MAX_BODY", raising=False)
    app = server_http.build_app()
    with TestClient(app) as client:
        resp = client.post(
            "/mcp/",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={
                "Accept": "application/json, text/event-stream",
                "Authorization": f"Bearer {_VALID_TOKEN}",
            },
        )
    assert resp.status_code != 413, resp.text


def test_blast_sequence_inputschema_has_maxlength_cap() -> None:
    """Schema-layer guard: `blast_sequence` and `find_homologs_synth`
    declare ``maxLength`` on the ``sequence`` field so MCP clients can
    reject oversize input before submitting, and the JSON-Schema
    validation layer rejects monster payloads even when the HTTP body
    cap isn't in play (stdio transport).
    """
    from plant_genomics_mcp import server as server_module

    by_name = {t.name: t for t in server_module.TOOLS}
    blast = by_name["blast_sequence"].input_schema
    seq = blast["properties"]["sequence"]
    assert seq.get("maxLength") == 1_000_000, seq
    homologs = by_name["find_homologs_synth"].input_schema
    seq2 = homologs["properties"]["sequence"]
    assert seq2.get("maxLength") == 1_000_000, seq2


# ---------- CORS deny-all (Wave B5) ----------


def test_cors_middleware_is_installed() -> None:
    """CORSMiddleware appears in the Starlette middleware stack.

    Structural assertion — the deny-all policy must be wired in
    declaratively. ASGI middleware doesn't show up in routes; the
    canonical surface is ``app.user_middleware``.
    """
    from starlette.middleware.cors import CORSMiddleware

    app = server_http.build_app()
    assert any(m.cls is CORSMiddleware for m in app.user_middleware), [
        m.cls.__name__ for m in app.user_middleware
    ]


def test_cors_preflight_is_intercepted_not_405() -> None:
    """OPTIONS preflight with ``Access-Control-Request-Method`` is
    intercepted by CORSMiddleware — it short-circuits and never reaches
    the route, so the response is NOT a plain 405 from the routing
    layer. With no middleware installed, OPTIONS /healthz returns 405
    ``Allow: HEAD, GET`` — this test fails in that state.
    """
    app = server_http.build_app()
    with TestClient(app) as client:
        resp = client.options(
            "/healthz",
            headers={
                "Origin": "https://evil.example",
                "Access-Control-Request-Method": "GET",
            },
        )
    assert resp.status_code != 405, (resp.status_code, dict(resp.headers))


def test_cors_omits_acao_on_disallowed_origin() -> None:
    """Cross-origin GET with a disallowed Origin → no Access-Control-
    Allow-Origin header. Browsers refuse the response when ACAO is
    absent, enforcing the deny-all policy client-side.
    """
    app = server_http.build_app()
    with TestClient(app) as client:
        resp = client.get(
            "/healthz",
            headers={"Origin": "https://evil.example"},
        )
    assert resp.status_code == 200, resp.text
    assert resp.headers.get("access-control-allow-origin") is None, dict(resp.headers)


def test_cors_does_not_break_non_browser_clients() -> None:
    """No Origin header (CLI / stdio bridge / curl) → request flows
    through untouched and gets a normal response.
    """
    app = server_http.build_app()
    with TestClient(app) as client:
        resp = client.get("/healthz")
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "ok"


# ---------- auth × body-size integration (Wave B7) ----------


def test_413_fires_before_401_when_both_would_apply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Oversized POST with no Authorization header (token configured) → 413.

    Documents the deliberate precedence in ``handle_mcp``: the
    Content-Length precheck runs before the bearer-auth check. Knowing
    "your body was too big" is not sensitive — the server publicly
    advertises a body cap anyway. The opposite order (auth first) would
    burn cycles reading and discarding a 100 MB body before issuing 401.
    If a future edit re-orders these gates, this test fails loudly.
    """
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_TOKEN", _VALID_TOKEN)
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_MAX_BODY", "1024")
    app = server_http.build_app()
    oversized = "x" * 4096
    with TestClient(app) as client:
        resp = client.post(
            "/mcp/",
            content=oversized,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
                # No Authorization header — auth would 401 if it ran first.
            },
        )
    assert resp.status_code == 413, (resp.status_code, resp.text)


def test_413_fires_with_valid_auth_when_oversized(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Valid bearer + oversized body → 413.

    Body cap is independent of auth state — a legitimate caller still
    can't punch through with a multi-MB payload. Pairs with the
    precedence test: together they confirm body-cap is universal, not
    conditional on the auth posture.
    """
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_TOKEN", _VALID_TOKEN)
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_MAX_BODY", "1024")
    app = server_http.build_app()
    oversized = "x" * 4096
    with TestClient(app) as client:
        resp = client.post(
            "/mcp/",
            content=oversized,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
                "Authorization": f"Bearer {_VALID_TOKEN}",
            },
        )
    assert resp.status_code == 413, (resp.status_code, resp.text)


@pytest.mark.asyncio
async def test_auth_plus_body_cap_via_real_uvicorn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real-execution: both gates configured, exercised across one socket.

    Boundary parity check — TestClient runs ASGI in-process; this drives
    a live uvicorn so we know the combined ordering (body-cap → auth →
    manager) survives the real network stack. Four assertions in one
    server lifetime:
      * /healthz still 200 with token configured (exempt)
      * oversized body + no auth → 413 (body cap wins precedence)
      * under-cap body + wrong auth → 401 (auth wins when body ok)
      * under-cap body + valid auth → 200 (handshake reaches manager)
    """
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_TOKEN", _VALID_TOKEN)
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_MAX_BODY", "1024")
    app = server_http.build_app()
    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    uv_server = uvicorn.Server(config)
    serve_task = asyncio.create_task(uv_server.serve())
    try:
        for _ in range(100):
            if uv_server.started:
                break
            await asyncio.sleep(0.05)
        assert uv_server.started, "uvicorn never reported started"

        oversized = "x" * 4096

        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=10.0) as client:
            # /healthz remains open even with token configured.
            health_resp = await client.get("/healthz")
            assert health_resp.status_code == 200, health_resp.text

            # Oversized + no auth → body-cap precedence: 413, not 401.
            over_no_auth = await client.post(
                "/mcp/",
                content=oversized,
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json, text/event-stream",
                },
            )
            assert over_no_auth.status_code == 413, over_no_auth.text

            # Under cap + wrong auth → auth fires: 401.
            small_wrong_auth = await client.post(
                "/mcp/",
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                headers={
                    "Accept": "application/json, text/event-stream",
                    "Authorization": "Bearer wrong-token",
                },
            )
            assert small_wrong_auth.status_code == 401, small_wrong_auth.text

            # Under cap + valid auth → manager handshake completes.
            good = await client.post(
                "/mcp/",
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "pgmcp-test", "version": "0.0.1"},
                    },
                },
                headers={
                    "Accept": "application/json, text/event-stream",
                    "Authorization": f"Bearer {_VALID_TOKEN}",
                },
            )
            assert good.status_code == 200, good.text
    finally:
        uv_server.should_exit = True
        try:
            await asyncio.wait_for(serve_task, timeout=5.0)
        except TimeoutError:
            serve_task.cancel()


@pytest.mark.asyncio
async def test_bearer_auth_via_real_uvicorn(monkeypatch: pytest.MonkeyPatch) -> None:
    """Real-execution check: middleware fires through actual uvicorn.

    Boundary test — TestClient invokes the ASGI app in-process; this
    confirms the middleware also rejects/accepts across a real socket.
    """
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_TOKEN", _VALID_TOKEN)
    app = server_http.build_app()
    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    uv_server = uvicorn.Server(config)
    serve_task = asyncio.create_task(uv_server.serve())
    try:
        for _ in range(100):
            if uv_server.started:
                break
            await asyncio.sleep(0.05)
        assert uv_server.started, "uvicorn never reported started"

        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=10.0) as client:
            # /healthz still open
            health_resp = await client.get("/healthz")
            assert health_resp.status_code == 200, health_resp.text

            # /mcp with no auth → 401
            no_auth = await client.post(
                "/mcp/",
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                headers={"Accept": "application/json, text/event-stream"},
            )
            assert no_auth.status_code == 401, no_auth.text

            # /mcp with correct token → passes middleware (not 401)
            good_auth = await client.post(
                "/mcp/",
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "pgmcp-test", "version": "0.0.1"},
                    },
                },
                headers={
                    "Accept": "application/json, text/event-stream",
                    "Authorization": f"Bearer {_VALID_TOKEN}",
                },
            )
            assert good_auth.status_code == 200, good_auth.text
    finally:
        uv_server.should_exit = True
        try:
            await asyncio.wait_for(serve_task, timeout=5.0)
        except TimeoutError:
            serve_task.cancel()


# ---------- audit 2026-09-22 L9 / L10 ----------

_INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-03-26",
        "capabilities": {},
        "clientInfo": {"name": "pgmcp-test", "version": "0.0.1"},
    },
}
_ACCEPT = "application/json, text/event-stream"


async def _chunks(body: bytes, size: int = 256):  # noqa: ANN202 — async byte stream
    """A body with no Content-Length: httpx sends it Transfer-Encoding: chunked."""
    for i in range(0, len(body), size):
        yield body[i : i + size]


async def _serve(app: Any):  # noqa: ANN202
    port = _free_port()
    uv_server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    task = asyncio.create_task(uv_server.serve())
    for _ in range(100):
        if uv_server.started:
            break
        await asyncio.sleep(0.05)
    assert uv_server.started, "uvicorn never reported started"
    return port, uv_server, task


async def _stop(uv_server: uvicorn.Server, task: asyncio.Task) -> None:
    uv_server.should_exit = True
    try:
        await asyncio.wait_for(task, timeout=5.0)
    except TimeoutError:
        task.cancel()


@pytest.mark.asyncio
async def test_a_non_ascii_bearer_is_401_not_500(monkeypatch: pytest.MonkeyPatch) -> None:
    """L9: hmac.compare_digest(str, str) raises TypeError on non-ASCII text, so
    a bearer carrying a byte >= 0x80 (decoded latin-1) crashed the handler with
    500 instead of 401. Real socket: the header goes out as raw bytes."""
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_TOKEN", _VALID_TOKEN)
    port, uv_server, task = await _serve(server_http.build_app())
    try:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=10.0) as c:
            bad = await c.post(
                "/mcp/",
                json=_INIT,
                headers={b"Accept": _ACCEPT.encode(), b"Authorization": b"Bearer \xe9" + b"x" * 31},
            )
            assert bad.status_code == 401, (bad.status_code, bad.text)
            # Positive control: the right token still passes.
            good = await c.post(
                "/mcp/",
                json=_INIT,
                headers={"Accept": _ACCEPT, "Authorization": f"Bearer {_VALID_TOKEN}"},
            )
            assert good.status_code == 200, good.text
    finally:
        await _stop(uv_server, task)


@pytest.mark.asyncio
async def test_a_chunked_body_over_the_cap_is_413(monkeypatch: pytest.MonkeyPatch) -> None:
    """L10: the cap read only Content-Length, which a chunked body does not
    send, so any size streamed straight into the session manager. The cap now
    counts the bytes that arrive."""
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_TOKEN", _VALID_TOKEN)
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_MAX_BODY", "1024")
    port, uv_server, task = await _serve(server_http.build_app())
    auth = {
        "Accept": _ACCEPT,
        "Content-Type": "application/json",
        "Authorization": f"Bearer {_VALID_TOKEN}",
    }
    try:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=10.0) as c:
            big = b'{"jsonrpc":"2.0","id":1,"method":"tools/list","pad":"' + b"x" * 4096 + b'"}'
            over = await c.post("/mcp/", content=_chunks(big), headers=auth)
            assert "content-length" not in over.request.headers  # really chunked
            assert over.status_code == 413, (over.status_code, over.text)
            # Positive control: a chunked body under the cap reaches the manager.
            small = json.dumps(_INIT).encode()
            assert len(small) < 1024
            ok = await c.post("/mcp/", content=_chunks(small, 64), headers=auth)
            assert ok.status_code == 200, (ok.status_code, ok.text)
    finally:
        await _stop(uv_server, task)
