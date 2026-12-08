---
name: validate-functional-graph
description: >
  Validate the functional graph against source documents.
  Checks coverage, duplicates, persona quality, description completeness,
  action platform-agnosticism, and citation traceability.
  Use when: "validate graph", "check graph quality", "compare graph to docs",
  "audit functional graph", "graph health check".
---

## Project

This skill is project-bound — it needs a `projectUuid`. Resolve it per `CLAUDE.md` at the plugin root: a `--project <name|uuid>` flag, a bare UUID, or a natural-language project hint in the prompt → otherwise the `projectUuid` in `.breeze.json`. A per-invocation override applies to that invocation only and must NOT mutate `.breeze.json`. If no project resolves, list accessible projects via `Call_List_Project_` and ask the user to pick (or run `/breeze:project setup`). Announce the active project on the first response line: `Project: <name> (<uuid>)`. Auth handling on Breeze MCP 401s is also covered in `CLAUDE.md` (point the user at `/breeze:project auth`).

---

## Step 1 — Collect Graph Data

Call `Get_complete_functional_graph` with the project UUID.
The response will be large and auto-saved to a file. This is expected.
Note the saved file path — you will pass it to the validation script.

---

## Step 2 — Collect Source Baseline (if available)

Determine the source baseline to validate against. The user may:

**A. Provide a folder path with source documents:**
- Read the files in the folder to extract requirements, user stories,
  features, and acceptance criteria
- Build a sources JSON mapping story IDs to keywords:
  ```json
  {
    "US-001 CSV Upload": ["upload", "csv", "fund", "valuation date"],
    "VAL-001 Share Class": ["share class", "divergence", "bps"]
  }
  ```
- Write this to `sources.json` in the project root

**B. Not provide source documents:**
- Use `Search_Documents` MCP to search for the project's requirement structure
  with broad queries (e.g., "all epics user stories features requirements")
- Extract key terms and build the same `sources.json` format
- If `Search_Documents` returns nothing useful, skip this step — the script
  will still run all structural checks

**C. Sources already exist:**
- If `sources.json` already exists from a previous run, reuse it

---

## Step 3 — Run Validation Script

Run the validation script against the saved graph file:

```bash
# Without source coverage check
python3 {SKILL_BASE_DIR}/scripts/validate-graph.py <saved-json-file> validation-report.json

# With source coverage check
python3 {SKILL_BASE_DIR}/scripts/validate-graph.py <saved-json-file> validation-report.json --sources sources.json
```

The script performs these checks automatically:

| Check | Severity | What it catches |
|-------|----------|-----------------|
| Empty nodes | P0 | Scenarios with 0 steps/actions |
| Duplicate scenarios | P1 | Same name across graph |
| Duplicate outcomes | P1/P2 | Same name, same or cross persona |
| Citation coverage | P1 | Nodes without source traceability |
| Description coverage | P1 | System actions missing business logic descriptions |
| Platform-agnostic | P1 | UI-specific words (click, button, etc.) in human actions |
| Persona quality | P0/P1 | Bloated (>40%), thin (<5 actions), forbidden names |
| Cross-persona overlap | P2 | Same keywords across 3+ personas |
| Source coverage | P0/P1 | Requirements not reflected in graph (when --sources provided) |

Read the output `validation-report.json` — it's structured JSON, small
enough to read directly (~10-20KB for most projects).

---

## Step 4 — Present Results

Present the validation report in this format:

```
## Functional Graph Validation Report

### Summary

| Metric | Value |
|---|---|
| Personas | {N} |
| Outcomes | {N} |
| Scenarios | {N} |
| Steps | {N} |
| Actions | {N} |
| Citation Coverage | {N}% |
| System Action Description Coverage | {N}% |
| Platform-Agnostic Compliance | {N}% |
| User Story Coverage | {N}/{M} FULL |

### P0 Issues (Must Fix)

{List each P0 issue with specific node names and locations}

### P1 Issues (Should Fix)

{List each P1 issue with specific node names and locations}

### P2 Issues (Consider)

{List each P2 issue}

### Detailed Results

#### Empty Nodes
{Table of empty scenarios}

#### Duplicate Names
{Tables of duplicate scenarios and outcomes}

#### Coverage Matrix
{Table mapping each user story to coverage status}

#### Platform-Agnostic Violations
{Table of actions with UI-specific words}

#### Persona Health
{Table with persona stats and quality flags}
```

---

## Step 5 — Recommend Actions

Based on the findings, provide a prioritized action list:

1. **P0 fixes** — specific nodes to populate, merge, or remove
2. **P1 fixes** — specific descriptions to add, duplicates to resolve,
   UI verbs to replace
3. **P2 improvements** — persona restructuring suggestions

---

## Step 6 — Optionally Fix Issues

Ask the user:
"Would you like me to fix any of these issues?"

If yes, write the fixes through **sync-nodes** with the shared script — not the MCP functional write tools
(`Call_Update_Functional_Node_`, `Delete_Functional_Node`, `Merge_Functional_Nodes`). Collect one confirmed batch as
ready ops in `.breeze/validate-functional/fixes-<n>.json` and send it in one transaction:

```json
{"nodes": [
  {"op": "update", "label": "Action", "ref": "<action id>", "set": {"action": "Confirm the order", "description": "…"}},
  {"op": "move", "label": "Scenario", "ref": "<scenario id>",
   "links": [{"label": "Outcome", "refs": ["<surviving outcome id>"]}], "unlink": [{"label": "Outcome", "refs": ["<duplicate outcome id>"]}]},
  {"op": "delete", "label": "Outcome", "ref": "<duplicate outcome id>"}
]}
```

```bash
RESULT=$(python3 <pluginRoot>/skills/shared/sync/sync_nodes.py ops .breeze/validate-functional/fixes-<n>.json \
           --project <projectUuid> --api-base <apiBase>)
EXIT=$?
```

The script needs the Breeze API key (env `BREEZE_API_KEY`, else `apiKey` in `.breeze.json`; if neither, ask once and
point at `<uiBaseUrl>/mcp/generate/key`; never echo it). Run it in the foreground (Bash timeout ≥ 300000 ms). It
dry-runs first — a refused op means nothing in the batch is written; `problems[]` names it (`index`, `label`,
message). Exit `0` written · `2` refused (fix the named op once and rerun) · `1` network/server error (rerun the same
command once; an identical batch replays, never writes twice).

For each fix type:

- **Empty nodes:** Ask whether to populate with steps/actions (`create` ops with `ifExists: "reuse"` and a link to
  the parent, e.g. `{"op": "create", "label": "Step", "ref": "s1", "set": {"step": "…"}, "links": [{"label": "Scenario", "refs": ["<id>"]}]}`)
  or remove (`delete`; deleting a scenario or step deletes its children)
- **Duplicates:** Ask whether to merge or differentiate names. Merge = `move` each child of the duplicate to the
  surviving node, then `delete` the duplicate, in the same batch. Differentiate = `update` the name field
  (`persona` / `outcome` / `scenario` / `step` / `action`)
- **Missing descriptions:** Generate descriptions using `Search_Documents` MCP
  for business logic detail, then `update` (`set: {"description": …}`)
- **UI-verb violations:** Propose platform-agnostic rewrites, then
  `update` the `action` / `step` name
- **Forbidden personas:** Propose merge target, then `move` the persona's outcomes to it and `delete` the
  forbidden persona

Always confirm each batch of changes with the user before executing.

---

## Functional Graph Rules Reference

Refer to `../shared/functional-graph-rules.md` for the complete specification
of persona rules, outcome rules, scenario rules, step/action rules, and
forbidden names used during validation checks.
