# Design Ontology — Hierarchy, Linkage & Multi-Parent Model

## Design Graph Hierarchy

```
Design Ontology
├── User Journey  (1:1 with functional Scenario)
│   └── Flow      (a distinct path/way to complete the journey — detected from UI)
│       └── Page   (screens needed to complete the flow — one or many)
│           └── Component (UI elements: atoms, molecules, organisms, templates)
```

### Hierarchy Rules

- **Scenario → UserJourney** — 1:1 mapping, always
- **UserJourney → Flow(s)** — one or many flows per journey, discovered
  from the UI code by grepping for conditional path indicators
  (branching component trees, tab workflows, auth method switches,
  modal-vs-page alternatives). Each flow is multiplied per modality
- **Flow → Page(s)** — one or many pages per flow. A simple flow may
  complete on a single page; a complex flow requires navigating through
  multiple pages in sequence
- **Page → Component(s)** — the actual UI elements that make up the
  page and enable the user to complete the flow

---

## Multi-Parent Reusability

Flows, Pages, and Components support **multi-parent relationships**:

- A **Flow** can be shared across multiple **UserJourneys** via
  `INCLUDES_FLOW` edges + `userJourneyIds[]` array
- A **Page** can be shared across multiple **Flows** via
  `CONTAINS_PAGE` edges + `flowIds[]` array
- A **Component** can be shared across multiple **Pages** via
  `CONTAINS` edges + `pageIds[]` array

### Backend Dedup Mechanism

**The backend deduplicates Flows, Pages and Components by `projectUuid + name + platform` (case-insensitive).**
**UserJourneys are the exception:** each is unique by `projectUuid + scenarioId` (one journey per scenario) and the backend places it — with its Flows, Pages and Components — on its Scenario's **Outcome's** platform.
Re-upserting a scenario updates (and renames, if the name changed) its own UJ; two personas'
same-named scenarios each get their own UJ; a UJ is never moved to another scenario. A UJ
sent without `scenarioId` falls back to matching by name.
When a node with the same name already exists:
1. A new parent relationship edge is created (e.g. `INCLUDES_FLOW`)
2. The new parent ID is appended to the parent ID array
3. New `stepIds`/`actionIds` are appended to existing arrays
4. NO duplicate node is created

This means: **just include the node by name in the payload.** If it
exists, the backend links it. If not, the backend creates it.

### Deletion Behavior (Detach + Orphan Cleanup)

When a parent is deleted, shared children are NOT cascade-deleted:
1. The parent node is deleted (all its edges are detached)
2. The deleted parent's ID is removed from surviving children's arrays
3. Children with zero remaining parent edges are recursively deleted

---

## Functional → Design Linkage

| Design Node | Link Field | Source |
|---|---|---|
| UserJourney | `scenarioId` | Scenario UUID (always required) |
| Flow | `userJourneyIds[]` | Parent UserJourney IDs (multi-parent) |
| Flow | `stepIds[]` | Steps that belong to this path |
| Page | `flowIds[]` | Parent Flow IDs (multi-parent) |
| Page | `stepIds[]` | Steps rendered on this page |
| Component | `pageIds[]` | Parent Page IDs (multi-parent) |
| Component | `actionIds[]` | Actions this component implements |

- **All IDs come from `fetch_steps_actions.py`** (Phase 0b) —
  the script fetches the full step/action tree per scenario via REST
  API. Extract `stepId` and `actionId` UUIDs and wire them into the
  design payload
- **Shared steps** — stepIds can appear on multiple Flows and/or
  Pages simultaneously. The same step can be referenced by multiple
  design nodes.
- **Shared actions** — actionIds can appear on multiple Components
  simultaneously. The same action can be referenced by multiple
  design nodes.
- Every `stepId` and `actionId` MUST appear in at least one design node
- `scenarioId` is ALWAYS required on UserJourney

---

## Entity Field Reference

### UserJourney

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | Yes | Name of the user journey |
| `platform` | string | No | Scope — which product/deployment (e.g. "customer portal"). Set it to the Scenario's Outcome's platform; the backend overrides it with that platform. **Not** part of the UserJourney key (unique by `projectUuid + scenarioId`). Backend normalises to trimmed lowercase. Defaults to "default" |
| `description` | string | No | Description |
| `scenarioId` | string | Yes | Linked functional Scenario ID |
| `citations` | object[] | No | Per-node citations. Merged with top-level citations. Each: `{"type": "document\|exDoc\|figma\|jira\|confluence\|code\|prompt", "name"?, "inputText"?, "reference"?}` |

### Flow

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | Yes | Name of the flow |
| `platform` | string | No | Inherited from parent UserJourney. Part of uniqueness key. Backend normalises to trimmed lowercase |
| `description` | string | No | Description |
| `modality` | string | Yes | `WEB`, `MOBILE`, `TABLET`, `DESKTOP`, `VOICE`, `API`, `KIOSK`, `WATCH`, `TV` |
| `entryPoint` | string | No | Page ID of the starting page |
| `exitPoint` | string | No | Page ID of the ending page |
| `userJourneyIds` | string[] | Yes | Parent UserJourney IDs (multi-parent) |
| `stepIds` | string[] | No | Linked functional Step IDs |

### Page

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | Yes | Name of the page |
| `platform` | string | No | Inherited from parent Flow. Part of uniqueness key. Backend normalises to trimmed lowercase |
| `description` | string | No | Description |
| `pageType` | string | No | `LIST`, `DETAIL`, `FORM`, `DASHBOARD` |
| `routes` | string[] | No | URL path pattern(s) as in the router, absolute, e.g. `/orders/:id`. An update replaces the whole list |
| `requiresAuth` | boolean | No | Requires authentication |
| `allowedRoles` | string[] | No | Roles allowed to access |
| `flowIds` | string[] | Yes | Parent Flow IDs (multi-parent) |
| `stepIds` | string[] | No | Linked functional Step IDs |
| `citations` | object[] | No | Per-node citations. Merged with top-level citations. Each: `{"type": "document\|exDoc\|figma\|jira\|confluence\|code\|prompt", "name"?, "inputText"?, "reference"?}` |

> **Page has NO `actionIds` field.** Actions map to Components only.

### Component

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | Yes | Name of the component |
| `platform` | string | No | Inherited from parent Page. Part of uniqueness key. Backend normalises to trimmed lowercase |
| `type` | string | Yes | `ORGANISM`, `MOLECULE`, `ATOM`, `TEMPLATE` |
| `description` | string | No | Description |
| `designSystemRef` | string | No | Design system reference (metadata, not dedup key) |
| `props` | string | No | JSON string of component properties |
| `states` | string[] | No | Component state definitions |
| `layoutType` | string | No | For TEMPLATEs: `GRID`, `FLEX`, `SIDEBAR`, `FULL` |
| `slots` | string[] | No | Named slot definitions for TEMPLATEs |
| `pageIds` | string[] | Yes | Parent Page IDs (multi-parent) |
| `actionIds` | string[] | No | Linked functional Action IDs |
| `supportingComponents` | string[] | No | Names of child components |
| `citations` | object[] | No | Per-node citations. Merged with top-level citations. Each: `{"type": "document\|exDoc\|figma\|jira\|confluence\|code\|prompt", "name"?, "inputText"?, "reference"?}` |

---

## Flow Rules

A Flow represents a **distinct path/way to complete the journey**,
discovered from the UI code.

**Every UserJourney has at least one Flow.** If no flow-splitting
signals are found in the UI code, create one default Flow.

**Naming:**
- Single flow: `"{Scenario Name}"`
- Multiple flows: `"{Path Description}"`
  (e.g. "Email Registration", "Social Login"). Do NOT add "Flow"
  suffix or modality — the node label and `modality` field already
  convey these.

**Multiply by modalities:**
- Each discovered flow × each selected modality = total flows
- modalities = `[WEB]`, 2 paths → 2 Flows
- modalities = `[WEB, MOBILE]`, 2 paths → 4 Flows

**Step distribution:**
- Each flow gets the stepIds for the steps it covers
- Shared steps can appear in multiple flows' `stepIds[]`

### Pages within a Flow

Each screen the user navigates to within a flow → one Page. **A Page is a route** (or, without a router, a view
that replaces the whole screen).

| Flow complexity | Pages |
|---|---|
| Simple (single screen) | 1 Page |
| Wizard on one route | 1 Page (FORM), one ORGANISM per wizard step |
| Wizard whose steps each have a route | 1 Page per route |
| Navigation sequence | 1 Page per screen |

**Not Pages — components on the page they open on or sit in:**

| Part of a screen | Component |
|---|---|
| Dialog / modal / drawer / sheet / side panel with inputs, a list or details | ORGANISM |
| Tab content, page section, wizard step on one route | ORGANISM |
| Confirmation dialog, message banner | MOLECULE |
| Toast, tooltip, popover, menu | ATOM or MOLECULE |
| Loading and empty states | not a component |

A step done in one of these goes on the page that opens it; its actions link to that component. A popup that opens
as a window of its own (`window.open`, its own URL) is a Page, not a component.

---

## Template Generation Rules

Every Page MUST have a TEMPLATE.

> **Valid `pageType` values:** `LIST`, `DETAIL`, `FORM`, `DASHBOARD`
> (uppercase only — these are the only values the backend accepts).

| `pageType`  | TEMPLATE Name      | `layoutType` |
|-------------|--------------------|--------------| 
| `FORM`      | `FormPageLayout`   | `FLEX`       |
| `LIST`      | `ListPageLayout`   | `FLEX`       |
| `DETAIL`    | `DetailPageLayout` | `FLEX`       |
| `DASHBOARD` | `DashboardLayout`  | `GRID`       |

> **Valid `layoutType` values:** `GRID`, `FLEX`, `SIDEBAR`, `FULL`

**Rules:**
- TEMPLATEs can ONLY contain ORGANISMs
- Define WHERE things go, not WHAT they are
- Named generically (`FormPageLayout`, NOT `PatientRegistrationTemplate`)
- One per layout pattern, reused across pages
- Always `GLOBAL` scope
