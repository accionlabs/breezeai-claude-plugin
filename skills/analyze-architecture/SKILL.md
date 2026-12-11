---
name: analyze-architecture
description: >
  Analyze a requirement (Jira ticket, document, image, diagram or text) against the Architecture Graph: maps it
  to the 8-layer model, runs code impact through the Code Graph, anchors user-facing components to functional
  scenarios, and finds reuse, gaps and boundary problems. Report mode (default) returns an architecture-layer
  report and writes nothing. Write mode (`--write`, or an explicit "commit this to the architecture graph") then
  commits the new or changed 8-layer nodes and, with `--jira`, posts the report as a Jira comment. Use when:
  "architecture impact of this requirement", "which services does this touch", "what can we reuse", "commit this
  component to the architecture graph".
---

## Project

This skill is project-bound — it needs a `projectUuid`. Resolve it per `CLAUDE.md` at the plugin root: a `--project <name|uuid>` flag, a bare UUID, or a natural-language project hint in the prompt → otherwise the `projectUuid` in `.breeze.json`. A per-invocation override applies to that invocation only and must NOT mutate `.breeze.json`. If no project resolves, list accessible projects via `Call_List_Project_` and ask the user to pick (or run `/breeze:project setup`). Announce the active project on the first response line: `Project: <name> (<uuid>)`. Auth handling on Breeze MCP 401s is also covered in `CLAUDE.md` (point the user at `/breeze:project auth`).

## Invocation

```
/breeze:analyze-architecture --jira <jira-url>
/breeze:analyze-architecture "requirement text / document / diagram / image"
/breeze:analyze-architecture --write [--jira <jira-url>] "…"
```

## Mode

Follow [`../shared/analysis-modes.md`](../shared/analysis-modes.md). **Report mode is the default**: run Steps 1–5 and
stop — no architecture nodes committed, no Jira comment. **Write mode** (`--write`, or the user explicitly asks to
commit to the graph) continues with Step 6 (commit) and Step 7 (Jira write-back). `--jira` alone only says where the
requirement comes from; it does not turn on writing.

Two input modes:

| Mode | When |
|---|---|
| **Jira-linked** (`--jira`) | Requirement is tracked in a Jira ticket. Recommended. |
| **Ad-hoc** | Requirement arrived as a document, image, diagram, or free-form text. Also used for documenting an existing system into the Architecture Graph for the first time. |

Whether the input represents *current state* or a *proposed change* is inferred during classification (Step 6) from Architecture Graph state and input content — not declared at invocation.

---

## Step 1 — Load input

1. If `--jira <url>` was provided, parse the URL → instance hostname + issue key (e.g., `https://acme.atlassian.net/browse/PROJ-2245` → instance `acme.atlassian.net`, key `PROJ-2245`). Fetch the ticket via the Jira MCP and read summary, description, acceptance criteria, labels, epic link, linked issues.
2. If ad-hoc, accept the requirement text / document / image directly. Images route through multimodal extraction; diagrams are parsed as visual content.

## Step 2 — Read the three graphs (parallel)

Architecture analysis needs cross-ontology context to produce real insight. Pull three graph slices in parallel:

| Source | Tool | Purpose |
|---|---|---|
| Current Architecture Graph | `Get_Architecture_Nodes_By_Label`, one call per layer in parallel (`UserExperience`, `ApiGateway`, `Services`, `Agents`, `EventQueue`, `DataLake`, `ObservabilityMonitoring`, `Infrastructure`), each with `limit=100`, paging until `total` | Reuse detection, layer boundary checks, duplicate detection, current-state inference. `Get_All_architecture_Graph` now returns only a bounded overview (up to 20 nodes/layer; true counts in `summary`), so it is fine for a quick overview but NOT for this full listing — enumerate per layer as above. Do not use `Architecture_Graph_Search` for this listing either (similarity search silently drops nodes). Each `DataLake` row carries `schemaSummary` / `schemaTools` — use them when the requirement touches stored data. Each `EventQueue` row carries `topicCount`; when the requirement touches async messaging, list the relevant brokers' topics with `Get_Architecture_Nodes_By_Label(label="EventTopic", parent_id=<EventQueue id>, limit=100)`. |
| Functional Graph | `Get_all_personas` → `Get_all_outcomes_for_a_persona_id` for each, OR `Functional_Graph_Search` with keywords from the requirement | Cross-ontology anchoring (fills the `scenario` field on UserExperience / ApiGateway / Services nodes), coverage gap detection |
| Code Graph | `Code_Graph_Search` with 2–4 queries derived from the requirement | Real impact analysis — returns files, functions, classes, call graphs, `codeOntologyId`, `repositoryName` |

`Architecture_Graph_Search` is fine for a quick semantic look-up of a named component; the per-layer listing above is
the source of truth.

**Flag internally:** if the Architecture Graph is empty or sparse (< 5 nodes total), the run is likely a **current-state capture**. This changes the commit policy in Step 6.

## Step 3 — Map the requirement to the 8-layer model

The Architecture Graph stores exactly 8 layers (per the bible's 8-tier model). For each architectural element the requirement implies, determine which layer it belongs to.

### Layer definitions

- **UserExperience** — A client-side **delivery modality**: web app, mobile app, voice interface, API client, desktop app, CLI, etc. One node per modality — NOT per page, component, or screen. Pages and components belong to the Design Ontology, not here. This layer answers: *"what delivery channels does the product support?"* A typical product has 1–4 UserExperience nodes total.

- **ApiGateway** — API gateway tier handling routing, authentication delegation, rate limiting, and request shaping. One node per gateway deployment (e.g., one Nginx, one Kong, one AWS API Gateway).

- **Services** — Backend services. Per the bible, split into two sub-types:
    - **Custom Services** — Entity, Workflow, or Integration services specific to the business domain (e.g., "Order Service", "Invoice Service", "Scheduled Post Worker")
    - **Platform Services** — Cross-cutting capabilities like **Auth, Search, Notifications** (bible: `02:260`). Note: these live in Services, not in ApiGateway or as standalone infrastructure.

- **Agents** — Intelligent orchestration components. Per the bible (`02:254-257`), four sub-types:
    - **Business Process Agents** — orchestrate multi-step business workflows
    - **Domain Agents** — specialized for a specific business domain
    - **Integration Agents** — handle system-to-system integration
    - **Assistant Agents** — user-facing AI assistants

  When a requirement proposes a new agent, ask which sub-type it is — placement and governance differ.

- **EventQueue** — A message **broker** (Amazon SQS, a Kafka cluster, RabbitMQ, SNS, an EventBridge bus, Pub/Sub, Redis Streams, etc.). One node per broker.
    - **EventTopic** (child of one EventQueue, not a layer) — each topic / queue / exchange / stream in that broker, with its message contract: `kind`, `role` (main / dead_letter / retry / delay), `format`, `payload` and `headers` fields, `ordering` / `partitionKey`, `delivery`, `deadLetter` (a sibling topic), `routesTo`. Full field list: `../generate-architecture/references/architecture-ontology.md`. Producers and consumers are named in the `description`, not in fields.

- **DataLake** — Data layer including databases, data warehouses, analytics pipelines, ML model registries, feature stores, and vector DBs. The bible's name for this layer is actually **"Data Lake, Analytics, AI/ML"** (`02:262`) — it's broader than just data-at-rest. A Spark job, a dbt pipeline, or an ML training pipeline all belong here, not in Services.

- **ObservabilityMonitoring** — Logging, metrics, tracing, alerting, and telemetry. The bible calls this **"Observability & Monitoring"** (`02:252`) as two paired concepts.

- **Infrastructure** — Cloud infrastructure, deployment, scaling, networking (AWS EKS, GCP GKE, Terraform, CDN, load balancers, VPC, etc.).

### Placement rules

- If an element doesn't fit cleanly into one of the 8 layers, flag it and ask the user for placement. Do not invent new layer types — the model is fixed.
- An auth component always goes in **Services → Platform Services**, not in ApiGateway.
- An ML training pipeline goes in **DataLake**, not in Services.
- A new queue or topic is an **EventTopic under the broker it lives in**, not a new EventQueue. A new EventQueue only for a new broker. A dead-letter queue is an EventTopic with `role: dead_letter` in the same EventQueue.
- A user-facing AI chatbot goes in **Agents → Assistant Agents**, not in Services or UserExperience.
- Page/component-level concerns do NOT belong here — they belong to the Design Ontology (Journey → Flow → Page → Component). A UserExperience node is coarser than any of those.

## Step 4 — Run analysis (four sub-activities)

Run these in sequence. Their output becomes the analysis report written back in Step 7. **None of this output is persisted to the graph.**

### 4a. Impact analysis

For each area of concern in the requirement, run `Code_Graph_Search` with a targeted query (e.g., "invoice creation endpoint", "GST report generation", "user authentication"). Returned results include file paths, function signatures, line numbers, and the `calls` field — walk the call graph to find indirect impact. Cross-reference the returned `codeOntologyId` values against existing Architecture Graph nodes (each Service / UX / ApiGw node may already have a `code_ontology_id` pointing to its code cluster).

For critical files, drill in with `Get_Code_Nodes_By_Label(label="File", filters={"path": <path>, "codeOntologyId": <id>} OR {"id": <fileId>}, children=true)` to enumerate classes, methods, and decorators (useful for discovering API routes via Pyramid `@view_defaults`, Flask routes, Spring `@RequestMapping`, etc.).

**Async messaging.** When the requirement publishes, consumes or changes a message, resolve it to the specific
EventTopic(s) — match topic names and `description` against the queue/topic names the code uses — and report impact
at topic level:
- `payload` / `headers` changes: field added, removed, renamed, retyped, or made required. Removing, renaming or
  retyping a field, or adding a required one, breaks consumers that read the old shape — list those consumers
  (topic `description` + Services + code).
- `ordering` / `partitionKey` / `partitions` changes, `delivery` guarantee, `retentionHours`.
- Dead-letter and retry handling: does the topic have a `deadLetter`, and does the change add failure paths it must cover?
- `routesTo` (exchange bindings, fan-out subscriptions) that carry the change to other targets.

If the project has the old flat shape (one EventQueue per queue, no broker node), read those EventQueue nodes as the
topics and say so in the report.

**Output:** list of affected files + affected architecture nodes (including EventTopics) + estimated blast radius (count of files + count of components).

### 4b. Reuse detection

For each proposed new component:

1. Search the Architecture Graph for similar nodes by matching `domain`, `technologies`, `category`, `pattern` (use `Get_Architecture_Nodes_By_Label` per layer).
2. Run `Code_Graph_Search` for key concepts in the proposal — if matching functions/classes exist, the capability already lives somewhere and can probably be extended rather than duplicated.
3. Flag cross-cutting Platform Services (Auth, Search, Notifications, Logging, Audit) that should almost always be reused.

**Output:** reuse candidates with rationale + flagged duplicates that should be merged.

### 4c. Cross-ontology anchoring

For each proposed **UserExperience / ApiGateway / Services** node (the three layers whose schemas carry `scenario: []`):

1. Run `Functional_Graph_Search` against component-relevant keywords.
2. Rank candidate Scenarios (or Outcomes for cross-cutting services) by relevance.
3. Propose the top anchors to the user for confirmation.

If `--jira` was provided and the Functional Graph already has nodes citing this ticket, use those as deterministic anchors (highest precision).

**Anchoring rules:**
- Every Service / UX / ApiGateway **must** have at least one scenario anchor → **block commit** if missing.
- DataLake / EventQueue / Agents / Observability / Infrastructure do **NOT** require direct anchors. They inherit context from the Services that reference them.
- `Supports` edges land on a Scenario (primary) or Outcome (for cross-cutting services).
- `Triggers` and `Validates` edges land on Actions.
- For UserExperience nodes at modality level, the `scenario` field should hold scenarios that are unique to or primarily served by that modality (not an exhaustive list of every scenario the modality realizes — that would duplicate the Design Graph).

**Output:** proposed `scenario` field values per architecture node, unanchored blockers.

### 4d. Gap and consistency check

Run a small ruleset over the proposal + current graph state:

- Proposed Service has `emits_events: true` → is there an EventQueue, and an EventTopic for each message it emits?
- Proposed EventTopic: `ordering: per_key` without `partitionKey`; `deadLetter` that names no sibling topic; no dead-letter topic when its sibling topics have one → flag.
- Proposed background worker → is there scheduler infrastructure?
- Proposed new Service → is there monitoring for it in ObservabilityMonitoring?
- Proposed DataLake table → is there a backup/retention policy?
- Proposed component uses a technology not in the existing stack → flag divergence
- Proposed component name breaks existing naming convention → suggest rename
- Layer boundary check: no UX → DataLake direct calls, no reverse data flow (Services calling UX)

**Output:** list of gaps and inconsistencies with severity.

## Step 5 — Show the analysis report and confirm

Present the structured report to the user covering:

1. **Impacted layers** — delta summary per layer
2. **Impact analysis** — direct + indirect code impact, architecture nodes touched
3. **Reuse opportunities** — what already exists
4. **Cross-ontology alignment** — proposed scenario anchors, missing coverage
5. **Gaps and consistency** — missing infrastructure, convention drift, boundary violations
6. **Proposed graph changes** — 8-layer table with full metadata for each new/modified node; new or changed EventTopics listed under their EventQueue

Ask the user to:
- Confirm or edit the proposed scenario anchors
- Confirm or edit the metadata for each new/modified node
- Resolve blocking issues (unanchored nodes, boundary violations, duplicates)

Loop on this step until the user confirms the proposed changes.

**Report mode ends here.** Close with the layer report from [`../shared/analysis-modes.md`](../shared/analysis-modes.md)
(`<Layer>` = Architecture): *Coverage*; *Reuse* (existing services, gateways, queues, stores — 4b); *New work*
(new or changed 8-layer nodes — the proposed changes above, not committed); *Conflicts* and *Gaps* (4d: boundary
violations, missing infrastructure, unanchored components); *Dependencies* (other services, data stores, external
systems the change relies on); *Questions*. When this skill runs inside `generate-spec`, return the scenario-anchor
and metadata questions in *Questions* instead of looping here. Then offer write mode in one line ("Commit these nodes
to the architecture graph? Re-run with `--write`.").

## Step 6 — Classify and commit to the Architecture Graph (write mode)

Apply the commit policy based on classification outcome:

| Classification | Action |
|---|---|
| New component, reuses existing library | Auto-commit after confirmation |
| New service with confirmed scenario anchor | Commit after user confirmation |
| New library-level component (new Service / UX / Gateway) | Commit after user confirmation — this changes the system topology |
| Modifies existing node | Commit after user confirmation |
| **Current-state capture** (empty/sparse graph + input describes existing system) | Auto-commit all after single user confirmation at the end |
| Unanchored Service / UX / ApiGateway | **Block** — clarification required before commit |
| Layer boundary violation | **Block** — redesign required |
| Duplicate of existing | **Block** — propose reuse instead |

Persist through **sync-nodes** with the shared script `<pluginRoot>/skills/shared/sync/sync_nodes.py ops` — all
nodes of the commit in ONE request (one transaction), not one MCP call per node. The MCP create/update tools are not
used. The script needs the Breeze API key: env `BREEZE_API_KEY`, else `apiKey` in `.breeze.json`. If neither is
set, ask once:

> Committing to the architecture graph uses the Breeze REST API and needs a Breeze API key. Generate one at
> `<uiBaseUrl>/mcp/generate/key` and paste it here. I'll save it to `.breeze.json` (make sure that's gitignored).

Save it under `apiKey`, reply only "API key saved.", and never echo or log it.

**6a. Build the ops** — write `.breeze/analyze-architecture/<slug>.ops.json` (slug from the Jira key or requirement
title), one operation per committed node, in layer-hierarchy order: UserExperience → ApiGateway → Services → Agents →
EventQueue → EventTopic → DataLake → ObservabilityMonitoring → Infrastructure.

```json
{"nodes": [
  {"op": "create", "label": "Services", "ref": "svc-notify",
   "set": {"name": "Notification Service", "description": "…", "scenario": ["<scenario id>"], "code_ontology_id": 42},
   "citations": [{"type": "jira", "name": "PROJ-123", "reference": "https://…/browse/PROJ-123"}]},
  {"op": "update", "label": "ApiGateway", "ref": "<existing id>", "set": {"description": "<changed text>"}},
  {"op": "create", "label": "EventTopic", "ref": "t-order-cancelled",
   "set": {"name": "order.cancelled", "kind": "topic", "payload": [{"name": "orderId", "type": "string"}]},
   "links": [{"label": "EventQueue", "refs": ["<queue id or ref>"]}]}
]}
```

- **New node** → `create` with a `ref` of your choice and the fields in `set`. No parent link: the backend links every
  layer node to the project's `Architectural` root. The script adds `ifExists: "reuse"`, so a node already in the
  graph with the same name is reused, never duplicated.
- **Existing node** → `update` with its id as `ref` and only the changed keys in `set` (omit `type` on DataLake —
  immutable once it holds schema).
- **EventTopic** → `create` with `links: [{"label": "EventQueue", "refs": [<queue id, or the queue's ref when it is
  created in the same request>]}]`; dead-letter topics before the topics that name them in `deadLetter`. On update,
  do not send `queueId` (a topic cannot change queue), and send `payload` / `headers` / `routesTo` / `options` as
  full lists — each replaces the stored value. Write them as real arrays / objects (the server rejects strings). If
  the project has the old flat shape and no broker node exists, do not create one and do not convert the old nodes:
  flag it and ask the user how to add the new topic.

**6b. Write**

```bash
RESULT=$(python3 <pluginRoot>/skills/shared/sync/sync_nodes.py ops .breeze/analyze-architecture/<slug>.ops.json \
           --project <projectUuid> --api-base <apiBase>)
EXIT=$?
```

Run it in the foreground (Bash timeout ≥ 300000 ms). It dry-runs first — if any operation is refused, nothing is
written — then writes in one transaction with a `batchId` derived from the request, retrying network failures. It
prints one JSON line (`status`, `created`, `reused`, `refs`, `problems`) and never prints the key.

| Exit | Action |
|---|---|
| `0` | Committed. `refs` maps each `ref` to its node id — use them in the Step 7 COMMITTED TO GRAPH section. |
| `2` | Refused — `problems[]` names the operation (`index`, `label`, message). Fix it ONCE (bare layer name, numeric field as a number, missing EventQueue link) and rerun. Still `2` → no graph change was made; report the problems. |
| `1` | Network / server error after the script's retries. Rerun the same command once (an identical request replays, never writes twice). Still `1` → report it. |

### ⚠ LABEL — IMPORTANT

`label` **MUST be the bare layer name** (`UserExperience`, `ApiGateway`, `Services`, `Agents`, `EventQueue`, `EventTopic`, `DataLake`, `ObservabilityMonitoring`, `Infrastructure`), **NOT with a `Label` suffix**.

```
✓ "label": "UserExperience"
✗ "label": "UserExperienceLabel"   → refused
```

### Required fields on every committed node

- **citation** — the op's `citations` array: `{"type": "jira", "name": "<key>", "reference": "<Jira URL>"}` (Jira mode), or `exDoc` / `prompt` / `code` (`reference` `<repo>/<path>`) in ad-hoc mode. Never commit a node without a citation.
- **scenario** — array of Functional node IDs (for UserExperience / ApiGateway / Services only). Non-empty for these three layers.
- **code_ontology_id** — the repo cluster ID from Code Graph results, when the component corresponds to existing code.

Refer to `references/guide.md` for the full data model and required fields per layer.

## Step 7 — Write back (write mode)

### If `--jira` was provided

Append a comment to the Jira ticket via the Jira MCP. **The comment IS the analysis report** — the analysis itself is ephemeral and lives only here, not in the Architecture Graph. Use this format:

```
── Breeze.AI Architecture Analysis ──
Status:   Architecture Graph updated (architecture-graph@v<N>)
Case:     <classification summary>

IMPACT ANALYSIS
  Direct code impact (<count> files):
    • <file path> (<function name> L<start>-<end>)
  Indirect impact (via call graph): <count> files
  Architecture nodes touched: <count>
    <diff summary per node>

REUSE OPPORTUNITIES
  ✓ <existing component> — <reuse rationale>
  ⚠ <missing capability> — <suggestion>

CROSS-ONTOLOGY ALIGNMENT
  Functional anchors (proposed):
    ✓ "<outcome/scenario>" (id: <functional_node_id>) [cited]
  Missing action coverage:
    ⚠ <gap>

GAPS & CONSISTENCY
  ⚠ <gap or inconsistency>
  ✓ <passed check>

COMMITTED TO GRAPH
  <layer>:
    + <node name> (new)
       code_ontology_id: <id>
       scenario: [<ids>]
    ~ <node name> (modified)

Citation:    <Jira key>
URL:         <Jira URL>
Version:     architecture-graph@v<N>
```

For **blocked cases** (unanchored nodes, layer violations, duplicates), replace COMMITTED TO GRAPH with a BLOCKERS section listing the specific issues, and note that no graph changes were made.

For **current-state-capture runs** (empty/sparse graph + input describes existing system), change the heading to *"Baseline documentation — all nodes committed"* and skip REUSE OPPORTUNITIES / GAPS sections (nothing to compare against).

### If `--jira` was not provided

Return the analysis as a structured summary artifact. Optionally prompt the user for a Jira ticket URL to mirror the comment into.

---

## Principles

1. **The Architecture Graph stores only the 8-layer node structure** (plus EventTopics under EventQueue and the schema under DataLake). Impact analysis, reuse findings, gap detection, cross-ontology alignment — all ephemeral. They live in the Jira comment or returned artifact. Never invent a "proposal" or "analysis" node type.
2. **UserExperience is modality-level, not component-level.** One node per delivery channel (web, mobile, voice, API client). Pages and components belong to the Design Ontology.
3. **Never mutate source artifacts.** Always append comments to Jira tickets, never edit descriptions — and write to Jira only in write mode.
4. **Citations are mandatory.** Every committed node must cite its source.
5. **Scenario anchoring is mandatory for UX / ApiGateway / Services.** Unanchored nodes in these three layers block commit. Supporting layers (DataLake, EventQueue, Agents, Observability, Infrastructure) do not require direct scenario anchors.
6. **Reuse is a success state, not an edge case.** The skill actively searches both the Architecture Graph and the Code Graph for existing components that satisfy the requirement.
7. **Immutable versioning.** Every graph update creates a new version. Re-analysis never silently mutates prior versions.
8. **Ambiguity blocks commit.** If the analyzer cannot classify confidently, no graph changes are made; the user is asked for clarification.
