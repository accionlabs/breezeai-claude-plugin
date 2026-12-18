---
name: rebuild-platform
description: >
  Rebuild an entire application — frontend, backend, or both — from a Breeze
  project, PAGE-FIRST. Starts from the design graph's pages: for every Page it
  stitches together, across ALL personas who reach it, the scenarios → steps →
  actions → API contracts plus the page's components and related journeys (the
  same bundle the ontology explorer shows). That per-page spec drives the UI;
  the union of every page's HAS_API contracts becomes the backend's endpoint
  surface, and the architecture graph — especially the Data Lake schema —
  supplies the persistence model behind it. The frontend ships mock-first (runs
  with no backend via a flag) and flips to the real backend, which implements
  the identical contracts. Scope is selectable: frontend | backend | both
  (default both). Tech stack is auto-derived from what the app needs (user
  override always wins). Use when: "rebuild the platform", "recreate the whole
  app from the graph", "regenerate this project's frontend and backend",
  "page-first rebuild", "rebuild the UI as a mock then the backend", "recreate
  <project> for me", "regenerate the application from functional + design".
---

## Project

This skill is project-bound — it needs a `projectUuid`. Resolve it per `CLAUDE.md` at the plugin root: a `--project <name|uuid>` flag, a bare UUID, or a natural-language project hint in the prompt → otherwise the `projectUuid` in `.breeze.json`. A per-invocation override applies to that invocation only and must NOT mutate `.breeze.json`. If no project resolves, list accessible projects via `Call_List_Project_` and ask the user to pick (or run `/breeze:project setup`). Announce the active project on the first response line: `Project: <name> (<uuid>)`. Then load `Call_Get_Project_Details_` (`metadata.description`, `metadata.projectContext`) before any graph call — `projectContext` is authoritative. Auth handling on Breeze MCP 401s is covered in `CLAUDE.md`.

---

## What this skill does

`generate-code` rebuilds from **personas → outcomes**. This skill rebuilds **page-first** and is meant for
recreating a *whole platform* from a UUID:

```
PAGE  (design graph: route, pageType, allowedRoles, components, flows/journeys)
  └─ stitched across every persona who reaches it ──► Scenario → Step → Action → HAS_API
                                                                               └─ method · url · request · response
FRONTEND  = pages + components + per-persona gating, wired to the API contracts (mock-first)
BACKEND   = ⋃ every page's HAS_API contracts  +  System/External-persona flows  +  async topology,
            persisted on the Data Lake schema (DDL tables/columns/keys) from the architecture graph
```

The page bundle is the atomic unit: it is the frontend spec, and the **union of its API contracts is the
backend spec**, so the two sides meet on the exact same contracts — no guessing. The UI is generated
**mock-first** (runs with no backend), and the backend later implements the identical contracts.

```
Step 1  Scope + stack + app dir            (Gate G1)
Step 2  Build the Page Spec — the backbone (functional ⋈ design join; multi-persona stitch)
Step 3  Plan domains + route/prefix ownership   (Gate G2)
Step 4  Derive the API contract set + data model from the architecture / Data Lake graph  (Gate G3, backend)
Step 5  Scaffold the shared foundation ONCE (UI mock layer + route registry; API skeleton + store + contracts)
Step 6  Fan out module agents — pilot one, then parallel (UI per domain, backend per domain)
Step 7  Integrate, run, verify — every page built, every contract implemented, mock↔real parity
Step 8  Report + how to run (mock vs real)
```

Interactive by default (Gates G1–G3). `--autonomous` decides each gate with the documented default and
logs the decision; it still stops only if no project resolves.

---

## Inputs & flags

| Flag | Meaning | Default |
|---|---|---|
| `<uuid>` / `--project <name\|uuid>` | the project to rebuild | `.breeze.json` |
| `--scope frontend\|backend\|both` | what to generate | **both** |
| `--stack "<spec>"` | force a stack (e.g. `"Next.js + FastAPI + Postgres"`) | auto-derive (Step 1) |
| `--mock` / `--no-mock` | ship the UI with a mock layer so it runs with no backend | **--mock** (on) |
| `--app-dir <path>` | where to write the app | `<cwd>/rebuild/<project-slug>/` |
| `--pages "<a,b,...>"` | rebuild only these pages (slice), else all | all pages |
| `--autonomous` | decide every gate, don't stop at G1–G3 | interactive |

Output layout: `<app-dir>/web/` (frontend), `<app-dir>/api/` (backend), and
`<app-dir>/.breeze-rebuild/` (the extracted `pagespec.json`, `contracts.json`, `datamodel.json`,
and the rendered `AGENT_GUIDE.md` — agents read these so prompts stay small).

---

## Step 1 — Scope, stack, app dir (Gate G1)

1. **Scope** — read `--scope` (default `both`). `backend`-only skips all UI work; `frontend`-only skips
   the backend but STILL extracts the contract set (the mock layer needs it).
2. **Stack — derive the most viable, let the user override.** This skill re-engineers; it does not copy
   the legacy stack. Read the app's shape off the pages/outcomes and pick a modern default
   (announce `Stack: <chosen> — <one-line why>`):
   - **Frontend:** dashboards + tables + filters + forms + role-gated admin → SPA
     (**React + TypeScript + Vite + Tailwind + React Router**, add a charts lib when there are
     dashboards); content/SEO-facing → SSR (**Next.js**).
   - **Backend:** CRUD + REST over a relational model → **Node + Express + TypeScript + Prisma/Postgres**;
     data-/ML-heavy or Python-leaning domain → **FastAPI + SQLAlchemy + Postgres**; a `System` persona
     with jobs/queues → add a **worker** (and honour the EventQueue/EventTopic topology from Step 4).
   - `--stack` or a stack named in the prompt **wins verbatim, no questions**. Matching a live repo's
     stack is opt-in (only when *extending*, detect via `Code_Graph_Search`).
3. **App dir** — resolve `--app-dir` or default; create `web/`, `api/` (per scope), `.breeze-rebuild/`.
4. **Present G1** — scope, stack (+why), app dir, mock on/off. Proceed on confirm; `--autonomous` takes
   the derived defaults.

---

## Step 2 — Build the Page Spec (the backbone)

This is the heart of the skill. Full method + the `pagespec.json` / `contracts.json` schema are in
**[references/page-spec.md](references/page-spec.md)**. In brief:

1. **Functional pass, in bulk.** Do not walk scenario by scenario: a mature project has hundreds of them.
   Call `Get_Functional_Nodes_By_Label` once per label (`Persona`, `Outcome`, `Scenario`, `Step`, `Action`,
   `Api`) with `limit` above the project's node count (`Call_Get_Project_Details_` → `nodeCounts`). Results
   too big for the context are saved to files by the harness, which is what you want: never read them whole.
   `scripts/build_spec.py` indexes them by `stepId` and collects every `HAS_API` contract.
2. **Design pass**: `Get_Design_Nodes_By_Label(label="Page")` → each Page's `{ id, name, route/url,
   pageType, allowedRoles, requiresAuth, stepIds, flowIds }`; its **Components**
   (`Get_Design_Nodes_By_Label(label="Component", …)` / `Design_Graph_Search`) and its **Flows /
   UserJourneys**.
3. **Stitch (the multi-persona join)** — for each Page, resolve its `stepIds` through the functional
   index and **union across every persona** that reaches it: the scenarios, steps, actions and API
   contracts that happen on that page, plus its components and related journeys. `allowedRoles` ∪ the
   personas of those steps = who sees the page (drives gating). **A page is one route** (a popup/dialog
   is a component on its opener, not a page — see `repair-overlay-pages` if the graph says otherwise).
4. **Write** the spec with the script (method in the reference):
   `python3 <skill-dir>/scripts/build_spec.py ingest --out <app-dir>/.breeze-rebuild <dump files>` checks that
   every label is complete and prints page sizes, unmapped steps and which pages are too large for one agent.
   After G2, `... emit --out <same> --plan plan.json` writes `pagespec.json`, `contracts.json`,
   `contract-owners.json` and one **action-level digest per domain**, `modules/<domain>.md`.
   Run `ingest` before presenting G1: real counts make better gates. Until the user confirms, use a scratch
   directory as `--out`, then move it.

Page nodes often carry **no route**. Then derive clean ones, put them in `plan.json`, and say so at G2.

Report page/persona/contract counts and flag pages with **no stepIds** (shell pages) or actions with
**no `HAS_API`** (UI-only behaviours — fine for FE, no endpoint for BE).

---

## Step 3 — Plan domains & route ownership (Gate G2)

1. **Persona → role map** — consolidate graph personas into auth roles by permission boundary (several
   personas can share one role; `System`/`External System` = no human login). Present the table.
2. **Group pages into ~4–10 domains** (by journey / nav section / resource family). Each domain gets its
   **own folder** and **non-overlapping route + API-prefix ownership** so parallel agents never touch the
   same file. Pair each UI domain with its backend domain on the shared Outcomes + contract URLs.
   Balance by **action count**, not page count: one record or settings page can hold a quarter of all
   actions. Split such a page by outcome (`splits` in `plan.json`) and keep a domain under about 400 actions.
3. **Contract URLs** — decide at this gate: keep the source URLs (the UI can later point at the existing
   server) or rename to clean REST (needs a new backend). With `--scope frontend`, recommend keeping them.
4. **Present G2** — the persona→role table, the domain plan (pages per domain, owned routes, owned API
   prefixes, nav), and the route-ownership map. Proceed on confirm.

---

## Step 4 — Derive the API contract set + data model (Gate G3 — backend / both)

Skip for `--scope frontend` **except** the contract set (the mock layer needs it; it's already in
`contracts.json` from Step 2).

1. **Contract set** — `contracts.json` is the backend's endpoint surface (method, url, request, response,
   owning domain, auth roles). Add the **non-page flows** the pages don't cover: `System` /
   `External System` persona outcomes (background jobs, pipelines, integration surfaces).
2. **Data model from the architecture graph** — `Get_DataLake_Schema_Nodes` for `DDLTable` / `DDLColumn`
   / `DDLConstraint` / `DDLIndex` / `DDLView` per Data Lake → the real tables, columns, keys and
   relationships to back the endpoints. `Get_Architecture_Nodes_By_Label` for `Services`, `ApiGateway`,
   `EventQueue` + `EventTopic`, `DataLake` → service boundaries and async topology (queues/workers).
   Where the schema is thin, fall back to entity shapes implied by the request/response contracts and
   `Documents`. Write `datamodel.json`.
3. **Present G3** — the endpoint surface (count + by domain), the derived data model (tables → the
   endpoints they back), and any async workers. Proceed on confirm.

---

## Step 5 — Scaffold the shared foundation ONCE (mock-first)

Build the shared skeleton yourself (not via agents), then render
**[references/agent-guide.template.md](references/agent-guide.template.md)** →
`<app-dir>/web/AGENT_GUIDE.md` and `<app-dir>/api/AGENT_GUIDE.md`.

**Frontend (`web/`) — the mock layer is the key piece:**
- App shell + design system + icons + `AppRoute[]` route registry + persona/role gating module.
- **Auto-discovered modules.** Modules export `routes`, `mocks`, `seed`, settings pages and shared components
  from fixed file names; **one** registry file globs them and only the app entry imports it. Shared files that
  modules import must never import modules: that cycle type-checks and then blanks the app at load.
- **Slots for cross-module parts.** Declare a typed map of components that one domain builds and others use
  (create form, activity timeline, navigation, editors). Consumers render `<Slot slot="x" …/>` and never
  import another module. Agents can then build in any order.
- **A generic mock database**, not only per-endpoint handlers: filtered list, get, insert, update and delete
  for any entity, with persistence, seeded from the Data Lake tables. Agents write handlers only for what is
  special to their domain, as assigned in `contract-owners.json`.
- Use the Data Lake schema for mock entities with `--scope frontend` too: real columns, no invented ones.
- `src/api/contracts.ts` — typed request/response for every endpoint, generated from `contracts.json`.
- `src/api/client.ts` — a single data client. If `import.meta.env.VITE_USE_MOCKS === 'true'` it resolves
  calls from the mock layer; otherwise it fetches `import.meta.env.VITE_API_BASE`. Same function
  signatures either way, so pages never change.
- `src/api/mocks/` + `src/data/seed.ts` — mock handlers returning **seed data shaped to the response
  contracts** (realistic values from `Documents`, not lorem ipsum), one handler per endpoint.
- `.env` with `VITE_USE_MOCKS=true` (default) and `.env.real` (`VITE_USE_MOCKS=false`,
  `VITE_API_BASE=http://localhost:<port>`). So `npm run dev` runs standalone; flipping the flag hits the
  real backend. (Omit the mock layer only under `--no-mock`.)

**Backend (`api/`):**
- Framework skeleton + middleware (auth/role guards from the persona→role map) + config + a
  **router auto-registration** pattern + the **data store from `datamodel.json`** (ORM models/migrations
  from the Data Lake tables) + seed data + shared `contracts` types (same shapes as the UI's
  `contracts.ts`). Workers/queue wiring where Step 4 found async topology.

The shared contract types are the deterministic UI↔backend link: the FE mock and the BE implementation
both satisfy `contracts.json`.

---

## Step 6 — Fan out module agents (pilot, then parallel)

One agent per domain. **Pilot one small domain**, ask it to list what was wrong or missing in the guide, UI
kit and foundation, open it in a browser, and fix the foundation **before** the fan-out: every gap left in is
paid once per module. Then fan out the rest, about five at a time, starting the next as one finishes.

Agents read their digest `modules/<domain>.md` from disk, so they need no MCP access (the Breeze server may be
connected under another tool prefix than the agent definition lists). The guide says this explicitly. Tell each
agent which slots, mock handlers and document shapes it shares with a sibling that is still being built. If an
agent stops at its turn limit, continue the same agent instead of starting a new one.

Keep each agent strictly inside its own folder (no shared-file edits).

- **UI:** `breeze:app-ui-module-agent`, prompt rendered from
  **[references/ui-module-agent.prompt.md](references/ui-module-agent.prompt.md)** — carries the domain's
  **pages** (route, pageType, components, personas/roles, flows) from `pagespec.json`, the outcomes to
  read to the action level, and the contract names it binds to. The agent builds the pages/components and
  wires data calls through the shared client (mock-first).
- **Backend:** `breeze:app-backend-module-agent`, prompt from
  **[references/backend-module-agent.prompt.md](references/backend-module-agent.prompt.md)** — carries the
  domain's **contract subset** (implement byte-for-byte), the outcomes, and the `datamodel.json` tables
  it owns.

Respect `--scope`: `frontend` runs only UI agents; `backend` only backend agents; `both` pairs them per
domain on the shared contracts. Follow the memory rule to keep concurrency sane on constrained consoles —
pilot first, then a bounded fan-out rather than every agent at once.

---

## Step 7 — Integrate, run, verify

- **Wire up** (parent-only edits): concatenate each UI module's `routes` into the registry; confirm each
  backend module self-registered under its prefix.
- **Build:** UI — `npx tsc -b && npx vite build` (or the stack's build); API — the stack's typecheck/build.
- **A clean type-check is not evidence that a page works.** Load every route in a browser and collect page
  errors, console errors and missing-mock errors as modules land, not only at the end. While agents are still
  writing, test a copied snapshot without the unfinished modules; their half-written files break the dev server.
- **Run & smoke-test:** start the UI in **mock mode** and confirm it renders and navigates (Playwright);
  start the API and hit a few endpoints. For `both`, flip the UI to `.env.real`, run both, and confirm a
  real round-trip on one flow per domain (**mock↔real parity**: same contract, same shape).
- Collect each agent's "not covered or simplified" list, fix what matters, and carry the rest into the report.
- **Coverage QA (acceptance gate):** run `build_spec.py coverage --out <spec-dir> --src <src> --mocks
  "<mocks glob>" --exclude "<generated contracts file>"` (globs are relative to `--src`, `--mocks` repeats) and
  check every line it prints. Every Page in `pagespec.json` has a route and renders; every
  `allowedRoles`/persona gate is applied; **every contract in `contracts.json` is implemented** (backend)
  and **bound** (frontend); every assigned Action is represented. Patch gaps before reporting done. No
  silent drops — list anything deferred and why.

---

## Step 8 — Report

Summarise: scope built, stack, app dir; pages generated / routes; endpoints implemented vs contract set;
tables modelled; personas→roles; coverage (pages, contracts, actions); and **how to run** — mock
(`cd web && npm i && npm run dev`) vs real (`.env.real` + `cd api && … dev`). Point to
`/breeze:generate-design-from-ui` to feed the new UI back into the graph, and `/breeze:search` to explore.

---

## Mock mode (how it works)

Default **on** (`--mock`). Because every action already carries its `HAS_API` contract and response
shape, the UI needs no backend to be usable:

- `contracts.ts` (shapes) + `client.ts` (switch on `VITE_USE_MOCKS`) + `mocks/` (handlers over seed data).
- `npm run dev` → fully interactive UI on mock data. Flip `.env.real` → identical calls hit the real API.
- The backend implements the **same `contracts.json`**, so turning the flag off is the only change — no
  page edits. This is the demo-now / wire-later path, and the parity check in Step 7 enforces it.

`--no-mock` omits the mock layer (UI expects a live `VITE_API_BASE`); use it when the backend is built in
the same run and you don't need a standalone demo.

---

## Scope variants

- **`both` (default):** Steps 1–8. UI (mock-first) + backend on shared contracts + data model; parity verified.
- **`frontend`:** Steps 1–3 + 5(web) + 6(UI) + 7(UI) + 8. Still extracts `contracts.json` to build the mock
  layer; ships a standalone mock app. No backend, no data-model step beyond what the mocks need.
- **`backend`:** Steps 1 + 2 (for the contract set + non-page/System flows) + 4 + 5(api) + 6(backend) +
  7(API) + 8. No UI; endpoints + store + workers implementing `contracts.json`, backed by `datamodel.json`.

---

## References

| File | What it holds |
|---|---|
| `references/page-spec.md` | The backbone: functional ⋈ design join, multi-persona stitch, `pagespec.json` / `contracts.json` schema |
| `scripts/build_spec.py` | `ingest` (bulk dumps → checks and sizes), `emit` (spec files + per-domain digests), `coverage` (unbound or unmocked contracts) |
| `references/agent-guide.template.md` | Shared-foundation guide rendered into each app's `AGENT_GUIDE.md` (mock layer + contracts + data store) |
| `references/ui-module-agent.prompt.md` | Per-domain prompt for `breeze:app-ui-module-agent` (page-first, mock-aware) |
| `references/backend-module-agent.prompt.md` | Per-domain prompt for `breeze:app-backend-module-agent` (contract-first, data-lake-aware) |

## What this skill does NOT do

- Onboard code / build the graph (`/breeze:onboard-project`) — it **reads** functional + design +
  architecture; the graph must already exist.
- Write anything back to the Breeze graph (use `/breeze:generate-design-from-ui` on the result to do that).
- Replicate the legacy stack by default — it re-engineers (override with `--stack`).
