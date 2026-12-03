# Registry submissions

Status of submissions to the four primary MCP server registries. PyPI and
the official MCP registry are published automatically on every `vX.Y.Z` tag
(`release.yml`, `publish-registry.yml`); `pip install plant-genomics-mcp`
works directly, and `io.github.musharna/plant-genomics-mcp` is listed at
registry.modelcontextprotocol.io. The GHCR images
(`ghcr.io/musharna/plant-genomics-mcp`, `-http`) are tagged per release by
`docker.yml`; `server.json` lists only the PyPI package.

## registry.modelcontextprotocol.io (official) — LIVE

**Status:** published on every release tag. Latest listing:
[`https://registry.modelcontextprotocol.io/v0/servers?search=plant-genomics-mcp`](https://registry.modelcontextprotocol.io/v0/servers?search=plant-genomics-mcp)
(1.32.1, checked 2026-12-02).

**Artifact:** [`server.json`](./server.json) — registers under the
namespace `io.github.musharna/plant-genomics-mcp`. PyPI
ownership-verification reads the literal
`mcp-name: io.github.musharna/plant-genomics-mcp` token from the package
README (rendered into wheel METADATA, see footer of [`README.md`](./README.md)).

**Publishing:** automatic. `publish-registry.yml` runs on the tag push,
waits for the PyPI release, and publishes the committed `server.json`
with GitHub OIDC (`mcp-publisher login
github-oidc`); no device flow or stored credential. `server.json`'s
versions are bumped by hand with `pyproject.toml`, and
`tests/test_packaging.py` fails while they differ. To republish the current
version: `gh workflow run publish-registry.yml`.

## smithery.ai

**Artifact:** [`smithery.yaml`](./smithery.yaml) — stdio launcher that
runs the GHCR image via `docker run --rm -i`.

**Submission steps:**

1. Browse to https://smithery.ai/new and sign in with GitHub.
2. Point Smithery at the GitHub repo `musharna/plant-genomics-mcp`.
3. Smithery reads `smithery.yaml` from the repo root and builds the
   sandbox listing. No additional fields to fill in.
4. Smoke-test the in-browser inspector run against a default locus
   (`AT1G01010`) before flipping the listing to public.

**Blocked-on:** none.

## glama.ai

Glama auto-discovers public GitHub repos that contain MCP server code
and indexes their tool schemas. No active submission required — the
listing appears once the crawler picks up the repo.

**Submission steps:**

1. Verify the listing exists at
   `https://glama.ai/mcp/servers/musharna/plant-genomics-mcp` (may take
   24–72h after the repo first goes public).
2. (Optional) Sign in with GitHub and **claim** the server from the
   listing page — claiming unlocks the admin panel (set categories,
   featured screenshots, etc.).

**Blocked-on:** crawler latency only.

## pulsemcp.com

PulseMCP has a manual submission form on
https://www.pulsemcp.com/servers — click the **Submit** button in the
top-right of any directory page.

**Submission steps:**

1. Navigate to https://www.pulsemcp.com/servers and click **Submit**.
2. Fill in:
   - GitHub URL: `https://github.com/musharna/plant-genomics-mcp`
   - Description: see the `description` field in `server.json`.
   - Classification: community
   - Tags: `plant-biology`, `genomics`, `bioinformatics`, `ensembl`,
     `uniprot`, `phytozome`, `europe-pmc`, `quickgo`, `gramene`, `kegg`,
     `string-db`, `atted-ii`, `blast`, `bar`
3. Submit and wait for moderation (typically <48h).

**Blocked-on:** none.

## Submission state

- **registry.modelcontextprotocol.io** — LIVE; published on every release tag.
- **smithery.ai** — local `smithery.yaml` committed; manual Submit click
  deferred to a human-in-the-loop call.
- **glama.ai** — auto-discovered from the public GitHub repo on a
  ~24–72h crawler latency; no active submission step.
- **pulsemcp.com** — local artifacts ready; manual Submit form deferred
  to a human-in-the-loop call.

The two manual-submit steps (Smithery + PulseMCP) are public,
shared-state actions visible to other people — per the durable
instruction to confirm such actions before firing, the local artifacts
ship now and the actual submission clicks are deferred to a
human-in-the-loop call.
