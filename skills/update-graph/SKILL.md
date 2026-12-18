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
Reads go through the Breeze MCP tools wherever one exists. The index export, the sync-nodes writes and the
`ontologyCommitId` update have no MCP tool and use REST with the API key (env `BREEZE_API_KEY`, else `apiKey` in
`.breeze.json`; never print it). The key must belong to the same Breeze deployment as the MCP server: a
`.breeze.json` written for another project or deployment carries a key that answers 401 there (Phase 0 checks).

## What it does

```
Phase 0  inputs: repos, freshness (MCP), key check, code-graph re-sync, range per repo, ontologies, mode
                                                                    → .breeze/update-graph/run-<ts>/
Phase 1  units of work: one unit per merged PR (or per commit group); skip non-functional ones
Phase 2  graph index: export the project's graphs once + who cites which file   (graph_index.py export)
Phase 3  impact per unit: changed files → existing nodes + changed entry points   (graph_index.py impact)
Phase 4  regenerate per ontology, only what the unit touched (sub-agents, update mode)
Phase 5  plan: dry-run every unit, show create / update / delete per ontology → approve (gate)
Phase 6  write: one sync-nodes transaction per unit, in merge order; verify; record state + ontologyCommitId
Phase 7  report
```

Scripts (stdlib Python): `<pluginRoot>/skills/update-graph/scripts/graph_index.py` (export, impact, subtree, repos,
ontology-commit) and
`<pluginRoot>/skills/shared/sync/sync_nodes.py` (the write). Everything is recorded under
`.breeze/update-graph/` in the workspace: `state.json` (last synced commit per repo and ontology), `log.jsonl`
(one line per unit and decision), and one folder per run holding the index, the impact files, the payloads and
the sync results. **Resume rule:** if a run folder has units without a `written` entry in `log.jsonl`, continue
from the first one; a resent unit replays (same `batchId`) or reuses, it never writes twice.

## Inputs

| Flag | Meaning | Default |
|---|---|---|
| `--from` | `PR#[,PR#…]` (merged PRs, read with `gh`/`git log --merges`), `base..head` commit range, `since:<date or commit>`, or `last` (see "Start point" below) | `last` |
| `--repo <path>` | repo checkout(s) to read; repeatable. Each must be indexed in the project's code graph (`Call_List_Repositories_`) | the current repo |
| `--ontologies` | any of `functional`, `design`, `architecture`, `schema` | every ontology the project already has nodes in |
| `--dry-run` | stop after Phase 5 (plan only) | off |
| `--autonomous` | take the gates' recommended answers and log them | off |
| `--prune` | allow deletes (removed features); without it deletions are listed for review | on in interactive mode after the plan gate, off in `--autonomous` |

## Phase 0 — Inputs, freshness, key, re-sync

**Freshness (MCP).** Read both once, at the start:

- `Call_Get_Project_Details_(uuid)` → `ontologyUpdatedAt`: per ontology (`functional`, `design`, `architecture`,
  `dataLake`) when it was last written, by whom and through what (`source`: sync-nodes, ui, import, …), and
  `nodeCounts.byLabel` (which ontologies the project has nodes in: the default `--ontologies`).
- `Call_List_Repositories_(projectUuid)` → per repo: `_id`, `name`, `gitBranch`, `repoUrl`, `commitId` (the code
  graph's commit), `ontologyCommitId` (the commit the functional / design / architecture graphs were last synced
  to; `null` = never recorded) and `fileGraphStatus`.
  An older MCP server leaves the `ontologyCommitId` field out (absent, not `null`): then read it with
  `graph_index.py repos --project <uuid>` (REST, same rows).

Map each `--repo` checkout to its row by remote URL (`git remote get-url origin` vs `repoUrl`) or folder name.
`head` for a repo is `origin/<gitBranch>` after `git fetch origin <gitBranch>`, not the local branch: the checkout
may sit on a feature branch with uncommitted work. Never switch or reset it; when the regeneration agents need the
tree at `head`, give them `git archive origin/<gitBranch> | tar -x -C <run>/heads/<repo>` (or a detached
`git worktree add`) instead.

**Start point (`--from last`)**, per repo, first that applies:

1. `ontologyCommitId` from the server, when it is an ancestor of `head` (`git merge-base --is-ancestor`).
2. `state.json[repo]`: the oldest commit over the chosen ontologies (an ontology missing from it means its range
   starts earlier: use the next rule for it).
3. `since:<time>` from `ontologyUpdatedAt`: the oldest `at` over the chosen ontologies, minus a margin of a few
   hours (a graph build reads code that merged before it finished). Say that this start is time-based and an
   estimate; units the graph already reflects fall out as "skip: graph already says this" in Phase 3.
4. None of these → ask (interactive) or stop with the reason (`--autonomous`).

Show the chosen start per repo with its source (`ontologyCommitId` / `state.json` / `ontologyUpdatedAt` / asked)
and the number of merged units in range. A repo with no commits in range is reported "up to date".

**Key check.** Before the first REST call run `graph_index.py repos --project <uuid>` once. A 401 / 403 means the key
is for another deployment or project: ask for one from `<uiBaseUrl>/mcp/generate/key` and pass it as
`BREEZE_API_KEY` for this run. Do not write it into a `.breeze.json` that belongs to another project.

**Code-graph re-sync (MCP).** The regeneration agents read the code graph and the code at `head`, so each repo's
`commitId` must equal `head` (or be a descendant of it). For every repo behind:

1. `Manage_Repository(projectUuid, action="retry", repositoryId=<_id>)`: it answers
   `Sync started … <old> -> <new>`. Check `<new>` is `head` (a different value means the branch moved again or
   `gitBranch` is not the branch you fetched: stop and say so).
2. Poll `Call_List_Repositories_` (every ~60 s, use a Monitor / wakeup, not a sleep loop) until the repo's
   `fileGraphStatus` is `active` and `commitId` is `head`. `started` / `node_creation` / `relationship_creation`
   / `creating_embeddings` / `metadata_addition` = still working; `error` → report `statusMessage` / `failedStep`
   and retry once; no `progressAt` change for 30 min = stalled → retry once.
3. Phases 1–3 need only git and the index: run them while the re-sync runs; start Phase 4 for a repo only when it is
   `active` at `head`.

A repo without `repoUrl` was uploaded, not git-linked: `Manage_Repository` cannot re-sync it. Ask the user to
re-upload it with `/breeze:onboard-repository` (local mode) or accept a stale code graph (the agents then rely on
the checkout only; say so in the report). Without the MCP server, `/breeze:onboard-repository`'s
`git_onboard.py sync --only <key>` does the same over REST.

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
resolves every citation to its file. `schema` reads the DDL / ES / NoSQL / graph-DB nodes of every DataLake
(`/db-ontology/<dataLakeId>/<label>`); each carries `dataLakeId`. Check the exit code (do not pipe the command
into `tail` and lose it): an export that fails leaves an empty index, and every file then looks `uncovered`. On a large project this takes minutes; reuse the index for every unit of the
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
Design Pages are searched too (their `routes`, description and name; each term also matches literally, so a route
with `?` or `(` is found as written): a Page hit comes back in `otherNodes` as `Page:<id>` with `text:<match>`.

Gives, per changed file, the scenarios (functional), design nodes and architecture nodes that cite it, and the
`uncovered` files no node cites. Then decide per unit, reading the diff hunks:

| Change | Functional | Design | Architecture / schema |
|---|---|---|---|
| Entry point added (route, queue handler, MCP tool, UI route/page/dialog) | new subtree for that EP | new journey/flow for its scenarios; a new page only for a new route — a new dialog, drawer, side panel, tab or wizard step is a new component (ORGANISM) on the page that opens it, and its steps link to that page | new component if it is a new service/queue/store |
| Entry point changed (handler, its services, validation, messages, fields) | the scenarios that cite the touched files, plus the EP's scenarios found by `Functional_Graph_Search` on the route/handler | pages/components of those scenarios | the component's description / technology / links |
| Entry point removed | its scenarios → delete (with `--prune`), else review list | its journeys/pages → delete or review | component → delete or review |
| Shared code changed (util, model, client) | scenarios citing it **and** whose behaviour the hunk changes (read it; most shared edits change nothing visible) | as functional | as functional |
| Route path changed / added / removed in a router file (same screen) | — | a mechanical `update` of the Page's `routes` (its full new list; its last route removed → `"routes": null`, never `[]`); find the Page by its old route in the index (`Page.routes`, `impact --grep`), or — for an added route or a Page with no `routes` yet — by the registry entry's `id` / `sourceFile` | — |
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
- **one persona per payload** (`validate.py schema` allows one): when an EP's scenarios span several personas the
  agent writes `payload.<persona-slug>.json` per persona next to `OUTPUT_PATH`. Dry-run and write every file; drop
  exact duplicates (an agent may also copy one of them to `payload.json`).

**Mechanical edits need no agent.** A text-only change (a renamed env var, a page size, a removed operator, a
dropped vendor) and a delete of nodes whose route / handler is gone are written as a ready `ops` file
(`{"nodes":[{"op":"update","label","ref","set":{<field>: <full new value>}}]}`, `{"op":"delete",...}`) per unit.
`set` replaces the whole field, so build the new value from the node's current text in the index. When two units
edit the same node, the later one must start from the earlier one's result (merge order), not from the index —
otherwise the second write silently undoes the first.

Embeddings: the server re-queues embeddings for every updated node, so changed text and urls are searchable again
after the write. Validate with `validate.py` as usual — it detects an update payload (ids / `_context` /
`deletes`) and checks only the changed and new nodes.

**Design** (`design` chosen, UI units only) — `breeze:design-from-ui-structuring-agent` with `MODE: update`, per
UI unit (a large unit split into jobs of ~20 scenarios, grouped by outcome). It needs the ids of the steps and
actions the functional write creates, so it runs **after** the functional write:

1. `graph_index.py export --ontologies functional --labels Scenario,Step,Action --out <run>/index-after` — the new
   ids are the ones not in the run's index.
1b. **Registries (compulsory).** Before the first job of a UI repo, bring its component and page registries up to
   date — `/breeze:generate-component-registry {uiRepo}` then `/breeze:generate-page-registry {uiRepo} --scenarios
   <this run's UI scenario ids>`, both in **merge** mode (builds them when missing; keeps the ids earlier runs wrote
   back). Same rules as `generate-design-from-ui` Phase 0d: component registry first, both verified non-empty, never
   `"none"`; a failure stops the design half (the functional write stays).
2. Per job, give the agent `SCENARIOS_FILE` (the scenarios after the write, steps and actions with ids and an
   `isNew` flag), `EXISTING_DESIGN` (each existing journey of those scenarios with its flows, pages and components,
   ids kept), `DESIGN_CHANGES` (the unit's design rows from `impact.json`), `COMPONENT_REGISTRY` and
   `PAGE_REGISTRY` (the two paths from 1b); new pages and components take their registry names. It then: updates only the fields now
   wrong; links each new step to the Flow / Page that shows it and each new action to the Component that performs
   it (an `update` op with `links` adds them); creates a journey only for a new scenario; reuses components by name
   (a component several jobs create — e.g. one shared dialog — is created once and reused by the others).
   A Page is a route: a step done in a dialog, drawer, side panel, tab or wizard step links to the page that opens
   it, and the overlay is a component on that page — never a new Page. An existing Page that is really an overlay
   is left as it is (no delete or convert in an update run) and named in the report under "Pages that should be
   components".
3. Deleting a scenario deletes its UserJourney (server cascade): do not list those journeys as deletes.
4. A router-only path change (the screen itself unchanged) needs no agent: a mechanical `update` with
   `set: {"routes": [<full new list>]}` on the Page found by its old route in the index, or by the registry entry's
   `id` / `sourceFile` when the Page has no matching route yet (`set` replaces the list). When the new list is
   empty (its last route removed), send `set: {"routes": null}` in a ready `ops` file: the backend ignores an
   empty list and keeps the stale routes, so never send `[]`.

Then dry-run, show the design plan (Phase 5) and write it like the other ontologies.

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
- Verify: export the touched labels again and compare them with the run's index and the payloads written:

  ```bash
  python3 <pluginRoot>/skills/update-graph/scripts/graph_index.py export --project <uuid> --out <run>/index-after \
    --ontologies functional,design --labels Scenario,Step,Action,UserJourney,Flow,Page,Component
  python3 <pluginRoot>/skills/update-graph/scripts/graph_index.py verify --before <run>/index --after <run>/index-after \
    --payload functional:<file> --payload design:<file> --payload ops:<file> ...   # in write order
  ```

  It reports deleted nodes still present, updated fields that differ from the last value sent (a list as the
  backend stores it; a `routes` sent as `null` still present), a Page whose routes were "cleared" in a way that clears
  nothing (`routeClearsIgnored`: `[]` in an ops file, or `null` / `[]` on a Page in a design payload), and new steps /
  actions of designed scenarios that no Flow / Page / Component links. Fix what it lists (re-send the unit, an
  `update` op with the missing `links`, or the clear as `"routes": null` in an ops file) before moving
  `ontologyCommitId`. For a handful of scenarios,
  `Get_all_steps_actions_for_a_scenario_id` is enough.
- A 502 / 503 / 504 from the load balancer ("failure to get a peer from the ring-balancer") is transient:
  `sync_nodes.py` retries it; a script of your own should retry it too (the batchId makes a resend safe).
- After the last unit of a repo succeeds, set `state.json[repo][ontology] = head` for every ontology written, and
  for every chosen ontology whose units were all skipped (the graph already matches `head`).
- **`ontologyCommitId`** (server-side, one per repo, read by the UI and by the code diff document flow as "the
  graphs reflect the code up to here"): move it to `head` only when, for that repo, every ontology the project has
  nodes in was in scope and is now at `head` (written or nothing to change). There is no MCP tool for it:

  ```bash
  python3 <pluginRoot>/skills/update-graph/scripts/graph_index.py ontology-commit --project <uuid> \
    --repo-id <_id from Call_List_Repositories_> --commit "$(git -C <repo> rev-parse origin/<gitBranch>)"
  ```

  It needs a project OWNER / ADMIN key, and the full 40-character SHA, which must be on the repo's branch. Then
  confirm with `Call_List_Repositories_` that the row shows it. If only some ontologies were updated (e.g.
  `--ontologies functional`), leave `ontologyCommitId` where it is: moving it would mark the others current too.
  The partial progress is kept in `state.json`. A 403 → report it and the command to run with an owner key.
  `--dry-run` never moves it.

## Phase 7 — Report

Per repo: range and where its start came from, code-graph re-sync (`commitId` old → new, or "already at head"),
units reviewed / skipped / written, nodes created / updated / deleted per ontology, the `verify` result, the review
list (deletions
not applied, uncovered files that hold no EP), failures with their problem message, `ontologyCommitId` old → new
(or why it was not moved), and the next `--from last` start point.

## Rules

- Never regenerate a whole repo here; for a first build use the generate-* skills or `/breeze:onboard-project`.
- Never write through the per-node MCP create/update tools (or any name-matching upsert path): they match by name (a renamed
  node becomes a twin) and cannot delete or move in one transaction. sync-nodes carries ids, so it updates/deletes/moves in place.
- Keep ids: an update that recreates a node loses its citations, design links and history.
- Deletions need evidence in the diff (the route / handler / page is gone at `head`).
