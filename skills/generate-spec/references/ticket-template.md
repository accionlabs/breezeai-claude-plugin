# Ticket template

The description `generate-spec` writes. Keep the headings and their order: the Scope Analysis agent and
`/breeze:generate-code <KEY>` read this structure, and reviewers learn to scan it. Use the base template for a
**Story**; the variants below replace or add sections for other issue types.

Rules for the content:

- Use the graph's exact names for personas, outcomes, scenarios, pages, services, tables and functions (in
  `backticks` for code and data names). A name that matches the graph lets Scope Analysis map the ticket with
  high confidence.
- Mark every reused or changed node `existing` / `changed` / `new`.
- Acceptance criteria are testable: Given / When / Then, one behaviour each, including the error paths. Write
  criteria for the *new* behaviour, plus one criterion per existing behaviour the change could break.
- Leave out implementation design (classes, frameworks). Name *where* the change lands, not *how* to code it.
- Omit a section only when it is genuinely empty; write "None" for Dependencies and Open questions rather than
  dropping them, so readers know they were checked.

---

## Base template (Story)

```markdown
## Summary
As a <Persona> on <platform>, I want <capability>, so that <outcome>.

## Personas
- <Persona> — <new | impacted> — <what changes for them>

## Background
<Why this is needed, in two or three sentences. Link the source: BRD section, document, Figma, parent epic.>

## What exists today
| Capability | Status | Evidence |
|---|---|---|
| <capability> | Exists / Partly exists / In code, not documented / Documented, not built / Not found / Can't tell | <scenario, route, function, page — or the places searched> |

## Scope
**In scope**
- <capability — only the part that does not already exist>
**Out of scope**
- <explicitly excluded item, including capabilities that already exist>

## Acceptance criteria
1. Given <context>, when <action>, then <result>.
2. Given <context>, when <invalid action>, then <error result>.
3. Existing: given <context>, when <existing action>, then <existing result still holds>.

## Business rules
- <rule with exact values: limits, formulas, states, timings, permissions>

## Existing behaviour (reuse — must keep working)
- Functional: Scenario "<name>" — actions "<a>", "<b>" (existing)
- Design: Page "<name>", component "<name>" (existing)
- Architecture: <Service / queue / store> (existing)
- Data: `<table>`.`<column>` (existing)
- Code: `<function or file>` in `<repository>` (existing)

## Changes by layer
- Functional: Scenario "<name>" (<new | changed>) — <what>
- Design: <page / component> (<new | changed>) — <what>
- Architecture: <service / queue / store> (<new | changed>) — <what>
- Data: `<table>` (<new | changed>) — <what; note migrations>
- Code: <area / repository> (<new | changed>) — <what>
- API: `<METHOD> <url>` (<new | changed>) — <request / response change>

## Dependencies
- <other ticket, team, service, contract, data migration, feature flag> — or "None"

## Non-functional requirements
- <performance, security, audit, accessibility, localisation> — or omit

## Open questions
- <question> — owner: <role> — blocking: <yes | no> — or "None"

## Sources
- <Jira / document / Figma / Confluence reference>
- Specified with Breeze generate-spec on <date> against project <project name> (<greenfield | brownfield | mixed>)
```

---

## Variants

**Task** (technical work) — replace *Summary* with `## Goal` (one sentence: what changes and why). *Personas* is
usually `System` or none. Acceptance criteria are verifiable outcomes ("the job runs on its own worker",
"p95 below 300 ms") rather than user behaviour. Keep *Changes by layer* and *Existing behaviour*.

**Bug** — replace *Summary* with:

```markdown
## Problem
<one sentence>

## Expected behaviour
<what should happen — cite the Scenario / Action that describes it, if the graph has one>

## Actual behaviour
<what happens instead>

## Steps to reproduce
1. …

## Where it happens
- Scenario "<name>" → `<METHOD> <url>` → `<handler / service>` in `<repository>`
```

Keep *Acceptance criteria* (the fixed behaviour plus a regression check), *Existing behaviour*, *Open questions* and
*Sources*. Drop *Scope*, unless the fix is partial.

**Epic** — *Summary*, *Background*, *What exists today*, then:

```markdown
## Child tickets
| # | Ticket | Capability | Status today | Depends on |
|---|---|---|---|---|
| 1 | <KEY or "to create"> | <capability> | <verdict> | <#> |
```

Plus *Out of scope*, *Dependencies*, *Open questions* and *Sources*. The acceptance criteria live on the child
tickets, which use the Story or Task template.

**Spike** — `## Question` (what must be learned), `## What the graph already tells us` (the presence matrix and
evidence), `## Time box`, `## Output` (the decision or document expected), *Open questions*, *Sources*.

---

## Ready

Check before calling a ticket ready, and show the result with the draft:

- [ ] Every persona is an existing graph persona, or explicitly agreed as new.
- [ ] Every capability has a presence verdict with evidence. No *Not found* without the places searched, and no
      *Can't tell* left unexplained.
- [ ] Scope covers only what does not already exist.
- [ ] Acceptance criteria are testable, include error paths, and protect each existing behaviour the change touches.
- [ ] Names match the graph (personas, scenarios, pages, services, tables).
- [ ] Dependencies are listed or "None".
- [ ] No open blocking question.
- [ ] Small enough to ship on its own. Otherwise split it, or turn it into an epic with child tickets.
