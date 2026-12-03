"""Streamable-HTTP transport entry point.

Mounts the existing low-level ``Server`` on a Starlette ASGI app via
``StreamableHTTPSessionManager`` and serves with uvicorn. Public MCP
clients (Claude Code over HTTP, registry indexers, hosted endpoints)
connect at ``/mcp``. Stdio remains the primary distribution surface —
HTTP is the additive transport that registries and remote callers want.

Stateless by default. Each request creates its own transport, no session
bookkeeping, no idle-timeout reaping. The per-request ``progressToken``
meta still works because the reporter is installed per ``_call_tool``
invocation, not per-session. Flip to stateful with
``PLANT_GENOMICS_MCP_HTTP_STATELESS=0`` when you need durable session
state (resumable SSE, long-running tools holding sessions open).

JSON response by default — clients that don't speak SSE get a single
JSON-RPC response per POST. Set ``PLANT_GENOMICS_MCP_HTTP_JSON=0`` to
emit the streaming SSE event format instead.

Env knobs:
  PLANT_GENOMICS_MCP_HTTP_HOST       default 127.0.0.1
  PLANT_GENOMICS_MCP_HTTP_PORT       default 8765
  PLANT_GENOMICS_MCP_HTTP_STATELESS  default 1
  PLANT_GENOMICS_MCP_HTTP_JSON       default 1
  PLANT_GENOMICS_MCP_HTTP_TOKEN      REQUIRED, >= 32 chars — build_app
                                     aborts with SystemExit if absent or
                                     too short. ``Authorization: Bearer
                                     <token>`` is required on /mcp;
                                     /healthz always exempt
  PLANT_GENOMICS_MCP_HTTP_MAX_BODY   default 2_097_152 (2 MiB) — POSTs
                                     advertising a larger Content-Length
                                     return 413 before the body is read;
                                     a chunked body is counted as it
                                     arrives and cut off with 413

CORS is deny-all: no browser origin gets an
``Access-Control-Allow-Origin`` header, so cross-origin XHRs are
blocked client-side. MCP clients are stdio bridges or HTTP libraries,
not browser JS — non-browser callers (no ``Origin`` header) are
unaffected.
"""

from __future__ import annotations

import contextlib
import hmac
import os
from collections.abc import AsyncIterator

import uvicorn
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route
from starlette.types import Message, Receive, Scope, Send

from plant_genomics_mcp.server import check_startup_env, server

# Minimum length for PLANT_GENOMICS_MCP_HTTP_TOKEN — half a `openssl rand
# -hex 32` value, also the length of a stringified UUID without dashes.
# Anything shorter is considered toy/test input and refused at startup.
_MIN_TOKEN_LEN = 32


def _int_setting(name: str, default: int) -> int:
    """An integer env setting; one that does not parse stops the server, named."""
    raw = os.environ.get(name, "")
    if raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        raise SystemExit(f"{name} must be an integer, got {raw!r}") from None


def _env_flag(name: str, default: bool) -> bool:
    """Parse a boolean env var; missing / empty → default."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in ("0", "false", "no", "off", "")


def _extract_bearer(scope: Scope) -> bytes:
    """Pull the bearer credential out of an ASGI scope's headers, as raw bytes.

    Returns ``b""`` when the header is absent or doesn't carry the
    ``Bearer `` scheme — the caller compares with ``compare_digest``, which
    treats the empty value as a non-match against any real token.

    Bytes, not text (audit 2026-09-22 L9): ``hmac.compare_digest`` raises
    ``TypeError`` on a ``str`` holding a non-ASCII character, so a bearer with
    any byte >= 0x80 (decoded latin-1) crashed the handler with 500. Bytes
    compare in constant time whatever they contain.
    """
    for name, value in scope.get("headers", []):
        if name == b"authorization":
            # The scheme name is case-insensitive (RFC 9110 §11.1); the token is not.
            if value[: len(b"Bearer ")].lower() == b"bearer ":
                return bytes(value[len(b"Bearer ") :])
            return b""
    return b""


class _BodyTooLarge(Exception):
    """Raised while reading a request body once it passes the cap."""


async def _read_capped(receive: Receive, max_body: int) -> list[Message]:
    """Read the request body's messages, counting the bytes that arrive.

    Audit 2026-09-22 L10: the cap used to read only ``Content-Length``, which a
    chunked request does not send, so any size streamed through. The bytes
    actually received are counted here and reading stops past ``max_body``.
    Holding at most ``max_body`` (2 MiB by default) is the price of replaying
    the body to the session manager.
    """
    messages: list[Message] = []
    received = 0
    while True:
        message = await receive()
        messages.append(message)
        if message["type"] != "http.request":
            return messages  # client went away; let the manager see it
        received += len(message.get("body", b""))
        if received > max_body:
            raise _BodyTooLarge
        if not message.get("more_body", False):
            return messages


def build_app() -> Starlette:
    """Build the Starlette ASGI app, mounting the MCP manager at ``/mcp``.

    Returns a fresh Starlette instance each call — the SDK requires one
    ``StreamableHTTPSessionManager`` per process, so call this once per
    server lifetime. The lifespan handler runs the manager's task group
    for the duration of the app.
    """
    check_startup_env()
    stateless = _env_flag("PLANT_GENOMICS_MCP_HTTP_STATELESS", True)
    json_response = _env_flag("PLANT_GENOMICS_MCP_HTTP_JSON", True)
    expected_token = os.environ.get("PLANT_GENOMICS_MCP_HTTP_TOKEN", "")
    if len(expected_token) < _MIN_TOKEN_LEN:
        raise SystemExit(
            "PLANT_GENOMICS_MCP_HTTP_TOKEN is required and must be at least "
            f"{_MIN_TOKEN_LEN} characters (got {len(expected_token)}). "
            "Generate one with `openssl rand -hex 32` and pass it via the "
            "container env_file or docker compose `environment:` block."
        )
    expected_bytes = expected_token.encode("utf-8")
    max_body = _int_setting("PLANT_GENOMICS_MCP_HTTP_MAX_BODY", 2_097_152)
    if max_body < 1:
        # A cap below 1 answered 413 to every request, so refuse to start.
        raise SystemExit(f"PLANT_GENOMICS_MCP_HTTP_MAX_BODY must be >= 1, got {max_body}")

    session_manager = StreamableHTTPSessionManager(
        app=server,
        event_store=None,
        json_response=json_response,
        stateless=stateless,
    )

    async def healthz(_request: Request) -> JSONResponse:
        # Version intentionally omitted: /healthz is unauthenticated for
        # liveness probes, and leaking the exact version string to anonymous
        # callers hands them a CVE-targeting shortcut. Authenticated callers
        # can read __version__ from the initialize handshake.
        return JSONResponse({"status": "ok"})

    async def _too_large(scope: Scope, receive: Receive, send: Send) -> None:
        response = JSONResponse(
            {"error": "payload too large", "max_body": max_body},
            status_code=413,
        )
        await response(scope, receive, send)

    async def handle_mcp(scope: Scope, receive: Receive, send: Send) -> None:
        # /mcp is always gated on bearer token (build_app aborts before we
        # get here if the env var is absent or <32 chars). /healthz is
        # routed separately and never enters this handler. Content-Length
        # pre-check rejects oversize bodies before the session manager
        # streams them into memory; body-cap precedes auth so a 100 MB
        # POST gets cut off before we burn cycles checking the token.
        for name, value in scope.get("headers", []):
            if name == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    break
                if declared > max_body:
                    await _too_large(scope, receive, send)
                    return
                break
        provided = _extract_bearer(scope)
        if not hmac.compare_digest(provided, expected_bytes):
            response = JSONResponse(
                {"error": "unauthorized"},
                status_code=401,
                headers={"WWW-Authenticate": 'Bearer realm="plant-genomics-mcp"'},
            )
            await response(scope, receive, send)
            return
        # The declared length above is only a fast path: the bytes that arrive
        # are what the cap is about (L10). Read after auth, so an unauthenticated
        # chunked stream is refused without being read.
        try:
            buffered = await _read_capped(receive, max_body)
        except _BodyTooLarge:
            await _too_large(scope, receive, send)
            return

        async def replay() -> Message:
            if buffered:
                return buffered.pop(0)
            return await receive()

        await session_manager.handle_request(scope, replay, send)

    @contextlib.asynccontextmanager
    async def lifespan(_app: Starlette) -> AsyncIterator[None]:
        async with session_manager.run():
            yield

    app = Starlette(
        routes=[
            Route("/healthz", healthz),
            Mount("/mcp", app=handle_mcp),
        ],
        middleware=[
            # Deny-all CORS: ``allow_origins=[]`` means no browser origin
            # ever gets an ``Access-Control-Allow-Origin`` header back, so
            # cross-origin XHRs/fetches are blocked client-side. Non-
            # browser callers (no ``Origin`` header) are unaffected. MCP
            # clients are stdio bridges or HTTP libraries, never browser
            # JS, so deny-all costs us nothing while closing the surface.
            Middleware(
                CORSMiddleware,
                allow_origins=[],
                allow_methods=["GET", "POST"],
            ),
        ],
        lifespan=lifespan,
    )
    # Starlette 1.0 removed redirect_slashes from the constructor; set it
    # on the router directly. Without this, ``GET /mcp`` triggers a
    # ``307 Location: http://…/mcp/`` redirect — the scheme reflects the
    # inner HTTP hop through uvicorn, not the outer HTTPS Tailscale Funnel
    # layer, breaking HTTPS-only clients that follow the redirect.
    app.router.redirect_slashes = False
    return app


def main() -> None:
    """Run the HTTP transport via uvicorn — installed as
    ``plant-genomics-mcp-http``."""
    host = os.environ.get("PLANT_GENOMICS_MCP_HTTP_HOST", "127.0.0.1")
    port = _int_setting("PLANT_GENOMICS_MCP_HTTP_PORT", 8765)
    uvicorn.run(build_app(), host=host, port=port)


if __name__ == "__main__":
    main()
