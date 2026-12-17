---
name: repair-overlay-pages
description: >
  Repair design graphs where dialogs, modals, drawers, side panels, tabs, sections or wizard steps were saved as
  Pages. A Page is a route (a popup window counts as one); each such overlay page becomes a component on the page
  that opens it, and that parent page takes its place: it joins every flow the overlay was on and gets all of its
  steps, the overlay's components move to it, its actions go to the overlay component, then the overlay page is
  deleted — one sync-nodes transaction per page. The parent comes from the code (component / page registries built
  from the UI repo, the code graph), then from the flows; anything unclear is asked, never guessed. Plans every
  before → after case and every touched scenario first, dry-runs, writes only on approval, verifies after. Use
  when: "fix overlay pages", "dialogs saved as pages", "turn these pages into components", "pages that should be
  components", "clean up overlay_pages", "repair design pages".
argument-hint: "[ui-repo-path] [--project <uuid>] [--min-confidence high|medium] [--dry-run]"
---

## What this skill does

Earlier design runs (before plugin 3.24.0, and the backend design agent before the same fix) saved parts of a
screen as Pages: "Edit User Dialog", "Filters Drawer", "Billing Tab". This skill fixes the graph that is already
there. It never deletes a Page before its parent page holds everything the Page held.

```
BEFORE                                      AFTER
Flow "Create a record from an email"        Flow "Create a record from an email"
 ├─ Page "Email Detail"                      └─ Page "Email Detail"
 │    └─ Step "Open the email"                    ├─ Step "Open the email"
 └─ Page "Quick Create Dialog"   (deleted)        ├─ Step "Enter record details"   ← moved
      ├─ Step "Enter record details"              ├─ ORGANISM "Record Details Form" ← moved (overlay content)
      ├─ FormPageLayout                           └─ DetailPageLayout               (its own, unchanged)
      └─ Record Details Form, Text Input…
```

## Project

Project-bound per the plugin's `CLAUDE.md`. Needs the Breeze API key (env `BREEZE_API_KEY`, else `apiKey` in
`.breeze.json`; if neither, ask once and point at `<uiBaseUrl>/mcp/generate/key`; never echo it). Writes only
through sync-nodes (`skills/shared/sync/sync_nodes.py ops`) — never Cypher, never the MCP design write tools: the
backend keeps each node's `flowIds` / `stepIds` / `pageIds` lists, embeddings and `nameKey` in step with the links.

## Inputs

- **UI repo path** (strongly recommended): `$ARGUMENTS`, else `.breeze.json` `targetRepos.frontend`, else ask. It
  is the code evidence for which page opens which overlay. Without it the skill still runs on the graph alone, and
  more pages end up unresolved.
- **Platform**: `designGraph.platform` as `generate-design-from-ui` resolves it (registries are platform-scoped).

Run folder: `.breeze/repair-overlay-pages/<yyyymmdd-hhmm>/` (export `before/`, `after/`, `run/` with the plan and
batches, `parents.json`, `keep.json`). It is the audit trail — keep it.

---

## Phase 1 — Code evidence: the registries

Bring the component registry and then the page registry up to date for the UI repo, exactly as
`generate-design-from-ui` Phase 0d does (`/breeze:generate-component-registry {uiRepo}`, then
`/breeze:generate-page-registry {uiRepo}`, merge mode). They read the router and the overlay code:

- page registry: every route, and under each the dialogs / drawers / panels it opens (`overlays`), and old
  overlay Page nodes it recognised (`legacyPage`);
- component registry: each overlay / tab / wizard-step component with `kind` and `openedFrom` (the route that
  opens it).

No UI repo → skip and say so in the report ("parents from the graph only").

## Phase 2 — Export the graph (before)

```bash
python3 <pluginRoot>/skills/update-graph/scripts/graph_index.py export --project <uuid> \
  --ontologies functional,design --labels Scenario,Step,UserJourney,Flow,Page,Component --out <run>/before
```

REST label pages, not the MCP "complete graph" tools (they cap silently). Citations are resolved to files.

## Phase 3 — Plan

```bash
python3 <pluginRoot>/skills/repair-overlay-pages/scripts/overlay_repair.py plan --index <run>/before --out <run>/run \
  --page-registry <existingpages.json> --component-registry <existingcomponents.json> \
  [--parents <run>/parents.json] [--keep <run>/keep.json] [--min-confidence medium] [--pages-per-batch 20]
```

`--pages-per-batch` puts several overlay pages in one sync-nodes request (one transaction; the backend has no op
limit, 10 MB body). Use 1 for the first project and while reviewing; 20 once the plan is trusted — a refused batch
then holds back all its pages, so split it to find the bad one.

It finds the overlay pages with the same detector as `validate-design-graph` (`overlay_pages`: cited code file,
registries, name, shared file; Pages the page registry lists as routes are exempt; popup windows are pages and are
never touched), resolves a parent page **per flow**, and writes `plan.json`, `plan.md`, `unresolved.json` and one
batch per ready page in `ops/`. Default `--min-confidence medium` (name or better); use `high` for a first, safest
pass (code or registry evidence only).

### Where the parent comes from (first match wins, per flow)

| Code | Source |
|---|---|
| P3 | `parents.json` (Phase 4 — the code graph or a person) |
| P1 | page registry: the overlay is listed under a route's `overlays` (or as its `legacyPage`) — from the code |
| P2 | component registry: the overlay component's `openedFrom` route → that route's page — from the code |
| P4 | the flow: exactly one other non-overlay page on it |
| P5 | the same parent as the overlay's other flows, when they all agree |
| P6 | the parent is itself an overlay (a dialog opened from a dialog) → followed up to the page that opens it |

A parent must be on the same platform. A page with any flow left without a parent is **not** planned (it would be
half moved); it goes to `unresolved.json`.

## Phase 4 — Resolve the unresolved with the code

For each page in `unresolved.json` (reason U1 — several or no candidates, U2 — on no flow):

1. **Find its code.** `Code_Graph_Search(uuid, query: "<page name> — <description>")` (semantic; the design graph
   named these pages, so exact file names rarely match), and in the UI repo grep for the name's words in
   `*Dialog*` / `*Modal*` / `*Drawer*` / `*Tab*` / `*Step*` files. Confirm by reading the file: the fields and
   actions must match the page's steps.
2. **Find what opens it.** In the UI repo: who imports it, who calls `dialog.open(X)` / renders `<X open=…>` /
   sets the tab. Through the code graph when there is no repo: `Get_Code_Nodes_By_Label(label: "File", filters:
   {"name": "<file name>"})`, then the files that `IMPORTS` it. Map the opener to a route with the page registry
   (`sourceFile`, `routes`) and that route to its Page node.
3. **Decide, with evidence.**
   - one opener page → `parents.json`: `{"<overlay id>": {"parent": "<page id>", "source": "code: <file> opened
     from <file>"}}`;
   - opened from different pages in different flows → `{"byFlow": {"<flow id>": "<page id>", …}}`;
   - the code shows it is a screen of its own (a route, a popup window with its own URL) → add its id to
     `keep.json`;
   - nothing conclusive → ask the user, showing the candidates per flow from `unresolved.json`. Never pick one.
4. Re-run Phase 3 with `--parents` / `--keep`. Pages still unresolved stay out of this run; for U2 (no flow) or
   scenarios whose design is mostly overlays, re-generating the scenario with `/breeze:generate-design-from-ui`
   (plugin ≥ 3.24.0) is often cleaner — then rerun this skill to remove the old pages.

## Phase 5 — Review gate (always, also with `--dry-run`)

Show from `plan.md`:

- the totals line, the **case table** (below) with counts, and the unresolved count by reason;
- **components already on no page** (`orphanComponents`): the backend's Page delete prunes every component of the
  project that no page or component contains — not only the repaired pages' children — so these disappear with
  the first write. Re-link the ones to keep (a reuse `create` with a Page link) or get an explicit OK to lose them;
- 10 ready pages across different cases: overlay → parent(s), steps moved, components moved, the batch file;
- **Scenarios before → after**: every scenario whose steps move, with the pages its steps sit on before and after.
  Each must still reach every step it had; no scenario may lose a page that was a real screen.

Ask: "Write the {N} ready repairs for project <name>?" Write nothing without an explicit yes. `--dry-run` stops here.

## Phase 6 — Dry-run, then write

1. Dry-run every batch: `sync_nodes.py ops <run>/run/ops/<file> --project <uuid> --dry-run`. A refused batch
   (exit 2) names the op in `problems[]`: fix that page once (or drop it from this run and list it), never the
   whole set.
2. Write the batches **one at a time, in file order**: `sync_nodes.py ops <file> --project <uuid>`. Each is one
   transaction — the page is repaired whole or not at all. Exit 1 (network / server) → rerun the same command once
   (an identical batch replays, never writes twice); still failing → stop and report what was written.
3. Log each result (`created` / `reused` / `byOp`) to `<run>/run/written.jsonl`.

Do one project per run. On a project with copies (same pages in several projects), finish one copy, verify, then
the others.

## Phase 7 — Verify

```bash
python3 <pluginRoot>/skills/update-graph/scripts/graph_index.py export --project <uuid> \
  --ontologies functional,design --labels Scenario,Step,UserJourney,Flow,Page,Component --out <run>/after
python3 <pluginRoot>/skills/repair-overlay-pages/scripts/overlay_repair.py verify \
  --before <run>/before --after <run>/after --plan <run>/run/plan.json
```

It fails (exit 1) when: an overlay page is still there after its batch, a parent is missing from a flow it should
now be on, a step that moved is not on its parent, a step that was on any page is now on none, a moved component
is gone or on no parent, an action of the overlay is linked to no component, a flow has no page, or a component
(not a TEMPLATE) is newly on no page. Fix what it names with a targeted batch; do not re-send the plan.

Then run `/breeze:validate-design-graph` with `--page-registry` / `--component-registry`: `overlay_pages` should
list only the unresolved and kept pages.

## Phase 8 — Report

Counts (overlay pages found · repaired · kept as screens · unresolved by reason), the case table, the scenarios
before → after for the repaired pages, the unresolved list with what is needed for each, verify and validator
results, and the run folder path.

---

## Every before → after case

The planner tags each repair with the cases it hit (`cases` in `plan.json`, column in `plan.md`):

| Code | Before | After |
|---|---|---|
| F1 | parent already on the overlay's flow | nothing to add |
| F2 | parent not on one of the overlay's flows | parent added to that flow |
| F3 | overlay was the only page of a flow | parent added — the flow is never left without a page |
| S1 | step already on the parent | nothing added |
| S2 | step on the overlay, in a flow | linked to that flow's parent |
| S3 | step on the overlay, in none of its flows' step lists | linked to the parent of its scenario's flow |
| S4 | no flow or scenario says which parent | linked to every parent (listed for review) |
| M1 | one overlay page opened from several pages (shared dialog) | component on each parent; each step goes to the parent of its own flow |
| C1 | overlay holds one ORGANISM | that organism moves to the parent and is the overlay component |
| C2 | overlay holds no ORGANISM | an ORGANISM named after the overlay is created on the parent, holding its molecules / atoms |
| C3 | a component with the overlay's name already exists | reused, linked to the parent |
| C4 | overlay holds several ORGANISMs | each moves to the parent, no wrapper (organisms do not nest) |
| C5 | component already on the parent | only its link to the overlay goes, with the delete |
| C6 | component only on the overlay (or on other pages) | moved to the parent; its other pages stay |
| C7 | the overlay's TEMPLATE | left; the parent keeps its own layout (the template is pruned if no page uses it) |
| A1 | actions on the overlay page | linked to the overlay component |
| A2 | actions on the overlay page, several organisms | linked to the organism with the most actions (listed for review) |
| U1–U5 | no parent for a flow · on no flow · parent on another platform · parent loop · a step would land on no page | **not written** — Phase 4 |

Several pages in one batch never share a created ref (`ov-<page id>`). Order inside every batch: parent page links (flows, steps) → overlay component create / update → component
moves → action links → delete the overlay page. A design delete prunes children no other node references, so
nothing may still hang only on the overlay when it is deleted.

## Rules

- A Page is a route. A popup that opens as a window of its own is a page — never repaired.
- Never write without the Phase 5 yes. Never guess a parent: unresolved pages stay as they are.
- One sync-nodes batch per overlay page; one project per run.
- Never Cypher, never MCP design write tools.
- Links that only exist in the graph database and not in the REST export (an Api, Scenario or Outcome mapped
  straight to a Page — rare) are not carried over; name them in the report if `Get_Design_Nodes_By_Label` shows
  them on a page being repaired.

## See also

- `/breeze:validate-design-graph` — finds overlay pages (`overlay_pages`) on any project; this skill fixes them in
  bulk.
- `/breeze:generate-design-from-ui` — builds new design the right way; re-generate scenarios this skill cannot
  resolve.
