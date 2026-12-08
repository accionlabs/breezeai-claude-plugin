---
name: generate-component-registry
description: >
  Scan a frontend UI codebase (single-repo or monorepo with multiple
  frontend apps) to discover all components, classify them by atomic
  design level (ATOM, MOLECULE, ORGANISM, TEMPLATE), and build the
  `existingcomponents.json` registry. Optionally writes Component
  nodes to the Breeze design graph through sync-nodes.
  Use when: "build component registry", "scan components", "create
  component inventory", "populate existingcomponents.json",
  "component discovery from UI", "scan all apps", "monorepo components".
argument-hint: "[repo-path]"
---

## What this skill does

Scans **all pages** in a frontend UI repo by parsing the router,
discovers every component, classifies them by atomic design level,
and builds a complete `existingcomponents.json` registry.

No functional graph required — pages are discovered directly from
the router file, not from personas or scenarios.

```
Input:  UI codebase (router file + page directories)

Output: existingcomponents.json
        {
          "ATOM":     { "Button": {...}, "Label": {...}, ... },
          "MOLECULE": { "SearchBar": {...}, ... },
          "ORGANISM": { "DataTable": {...}, ... },
          "TEMPLATE": { "FormPageLayout": {...}, ... }
        }

Optionally: Component nodes written to the Breeze design graph (sync-nodes)
```

**Key difference from `generate-design-from-ui`:** This skill does NOT
create UserJourneys, Flows, or Pages. It only discovers and registers
components. It processes by **unique page** (not per scenario), so
every page is scanned exactly once.

## Resources

| Reference | What it covers | When to read |
|---|---|---|
| [../generate-design-from-ui/references/component-rules.md](../generate-design-from-ui/references/component-rules.md) | Atomic levels, classification, naming, supportingComponents (min 2 for non-ATOMs), reuse | During component classification |
| [../generate-design-from-ui/references/design-ontology.md](../generate-design-from-ui/references/design-ontology.md) | Component entity fields, template rules | When building component payloads |
| [../generate-design-from-ui/references/mcp-tools.md](../generate-design-from-ui/references/mcp-tools.md) | MCP tool reference, parameter naming, pagination rule | When calling any MCP tool |
| [../generate-design-from-ui/references/pitfalls.md](../generate-design-from-ui/references/pitfalls.md) | Common mistakes | Quick check |

## Inputs

- **UI repo path** — if provided as argument (`$ARGUMENTS`), use it
  directly; otherwise resolved in Phase 0
- **`.breeze.json`** — for `projectUuid` and `apiKey` (only needed when
  writing to the graph)

## Outputs

- **`existingcomponents.json`** — complete component registry
- **(Optional)** Component nodes in the Breeze design graph, written
  through sync-nodes by the shared script
  `<pluginRoot>/skills/shared/sync/sync_nodes.py design`

---

# PHASES

---

## Guard

1. Read `.breeze.json` from the plugin working directory
2. If missing and user wants the graph write → tell user to run
   `/breeze:setup-project`
3. If missing and user wants registry-only → proceed without it
4. Extract `projectUuid` if available
5. Read `designGraph.platform` from `.breeze.json`:
   - If present → set `PLATFORM_ID = designGraph.platform.id`,
     `APP_SUFFIX = designGraph.platform.suffix`
   - If absent → check for legacy `designGraph.appSuffix`; if present
     use it as `APP_SUFFIX` with `PLATFORM_ID = ""`
   - If neither → set `PLATFORM_ID = ""`, `APP_SUFFIX = ""`
   When writing to the graph, set `platform` on **every** node (placeholder
   UserJourney, Flow, Page and each Component) to the **target Outcome
   platform**: `platformKey(functionalGraph.platform ??
   designGraph.platform.id)`, or, with neither set, the single platform the
   project's Outcomes use (ask if they use several). Components are reused by
   `name + platform`, so `generate-design-from-ui` — which writes on the
   Outcome's platform — finds and reuses these components. Use platform-scoped registry files when
   `PLATFORM_ID` is set.

> **Multi-app collision guard:** When `APP_SUFFIX` is non-empty, this
> project shares a Breeze graph with other apps. After building the
> registry, check each component name against the other apps'
> `existingcomponents.json` files. If a name collides, append
> `APP_SUFFIX` to the source-web name. Update all
> `supportingComponents` references to match.

> **Parameter naming:** All Breeze MCP tools require the project ID
> as **`uuid`** (NOT `projectId` or `projectUuid`). See
> [mcp-tools.md § Parameter Naming](../generate-design-from-ui/references/mcp-tools.md).

---

## Phase 0 — Resolve UI Repo & Configure

### 0a. Resolve the target UI repo

1. Check if user passed a path via `$ARGUMENTS`
2. Check `.breeze.json` field `targetRepos.frontend`
3. Check if cwd looks like a frontend repo or monorepo root
4. Ask the user: "Which UI repo? Provide an absolute path."
5. Persist to `.breeze.json` if available:
   `{ "targetRepos": { "frontend": "..." } }`

> **Frontend repo detection:** `package.json` AND at least one of:
> `src/router/`, `src/routes/`, `app/routes`, `pages/`, `src/pages/`,
> `app/`, or framework router imports.

### 0a-mono. Detect Monorepo

After resolving the root path, check if it is a **monorepo** before
treating it as a single-app repo.

**Monorepo signals (check in order):**

| Signal | Type |
|---|---|
| `nx.json` at root | NX workspace |
| `pnpm-workspace.yaml` at root | pnpm workspaces |
| `lerna.json` at root | Lerna |
| `workspaces` key in root `package.json` | npm/yarn workspaces |
| `rush.json` at root | Rush (Microsoft) |
| `turbo.json` at root | Turborepo |
| `apps/` directory with multiple sub-directories, each having `package.json` | Generic monorepo |

**If monorepo detected:**

1. Enumerate frontend apps by scanning `apps/` (and `packages/`
   if present) for sub-directories that pass the **frontend repo
   detection** test above.
2. Also scan for **shared UI libraries** in:
   ```
   libs/ui/**, libs/shared/**, libs/components/**
   packages/ui/**, packages/shared/**, packages/design-system/**
   ```
3. Display the discovered apps and ask the user which to scan:
   ```
   Monorepo detected ({type}).

   Frontend apps found:
     1. apps/admin      (Angular)
     2. apps/portal     (React Router)
     3. apps/marketing  (Next.js)

   Shared UI libs:
     - libs/ui          (components)
     - libs/shared      (utilities + components)

   Scan:
     A. All apps (recommended — cross-app scope widening enabled)
     B. Select specific apps
     C. Shared libs only

   Choose A, B, or C:
   ```
4. If user selects **B**, prompt for comma-separated numbers.
5. Record the selection as `targetApps` (list of resolved paths)
   and `sharedLibPaths` (always included if present).
6. Persist to `.breeze.json`:
   ```json
   {
     "targetRepos": {
       "frontend": "/path/to/monorepo-root",
       "monorepo": true,
       "targetApps": ["apps/admin", "apps/portal"],
       "sharedLibPaths": ["libs/ui", "libs/shared"]
     }
   }
   ```

**If NOT a monorepo:** proceed as a single-app repo. Set
`targetApps = [resolvedPath]`, `sharedLibPaths = []`.

### 0b. Detect Framework

Identify the framework **per app** from router files and `package.json`:

| Signal | Framework |
|---|---|
| `<Route`, `createBrowserRouter`, `useRoutes` | React Router |
| `pages/` or `app/` directory with Next config | Next.js |
| `src/router/index.{js,ts}` | Vue 2/3 |
| `pages/` with `.vue` files | Nuxt |
| `*-routing.module.ts` or `app.routes.ts` | Angular |
| `src/routes/` with `+page.svelte` | SvelteKit |

For monorepos, each app in `targetApps` gets its own `framework`
label. Shared libs do not need a framework label — classify their
components using the same rules as the parent app that imports them.

Record the detected frameworks for use during page discovery and
component reading.

### 0c. Ask user: mode

```
Component Registry Options:

1. **Registry only** — build existingcomponents.json (no graph writes)
2. **Registry + Graph** — build registry AND write Component nodes
   to the Breeze design graph (sync-nodes)

Choose 1 or 2:
```

Default: 1 (registry only). Option 2 requires `.breeze.json` with
a valid `projectUuid` and a Breeze API key (`apiKey`, or env
`BREEZE_API_KEY`). If the key is absent, prompt once:

> Writing components uses the Breeze REST API. It needs a Breeze API key.
> Generate one at `<uiBaseUrl>/mcp/generate/key`, then paste it here. I'll
> save it to `.breeze.json` (make sure that's gitignored).

Save under `apiKey`; reply only "API key saved." **Never echo or log it.**

### 0d. Ask user: re-run behavior (if registry exists)

If `existingcomponents.json` already exists and is non-empty:

```
Existing registry found ({N} components).

1. **Merge** — keep existing entries, add newly discovered ones
   (additive — safe, preserves manual edits)
2. **Overwrite** — delete and rebuild from scratch
   (fresh scan — loses manual edits)

Choose 1 or 2:
```

Default: 1 (merge).

---

## Step 1: Discover All Pages from Router

> **Goal:** Parse the router to build a deduplicated list of every
> page in the app, including layout routes. No functional graph needed.
>
> **Monorepo:** Repeat Steps 1a–1e for **each app** in `targetApps`.
> Shared libs (Step 1b) are processed once across all apps. Maintain
> a single merged `uniquePages` list tagged with `appName` so that
> scope widening in Step 2c can detect cross-app reuse.

### 1a. Locate and parse the router

| Framework | Router location | What to extract |
|---|---|---|
| **React Router** | `src/router/index.tsx`, `src/App.tsx`, or file with `createBrowserRouter`/`<Route>` | `path` → `element`/`component` mappings, **including parent `<Route>` with `<Outlet/>`** |
| **Next.js** | `pages/**/*.tsx` or `app/**/page.tsx` | File path = route. **Also include `layout.tsx`/`_app.tsx` files** |
| **Vue 2/3** | `src/router/index.{js,ts}` | `path` → `component`, **including `children: [...]` nested routes** |
| **Nuxt** | `pages/**/*.vue` | File path = route. **Also include `layouts/*.vue`** |
| **Angular** | `*-routing.module.ts` or `app.routes.ts` | `path` → `component`/`loadComponent`/`loadChildren`, **including parent routes with `children`, route guards, resolvers** |
| **SvelteKit** | `src/routes/**/+page.svelte` | File path = route. **Also include `+layout.svelte`** |

**Steps:**

1. Find the router file(s) using the detected framework
2. Read the router file(s)
3. Extract all route → component mappings, including:
   - **Leaf routes** — pages the user navigates to
   - **Layout routes** — parent routes with `<Outlet/>`, `layout.tsx`,
     `+layout.svelte`, etc. These contain navbars, sidebars, and
     shared chrome components that must be in the registry
4. For lazy-loaded routes (`() => import(...)`, `loadComponent`,
   `defineAsyncComponent`), resolve the import path to the actual file
5. Build `uniquePages` list. For monorepos, tag each entry with
   the app name so cross-app scope widening works in Step 2c:
   ```
   uniquePages = [
     { route: "(layout)", file: "src/layouts/MainLayout.tsx", type: "layout", app: "admin" },
     { route: "/dashboard", file: "src/pages/Dashboard/index.tsx", type: "page", app: "admin" },
     { route: "/search", file: "src/pages/Search/index.tsx", type: "page", app: "portal" },
     { route: "/settings", file: "src/pages/Settings/index.tsx", type: "page", app: "portal" },
     ...
   ]
   ```

#### Angular-Specific Router Parsing

Angular routing is more complex than other frameworks. Follow these
additional steps when `FRAMEWORK` is Angular:

**1. Find ALL routing files** — Angular apps often have multiple:
```
Glob for: *-routing.module.ts, *-routes.ts, app.routes.ts
```
There may be a root `app-routing.module.ts` plus feature-level
routing modules (`users-routing.module.ts`, `admin-routing.module.ts`).

**2. Follow `loadChildren` and `loadComponent` imports:**
```typescript
// Lazy-loaded module (legacy)
{ path: 'users', loadChildren: () => import('./users/users.module').then(m => m.UsersModule) }
// → Find UsersModule → find its routing module → extract child routes

// Lazy-loaded standalone component (modern)
{ path: 'settings', loadComponent: () => import('./settings/settings.component').then(c => c.SettingsComponent) }
// → Resolve import path → add to uniquePages
```

**3. Resolve NX/monorepo path aliases:**
If the repo has `tsconfig.base.json` with `paths`:
```json
{ "paths": { "@myorg/feature-users": ["libs/feature-users/src/index.ts"] } }
```
Then `loadChildren: () => import('@myorg/feature-users')` resolves
to `libs/feature-users/src/lib/users-routing.module.ts`.

**4. Extract route guards and resolvers** — these reference
components/services that should be in the registry:
```typescript
{
  path: 'admin',
  canActivate: [AuthGuard, RoleGuard],   // → services, not components
  resolve: { userData: UserResolver },     // → service
  component: AdminDashboardComponent       // → page component
}
```

**5. Angular page components live in `src/app/`, not `src/pages/`:**
```
Angular typical structure:
  src/app/
    ├── features/
    │   ├── users/
    │   │   ├── users.component.ts      ← page
    │   │   ├── users.component.html    ← template
    │   │   ├── user-detail/            ← sub-page
    │   │   └── components/             ← page-local components
    │   └── admin/
    ├── shared/                          ← shared components
    ├── core/                            ← core services/guards
    └── app.component.ts                 ← root layout
```

**6. Include dialog/sheet/modal components in uniquePages:**
These components are NOT in the router but contain UI that must be
in the registry. Grep across the entire app for:

**Angular:**
```
MatDialog.open(X), this.dialog.open(X)
MatBottomSheet.open(X), this.bottomSheet.open(X)
```

**React:**
```
<Modal, <Dialog, <Drawer, <Sheet, <Popup
useModal(, useDialog(
```

**Vue:**
```
<el-dialog, <a-modal, <v-dialog, <n-modal
```

Also glob for components in dedicated directories:
```
**/dialogs/**/*.component.{ts,tsx,jsx,vue,svelte}
**/modals/**/*.component.{ts,tsx,jsx,vue,svelte}
**/overlays/**/*.component.{ts,tsx,jsx,vue,svelte}
**/sheets/**/*.component.{ts,tsx,jsx,vue,svelte}
**/drawers/**/*.component.{ts,tsx,jsx,vue,svelte}
```

Add each discovered dialog/modal component to `uniquePages` with
`type: "dialog"` so the scanning agent knows to classify it as
a Component (ORGANISM or MOLECULE), never a Page.

### 1b. Discover shared component directories

Before page scanning, identify the repo's shared component directories.

**React / Vue / Svelte / Next / Nuxt (per app):**
```
Glob for common shared patterns inside the app root:
  src/components/**/*.{tsx,jsx,vue,svelte,ts}
  src/ui/**/*.{tsx,jsx,vue,svelte,ts}
  src/lib/components/**/*.{tsx,jsx,vue,svelte,ts}
  src/shared/**/*.{tsx,jsx,vue,svelte,ts}
  components/**/*.{tsx,jsx,vue,svelte,ts}   (Nuxt/Next)
```

**Angular (per app):**
```
Glob for Angular shared patterns inside the app root:
  src/app/shared/**/*.component.ts
  src/app/core/**/*.component.ts
  src/app/common/**/*.component.ts
  src/app/ui/**/*.component.ts
```

**Monorepo shared libs (`sharedLibPaths` from Phase 0a-mono):**
```
For each path in sharedLibPaths, glob for:
  {libPath}/**/*.{tsx,jsx,vue,svelte,ts}        (React/Vue/Svelte)
  {libPath}/**/*.component.ts                   (Angular)
  {libPath}/src/**/*.{tsx,jsx,vue,svelte,ts}    (if lib has src/ root)
```

Components found in `sharedLibPaths` are tagged `app: "shared-lib"`
and always receive scope `GLOBAL` — they are cross-app by definition.

> **Angular file matching:** Use `*.component.ts` (not just `*.ts`)
> to avoid matching services, guards, pipes, and other non-component
> files. For each `.component.ts`, the agent also reads the matching
> `.component.html` template.

Record these paths — they'll be scanned in Step 2 as a dedicated
batch alongside pages.

### 1c. Expand page directories

For each page entry file, identify its directory and glob for
sibling files that are part of the same page.

**React / Vue / Svelte:**
```
src/pages/Dashboard/
  ├── index.tsx          ← page entry (already found)
  ├── widgets/           ← scan these
  ├── components/        ← scan these
  ├── sections/          ← scan these
  └── hooks/             ← note for state analysis
```

**Angular:**
```
src/app/features/users/
  ├── users.component.ts       ← page entry (already found)
  ├── users.component.html     ← MUST include (template)
  ├── users.module.ts          ← read for declarations/imports
  ├── components/              ← scan these (page-local components)
  │   ├── user-card/
  │   │   ├── user-card.component.ts
  │   │   └── user-card.component.html
  │   └── user-filter/
  │       ├── user-filter.component.ts
  │       └── user-filter.component.html
  ├── dialogs/                 ← scan these (dialog components)
  │   └── edit-user-dialog/
  ├── services/                ← note for state analysis
  └── models/                  ← skip (interfaces/types)
```

> **Angular dual-file rule:** For every `*.component.ts` found, ALWAYS
> include the matching `*.component.html` in the scan list. The `.ts`
> file has the class logic (services, state) and the `.html` has the
> composition (child components, bindings). Missing either = incomplete
> classification.

Add all discovered files to the page's scan list.

### 1d. Build agent batches

> **Don't launch one agent per page.** Small pages (1-3 files) are
> wasteful as individual agents. Group them.

| Page size | Batching |
|---|---|
| **Large page** (≥ 4 files in dir) | 1 agent per page |
| **Small pages** (< 4 files each) | Group 3-5 small pages into 1 agent |
| **Shared component dirs** | 1 dedicated agent for all shared dirs |
| **Layout routes** | Group with shared dirs agent (or own agent if large) |

> **⛔ Max 5 agents at a time.** Do NOT launch all agents at once.
> Process in waves of up to 5 parallel agents. When an agent in a
> wave completes, launch the next pending agent (keep 5 active).

Build the batch list:
```
agentBatches = [
  { id: 1, type: "shared", files: ["src/components/...", "src/ui/..."] },
  { id: 2, type: "layout", files: ["src/layouts/MainLayout.tsx"] },
  { id: 3, type: "page", name: "Dashboard", files: ["src/pages/Dashboard/..."] },
  { id: 4, type: "multi-page", pages: ["Login", "Register", "ForgotPassword"], files: [...] },
  ...
]
```

### 1e. Show discovery summary

**Single-app:**
```
Page Discovery Summary:
  Framework: {name}
  Router file: {path}
  Pages found: {N} (+ {M} layout routes)
  Shared dirs: {paths}
  Agent batches: {N} ({M} page agents, {K} shared/layout agents)
  Max parallel: 5

  Batches:
    1. [shared]  src/components/ + src/ui/        (42 files)
    2. [layout]  MainLayout                        (3 files)
    3. [page]    Dashboard                         (12 files)
    4. [page]    Search                            (8 files)
    5. [multi]   Login + Register + ForgotPassword (5 files)
    ...

Proceed with component scan?
```

**Monorepo:**
```
Monorepo Discovery Summary:
  Apps selected: {N}
    - admin   (Angular)   → {N} pages, {M} layout routes
    - portal  (React)     → {N} pages, {M} layout routes
    - ...
  Shared libs: {paths}    → {N} files
  Total agent batches: {N} ({M} page, {K} shared/layout, {J} lib)
  Max parallel: 5
  Cross-app scope widening: ENABLED

  Batches:
    1. [shared-lib]  libs/ui/ + libs/shared/          (58 files)
    2. [shared]      admin: src/app/shared/             (24 files)
    3. [layout]      admin: AppShell + SideNav          (6 files)
    4. [page]        admin: Dashboard                   (11 files)
    5. [page]        portal: Home                       (9 files)
    6. [multi]       portal: Login + Register           (5 files)
    ...

Proceed with component scan?
```

---

## Step 2: Scan & Build Registry (Write-on-Completion)

> **⛔ WRITE-ON-COMPLETION — NOT BATCH-AT-END.**
> Each agent returns results to the main agent, which writes to
> `existingcomponents.json` immediately. Do NOT wait for all agents
> to complete before writing.

### 2a. Initialize `existingcomponents.json`

- **Overwrite mode:** Create with empty structure:
  ```json
  { "ATOM": {}, "MOLECULE": {}, "ORGANISM": {}, "TEMPLATE": {} }
  ```
- **Merge mode:** Load existing file as-is. New components will be
  added alongside existing entries.

### 2b. Launch agents in waves (max 5 parallel)

Each agent receives a prompt containing:

```
You are scanning UI files for component discovery.

Framework: {name}
Batch type: {shared|layout|page|multi-page}
Page(s): {name(s)}
Files to read: {list of file paths}

For each component you find, return a JSON array:

[
  {
    "name": "ExactComponentName",
    "type": "ATOM|MOLECULE|ORGANISM|TEMPLATE",
    "description": "Brief purpose",
    "designSystemRef": "library-component-name or null",
    "supportingComponents": ["ChildA", "ChildB"],
    "scope": "GLOBAL|DOMAIN|PAGE",
    "sourceFile": "src/path/to/file.tsx",
    "citations": [{"type": "code", "reference": "<code-node-id>"}]
  }
]

## Classification Rules (React / Vue / Svelte)

- ATOM: Single UI element, no internal state, no children.
  supportingComponents = []
- MOLECULE: 2-4 atoms composed together, minimal state (useState
  for local UI only). supportingComponents must have ≥ 2 ATOMs.
- ORGANISM: Self-contained section with own hooks/state (useState,
  useReducer, useContext, external store).
  supportingComponents must have ≥ 2 MOLECULEs and/or ATOMs.
- TEMPLATE: Layout-only, no business logic, just slots/children.
  supportingComponents must have ≥ 2 ORGANISMs.
  ⛔ Only create TEMPLATEs that exist as actual components in the
  codebase. Never infer or hypothesize a TEMPLATE.

## Classification Rules (Angular)

Angular components have SEPARATE .ts and .html files. Read BOTH.

- ATOM: Single HTML/Material element wrapper. @Input() for
  label/icon/variant only. No injected services. No signals.
  Examples: <mat-button>, <mat-icon>, custom IconButtonComponent.
  supportingComponents = []

- MOLECULE: 2-4 child components composed together. Minimal state.
  No service injection (or Router/ActivatedRoute only).
  Examples: <mat-form-field> + <input matInput> + <mat-label>,
  SearchBarComponent, BreadcrumbComponent.
  supportingComponents must have ≥ 2 ATOMs.

- ORGANISM: Injects services (inject(X) or constructor DI), uses
  signal()/computed()/BehaviorSubject, has FormGroup/FormBuilder,
  uses @ngrx/store, has @ViewChild with imperative logic.
  Examples: DataTableComponent with MatSort + MatPaginator,
  UserFormComponent with FormBuilder, DashboardWidgetComponent.
  supportingComponents must have ≥ 2 MOLECULEs and/or ATOMs.

- TEMPLATE: Uses <ng-content>, <router-outlet>, or named slots
  for layout. No business logic. Defines WHERE things go.
  Examples: <mat-sidenav-container> layout, AppShellComponent
  with toolbar + sidenav + router-outlet.
  supportingComponents must have ≥ 2 ORGANISMs.
  ⛔ Only create TEMPLATEs that exist as actual components in the
  codebase. Never infer or hypothesize a TEMPLATE.

Angular state signals (any = ORGANISM):
  signal(), computed(), effect()
  new FormGroup(), inject(FormBuilder)
  inject(Store), this.store.select() (NgRx)
  BehaviorSubject subscriptions
  @ViewChild with imperative DOM manipulation

Angular Material shortcuts:
  <mat-button>, <mat-icon>, <mat-checkbox> → ATOM
  [mat-dialog-title], [mat-dialog-content], [mat-dialog-actions],
    [mat-dialog-close], <mat-tooltip> → ATOM
  <mat-form-field> + <input matInput> → MOLECULE
  <mat-bottom-sheet> container → MOLECULE
  <mat-table> with sort + paginator → ORGANISM
  <mat-tab-group> with content panels → ORGANISM
  <mat-dialog> content component with forms/state → ORGANISM
  <mat-sidenav-container> → TEMPLATE

## Modal / Dialog / Overlay / Drawer / Sheet Discovery

⛔ Modals and dialogs are COMPONENTS (usually ORGANISM), NEVER Pages.
They open over an existing route page and are parented to that page.

**Discovery rules:**
1. Grep for `MatDialog.open(`, `MatBottomSheet.open(`,
   `this.dialog.open(`, `this.bottomSheet.open(` across the app.
   Each opened component is a dialog/modal component to register.
2. Grep for components in `dialogs/`, `modals/`, `overlays/`,
   `sheets/` directories — these are dialog components by convention.
3. Grep for `<p-dialog>`, `<p-confirmDialog>`, `<p-sidebar>`,
   `<nz-modal>`, `<nz-drawer>` (PrimeNG / NG-Zorro patterns).
4. For React: grep for `<Modal`, `<Dialog`, `<Drawer`, `<Sheet`,
   `useModal`, `useDialog` patterns.

**Classification:**
- Simple confirmation dialog (title + message + buttons) → MOLECULE
- Dialog with form, state, service injection → ORGANISM
- Dialog wrapper/container (just renders `<ng-content>`) → MOLECULE
- Angular Material dialog directives (mat-dialog-title,
  mat-dialog-content, mat-dialog-actions, mat-dialog-close) → ATOM
- Bottom sheet container → MOLECULE

**supportingComponents for dialogs:**
Always include the dialog structural atoms:
  MatDialogTitle, MatDialogContent, MatDialogActions, MatDialogClose,
  MatButton, MatIcon (as applicable from the template).

**Naming:** Use the PascalCase class name (e.g.,
  `DeleteConfirmationDialogComponent`, `EditUserDialogComponent`).

Angular naming: Use PascalCase CLASS NAME (e.g., UserTableComponent),
NOT the kebab-case selector (e.g., app-user-table).

## Common Rules (All Frameworks)

⛔ If a non-ATOM has fewer than 2 supportingComponents, it is
likely misclassified. Re-check:
  - 1 child MOLECULE → probably an ATOM
  - 1 child ORGANISM → probably a MOLECULE
  - 1 child TEMPLATE → probably an ORGANISM

Naming: Use exact exported name or PascalCase file name.
Angular: Use PascalCase class name, NOT kebab selector.
Skip: Skeleton, LoadSkeleton, NoData, Empty, Spinner, LoadingOverlay,
  MatProgressSpinner, MatProgressBar (loading indicators).

Read each file, extract components, classify, and return the JSON.
```

> **⛔ Shared dirs agent runs FIRST.** Launch the shared component
> directories agent in wave 1 alongside the first page agents. Shared
> components (ATOMs, MOLECULEs) are the most reused — having them in
> the registry early means page agents' results can deduplicate against
> them immediately.

### 2c. Write-on-completion (⛔ SEQUENTIAL FILE WRITES)

> **⛔ Agents run in parallel. File writes are sequential.**
> When an agent completes, the MAIN agent (not the subagent)
> handles the registry write. This prevents concurrent file
> corruption.

As each agent returns its component list:

```
ON agent completion for batch "{batchName}":
  1. READ existingcomponents.json from disk
  2. For each component in the agent's result:
     a. Check if name already exists under its type key
     b. IF exists:
        - Widen scope if now seen on 2+ pages
          (PAGE → DOMAIN → GLOBAL)
        - Merge supportingComponents (union of both lists)
        - Skip otherwise (don't overwrite)
     c. IF new:
        - VALIDATE: non-ATOM must have ≥ 2 supportingComponents.
          If < 2, log warning: "⚠ {name} ({type}) has {N}
          supportingComponents — likely misclassified"
        - Add under the appropriate type key
  3. WRITE existingcomponents.json to disk
  4. Log: "[{completed}/{total}] {batchName} — {N} new, {M} skipped, {K} warnings"
  5. Launch next pending agent if wave has a free slot
```

**Scope widening rules:**

| Currently | Seen again in | New scope |
|---|---|---|
| `PAGE` | Same feature dir (same app) | `PAGE` (no change) |
| `PAGE` | Different feature dir (same app) | `DOMAIN` |
| `PAGE` | 3rd distinct feature (same app) | `GLOBAL` |
| `DOMAIN` | Any new feature (same app) | `GLOBAL` |
| `PAGE` or `DOMAIN` | **Any other app** | `GLOBAL` immediately |
| `GLOBAL` | Anywhere | `GLOBAL` (no change) |
| From `src/components/` or `src/ui/` (per-app) | — | Always `GLOBAL` |
| From `sharedLibPaths` (monorepo libs) | — | Always `GLOBAL` |

> **Cross-app widening:** In a monorepo, if a component named `Button`
> is found in `apps/admin` AND `apps/portal`, its scope jumps to
> `GLOBAL` immediately — regardless of its current scope. Track the
> `app` tag on each registry entry to detect this. The `app` field is
> only used for scope computation; it is NOT written to
> `existingcomponents.json` (the registry format stays flat).

### 2d. Handle agent failures

If an agent fails or times out:

1. Log: `"[FAILED] {batchName} — {error}. Skipping."`
2. Continue processing other agent completions — DO NOT abort
3. Add to `failedBatches` list for the summary
4. Launch next pending agent in the wave slot
5. The registry still has all components from successful agents

---

## Step 3: Verify Registry

> **No separate "build" step needed.** The registry was built
> incrementally in Step 2c. This step validates.

### 3a. Read and validate

1. Read `existingcomponents.json` from disk
2. Count components per type
3. **Validate supportingComponents minimum:**
   - For each MOLECULE: must have ≥ 2 entries (all ATOMs)
   - For each ORGANISM: must have ≥ 2 entries (MOLECULEs and/or ATOMs)
   - For each TEMPLATE: must have ≥ 2 entries (all ORGANISMs)
   - Log violations as warnings
4. **Check dangling references:** verify each name in
   `supportingComponents` exists somewhere in the registry.
   Warn on missing (likely from a failed agent's page)
5. **Check ATOMs have empty supportingComponents:** if an ATOM has
   children, it should be reclassified as MOLECULE

### 3b. Show registry state

**Single-app:**
```
Registry built incrementally ({N} batches completed, {M} failed):

  ATOM:     {N} components
  MOLECULE: {N} components
  ORGANISM: {N} components
  TEMPLATE: {N} components
  Total:    {N} components

  Scope distribution:
    GLOBAL: {N}  |  DOMAIN: {N}  |  PAGE: {N}

  Validation:
    ⚠ {N} components with < 2 supportingComponents (see warnings above)
    ⚠ {N} dangling supportingComponent references
```

**Monorepo:**
```
Registry built incrementally ({N} batches completed, {M} failed):

  ATOM:     {N} components
  MOLECULE: {N} components
  ORGANISM: {N} components
  TEMPLATE: {N} components
  Total:    {N} components

  Scope distribution:
    GLOBAL: {N}  |  DOMAIN: {N}  |  PAGE: {N}
    (Cross-app promoted to GLOBAL: {N})

  Per-app breakdown (scope at discovery):
    admin   → {N} components ({N} GLOBAL, {N} DOMAIN, {N} PAGE)
    portal  → {N} components ({N} GLOBAL, {N} DOMAIN, {N} PAGE)
    libs    → {N} components (all GLOBAL)

  Validation:
    ⚠ {N} components with < 2 supportingComponents (see warnings above)
    ⚠ {N} dangling supportingComponent references
```

---

## Step 3c: Populate Citations

> **Requires a linked project with a code graph.** If `projectUuid`
> is not available, skip this step — citations will be empty.

After validation, populate `citations` on every registry entry by
looking up source files in the code ontology graph.

1. **Collect unique `sourceFile` paths** from all registry entries
2. **Batch-query `Code_Graph_Search`** — one call per unique path:
   ```
   Code_Graph_Search(uuid: PROJECT_UUID, query: "<relative-file-path>")
   ```
3. **Cache results** — map `sourceFile → code-node-id`
4. **Write citations back** to each registry entry:
   ```json
   "citations": [{"type": "code", "reference": "<code-node-id>"}]
   ```
   If no code node found for a `sourceFile` → set `"citations": []`
5. **Write `existingcomponents.json` to disk** with citations populated

> **Why store citations in the registry?** Downstream skills
> (`generate-design-from-ui`) use registry entries directly in design
> payloads. Pre-populating citations here means the design sub-agent
> can use them as-is without re-querying `Code_Graph_Search` for every
> component — saves hundreds of MCP calls on large projects.

---

## Step 4: (Optional) Write to the Design Graph

> **Only if user chose Option 2 in Phase 0c.**

### 4a. Build component payloads

Group components into batches by page. For each page, build a minimal
payload with a placeholder Page wrapper:

```json
{
  "userJourneys": [
    {
      "name": "Component Registry: {PageName}",
      "description": "Auto-generated component inventory for {PageName}",
      "platform": "{OUTCOME_PLATFORM}",
      "flows": [
        {
          "name": "Component Scan: {PageName}",
          "modality": "WEB",
          "platform": "{OUTCOME_PLATFORM}",
          "stepIds": [],
          "pages": [
            {
              "name": "{PageName}",
              "pageType": "DETAIL",
              "platform": "{OUTCOME_PLATFORM}",
              "stepIds": [],
              "citations": [{"type": "code", "reference": "<code-node-id-for-page-file>"}],
              "components": [
                {
                  "name": "ComponentName",
                  "type": "ORGANISM",
                  "platform": "{OUTCOME_PLATFORM}",
                  "description": "...",
                  "designSystemRef": "...",
                  "supportingComponents": ["ChildA", "ChildB"],
                  "actionIds": [],
                  "citations": [{"type": "code", "reference": "<code-node-id-for-component-file>"}]
                }
              ]
            }
          ]
        }
      ]
    }
  ]
}
```

**Per-node citations:** Before building the payload, look up each
page/component source file via `Code_Graph_Search` to get the code
ontology node ID. Attach as `{"type": "code", "reference": "<id>"}`.
Skip if no code node is found — do NOT block the write.

The placeholder UserJourney carries no `scenarioId` (there is no scenario
to link). `{OUTCOME_PLATFORM}` is the platform resolved in the Guard.

> **Note:** These are placeholder containers to get components into
> the graph. When `/breeze:generate-design-from-ui` runs later, its
> `ifExists: "reuse"` creates find these components by `name + platform` —
> they sit on the target Outcome platform — and link them to real
> UserJourneys/Flows/Pages.

### 4b. Write through sync-nodes, one page batch at a time

Write each page payload to `.breeze/components/sync_<page-slug>.json` and send
it with the shared script (foreground, Bash timeout ≥ 300000 ms; the payload
never crosses a tool-call argument):

```bash
RESULT=$(python3 "<pluginRoot>/skills/shared/sync/sync_nodes.py" design ".breeze/components/sync_<page-slug>.json" \
           --project "<projectUuid>" --api-base "<apiBase>")
EXIT=$?
```

The script turns the tree into sync-nodes operations in ONE transaction per
page: every create carries `ifExists: "reuse"`, so a Flow / Page / Component
already in the project with the same `name + platform` is reused (linked,
only its empty fields filled), never duplicated — a component seen on several
pages lands once. Nested `children` become Component→Component links;
`props` / `states` / `slots` are sent as JSON. It dry-runs first, retries
network failures with the same `batchId` (a rerun replays, never writes
twice) and prints ONE JSON line (`status`, `created`, `reused`, `problems`).

| Exit | Action |
|---|---|
| `0` | Page written. Add `created` / `reused` to the run totals. |
| `2` | Refused — `problems[]` names the entry (`index`, `label`, message). Fix that node ONCE (missing `platform` / `type` / `modality`, lowercase enum) and rerun. Still `2` → record the page as failed, continue. |
| `1` | Network or server error after the script's retries → record the page as failed, continue. |

> **No sync back needed.** Reuse is by name + platform, not UUID.
> `existingcomponents.json` is already accurate from the incremental
> writes in Step 2c.

---

## Step 5: Output Summary

```
Component Registry Complete

  Mode:             {single-app | monorepo ({N} apps)}
  Framework(s):     {name(s)}
  Batches:          {N} completed, {M} failed
  Pages scanned:    {N} (+ {M} layout routes, {K} shared dirs/libs)
  Total components: {N}

  By type:
    ATOM:     {N}
    MOLECULE: {N}
    ORGANISM: {N}
    TEMPLATE: {N}

  By scope:
    GLOBAL: {N}  (including {N} promoted via cross-app reuse)
    DOMAIN: {N}
    PAGE:   {N}

  [Monorepo only] Per-app breakdown:
    {appName}: {N} components
    ...
    shared-libs: {N} components (all GLOBAL)

  Validation warnings: {N}
  Written to graph: {yes/no} ({N} created · {N} reused · {N} pages failed)

  Registry: existingcomponents.json ({N} entries)
```

**Failed batches** (if any):

| Batch | Pages | Error |
|---|---|---|
| {id} | {names} | {reason} |

> Failed batches can be retried by running the skill again in
> **merge mode** — the registry on disk already has all components
> from successful batches.

**Next steps:**

- Review validation warnings and fix misclassifications if needed
- Run `/breeze:generate-design-from-ui` — the registry is pre-populated,
  so component reuse will be accurate from the first scenario

---

# REFERENCE

## When to use this skill

| Situation | Use this skill? |
|---|---|
| Before first run of `generate-design-from-ui` | **Yes** — pre-populates registry |
| Component registry is empty or stale | **Yes** — rebuilds from source |
| Want to audit component inventory | **Yes** — registry-only mode |
| Monorepo with multiple frontend apps | **Yes** — detects and scans all apps, cross-app scope widening |
| Need full design graph (UJ/Flow/Page/Component) | **No** — use `generate-design-from-ui` |
| No functional graph exists yet | **Yes** — works from router alone |
| No `.breeze.json` configured | **Yes** — registry-only mode needs no MCP or API key |

## Cost

~**2-4 tool calls per unique page** (read page + read widgets +
follow imports). For 30 pages grouped into ~10 agent batches:
~40-80 calls. Much cheaper than full design generation.
