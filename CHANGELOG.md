# Changelog

All notable changes to the Breeze AI Claude plugin are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Bump the version in `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`,
`.cursor-plugin/plugin.json` and `.cursor-plugin/marketplace.json`, and add an entry here, in the same commit.

## [Unreleased]

## [3.27.0] — 2026-12-18

### Added
- Design Page nodes carry `routes`: the page's URL path pattern(s) as the router writes them, absolute (`/orders/:id`).
  `design-from-ui-structuring-agent` copies a registry page's `routes` exactly and finds them in the router for new
  pages (reported in `newPages`); never invented, left out when unknown. In update mode it sends `routes` only when it
  knows the full list and it differs (an update replaces the list).
- `update-graph`: a changed / added / removed route path is a mechanical `update` of the Page's `routes`, the Page
  found by its old route; a Page's last route removed is sent as `"routes": null` in an ops file (the backend ignores
  `[]`). `graph_index.py impact --grep` also searches Pages (routes, description, name, any stored form; a term that
  is not a valid regex matches literally, the others stay regexes); `verify` checks list fields of an update too:
  compared as the backend cleans them (order, duplicates, blanks, `routes` caps of 20 entries / 300 chars), a list
  missing after the write or a `routes` sent as `null` still present is reported.

### Changed
- `generate-page-registry`: routes are absolute (child routes joined to their parents' paths) and are written onto
  the design Page; a merge refreshes a kept entry's `routes` and `sourceFile` from the router, keeping id, name, type.
  Kept entries match by `sourceFile` plus an overlapping route (file alone only when one entry uses it); entries that
  render one generic file each keep only their own routes.
- `analyze-design` matches Pages by each entry of `routes` (exact string) instead of `routePath`; new pages from Jira /
  Figma get `routes` only when the source states them.
- `php_design.py` writes absolute routes (`/index.php?module=X&action=Y`) to the Page payload and the page registry.
- `design-ontology.md`, `blocking-gates.md` and `validate-design-graph` document the optional `routes` field.

### Fixed
- `generate-page-registry`: a route renamed in the router on a file that several kept entries share is paired with the
  one entry left unmatched on that file (when exactly one entry and one path are left); otherwise it is listed and
  asked about, never added as a duplicate.
- `update-graph` `verify` fails with `routeClearsIgnored` for a Page "cleared" in a way that clears nothing: `[]` in an
  ops file, or `"routes": null` / `[]` on a design-payload Page (the payload drops null, the backend ignores `[]`). A
  clear goes in an ops file as `"routes": null`.
- `graph_index.py impact --grep`: Scenario, Step, Action and Api text also matches a term as written when its regex
  does not (`/index.php?module=Leads`, where `?` is a quantifier); Pages already did.
- Page finding uses `routes`: `search` answers "which page is at /X" and "what is the URL of page Y" from
  `Get_Design_Nodes_By_Label(label="Page", filters={"routes": …})` instead of description text; `impact-analysis`
  anchors Pages by URL (prompt paths, router hits) and shows a Page's routes in the Endpoint / Page column;
  `generate-spec`'s playbook looks Pages up by route; the design structuring agent in update mode matches an existing
  Page by overlapping `routes` before its name, so a renamed screen keeps its node.

## [3.26.0] — 2026-12-17

### Added
- `/breeze:rebuild-platform`: rebuilds an application (frontend, backend or both) from a Breeze project, page by page.
  For every design page it joins the steps, actions and API contracts of all personas who reach it. The UI runs on mock
  data without a backend; the backend implements the same contracts on the Data Lake schema.
- `skills/rebuild-platform/scripts/build_spec.py` (standard library only): `ingest` checks bulk graph dumps and sizes
  the pages, `emit` writes the page spec, contracts, mock owners and one action-level digest per domain, and `coverage`
  lists contracts that the UI does not bind or the mocks do not handle.

## [3.24.0] — 2026-12-17

### Changed
- Design: a Page is a route (a popup that opens as a window of its own counts as one). Dialogs, modals, drawers,
  sheets, side panels, tabs, sections and the steps of a wizard on one route are no longer extracted as Pages; they are components (an overlay with inputs, a list or details is an
  ORGANISM) on the page that opens them, and the steps done in them go on that page.
- `generate-page-registry` lists overlays in the `overlays` of the page entry that opens them, not as entries of their
  own, under the name the component registry gives the overlay's file, so both registries use one name for it. A merge
  moves overlay entries of older registries into their pages' `overlays`; existing Page nodes for overlays are kept as
  `legacyPage` and named in the summary for clean-up, never deleted.
- `generate-component-registry` recognises the parts of a screen in every framework, not only Angular: dialogs,
  drawers, sheets, side panels, tab contents, page sections and wizard steps on one route are ORGANISMs (tab bars,
  stepper indicators and confirmations MOLECULEs), recorded with `kind` and `openedFrom` (the page that opens them).
  Overlays are attached to the page that opens them and scanned with it, no longer listed as pages, and found by file
  name in React / Vue / Svelte too (`*Dialog.tsx`, `tabs/`, `steps/`, …).
- `design-from-ui-structuring-agent` makes feature-rich overlays ORGANISMs on the parent page and reports overlays
  missing from the registry as `newOverlays`.
- `design-ontology.md`: a wizard on one route is one FORM page with an ORGANISM per step.

- The component and page registries are compulsory and part of design generation: `generate-design-from-ui` builds
  them itself (new Phase 0d — component registry first, then page registry; built when missing, refreshed in merge
  mode when the UI changed or the file predates 3.24.0, rebuilt when on the wrong platform) instead of stopping and
  asking for them. `--no-page-registry` is removed. `update-graph` refreshes both before its design step and passes
  them to the agent; `onboard-project` P7 no longer runs them as a separate step. `design-from-ui-structuring-agent`
  refuses to design without them (`FAIL_NO_REGISTRY`) instead of classifying from scratch.
- `update-graph`, `analyze-design` and `impact-analysis` follow the same rule: a new dialog, drawer, side panel, tab or
  wizard step is a new component on its page, never a new Page; `update-graph` names existing overlay Pages in its
  report without changing them.

### Added
- `/breeze:repair-overlay-pages`: fixes existing graphs where overlays were saved as Pages. Each becomes a component
  on the page that opens it; the parent page joins every flow the overlay was on and gets its steps, components move
  to it, actions go to the overlay component, then the overlay page is deleted (one sync-nodes transaction per page).
  Parents come from the code (registries, code graph) then the flows, per flow (shared dialogs split by flow);
  unclear pages are listed, never guessed. `overlay_repair.py plan` tags every before → after case and lists every
  touched scenario before → after; `verify` checks no step, component, action or flow was lost. Warns about
  components already on no page (the backend prunes them on any Page delete); `--pages-per-batch` groups pages per
  request. 21 tests.
- `validate-design-graph`: `overlay_pages` (P1) flags Pages that are really a dialog, drawer, side panel, tab, section
  or wizard step, from their cited code file, the page and component registries (new optional `--page-registry` /
  `--component-registry` flags), their name, a file shared with another Page, and their description. Each finding has a
  confidence (high / medium / low), its signals and a suggested parent page; Pages the page registry lists as routes
  are exempt. The skill's fix step converts a confirmed one into an ORGANISM on its parent page.

## [3.23.0] — 2026-12-16

### Added
- `/breeze:generate-functional-from-php` and `breeze:php-monolith-flow-structuring-agent`: both halves of the functional
  graph for server-rendered PHP applications, with full support for SuiteCRM / SugarCRM CE. Scripts read fields, related
  lists, actions and hooks from the module metadata, draft the framework's common flows, and validate and write the result.
- `php_design.py`: design graph for the same applications from the finished human payloads, without an agent per outcome.
- `php_vardefs_to_ddl.py`: approximate DDL from vardefs for `/breeze:generate-architecture`.
- onboard-project routes PHP monoliths to the new skill.

### Fixed
- `join.py` dropped the query string, so every URL of a PHP front controller (`index.php?module=…&action=…`,
  `?entryPoint=…`) counted as the same route. The parameters that pick the handler are now part of the key.
- `sync_nodes.py` and `join.py` keep one connection open, and retry a dropped connect after 3 seconds. On a network that
  dropped about half of all new connections, a functional write went from over 10 minutes to about 45 seconds.

## [3.22.0] — 2026-12-16

### Changed
- onboard-documents: `docs_plan.py check` plans `design` with every `functional` document (and binary files), not only
  when the text has four or more different UI words. On a 192-ticket project that rule picked 5 tickets, 4 of them among
  the 144 that have scenarios a person performs. System and External System scenarios still get no design.

### Added
- onboard-documents: `docs_plan.py show` warns about documents that are about to run without design, including plans made
  by an earlier version.
- onboard-documents: the audit (Step 6) and report (Step 8) cover human scenarios without design. Re-running a document
  doesn't add design to scenarios that exist, so the fix is `/breeze:analyze-design --write`.

## [3.21.0] — 2026-12-10

### Added
- `graph_index.py verify`: after the writes, compares the run's index with a fresh export and the payloads sent —
  deleted nodes still present, updated fields that differ from the last value sent, and new steps / actions of a
  designed scenario that no Flow / Page / Component links. `/breeze:update-graph` Phase 6 runs it instead of
  re-reading scenarios by hand.
- `graph_index.py export --labels` exports only some labels (e.g. the new step / action ids after a functional
  write, or the touched labels for `verify`) instead of the whole graph.
- update-graph Phase 4: one payload per persona; mechanical text edits and deletes as `ops` files without an agent,
  stacked in merge order when two units edit the same node; the design step after the functional write with
  `SCENARIOS_FILE` / `EXISTING_DESIGN` / `DESIGN_CHANGES`.
- design-from-ui-structuring-agent update mode reads `SCENARIOS_FILE` instead of `fetch_steps_actions.py`, which
  returns only scenarios without design.

### Fixed
- `graph_index.py export` includes EventTopic (architecture); it was missing from the index.
- sync_nodes.py docs: an `update` op's `links` are added (server fix of 2026-12-10); `move` needs `unlink`.

## [3.20.0] — 2026-12-10

### Added
- `/breeze:update-graph` Phase 0 reads the project's freshness through MCP: `ontologyUpdatedAt` per ontology
  (`Call_Get_Project_Details_`) and each repo's `commitId` / `ontologyCommitId` (`Call_List_Repositories_`).
  `--from last` now starts from the server's `ontologyCommitId`, then `state.json`, then `ontologyUpdatedAt`
  (time-based, said so), and only then asks — a run on a new machine no longer starts blind.
- The skill re-syncs a code graph that is behind `head` itself, through MCP `Manage_Repository action="retry"`,
  and waits for `active` at `head` before regenerating that repo (git-only phases run meanwhile).
- After a repo's units are written for every ontology the project has, the skill moves the repo's
  `ontologyCommitId` to `head` (`graph_index.py ontology-commit` → `PATCH /code-ontology/<id>/ontology-commit`;
  no MCP tool sets it). A partial run (some ontologies) leaves it and records progress in `state.json`.
- `graph_index.py repos`: REST fallback for an older MCP server whose repo list has no `ontologyCommitId`.
- A key check before the first REST call: a `.breeze.json` key from another deployment answers 401 there.
- `head` is `origin/<gitBranch>`; the user's checkout (feature branch, uncommitted work) is never switched — the
  agents read a `git archive` of `head`.

### Fixed
- `graph_index.py export --ontologies schema` crashed (`KeyError: 'schema'`) although the skill offered it. It now
  pages the DDL / ES / NoSQL / graph-DB nodes of every DataLake (`/db-ontology/<dataLakeId>/<label>`).
- `graph_index.py` paging stopped after the first page when a server caps `limit` below the 1000 asked for; it now
  ends on an empty, shorter or repeated page.
- `sync_nodes.get` reported every HTTP error as status 0, so a 401 / 403 / 404 was retried like a network error
  (5 tries with back-off) before failing. It now returns the real status.

## [3.19.1] — 2026-12-10

### Changed
- `/breeze:onboard-documents --autonomous` now starts the runs with `auto_apply=true`: an autonomous run has
  nobody to approve each run in the Breeze UI, and later documents build on the nodes earlier ones applied.
  The new `--review` flag keeps the runs in review. Interactive runs still ask, and default to `false`.

## [3.19.0] — 2026-12-09

### Added
- `/breeze:generate-functional-from-salesforce`: functional, architecture and design-registry generation for a
  Salesforce org (SFDX `force-app/` or mdapi `unpackaged/` metadata), also for a small `force-app/` inside a
  bigger repo. Scripts (stdlib Python):
  - `sf_inventory.py` — deterministic inventory of Apex, triggers, LWC, Aura, FlexiPages, apps, tabs, Flows,
    Agentforce agents (planner bundles, or the latest `aiAgentDefinitionVersions` when a bundle is missing),
    VF pages, named credentials, email services, sites, permission sets, profiles, objects and custom metadata;
    linked into entry points (human / system) with their placement and reachable Apex. Test classes are never
    callers.
  - `sf_plan.py` — persona evidence (apps, pages, agent audience, the permission sets / profiles granting each
    surface's Apex, admin-only flags) and draft run groups.
  - `sf_brief.py` — the per-run brief for the new `salesforce-flow-structuring-agent`, from one `sf-config.json`.
  - `sf_join_check.py` — every Apex seam a person uses has a System half that receives it, per platform.
  - `sf_architecture.py` — the 8-layer architecture (`ops.json` for sync-nodes) and a DDL per org (custom,
    custom-metadata and big objects + used standard objects; lookups / master-detail as named foreign keys)
    for the DataLake schema ingest.
  - `sf_design_registry.py` — `existingpages` / `existingcomponents` registries for generate-design-from-ui
    (Lightning pages, LWC tabs, utility panels, screen-Flow screens, agent panels / chat windows; LWC,
    Lightning base components, Flow screen fields, agent conversation pieces).
- `agents/salesforce-flow-structuring-agent.md`: traces one Salesforce entry point end to end (markup →
  `@AuraEnabled` / `@InvocableMethod` Apex → SOQL / DML / callouts / events / Flows) and writes both halves
  under one Outcome through sync-nodes; join key `Class/method`.
- References: `salesforce-mapping.md` (entry points, personas, outcomes, layers, boundaries, export gaps) and
  `salesforce-design.md` (notes for design sub-agents).

### Changed
- onboard-project P2: routing row for Salesforce units. Functional skills' router tables list the new skill.
- onboard-repository ignore catalog: Salesforce `customMetadata/*.md` records are XML, never excluded with
  `**/*.md`; which Salesforce folders to keep.
- Shared validator: human persona names may contain business phrases such as "Service Manager" or
  "Customer Service Representative" (`allowed_persona_phrases` in `verbs.json`); "Service Worker" still fails.

## [3.18.0] — 2026-12-08

### Added
- `/breeze:update-graph`: one skill that keeps the graphs in step with code changes, replacing
  `update-functional-from-diff` and `update-design-from-diff`, which are removed (use
  `/breeze:update-graph --ontologies functional` or `--ontologies design` for the same scope).
  `--from <PR#|base..head|since:<date>|last>`, `--ontologies functional,design,architecture,schema` to update only
  some, `--dry-run`, `--autonomous`, `--prune`. Per unit (one PR, or one range): exports the project's graph
  index, maps changed files to the nodes that cite them (`scripts/graph_index.py impact`; shared files flagged,
  `--grep` finds nodes that name a renamed / removed identifier), re-runs the same flow / design agents in
  `MODE: update` on the existing subtree (ids kept, only changed fields sent), shows a dry-run plan, then writes one
  sync-nodes batch per unit per ontology and verifies. Tested on backend PRs #970/#969/#971: 5 updated + 4 created,
  a correct skip, and 81 text updates.
- `skills/shared/functional/update-mode.md`: the update-mode rules all flow agents and the design agent follow.

### Changed
- Every remaining graph-writing skill and agent writes through sync-nodes: Web Forms (one payload for both
  halves), Razor and metadata agents; `detect-personas`, `detect-personas-monorepo`,
  `generate-component-registry`; the `--write` modes of `analyze-functional`, `analyze-design`,
  `analyze-architecture`; the fixes of `validate-functional-graph` and `validate-design-graph` (merges = `move` +
  `delete`). Outcome merging in reconciliation still uses MCP `Merge_Functional_Nodes`.
- `sync_nodes.py`: update payloads (`id` = update, `"_context": true` = untouched anchor, root `deletes` and
  `extraOps`); the result line gives `byOp` counts, and `created` counts only new nodes.
- `validate.py`: detects an update payload and checks only its changed and new nodes.
- Design generation needs both registries. `generate-page-registry` now also lists dialogs, drawers and panels
  that hold their own form, list or details (one entry per screen); `generate-design-from-ui` stops without a
  page registry, and its sub-agents copy registry page names and types exactly (screens missing from it come
  back as `newPages`). Page reconciliation also merges pages that cite the same file.
- `generate-component-registry` writes only the registry file: the backend refuses components outside a
  UserJourney linked to a scenario, so the design run creates them. Registry citations are `<repo>/<path>`.

### Fixed
- `sync_nodes.py design`: a page shared by two flows, or a component on two pages, is sent as one create with all
  its parent links (the server refused the second create of the same name in a batch).
- `fetch_steps_actions.py`: reads steps from `childrenTree.children`; it returned no steps on the current backend.

## [3.16.0] — 2026-12-08

### Added
- EventTopic in the architecture skills (BREEZEAI-727). `EventQueue` is now the **broker** (Amazon SQS, a Kafka
  cluster, RabbitMQ, SNS, an EventBridge bus, Pub/Sub…) and each topic / queue / exchange / stream in it is an
  `EventTopic` child with its message contract (`kind`, `role`, `format`, `payload`, `headers`, `ordering`,
  `partitionKey`, `delivery`, `retentionHours`, `deadLetter`, `routesTo`, `options`). Needs the EventTopic backend and
  MCP changes (`event_queue_id` on `Create_Architecture_Node` / `Get_Architecture_Nodes_By_Label`).
  - `generate-architecture`: one EventQueue per broker, never one per queue; dead-letter queues become topics with
    `role: dead_letter` and the main topic's `deadLetter`. IaC mapping for SQS (redrive policy, FIFO, retention),
    SNS (subscriptions → `routesTo`), Kafka / MSK / Strimzi, Kinesis, RabbitMQ (bindings → `routesTo`), EventBridge
    rules, Pub/Sub, Service Bus and Event Hubs. Code discovery takes topic names from publisher / consumer code and
    `payload` from message DTOs or schema files. Topics are committed right after their EventQueue with
    `event_queue_id`, and checked against `topicCount`.
  - `analyze-architecture`, `impact-analysis`: async messaging is resolved to the specific topics, with impact on
    payload / header fields, ordering and dead-letter handling; new topics are proposed under the right broker.
  - `search`: routes "which queue / topic carries X" and "what's in topic Y" to EventTopic.
- Projects with the old flat shape (one EventQueue per queue) are read as they are and never converted
  automatically; new topics go under a broker node only if one exists, otherwise the skills ask.

## [3.15.0] — 2026-12-06

### Added
- `onboard-documents` (new skill): builds the graphs from requirement documents taken from any source — a local
  folder, a Confluence space or page tree, a Jira epic or JQL, Drive, SharePoint, URLs, or anything an MCP server
  reads. Each item is fetched as Markdown with a link back to its source; `scripts/docs_plan.py` gives readiness hints
  (advice only, nothing blocks, grouped by kind) (acceptance criteria, explicit values, tables without columns, name patterns such as
  `dlq:<consumer>` or `rpt_*`, size, summary documents, near-duplicates), plans the order, graphs per document,
  exclusions and splits, and keeps a resumable plan in `.breeze/documents/plan.json`. Then it uploads
  (`Manage_Document`), starts one run per document (`Manage_Document_Runs`), polls and retries, audits the result
  (empty tables, pattern names, duplicates, uncited graphs) and re-runs only the gaps. On the reference set (193
  insurance tickets) the check catches every document that lost columns or values in a run without it.

### Changed
- Document tools renamed in every skill, to match the Breeze MCP server: `Documents` → `Search_Documents`,
  `Upload_Document` → `Manage_Document` (`action="upload"`), `Get_Document_Status` → `List_Documents`. The old
  names keep working for one release.
- `onboard-project` P1b sends documents to `/breeze:onboard-documents` (with `--upload-only` when they should only be
  searchable).

## [3.14.1] — 2026-12-01

### Fixed
- `onboard-repository` local mode no longer installs the parser from `git+https://github.com/accionlabs/breezeai-cog`.
  That repo is now private, so the command failed or opened a GitHub login. It now installs the compiled builds
  published on `accionlabs/breezeai-cog-releases`, with one command for every platform (Linux x86_64 / arm64,
  macOS Apple silicon / Intel, Windows x64, WSL):
  `uvx --python 3.12 --index https://accionlabs.github.io/breezeai-cog-releases/simple breezeai-cog@latest …`.
  `--index` (not `--find-links`) means `breezeai-cog` is only ever taken from that index, never from PyPI; `@latest`
  picks up each new release with no plugin change. Prerequisites are now `uv` only (no Python install, git or
  compiler) (BREEZEAI-1686).
- Cursor plugin manifests (`.cursor-plugin/`) were still at 3.12.1; they now match (3.14.1).

## [3.14.0] — 2026-11-28

### Added
- `generate-spec` (new skill): helps analysts and product owners turn a requirement into an accurate,
  development-ready ticket, grounded in the actual system. Refines an existing Jira ticket (key or URL) or drafts from
  text / a document; runs `analyze-functional`, `analyze-design` and `analyze-architecture` in report mode plus the
  code and data checks from `impact-analysis`, and merges them into one report (personas, reuse, gaps, conflicts,
  terminology, dependencies, open questions); works through them with the analyst; then writes the ticket in a fixed
  template (`references/ticket-template.md`) that Scope Analysis and `/breeze:generate-code <KEY>` consume. Jira
  writes only on explicit confirmation, with the original description kept verbatim. It never writes to the graph.
  It starts by checking what the project's graph holds (repos and sync state, persona halves, empty layers) and
  builds a **feature presence matrix**: every capability gets a verdict (exists, partly exists, in code but not
  documented, documented but not built, not found, can't tell) with evidence or the places searched. A search
  playbook (`references/graph-search-playbook.md`) covers exact-text confirmation of absence, the human/System halves
  joined on the API url, cross-repo limits of the call graph, platforms and persona aliases. The template has
  variants for Story, Task, Bug, Epic and Spike, and a Definition of Ready checklist.
- `generate-code`: **ticket mode** (Workflow T). Given a ticket key or Jira URL, the skill reads the ticket's
  saved Scope Analysis (`GET /ticket-items`, `ontologyData`) and implements the change from it: functional
  nodes give the behaviour, architecture nodes the service, code nodes the exact files (`new` / `update` /
  `existing` / `delete`), `crossOntologyTrace` which file implements which action. It shows a plan, works
  in the existing repository and stack, edits only files in the scope (asking before any file outside it,
  which Merge Validation would flag), writes tests for the scope's scenarios, and names the branch and
  commits after the ticket. With no saved scope it offers to re-trigger Scope Analysis from Jira or to fall
  back to Workflow A on the ticket text. Needs the Breeze API key (`CLAUDE.md` lists it as a REST consumer).
- `skills/shared/analysis-modes.md`: the report / write contract and the layer-report format shared by the three
  `analyze-*` skills.

### Changed
- `analyze-functional`, `analyze-design`, `analyze-architecture` now default to **report mode**: they analyse their
  layer and return a layer report, writing nothing. Saving to the graph (and Jira write-back) needs **write mode** —
  `--write`, or an explicit request to save. On a live system the graph should describe what is built; KG Sync updates
  it after the merge.
- `analyze-functional`: Step 2.5 layer report; description and triggers rewritten (the "impact of this change"
  trigger belongs to `impact-analysis`). Citations use `Create_Master_Citation` (or `Call_Create_Citation_Functional_`
  on older deployments) or inline `citations`, linked with `citation_ids` — it called `Call_Create_Citation_`, which
  does not exist, and spelt the field two ways.
- `analyze-design`: report mode does not hard-stop when no scenario exists yet (that is new work); Step 2.5 layer
  report; fixed `Update_Functional_Node` → `Call_Update_Functional_Node_`; fixed resource links that pointed at the
  removed `generate-design/` folder.
- `analyze-architecture`: reads the architecture graph per layer with `Get_Architecture_Nodes_By_Label`
  (`limit=100`, paged) instead of `Get_All_architecture_Graph`, which overflows on populated projects; `--jira` alone
  no longer writes to Jira.
- **Renamed** `generate-spec` → `generate-docs`: it documents the existing system (an FRD from the functional graph),
  it does not write specs to build from. The name `generate-spec` now belongs to the new ticket skill above. Anyone
  invoking `/breeze:generate-spec` for an FRD should use `/breeze:generate-docs`.
- Routing rules and README: the new-feature flow is `generate-spec` → Scope Analysis → `generate-code <KEY>`;
  greenfield document capture is `analyze-functional --write`.

- `onboard-repository`: the supported-language list was a year old (C#, Java, Python, TS/JS, VB) and told the agent to
  flag Go, PHP, Ruby and C/C++ repos as unsupported. It now lists the 15 languages the parser handles today and points
  at `breezeai-cog capabilities` as the source of truth.

### Removed
- `update-functional-graph`. It overlapped `analyze-functional --write` (requirements and documents → functional
  graph) and the `generate-functional-from-*` / `update-functional-from-diff` skills (code). Its references now point
  at `analyze-functional --write`, and `update-functional-from-diff` takes its rules from
  `shared/functional-graph-rules.md`.
- `deprecated-cluster-pipeline` (retired v1 pipeline, kept only to resume historical runs) and its references in
  `CLAUDE.md`, the README, the skills tree document and `scripts/pre-init-check.sh`.

## [3.13.1] — 2026-11-16

### Fixed
- `generate-design-from-ui`: design nodes go on the **Outcome's** platform (BREEZEAI-1537). Step 3a pages through all
  of a persona's outcomes (the MCP tool returns 10 per page), keeps each outcome's canonical platform, and designs
  only outcomes on `designGraph.platform.id` — the others are listed as "Blocked (other platform)". With no platform
  configured, a run whose outcomes span several platforms stops and asks for one config per platform. `{{platform}}`
  is now the Outcome's platform (written on every node); `{{platform_id}}` stays the config slug for registries and
  output dirs. The checkpoint stores each outcome's platform (re-fetched on resume when missing), and Step 4
  reconciliation groups by node platform.
- `update-design-from-diff`: skips outcomes on another platform and sends the scenario's Outcome platform on the
  UserJourney; same legacy-config offer and registry platform check as `generate-design-from-ui`.
- `validate-design-graph`: duplicate-journey check groups by `scenarioId` alone (one journey per scenario, any
  platform) over the unfiltered journeys, one entry per journey id; new checks for a journey not on its Outcome's
  platform and a Flow/Page/Component not on the platform of the journey above it; platforms compared canonically.
  Findings that touch only another app's journeys (`APP_SUFFIX`) are listed under `otherPlatforms` and not counted.
  The functional graph is paged past its 10-persona default. Findings point at the admin scenario-link repair
  endpoint.

### Changed
- Docs (`design-ontology.md`, `reusability.md`, `pitfalls.md`, `mcp-tools.md`, the structuring agent,
  `generate-component-registry`, `analyze-design`): a UserJourney is unique by `projectUuid + scenarioId` and sits,
  with its Flows, Pages and Components, on its Scenario's Outcome's platform. The design target platform is
  `functionalGraph.platform`, then `designGraph.platform.id` — the value the functional skills wrote on the Outcomes.
- `generate-design-from-ui` pre-scans every allowed persona's outcome list (Step 2a-bis) and settles the platform
  before writing anything.

### Upgrade notes
- Needs the backend from breezeai-backend#893 (Outcome `platform` in the functional graph, the repair endpoint, and
  journeys that follow an Outcome platform edit), and a graph without the old `(projectUuid, nameKey)`
  unique keys on Flow/Page/Component.
- A `.breeze.json` whose `designGraph.platform.id` (e.g. `source-web`) is not the Outcomes' platform: when all
  outcomes are on one platform, the skill offers it (auto mode takes it) and saves `functionalGraph.platform`;
  otherwise it stops with the platforms found. Prefer editing the Outcomes' platform in Breeze — the backend moves
  their journeys with it — or set `functionalGraph.platform`. Changing `designGraph.platform.id` renames the output
  dir, checkpoint and registry files. Resuming a checkpoint after the config changed asks which platform to use.
- Registries from `generate-component-registry` / `generate-page-registry` built before this version sit on
  `designGraph.platform.id`; the skill now stops when they are not on the run's platform. Re-run both registry
  skills.
- Projects with duplicate journeys or nodes on the wrong platform: a system admin runs
  `POST /design-ontology-graph/{uuid}/user-journeys/repair-scenario-links`, then `validate-design-graph`.

## [3.13.0] — 2026-11-01

### Added
- `onboard-project` skill: end-to-end onboarding orchestrator. Plans a workspace (`.breeze/plan.json` + `plan.log.jsonl`),
  onboards the code graph, classifies units (SPA, service, Web Forms, MVC, metadata, shared library, schema, infra,
  unsupported), routes each to its skill, and runs personas → functional → join + validate → design, with architecture
  in parallel. Resumes from the first unfinished step after a stop or stall; checks persona descriptions, duplicate
  outcomes and design flags between steps.
- `onboard-project` interactive vs `--autonomous` modes with approval gates G1–G7 (repos, ignore patterns, git
  integration + token collection without pasting tokens, units, personas, functional validation, design
  validation); `scripts/plan.py` (single writer of the plan, atomic, logged) and `scripts/join.py` (live-graph
  UI ↔ System join: method + path, verb-agnostic MVC actions, NO HANDLER code findings). Learned from an autonomous
  end-to-end HotDocs run: run groups, `job` unit type for console/worker programs, MVC classification signals,
  canonical `/<app>/<controller>/<action>` URLs for multi-app solutions, working copies under `.breeze/src/`,
  per-group output dirs, sub-agent-type preflight with general-purpose fallback, design exclusions from validation,
  optional document upload (P1b), `.breeze/report.md`.
- `onboard-repository/scripts/git_onboard.py` (`preview` shows what built-ins + patterns exclude; `--token-file`): discover GitHub orgs / GitLab groups, fetch file lists for ignore
  proposals, connect repos via `POST /code-ontology/generate-from-git`, poll `GET /code-ontology` status, and retry
  errored / stalled ingests via `POST /code-ontology/sync/:id` (a 409 means the ingest is still alive). State in
  `.breeze/onboarding/repos.json`, events in `log.jsonl`.
- `generate-page-registry` skill: scans the router, names each page (no "Page" suffix) and types it LIST / DETAIL /
  FORM / DASHBOARD, and writes `existingpages.json` keyed `name|pageType|modality` for `generate-design-from-ui`.
  Scans every route, or only the screens of an outcome or chosen scenarios; merge mode keeps node IDs; citations
  from the code graph when a project is linked.

### Changed
- `onboard-repository` rewritten: git link (server-side sync, ignore patterns stored per repo) is the default mode,
  local COG runs remain; accepts one repo, a list, an org / group or a monorepo; triage for large estates; one ignore
  proposal per batch; template-capture check for UI repos; status polling, retries and a light audit after ingest;
  resumable state. Docs no longer require `--capture-statements` (on by default in COG).
- `code-ontology-audit-check`: templates are indexed when captured; check ingest status before auditing.
- README pipeline and `breeze-skill-routing` point brownfield onboarding at `onboard-project`.

### Removed
- `update-repo-ignore` skill — its catalogue is now `onboard-repository/references/ignore-catalog.md`, applied on
  every onboarding (it was never called by any other skill).

## [3.12.1] — 2026-10-29

### Changed
- `generate-functional-from-backend` sets `platform` on every Outcome like the UI skills: `functionalGraph.platform`,
  else `designGraph.platform.id`, else a name confirmed once (suggesting the repo name, or the UI it serves) and saved
  to `.breeze.json`, so UI and backend runs on one application share it. It no longer falls back to `"default"`.

## [3.12.0] — 2026-10-29

### Changed
- UserJourneys are keyed by `projectUuid + scenarioId + platform` to match the backend (BREEZEAI-1436): two personas'
  same-named scenarios each keep their own UJ. `generate-design-from-ui`, `update-design-from-diff` and the
  design-from-ui agent drop the `"{Scenario} for {Persona}"` naming workaround and describe the new dedup rule.
- `generate-functional-from-ui` and `generate-functional-from-aspnet-webforms` set `platform` on every Outcome to the
  UI application's platform name: `functionalGraph.platform`, else `designGraph.platform.id`, else the app's name,
  confirmed once and saved to `.breeze.json`. They no longer fall back to `"default"`.

### Fixed
- `validate-design-graph` no longer flags same-named UJs of different personas as duplicates, and its duplicate-scenarioId
  check groups by `(scenarioId, platform)`, so one scenario designed on two platforms is no longer a P0.

## [3.11.0] — 2026-10-22

### Changed
- Skills use the four consolidated Data Lake schema MCP tools (BREEZEAI-1279): `Get_DataLake_Schema_Nodes`,
  `Create_DataLake_Schema_Node`, `Update_DataLake_Schema_Node`, `Delete_DataLake_Schema_Node`. They replace the 26
  per-entity tools (`Create_DB_Schema_*`, `Get_DB_Schema_Nodes_By_Label`, `Get_ES_Nodes_By_Label`,
  `List_NoSQL_Collections`, the ES / NoSQL create-update-delete tools). Labels are the graph labels (`DDLTable`,
  `DDLColumn`, `ESIndex`, `NoSQLCollection`, …); `parent_id` narrows a listing to one table, ES index or collection.
  Needs breezeai-mcp-backend with BREEZEAI-1279 deployed.
- Design reads use `Get_Design_Nodes_By_Label`, which replaces `Get_all_Design_By_Label` and `Get_Design_Nodes_by_Ids`
  (fetch by id with `filters={"id": {"$in": [...]}}`); `design-from-ui-structuring-agent`'s tool list is updated.
- MCP tool cleanup in the same release: `Create_Master_Citation` replaces the deprecated
  `Call_Create_Citation_Functional_`, the old citation aliases and `Get_Code_File_Details` are removed. No skill used them.

## [3.10.2] — 2026-10-15

### Changed
- `impact-analysis` Step 2.3 maps the top hits' files with `Get_Code_Nodes_By_Label(children=false)` (names and line
  ranges, no bodies) and keeps `children=true` for the 1–3 pinpointed Functions/Classes. It now says to always pass
  `children` explicitly and what each value returns. On a large C# file the lean map was 22 KB against 5.1 MB.

### Fixed
- `impact-analysis` no longer tells the model to fall back to `embedText` on code nodes, which the API does not return.

## [3.10.1] — 2026-10-15

### Changed
- `breeze-plugin-skills.qmd`: the skills overview names `Get_Code_Nodes_By_Label` instead of the retired File-only
  `Get_Code_File_Details` (tool table, routing notes, architecture walkthrough). BREEZEAI-363.

## [3.10.0] — 2026-09-28

`impact-analysis` and `search` brought up to date with the Breeze MCP tools, checked against a live project (BreezeAI_V1)
and graded on four tickets. `generate-architecture` reads the new DataLake `schemaSummary`.

### Added
- **Exact-text sweep** (`impact-analysis`, `search`): `Get_Functional_Nodes_By_Label(label="Action",
  filters={"embedText": {"$containsi": "<noun>"}})` finds every action that names a field, screen or entity, with its full
  ancestry. Count first (`limit=1`), fetch only when 60 or fewer; narrow by persona with a `$regexi` on the same field;
  count again after narrowing and fall back to scenario names.
- **Design coverage lookup:** `Get_all_Design_By_Label` filtered by `stepIds` / `actionIds` finds the page, flow or
  component that already covers a step or action; stops after a few empty lookups.
- **DataLake `schemaSummary` / `schemaTools`** (backend #745): read before any schema lookup — skip lakes with `{}`, pick
  the tool by family, answer "which stores have schema and how big" in one call. `generate-architecture` checks the target
  lake is empty before ingesting and verifies table / column totals from it.
- **Elasticsearch and NoSQL stores:** `Get_ES_Nodes_By_Label` (`es-index` / `es-field` / `es-alias`) and
  `List_NoSQL_Collections`, where only relational schema was covered before.

### Fixed
- **Data Layer section never produced** (`impact-analysis`): Stage 1 searched `DDLColumn` / `DDLConstraint` / `DDLIndex`,
  which have no embedding and are refused, so it always fell under the 3-hit gate. It now lists with
  `Get_DB_Schema_Nodes_By_Label` by name; the gate is "matched at least one table or column" everywhere; every Stage 1
  table gets its columns listed (tables carry no `ddlText`); an empty DataLake `pattern` counts as application-owned.
- **Search routing** (`search`): column / constraint / index / sequence questions went to unsearchable labels; routes are
  found in `Function.decorators`, not Statement text; single-layer questions no longer fan out to all five layers.
- `Get_Architecture_Nodes_By_Label` is called with `limit=100` (the default page is 10 and cuts layers off silently).
- A failed `Call_List_Repositories_` no longer stalls a run: repo ids come from `Code_Graph_Search` hits.

## [3.9.0] — 2026-07-29

Metadata pass: three silent-failure modes found while regenerating a ~100-repo Vert.x/MAPL tree.
Each produced a *clean-looking* run that had quietly skipped real content. All changes are confined
to `generate-functional-from-metadata` and its two agents; `skills/shared/functional/` is untouched.

### Fixed
- **`MAPLD03` is not a role code.** `references/rules.md` documented it as the persona seed. It
  actually holds the entry/control handler name (`StartControl`, `SS01`, `DF01`, `WD01`), and the
  same value recurs across apps owned by different business roles. The discovery agent could not map
  it, fell back to inferring the persona from repo name and title — reasonable — but stamped the
  result `confidence: "mapped"`. Because the confirmation gate keys off non-`mapped`, `humanRawRole`
  came back **0** and **every persona shipped unreviewed** on a 326-app run. `"mapped"` now means
  *"read from an authoritative role source"* only; inference is `"inferred"` and carries its
  evidence, so the gate actually fires.
- **`field-coverage` could pass vacuously at 0/0.** Enumeration read `MFID`/`MFLT`/`CRUD` only, so
  modules declaring labels solely in **`MCAP`** (custom-HTML screens with no `MFID`) produced an
  empty `declaredFields[]` and the 100%-capture "hard gate" succeeded having checked nothing.
  `MCAP` is now a field source, and an app with screens but zero declared fields must be reported
  rather than accepted. *(The soft-pass in shared `validate.py` is correct generically and was
  deliberately left alone — the fix is to populate its input.)*
- **`GoApplication` was unmapped and silently dropped.** A high-frequency verb — in the reference
  tree it outnumbered `ShowScreen` — with no row in the verb table, so every cross-application
  hand-off was lost and each application became an island.

- **Entry points were derived from `MAPL` alone, which is incomplete.** Modules register EventBus
  addresses the browser calls directly that no `MAPLQ` step declares — `<module>/validation`,
  `<module>/resources`, `pippen/*/formal`. Verified end-to-end in a real module: `main.js` calls
  `/services/validate/<module>/validation`, which runs `D1Validator` ("numeric, exactly 8 digits,
  valid calendar date, else MSG70001"), and **none of it reached the graph**. Discovery now
  reconciles declared (MAPL) against exposed (code) and called (JS), and records the difference in
  `undeclaredEntryPoints[]` for the per-app agent to model. For a financial app this was a
  correctness defect, not a depth preference.
- **Reading stopped at the MAPL targets.** Those handlers are the spine; the rules live one
  reference hop further. Measured on a real module: **11 of 65 app-package classes read (17%)**,
  with every validator, service and component class missed — even though `Validation.java`, which
  *was* read, imports them by name. Phase 1 now follows same-repo `app/**` imports to depth 2.
- **Screen templates were never read** — 38 HTML templates per repo, 0 opened. `MSCR`/`MFID`/`MCAP`
  give codes and labels; only the template shows which fields render, in what widget, and whether
  they are editable.
- **Shared `submodules/` was neither read nor excluded.** It is copied verbatim into 60+ repos
  (identical bytes), so per-app reading is 60× waste — but it is not behaviour-free:
  `CustomFormal_BTN_Verify_base` hides the approve/reject pair for roles `040`/`060`, the only role
  branch in the entire application layer, and every per-app run missed it. Now analysed **once** by
  the parent into `shared-framework-brief.md` and injected into every agent.

### Added
- `GoApplication` verb mapping: a terminal `Continue to <capability>` action, `@param` targets
  resolved via the newly documented `MAPLP`, unresolved targets marked rather than invented, and
  every hand-off recorded in `audit.appTransitions[]`.
- **Journey map** artifact (`.breeze-metadata-output/journey-map.md`) aggregating those transitions.
  The upsert schema is a strict tree with no lateral-edge field, so multi-application journeys
  cannot be graph edges — this is where they become visible.
- New record types in `references/rules.md`: **`MCAP`** (screen captions / labels), **`PNTC`**
  (notification & mail templates), **`WWZA`/`WWSC`/`WWSS`** (the Wizard definition trio).
- New MAPL internals documented: **`MAPLP`** (declared parameter names — resolves `@endAppId` /
  `@backAppId`), **`MAPLR`** (button→route table), **`MAPLS`** (step-transition chain). These are the
  app's branch structure; branches are to be emitted as distinct Scenarios, never flattened.
- Discovery now records `declaredParams[]`, `hasRouting`, `appTransitions[]`, `goApplicationCount`,
  `undeclaredEntryPoints[]` and a tree-level `sharedFramework` note, and reports
  `personaMapped` / `personaInferred` / `personaRaw` / `transitions` / `undeclaredEPs` in its summary.
- **Phase 0b shared-framework pass** in the skill — one analysis of `submodules/` for the whole tree,
  written to `shared-framework-brief.md` and injected into every per-app prompt.
- Per-app agent gains `UNDECLARED_ENTRY_POINTS` and `SHARED_FRAMEWORK_BRIEF` inputs, an
  `audit.validatorsRead[]` record, and a self-check that warns when an app has editable fields but
  captured **zero** validation rules (no hard gate can catch that — the existing
  `citation-completeness` check only verifies *read ⇒ cited*, never *read enough*).
- Field enumeration now attaches the **rule** to each editable field, not just the label —
  `Enter the change date — 8 digits, must be a valid calendar date (MSG70001)`.
- Both agents list their Breeze MCP tools under **both** the `mcp__plugin_breeze_breeze-mcp__` and
  `mcp__breeze-mcp-pat__` prefixes. Interim compatibility measure: where the configured server name
  differs from the plugin's expectation the tools silently resolve to nothing, and the agents then
  run blind — no live-graph read-back, so Outcome dedup degrades to naming by convention and the
  Human↔System join (which is *by Outcome name*) drifts. Prefer aligning the MCP server name and
  dropping the duplicate list.

### Added — from a 40-app production run
- **Browser-call reconciliation self-check** (Phase 6). Diff every `url:` in the repo's JS against
  every `apis[].url` in the payloads; an unexplained difference is a defect. Caught a real miss: an
  app called `/services/custom/searchAddress` twice from `js/main.js` — the postal-code lookup that
  autofills the address — and the graph had no action and no api for it, while a sibling app
  captured the same endpoint correctly. Mechanically checkable, so it should never be eyeballed.
- **Temp-file hygiene rule** (Phase 7). Under parallel batches agents share one scratchpad; a
  generic `build_payload.py` was silently overwritten mid-run by a sibling. Every helper script and
  temp file must be suffixed with `APP_ID`.
- **Caption-code citation rule** (`rules.md` Phase 2). Actions must name the `MCAP`/`MFID` code they
  cover, not only the translated English label. Without it the content is correct but untraceable —
  on one measured app this was the difference between an apparent 46% and an actual ~94% field
  coverage when an auditor re-derived the declared set from source.

Second batch, found by auditing generated output against **screenshots of the running application**
rather than against the metadata alone:

- **Persona was inferred per repository, not per application.** A repo is not a persona boundary. In
  the reference tree `pippen-navigate` holds ten apps: eight are HR target-pickers, but `CEPAY0556`
  / `CEPAY0557` are the *employee's* own self-service screens — confirmed by screenshots of an
  employee session. All ten were stamped `HR Administrator`, which would have filed every employee
  journey's entry point under the wrong actor and broken the Human↔System Outcome join for those
  apps. Discovery now weights `MAPLD01` above the repo name, and emits `mixedPersonaRepos[]` for the
  parent to surface at the gate. An empty list on a tree of multi-app repos is now itself a warning.
- **Caption codes are scoped per screen (`MCAPAK4`), not per application.** Codes restart at
  `0000001` on every screen, so one app-wide code→text dictionary yields confident, wrong labels:
  `$CAP0000001$` is *"1. First items to enter"* on screen `S8VY` but *"The specified application has
  a separately saved application"* on `S8VZ`, and `holdingUser.html` uses the code from the latter.
  Templates must now be resolved against their own owning screen.
- **Captions injected from Java were invisible to a template-only sweep.** Handlers put captions
  into the template engine at runtime (`ctx.getCaptions().get("CAP…")`). On CEPAY0557 a template
  sweep resolves 45 of 54 declared codes and drops `CAP0000034` — a *visible* guide-card title —
  along with an error string. The Java sweep for `CAP\d{7}` is now required alongside the template
  sweep.
- **UI assembled from a remote call was not declared as a boundary.** `$$kitHtml$$` /
  `$$approvalHtml$$` are filled from `pippen/kit/formal` and `pippen/approver/formal`, whose services
  exist in no repo of the set; the same two calls are made by `CustomFormal_FormBase`, so every form
  embeds them. The calls were already captured in `apis[]`, but nothing said the region's *fields*
  are unreachable — so reported field coverage read as if it included the approver block.

### Changed
- Persona confirmation gate presents the **full** persona list with app counts and confidence, not
  only `raw` entries, and hard-stops when a tree with no role master reports zero inferred/raw
  personas — that combination means the confidences are wrong, not that the run is clean.
- **Atomicity warnings are now must-fix at the agent**, though the validator stays advisory (the
  shared engine is untouched). The previous "use judgement… not mandatory" wording let two apps in
  one run model the same three-input name row differently — `CEPAY0625` split last/first/middle,
  `CEPAY0607` bundled them into one action. N separate editable inputs now means N actions; the only
  exemptions are read-only content folded into a `Review …` description, and System personas.
- **Tenant-configured field slots are named as such, not as "optional".** Screens render blocks whose
  labels exist nowhere in the repo (customer configuration — often untranslated, sometimes naming a
  specific company) and which are frequently `Required`. Calling them *optional* misrepresents them;
  they are now `tenant-configured` typed slots whose description states the labels come from customer
  configuration.

**Not changed, deliberately:** the `field-coverage` gate. An independent caption-based audit put two
apps at 46–47%, but checking against the rendered screens showed every visible field was captured —
the caption denominator (which mixes unrendered tenant slots and error strings) was the flawed
measure, not the gate.
- The Outcome-only reconciliation rule now states explicitly that it **narrows** shared `core.md`
  §2.4 for metadata trees, and why (one app per sub-agent ⇒ near-duplicate scenarios are usually
  genuine distinct coverage from different applications).

## [3.8.0] — 2026-07-21

### Added
- `generate-architecture`: **DataLake schema ingestion** — the skill now populates the schema layer beneath a DataLake (`DDLTable → DDLColumn`, `DDLConstraint`, `DDLIndex`, `DDLView`, `DDLProcedure`, `DDLSequence`, and `ESIndex → ESField` / `ESAlias`). Previously it stopped at `DataLake` as a leaf and had no DDL/ES path at all. New reference `references/db-schema-ingestion.md` documents the write-path decision, preprocessing, batching, and verification.
- `generate-architecture`: **multi-source input** — auto-detects and composes code, Terraform/IaC, `.sql` / ES mappings, spec docs, diagrams, and Confluence URLs. A repo containing `terraform/` and `db/*.sql` now runs all three passes with no flags. Previously the skill required a spec document and told users with only a codebase to go elsewhere. New reference `references/source-discovery.md` covers per-source extraction, the precedence table, and **per-layer probes** so a layer is never silently reported empty.
- `generate-architecture`: new flags `--sql <path>` (force a schema pass) and `--no-schema` (topology only).
- `references/architecture-ontology.md`: attribute-level definitions for all DDL/ES node types, the containment model with edge names, and the attribute traps (`dataType` decomposition, `parameters` array-in/JSON-string-out, `indexType` losing clustered/nonclustered).

### Fixed
- `generate-architecture` Bootstrap: previously asserted **"No API key is needed"**. That is false for schema ingest, which is REST (`/db-ontology/stream-ingest`) and requires `apiKey`. The key is now resolved **lazily** — prompted only when a schema pass will actually run, so topology-only runs still need no credential.

### Changed
- `generate-architecture`: added an **accuracy rules** section covering the failure modes that produce wrong graphs — verify before asserting, *empty must be proven* (with evidence shown in the gate), never silently overwrite across sources, a `202` parse receipt is not an ingest, and partial ingests leave derived fields (`columnCount`, `hasPrimaryKey`) permanently wrong until a full re-run.
- `generate-architecture` confirmation gate now also renders the schema summary, layers proven empty with their evidence, and cross-source divergences for arbitration.
- `db-schema-ingestion.md` §3 is written **dialect-neutrally** (test one file first; guard idioms tabulated for T-SQL / PostgreSQL / Oracle / MySQL) rather than as a T-SQL-only recipe, with an explicit requirement that the transforms be byte-identical no-ops on already-clean DDL.

### Notes for implementers
Two hazards are documented in `db-schema-ingestion.md` because both are silent and costly:
- **Never loop `Create_DB_Schema_Column`.** Each per-object column write triggers a server-side `refreshTable` that re-embeds the table *and every column already attached* — O(n²). Measured: 3,029 columns ⇒ ~32,563 embedding operations (10.8×), which stalls the ingest.
- **Foreign-key `REFERENCES` edges can only be created by the bulk path.** The per-object constraint endpoint accepts no target-table input, so an MCP-built schema yields tables with zero relationships.

## [3.7.3] — 2026-07-18

### Fixed
- `generate-functional-from-aspnet-webforms` §0.5: the review gate was being **skipped in practice** — the model collapsed the 0.4 scope gate and 0.5 EP-list gate into a single bare confirmation question and entered Phase 1 without ever rendering the (EP × persona) table. Hardened the gate with an explicit non-collapsible ordering (render the full table + "won't get a run" breakdown in-message *first*, then ask), a rule that naming a count inside a confirmation prompt does not satisfy the gate, an explicit "0.4 and 0.5 are distinct — never merge" instruction, and a `reviewGate.planRendered` guard the loop checks before spawning the first Phase-1 agent.

## [3.7.2] — 2026-07-18

### Added
- `generate-functional-from-aspnet-webforms`: **§0.5 UI entry-point review & exclusion gate** — a mandatory hard gate between the scope gate (0.4) and the per-EP loop that renders the concrete (EP × persona) work plan for approval, summarizes the buckets that will *not* get their own run (folded controls, orphans, Phase-2 non-UI EPs), and lets the user exclude rows/EPs/categories before generation. Brings the Web Forms pass to parity with `-from-ui` (§0.9) and `-from-backend` (§0.4), which already presented an entry-point list for approval. Previously the Web Forms skill fell straight from the persona gate into generation with no summary of what would be walked.

## [3.7.1]

### Changed
- `project` skill: reduced default project-list size to the latest 10 (`Call_List_Project_(page=1, limit=10)`), with `list all` / `list <N>` / `list page <N>` opt-ins — an unbounded list was noise in workspaces holding thousands of per-ticket scratch projects.
- Functional-generation skills: all generated artifacts (`entrypoints.json`, per-EP payloads) now live under a single `<repo>/.breeze-output/` folder instead of polluting the target repo root; `.breeze-output/` is auto-added to the target repo's `.gitignore`.

## [3.7.0] — feat(skill): improved functional extraction

### Changed
- Per-call seam classification (A1 in-process vs A2 SOAP/WCF wire) decided per call from disk, never from `[ServiceContract]` attributes; added `InProcess` apis[] type to the upsert schema.
- Agent-side persona-scoped dedup (removed parent-side `EXISTING_NEIGHBORHOOD` pre-query); mandatory Outcome-level reconciliation pass after fan-out.

## [3.6.1] — improved functional extraction skills

## [3.6.0] — asp.net webform/razor support

### Added
- `generate-functional-from-aspnet-webforms` skill (unified UI + in-process backend pass for Web Forms monoliths) and the `aspnet-webforms-flow-structuring-agent`.
- `aspnet-razor-flow-structuring-agent` for MVC / Razor Pages (human half), joined to the backend pass by action-route URL.
- Documentation for the new code-ontology (cog) parser.

## [3.5.1] — feat(impact-analysis): statement-level analysis

## [3.5.0] — feat(functional): improved rules parity

## [3.4.0] — feat(improvements): consolidated rules

## [3.3.0] — .NET support for functional extraction

## [3.2.1] — feat(v2): upsert v2

### Changed
- Functional-graph writes moved to the `/functional-graph/v2/upsert` REST endpoint (direct POST with api-key header, avoids MCP argument-size clipping).

## [3.2.0] — feat(enhancements): enhanced skill flows

## [3.1.1] — feat(impact-analysis-v2)

## [3.1.0] — feat(api-key): local api-key effect

_Earlier 3.0.x releases predate this changelog; see `git log -- .claude-plugin/plugin.json` for the full version history._
