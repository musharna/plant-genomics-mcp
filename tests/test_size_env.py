"""Size settings that would break every call stop the server instead.

Each module reads its setting at import, so the import runs in a fresh
interpreter: reloading ``cache`` or ``_http`` in this process would leave other
modules holding the old classes.
"""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from plant_genomics_mcp import server_http


def _import_with(module: str, name: str, value: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, name: value}
    return subprocess.run(
        [sys.executable, "-c", f"import plant_genomics_mcp.{module}"],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


@pytest.mark.parametrize(
    ("module", "name", "bad", "good"),
    [
        ("cache", "PLANT_GENOMICS_MCP_CACHE_SIZE", "-1", "0"),
        ("_http", "PLANT_GENOMICS_MCP_MAX_RESPONSE_BYTES", "0", "1"),
    ],
)
def test_a_size_that_breaks_every_call_stops_the_import(module, name, bad, good) -> None:
    refused = _import_with(module, name, bad)
    assert refused.returncode != 0, f"{name}={bad} imported cleanly"
    assert f"{name} must be >=" in refused.stderr, refused.stderr[-400:]
    accepted = _import_with(module, name, good)
    assert accepted.returncode == 0, accepted.stderr[-400:]


def test_http_max_body_below_one_refuses_to_start(monkeypatch) -> None:
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_TOKEN", "x" * 32)
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_MAX_BODY", "0")
    with pytest.raises(SystemExit, match="HTTP_MAX_BODY must be >= 1"):
        server_http.build_app()
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_MAX_BODY", "1")
    assert server_http.build_app() is not None


def test_http_integer_settings_that_do_not_parse_name_the_variable(monkeypatch) -> None:
    """A bare int() crash says "invalid literal" without naming the setting."""
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_TOKEN", "x" * 32)
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_MAX_BODY", "2MiB")
    with pytest.raises(SystemExit, match="HTTP_MAX_BODY must be an integer, got '2MiB'"):
        server_http.build_app()
    monkeypatch.delenv("PLANT_GENOMICS_MCP_HTTP_MAX_BODY")

    served: list[int] = []
    monkeypatch.setattr(server_http.uvicorn, "run", lambda app, host, port: served.append(port))
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_PORT", "http")
    with pytest.raises(SystemExit, match="HTTP_PORT must be an integer, got 'http'"):
        server_http.main()
    assert served == []
    monkeypatch.setenv("PLANT_GENOMICS_MCP_HTTP_PORT", "9000")
    server_http.main()
    assert served == [9000]
