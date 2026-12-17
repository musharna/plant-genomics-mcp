# The bar for code in this repo

Most code here is machine-written. It is held to a HIGHER bar than hand-written
code, not a lower one. This file is the contract; CI and the pre-commit hooks
are its enforcement. Read it before writing anything.

## 1. Before code: outcome and constraints, in writing

State, in the PR description or the issue, before the first line of code:

- **Outcome**: the observable behaviour that will exist when this is done.
- **Acceptance check**: the command whose exit status decides done. If no such
  command exists yet, writing it is the first task.
- **Constraints**: what must not change (public API, file formats, data on
  disk, runtime budget), and what is out of scope.
- **Risk and revert**: what breaks if this is wrong, what would notice, and
  what undoing it takes beyond `git revert` (a release, data, a migration).

Ambiguity is a stop sign. Ask; do not pick the most likely reading.

## 2. A test is worth only what it can fail on

Every test ships with three controls:

1. **Seen to fail**: run it against the broken state and confirm it fails FOR
   THE STATED REASON. A security test that asserts "some exception was raised"
   passes on vulnerable code too.
2. **Positive control**: a negative assertion (error raised, input rejected)
   lives in the same test as the assertion that the legitimate path succeeds.
3. **Real execution at every system boundary**: code that talks to a registry,
   a CLI, the network or another process's file layout gets at least one check
   that drives the real thing, not only a fixture.

A fixture encodes your belief; it cannot fail on that belief. A wall-clock
budget cannot tell a slow host from a broken test. A surviving mutant
(`nightly-guardrails.yml`) is the coverage report.
One that no test can tell from the original goes in
`scripts/guardrails-equivalent-mutants.toml` with its reason, never under a
`# pragma: no mutate` (it also hides killed mutants on its line).

## 3. House rules (enforced; see `.pre-commit-config.yaml`)

Each rule is an incident, not a preference:

- `x.replace(a, b)` with the result discarded is a silent no-op.
- `pytest.raises(Exception)` cannot tell a wrapped error from a leaked one.
- `except ParseError` with defusedxml imported lets the attack path escape.
- `# nosec` names the test id AND a traced reason.
- No nested lazy quantifiers; no `nohup ... &`; no `text-transform: uppercase`
  over unit strings; no absolute developer-machine paths.
- No fixed sleep before a click, focus, hover or key press in a browser test: wait for
  the state the sleep stood in for. In Python, Playwright's `wait_for_timeout` is
  never the wait, before an interaction or a measurement.
- A Claude `--allowed-tools` file rule with a path is `Edit(path)`, never
  `Write(path)` (matches nothing); an absolute path takes two slashes (`//tmp/**`).
- A workflow `uses:` pins a full commit SHA with the version as a comment, never a tag.
- A trailing `# pragma: no mutate` ends a one-line statement; inside brackets or
  after a multi-line statement mutmut ignores it. Wrap lines in `start` / `end`.
- A pattern that checks a whole value ends in `\Z` or goes to `re.fullmatch`, never
  `$`: without MULTILINE, `$` also matches before a trailing newline.

Never narrow, skip or `--no-verify` a hook to get a commit through. If a hook
is wrong, fix the hook in `repo-template` and resync.

## 4. When you miss, write the lesson, do not hand-fix in silence

A finding from review, the nightly fuzz or mutation job, or a human reading
the diff means the bar was missed. The fix is two commits, not one:

1. the code fix, with the test that now fails on the old code;
2. the lesson, appended to `LESSONS.md` (create it on first use): one line,
   dated, stating the class of miss and the mechanism that now catches it.
   If the class can be caught by a hook or a lint rule, add the hook to
   `repo-template` in the same PR. Prose that must hold every time is a hook.

If the bug was visible in the diff of the PR that introduced it, it is also an
eval case: add it to `eval/review/cases.json` in `repo-template` (its README
says how). A change to the reviewer is kept only if it catches more of them.

## 5. Analysis code

If this repo has `guardrails-analysis.yml`, the result is the product and it can be wrong while every
test is green: read `ANALYSIS-BAR.md` before writing analysis code. It is part of this contract.

## 6. Reporting

Lead with defects, then what was verified and how (command + exit status),
then what was not verified. "Done" means the acceptance check from section 1
exited 0 and you have read its output.
