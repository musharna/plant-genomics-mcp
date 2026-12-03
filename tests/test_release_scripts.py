"""Release and sweep scripts run against the real repo files and the real catalog."""

from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

from plant_genomics_mcp import server

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import full_surface_sweep  # noqa: E402


def _check_tag(tag: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_release_tag.py"), tag],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_release_refuses_a_tag_that_does_not_name_the_version() -> None:
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    assert _check_tag(f"v{version}").returncode == 0
    for wrong in ("v0.0.0", version, f"v{version}.1"):
        result = _check_tag(wrong)
        assert result.returncode == 1, f"{wrong!r} passed the gate: {result.stdout}"


def test_release_workflow_runs_the_gate_before_building() -> None:
    """citation.yml cites this gate; it must exist and run before `uv build`."""
    text = (ROOT / ".github" / "workflows" / "release.yml").read_text()
    gate = text.find('scripts/check_release_tag.py "${GITHUB_REF_NAME}"')
    build = text.find("run: uv build")
    assert gate != -1, "release.yml does not run scripts/check_release_tag.py"
    assert build != -1
    assert gate < build, "the tag gate runs after the build it is meant to stop"


def test_full_surface_sweep_reads_every_tool_schema() -> None:
    for tool in server.TOOLS:
        required = full_surface_sweep._required(tool)
        assert set(required) <= set(tool.input_schema.get("properties", {})), tool.name
    (consensus,) = [t for t in server.TOOLS if t.name == "consensus_homologs"]
    assert full_surface_sweep._required(consensus) == ("locus",)
    assert full_surface_sweep._accepts(consensus, "organism")
