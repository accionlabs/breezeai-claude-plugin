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

## Step 0 — Know the project

Run the readiness checks in [references/graph-search-playbook.md §1](references/graph-search-playbook.md) once:
project context, repositories and their sync state, personas (human and System halves), and whether the design,
architecture and data layers are populated. Classify the project as **greenfield**, **brownfield** or **mixed**.

Say it in two lines at the top of the report, e.g. *"Brownfield: 4 repos (billing-api synced 3 days ago,
web-portal not onboarded). No design graph."* Every later "not found" is read against this: an empty or unsynced
layer gives **Can't tell**, never **Not found**.

## Step 1 — Take the input

| Input | What to do |
|---|---|
| **Jira key or URL** (`PAY-482`, `…/browse/PAY-482`) | **Refinement mode.** Fetch the ticket with the Atlassian MCP (`getJiraIssue`): summary, description, acceptance criteria, issue type, status, labels, components, comments, linked issues, parent/epic and child issues. Keep the original description verbatim — it is preserved on write-back (Step 6). If the Atlassian MCP is not connected, ask the user to paste the ticket. |
| **Text, a pasted spec, or a document** | **Drafting mode.** Use it as the requirement. For a document already uploaded to the project, use `Search_Documents` to read the relevant section. |
| **Images, Figma, screenshots** | Run `/breeze:visual-to-text` first, then pass its stories here. Say so and stop. |

**Issue type.** Take it from the ticket, or ask in drafting mode: **Story** (user-facing behaviour), **Task**
(technical work, usually the `System` persona or none), **Bug** (behaviour differs from what is expected),
**Epic** (several shippable capabilities) or **Spike** (a question to answer). The type picks the template variant
in Step 6.

**Size.** When the requirement holds several independently shippable capabilities, list them and agree which to
spec in this run. For an Epic, the output is the epic plus one child ticket per capability.

## Step 2 — Understand the requirement

Extract, in plain language:

- **Capabilities** — the distinct things that must become possible or happen. Each one gets a presence verdict in
  Step 3; keep them small enough to judge ("partial refund of a card payment", not "refunds").
- **Actors** — every role mentioned ("customer", "admin", "the system", another system), and the platform (web
  portal, admin app, mobile, API) where it applies.
- **Business rules** — limits, validations, formulas, states, permissions, timings.
- **Data** — the entities and fields it reads or changes.
- **Non-functional needs** — performance, security, audit, accessibility, localisation.
- **For a Bug** — the expected behaviour, the observed behaviour, and where it happens.
- **Unclear points** — anything a developer would have to guess.

## Step 3 — Ground it in the system

Follow [references/graph-search-playbook.md](references/graph-search-playbook.md) throughout: search in the graph's
words, confirm every absence with an exact text search, follow the two halves of a feature, and cite evidence.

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

- Give every layer the capability list and actors from Step 2, the platform, and the ticket key when there is one.
- Run the layers in parallel when sub-agents are available (one per layer); otherwise one after another. Each returns
  only its layer report — not its working notes.
- The layer skills do **not** ask their own clarification questions here; they return them under *Questions*, and
  this skill asks them once, together, in Step 5.
- Never run a layer skill in write mode from this skill.

Then build the **feature presence matrix**: one row per capability, with the verdict from the playbook §5
(*Exists*, *Partly exists*, *In code, not documented*, *Documented, not built*, *Not found*, *Can't tell*) and its
evidence. Before any *Not found*, run the playbook §3 exact searches yourself if no layer report shows them.

**For a Bug,** locate the behaviour instead: the Scenario and Actions that describe the expected behaviour, and the
code that implements them (route → handler → service, via the `HAS_API` url and code citations). The difference
between what the graph says and what the code does is often the bug.

## Step 4 — Report

Merge the layer reports and the matrix into one report. De-duplicate items that two layers found. Show it in this
order:

```
Project: <greenfield | brownfield | mixed> — <empty / stale layers>
Requirement: <one sentence>            Type: <Story | Task | Bug | Epic | Spike>

What exists today
  Capability                          Verdict                   Evidence
  <capability>                        Exists                    Scenario "<name>"; POST /refunds; RefundService.issue()
  <capability>                        Partly exists             UI half only: Scenario "<name>" (Customer); no System scenario
  <capability>                        In code, not documented   billing-api: ReminderJob.run(); no functional node
  <capability>                        Documented, not built     Scenario "<name>"; searched code in billing-api, web-portal
  <capability>                        Not found                 searched: <places>
  <capability>                        Can't tell                web-portal not onboarded

Who needs this
  <Persona> (<platform>)   NEW | IMPACTED     <why, one line>

Reuse — already built
  Functional / Design / Architecture / Data / Code   <named nodes>

New work
  <layer>      <what has to be built or changed>

Conflicts
  <requirement says X> vs <graph node "<name>" says Y>

Terminology
  "<term in requirement>" → use "<graph term>"

Dependencies & risks
  <other teams, services, contracts, data migrations, feature flags>

Questions for the product owner
  Blocking:      1. …
  Nice to know:  2. …
```

Every line names the graph node, route, path or table it came from, and every *Not found* names the places searched.
Keep the report about the requirement — no implementation design.

## Step 5 — Refine with the analyst

Walk the analyst through the conflicts and **blocking** questions first, then the rest. For each: keep, change or
drop the requirement, and record the answer. Offer the graph term for each terminology mismatch. Point out what the
presence matrix changes:

- **Exists** — maybe no ticket is needed, or the ticket is only the difference.
- **Partly exists** — the ticket covers the missing half or persona only.
- **Documented, not built** — confirm the behaviour is still wanted.
- **In code, not documented** — the ticket must keep that behaviour working, so name it under *Existing behaviour*.

Re-run the relevant part of Step 3 when an answer changes the scope (a new persona, platform or data entity).

Repeat until there are **no open conflicts** and no blocking question is left. Questions the analyst cannot answer
now stay in the ticket under *Open questions*, and the ticket is marked not ready (Step 6).

## Step 6 — Write the ideal ticket

Write the description with [references/ticket-template.md](references/ticket-template.md), using the variant for
the issue type. The section order and headings are what downstream agents look for. One ticket per independently
shippable capability. When the requirement splits, draft each one and show how they relate (blocks / relates to;
child of the epic).

Check the **Definition of Ready** (template §Ready) and show the result with the draft. A ticket that fails it is
still written, with the gaps listed. It is not presented as ready.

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
- Capabilities marked *In code, not documented* are gaps in the graph; mention them so whoever owns the graph can
  regenerate that area.
