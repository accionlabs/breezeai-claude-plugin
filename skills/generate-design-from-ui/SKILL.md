---
name: generate-design-from-ui
description: >
  Generate design graph (UserJourney, Flow, Page, Component) from
  functional graph scenarios, enriched by reading the actual frontend UI
  codebase. Scenario->UserJourney, Step->Flow/Page, Action->Component.
  Use when: "design from UI", "ui to design graph", "generate design
  from frontend", "map ui to user journeys".
argument-hint: "[repo-path]"
---

## What this skill does

Generates **design graph nodes** from functional graph scenarios,
using the **actual UI codebase** as the primary source for component
discovery, hierarchy, props, and states.

```
Design Ontology
+-- User Journey  (1:1 with functional Scenario)
|   +-- Flow      (a distinct path/way to complete the journey -- detected from UI)
|       +-- Page   (screens needed to complete the flow -- one or many)
|           +-- Component (UI elements: atoms, molecules, organisms, templates)
```

This skill uses a **sub-agent architecture** with **one agent per
outcome**. The parent orchestrates: project setup, outcome discovery,
checkpoint management, and reconciliation. Each sub-agent
(`breeze:design-from-ui-structuring-agent`) handles one outcome end-to-end:
grep discovery, UI code reading, component classification, payload building,
and MCP upserting for ALL scenarios in that outcome.

**Why outcome-per-agent?** Scenarios within an outcome almost always
share the same target pages. The agent reads page files once and
processes all scenarios against that shared context — far more efficient
than one-agent-per-scenario. Up to 5 outcomes run as parallel
sub-agents. If a sub-agent hits its context budget, remaining
scenarios are retried in the next batch.

## How to Create the Design Ontology — Full Workflow

The design ontology (UserJourney → Flow → Page → Component) sits on top
of the functional graph. This skill requires a **frontend UI repo** — it
reads actual code for accurate component discovery.

| Step | Skill | What it does | Prerequisites |
|------|-------|-------------|---------------|
| 1 | `/breeze:setup-project` | Link Breeze project, create `.breeze.json` | None |
| 2 | `/breeze:generate-functional-from-ui` | Build functional graph (Persona → Outcome → Scenario → Step → Action) from the UI codebase | Step 1 |
| 3 | **`/breeze:generate-design-from-ui`** ← this skill | Builds (or refreshes) the component registry and then the page registry itself (Phase 0d), then generates the design graph from functional graph + UI code with both, so parallel sub-agents use the same names | Step 2 |
| 4 | `/breeze:analyze-design-deviations` *(optional)* | Compare generated design graph components against Figma design system — find drift, missing components, type mismatches | Step 3 + Figma export |

> **The registries are compulsory and part of this run.** Sub-agents run in parallel and the backend reuses Pages
> and Components by name + platform, so names must come from one list: the component registry
> (`/breeze:generate-component-registry`) and the page registry (`/breeze:generate-page-registry`). This skill runs
> both in Phase 0d — building them when missing, refreshing them in merge mode when the UI changed — and never
> designs without them. The two registry skills can still be run on their own (to review the lists first).

## Resources

**Reference documents are read by the sub-agent, not the parent.**

| Reference | Used by | What it covers |
|---|---|---|
| **[references/flow-discovery-patterns.md](references/flow-discovery-patterns.md)** | Sub-agent | Grep patterns, Type A/B classification |
| **[references/atomic-design-rules.md](references/atomic-design-rules.md)** | Sub-agent | Component classification (incl. Angular) |
| **[references/component-rules.md](references/component-rules.md)** | Sub-agent | Naming, composition, reuse |
| **[references/design-ontology.md](references/design-ontology.md)** | Sub-agent | Entity fields, linkage |
| **[references/reusability.md](references/reusability.md)** | Sub-agent | Registry dedup, multi-parent linking |
| **[references/mcp-tools.md](references/mcp-tools.md)** | Sub-agent | MCP parameter naming |
| **[references/pitfalls.md](references/pitfalls.md)** | Sub-agent | Common mistakes checklist |
| **[references/blocking-gates.md](references/blocking-gates.md)** | Sub-agent | Validation gates |
| **[references/design-structuring-agent.prompt.md](references/design-structuring-agent.prompt.md)** | Parent | Per-call input template |

## Inputs

- **UI repo path** -- if provided as argument (`$ARGUMENTS`), use it
  directly; otherwise resolved in Phase -1
- **`.breeze.json`** -- for `apiBase`, `projectUuid`
- **Functional graph** -- scenarios, steps, actions (fetched per outcome)

## Outputs

- **Design graph** written through sync-nodes by the sub-agents (`skills/shared/sync/sync_nodes.py design`, reuse by name + platform)
- **`design-progress.json`** -- checkpoint for multi-session resume
- **One outcome file per sub-agent** in `{OUTPUT_BASE}/` for audit:
  `design_{outcome_slug}.json` (page 1) or
  `design_{outcome_slug}_p{N}.json` (page 2+).
  Each file contains scenario payloads for that page with full functional linkage:
  `scenarioId` on UserJourneys, `stepIds` on flows/pages, `actionIds`
  on components

---

# PHASES

---

## Guard

1. Read `.breeze.json` from the plugin working directory
2. If missing or incomplete, tell the user to run `/breeze:setup-project`
3. Extract `projectUuid`
4. Extract `apiKey` — **required** for sub-agent steps/actions fetching.
   If missing, tell the user to generate one at
   `<uiBaseUrl>/mcp/generate/key` and add it to `.breeze.json`
5. Resolve `apiBase` from `.breeze.json` (override) or `breeze.config.json` (default)
6. Read `designGraph.platform` from `.breeze.json`:

```json
{
  "designGraph": {
    "platform": {
      "id": "source-web",
      "suffix": " [Source Web]",
      "personas": ["End User", "Admin"]
    }
  }
}
```

| Field | Required | Description |
|-------|----------|-------------|
| `id` | Yes (multi-platform) | Unique slug for this platform. Used to scope registry files, output dirs, and checkpoint. |
| `suffix` | Yes (multi-platform) | Appended to every design node name before upserting. Supplementary visual indicator — the backend deduplicates Flows, Pages and Components by `projectUuid + name + platform`, so the `platform` field is the primary isolation mechanism. |
| `personas` | Yes (multi-platform) | Persona names that belong to THIS platform. Only outcomes from these personas are processed. Outcomes from other personas are excluded — they belong to another platform's design graph. |

- If `designGraph.platform` exists → set `PLATFORM_ID`, `APP_SUFFIX`,
  and `PLATFORM_PERSONAS`.
- If absent → set `PLATFORM_ID = ""`, `APP_SUFFIX = ""`,
  `PLATFORM_PERSONAS = null` (no filtering — single-platform project).
- Resolve the **target Outcome platform** the same way the functional
  skills wrote it: `PLATFORM_KEY = platformKey(functionalGraph.platform ??
  designGraph.platform.id)` when either is set, else `null`. If both are
  set and differ after `platformKey`, warn once:
  `functionalGraph.platform ("<a>") and designGraph.platform.id ("<b>")
  differ — designing outcomes on "<a>"; PLATFORM_ID "<b>" still names the
  registries and output dir.`
  `platformKey(x)` is the backend's canonical form: trim, lowercase,
  blank/missing → `"default"`. Compare platforms ONLY through
  `platformKey` — `"Web"`, `" web"` and `"web"` are one platform.

> **⛔ Design nodes go on the Outcome's platform (BREEZEAI-1537).** A
> UserJourney is unique per `projectUuid + scenarioId` and the backend
> places it — and its Flows, Pages and Components — on its Scenario's
> **Outcome's** platform, whatever the payload says. `PLATFORM_ID` is the
> config slug for registries, output dirs and the checkpoint; the
> `platform` written on nodes is the Outcome's (`OUTCOME_PLATFORM`, Step
> 3a). Outcomes on another platform than `PLATFORM_KEY` are skipped, never
> designed under this config.

> **Why platform isolation matters:** A single Breeze project may host
> design graphs for multiple applications (e.g., customer portal + admin
> dashboard, or web + mobile). Without isolation, context leaks between
> platforms through six vectors:
>
> | Leak vector | What goes wrong |
> |---|---|
> | **Backend name dedup** | Without `platform` field, "Login Page" from Web merges with "Login Page" from Mobile into one node |
> | **Shared registries** | Sub-agent reuses Platform A's component when building Platform B |
> | **Shared persona outcomes** | Sub-agent processes outcomes from both platforms in one run |
> | **MCP queries** | `Get_Design_Nodes_By_Label` returns nodes from both platforms; sub-agent links to wrong one |
> | **Reconciliation** | Merges same-name nodes across platforms (destroys both) |
> | **Checkpoint** | Progress file mixes scenarios from both platforms |
>
> The `platform` config prevents ALL of these by:
> 1. **Name suffixing** — `APP_SUFFIX` makes names unique across platforms
> 2. **Persona + outcome scoping** — only outcomes from `PLATFORM_PERSONAS`
>    whose Outcome platform is `PLATFORM_KEY` are queued
> 3. **Registry scoping** — each platform gets its own registry files
> 4. **Output scoping** — each platform gets its own output dir and checkpoint
> 5. **MCP query filtering** — sub-agents filter results by suffix before reusing
> 6. **Reconciliation scoping** — only merges nodes on this run's platform
>    (grouped by `platform`, and by suffix when one is set)

> **Parameter naming hint:** All Breeze MCP tools require the project ID
> parameter to be named **`uuid`** (NOT `projectId`, `projectid`, or
> `projectUuid`). Pass `.breeze.json`'s `projectUuid` value as `uuid`.

---

## Phase -1 -- Resolve the target UI repo

1. Check if user passed a path via `$ARGUMENTS` -- validate it exists
   and looks like a frontend repo
2. Check `.breeze.json` field `targetRepos.frontend`
3. Check if cwd looks like a frontend repo
4. Ask the user -- single prompt: "Which UI repo do you want me to
   read? Provide an absolute path."
5. Persist the chosen path to `.breeze.json`:
   ```json
   { "targetRepos": { "frontend": "/abs/path/to/ui-repo" } }
   ```
6. If path has no frontend router file, stop and inform user
7. Set `OUTPUT_BASE`:
   - If `PLATFORM_ID` is non-empty: `{uiRepo}/design_output/{PLATFORM_ID}`
   - Otherwise: `{uiRepo}/design_output`
8. Ensure `design_output/` is in the target repo's `.gitignore`

> **Frontend repo detection:** A valid frontend repo has `package.json`
> AND at least one of: `src/router/`, `src/routes/`, `app/routes`,
> `pages/`, `src/pages/`, `app/`, or React/Vue/Angular Router imports.

---

## Phase 0 -- Configuration

### 0a. Detect Framework

Look for framework signals in the UI repo:

- React Router: `<Route`, `createBrowserRouter`, `useRoutes`
- Vue 2/3: `src/router/index.{js,ts}`
- Next.js: `pages/` or `app/` directory
- Angular: `*-routing.module.ts` or `app.routes.ts`
- Nuxt: `pages/` with `.vue` files
- SvelteKit: `src/routes/`

Record the detected framework for sub-agent injection.

### 0b. Processing Mode

Ask user which processing mode to use:

| Mode      | Description                                                |
| --------- | ---------------------------------------------------------- |
| `auto`    | Sub-agents execute full pipeline; up to 5 outcomes in parallel |
| `outcome` | Auto within each outcome, pause between outcomes for review |
| `dry-run` | Sub-agents write payloads to disk only; no MCP mutations   |

Default: `auto` if user doesn't specify.

In `auto` mode:

- **CRITICAL -- DO NOT STOP OR PAUSE DURING AUTO MODE.** Process ALL
  outcomes without stopping to ask "should I continue?". The user has
  given blanket consent. The ONLY acceptable reason to stop is an
  unrecoverable error that prevents ALL further processing.

In `outcome` mode:

- Within each outcome: sub-agent runs all scenarios automatically
- Between outcomes: STOP and show outcome summary, wait for user input

### 0c. Detect & Confirm Modalities

**Auto-detect the primary modality from the repo:**

| Repo Signal                                                        | Detected Modality         |
| ------------------------------------------------------------------ | ------------------------- |
| React Router, Next.js, Nuxt, Vue Router, Angular Router, SvelteKit | `WEB`                     |
| React Native, `react-native` in package.json, `expo`               | `MOBILE`                  |
| Electron, `electron` in package.json, Tauri                        | `DESKTOP`                 |
| Ionic, Capacitor                                                   | `MOBILE` + `WEB` (hybrid) |

1. Detect the primary modality
2. Present and ask if user wants additional modalities
3. Store confirmed modalities list

### 0d. Build or refresh the registries (compulsory, part of this run)

The component registry and the page registry are **not optional and not a separate step the user must remember**:
this skill builds them before any sub-agent starts. Sub-agents run in parallel and the backend reuses Pages and
Components by name + platform, so every name must come from these two lists. There is no flag to skip them.

Resolve both paths (see "Registry Paths" — platform-scoped when `PLATFORM_ID` is set), then, **in this order**
(the page registry copies overlay names from the component registry):

1. **Component registry** — run `/breeze:generate-component-registry {uiRepo}` (Skill tool, same `--app` and
   platform) when:
   - the file is missing or empty → build it;
   - it exists but UI files changed after it was written (`git -C {uiRepo} log -1 --format=%ct -- <router and
     page dirs>` newer than the file's mtime) or it has no `kind` / `openedFrom` on any overlay-looking component
     (written before 3.24.0) → refresh it in **merge** mode (keeps the node ids written back by earlier runs);
   - otherwise → reuse it as is.
2. **Page registry** — run `/breeze:generate-page-registry {uiRepo}` the same way. Scoped runs (one outcome, chosen
   scenarios) pass `--outcome` / `--scenarios` so only those screens are scanned, merged into the existing file.
   Also refresh (merge) when the file still holds overlay entries (`"kind"` other than `"route"`): the merge moves
   them into their pages' `overlays`.
3. **Verify** both files exist, parse, and are non-empty (components: at least one entry under any type; pages: at
   least one `"kind": "route"` entry). If either still fails → STOP with the registry skill's error. Never continue
   with `"none"`.

These runs make no graph writes, and in `auto` mode they run without questions (merge is the default). Log one line:
```
Registries: components {N} ({built|refreshed|reused}) · pages {N} routes, {M} overlays ({built|refreshed|reused})
```

---

## Step 1: Check for Existing Checkpoint (Resume Support)

Look for `{OUTPUT_BASE}/design-progress.json`.

> **⛔ Stale file cleanup (fresh run only):** If the user chooses NOT
> to resume (or no checkpoint exists), archive or delete ALL existing
> `design_*.json` files in `OUTPUT_BASE` before starting. Leaving old
> files alongside new ones is the primary cause of duplicate-scenarioId
> pollution — old payload files contain UJs whose scenarioIds are then
> re-generated in the new run, producing two files claiming the same IDs.
>
> Steps:
> 1. Glob `{OUTPUT_BASE}/design_*.json` — list all existing payload files
> 2. If any exist → tell the user: "Found {N} existing payload files from
>    a previous run. Delete them before starting fresh? (y/n)"
> 3. If yes → delete them, then proceed
> 4. If no → warn: "Keeping old files. Cross-file scenarioId collisions
>    are likely. Run /breeze:validate-design-graph after completion."
>
> In `auto` mode: delete automatically and log `"Cleared {N} stale
> payload files from previous run"`. Never silently skip this.

- **If it exists and has remaining outcomes** -> show detailed status
  and offer to resume:

  ```
  Found existing checkpoint:

  Outcomes:
    Completed: {N} outcomes
    Remaining: {N} outcomes
    Failed:    {N} outcomes

  Scenarios:
    Completed: {N}/{total} scenarios
    Failed:    {N} scenarios
    Pending:   {N} scenarios

  Last completed: [{persona}] {outcomeName}
  Next pending:   [{persona}] {outcomeName} ({N} scenarios)

  Resume from where you left off? (y/n)
  ```

  Yes -> For remaining outcomes, re-fetch steps/actions for their
  scenarios (they may have changed since last session), then skip
  to Step 3. For failed outcomes, ask: "Retry failed outcomes too? (y/n)"

  No -> proceed fresh (rebuild checkpoint).

- **Doesn't exist** -> proceed to Step 2.

> **Partial outcome resume:** If an outcome was `PARTIAL` (some scenarios
> succeeded, some failed), the checkpoint has per-scenario status. On
> resume, only re-process the failed scenarios within that outcome —
> pass only the failed scenarios in `SCENARIOS` to the sub-agent.

---

## Step 2: Persona Discovery & Blocklist

### 2a. Fetch persona list and build blocklist

> **HARD STOP: Build this BEFORE any processing.**
>
> Fetch the **persona list** and, in 2a-bis, only the **outcome lists**
> (ids, names, platforms) — no scenarios, steps or actions. Scenario work
> still happens one persona at a time in Step 3.

1. Call `Get_all_personas(uuid: "<projectUuid>")`
2. Classify each persona into one of three buckets:
   - **Blocked (non-human):** `System`, `External System` (always blocked)
   - **Blocked (cross-platform):** If `PLATFORM_PERSONAS` is set, block
     every human persona whose name is NOT in `PLATFORM_PERSONAS`
   - **Allowed:** human personas that pass both filters
3. Build `allowedPersonas` list (ordered) and `blockedPersonaIds` set
4. If zero **allowed** personas → STOP, tell user to check
   `designGraph.platform.personas` in `.breeze.json` or run
   `/breeze:generate-functional-from-ui` first
5. Log:
   ```
   Persona discovery:
     Total: {N} personas
     Allowed: {names} ({N})
     Blocked (non-human): {names} ({N})
     Blocked (cross-platform): {names} ({N})
   ```

### 2a-bis. Platform pre-scan (before anything is written)

For every allowed persona, call `Get_all_outcomes_for_a_persona_id` and
page until `total` (outcome ids, names and `platform` only). Compute
`platformKey(outcome.platform)` for each and decide the run's platform
**now**, so the run never stops halfway:

- `PLATFORM_KEY` set and **no** outcome on it:
  - **Legacy config** — `PLATFORM_KEY` came from `designGraph.platform.id`
    only (`functionalGraph.platform` unset) and every allowed outcome is on
    **one** platform `P` (typical: id `source-web`, Outcomes on `default`
    from an older functional run). Ask once:
    ```
    designGraph.platform.id is "<PLATFORM_ID>", but this project's Outcomes
    are all on "<P>". Design them on "<P>" and save functionalGraph.platform
    = "<P>" in .breeze.json? (y/n)
    ```
    In auto mode, take yes and log the line. Yes → set `PLATFORM_KEY = P`
    and write `functionalGraph.platform: "<P>"` into `.breeze.json` (keep
    every other key; `PLATFORM_ID` still names the registries, output dir
    and checkpoint). No → STOP (message below).
  - Otherwise → STOP (message below).
- `PLATFORM_KEY` null and outcomes on **more than one** platform → STOP
  (message below).
- `PLATFORM_KEY` null and one platform → set `PLATFORM_KEY` to it.

Cache the lists; Step 3a reuses them instead of fetching again. Stop
message (fill in the platforms found and their outcome counts):
```
No single design platform for this run.
  Configured: {PLATFORM_KEY or "none"}
  Outcome platforms found: {platform: count, ...}
Fix (preferred): give these Outcomes the platform this app's design uses —
  edit the Outcome's platform in Breeze (or re-run generate-functional with
  functionalGraph.platform set); the backend moves existing journeys with it.
Or: set functionalGraph.platform in .breeze.json to one of the platforms
  above (one run per platform). Changing designGraph.platform.id renames the
  output dir, checkpoint and registry files (existingcomponents.<id>.json) —
  regenerate the registry after it.
```

### 2b. Show processing plan to user

```
Processing Plan:
Platform: {PLATFORM_ID or "single-platform (no isolation)"}
Mode: {mode}

Personas to process (in order):
  1. End User
  2. Admin
  3. Customer Support
  ...

Each persona's outcomes will be fetched and processed in batches
of up to 5 parallel sub-agents before moving to the next persona.
```

### 2c. Write Checkpoint

Write `{OUTPUT_BASE}/design-progress.json`:

```json
{
  "project": "<repo name>",
  "projectUuid": "<uuid>",
  "platformId": "<platform slug or empty>",
  "platformKey": "<the Outcome platform settled in 2a-bis, e.g. web>",
  "appSuffix": "<suffix or empty>",
  "platformPersonas": ["End User", "Admin"],
  "framework": "<framework>",
  "uiRepo": "<path>",
  "modalities": ["WEB"],
  "processingMode": "<auto|outcome|dry-run>",
  "allowedPersonas": [
    { "id": "persona-uuid-1", "name": "End User", "status": "pending" },
    { "id": "persona-uuid-2", "name": "Admin", "status": "pending" }
  ],
  "currentPersonaIndex": 0,
  "personas": {}
}
```

> The `personas` object is populated progressively — one persona at a
> time in Step 3. This avoids fetching 3,000+ scenarios upfront.

---

## Step 3: Per-Persona Processing Loop

> **This is the main loop.** Process one persona at a time. For each
> persona: fetch outcomes → batch into groups of up to 5 → spawn
> parallel sub-agents → wait → update checkpoint → next batch →
> when all outcomes done → next persona.

### 3a. Fetch outcome list for current persona

> **The parent fetches ONLY the outcome list — no scenarios, no
> steps/actions.** Sub-agents handle all scenario-level fetching via
> `fetch_steps_actions.py` (REST API + api-key). This keeps the parent
> context minimal.

For the current persona in `allowedPersonas`:

1. Take this persona's outcomes from the 2a-bis pre-scan (or, on resume,
   call `Get_all_outcomes_for_a_persona_id(uuid, personaId)` and **page
   until `total`** — Pagination Rule in `references/mcp-tools.md`; the tool
   defaults to 10 per page and one call silently drops the rest). If a page
   fails, retry it; never queue a partial outcome list.
2. For each outcome take `platform = platformKey(outcome.platform)` (a
   missing or blank platform is `"default"`). This is the outcome's
   `OUTCOME_PLATFORM`: the value of `{{platform}}` for its sub-agent.
3. **Platform filter (⛔ hard rule):**
   - `PLATFORM_KEY` set → queue only outcomes whose `platform ==
     PLATFORM_KEY`. List the others as **Blocked (other platform)**, like
     blocked personas, with their platform. If this persona has outcomes but
     none match, log it and move to the next persona.
   - (`PLATFORM_KEY` is always set here: 2a-bis resolved it or stopped.)
     Never let two platforms share registries, an output dir or
     reconciliation.
4. Build the persona's outcome queue (no scenario data needed), keeping
   each outcome's platform:

```json
{
  "personaId": "...",
  "personaName": "End User",
  "outcomes": [
    { "outcomeId": "...", "outcomeName": "Authentication", "platform": "web" },
    { "outcomeId": "...", "outcomeName": "Search", "platform": "web" }
  ],
  "blockedOtherPlatform": [
    { "outcomeId": "...", "outcomeName": "Mobile Login", "platform": "mobile" }
  ]
}
```

5. Update checkpoint with this persona's outcomes (all `pending`)
6. Log:
   ```
   Persona: End User
     Outcomes: {N} (blocked, other platform: {M})
     Processing in batches of 5...
   ```

### 3b. Batch and spawn sub-agents

Take up to 5 outcomes from the persona's `remaining` list and spawn
one sub-agent per outcome in parallel. Each sub-agent starts at
`--page 1`.

```
Batch 1/3: [Authentication, Search, Cart, Checkout, Profile]
  Spawning 5 sub-agents (page 1 each)...
```

For each outcome, render the sub-agent prompt with `{{page}}` = 1
and spawn.

### 3c. Collect results and handle pagination

After all agents in the batch complete, parse each summary line:

| Summary prefix | Action |
|---|---|
| `OK` | Outcome done — move to `completed` |
| `PARTIAL` | Some scenarios failed — move to `completed` (failures tracked) |
| `BUDGET` | Hit context limit — keep in `remaining` for retry |
| `FAIL` | Outcome-level failure — move to `failed` |
| `HAS_MORE` | **More pages exist.** Re-queue this outcome with `page + 1` |

**The `HAS_MORE` flow:**

When a sub-agent's script returns `pagination.hasMore = true`, the
sub-agent processes its page of scenarios (up to 50), writes the
outcome file, and returns a summary line prefixed with `HAS_MORE`:

```
HAS_MORE · outcome: "Authentication" · page: 1 · processed: 48 · nextPage: 2 · ...
```

The parent:
1. Reads the outcome file and updates the checkpoint
2. Re-queues the outcome with `page = nextPage`
3. On the next batch, spawns a new sub-agent with `{{page}}` = 2
4. Repeat until the sub-agent returns `OK`/`PARTIAL` (no more pages)

> **Each page's outcome file is named differently:**
> Page 1: `design_{outcome_slug}.json`
> Page 2+: `design_{outcome_slug}_p{N}.json`
> The parent merges all page files for the final checkpoint.

### 3d. Next batch or next persona

- **Outcomes remaining (including `HAS_MORE` re-queued)?** → go to 3b
- **All outcomes done for this persona?** → mark persona `completed`,
  advance `currentPersonaIndex`
- **More personas remaining?** → go to 3a
- **All personas done?** → proceed to Step 4 (reconciliation)

```
Persona complete: End User
  Outcomes: 12/12 completed
  Scenarios: 44/45 succeeded, 1 failed
  
Next persona: Admin (2/5)
  Fetching outcomes...
```

### 3e. Resume from checkpoint

If `design-progress.json` exists with in-progress data:

1. Take `PLATFORM_KEY` from the checkpoint's `platformKey` (a checkpoint
   without it → run the 2a-bis pre-scan first). If `.breeze.json` now
   resolves to a different platform (Step 1, e.g. `functionalGraph.platform`
   was set after the stop message), ask: `Checkpoint designs "<a>", config
   now says "<b>". Resume on "<a>" (r) or start fresh on "<b>" (f)?` — in
   auto mode, start fresh. Find `currentPersonaIndex` — resume from that
   persona
2. For the current persona, check `remaining` outcomes. An outcome entry
   without `platform` (checkpoint written by an older plugin) → re-fetch
   that persona's outcomes (Step 3a), fill in `platform`, and re-apply
   the platform filter before dispatching it.
3. For partially processed outcomes (status = `PARTIAL` or `BUDGET`),
   the sub-agent's outcome file tracks which scenarios are pending —
   on resume the new sub-agent fetches all scenarios but only processes
   the ones not already completed
4. Skip fully completed personas
5. Log:
   ```
   Resuming from checkpoint:
     Personas completed: {N}/{total}
     Current persona: {name}
     Remaining outcomes: {N}
   ```

> **Scenario status values:** `pending` → `completed` | `failed`
>
> The sub-agent writes one outcome file (`design_{outcome_slug}.json`)
> with all scenarios keyed by UUID, each with a `status` field. For
> The parent
> reads these to update scenario-level status in the checkpoint.

---

## Step 3 Reference: Registry Paths, Sub-Agent Template, Response Handling

### Registry Paths (resolve once at start)

All registries are **platform-scoped** when `PLATFORM_ID` is set:

| Registry | Single-platform path | Multi-platform path |
|---|---|---|
| Components | `existingcomponents.json` | `existingcomponents.{PLATFORM_ID}.json` |
| Flows | `existingflows.json` | `existingflows.{PLATFORM_ID}.json` |
| Pages | `existingpages.json` | `existingpages.{PLATFORM_ID}.json` |

> **UJ duplicate detection:** No separate registry file. Sub-agents
> scan `OUTPUT_DIR/design_*.json` payload files for `ujName` values.

**Component registry** (built or refreshed by this skill in Phase 0d):
- Set `componentRegistryPath` to its absolute path. Components must come from the registry (Critical Rule 16).

**Page registry** (`existingpages.json` / scoped variant, built or refreshed by this skill in Phase 0d):
- Set `pageRegistryPath` to its absolute path. Parallel sub-agents otherwise name the same screen differently
  ("Projects Page" / "Project List"), and the backend, which reuses pages by name + platform, creates one Page per
  name — duplicates the reconciliation pass cannot always see. There is no way to skip it, scoped runs included
  (they build a scoped registry instead).
- Sub-agents copy registry names and types exactly and report screens missing from it as `newPages` and overlays
  missing from it as `newOverlays`; after each batch the parent adds those to the registry (a page: name, type,
  `routes`, `sourceFile`, citations; an overlay: into its page's `overlays`) before the next batch. A `newPages` entry that is
  an overlay (named "… Dialog" / "… Modal" / "… Drawer", or citing an overlay file) goes into its page's `overlays`,
  never in as a page.
- Entries with `"id": null` are registered but not yet in the graph:
  include them by name in the bulk payload (create), then write the real
  ID back in blocking gate 5.

**Registry platform check (once, before Step 3):** registries made before
BREEZEAI-1537 put their placeholder nodes on `PLATFORM_ID` (e.g.
`source-web`), not the Outcome platform. Reusing them would re-create every
component and page on `PLATFORM_KEY` (the backend dedups by name +
platform) and leave the old ones behind. Take up to 5 entries with a
non-null `id` from the component registry (and from the page registry when
set), call `Get_Design_Nodes_By_Label(uuid, label: "Component" | "Page",
filters: {"id": {"$in": [...]}})`, and compare `platformKey(node.platform)`
with `PLATFORM_KEY`. Any mismatch → rebuild both registries now (Phase 0d steps 1–3, **overwrite** mode, not
merge — the old ids point at nodes on the wrong platform), log it, and run the check again; still mismatched → STOP:
```
The component/page registry was built on platform "<found>", but this run
designs on "<PLATFORM_KEY>", and rebuilding the registries did not fix it.
Check designGraph.platform in .breeze.json, then run this skill again.
```
No returned node (ids not in the graph yet) → nothing to check.

> **⛔ Both registries are REQUIRED.** The sub-agent selects
> components and pages from them — it does not classify from scratch.
> Phase 0d builds them; never spawn a sub-agent with either path `"none"`.

### Sub-Agent Prompt Template

Read `references/design-structuring-agent.prompt.md` and substitute:

| Placeholder | Value |
|---|---|
| `{{outcome_id}}` | outcome UUID |
| `{{outcome_name}}` | outcome name |
| `{{persona_name}}` | persona name |
| `{{persona_id}}` | persona UUID |
| `{{platform}}` | the queued outcome's `platform` (`OUTCOME_PLATFORM`, already canonical, e.g. `"web"`) — written on every node. **Not** `PLATFORM_ID`. |
| `{{page}}` | Page number for scenario pagination (default `1`). When a sub-agent returns `HAS_MORE`, re-queue the outcome with `page + 1`. |
| `{{modalities}}` | comma-separated: `"WEB"` or `"WEB", "MOBILE"` |
| `{{framework}}` | detected framework from Phase 0a |
| `{{repo_root_absolute_path}}` | absolute UI repo path |
| `{{project_uuid}}` | from `.breeze.json` |
| `{{api_base}}` | Breeze API base URL (from `.breeze.json` or `breeze.config.json`) |
| `{{api_key}}` | Breeze API key (from `.breeze.json`) |
| `{{scripts_path}}` | absolute path to `skills/generate-design-from-ui/scripts/` |
| `{{sync_script}}` | absolute path to `<pluginRoot>/skills/shared/sync/sync_nodes.py` — the sub-agent writes each scenario with it |
| `{{output_dir}}` | `{OUTPUT_BASE}/` |
| `{{skill_references_path}}` | absolute path to references directory |
| `{{component_registry_path}}` | absolute path to `existingcomponents.json` (always set — Phase 0d) |
| `{{page_registry_path}}` | absolute path to `existingpages.json` (always set — Phase 0d) |
| `{{mode}}` | `live` or `dry-run` |
| `{{app_suffix}}` | `APP_SUFFIX` (e.g., `" [Source Web]"` or `""`) |
| `{{platform_id}}` | `PLATFORM_ID` (e.g., `"source-web"` or `""`) — registry/output scoping only, never written on nodes |

### Sub-Agent Response Handling

**Parse summary line:**

| Prefix | Action |
|---|---|
| `OK` | Page done, no more pages — outcome complete |
| `HAS_MORE` | Page done, more pages exist — re-queue with `nextPage` |
| `PARTIAL` | Some scenarios failed — check `hasMore` for next page |
| `BUDGET` | Hit context budget — keep in `remaining` for retry |
| `FAIL` | Outcome-level failure |

**Read outcome file:**

Page 1: `{OUTPUT_DIR}/design_{outcome_slug}.json`
Page 2+: `{OUTPUT_DIR}/design_{outcome_slug}_p{N}.json`

Each file contains scenario data keyed by scenario UUID for that page.

```
FOR each scenarioId, entry in file.scenarios:
  IF entry.status == "completed":
    → run hierarchy check (below), then update checkpoint with entry.stats
  IF entry.status == "failed":
    → log entry.error
  IF entry.status == "pending":
    → keep in remaining for re-processing
```

**⛔ Cross-file scenarioId collision check (parent-side guard):**

The parent maintains a `globalScenarioIdRegistry` dict in memory
(persisted in the checkpoint as `seenScenarioIds`):

```
globalScenarioIdRegistry = {}   ← scenarioId → { outcomeName, ujName, file }

FOR each scenarioId, entry in file.scenarios WHERE entry.status == "completed":
  FOR each uj in entry.payload.userJourneys:
    sid = uj.scenarioId
    IF sid IN globalScenarioIdRegistry:
      existing = globalScenarioIdRegistry[sid]
      IF existing.ujName != uj.name OR existing.outcomeName != current outcome:
        Log WARNING: "CROSS-FILE scenarioId COLLISION: '{sid}'"
        Log: "  First seen:  [{existing.outcomeName}] {existing.ujName} in {existing.file}"
        Log: "  Now seen:    [{current outcome}] {uj.name} in {current file}"
        Log: "  This is a functional graph UUID collision — the scenario must be"
        Log: "  re-created in the functional graph with a unique ID."
      ELSE:
        Log WARNING: "DUPLICATE OUTCOME FILE: scenarioId '{sid}' for '{uj.name}'"
        Log: "  First seen:  {existing.file}"
        Log: "  Now seen:    {current file}"
        Log: "  Delete the older/superseded file."
    ELSE:
      globalScenarioIdRegistry[sid] = { outcomeName: ..., ujName: uj.name, file: current file }

After full scan: if ANY collision found → log total count and advise
running /breeze:validate-design-graph for full report.
```

Persist `seenScenarioIds` to `design-progress.json` so cross-session
runs detect collisions introduced in earlier sessions.

**⛔ Hierarchy completeness check (parent-side guard):**

```
FOR each scenarioId, entry in file.scenarios WHERE entry.status == "completed":
  FOR each userJourney in entry.payload.userJourneys:
    IF userJourney.flows is empty → FAIL this scenario
    FOR each flow in userJourney.flows:
      IF flow.pages is empty → FAIL this scenario
      FOR each page in flow.pages:
        IF page.components is empty → FAIL this scenario
```

If any fails → mark as `failed` with `HIERARCHY_INCOMPLETE` error,
downgrade outcome to `PARTIAL`.

**Update checkpoint:**
- `OK` → mark persona's outcome as `completed`
- `PARTIAL` → mark `completed` (failed scenarios stay `failed`)
- `BUDGET` → keep outcome in `remaining` (pending scenarios stay `pending`)
- `FAIL` → mark as `failed`

### Outcome Mode: Pause Between Outcomes

In `outcome` mode only — after each outcome:

```
--- OUTCOME COMPLETE: "{outcomeName}" ---
  Scenarios: {succeeded}/{total}
  Next: [{persona}] {name} ({N} scenarios)
Continue? (continue/stop/skip)
```

### Budget Management

When parent context reaches ~75%, flush checkpoint and stop:
```
Context budget reaching limit. Progress saved.
  Personas completed: {N}/{total}
  Current persona: {name} — {N}/{M} outcomes done
Resume: /breeze:generate-design-from-ui continue from {uiRepo}
```

---

## Step 4: Reconciliation Pass

> **Run AFTER all outcomes complete (or on resume when remaining = 0).**

Since sub-agents run in parallel and independently create design nodes,
check for edge-case duplicates. The backend deduplicates Flows, Pages and
Components by `projectUuid + name + platform` (case-insensitive), so most
cases are handled. UserJourneys are unique by `projectUuid + scenarioId`
(one journey per scenario, on its Outcome's platform) and are never
reconciled here.
This catches near-name mismatches across parallel agents.

> **⛔ Platform scoping (critical):** reconciliation MUST only operate on
> nodes of the platform(s) this run designed. After fetching all nodes via
> `Get_Design_Nodes_By_Label`, **keep only nodes whose
> `platformKey(node.platform)` is one of the queued outcomes' platforms**
> (and, when `APP_SUFFIX` is non-empty, whose name ends with it) before
> grouping, and **always include `platform` in the group key**. Never
> merge a node from one platform with a node from another — that destroys
> both graphs.

### 4a. Flow Reconciliation

1. `Get_Design_Nodes_By_Label(uuid, label: "Flow")` (paginate)
2. **Filter:** keep only nodes on this run's platform(s) (see above)
3. Group by `(platform, name, modality)` — find groups with >1 entry
4. True duplicates → merge (keep one, reassign edges, delete other)
5. Near-duplicates → log for user review

### 4b. Page Reconciliation

Filter to platform, then group by `(platform, name, pageType)`, merge
true duplicates. Then group by **cited file** (`citations[].reference`): two Pages citing the same file are the
same screen under two names (or one name with two types) — keep the one whose name is in the page registry, move
the other's Flow / Component links to it, delete it (sync-nodes `move` + `delete`), and log the pair.
Finally, list Pages that are overlays — named in a registry page's `overlays` (or its `legacyPage`), or reported by
`validate-design-graph` as "looks like an overlay" — under "Pages that should be components" in the summary. Do not
delete or convert them here: they may hold links from earlier runs, and the clean-up is the user's call.

### 4c. Component Reconciliation

Filter to platform, then group by `(platform, name)`, merge true duplicates.

### 4d. Record Results

Update checkpoint:
```json
{
  "reconciliationDone": true,
  "reconciliation": {
    "flowsMerged": 0,
    "pagesMerged": 0,
    "componentsMerged": 0,
    "nearDuplicatesFlagged": 2
  }
}
```

---

## Step 5: Output Summary

**Processing Summary**

| Metric              | Count |
| ------------------- | ----- |
| Total outcomes      | N     |
| Outcomes completed  | N     |
| Outcomes failed     | N     |
| Total scenarios     | N     |
| Scenarios completed | N     |
| Scenarios failed    | N     |

**Per-Outcome Breakdown**

```
  1. [End User] Authentication     5/5 scenarios  OK
  2. [End User] Search             7/8 scenarios  PARTIAL (1 failed)
  3. [Admin] User Management       4/4 scenarios  OK
  ...
```

**Design Graph Generated**

| Modality  | UserJourneys | Flows | Pages | Components |
| --------- | ------------ | ----- | ----- | ---------- |
| WEB       | N            | N     | N     | N          |
| **Total** | N            | N     | N     | N          |

**Reconciliation**

| Metric | Count |
|---|---|
| Flows merged | N |
| Pages merged | N |
| Components merged | N |

**Failed Scenarios** (only if errors)

| Outcome | Scenario | Error |
| ------- | -------- | ----- |
| Search  | Bulk Export | FAIL_UPSERT · http: 422 |

> Failed scenarios remain `isDesignGenerated=false` and will be
> retried on the next run.

**Dry-run Summary** (`dry-run` mode only)

```
Dry-run complete -- no MCP mutations were made.
Payload files in: {OUTPUT_BASE}/
Re-run in auto mode to execute.
```

**Checkpoint**

```
Progress:  {OUTPUT_BASE}/design-progress.json
Payloads:  {OUTPUT_BASE}/design_*.json (one per outcome, scenarios keyed by ID)

Resume: /breeze:generate-design-from-ui continue from {uiRepo}
```

**Next Steps**

- `/breeze:create-page` -- generate UI code from design nodes
- Export to Figma for visual design

---

# REFERENCE

## Architecture: Parent + Sub-Agent (Outcome-per-Agent with Page Splitting)

```
Parent (this skill)              Sub-Agent (per outcome)
+---------------------------+    +-------------------------------+
| Guard, repo resolution    |    | Phase 0: Load registry        |
| Framework detection       |    | Phase 0b: fetch_steps_actions |
| Outcome queue building    |    |   .py (REST API + api-key)    |
| Checkpoint management     |--->| Phase 1: Grep discovery       |
| Spawn sub-agents (≤5)     |    | Phase 2: Read UI code         |
| Parse summary lines       |<---| Phase 3: Per-scenario loop    |
| Reconciliation            |    |   classify → build → upsert   |
| Final summary             |    | Phase 4: Write outcome file   |
+---------------------------+    +-------------------------------+
```

**Why outcome-per-agent?**
- Scenarios in an outcome share pages — read once, process many
- Agent runs its own greps — no cache serialization overhead
- Far fewer agent spawns than one-per-scenario
- Cross-scenario reuse is natural within the outcome
- Fresh context per outcome — no drift across outcomes

**Page-based splitting:** Large outcomes (>50 scenarios) are split
across multiple sub-agents. Each gets `--page N --limit 50`. The script
handles pagination — sub-agent 1 gets scenarios 1-50, sub-agent 2 gets
51-100, etc. Each sub-agent independently fetches its page and processes.

**Context budget handling:** If a sub-agent hits ~75% context within
its page, it returns `BUDGET` with remaining scenarios as `pending`.
The parent re-spawns for those on the next batch.

## What makes this different from `generate-design`

| Aspect | `generate-design` | `generate-design-from-ui` |
|---|---|---|
| Component source | Inferred from action descriptions | Read from actual code |
| Component hierarchy | Guessed from action grouping | Derived from real imports |
| Props & states | Inferred | Extracted from TypeScript |
| Architecture | Single agent | Outcome-per-agent + parallel |

## When NOT to use

- **No functional graph yet** -- run `/breeze:generate-functional-from-ui` first
- **No UI repo** -- use `/breeze:generate-design`
- **Backend-only repos** -- this skill reads frontend UI code only
- **Figma-first** -- use `/breeze:analyze-design`

## See also

- `/breeze:generate-design` -- design from functional graph (no UI code)
- `/breeze:generate-functional-from-ui` -- functional graph from UI code
- `/breeze:create-page` -- generate UI code from design nodes
- `/breeze:analyze-design` -- analyze Figma designs
