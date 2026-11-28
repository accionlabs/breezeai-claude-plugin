---
name: generate-spec
description: >
  Help business analysts turn a requirement into an accurate, complete, development-ready ticket, grounded in
  the actual system. Takes an existing Jira ticket to refine (key or URL) or new requirement text / a document,
  runs analyze-functional, analyze-design and analyze-architecture in report mode plus the code and data checks, and
  merges what they find into one report: the personas
  involved, what already exists to reuse, gaps, conflicts, dependencies and open questions. After the analyst
  resolves them, it writes the ticket description in a fixed structure that Breeze's Scope Analysis agent and
  `/breeze:generate-code <KEY>` consume, and — only on approval — updates the Jira ticket or creates new ones.
  It does not write to the Breeze graph. Use when: "refine this ticket", "review PAY-482", "draft a story for X",
  "is this requirement ready", "write the ticket for this requirement", "spec out this story / task / epic",
  "check this BRD section before we raise tickets". (To document the existing system as an FRD, use
  `/breeze:generate-docs`.)
---

## Project

This skill is project-bound — it needs a `projectUuid`. Resolve it per `CLAUDE.md` at the plugin root: a `--project <name|uuid>` flag, a bare UUID, or a natural-language project hint in the prompt → otherwise the `projectUuid` in `.breeze.json`. A per-invocation override applies to that invocation only and must NOT mutate `.breeze.json`. If no project resolves, list accessible projects via `Call_List_Project_` and ask the user to pick (or run `/breeze:project setup`). Announce the active project on the first response line: `Project: <name> (<uuid>)`. Auth handling on Breeze MCP 401s is also covered in `CLAUDE.md` (point the user at `/breeze:project auth`).

# Generate Spec — development-ready tickets

**Goal:** a ticket a developer — or `/breeze:generate-code <KEY>` — can build from without coming back with
questions. Most delivery problems start with a ticket that missed a persona, an existing behaviour, a
dependency or a conflict; this skill finds those *before* the ticket reaches development.

**Where it sits:**

```
analyst ──► /breeze:generate-spec ──► Jira ticket (structured)
                                            │ ticket updated
                                            ▼
                               Scope Analysis agent (saves the ticket's scope)
                                            ▼
                     developer ──► /breeze:generate-code <KEY>  ──► PR
                                            ▼
                     Merge Validation (PR inside scope?) ──► merge ──► KG Sync (graph updated)
```

**What this skill never does:** it does not create or update Breeze graph nodes. The graph describes what
the system *does*; a requirement is not built yet. KG Sync updates the graph after the merge. (To capture
requirement documents into the graph for a greenfield project, use `/breeze:analyze-functional --write`.)

---

## Step 1 — Take the input

| Input | What to do |
|---|---|
| **Jira key or URL** (`PAY-482`, `…/browse/PAY-482`) | **Refinement mode.** Fetch the ticket with the Atlassian MCP (`getJiraIssue`): summary, description, acceptance criteria, issue type, status, labels, components, comments, linked issues, parent/epic. Keep the original description verbatim — it is preserved on write-back (Step 6). If the Atlassian MCP is not connected, ask the user to paste the ticket. |
| **Text, a pasted spec, or a document** | **Drafting mode.** Use it as the requirement. For a document already uploaded to the project, use `Documents` to read the relevant section. |
| **Images, Figma, screenshots** | Run `/breeze:visual-to-text` first, then pass its stories here. Say so and stop. |

When the requirement is large (a BRD section, an epic), list the distinct capabilities it contains and agree
with the user which one(s) to engineer in this run — one ticket per independently shippable capability.

## Step 2 — Understand the requirement

Extract, in plain language:

- **Actors** — every role mentioned ("customer", "admin", "the system", another system).
- **Intents** — what each actor must be able to do or what must happen.
- **Business rules** — limits, validations, formulas, states, permissions, timings.
- **Data** — the entities and fields it reads or changes.
- **Non-functional needs** — performance, security, audit, accessibility, localisation.
- **Unclear points** — anything a developer would have to guess.

## Step 3 — Ground it in the system

Run the per-layer analysis skills in **report mode** (they write nothing — see
[`../shared/analysis-modes.md`](../shared/analysis-modes.md)), plus the code and data checks, and collect one layer
report from each:

| Layer | How | Reference |
|---|---|---|
| Functional | `analyze-functional`, report mode (Steps 1–2.5) | [`../analyze-functional/SKILL.md`](../analyze-functional/SKILL.md) |
| Design | `analyze-design`, report mode (Steps 0–2.5) | [`../analyze-design/SKILL.md`](../analyze-design/SKILL.md) |
| Architecture | `analyze-architecture`, report mode (Steps 1–5) | [`../analyze-architecture/SKILL.md`](../analyze-architecture/SKILL.md) |
| Code | impact-analysis Step 2.3 (code graph deep-dive) | [`../impact-analysis/SKILL.md`](../impact-analysis/SKILL.md) |
| Data | impact-analysis Step 2.4 (data layer, schema side) | [`../impact-analysis/SKILL.md`](../impact-analysis/SKILL.md) |

- Pass every layer the same requirement statement from Step 2, and the ticket key when there is one.
- Run the layers in parallel when sub-agents are available (one per layer); otherwise one after another. Each returns
  only its layer report — not its working notes.
- The layer skills do **not** ask their own clarification questions here; they return them under *Questions*, and
  this skill asks them once, together, in Step 5.
- A layer with no graph for this project (no design graph, no architecture graph, no code onboarded) reports that —
  "nothing found" is not "nothing affected".
- Never run a layer skill in write mode from this skill.

## Step 4 — Report

Merge the five layer reports into one, de-duplicating items that two layers found, and show it in this order:

```
Requirement: <one sentence>

Who needs this
  <Persona>        NEW | IMPACTED     <why, one line>

Already in place — reuse
  Functional   <scenario / actions that already do part of this>
  Design       <pages / components>
  Architecture <services / queues / stores>
  Data         <tables / indexes / collections>
  Code         <functions / classes / files>

Missing — new work
  <layer>      <what has to be built>

Conflicts
  <requirement says X> vs <graph: scenario/action says Y>

Terminology
  "<term in requirement>" → use "<graph term>"

Dependencies & risks
  <other teams, services, data migrations, contracts, feature flags>

Questions for the product owner
  1. …
```

Every "reuse", "conflict" and "dependency" line names the graph node it came from. Keep the report about the
requirement — no implementation design.

## Step 5 — Refine with the analyst

Walk the analyst through the conflicts and questions one by one. For each: keep, change or drop the
requirement; record the answer. Offer the graph term for each terminology mismatch. Re-run the relevant part of
Step 3 when an answer changes the scope (a new persona, a new data entity).

Repeat until there are **no open conflicts** and every remaining question is either answered or explicitly
accepted as out of scope. Questions the analyst cannot answer now stay in the ticket under *Open questions*,
and the ticket is marked not ready (Step 6).

## Step 6 — Write the ideal ticket

Write the ticket description using [references/ticket-template.md](references/ticket-template.md) exactly —
the section order and headings are what downstream agents look for. One ticket per independently shippable
capability; when the requirement splits, draft each and show how they relate (blocks / relates to).

Show the drafted ticket(s) in full and ask what to do with them:

- **Refinement mode:** update the ticket's description (the original text is kept at the end), optionally
  set the summary and add acceptance criteria, labels and links. Or post the refined version as a comment
  instead, if the team prefers.
- **Drafting mode:** create the ticket(s) in a Jira project and issue type the analyst names, linked to an
  epic when given. Or just hand back the text.

Follow [references/jira-write-rules.md](references/jira-write-rules.md): **no Jira write without explicit
confirmation**, never delete content, one confirmation per ticket.

## Step 7 — Hand over

Tell the analyst what happens next:

- Updating or creating the ticket triggers the **Scope Analysis** agent (where it is set up for the project),
  which saves the ticket's scope and posts its impact report on the ticket.
- When the ticket is ready, a developer runs **`/breeze:generate-code <KEY>`**, which builds from that scope.
- Questions left open are listed on the ticket; the ticket should not move to "Ready" until they are answered.
