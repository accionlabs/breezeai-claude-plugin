# Salesforce → Breeze graphs: mapping reference

Read by the orchestrator (`SKILL.md`). The per-entry-point tracing rules, the `apis[]` join forms and
the reading notes for each metadata type live in `agents/salesforce-flow-structuring-agent.md`; this
file covers what the orchestrator decides.

## Entry points (from `sf_inventory.py`)

| Kind | Human / System | What starts it |
|---|---|---|
| `lwc` / `aura` | human | exposed component placed on a Lightning page, app, tab, utility bar, quick action or site |
| `agent` | human (employee → internal persona; service agent → Customer) | Agentforce agent: one planner bundle (or the latest `aiAgentDefinitionVersions` when the bundle is missing), topics → actions → `invocationTarget` |
| `agent-output` | human | LWC with target `lightning__AgentforceOutput`: renders an agent action's rich answer |
| `screen-flow` | human | Flow with screens, launched by a quick action, a page, a button or an agent |
| `visualforce` | human | VF page with its own interaction; generated Embedded Service test pages (`ESW*`) are folded into the agent they start |
| `apex-rest` | External System → System | `@RestResource` class |
| `apex-trigger` | System | trigger on an object |
| `record-triggered-flow`, `scheduled-flow`, `platform-event-flow` | System | record-triggered / scheduled / platform-event Flow |
| `routing-flow` | System | Omni-Channel routing Flow (`RoutingFlow`) |
| `apex-schedule`, `apex-batch` | System | Schedulable / Batchable not started by other Apex |
| `orphan-invocable`, `orphan-aura-enabled`, `orphan-autolaunched-flow` | System | invocable / autolaunched Flow no caller in the export uses: check prompt templates (`apexClass` data providers), agents of other versions, and record pages before calling it unused |
| `email-service`, `apex-email` | External System | inbound email service / `Messaging.InboundEmailHandler` class |

Tests (`@isTest`) never count as entry points or callers.

## Personas

Evidence, strongest first:

1. **Agent type / audience.** `EinsteinServiceAgent`, messaging deployments, Experience sites →
   `Customer`. `AgentforceEmployeeAgent` → the internal role its topics serve.
2. **Apps and permission sets.** A permission set that grants an app, its pages and its Apex
   (e.g. a `Sales_Workspace_User` set) defines a role. Name it by the work, not the set.
3. **Pages.** Record pages of service objects (Case, MessagingSession) → support roles; home pages
   with pipeline widgets → sales roles.
4. **Topics.** User / licence / permission topics → `IT Administrator`; analytics → a manager role.

Merge roles that see the same surfaces. A surface opened only through the admin profile still
belongs to its business persona; report the access gap. Keep `System` and `External System`.

## Outcomes

One canonical list across all orgs (`outcomes.json`), named as business capabilities:
`Resolve Customer Support Cases`, `Raise and Track Support Cases`, `Get Answers to Support Questions`,
`Track Orders and Deliveries`, `Route Customer Conversations`, `Monitor Conversation Analytics`,
`Monitor Agentforce Token Usage`, `Manage Salesforce Users and Access`, `Search Product Support Media`,
`Review Account Insights`, `Review Sales Performance`, `Act on Account
Recommendations` are examples from a service + sales estate. Platform = the org, so the same name in
two orgs is two Outcomes by design.

## Architecture (`sf_architecture.py`)

| Layer | Salesforce source |
|---|---|
| UserExperience | Lightning Experience (apps, pages with custom components), Experience Cloud sites, messaging / voice channels (Embedded Service deployments, customer agents) |
| ApiGateway | Apex REST resources (`/services/apexrest/*`) |
| Services | business services = clusters of Apex classes (`services.json`), Flow automation, one External API per named credential |
| Agents | one per Agentforce agent (topics, latest version), one per prompt template |
| EventQueue (+ EventTopic) | Platform Event bus (one topic per `__e`), Apex async queue (Queueable / Batch / Schedulable topics) |
| DataLake | Salesforce database (relational, DDL ingested) and Data Cloud (`__dlm`, `__cio`) when used |
| ObservabilityMonitoring | agent scorers, alert Flows, logging callouts |
| Infrastructure | the Salesforce org (SaaS, multi-tenant) |

DDL: every custom object, custom metadata type and big object, plus each standard object the code
queries or extends; fields typed by Salesforce type; lookups and master-detail as named foreign keys;
stub tables for referenced objects outside the export.

## Boundaries (modelled, not traced)

Managed-package flows and actions (`SvcCopilotTmpl__*`, namespaced Apex), standard actions
(`streamKnowledgeSearch`, `generateAiAgentResponse`, `emailSimple`, `routeWork`), Einstein / LLM calls
behind prompt templates, Data Cloud queries, external APIs behind named credentials.

## Export gaps to look for

- agents without a planner bundle; permission sets the code comments name but the export lacks;
- objects / fields referenced in Apex, Flows or LWC but not defined (`<Object>.<field>` checks in
  the inventory summary);
- custom metadata records (`customMetadata/*.md`): needed by rule engines — never put `*.md` in the
  ignore patterns of a Salesforce repo;
- schedules for Schedulable classes (they live in the org, not the metadata).
