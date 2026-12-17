---
name: validate-design-graph
description: >
  Validate the design graph for structural integrity, ontology compliance,
  and functional graph linkage. Supports validating all personas or a
  selected subset. Checks orphan nodes, empty hierarchy, duplicate names,
  missing scenarioIds, invalid enums (lowercase modality/pageType/type),
  template compliance, supportingComponents rules, actionIds on pages,
  Pages that are really dialogs / drawers / tabs / wizard steps,
  and optional cross-validation against the functional graph. Use when:
  "validate design", "check design graph", "audit design graph",
  "design graph health check", "design quality", "validate for persona".
---

## Project

This skill is project-bound — it needs a `projectUuid`. Resolve it per `CLAUDE.md` at the plugin root: a `--project <name|uuid>` flag, a bare UUID, or a natural-language project hint in the prompt → otherwise the `projectUuid` in `.breeze.json`. A per-invocation override applies to that invocation only and must NOT mutate `.breeze.json`. If no project resolves, list accessible projects via `Call_List_Project_` and ask the user to pick (or run `/breeze:project setup`). Announce the active project on the first response line: `Project: <name> (<uuid>)`. Auth handling on Breeze MCP 401s is also covered in `CLAUDE.md` (point the user at `/breeze:project auth`).

---

## Step 0 — Resolve Platform Config

Read `designGraph.platform` from `.breeze.json`:

- If present → set `PLATFORM_ID = designGraph.platform.id` and
  `APP_SUFFIX = designGraph.platform.suffix`
- If absent → set `PLATFORM_ID = ""`, `APP_SUFFIX = ""`

When `APP_SUFFIX` is set, filter collected design nodes to only those
whose name ends with `APP_SUFFIX`. Nodes from other platforms are
excluded from validation — they belong to another platform's graph.
**Also keep the unfiltered UserJourney list** (Step 2): a scenario is
allowed one journey on any platform, so the duplicate-scenarioId and
journey-platform checks need every platform's journeys to see a
cross-platform duplicate.

---

## Step 1 — Choose Scope (All or Selected Personas)

Before collecting data, ask the user what to validate:

```
Validation Scope:

  1. **All personas** — validate the entire design graph
  2. **Selected personas** — validate only UserJourneys linked to
     specific personas

Choose 1 or 2:
```

Default: 1 (all).

**If user chooses 2 (selected personas):**

1. Call `Get_complete_functional_graph` with the project UUID
2. Extract the list of personas from the functional graph
3. Present the personas:
   ```
   Personas found:
     1. Admin User
     2. Customer
     3. Support Agent
     ...

   Enter persona numbers (comma-separated), or "all":
   ```
4. Record `selectedPersonas` — the chosen persona names/IDs
5. Walk the functional graph: for each selected persona, collect all
   Outcome → Scenario chains. Record the set of `scenarioIds` that
   belong to these personas as `scopedScenarioIds`
6. These `scopedScenarioIds` will be used in Step 2 to filter which
   UserJourneys (and their descendant Flows/Pages/Components) are
   included in validation

**If user chooses 1 (all):** set `scopedScenarioIds = null` (no
filter — validate everything).

---

## Step 2 — Collect Design Graph Data

Fetch all design nodes by label. For each label, paginate until all
nodes are collected:

```
FOR label IN ["UserJourney", "Flow", "Page", "Component"]:
  page = 1
  LOOP:
    result = Get_Design_Nodes_By_Label(uuid: <projectUuid>, label: label, page: page, limit: 100)
    append items to collection
    IF collected >= total → EXIT
    page += 1
  END LOOP
```

**If `scopedScenarioIds` is set (persona filter active):**

After collecting all nodes, filter down to only the relevant subgraph:

1. **UserJourneys:** keep only those whose `scenarioId` is in
   `scopedScenarioIds`
2. **Flows:** keep only those whose `userJourneyIds` contains at
   least one kept UserJourney
3. **Pages:** keep only those whose `flowIds` contains at least one
   kept Flow
4. **Components:** keep only those whose `pageIds` contains at least
   one kept Page

> **Shared components:** A Component may belong to multiple Pages
> (some in-scope, some not). Keep it if ANY of its `pageIds` is
> in scope. Validation will only check its relationships within
> the scoped subgraph.

Log the filter result:
```
Persona filter applied:
  Personas: {names}
  Scenarios in scope: {N} / {total}
  UserJourneys: {kept} / {total}
  Flows: {kept} / {total}
  Pages: {kept} / {total}
  Components: {kept} / {total}
```

Combine all (filtered) nodes into a single JSON file keyed by label
(`UserJourney`, `Flow`, `Page`, `Component`) and add **`AllUserJourneys`**:
every UserJourney of the project, before the suffix/persona filters. Save
to `design-graph-export.json` in the project root. Only the
duplicate-scenarioId and journey-platform checks read `AllUserJourneys`;
every other check uses the filtered `UserJourney` list. Findings that touch
only other apps' journeys go to the check's `otherPlatforms` list and do not
count toward this graph's health.

---

## Step 3 — Collect Functional Graph (optional but recommended)

> **If persona filter was used:** the functional graph was already
> fetched in Step 1. Reuse it — do not fetch again.

Ask the user (only if functional graph was NOT already fetched):
> "Do you want to cross-validate against the functional graph? (y/n)"

**If yes (or already fetched in Step 1):**
1. Call `Get_complete_functional_graph` with the project UUID
   (skip if already fetched). It returns 10 personas per call: page with
   `skip` (0, 10, 20, …) until you have `Get_all_personas(uuid).total`
   personas, and merge the pages into one file. One call silently checks
   only the first 10.
2. Note the saved file path — pass it to the validation script with `--functional`
3. If persona filter is active, also pass `--scenario-ids <comma-separated IDs>`
   so the script only checks coverage for in-scope scenarios

**If no:**
- The script will still run all structural checks; it will skip
  functional linkage validation

---

## Step 4 — Run Validation Script

Run the validation script against the saved design graph file:

```bash
# Without functional cross-validation
python3 {SKILL_BASE_DIR}/scripts/validate-design.py design-graph-export.json design-validation-report.json

# With functional cross-validation
python3 {SKILL_BASE_DIR}/scripts/validate-design.py design-graph-export.json design-validation-report.json --functional <functional-graph-file>

# With the registries (sharper overlay-pages check) — add to either command
  --page-registry <OUTPUT_BASE>/existingpages.json --component-registry <OUTPUT_BASE>/existingcomponents.json
```

Pass the registries whenever they exist (the `existingpages[.<platform-id>].json` /
`existingcomponents[.<platform-id>].json` that `generate-design-from-ui` used, usually `{uiRepo}/design_output`).
Without them the overlay-pages check still runs on names, cited files and descriptions, but cannot tell an inline
dialog from its route page, and cannot exempt a real route named "… Section".

The script performs these checks automatically:

| Check | Severity | What it catches |
|-------|----------|-----------------|
| **Structural — P0** | | |
| Empty hierarchy | P0 | UserJourneys with no Flows, Flows with no Pages, Pages with no Components |
| Missing scenarioId | P0 | UserJourneys without a linked functional Scenario |
| Duplicate scenarioId (`duplicate_scenario_ids`) | P0 | More than one UserJourney for the same `scenarioId` (on any platform, from `AllUserJourneys`) — legacy data |
| Child platform (`child_platform_mismatch`) | P0 | A Flow/Page/Component not on the platform of the journey above it (`journeyPlatforms`), or shared by journeys on different platforms |
| Journey platform (`journey_platform_mismatch`) | P0 | A UserJourney not on its Scenario's Outcome's platform, or a scenario under Outcomes on two platforms. Needs `--functional` (skipped, with a note, when the functional graph has no Outcome `platform`) |
| Invalid enums | P0 | Invalid `modality`, `pageType`, `type`, `layoutType` values |
| Template compliance | P0 | Pages missing a TEMPLATE component |
| Dangling parent refs | P0 | Flow's `userJourneyIds` references a UserJourney that doesn't exist, Page's `flowIds` references a missing Flow, Component's `pageIds` references a missing Page |
| Broken hierarchy chains | P0 | Full chain validation: Component → Page → Flow → UserJourney — any broken link means the node is unreachable |
| **Linkage — P1** | | |
| Orphan nodes | P1 | Flows/Pages/Components with empty parent ID arrays (no parent at all) |
| Duplicate linkage | P1 | Same parent ID appearing multiple times in a node's array (e.g., same flowId twice in a Page's `flowIds`, same pageId twice in a Component's `pageIds`, same stepId twice in a Flow's `stepIds`) |
| **Naming — P1** | | |
| Duplicate names | P1 | Exact same name within a Flow/Page/Component type on one platform (considering modality/pageType). UserJourneys are excluded — two personas may each own a same-named UJ |
| Near-duplicate names | P1 | Fuzzy name matches — e.g., "LoginForm" vs "SignInForm", "UserListPage" vs "User List Page" (token-set similarity with synonym expansion) |
| Overlay pages (`overlay_pages`) | P1 | A Page is a route. Flags Pages that are really a dialog, drawer, side panel, tab, section or wizard step, from independent signals: the cited code file is one (`EditUserDialog.tsx`, `edit-user-dialog.component.ts`, a file under `dialogs/` `modals/` `drawers/` `tabs/` `steps/` …); the page registry lists it as an overlay (or `legacyPage`), or it cites a route's file without being that route (a dialog written inside the page file); the component registry has a component with `kind` for its file or name; its name ends in Dialog / Modal / Popover / Drawer / Overlay / Tab / Section / Wizard Step / Step N; it shares a cited file with another Page; its description calls it a dialog / modal / drawer / side panel. `confidence`: **high** (code or a registry says so, or two signals), **medium** (name only), **low** (description or shared file only — listed, not counted). Each item carries its `signals` and a `suggestedParent`. Pages the page registry lists as routes are exempt (`routeExempt`). "Panel", "Sheet", "Form" and "Popup" never flag ("Admin Panel", "Balance Sheet", "Expense Form" are screens; a popup opens as a window of its own, so it is a page). Existing nodes are not changed |
| **Component rules — P1** | | |
| supportingComponents | P1 | Below minimum count, references to non-existent components, TEMPLATEs referencing non-ORGANISMs |
| actionIds on Pages | P1 | Pages with actionIds (actions should map to Components only) |
| Lowercase enums | P1 | Enum values that should be UPPERCASE |
| Description coverage | P1 | Nodes with missing, empty, or placeholder descriptions (rejects: null, empty, <5 chars, "N/A", "TBD", "TODO", "placeholder") — reported per node type with coverage percentage |
| **Functional ↔ Design cross-validation (with `--functional`)** | | |
| Scenario coverage | P1 | scenarioIds in design not found in functional graph, human scenarios with no matching UserJourney |
| Step coverage | P1 | stepIds in Flows/Pages not found in functional graph, functional steps not referenced by any Flow or Page |
| Action coverage | P1 | actionIds in Components not found in functional graph, functional actions (in covered scenarios) not mapped to any Component |
| Step-action consistency | P1 | Component maps to an actionId whose parent step is not in any Flow reachable from that Component's Page — cross-level mismatch |
| **Cosmetic / Info** | | |
| Template naming | P2 | Template name doesn't match expected for pageType |
| Modality coverage | INFO | Which modalities are used and their distribution |
| Component distribution | INFO | ATOM/MOLECULE/ORGANISM/TEMPLATE counts |

Read the output `design-validation-report.json` — it's structured JSON.

---

## Step 5 — Present Results

Present the validation report in this format:

```
## Design Graph Validation Report

### Summary

| Metric | Value |
|---|---|
| Scope | {All personas / Selected: Persona1, Persona2} |
| Scenarios in scope | {N} / {total} |
| UserJourneys | {N} |
| Flows | {N} |
| Pages | {N} |
| Components | {N} (ATOMs: {N}, MOLECULEs: {N}, ORGANISMs: {N}, TEMPLATEs: {N}) |
| Health | {HEALTHY / NEEDS_ATTENTION / CRITICAL} |

### P0 Issues (Must Fix)

{List each P0 issue with specific node names and IDs}

### P1 Issues (Should Fix)

{List each P1 issue with specific node names}

### P2 Issues (Consider)

{List each P2 issue}

### Detailed Results

#### Structural Integrity (P0)

**Empty Hierarchy**
{Table of UserJourneys/Flows/Pages with no children}

**Dangling Parent References**
{Table of nodes referencing non-existent parents}

| Node Type | Name | Field | Dangling ID |
|-----------|------|-------|-------------|
| Flow | Login Flow | userJourneyIds | abc-123 (UserJourney not found) |
| Page | Dashboard | flowIds | def-456 (Flow not found) |

**Broken Hierarchy Chains**
{Table of components whose full chain to UserJourney is broken}

**Duplicate scenarioIds** (`duplicate_scenario_ids`)
{Table: scenarioId, journeys (name, id, platform)}

**Platform mismatches** (`child_platform_mismatch`, `journey_platform_mismatch`)
{Table: node, platform, expected platform (parent's or Outcome's)}

> Duplicates and platform mismatches are fixed by a system admin with
> `POST /design-ontology-graph/{uuid}/user-journeys/repair-scenario-links`
> (merges duplicate journeys, moves nodes to the Outcome's platform,
> recomputes `isDesignGenerated`); re-run this validation afterwards.

#### Linkage Quality (P1)

**Orphan Nodes**
{Table of nodes with empty parent ID arrays}

**Duplicate Linkage**
{Table of nodes with repeated IDs in their parent/link arrays}

| Node Type | Name | Field | Duplicate ID | Count |
|-----------|------|-------|--------------|-------|
| Page | Settings | flowIds | flow-abc | 2x |
| Component | SaveButton | pageIds | page-xyz | 3x |

#### Naming (P1)

**Duplicate Names**
{Tables per node type}

**Near-Duplicate Names**
{Table per node type with similarity score}

| Type | Name A | Name B | Similarity | Action |
|------|--------|--------|------------|--------|
| Flow | Email Login | Email Sign In | 0.80 | Merge → "Email Login" |
| Page | UserListPage | User List | 0.75 | Merge → "UserListPage" |
| Component | SearchInput | SearchField | 0.67 | Merge → "SearchInput" |

**Pages That Should Be Components** (`overlay_pages`) — high and medium first; low in a collapsed list after

| Confidence | Page | pageType | Signals | Suggested parent | Flows / steps |
|------------|------|----------|---------|------------------|---------------|
| high | Edit User | FORM | cites an overlay file: `src/app/users/dialogs/edit-user/…` | Users List | 2 / 3 |
| high | Create Project | FORM | cites the file of route page 'Project List' | Project List | 1 / 2 |
| medium | Billing Tab | DETAIL | name ends in 'Tab' | (from its code) | 1 / 1 |

Say whether the registries were passed; without them, note that an inline dialog and its route page can only show
as `low` "shares a file" pairs.

#### Component Rules (P1)

**Template Compliance**
{Table of pages missing templates or with wrong template names}

**Description Coverage**

| Node Type | Total | Missing | Coverage |
|-----------|-------|---------|----------|
| UserJourney | {N} | {N} | {pct}% |
| Flow | {N} | {N} | {pct}% |
| Page | {N} | {N} | {pct}% |
| Component | {N} | {N} | {pct}% |
| **Total** | {N} | {N} | {pct}% |

{Table of nodes with missing/invalid descriptions, per type}

**supportingComponents Violations**
{Table of components below minimum or with invalid refs}

#### Functional ↔ Design Cross-Validation (if --functional provided)

**Scenario Coverage**

| Metric | Value |
|---|---|
| Human Scenarios (functional) | {N} |
| Covered by Design | {N}/{M} ({pct}%) |
| Uncovered Scenarios | {N} |
| Dangling scenarioId refs | {N} |

{Table of uncovered scenarios}

**Step Coverage**

| Metric | Value |
|---|---|
| Human Steps (functional) | {N} |
| Referenced by Flows/Pages | {N} |
| Dangling stepId refs | {N} |
| Unmapped Steps | {N} |

{Table of unmapped steps — functional steps not in any Flow/Page}

**Action Coverage**

| Metric | Value |
|---|---|
| Human Actions (functional) | {N} |
| Referenced by Components | {N} |
| Dangling actionId refs | {N} |
| Unmapped Actions | {N} |

{Table of unmapped actions — functional actions not on any Component}

**Step-Action Consistency**

{Table of cross-level mismatches: Component maps to an actionId
whose parent step is not in the Flow reachable from that Component's Page}

| Component | Action | Expected Step | Issue |
|-----------|--------|---------------|-------|
| LoginForm | Submit credentials | Navigate to login | Step not in any Flow containing this component's Page |
```

---

## Step 6 — Recommend Actions

Based on the findings, provide a prioritized action list:

1. **P0 fixes** — specific nodes to populate, link, or correct
2. **P1 fixes** — specific duplicates to merge, orphans to link,
   supportingComponents to fill, enums to uppercase
3. **P2 improvements** — template naming corrections

---

## Step 7 — Optionally Fix Issues

Ask the user:
> "Would you like me to fix any of these issues?"

If yes, write the fixes through **sync-nodes** with the shared script — not the MCP design write tools
(`Update_Design_Node`, `Delete_Design_Node`, `Bulk_Update_Design_Nodes`). Collect one confirmed batch of fixes as
ready ops in `.breeze/validate-design/fixes-<n>.json` and send it in one transaction:

```json
{"nodes": [
  {"op": "update", "label": "Page", "ref": "<page id>", "set": {"pageType": "FORM", "description": "…"}},
  {"op": "delete", "label": "Flow", "ref": "<empty flow id>"},
  {"op": "create", "label": "Page", "ref": "p1", "ifExists": "reuse",
   "set": {"name": "<exact existing page name>", "platform": "<its platform>"},
   "links": [{"label": "Flow", "refs": ["<flow id>"]}, {"label": "Step", "refs": ["<step id>"]}]},
  {"op": "move", "label": "Component", "ref": "<component id>",
   "links": [{"label": "Page", "refs": ["<surviving page id>"]}], "unlink": [{"label": "Page", "refs": ["<duplicate page id>"]}]}
]}
```

```bash
RESULT=$(python3 <pluginRoot>/skills/shared/sync/sync_nodes.py ops .breeze/validate-design/fixes-<n>.json \
           --project <projectUuid> --api-base <apiBase>)
EXIT=$?
```

- `update` — changes the given keys of an existing node (its id as `ref`). It does **not** add or remove links.
- `create` + `ifExists: "reuse"` — **adds links to an existing node**: name the node by its exact name + `platform`
  (Flow / Page / Component) with a link to one of its current parents, plus the new links; it resolves to the
  existing node, the links are merged in, and only its empty fields are filled. Without a match it creates the node.
- `move` — re-parents: `links` to the new parent, `unlink` from the old one (both required).
- `delete` — removes the node (design deletes prune children only when no other parent references them).

The script needs the Breeze API key (env `BREEZE_API_KEY`, else `apiKey` in `.breeze.json`; if neither, ask once and
point at `<uiBaseUrl>/mcp/generate/key`; never echo it). Run it in the foreground (Bash timeout ≥ 300000 ms). It
dry-runs first — a refused op means nothing in the batch is written; `problems[]` names it (`index`, `label`,
message). Exit `0` written · `2` refused (fix the named op once and rerun) · `1` network/server error (rerun the same
command once; an identical batch replays, never writes twice). Report `created` / `reused` / ops per batch.

For each fix type:

**Structural (P0):**
- **Empty hierarchy:** Ask whether to populate children (a `create` under the node, or a `design` payload via
  `sync_nodes.py design`) or remove the empty node (`delete`)
- **Missing scenarioId:** Search functional graph for matching scenario by name, then link it from the Scenario side:
  `create` Scenario with `ifExists: "reuse"`, `set` = its exact `scenario` name and `description`, `links` =
  `[{"label": "Outcome", "refs": ["<its outcome id>"]}, {"label": "UserJourney", "refs": ["<journey id>"]}]`
  (it resolves to the existing scenario; the link sets `scenarioId` and `isDesignGenerated`)
- **Invalid/lowercase enums:** `update` with the correct uppercase value
- **Missing templates:** Generate the TEMPLATE component and `create` it with
  `links: [{"label": "Page", "refs": ["<page id>"]}]`
- **Dangling parent refs:** `update` the node with the dangling ID removed from the array, or ask if the
  referenced parent should be created
- **Broken chains:** Trace the break point and add the missing link with a reuse `create` of the child naming
  its parent

**Linkage (P1):**
- **Orphan nodes:** Ask whether to link to an existing parent (reuse `create` with the parent link) or remove
  (`delete`)
- **Duplicate linkage:** `update` the node with the repeated entries removed from the parent ID array

**Naming (P1):**
- **Duplicates:** Ask whether to merge (keep one, reassign edges) or
  differentiate names (`update` `name`)
- **Near-duplicates:** Present each pair with similarity score. For each,
  ask: merge to canonical name (keep one, delete other, reassign edges),
  or mark as intentionally distinct. For merges, `move` each child of the
  duplicate to the surviving node, then `delete` the duplicate — in the same
  batch, so the merge lands whole or not at all
- **Pages that should be components (`overlay_pages`):** for more than a handful, use `/breeze:repair-overlay-pages`
  (plans every case, resolves parents from the code, one transaction per page, verifies). For a few by hand: never
  automatic — confirm each Page with the user (show its
  signals; read its cited file when the confidence is medium or low). For a confirmed one, in one batch: `create`
  (or reuse) an ORGANISM with the overlay's name — the component registry's name for its file when there is one —
  on the parent page (`suggestedParent`, or the page whose code opens it); link the Page's steps to the parent page
  (reuse `create` of the parent naming the steps) and its components' actions to the new ORGANISM; `move` the
  Page's components under the ORGANISM's page; then `delete` the Page. A Page the user says is a real route stays,
  and is added to the page registry as a route so it is exempt next time

**Component rules (P1):**
- **Missing descriptions:** Generate meaningful descriptions based on
  node name, type, parent context, and linked functional nodes. For
  Components, derive from the action name and component type. For Pages,
  derive from child components and pageType. For Flows, derive from
  the page sequence and modality. For UserJourneys, derive from the
  linked scenario. Batch them as `update` ops (`set: {"description": …}`)
- **supportingComponents violations:** Read component source to fill
  missing references, then `update`
- **actionIds on Pages:** Link the actions to the correct Component nodes
  (reuse `create` of the component with its page link + `{"label": "Action", "refs": [...]}`),
  and clear them from the Page with `update` (`set: {"actionIds": []}`)

**Functional linkage (P1, with --functional):**
- **Dangling stepIds/actionIds:** `update` the node with invalid IDs removed from the array, or search the
  functional graph for the correct ID and link it (reuse `create` with a `Step` / `Action` link)
- **Unmapped steps:** Add the step to the appropriate Flow/Page — reuse `create` naming the node, one of its
  parents, and `{"label": "Step", "refs": ["<step id>"]}`
- **Unmapped actions:** Add the action to the appropriate Component — reuse `create` naming the component, its
  page, and `{"label": "Action", "refs": ["<action id>"]}`
- **Step-action consistency:** `move` the Component to the correct Page,
  or add the missing step to the Flow (reuse `create` with the `Step` link)

Always confirm each batch of changes with the user before executing.

---

## Design Ontology Rules Reference

The design graph follows this hierarchy:

```
UserJourney (1:1 with functional Scenario, scenarioId required)
  └── Flow (modality required, stepIds[] link to functional Steps)
      └── Page (pageType UPPERCASE, stepIds[] link to functional Steps)
          └── Component (type UPPERCASE, actionIds[] link to functional Actions)
```

**Key rules enforced by this validation:**

**Structural integrity:**
- Every UserJourney must have a `scenarioId`
- Every node must have valid parent references (no dangling IDs)
- Full chain UserJourney → Flow → Page → Component must be unbroken
- No duplicate IDs in parent/link arrays

**UJ identity:**
- A UserJourney is unique by `(projectUuid, scenarioId)`, not by name, and
  sits — with its Flows, Pages and Components — on its Scenario's Outcome's
  platform. UJ names may repeat — two personas may each own a scenario of
  the same name, and each gets its own UJ. No persona qualifier is needed.
- More than one UJ for a `scenarioId`, or nodes on the wrong platform, is
  legacy data — a system admin fixes it with
  `POST /design-ontology-graph/{uuid}/user-journeys/repair-scenario-links`
  (merges duplicates, realigns platforms, recomputes flags).
- Scenario coverage matches human scenarios to UJs by `scenarioId`.
  Uncovered scenarios have no design yet — re-run
  `/breeze:generate-design-from-ui continue`. Scenarios unlinked by the
  backend's UJ-key migration have `isDesignGenerated=false`, so the
  generator picks them up again.

**Hierarchy:**
- Every UserJourney must have at least one Flow
- Every Flow must have at least one Page
- Every Page must have at least one Component
- Every Page must have exactly one TEMPLATE component

**Component rules:**
- TEMPLATEs can only reference ORGANISMs in `supportingComponents`
- `supportingComponents` minimum: TEMPLATE >= 2, ORGANISM >= 2, MOLECULE >= 2, ATOM = 0
- Pages must NOT have `actionIds` — actions map to Components only
- Page `routes` is optional (not checked as missing): the page's URL path pattern(s) as in the router, each
  absolute (starts with `/`), dynamic segments as written (`/orders/:id`)

**Enum values (UPPERCASE only):**
- `modality`: WEB, MOBILE, TABLET, DESKTOP, VOICE, API, KIOSK, WATCH, TV
- `pageType`: LIST, DETAIL, FORM, DASHBOARD
- `type`: ATOM, MOLECULE, ORGANISM, TEMPLATE
- `layoutType`: GRID, FLEX, SIDEBAR, FULL

**Functional ↔ Design linkage:**
- Every `scenarioId` on a UserJourney must exist in the functional graph
- Every `stepId` on a Flow/Page must exist in the functional graph
- Every `actionId` on a Component must exist in the functional graph
- An action's parent step should be in a Flow reachable from the Component's Page
