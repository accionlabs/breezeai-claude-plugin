# Design graph for a Salesforce org — notes for design sub-agents

Pass this file to every `design-from-ui-structuring-agent` run on a Salesforce org, with the page and
component registries from `sf_design_registry.py`. Copy page and component names **exactly** from the
registries; report screens missing from them as `newPages`.

## Where the UI is

| Surface | Files | Page in the registry |
|---|---|---|
| Lightning web component | `lwc/<name>/<name>.html` (markup), `.js` (state, Apex calls), `.js-meta.xml` (targets, label) | the Lightning page / tab that holds it |
| Lightning page | `flexipages/<Name>.flexipage(-meta.xml)` — regions and the components in them | `"<label>"` (App/Home → DASHBOARD, Record → DETAIL) |
| Custom tab | `tabs/<Name>.tab` with `<lwcComponent>` | `"<tab label>"` |
| Utility bar item | `flexipages/<App>_UtilityBar` | `"<component> Utility Panel"` (panel) |
| Screen Flow | `flows/<Name>.flow(-meta.xml)` — `<screens>` with `<fields>` (`fieldType`, `extensionName`) | `"<flow label> — <screen label>"` (dialog) |
| Agentforce (employee) | planner bundle topics / actions; no markup | `"Agentforce Assistant Panel"` |
| Agentforce (customer) | planner bundle + messaging deployment | `"<agent label> Chat Window"` |
| Agent rich output | LWC with target `lightning__AgentforceOutput` | inside `Agent Conversation` |
| Experience site auth | `aura/<name>/<name>.cmp` | `"Login"`, `"Forgot Password"`, `"Self Register"` |

## Flows and pages

- A **UserJourney** is one functional Scenario. Its **Flows** are the ways to finish it: e.g. from
  the Lightning page vs. from the agent panel.
- **Pages** follow the steps: opening a record page, the dialogs of a screen Flow in order, the
  agent panel for an agent turn.
- LWC sections switched by tabs (`lightning-tabset`) or `if:true` are **one page**; they are
  components of that page, not separate pages.
- Navigation with `NavigationMixin` (`standard__recordPage`, `standard__navItemPage`) goes to another
  page in the registry; use its name.

## Components

- Custom LWC with Apex calls, `@wire` or reactive state → ORGANISM (as in the registry).
- `lightning-*` base components → ATOM with `designSystemRef` = the tag (Salesforce Lightning Design
  System). Do not invent molecules for simple base-component groups.
- Screen Flow fields → the `Flow …` atoms; a custom LWC inside a Flow screen → that LWC's component.
- Agent conversations → `Agent Conversation` (organism) with `Chat Message Input`,
  `Chat Message Bubble`, `Suggested Action Chip`, and the agent-output LWCs.
- Standard record-page components (`highlightsPanel`, `relatedList…`, `activityPanel`) are platform
  chrome: leave them out unless an action of the scenario uses them.

Citations: `<repo name>/<path>` of the `.html` / `.js` / `.flexipage` / `.flow` file read.
