---
name: update-graph
description: >
  Keep the Breeze graphs in step with the code. Takes merged PRs, a commit range or a branch for one or more
  repos and updates only the ontologies you choose (functional, design, architecture, schema) — creating,
  updating and deleting exactly the nodes the change touches, through sync-nodes (one transaction per PR,
  retry-safe, no duplicates). Re-runs the same per-entry-point generation agents the generate-* skills use,
  seeded with the existing nodes, so updated nodes keep their ids, citations and design links. Dry-run plan
  first, then write. Replaces update-functional-from-diff and update-design-from-diff. Use when: "update the
  graph from these PRs", "sync graph with commits", "update functional from diff", "update design from diff",
  "the code changed since onboarding", "graph is out of date", "update only the architecture from PR 812".
argument-hint: "--from <PR#[,PR#] | base..head | since:<date|commit>> [--repo <path>] [--ontologies functional,design,architecture,schema] [--dry-run] [--autonomous]"
---

## Project

This skill is project-bound — it needs a `projectUuid`. Resolve it per `CLAUDE.md` at the plugin root: a
`--project <name|uuid>` flag, a bare UUID, or a natural-language project hint in the prompt → otherwise the
`projectUuid` in `.breeze.json`. A per-invocation override applies to that invocation only and must NOT mutate
`.breeze.json`. Announce `Project: <name> (<uuid>)` on the first response line and load the project context.
Writes go through REST sync-nodes and need the API key (env `BREEZE_API_KEY`, else `apiKey` in `.breeze.json`;
never print it).

## What it does

```
Phase 0  inputs: repos, range per repo, ontologies, mode            → .breeze/update-graph/run-<ts>/
Phase 1  units of work: one unit per merged PR (or per commit group); skip non-functional ones
Phase 2  graph index: export the project's graphs once + who cites which file   (graph_index.py export)
Phase 3  impact per unit: changed files → existing nodes + changed entry points   (graph_index.py impact)
Phase 4  regenerate per ontology, only what the unit touched (sub-agents, update mode)
Phase 5  plan: dry-run every unit, show create / update / delete per ontology → approve (gate)
Phase 6  write: one sync-nodes transaction per unit, in merge order; verify; record state
Phase 7  report
```

Scripts (stdlib Python): `<pluginRoot>/skills/update-graph/scripts/graph_index.py` (index, impact, subtree) and
`<pluginRoot>/skills/shared/sync/sync_nodes.py` (the write). Everything is recorded under
`.breeze/update-graph/` in the workspace: `state.json` (last synced commit per repo and ontology), `log.jsonl`
(one line per unit and decision), and one folder per run holding the index, the impact files, the payloads and
the sync results. **Resume rule:** if a run folder has units without a `written` entry in `log.jsonl`, continue
from the first one; a resent unit replays (same `batchId`) or reuses, it never writes twice.

## Inputs

| Flag | Meaning | Default |
|---|---|---|
| `--from` | `PR#[,PR#…]` (merged PRs, read with `gh`/`git log --merges`), `base..head` commit range, `since:<date or commit>`, or `last` (from `state.json`) | `last`; ask if there is no state |
| `--repo <path>` | repo checkout(s) to read; repeatable. Each must be indexed in the project's code graph (`Call_List_Repositories_`) | the current repo |
| `--ontologies` | any of `functional`, `design`, `architecture`, `schema` | every ontology the project already has nodes in |
| `--dry-run` | stop after Phase 5 (plan only) | off |
| `--autonomous` | take the gates' recommended answers and log them | off |
| `--prune` | allow deletes (removed features); without it deletions are listed for review | on in interactive mode after the plan gate, off in `--autonomous` |

The code graph must be at or after `head` for each repo (re-sync it with `/breeze:onboard-repository` → Re-sync
if `commitId` is older): the regeneration agents read the code graph and the checkout.

## Phase 1 — Units of work

- **PRs** (preferred): one unit per merged PR, ordered by merge time. Read title, body and
  `git diff --name-status <merge-base>..<merge-commit>` per PR.
- **Commit range**: group commits by PR number in the subject (`(#123)`) or merge commit; ungrouped commits form
  one unit.
- **Skip** a unit when every changed file is tests, docs, CI, build, lockfiles, formatting, logging, or a
  refactor with no behaviour change (check the hunks, not only the file names). Log `decision: skip` with the
  reason in one line.
- A feature split over several PRs that only makes sense together may be grouped into one unit (log it).

## Phase 2 — Graph index (once per run)

```bash
python3 <pluginRoot>/skills/update-graph/scripts/graph_index.py export --project <uuid> \
  --out .breeze/update-graph/run-<ts>/index --ontologies <the chosen ones, functional always>
```

Pages every node through the REST label endpoints (never the MCP "complete graph" tools — they cap silently) and
resolves every citation to its file. On a large project this takes minutes; reuse the index for every unit of the
run, and re-export only between runs.

## Phase 3 — Impact per unit

```bash
python3 <pluginRoot>/skills/update-graph/scripts/graph_index.py impact --index <run>/index \
  --repo <repo path> --range <base>..<head> --cite-prefix <name the citations use, e.g. breezeai-backend> \
  [--grep '<identifier the diff removed or renamed>' ...]
```

Files cited by many scenarios (config, storage client, base classes) come back flagged `"shared": true`; their
scenarios are candidates only. `--grep` adds scenarios whose node text *names* an identifier the diff removed or
renamed (an env var, config key, route, error message), which citations alone miss (`textHits` per scenario).

Gives, per changed file, the scenarios (functional), design nodes and architecture nodes that cite it, and the
`uncovered` files no node cites. Then decide per unit, reading the diff hunks:

| Change | Functional | Design | Architecture / schema |
|---|---|---|---|
| Entry point added (route, queue handler, MCP tool, UI route/page/dialog) | new subtree for that EP | new journey/flow/page for its scenarios | new component if it is a new service/queue/store |
| Entry point changed (handler, its services, validation, messages, fields) | the scenarios that cite the touched files, plus the EP's scenarios found by `Functional_Graph_Search` on the route/handler | pages/components of those scenarios | the component's description / technology / links |
| Entry point removed | its scenarios → delete (with `--prune`), else review list | its journeys/pages → delete or review | component → delete or review |
| Shared code changed (util, model, client) | scenarios citing it **and** whose behaviour the hunk changes (read it; most shared edits change nothing visible) | as functional | as functional |
| Config / env var / constant renamed or removed | the nodes whose text names it (`--grep`): a targeted text edit of those fields only, ancestors as `_context`; no agent re-run | — | the component's configuration text |
| Bug fix that makes code do what it already claimed (no new route, field, rule, message or side effect) | skip — say why in the report | skip | skip |
| Schema change (migration, ORM entity, DDL, mapping) | only if behaviour changes | — | `schema`: the DataLake's tables / columns / indexes / FKs |
| Infra / deploy change (Terraform, Helm, Dockerfile, CI that deploys) | — | — | `architecture`: Infrastructure / Observability nodes |

An `uncovered` file that holds an entry point is an **added** EP (or one the original generation missed — treat it
as added). Write the unit's decision to `<run>/units/<unit>/impact.json`.

## Phase 4 — Regenerate (sub-agents, update mode)

Use the same agents and rules as the generate-* skills; launch them in parallel across EPs (rolling pool, as the
generate skills do) but keep each unit's writes for Phase 6.

**Functional** — per touched entry point, the matching flow agent (`breeze:backend-flow-structuring-agent`,
`breeze:spa-flow-structuring-agent`, `breeze:aspnet-webforms-flow-structuring-agent`,
`breeze:aspnet-razor-flow-structuring-agent`, `breeze:metadata-flow-structuring-agent`) with its normal inputs
plus:

```
MODE:              update
EXISTING_SUBTREE:  <path>   # graph_index.py subtree --scenario <id> ... for the EP's scenarios (ids on every node)
WRITE:             no       # write the payload to OUTPUT_PATH and stop after Phase 7; the skill writes in Phase 6
```

In update mode the agent re-derives the EP's AFTER state from the code at `head` and edits `EXISTING_SUBTREE`
into it:

- keep the `id` of every existing node that still describes the same thing (also when its name or text changes)
  and change only the fields that are now wrong or missing; an unchanged node keeps just its `id` and name with
  `"_context": true`;
- new steps / actions / scenarios have no `id` (they are created; a same-name sibling is reused);
- a node that no longer exists in the code goes to `"deletes": [{"label", "id", "reason"}]` at the payload root;
- a scenario that moves to another outcome keeps its `id` and gets
  `"extraOps": [{"op":"move","label":"Scenario","ref":"<id>","links":[{"label":"Outcome","refs":["<new>"]}],"unlink":[{"label":"Outcome","refs":["<old>"]}]}]`
  (sync-nodes ops are create / update / delete / move; an `update` never changes a parent);
- citations on changed or new nodes point at the files read at `head`; sync-nodes *adds* citations on update and
  never removes one, so re-adding a citation a node already has is unnecessary (`nodes.json` + `citations.json`
  in the index list them);
- the payload holds only the branches that change: untouched siblings may be left out entirely; anchors are the
  ancestors on the path to a change.

Embeddings: the server re-queues embeddings for every updated node, so changed text and urls are searchable again
after the write. Validate with `validate.py` as usual — it detects an update payload (ids / `_context` /
`deletes`) and checks only the changed and new nodes.

**Design** (`design` chosen, UI units only) — `breeze:design-from-ui-structuring-agent` per affected outcome with
`MODE: update`, the existing journeys/flows/pages/components of its scenarios (from the index, ids kept), and the
functional changes of this unit (new step/action ids are known after the functional write, so design runs after
the unit's functional write in Phase 6 when it needs them).

**Architecture** — follow `generate-architecture` Phase 2–7 for the changed services only: propose
`update` (changed keys only) / `create` / `delete` ops for the 8-layer nodes, against the index's architecture
nodes.

**Schema** — for changed migrations / entities / DDL / mappings, re-derive the affected tables (generate-architecture
Phase 5 rules) and emit ops: `create` with `ifExists: reuse` for new tables/columns/indexes, `update` for changed
column types / nullability / defaults (by id), `delete` for dropped ones, and REFERENCES links with
`properties {constraintName, fromColumns, toColumns, onDelete}` for foreign keys. Do **not** re-upload a whole SQL
file into a lake that already has those tables (the bulk upload rewrites table ids — BREEZEAI-1769).

## Phase 5 — Plan (gate)

Dry-run every unit's payloads (`sync_nodes.py … --dry-run`, nothing written; its `byOp` gives the
create / update / delete / move counts) and show one line per unit (example, made-up PRs):

```
PR #101 order notes (backend)       — functional: 3 updated · 2 created · 0 deleted · 0 moved | design: —
PR #102 settings rename (backend)   — functional: 40 updated (text only: env var renamed)
PR #103 retry bug fix (backend)     — skip: fix makes the code match what the graph already says
Review (not deleted without --prune): Scenario "Export orders as XML" — route removed in PR #101
```

Interactive: approve all / per unit / edit. `--dry-run` stops here. A dry-run `invalid` (exit 2) names the op and
why; fix the payload once and dry-run again.

## Phase 6 — Write, verify, record

Per unit in merge order, per ontology in the order functional → design → architecture → schema:

```bash
RESULT=$(python3 <pluginRoot>/skills/shared/sync/sync_nodes.py functional <unit>/functional.json --project <uuid>)
RESULT=$(python3 <pluginRoot>/skills/shared/sync/sync_nodes.py design     <unit>/design.json     --project <uuid>)
RESULT=$(python3 <pluginRoot>/skills/shared/sync/sync_nodes.py ops        <unit>/architecture.json --project <uuid>)
RESULT=$(python3 <pluginRoot>/skills/shared/sync/sync_nodes.py ops        <unit>/schema.json       --project <uuid>)
```

- Run each in the foreground (Bash timeout ≥ 300000 ms) and keep its JSON line in `log.jsonl`
  (`{unit, ontology, status, created, reused, ops, batchId}`). A tool timeout → run the same command again (replays).
- One unit = one batch per ontology: keeps each request well under the 60 s load-balancer limit. A unit with more
  than ~400 ops is split by entry point.
- Pace writes (~3 s between units) and back off on 5xx; never run units of the same project in parallel.
- Verify: re-read the touched scenarios (`Get_all_steps_actions_for_a_scenario_id`) and check the new / updated
  nodes are there and the deleted ones are gone.
- After the last unit of a repo succeeds, set `state.json[repo][ontology] = head`.

## Phase 7 — Report

Per repo: range, units reviewed / skipped / written, nodes created / updated / deleted per ontology, the review
list (deletions not applied, uncovered files that hold no EP), failures with their problem message, and the next
`--from last` start point.

## Rules

- Never regenerate a whole repo here; for a first build use the generate-* skills or `/breeze:onboard-project`.
- Never write through `/functional-graph/v2/upsert` or the MCP create/update tools: they match by name (a renamed
  node becomes a twin) and cannot delete or move in one transaction.
- Keep ids: an update that recreates a node loses its citations, design links and history.
- Deletions need evidence in the diff (the route / handler / page is gone at `head`).
