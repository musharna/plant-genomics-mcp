#!/usr/bin/env python3
"""Take the known-equivalent mutants out of the nightly's survivor list.

    python3 scripts/mutmut_equivalent.py LEDGER SURVIVORS -- uv run mutmut show

An equivalent mutant is one no test can tell from the original code: a keyword
that restates the callee's default, the case of an HTTP header. It survives
every night, so it buried the real backlog (plant-genomics-mcp: 608
survivors, about 200 of them triaged as equivalent in earlier PRs). A
`# pragma: no mutate` is no way out: in mutmut 3.8.1 it drops every mutant on
its line, killed ones too, and inside brackets the removal of the argument
before it (measured: 5 mutants gone where 2 were equivalent).

LEDGER (`scripts/guardrails-equivalent-mutants.toml`, repo-owned, optional)
holds one table per equivalent mutant:

    [[mutant]]
    function = "pkg.mod.x_fetch"   # the mutant's name up to `__mutmut_`
    diff = '''
    -        timeout=DEFAULT_TIMEOUT,
    '''                             # its -/+ lines as `mutmut show` prints them
    why = "equals request_with_retry's default timeout (30.0)"

A survivor matches an entry when its function is the entry's and its changed
lines, each stripped, are the entry's. Never by mutant number: the numbers
shift when the code above changes.

SURVIVORS (`mutmut results` output) is rewritten without the matched lines,
and two files are written beside it: equivalent.txt (`name<TAB>why`) and
equivalent-unmatched.txt (entries no survivor matched: a test now kills the
mutant, it was not checked this run, or the code changed). No LEDGER file:
both are empty and SURVIVORS is left alone.

Exit 2: LEDGER is malformed (the entry is named). Exit 1: `mutmut show`
failed. Either way nothing is written, so the count still holds every survivor.
"""

# Template-owned and byte-identical in every repo, so it cannot follow each host
# repo's line length: formatted once, in repo-template.
# fmt: off

from __future__ import annotations

import concurrent.futures
import importlib
import pathlib
import subprocess
import sys

# By name, not `import tomllib`: this file syncs to repos that support Python
# 3.10, where tomllib is not stdlib, so no import order satisfies every repo's
# isort. The nightly runs it under the runner's python3 (3.12).
tomllib = importlib.import_module("tomllib")

KEYS = {"function", "diff", "why"}
USAGE_ARGS = 4  # LEDGER SURVIVORS -- <show command...>


def changed_lines(diff: str, *, after_hunk: bool) -> tuple[str, ...]:
    """Return the -/+ lines of a diff, each stripped after its sign.

    With after_hunk, only lines after the first `@@`, so a removed line that
    reads `-- x` is not taken for the `--- file` header.
    """
    out, seen_hunk = [], not after_hunk
    for line in diff.splitlines():
        if line.startswith("@@"):
            seen_hunk = True
            continue
        if seen_hunk and line[:1] in ("-", "+") and line[1:].strip():
            out.append(line[0] + line[1:].strip())
    return tuple(out)


def load(path: pathlib.Path) -> dict[str, dict[tuple[str, ...], dict]]:
    def bad(msg: str) -> None:
        sys.stderr.write(f"{path}: {msg}\n")
        sys.exit(2)

    try:
        data = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as e:
        bad(f"not TOML: {e}")
    if set(data) - {"mutant"}:
        bad(f"unknown top-level key(s) {sorted(set(data) - {'mutant'})}; every entry is a [[mutant]] table")
    entries = data.get("mutant", [])
    if not isinstance(entries, list):
        bad("`mutant` must be an array of tables: write [[mutant]]")
    ledger: dict[str, dict[tuple[str, ...], dict]] = {}
    for i, e in enumerate(entries, 1):
        where = f"entry {i} ({e.get('function', '?')})" if isinstance(e, dict) else f"entry {i}"
        if not isinstance(e, dict) or set(e) != KEYS:
            got = sorted(e) if isinstance(e, dict) else type(e).__name__
            bad(f"{where}: keys must be exactly {sorted(KEYS)}, got {got}")
        if not all(isinstance(e[k], str) and e[k].strip() for k in KEYS):
            bad(f"{where}: function, diff and why must be non-empty strings")
        if "__mutmut_" in e["function"]:
            bad(f"{where}: function is the name up to `__mutmut_`, not one mutant (numbers shift)")
        lines = [ln for ln in e["diff"].splitlines() if ln.strip()]
        if not lines or any(ln.lstrip()[:1] not in ("-", "+") for ln in lines):
            bad(f"{where}: diff must be the mutant's -/+ lines only")
        sig = tuple(ln.lstrip()[0] + ln.lstrip()[1:].strip() for ln in lines)
        if sig in ledger.setdefault(e["function"], {}):
            bad(f"{where}: the same function and diff are listed twice")
        ledger[e["function"]][sig] = e
    return ledger


def main(argv: list[str]) -> int:
    if len(argv) < USAGE_ARGS or argv[2] != "--":
        sys.stderr.write("usage: mutmut_equivalent.py LEDGER SURVIVORS -- <show command>\n")
        return 2
    ledger_path, survivors = pathlib.Path(argv[0]), pathlib.Path(argv[1])
    show = argv[3:]
    ledger = load(ledger_path) if ledger_path.exists() else {}

    rows = survivors.read_text().splitlines(keepends=True)
    survived = [r.strip().rsplit(": ", 1)[0] for r in rows if r.strip().endswith(": survived")]
    candidates = [n for n in survived if n.split("__mutmut_")[0] in ledger]

    def diff_of(name: str) -> str:
        p = subprocess.run([*show, name], capture_output=True, text=True, timeout=300, check=False)
        if p.returncode != 0:
            raise RuntimeError(f"`{' '.join(show)} {name}` exited {p.returncode}: {p.stderr.strip()[-500:]}")
        return p.stdout

    try:
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            diffs = dict(zip(candidates, pool.map(diff_of, candidates), strict=True))
    except (RuntimeError, subprocess.TimeoutExpired) as e:
        sys.stderr.write(f"{e}\n")
        return 1

    matched: dict[str, dict] = {}
    for name, diff in diffs.items():
        entry = ledger[name.split("__mutmut_")[0]].get(changed_lines(diff, after_hunk=True))
        if entry is not None:
            matched[name] = entry
    used = {id(e) for e in matched.values()}
    unmatched = [e for by_sig in ledger.values() for e in by_sig.values() if id(e) not in used]

    if matched:
        survivors.write_text("".join(r for r in rows if r.strip().rsplit(": ", 1)[0] not in matched))
    (survivors.parent / "equivalent.txt").write_text(
        "".join(f"{n}\t{' '.join(e['why'].split())}\n" for n, e in matched.items()))
    (survivors.parent / "equivalent-unmatched.txt").write_text(
        "".join(f"{e['function']}\t{' | '.join(changed_lines(e['diff'], after_hunk=False))}\n" for e in unmatched))
    print(f"{len(matched)} survivors are known equivalent ({len(used)} ledger entries); "
          f"{len(unmatched)} ledger entries matched no survivor")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
