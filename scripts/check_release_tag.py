"""Refuse to release when the pushed tag does not name pyproject's version.

Usage: python3 scripts/check_release_tag.py vX.Y.Z  (release.yml passes the tag)
"""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: check_release_tag.py <tag>", file=sys.stderr)
        return 2
    tag = argv[1]
    version = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["version"]
    if tag != f"v{version}":
        print(f"tag {tag!r} does not match pyproject version {version!r} (want v{version})")
        return 1
    print(f"tag {tag} matches pyproject version {version}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
