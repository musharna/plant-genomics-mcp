> Written before the pilot and kept unchanged through the sweep; committed with the results (not before the sweep).

# Pre-registration: plant-genomics-mcp vs ToolUniverse, 2026-12-02

Frozen before any run. Anything changed after a run starts is labelled exploratory.

- Question: on 36 multi-step plant gene lookups, does Claude get more answers right with plant-genomics-mcp 1.32.1 alone or with ToolUniverse 1.5.12 alone?
- Model: claude-opus-5-5, Claude Code 2.1.334, headless, the agent_qa system prompt. Both servers via `uvx --exclude-newer 2026-12-02T00:00:00Z <pkg>==<ver>`.
- Key: `build_hard.py` (seed 20261018), rebuilt 2026-12-02T09:18Z from Ensembl 116 / Ensembl Genomes 63 / UniProt 2026_04 without importing either server; sha256 d151ffe9dc7868fee57720efd4a1702c0fff6e71e7faecc2102e08d3b46c2ca1. 6 kinds × 6.
- Arms: `mcp` (plant-genomics-mcp only), `tu` (ToolUniverse only, fresh cache/home per run). 3 reps each. Same validity rule for both (exactly its server's tools, server connected, ≥1 tool call, no key leak).
- Primary endpoint: questions right in all 3 valid runs, paired exact McNemar, two-sided, alpha 0.05. Verdict "mcp better" / "tu better" only at p < 0.05; otherwise "not separated".
- Secondary: per-answer median cost, tool calls, wall seconds, with bootstrap 95% CIs over questions; invalid-run rate per arm.
- Decision: tu better, or not separated with tu no costlier → plant-genomics-mcp is a sunset candidate. mcp better → keep, publish the table. Not separated with mcp cheaper/faster → keep on efficiency only, README says so.
- Controls: run.py preflight oracle (36/36 key answers score right, 0/36 shifted answers do); scorer shown to fail on a wrong reply; ToolUniverse cache isolation (no run can read another's answers).
- Pilot first: 2 questions of different kinds × 1 rep × both arms; full sweep only if the projection is under ~2 h.
