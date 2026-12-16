---
name: onboard-documents
description: >
  Build the Breeze functional, design and architecture graphs from requirement documents — a local
  folder, a Confluence space or page tree, a Jira project or epic, Google Drive / SharePoint, URLs, or
  any source an MCP server or API can read. Fetches each item as Markdown (keeping a link back to its
  source), gives readiness hints for every document (acceptance criteria, explicit values,
  table columns, name patterns, size), plans the order, the graphs per document, exclusions (epics,
  READMEs, summaries) and splits, uploads, starts one generation run per document, polls and retries,
  then audits the result (empty tables, pattern names, duplicates, uncited nodes) and re-runs only the
  gaps. Resumable: state in `.breeze/documents/plan.json`. Use when: "onboard documents", "build graphs
  from these specs / stories / BRD", "import this Confluence space", "generate the graph from Jira
  epic X", "upload requirement documents", "greenfield project from documents", "re-sync changed pages".
argument-hint: "[folder | files | Confluence space/page URL | Jira JQL/epic/project | URLs] [--upload-only] [--auto-apply | --review] [--autonomous] [--project <uuid>]"
---

## What this skill does

Turns a set of requirement documents into graphs, the way a careful person would do it by hand:

```
Step 1  Source     fetch every item (local / Confluence / Jira / Drive / URL / any MCP) → Markdown files
Step 2  Check      readiness hints per document (advice, never a blocker)   (gate G1: go ahead or fix some)
Step 3  Plan       order, graphs per document, exclusions, splits            (gate G2: approve)
Step 4  Upload     Manage_Document upload, then wait for indexing (List_Documents)
Step 5  Run        Manage_Document_Runs start, in plan order; poll; retry errors once
Step 6  Audit      empty tables, pattern names, duplicates, uncited nodes → re-run only the gaps
Step 7  Coverage   sample documents: their criteria and values vs the graph → % covered
Step 8  Report     counts, time, coverage, hints left, next steps
```

The helper `scripts/docs_plan.py` (stdlib Python) keeps the plan: run it as
`python3 <skill dir>/scripts/docs_plan.py <command>` from the workspace (not inside a source folder).

| Command | What it does |
|---|---|
| `check <folder|files>…` | Types each document, gives readiness hints, suggests graphs, exclusions and order; adds it to the plan. A file that changed since its upload is marked for re-upload. |
| `show [--all]` | The plan as a table, then the hints. |
| `set <key> field=value…` | Records a result: `documentId`, `indexing`, `runId`, `runStatus`, `include`, `graphs`, `order`, `audit`, `note`. |
| `next upload|index|run|audit` | The documents still waiting for that stage, in order (one JSON line each). |
| `split <key>` | Splits a large Markdown file at its `##` headings; the parts replace it in the plan. |

**Resume rule:** if `.breeze/documents/plan.json` exists, run `show` first and continue from the first
unfinished stage. Never upload a document again that already has a `documentId` unless `check` marked it
changed.

## Project

Project-bound: resolve the project per `CLAUDE.md` at the plugin root and announce it on the first line.

## Gates

| Gate | Interactive: show and ask | `--autonomous` |
|---|---|---|
| **G1 Readiness** (Step 2) | The hints, grouped; the user goes ahead, or fixes the documents they think worth it | Go ahead; summary documents stay excluded |
| **G2 Plan** (Step 3) | Order, graphs per document, exclusions, splits, `auto_apply` | Take the suggestions; `auto_apply=true` unless `--review` was given |
| **G3 Re-runs** (Step 6) | The gaps found and the documents to re-run | Re-run each gap once |

Record every decision in the plan (`set <key> note=...`).

---

## Step 1 — Source

Every source ends as Markdown files under `.breeze/documents/source/`, one item per file, each starting with:

```
---
title: <item title>
source_url: <link to the item>
source_type: confluence | jira | gdrive | sharepoint | url | local | <other>
source_version: <page version, issue updated time, file revision>
---
```

`check` reads this header, and Step 4 passes it to `Manage_Document` so each document (and the graph
nodes built from it) traces back to its source and a later re-sync can tell what changed.

| Source | How to fetch | One file per |
|---|---|---|
| Local folder or files | Use them in place; no copy. `.pdf`, `.docx`, `.pptx`, `.xlsx` and images are uploaded as they are (not checked). | file |
| Confluence space or page tree | Atlassian MCP: search with CQL (`space = X` or `ancestor = <page id>`), then read each page's body as Markdown. Order = the page tree. | page (skip index pages that only list children) |
| Jira project, epic or JQL | Atlassian MCP: search with JQL (`"Epic Link" = X`, `parent = X`, `project = X AND type in (Story, Task)`); read each issue's summary, description and acceptance criteria field. Order = rank or key. Epics are context, not uploads (add the epic's goal to each story's file as a short "Context" line). | story / task |
| Google Drive, SharePoint, a website | That service's MCP server, or a plain fetch for public URLs; convert to Markdown. | document / page |
| Anything else | Any MCP server or API that returns text. Ask the user which tool reads it if none is obvious. | item |

Keep the source's own wording; only convert formatting. Never put credentials or tokens in the files.
A source that needs a login the session doesn't have: tell the user which MCP server to connect.

## Step 2 — Readiness check

```bash
python3 <skill dir>/scripts/docs_plan.py check .breeze/documents/source   # or the local folder / files
```

It applies [references/readiness-checklist.md](references/readiness-checklist.md) and gives **hints**
per document. Hints are advice, never a blocker: documents are written for people, not for this check,
and most build fine as they are. The hints point at what is likely to be lost:

- **summary documents** (epics, READMEs, appendices, indexes): excluded by default because they repeat
  other documents and create duplicate nodes; include one with `set <key> include=true`;
- **near-duplicates** (one document mostly inside another);
- **large** documents (over ~20k characters): some values may get lost; `split <key>` usually helps;
- **no acceptance criteria found**, **few explicit values**;
- **open items and name patterns** (`TBD`, `<consumer>`, `rpt_*`): a pattern may become a node named after
  it. Many are harmless (a parameter in a URL, a format like `<locale>`): judge them, don't chase them all;
- **tables without columns**: the table would be created with no columns.

Show the hints grouped by kind, with counts and two or three examples each, not one line per document
(gate **G1**). Then go ahead unless the user wants to fix some first (re-run `check` after). The ones
most worth fixing are tables without columns, very large documents and real name patterns: those
lowered the reference run's scores (see "Expected results").

## Step 3 — Plan

`check` suggests, and `show` displays:

- **Order:** shared and foundation documents first (glossary, contract, conventions, data model), then
  the rest by name with ticket numbers in natural order. For Confluence, the page tree; for Jira, rank.
- **Graphs per document**, from its content:
  - `functional` for every story, spec and contract;
  - `architecture` when it names services, queues, storage, integrations or tables;
  - `design` with every `functional`, whether or not the document names screens. The run creates design only
    for scenarios a person performs; System and External System scenarios get none. Turn it off only when the
    user asks: **design has to be on in a document's first run**. A later run with design adds none to the
    scenarios that already exist, and may add near-duplicate scenarios. `show` warns about documents that are
    about to run without it.
- **Exclusions** and **splits** from Step 2.

Change anything with `set` (e.g. `set INS-405-quote.md 'graphs=["functional","architecture"]'`, or
`order=5`). Ask about `auto_apply` (gate **G2**): `false` leaves each run in review for approval in the
Breeze UI; `true` writes the changes directly, which suits a new project built from many documents.
Interactive: ask, `false` unless the user says yes (or `--auto-apply` was given). `--autonomous`: `true`,
since nobody is there to approve each run and each document's nodes should be in the graph
before the next one runs; `--review` keeps the runs in review instead.
With `--upload-only`, stop after Step 4: the documents become searchable (`Search_Documents`) and no graphs
are built.

## Step 4 — Upload

For each line of `next upload`:

- Text files: `Manage_Document` `action="upload"`, `file_name` = the file name, `content` = the file text,
  plus `source_url` / `source_type` / `source_version` from its header. Record `set <key> documentId=<id>`.
- Binary files (PDF, Office, images): `content_encoding="base64"`. Over a few MB, ask the user to upload
  them in the Breeze UI and record the `documentId` they get (find it with `List_Documents search=<name>`).
- A changed document (`changedSince`): upload the new file and record the new `documentId`. Tell the
  user the old one is still there; delete it (`Manage_Document action="delete"`) only if they agree.

Then poll `List_Documents` (`project_uuid`, `status="inprogress"`) every ~30 s until none are left;
record `set <key> indexing=done` (or `error` with the `indexingMessage`, and stop for that document).

## Step 5 — Run

Start the documents from `next run` with `Manage_Document_Runs` `action="start"`, in plan order, in
batches of up to 25 (`documents=[{"document_id": …, "graphs": […]}]`, `auto_apply` from G2). The project
processes runs one at a time, so batching only saves calls. Record each `runId` and `runStatus`.
Runs are started as the signed-in user (SSO or personal API key), who needs the Owner or Admin role on
the project; a refusal means they don't have it: ask a project Owner to start the runs or grant the role.

Poll `action="status"` with the open `run_ids` every 60 s; record each final state:

| runStatus | Meaning | Next |
|---|---|---|
| `queued`, `running` | Working | Keep polling |
| `review` | Waiting for approval (auto_apply false) | Tell the user to approve in the UI; count it as done for this skill |
| `applied` | Written to the graphs | Audit |
| `error` | Failed | `action="retry"` once (records a new runId); a second error is reported, not retried |
| `cancelled`, `rejected` | Stopped by someone | Report; don't retry |

A run that stays `running` for 40 minutes: report it and carry on with the others. For many documents,
report progress as counts (`applied=…, running=…, error=…`), not per document.

## Step 6 — Audit

Check what the runs produced, then re-run only the gaps (gate **G3**):

| Check | How | Fix |
|---|---|---|
| Empty tables | `Get_DataLake_Schema_Nodes` label `DDLTable` for each data lake; `columnCount` = 0 | Re-run the documents that define that table with `graphs=["architecture"]`; if the document has no column list, it is a document gap (Step 2) |
| Pattern names | `Get_Architecture_Nodes_By_Label` / `Get_Functional_Nodes_By_Label` with a `$contains` filter on `<`, `*`, `TBD` | Rename or delete the node with the user; fix the document |
| Duplicates | Siblings with the same or nearly the same name (same parent), duplicate columns in one table | Merge (`Merge_Functional_Nodes`) or delete with the user |
| Human scenarios without design | `Get_Functional_Nodes_By_Label` label `Scenario`: those whose `isDesignGenerated` is not true, leaving out the System and External System personas (the persona is the first line of `embedText`). Report the count and % overall and per document (`citationRefs`) | Don't re-run the document: that adds no design to existing scenarios. With the user's yes, create it for those scenarios with `/breeze:analyze-design --write`. Permission statements from a shared contract ("Admin can view policies") are often covered by another document's screens: list them apart |
| Uncited or failed graphs | `List_Documents`: a graph with `error` or `warnings` such as `uncited`, `left_out` | Retry, or re-run that graph |

Record `set <key> audit=ok` or `audit="<what was wrong>"`.

## Step 7 — Coverage

For a sample of documents (default 5, plus a few documents with hints from Step 2), list the document's
acceptance criteria and explicit values, then check each one against the graph
(`Functional_Graph_Search`, the document's nodes via `Search_Documents document_id=<id>` for its text, and
the architecture/schema tools for tables and services):

- **covered** — in the graph as stated (values included);
- **partial** — in the graph, but a value or condition is missing or different;
- **missed** — not in the graph.

Completeness = (covered + ½ partial) / items. Name every partial and missed item with its document.

## Step 8 — Report

Documents found / excluded / uploaded / run (applied, review, error), graphs built, time taken, hints
left, coverage, design coverage (human scenarios with design / all human scenarios), and the documents to
fix and re-run. Then point to `/breeze:validate-functional-graph`,
`/breeze:generate-design-from-ui` (when a UI exists) and `/breeze:search`.

## Expected results

Reference run (December 2026): a greenfield insurance platform, 193 Markdown tickets in 22 epics, run one
at a time with this flow by hand. 26 documents were graded item by item.

| Graph | Completeness | Accuracy |
|---|---|---|
| Functional | 99% (96% on a strict check of every value) | 97% |
| Architecture | 82% | 94% |

The losses came from what the Step 2 hints now point at: tables named without columns (37 of 101 tables empty), a
36k-character shared contract (74% on the strict check), and name patterns saved as real nodes
(`dlq:<consumer>`, `rpt_*`). Stories with numbered acceptance criteria scored 99–100%.

## What this skill does NOT do

- Build graphs from code (`/breeze:onboard-repository`, then `/breeze:onboard-project`).
- Approve runs in review: that is the user's decision in the Breeze UI.
- Delete documents or graph nodes without the user's explicit yes.
