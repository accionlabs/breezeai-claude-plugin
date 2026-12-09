---
name: generate-functional-from-salesforce
description: >
  Build the functional graph (both halves: the people who use the org and the org's own
  automation, joined under one Outcome), the architecture graph (8 layers + the object schema as
  DataLake tables with lookups as foreign keys) and the page / component registries for the design
  graph from a Salesforce org's metadata: an SFDX project (force-app/…) or an mdapi retrieve
  (unpackaged/…), also when the Salesforce code is a small part of a bigger repo. A deterministic
  inventory script lists every entry point (LWC / Aura a person opens, Agentforce agents and their
  topics/actions, screen Flows, Visualforce, Apex REST, triggers, record-triggered / scheduled /
  platform-event Flows, Schedulable / Queueable / Batchable Apex, invocables, email services) and
  links them (pages, apps, utility bars, permission sets and profiles that grant their Apex, Flow
  and agent targets). Personas come from agent audience, apps, pages and access grants. One
  `salesforce-flow-structuring-agent` run per group of entry points traces markup → Apex → SOQL /
  DML / callouts / events and writes both halves through sync-nodes. Use when: Salesforce org,
  SFDX / mdapi export, LWC, Apex, Agentforce, "generate functional from salesforce",
  "salesforce architecture", "onboard a salesforce org".
argument-hint: "[path to the org export(s)] [--autonomous] [--write|--dry-run]"
---

> ### Is this the right skill?
> | Code | Use |
> |---|---|
> | **◀ Salesforce metadata (`*.cls`, `lwc/`, `aura/`, `flows/`, `bots/`, `genAiPlannerBundles/`, `objects/`) — THIS SKILL** | `/breeze:generate-functional-from-salesforce` |
> | A web or mobile app that **calls** Salesforce over REST (no org metadata in the repo) | `generate-functional-from-ui` / `-from-backend`; Salesforce is an External System boundary |
> | A repo with a small `force-app/` next to other code | this skill for the `force-app/` part, the routed skill for the rest (onboard-project splits them into units) |

## Why a separate skill

Salesforce has no network seam between "UI" and "backend": a Lightning component calls Apex in
the same org, an agent action runs an invocable method or a Flow, and a record save fires
triggers and Flows in one transaction. The SPA and backend skills would each see half of it and
never join. Here one agent traces each entry point end to end and writes both halves under one
Outcome; the join key is the Apex seam `Class/method` (see
[references/salesforce-mapping.md](references/salesforce-mapping.md)).

Much of an org is declarative XML (Flows, agents, FlexiPages, permission sets), which the code
graph only partly covers. So discovery is a **script over the files on disk**, not graph search;
the code graph is used for citations and for finding callers.

## Project and inputs

Project-bound per the plugin's `CLAUDE.md` (`--project`, else `.breeze.json`). Run from a
**workspace** (onboard-project layout). Needs, per org:

- the org export on disk (a working copy under `.breeze/src/<repo>` when onboard-project made one);
- the **indexed repo name** and **code ontology id** (citations use `<repo name>/<path>`), from
  `Call_List_Repositories_` or onboard-project's `sources`;
- a **platform** label per org (`"support org"`, `"sales org"`, …): written on every Outcome, so two
  orgs with the same capability keep separate Outcomes. One org → use its name or `"salesforce"`.

The API key (`BREEZE_API_KEY` or `.breeze.json`) is needed by sync-nodes and the schema ingest.
Never print it.

Scripts live in `scripts/` (stdlib Python 3; run with `python3 -I`). State goes to `.breeze/sf/`.

## Steps

```
S1  inventory          sf_inventory.py per org                         → <repo>.inventory.json
S2  personas + groups  sf_plan.py → decide personas, outcomes, runs  ⛔ (gate unless --autonomous)
S3  config + briefs    sf-config.json, sf_brief.py per run
S4  functional         one salesforce-flow-structuring-agent per run, ≤ 9 in parallel
S5  reconcile + check  duplicates, persona descriptions, joins, validate-functional-graph
S6  architecture       services.json → sf_architecture.py → sync_nodes ops → schema ingest
S7  design             sf_design_registry.py → generate-design-from-ui (registries given)
S8  report             coverage, findings, boundaries, export gaps
```

S6 needs only S1 and can run while S4 runs. Record progress in onboard-project's plan
(`plan.py set …`) when one exists.

### S1 — Inventory

```bash
python3 -I <skill>/scripts/sf_inventory.py <org root> --repo-name <indexed repo name> \
  --out .breeze/sf/<repo>.inventory.json --summary
```

Both layouts are detected (several `*/main/default` roots are merged). Check the summary for:
entry points by kind, `missingPlanner` agents (falls back to the latest `aiAgentDefinitionVersions`),
`notPlaced` components, LWC → Apex links that don't resolve, and referenced objects or fields not
defined in the export. Those are **export gaps**: list them for the report and ask whether a fuller
retrieve exists (interactive mode), rather than guessing.

Known gap: a Schedulable / Queueable class that is only started by other Apex is not its own entry
point; it is reached from its caller. Name such classes in a run's `extra` when the caller is out
of scope.

### S2 — Personas, outcomes, run groups ⛔

```bash
python3 -I <skill>/scripts/sf_plan.py --inv .breeze/sf/<org1>.inventory.json [--inv …] \
  --out .breeze/sf/plan-draft.json
```

It prints one row per human surface (apps, pages, agent audience, the permission sets / profiles
that grant its Apex, flags) and drafts run groups. Decide:

- **Personas**: business roles, not tool names. Customer-facing agents (`EinsteinServiceAgent`,
  messaging, sites) → `Customer`. Employee agents → the role their topics serve (user admin topics →
  `IT Administrator`; case work → `Support Agent`). Apps and permission sets separate the rest
  (a `Sales_Workspace_User` set that grants a sales app → `Sales Representative`). Always add `System` and `External System`.
  Write a 1–3 sentence description for each, and compare with `Get_all_personas` (reuse a live
  name). A surface whose Apex is granted **only** through an admin profile is still modelled under
  the business persona; the access gap is a finding.
- **Canonical Outcomes** (`outcomes.json`): one list of capability names across all orgs, so
  parallel runs share names (`Resolve Customer Support Cases`, `Monitor Conversation Analytics`, …).
- **Run groups**: ≤ 8 entry points, one persona, one org. Put the system entry points that share
  Apex with a human surface in that surface's run (one walk), and system-only clusters in their own
  runs (persona System).

Interactive: show the persona matrix, outcomes and groups (gate). Autonomous: take them and log.

### S3 — Config and briefs

Write `.breeze/sf/sf-config.json` (format in `scripts/sf_brief.py`'s docstring: workspace,
pluginRoot, graphTools prefix, project, apiBase, repos with root / codeOntologyId / platform /
inventory, personas, outcomes, runs, outDir), then per run:

```bash
python3 -I <skill>/scripts/sf_brief.py --config .breeze/sf/sf-config.json --run <RUN> --out .breeze/sf/prompt-<RUN>.txt
```

`graphTools` is the prefix of the Breeze MCP tools in this session: `mcp__plugin_breeze_breeze-mcp__`
normally; another prefix when Breeze is connected under another name (sub-agents then still get
graph access through the general-purpose type).

### S4 — Functional runs

**Pilot first:** run one human entry point alone, read its two payloads and its summary, fix the
brief or the agent instructions if needed, then fan out. Per run, launch the
`breeze:salesforce-flow-structuring-agent` sub-agent (fallback: a `general-purpose` agent; the brief
points it at the agent file) with the prompt

> Read the file `<workspace>/.breeze/sf/prompt-<RUN>.txt` — it is your complete task brief. Follow it exactly.

in the background, up to 9 at once. Each returns one `OK · EP …` line per entry point plus at most 5
findings; collect the findings for S8. A run that writes into an Outcome another run is writing at
the same time is safe (sync-nodes reuses by name + platform); tell runs that share an Outcome to give
their scenarios distinct names (e.g. per brand).

### S5 — Reconcile and check

After all runs:

1. **Persona descriptions** still set (`Get_all_personas`); restore from `sf-config.json` with
   `Call_Update_Functional_Node_` when cleared.
2. **Duplicate Outcomes** per persona that differ only in wording → `Merge_Functional_Nodes`.
   Same name on two platforms is correct (two orgs), not a duplicate.
3. **Joins**: every human action with an `apis[]` `Apex` seam has a System scenario whose first
   action is `Receive <Class/method>`. `scripts/sf_join_check.py` lists the unmatched seams per
   platform; re-run the run that owns a missing System half.
4. `/breeze:validate-functional-graph` (autonomous: continue at ≥ 80 %).

### S6 — Architecture

1. Write `.breeze/sf/services.json`: per org label, the business services with their Apex classes
   (`{"<Org label>": {"<Service>": {"description", "classes": [...], "domain": [...], "category"?}}}`).
   Read the draft clusters (`--out` dir, `service-clusters-<org>.json`) from a first run without
   `--services` to choose them. Every non-test class should land in one service or be scaffold.
2. ```bash
   python3 -I <skill>/scripts/sf_architecture.py --inv .breeze/sf/<org1>.inventory.json --org "<Org label>" \
     [--inv … --org …] --services .breeze/sf/services.json --out .breeze/architecture
   ```
   Writes `architecture-inventory.json`, `ops.json` and `ddl/<org-slug>.sql` (custom, custom
   metadata and big objects + the standard objects the code uses or extends; lookups and
   master-detail as named `FOREIGN KEY` constraints).
3. `python3 <plugin>/skills/shared/sync/sync_nodes.py ops .breeze/architecture/ops.json --project <uuid> --dry-run`,
   then without `--dry-run`. Keep the returned `refs`: the DataLake ids of `<org-slug>-salesforce-database`.
4. Per org, ingest the DDL (multipart, asynchronous, 202):
   ```bash
   curl -s -X POST <apiBase>/db-ontology/stream-ingest -H "api-key: $KEY" \
     -F "file=@.breeze/architecture/ddl/<org-slug>.sql;type=application/sql" \
     --form-string projectUuid=<uuid> --form-string dataLakeId=<id> --form-string repositoryName=<repo>
   ```
5. Verify: `Get_Architecture_Nodes_By_Label(label="DataLake")` → `schemaSummary` tables match the
   DDL's `CREATE TABLE` count; `Get_DataLake_Schema_Nodes(label="DDLConstraint", filters={"constraintType": "FOREIGN_KEY"})`
   total matches the DDL's `CONSTRAINT fk_` count. To reload a schema, delete that DataLake
   node (it removes its schema), re-create it from `ops.json`, and ingest again.

### S7 — Design

```bash
python3 -I <skill>/scripts/sf_design_registry.py --inv .breeze/sf/<repo>.inventory.json \
  --platform "<platform>" --platform-id <slug> --out-dir .breeze/design
```

It writes `existingpages.<slug>.json` and `existingcomponents.<slug>.json`: Lightning pages, LWC
tabs, utility panels, screen-Flow screens (dialogs), the Agentforce panel and customer chat windows
as pages; custom LWC as organisms / molecules, Lightning base components, Flow screen fields and the
agent conversation pieces as atoms. Then run `/breeze:generate-design-from-ui` for the human
personas with these registries, the org's working copy as the UI repo, framework `lwc`, and
[references/salesforce-design.md](references/salesforce-design.md) passed to every design sub-agent.
`/breeze:validate-design-graph` afterwards.

Pilot one outcome first. Tell the design sub-agents not to write the registries (they run in parallel):
they report `newPages` / `newComponents`, and you add them to `sf_design_registry.py`'s mapping (or the
registry files) before the next wave. Run waves of ≤ 6 outcomes that do not share pages. Design only the
human personas' outcomes (System / External System have no screens). Give each sub-agent an output file name
with the persona in it: several personas share Outcome names (one per persona), and the default
`design_<outcome>.json` would overwrite. Check coverage at the end: UserJourney count = human scenario count.
Known gaps the registry cannot see: record pages reached only by `NavigationMixin` (no FlexiPage in the export)
and agents reached only through an external client; the design agents add those as `newPages`.

### S8 — Report

`.breeze/report.md`: per org the personas, outcomes, scenario / action counts, joins, architecture
and schema counts, the design coverage, and three lists:
- **Findings** from the runs (defects, access gaps such as Apex granted only by an admin profile,
  draft Flows in use, hard-coded ids, missing error paths);
- **Boundaries**: managed packages, standard actions, Data Cloud, external APIs behind named
  credentials — modelled as boundaries, not traced;
- **Export gaps**: objects / fields / planners / permission sets the code needs but the export lacks.

## Small Salesforce code inside a bigger repo

Point S1 at the folder that holds `sfdx-project.json` or `package.xml` (the inventory only reads
Salesforce metadata). Use the repo's indexed name for citations and the same platform as the rest
of the product when the org is part of one product. Callouts from the org to the product's own
services are joins (`callout:<NamedCredential>/path` ↔ the backend route) rather than boundaries:
record them in S5 with the backend skill's URL.

## Rules

- Never print the API key or tokens; never write them into files other than `.breeze.json`.
- Citations: `<indexed repo name>/<path from repo root>`, on scenarios, steps and actions only.
- One persona per payload; human and System halves are separate payloads joined by Outcome name +
  platform.
- Test classes are never entry points or callers.
