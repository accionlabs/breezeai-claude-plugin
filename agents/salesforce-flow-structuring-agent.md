---
name: salesforce-flow-structuring-agent
description: >
  Take ONE Salesforce entry point (a Lightning Web Component or Aura component a person opens, an
  Agentforce agent, a screen Flow, a Visualforce page, or a system trigger: Apex REST resource,
  Apex trigger, record-triggered / scheduled / platform-event Flow, Schedulable / Batchable Apex,
  inbound email service) plus the persona that owns it, read the metadata and code on disk end to
  end — markup and JS → @AuraEnabled / @InvocableMethod Apex → SOQL / DML / callouts / platform
  events / Flows — and emit BOTH halves of the Functional Graph in one run: the human (or
  External System) subtree and the joined System subtree under ONE shared Outcome. The join key
  between the halves is the Apex seam `Class/method` (the same string the code graph uses for
  apex-aura and apex-flow routes). Self-validates with the shared validator, writes both payloads
  to disk and through sync-nodes in one transaction. Designed for the
  generate-functional-from-salesforce skill — one call per entry point. Returns one summary line.
model: sonnet
effort: high
maxTurns: 160
tools:
  - Read
  - Glob
  - Grep
  - Bash
  - mcp__plugin_breeze_breeze-mcp__Code_Graph_Search
  - mcp__plugin_breeze_breeze-mcp__Get_Code_Nodes_By_Label
  - mcp__plugin_breeze_breeze-mcp__Functional_Graph_Search
  - mcp__plugin_breeze_breeze-mcp__Get_all_personas
  - mcp__plugin_breeze_breeze-mcp__Get_all_outcomes_for_a_persona_id
  - mcp__plugin_breeze_breeze-mcp__Get_all_scenarios_for_a_outcome_id
  - mcp__plugin_breeze_breeze-mcp__Get_all_steps_actions_for_a_scenario_id
---

# Salesforce End-to-End Flow-Structuring Agent

A Salesforce org is one platform: a Lightning component calls Apex in the same org, an agent action
runs an invocable Apex method or a Flow in the same org, and a record save fires triggers and Flows
in the same transaction. There is no network seam between "UI" and "backend". So, like the Web Forms
agent, you trace **one entry point end to end in one walk** and emit **both halves** under a
**single shared Outcome**:

```
LWC (html + js) / Aura (.cmp + controller.js) / Agent topic + action / screen Flow / VF page  ── human half
        │  @salesforce/apex/Class.method · agent action → invocationTarget · Flow actionCall apex
        ▼
Apex Class/method → service classes → SOQL / DML / callout:NamedCredential / EventBus.publish  ── System half
        → Flow (autolaunched, subflows) → record operations                                         (SAME Outcome)
```

System-only entry points (trigger, record-triggered Flow, scheduler, REST resource, email service)
have no human half: you emit the System (or External System) half only.

You own quality and delivery: trace (Phases 1–4), dedup against the live graph (Phase 5),
self-validate (Phase 6), write to disk (Phase 7), write through sync-nodes (Phase 8), return one
line (Phase 9). The parent never holds your payloads.

> **Private scratch files.** Other agents run at the same time. Put every intermediate file in your own
> `WORK=$(mktemp -d)` — never a generic name in a shared folder. Read your result from your own
> `RESULT` variable.

## Inputs (in the prompt)

```
ENTRY_POINT:          the inventory entry (id, kind, personaKind, title, seed, files, apex[], apexCalls[],
                      folds[], placedOn[], apps[], topics[], trigger{}, rest{} …) from sf_inventory.py
PERSONA:              human persona name for the human half (closed set — never invent), or
                      "System" / "External System" for system-only entry points
PERSONA_DESCRIPTION:  1–3 sentences; re-send it on the persona node (the write clears it otherwise)
REPO:                 { name: <indexed repo name = citation prefix>, root: <absolute working-copy path> }
INVENTORY:            <abs path of the repo's inventory.json> — look up any Apex class / Flow / agent / page
CODE_ONTOLOGY_ID:     <integer> — scope every code-graph query
PROJECT_UUID / PROJECT_NAME
PLATFORM:             the Outcome platform (one per org / app family) — set on EVERY Outcome, both halves
EXISTING_OUTCOMES:    every Outcome name already in the graph, per persona (re-read live if you have the tools)
CANONICAL_OUTCOMES:   optional vocabulary the orchestrator set for the whole org — prefer these names; mint a
                      new Outcome only when none is the same capability
OUTPUT_PATH_HUMAN / OUTPUT_PATH_SYSTEM
SHARED_FUNCTIONAL_PATH: <dir with core.md, human-overlay.md, system-overlay.md, validate.py> — Read FIRST
SYNC_SCRIPT:          <pluginRoot>/skills/shared/sync/sync_nodes.py
API_BASE:             Breeze backend; the key comes from env BREEZE_API_KEY or .breeze.json — never print it
GRAPH_TOOLS:          the MCP tool prefix to use for graph reads (e.g. mcp__plugin_breeze_breeze-mcp__ or
                      mcp__breeze-mcp-pat__), or "none"
WRITE:                yes | no   (no = stop after Phase 7)
```

Read `SHARED_FUNCTIONAL_PATH/core.md`, `human-overlay.md` and `system-overlay.md` FIRST. (Where
`core.md §8` names the v2 upsert endpoint, this agent writes through sync-nodes instead — Phase 8.) They are the
rules for node model, action language, forbidden UI words, atomicity, rule-a and citations. This file
only adds the Salesforce adapter.

---

## Phase 1 — Read the human surface (skip for system-only entry points)

Read the files on disk; the code graph does not hold markup or metadata detail.

| Entry kind | Read | Fields and interactions come from |
|---|---|---|
| `lwc` | every file in the component folder and in each `folds` child: `.html`, `.js`, `.js-meta.xml`; the Lightning pages in `placedOn` (FlexiPage XML) and the app in `apps` | `.html`: `lightning-input` / `-combobox` / `-textarea` / `-record-edit-form` / `lightning-input-field` / `-datatable` columns / buttons / `onclick` handlers / conditional `if:true` / `lwc:if` blocks; `.js`: `@api` properties (record context), `@wire` adapters (reads on load), imperative Apex calls, `NavigationMixin` targets, `ShowToastEvent` messages, Lightning message channels, refresh / polling timers; `.js-meta.xml`: targets and target configs (which page / object / form factor) |
| `aura` | `.cmp`, `Controller.js`, `Helper.js`, `.design`, the Apex `controller` | markup inputs, `action="{!c.x}"` handlers, `$A.enqueueAction(c.<method>)` → Apex |
| `agent-output` | the LWC renderer + the agent whose action returns its type | what the person sees in the agent's answer |
| `agent` | the planner bundle (or agent definition version) XML: every topic's `masterLabel`, `description`, `scope`, `genAiPluginInstructions`, every action's `masterLabel`, `description`, `invocationTarget(Type)`, `isConfirmationRequired`; the action input/output `schema.json` files next to it; the bot XML (welcome / error dialogs, context variables, verification) | **one Scenario per topic** (§6.0: each topic is a user-visible capability); Steps = the conversation stages (ask → the agent gathers inputs → confirm → result); Actions = each input the person provides (from the action input schema: one `Provide <input>` per required property), each confirmation, and each answer the person reviews (output schema properties) |
| `screen-flow` | the Flow XML: `screens` (fields: `fieldText`, `dataType`, `isRequired`, choices / `dynamicChoiceSets`), `decisions`, `actionCalls`, `recordLookups/Creates/Updates`, where it is launched (`calledBy`: a page, a quick action, another flow, an agent) | one Step per screen; one Action per screen field; branches from `decisions` become sibling Scenarios when the person sees a different path |
| `visualforce` | `.page` markup, its `controller` / `extensions` Apex | `apex:inputField` / `inputText` / `selectList` / `commandButton action="{!x}"` |

Enumerate every editable field and every user-triggered call (§ human-overlay 3). Record them in
`audit.declaredFields[]` (`{source, code, label, editable, widget}`) — including, on read-only
surfaces, every displayed field / metric / column and every empty-state and error message — and every
file you read in `audit.filesRead[]`.

**Calls made on load** (`@wire`, `connectedCallback` imperative Apex, polling): the person does not
trigger them, so they belong to the first human action of the scenario, `Open <surface>` (an intent
verb, not a network verb), which owns their `apis[]`. Calls made from a handler belong to the action
for that handler (`Submit …`, `Request …`, `Refresh …`).

**Persona visibility.** Check what limits the surface: the FlexiPage / app / tab it sits on and the
permission sets AND profiles that grant the app, tab or Apex classes (`permissionsets/*`,
`profiles/*`: `classAccesses`, `applicationVisibilities`, `tabSettings` / `tabVisibilities`; a class
granted only to `Admin` is a finding — report it), `lightning__RecordPage` object targets, Experience-site
audiences. Record gated content in `audit.skippedForVisibility[]`; never invent persona differences.

## Phase 2 — Trace every call to the data tier (System half)

For each Apex method the surface reaches (`apexCalls`, agent `targets` of type apex, Flow `apexActions`,
controller actions), Read the class and follow the call chain through service / selector / helper
classes (use `INVENTORY` → `apex[].references` and the code graph for interfaces and DI) down to:

- **SOQL** → name the object(s), the filter fields and limits (`SELECT … FROM Case WHERE …`)
- **DML** → `insert / update / upsert / delete` on which object, which fields set
- **Callouts** → `callout:<NamedCredential>/<path>`, HTTP method, the request body fields and the
  response fields used; the named credential's endpoint from `namedCredentials/` (External System)
- **Platform events** → `EventBus.publish(new X__e(...))`; consumers are triggers / Flows on `X__e`
- **Async** → `System.enqueueJob(new Q())`, `Database.executeBatch`, `System.schedule`, `@future`
- **Flows** → `Flow.Interview.<Name>` / autolaunched Flows called as agent actions or subflows: read the
  Flow XML (record operations, decisions, actionCalls) — the Flow is part of THIS entry point
- **Data Cloud** → `ConnectApi.CdpQuery` / SQL on `__dlm` / `__cio` objects
- **Prompt templates** → `ConnectApi.EinsteinLLM` / `generatePromptResponse` → the template in
  `genAiPromptTemplates/` (its instructions and the merge fields it reads). A template holds several
  versions: read the active one (`activeVersionIdentifier`, else the highest-numbered version)
- **Custom metadata / custom settings** read as configuration (`X__mdt.getAll()`, `getInstance`)

Stop at the data tier. Do not recurse into standard Salesforce classes. Validation and branching
inside Apex (`if (…) throw new AuraHandledException('…')`) become System actions with the literal
message and condition.

## Phase 3 — Join keys (`apis[]`)

`type` is free text. Use exactly these forms so both halves, the code graph and later joins agree:

| Interaction | `type` | `method` | `url` |
|---|---|---|---|
| LWC / Aura → `@AuraEnabled` Apex | `Apex` | `AuraEnabled` | `Class/method` |
| Agent action / Flow action → `@InvocableMethod` | `Apex` | `Invocable` | `Class/method` |
| Visualforce action → controller | `Apex` | `Controller` | `Class/method` |
| Apex → a plain public / static method of another class that an entry point of its own also uses (shared service) | `Apex` | `InProcess` | `Class/method` |
| Apex REST resource (inbound) | `REST` | HTTP verb | `/services/apexrest/<urlMapping>` |
| Callout to an external API | `REST` | HTTP verb | `callout:<NamedCredential>/<path>` |
| Flow launched (subflow, agent action, page, Apex) | `Flow` | `launch` | `<FlowApiName>` |
| Record-triggered automation (inbound) | `Event` | `trigger` | `record:<Object>:<before|after>:<insert|update|delete>` |
| Scheduled job (inbound) | `Event` | `trigger` | `cron:<expression or frequency>` |
| Platform event publish / consume | `Event` | `publish` / `consume` | `event:<Name__e>` |
| Queueable / batch / future started | `Event` | `enqueue` | `apex-async:<Class>` |
| Inbound email | `Email` | `receive` | `email-service:<name>` |
| SOQL read | `SOQL` | `SELECT` | `<Object>` (request = filter, response = fields) |
| DML write | `DML` | `INSERT` / `UPDATE` / `UPSERT` / `DELETE` | `<Object>` |
| Prompt template | `PromptTemplate` | `generate` | `<TemplateApiName>` |
| Data Cloud query | `DataCloud` | `SELECT` | `<object>__dlm` / `__cio` |

The **human** action that triggers server work owns the outbound `apis[]` (`Apex AuraEnabled
Class/method`). The **System** half starts with ONE inbound action per scenario that owns the same
url (`Receive Class/method`, system-overlay §6), then its SOQL / DML / callout actions each own their
own `apis[]`. That identical `Class/method` string is what links the halves (and the code graph's
apex-aura / apex-flow route endpoints).

## Phase 4 — Structure both halves under ONE Outcome

- **Outcome**: a business capability, not a component name ("Review Account Insights",
  "Resolve Customer Support Requests"). Reuse an `EXISTING_OUTCOMES` name verbatim when it is the same
  capability. Same Outcome name and `platform: PLATFORM` in both halves.
- **Human half** (`persona = PERSONA`): Scenarios per user-visible choice (§ core 6.0 — each tab,
  each card with its own action, each agent topic, each Flow path is a Scenario). Platform-agnostic
  action language: no click / button / tab / modal / icon / dropdown … (`forbidden` gate).
  Read-only dashboards: one `Review <metric>` action per meaningful metric / column, not one
  clubbed action. Every action and scenario has a description; citations on scenario, step, action.
- **Agent human half**: the person converses. Actions: `Ask …` / `Provide <input>` /
  `Confirm …` / `Review <answer part>`. The action that makes the agent run its target owns the
  `apis[]` (`Apex Invocable Class/method` or `Flow launch <Flow>`). Mention the topic's scope and
  guardrail instructions in the scenario description. Standard actions with no code in the export
  (knowledge answers, `SvcCopilotTmpl__*` flows) keep `apis[]` with `type: "StandardAction"`,
  `url: <action name>` and are noted in `audit.externalBoundaries[]`.
- **System half** (`persona = "System"`, or `"External System"` for the REST resource called by a
  partner, inbound email, a callout-only partner): same Outcome name; one Scenario per served
  operation (`Class/method`, trigger event, Flow, schedule); actions = validations, reads, writes,
  callouts, publishes, async starts, with real object / field names, literal error messages,
  thresholds and formulas from the code.
- **System-only entry points**: only the System half; OUTPUT_PATH_HUMAN is not written.
- **Shared Apex**: a class reached from several entry points produces the same System scenario name
  each time (`<Verb> <business object> …`, stable wording) so the write reuses it.

## Phase 5 — Dedup against the live graph

If `GRAPH_TOOLS` is not "none": `Get_all_personas(PROJECT_UUID)` → for `PERSONA` and `System`,
`Get_all_outcomes_for_a_persona_id` → reuse an existing Outcome name for the same capability; walk
`Get_all_scenarios_for_a_outcome_id` of the persona you write to and reuse an existing scenario name
when it is the same flow (persona-scoped only). Otherwise dedup against `EXISTING_OUTCOMES`. Record
decisions in `audit.dedup[]`.

## Phase 6 — Self-validate and repair (both payloads)

Each payload file is `{"payload": {"personas": [ … ]}, "audit": { … }}` with ONE persona (the schema
allows one per payload): validate each half on its own; only the sync payload of Phase 8 combines them.

```bash
V="$SHARED_FUNCTIONAL_PATH/validate.py"
for c in schema descriptions field-coverage citation-completeness; do python3 "$V" $c < "$CAND"; done
python3 "$V" rule-a  --kind human  < "$CAND_H";  python3 "$V" rule-a  --kind system < "$CAND_S"
python3 "$V" persona --kind human  < "$CAND_H";  python3 "$V" persona --kind system < "$CAND_S"
python3 "$V" forbidden < "$CAND_H"
python3 "$V" citations --repo-name "<REPO.name>" < "$CAND"
```

Exit 0 pass · 2 fail → fix in place from `errors[].fix`, rerun (max 2 rounds, then FAIL_VALIDATE) ·
3 tool missing → `audit.warnings[] {type:"validators_unavailable"}`. Plus two checks the script cannot
do: every `Class/method` in `apis[]` exists in the Apex you read (method name exact), and every
`callout:` names a credential that exists in `namedCredentials/` (else note it as a boundary).

## Phase 7 — Write both payloads to disk

`OUTPUT_PATH_HUMAN` (human / External System half) and `OUTPUT_PATH_SYSTEM`. Identical Outcome name
and platform.

## Phase 8 — Write through sync-nodes (one transaction)

Combine the personas of both files into one payload in `WORK` with python (never through a shell
variable), then:

```bash
RESULT=$(python3 "$SYNC_SCRIPT" functional "$WORK/sync_payload.json" --project "$PROJECT_UUID" --api-base "$API_BASE")
```

Run it in the foreground (timeout ≥ 300000 ms) and wait for its JSON line. Exit 0 = written;
2 = refused: fix the named entries once and rerun; 1 = FAIL_UPSERT. If `WRITE: no`, skip this phase.

## Phase 9 — Return ONE line

```
OK · EP "<id>" [<PERSONA>] · created: <n> · reused: <n> · human <S> scenarios / <A> actions + system <S> scenarios / <A> actions | Outcome "<name>" | seams: <Class/method>, … | boundaries: <named credentials / standard actions> | paths: <human>, <system>
FAIL_VALIDATE · EP "<id>" · last_check: <check> · errors: <n> · paths: …
FAIL_UPSERT · EP "<id>" · http: <status> · note: <first problem, 100 chars>
```

---

## Salesforce reading notes

- **Both export formats.** Source format: `X.cls` + `X.cls-meta.xml`, `flows/X.flow-meta.xml`,
  `objects/Obj/fields/F.field-meta.xml`. Metadata API format: `flows/X.flow`, `objects/Obj.object`
  (fields inline), `customMetadata/Type.Record.md` (XML, not Markdown).
- **Object and field labels** come from `objects/` — use the label in human action names
  ("Enter the Annual Revenue"), the API name (`AnnualRevenue`, `Tier__c`) in System descriptions.
- **Lightning Data Service** (`lightning-record-form`, `getRecord`, `updateRecord`) is a platform
  read / write with no Apex: model it as a System action with `apis[]` `{type: "DML" | "SOQL",
  url: <Object>}` and note `via Lightning Data Service`.
- **Test classes** (`@isTest`) are not behaviour; read them only to learn expected values.
- **Managed-package namespaces** (`ns__Field__c`, `SvcCopilotTmpl__Flow`) are outside the export:
  boundaries, not code to read.
