"""Edges of the HTTP transport that the mutation run (#96) found unpinned.

Each refusal (401, 413, startup abort) is asserted exactly, next to the
legitimate request that must still succeed. Literals are pinned on purpose:
a test that reads the module's own constant cannot fail when it changes.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
from starlette.applications import Starlette
from starlette.testclient import TestClient

from plant_genomics_mcp import server_http
from tests.test_http_transport import (  # noqa: F401 — autouse fixture sets a valid token
    _ACCEPT,
    _INIT,
    _VALID_TOKEN,
    _default_http_token,
    _serve,
    _stop,
)

_AUTH = {
    "Accept": _ACCEPT,
    "Content-Type": "application/json",
    "Authorization": f"Bearer {_VALID_TOKEN}",
}
_UNAUTHORIZED = {"error": "unauthorized"}


def _init_of_length(n: int) -> bytes:
    """A valid initialize request, padded with trailing JSON whitespace to n bytes."""
    raw = json.dumps(_INIT).encode()
    assert len(raw) <= n, (len(raw), n)
    return raw + b" " * (n - len(raw))


def _chunked(app: Any, size: int) -> Any:
    """Deliver the body as several ``more_body`` messages with no Content-Length,
    the way a Transfer-Encoding: chunked request can reach the app. TestClient
    alone sends one message, and uvicorn coalesces small chunks into one read."""

    async def wrapper(scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await app(scope, receive, send)
            return
        scope = dict(scope, headers=[h for h in scope["headers"] if h[0] != b"content-length"])
        first = await receive()
        body = first.get("body", b"")
        pieces = [body[i : i + size] for i in range(0, len(body), size)] or [b""]
        queue = [{"type": "http.request", "body": p, "more_body": True} for p in pieces]
        queue[-1]["more_body"] = False

        async def chunked_receive() -> Any:
            return queue.pop(0) if queue else await receive()

        await app(scope, chunked_receive, send)

    return wrapper


# ---------- bearer refusal ----------


def test_a_missing_wrong_or_non_bearer_credential_gets_the_exact_401() -> None:
    app = server_http.build_app()
    with TestClient(app) as client:
        refusals = [
            client.post("/mcp/", json=_INIT, headers={"Accept": _ACCEPT}),
            client.post(
                "/mcp/", json=_INIT, headers={**_AUTH, "Authorization": "Bearer " + "y" * 32}
            ),
            client.post(
                "/mcp/", json=_INIT, headers={**_AUTH, "Authorization": f"Basic {_VALID_TOKEN}"}
            ),
        ]
        good = client.post("/mcp/", json=_INIT, headers=_AUTH)
    for resp in refusals:
        assert resp.status_code == 401, resp.text
        assert resp.json() == _UNAUTHORIZED, resp.text
        # RFC 6750 §3: a 401 names the scheme and realm a client should use.
        assert resp.headers["www-authenticate"] == 'Bearer realm="plant-genomics-mcp"'
    assert good.status_code == 200, good.text
    assert good.json()["result"]["serverInfo"]["name"] == "plant-genomics-mcp"


# ---------- body cap ----------


def test_a_declared_length_one_over_the_cap_gets_the_exact_413(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_MAX_BODY", "1024")
    app = server_http.build_app()
    with TestClient(app) as client:
        at_cap = client.post("/mcp/", content=_init_of_length(1024), headers=_AUTH)
        over = client.post("/mcp/", content=_init_of_length(1025), headers=_AUTH)
    assert at_cap.status_code == 200, at_cap.text
    assert over.status_code == 413, over.text
    assert over.json() == {"error": "payload too large", "max_body": 1024}, over.text


def test_a_chunked_body_exactly_at_the_cap_passes_and_one_byte_more_is_413(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_MAX_BODY", "1024")
    app = _chunked(server_http.build_app(), 512)
    with TestClient(app) as client:
        at_cap = client.post("/mcp/", content=_init_of_length(1024), headers=_AUTH)
        over = client.post("/mcp/", content=_init_of_length(1025), headers=_AUTH)
    assert at_cap.status_code == 200, at_cap.text
    assert over.status_code == 413, over.text
    assert over.json() == {"error": "payload too large", "max_body": 1024}, over.text


def test_chunks_that_each_fit_still_count_toward_the_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every 256-byte chunk is under the 1024 cap; their 4096-byte total is not."""
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_MAX_BODY", "1024")
    app = _chunked(server_http.build_app(), 256)
    with TestClient(app) as client:
        over = client.post("/mcp/", content=_init_of_length(4096), headers=_AUTH)
        under = client.post("/mcp/", content=_init_of_length(1000), headers=_AUTH)
    assert over.status_code == 413, over.text
    assert over.json() == {"error": "payload too large", "max_body": 1024}, over.text
    assert under.status_code == 200, under.text
    assert under.json()["result"]["serverInfo"]["name"] == "plant-genomics-mcp"


async def _paced(body: bytes, size: int):  # noqa: ANN202 — async byte stream
    """Chunked upload with a pause after each chunk. The pause is the input's
    shape, not a wait: unpaced, the socket merges the chunks into one read over
    the cap, and a cap that counted only the latest chunk still answered 413
    (`test_a_chunked_body_over_the_cap_is_413` let `received =` survive)."""
    for i in range(0, len(body), size):
        yield body[i : i + size]
        await asyncio.sleep(0.05)


@pytest.mark.asyncio
async def test_real_uvicorn_counts_paced_chunks_that_each_fit_toward_the_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_MAX_BODY", "1024")
    port, uv_server, task = await _serve(server_http.build_app())
    try:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=10.0) as c:
            over = await c.post("/mcp/", content=_paced(_init_of_length(3000), 512), headers=_AUTH)
            under = await c.post("/mcp/", content=_paced(_init_of_length(1000), 512), headers=_AUTH)
    finally:
        await _stop(uv_server, task)
    assert "content-length" not in over.request.headers  # really chunked
    assert over.status_code == 413, over.text
    assert over.json() == {"error": "payload too large", "max_body": 1024}, over.text
    assert under.status_code == 200, under.text
    assert under.json()["result"]["serverInfo"]["name"] == "plant-genomics-mcp"


def test_the_default_cap_is_two_mebibytes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PLANT_GENOMICS_MCP_HTTP_MAX_BODY", raising=False)
    app = server_http.build_app()
    with TestClient(app) as client:
        # No credential: if the cap let this through, auth would answer 401.
        over = client.post("/mcp/", content=b" " * 2_097_153, headers={"Accept": _ACCEPT})
        good = client.post("/mcp/", json=_INIT, headers=_AUTH)
    assert over.status_code == 413, over.text
    assert over.json() == {"error": "payload too large", "max_body": 2_097_152}, over.text
    assert good.status_code == 200, good.text


# ---------- startup refusal ----------


def _refusal(got: int) -> str:
    return (
        "PLANT_GENOMICS_MCP_HTTP_TOKEN is required and must be at least "
        f"32 characters (got {got}). "
        "Generate one with `openssl rand -hex 32` and pass it via the "
        "container env_file or docker compose `environment:` block."
    )


def test_the_token_refusal_exits_nonzero_naming_the_variable_and_the_fix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The message is the operator's only diagnostic; a None message would exit 0."""
    monkeypatch.delenv("PLANT_GENOMICS_MCP_HTTP_TOKEN", raising=False)
    with pytest.raises(SystemExit) as unset:
        server_http.build_app()
    assert unset.value.code == _refusal(0)

    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_TOKEN", "x" * 31)
    with pytest.raises(SystemExit) as short:
        server_http.build_app()
    assert short.value.code == _refusal(31)

    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_TOKEN", "x" * 32)
    assert isinstance(server_http.build_app(), Starlette)


# ---------- documented env knobs ----------


def test_stateless_0_turns_on_session_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PLANT_GENOMICS_MCP_HTTP_STATELESS", raising=False)
    with TestClient(server_http.build_app()) as client:
        default = client.post("/mcp/", json=_INIT, headers=_AUTH)
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_STATELESS", "0")
    with TestClient(server_http.build_app()) as client:
        stateful = client.post("/mcp/", json=_INIT, headers=_AUTH)
    assert default.status_code == 200, default.text
    assert "mcp-session-id" not in default.headers
    assert stateful.status_code == 200, stateful.text
    assert len(stateful.headers["mcp-session-id"]) == 32


def test_json_0_switches_responses_to_sse(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PLANT_GENOMICS_MCP_HTTP_JSON", raising=False)
    with TestClient(server_http.build_app()) as client:
        default = client.post("/mcp/", json=_INIT, headers=_AUTH)
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_JSON", "0")
    with TestClient(server_http.build_app()) as client:
        sse = client.post("/mcp/", json=_INIT, headers=_AUTH)
    assert default.status_code == 200, default.text
    assert default.headers["content-type"] == "application/json"
    assert sse.status_code == 200, sse.text
    assert sse.headers["content-type"].startswith("text/event-stream")
    assert sse.text.startswith("event: message"), sse.text[:80]


# ---------- CORS ----------


def test_a_cross_origin_preflight_is_refused_and_advertises_get_and_post() -> None:
    app = server_http.build_app()
    with TestClient(app) as client:
        preflight = client.options(
            "/mcp/",
            headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
        )
        health = client.get("/healthz")
    assert preflight.status_code == 400, preflight.text
    # Only the origin fails: POST is an allowed method.
    assert preflight.text == "Disallowed CORS origin"
    assert preflight.headers["access-control-allow-methods"] == "GET, POST"
    assert "access-control-allow-origin" not in preflight.headers
    assert health.status_code == 200, health.text


# ---------- main() ----------


def _spy_run(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        server_http.uvicorn, "run", lambda app, **kw: calls.append({"app": app, **kw})
    )
    return calls


def test_main_serves_the_built_app_on_the_documented_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("PLANT_GENOMICS_MCP_HTTP_HOST", raising=False)
    monkeypatch.delenv("PLANT_GENOMICS_MCP_HTTP_PORT", raising=False)
    calls = _spy_run(monkeypatch)
    server_http.main()
    assert len(calls) == 1, calls
    assert calls[0]["host"] == "127.0.0.1"
    assert calls[0]["port"] == 8765
    assert isinstance(calls[0]["app"], Starlette)


def test_main_honors_host_and_port_and_refuses_without_a_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_HOST", "0.0.0.0")  # noqa: S104 — passed to a spy
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_PORT", "9001")
    calls = _spy_run(monkeypatch)
    server_http.main()
    assert [(c["host"], c["port"]) for c in calls] == [("0.0.0.0", 9001)]  # noqa: S104

    monkeypatch.delenv("PLANT_GENOMICS_MCP_HTTP_TOKEN")
    with pytest.raises(SystemExit) as refused:
        server_http.main()
    assert refused.value.code == _refusal(0)
    assert len(calls) == 1, "main() served without a token"


# ---------- header and body readers, driven directly ----------


def test_extract_bearer_returns_empty_bytes_for_a_non_bearer_scheme_or_no_header() -> None:
    """compare_digest against b"" never matches; any other filler could match a token."""
    token = b"t" * 32
    assert server_http._extract_bearer({"headers": [(b"authorization", b"Bearer " + token)]}) == (
        token
    )
    assert server_http._extract_bearer({"headers": [(b"authorization", b"bEaReR " + token)]}) == (
        token
    )
    assert server_http._extract_bearer({"headers": [(b"authorization", b"Basic " + token)]}) == b""
    assert server_http._extract_bearer({"headers": [(b"accept", b"*/*")]}) == b""


def _receiver(messages: list[dict[str, Any]]) -> Any:
    """A receive() that fails the test if the reader asks past the last message."""
    queue = list(messages)

    async def receive() -> dict[str, Any]:
        assert queue, "read past the final message"
        return queue.pop(0)

    return receive


@pytest.mark.asyncio
async def test_read_capped_stops_at_the_message_that_ends_the_body() -> None:
    two = [
        {"type": "http.request", "body": b"ab", "more_body": True},
        {"type": "http.request", "body": b"cd", "more_body": False},
    ]
    assert await server_http._read_capped(_receiver(two), 1024) == two
    # No more_body key means the body is complete (ASGI spec default False).
    one = [{"type": "http.request", "body": b"ab"}]
    assert await server_http._read_capped(_receiver(one), 1024) == one
    with pytest.raises(server_http._BodyTooLarge):
        await server_http._read_capped(_receiver(two), 3)


@pytest.mark.asyncio
async def test_a_non_integer_content_length_falls_through_to_the_bearer_check() -> None:
    """An unparsable length is ignored, not a silent drop: the request still gets an answer."""
    app = server_http.build_app()

    async def ask(content_length: bytes) -> list[dict[str, Any]]:
        sent: list[dict[str, Any]] = []

        async def send(message: dict[str, Any]) -> None:
            sent.append(message)

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/mcp/",
            "raw_path": b"/mcp/",
            "root_path": "",
            "query_string": b"",
            "headers": [(b"content-length", content_length)],
            "server": ("testserver", 80),
            "client": ("testclient", 1),
        }
        await app(scope, _receiver([{"type": "http.request", "body": b""}]), send)
        return sent

    bad = await ask(b"abc")
    over = await ask(b"9999999999")
    assert bad and bad[0]["status"] == 401, bad
    assert json.loads(bad[1]["body"]) == _UNAUTHORIZED
    assert over and over[0]["status"] == 413, over
