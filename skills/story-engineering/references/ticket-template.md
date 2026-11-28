# Ticket template

The description `story-engineering` writes. Keep the headings and their order: the Scope Analysis agent and
`/breeze:generate-code <KEY>` read this structure, and reviewers learn to scan it.

Rules for the content:

- Use the graph's exact names for personas, outcomes, scenarios, pages, services, tables and functions (in
  `backticks` for code and data names). A name that matches the graph lets Scope Analysis map the ticket with
  high confidence.
- Mark every reused or changed node `existing` / `changed` / `new`.
- Acceptance criteria are testable: Given / When / Then, one behaviour each, including the error paths.
- Leave out implementation design (classes, frameworks). Name *where* the change lands, not *how* to code it.
- Omit a section only when it is genuinely empty; write "None" for Dependencies and Open questions rather than
  dropping them, so readers know they were checked.

---

```markdown
## Summary
As a <Persona>, I want <capability>, so that <outcome>.

## Personas
- <Persona> — <new | impacted> — <what changes for them>

## Background
<Why this is needed, in two or three sentences. Link the source: BRD section, document, Figma, parent epic.>

## Scope
**In scope**
- <capability>
**Out of scope**
- <explicitly excluded item>

## Acceptance criteria
1. Given <context>, when <action>, then <result>.
2. Given <context>, when <invalid action>, then <error result>.

## Business rules
- <rule with exact values: limits, formulas, states, timings, permissions>

## Existing behaviour (reuse — must keep working)
- Functional: Scenario "<name>" — actions "<a>", "<b>" (existing)
- Design: Page "<name>", component "<name>" (existing)
- Architecture: <Service / queue / store> (existing)
- Data: `<table>`.`<column>` (existing)
- Code: `<function or file>` (existing)

## Changes by layer
- Functional: Scenario "<name>" (<new | changed>) — <what>
- Design: <page / component> (<new | changed>) — <what>
- Architecture: <service / queue / store> (<new | changed>) — <what>
- Data: `<table>` (<new | changed>) — <what; note migrations>
- Code: <area / repository> (<new | changed>) — <what>

## Dependencies
- <other ticket, team, service, contract, data migration, feature flag> — or "None"

## Non-functional requirements
- <performance, security, audit, accessibility, localisation> — or omit

## Open questions
- <question> — owner: <role> — or "None"

## Sources
- <Jira / document / Figma / Confluence reference> 
- Reviewed with Breeze Story Engineering on <date> against project <project name>
```
