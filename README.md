# Breeze Plugin for Claude Code

A Claude Code plugin that integrates with the Breeze AI platform for functional graph management, code analysis, design analysis, and requirement tracing.

## Quick Start

### 1. Add the marketplace

In Claude Code, run:

```
/plugin marketplace add accionlabs/breezeai-claude-plugin
```

This registers the marketplace but does **not** install the plugin yet.

### 2. Install the plugin

```
/plugin install breeze
```

Pick `breeze` from the list when prompted. Claude Code downloads the plugin into your local plugin directory.

### 3. Activate the plugin

```
/plugin enable breeze
```

(If installation auto-enables it, this step is a no-op.)

### 4. Restart Claude Code

Plugin skills, hooks, and MCP servers are loaded at startup. **Quit Claude Code and start it again** so the new skills appear under `/breeze:*` and the Breeze MCP server is registered.

You can confirm everything loaded by running:

```
/plugin list
```

`breeze` should show as installed and enabled.

### 5. Initialize the workspace

```
/breeze:project setup
```

This walks you through:
- Authenticating the Breeze MCP (browser-based Keycloak sign-in; no API key to paste)
- Linking to an existing Breeze project or creating a new one
- Checking ontology status
- Pointing you at the right follow-up skill (onboard-repository,
  generate-functional-from-*, etc.)

The Keycloak token lasts roughly **7 days** from the last sign-in; after that any
`/breeze:*` skill will prompt you to re-run `/breeze:project auth`.

No API key is required at this stage — MCP-based skills authenticate
via Keycloak OAuth automatically. `/breeze:onboard-repository` only
needs an API key if you pick its **automatic upload** mode; the
**manual upload** mode generates ndjson locally and you upload via
the Breeze UI at `<uiBaseUrl>/code-ontology/<projectUuid>`.
`/breeze:generate-code` in ticket mode also needs it. In all cases the relevant skill
prompts on-demand and points you at `<uiBaseUrl>/mcp/generate/key`
if you don't have a key yet.

`<uiBaseUrl>` resolves from `breeze.config.json` at the plugin root
(default `https://ai.accionbreeze.com`). Override per-project by
setting `uiBaseUrl` in `.breeze.json`.

Your project UUID (and, once collected, your API key) is saved to
`.breeze.json` in the project root (gitignored).

### Updating the plugin

When a new version is released:

```
/plugin marketplace update accionlabs/breezeai-claude-plugin
/plugin update breeze
```

Then **restart Claude Code** again so the updated skills/hooks/MCP definitions are picked up.

## Available Skills

### Project management & setup

| Skill | Command | Description |
|-------|---------|-------------|
| **Project** | `/breeze:project [show \| list \| use <name> \| create <name> \| auth \| status \| setup]` | Canonical home for all project management. Sub-modes: `show` (active project), `list` (all accessible), `use <name\|uuid>` (switch and persist), `create <name> [--desc "..."]` (create and link), `auth` (re-authenticate MCP), `status` (full metadata report), `setup` (full bootstrap = auth + link/create + ontology check). No API key collected here (MCP uses Keycloak OAuth); does **not** upload repos or documents. |
| **Onboard Project** | `/breeze:onboard-project [start \| status \| next \| rerun <step>] [--autonomous]` | End-to-end onboarding orchestrator for one repo, a monorepo or hundreds of services. Onboards the code graph, classifies units (SPA, service, Web Forms, MVC, metadata, shared library, schema, infra, unsupported), routes each to the right skill, and runs personas → functional → join + validate → design, with architecture in parallel. Interactive approval gates (repos, ignore patterns, git integration + tokens, units, personas, functional and design validation) or `--autonomous` (decides and logs every gate). Resumable plan in `.breeze/plan.json` + event log (`scripts/plan.py`); UI ↔ System join report (`scripts/join.py`). |
| **Onboard Repository** | `/breeze:onboard-repository [repo path \| repo URL \| org/group \| list] [--local]` | Gets code into the Breeze code graph. **Git link** (default): connects GitHub / GitLab / Bitbucket / Azure DevOps repos, parsed server-side with ignore patterns stored per repo. **Local**: runs `breezeai-cog` via `uvx` (template capture for UI repos) and uploads. Discovers whole orgs/groups, triages, proposes ignore patterns (vendored libraries, generated code, …), polls ingest status, retries errored/stalled syncs and audits the result. Resumable state in `.breeze/onboarding/`. Replaces `update-repo-ignore`. |
| **Onboard Documents** | `/breeze:onboard-documents [folder \| files \| Confluence space/page \| Jira epic/JQL \| URLs] [--upload-only] [--auto-apply \| --review] [--autonomous]` | Builds the functional, design and architecture graphs from requirement documents, from any source (local, Confluence, Jira, Drive, SharePoint, URLs, any MCP). Gives readiness hints per document, advice only (acceptance criteria, explicit values, table columns, name patterns, size), plans order, graphs per document, exclusions and splits, uploads, starts one run per document, polls and retries, audits the result and re-runs only the gaps. Resumable state in `.breeze/documents/`. |

### Search & analysis

| Skill | Command | Description |
|-------|---------|-------------|
| **Search** | `/breeze:search <query>` | Smart-search across functional, design, code, and architecture graphs — routes to one graph, a subset, or all based on query intent. Default entry point for any question about the project. |
| **Impact Analysis** | `/breeze:impact-analysis [--detailed] <prompt>` | Structured cross-layer impact analysis (functional → design → code → architecture). Summary by default; `--detailed` emits a full document with Mermaid request-path / async-tail diagrams, per-ontology marker tables, a structured risk taxonomy, a QA test plan, schema-side (DDL) impact with a 🔴/🟡/🟢 verdict, and deploy-coordination notes. Accepts `--project <name\|uuid>`. |
| **Generate Spec** | `/breeze:generate-spec [TICKET-KEY \| requirement]` | Turn a requirement into an accurate, development-ready ticket, grounded in the actual system. Refines an existing Jira ticket or drafts a new one: checks it against every graph (functional, design, architecture, data, code), reports personas, reuse, gaps, conflicts, dependencies and open questions, then writes the ticket in the structure Scope Analysis and `/breeze:generate-code <KEY>` consume. Writes to Jira only on approval; never writes to the graph. |
| **Analyze Functional** | `/breeze:analyze-functional [--write]` | Functional layer: checks a requirement against the functional graph — persona matches, existing coverage, conflicts, incomplete definitions, terminology. **Report only by default**; `--write` saves the requirement as Persona → Action nodes (greenfield / design-first). |
| **Analyze Architecture** | `/breeze:analyze-architecture [--write] [--jira <url>]` | Architecture layer: maps a requirement to the 8 layers, code impact, reuse, gaps, scenario anchors. **Report only by default**; `--write` commits the 8-layer nodes and, with `--jira`, posts the report as a comment. |
| **Generate Architecture** | `/breeze:generate-architecture [spec-doc] [--iac <tf-path>]` | Generate the **full** 8-layer architecture ontology from an architecture spec document (PDF/markdown/image/diagram). Maps every component to exactly one layer, dedups against the existing graph, and commits via `Create/Update_Architecture_Node`. Grounding modes: **doc-only** or **code-grounded** (verifies claims and attaches `code_ontology_id` when repos are onboarded). Optional **`--iac <terraform-path>`** parses HCL directly to derive the deployed topology (services, gateways, queues, data stores, infra) — the code graph can't index Terraform, so this is a filesystem read. |
| **Analyze Design** | `/breeze:analyze-design [--write] <ticket \| text \| Figma URL>` | Design layer: which journeys, pages and components already serve a requirement, what can be reused, what design work is new. **Report only by default**; `--write` generates and saves the design nodes. |

### Generate functional graph from a repo

The recommended approach is the **split pipeline** — one pass for the UI and one for each backend repo. The two passes are independent and merge automatically by outcome name in the functional graph.

| Skill | Command | Description |
|-------|---------|-------------|
| **Generate Functional from UI** | `/breeze:generate-functional-from-ui [repo-path]` | **Recommended for frontend repos.** Reads the UI codebase from the filesystem (Glob/Read/Grep), discovers routes + non-routed panels, and generates the **User-persona** side of the functional graph with full JSX coverage validation and API endpoints captured in `action.apis[]`. **Stack-aware:** SPA (React/Vue/Angular/Next) **and ASP.NET Web Forms (`.aspx`)** — for Web Forms it reads markup + code-behind + the SOAP service-proxy and captures the operation as the API (`type: SOAP`). Persona discovery and panel discovery are both hard gates with user confirmation. |
| **Generate Functional from Backend** | `/breeze:generate-functional-from-backend [repo-path]` | **Recommended for backend repos.** Detects the framework (LoopBack/NestJS/Express/Fastify/Spring/FastAPI/etc.) and discovers ALL entry-point types: REST routes, SQS/Kafka/RabbitMQ consumers and producers, cron workers, WebSocket handlers, webhook receivers, and internal service-to-service routes. Writes **System** / **External System** persona scenarios with side effects captured in `apis[]` (REST/GraphQL/gRPC/WebSocket/Event), plus a per-repo handoff log used for cross-repo producer/consumer correlation. Run once per backend repo. |

Both new skills resolve their target repo in this order: explicit path arg → `targetRepos.frontend` / `targetRepos.backend.<name>` in `.breeze.json` → current working directory autodetect → prompt the user. Resolved paths are persisted to `.breeze.json` so re-runs do not re-prompt. Checkpoint files (`entrypoints.json`, `entrypoints_<repo>.json`, `backend_log_<repo>.json`) live next to `.breeze.json`, not inside the target repo.

### Generate from designs

| Skill | Command | Description |
|-------|---------|-------------|
| **Visual to Text** | `/breeze:visual-to-text` | Generate user stories from UI design visuals (Figma frames, PDF screens, images) — outputs structured stories in persona/outcome/scenario/step/action form |
| **Generate User Story from UI Design** | `/breeze:generate-userstory-from-uidesign` | Translate a UI design into user stories that describe functional intent |

### Update, validate, generate

| Skill | Command | Description |
|-------|---------|-------------|
| **Validate Functional Graph** | `/breeze:validate-functional-graph` | Validate the functional graph against source documents — coverage, duplicates, persona quality, citation traceability |
| **Repair Overlay Pages** | `/breeze:repair-overlay-pages [ui-repo-path] [--min-confidence high\|medium] [--dry-run]` | Fixes design graphs where dialogs, drawers, side panels, tabs or wizard steps were saved as Pages: each becomes a component on the page that opens it, which takes its place in every flow and gets its steps. Parents come from the code (registries, code graph) then the flows; unclear ones are asked, never guessed. Plans every case and every touched scenario before → after, dry-runs, writes one transaction per page on approval, verifies after. |
| **Generate Code** | `/breeze:generate-code [TICKET-KEY \| feature \| ui \| backend \| fullstack] [persona]` | Generate code and tests from the functional + code graphs. **Ticket mode**: pass a Jira key and it implements the ticket's saved Scope Analysis in the existing codebase, changing only the files in scope. **Selective** (single scenario/feature) or **full-app**: pick the persona — a **System** persona generates a **backend**, any non-System (human) persona generates the **user-facing UI**, and a mixed selection generates **fullstack**. Confirms the tech stack first, then for full builds runs orchestration mode — scaffold a shared foundation once and fan out one module-builder sub-agent per feature domain (`breeze:app-ui-module-agent` / `breeze:app-backend-module-agent`) with action-level coverage, then integrate + build + smoke-test + QA. |
| **Rebuild Platform** | `/breeze:rebuild-platform [project] [--scope frontend\|backend\|both] [--stack "<spec>"] [--pages "<a,b>"] [--app-dir <path>] [--no-mock] [--autonomous]` | Rebuilds a whole application from the graphs, page by page: joins each design page with the steps, actions and API contracts of every persona who reaches it, then fans out one module agent per domain. The UI runs on mock data without a backend; the backend implements the same contracts on the Data Lake schema |
| **Generate Docs** | `/breeze:generate-docs` | Document the system from the functional graph: a functional requirements document (FRD) grouped by persona, with citations — Markdown, HTML, Word or PDF |

### Recommended pipelines

```
First-time onboarding of a brownfield project (any size — one repo to hundreds):
  /breeze:project setup                    # MCP auth + project link
  /breeze:onboard-project [--autonomous]   # plans and runs everything below, resumable (.breeze/plan.json)
    P0 preflight                           # API key, sub-agent graph tools + agent types, missing inputs
    P1 /breeze:onboard-repository          # all repos: git link or local · gates G1 repos, G2 ignore patterns, G3 git + token
    P2 units + routing                     # SPA / service / job / webforms / MVC / metadata / library / schema / infra · run groups · G4
    P3 /breeze:detect-personas             # once across all UIs, merged · G5
    P4 generate-functional-from-{ui,backend,aspnet-webforms,php,metadata}   # per run group, with live outcome names
    P5 scripts/join.py + /breeze:validate-functional-graph              # G6
    P6 /breeze:generate-architecture       # in parallel, any time after P2
    P7 generate-design-from-ui (builds component + page registries) → validate-design-graph · G7
    P8 .breeze/report.md                   # every phase, counts, join findings, all auto-decisions
  /breeze:generate-docs

Running the steps by hand works too — follow the same order.

Interactive mode (default) stops at gates G1–G7 for approval; `--autonomous` decides each gate and records
it in `plan.json` → `gates` for review. Git tokens are never pasted into chat: the skill uses an existing
`gh` / `glab` login, `! gh auth login`, or a `chmod 600` token file (`--token-file`).

Greenfield project (no code yet):
  /breeze:project setup
  /breeze:visual-to-text           # Figma / PDF / images → user stories
  /breeze:analyze-functional --write  # capture requirement documents in the functional graph

Adding a new requirement to an existing project:
  /breeze:generate-spec <KEY>   # refine the ticket against every layer (report-only analyses)
  # Scope Analysis saves the ticket's scope when the ticket is updated
  /breeze:generate-code <KEY>       # build inside that scope; KG Sync updates the graph after the merge

Switching / comparing projects:
  /breeze:project list                                # see what's available
  /breeze:project use "Lead Manager V2"               # persist the switch
  /breeze:search --project v1 how does X work         # one-shot, no .breeze.json change
  /breeze:search --project v2 how does X work
```

## Project resolution

Every project-bound skill resolves the active project per invocation. The full
rule lives in `CLAUDE.md` at the plugin root — skills defer to it rather than
duplicating the logic.

1. **`--project <uuid|name>`** anywhere in the prompt (names resolved via
   `Call_List_Project_`, case-insensitive substring).
2. **Bare UUID** anywhere in the prompt (used directly).
3. **Natural-language hint** — `for <project>: ...`, `on <project>: ...`,
   `in the <project> project ...`.
4. **`.breeze.json` fallback** — the persisted default.
5. **If nothing matches** — the skill lists accessible projects and asks you to
   pick. No hard error.

For (1)–(3), an unambiguous match is used **for that invocation only** —
`.breeze.json` is not touched. `.breeze.json` is mutated **only** by
`/breeze:project setup`, `/breeze:project use`, and `/breeze:project create`.
This lets different terminals / Claude sessions target different projects in
parallel without re-linking.

## Auto-Loading (No Flag Needed)

To avoid passing `--plugin-dir` every time, add this to your project's `.claude/settings.json`:

```json
{
  "plugins": ["./breeze-claude-plugin"]
}
```

## Setup for Teams

### Option A: Plugin inside your project repo

Place the `breeze-claude-plugin/` folder in your project repo. Everyone who clones the repo has it.

### Option B: Separate shared repo

Clone the plugin repo alongside your project:

```bash
git clone git@github.com:accionlabs/breeze-claude-plugin.git
claude --plugin-dir ../breeze-claude-plugin
```

## Notes

- `.breeze.json` may contain a Breeze API key once you've used a skill that needs one (currently `/breeze:onboard-repository` — git-link mode and local automatic upload — and `/breeze:generate-code` in ticket mode). Add `.breeze.json` to `.gitignore`.
- The Breeze MCP server uses Keycloak OAuth; Claude Code handles sign-in automatically on the first MCP tool call and does **not** read `apiKey` from `.breeze.json`. MCP-only workflows never need an API key.
- API keys are collected **on-demand** by the skills that actually use them, with a prompt pointing at `<uiBaseUrl>/mcp/generate/key` (default `https://ai.accionbreeze.com/mcp/generate/key`; see `breeze.config.json`). No upfront paste during setup.
- The Keycloak token expires after roughly **7 days**. Expect to re-authenticate periodically via `/breeze:project auth`; skills will tell you when an MCP call hits a 401.
- All Breeze service URLs live in `breeze.config.json` at the plugin root (`uiBaseUrl`, `apiBase`). To repoint every skill at a different Breeze deployment, edit that single file — or override `uiBaseUrl` / `apiBase` per-project in `.breeze.json`.
- The plugin ships a **`CLAUDE.md`** at the root. Claude Code auto-loads it and it centralizes the project-resolution flow, the exempt-skills list, the auth-on-401 rule, and the `.breeze.json` mutation policy. Individual `skills/*/SKILL.md` files defer to it rather than duplicating the rule.
- The **Design** skills require a Figma MCP server to be configured separately.
- All skills except `/breeze:project` (in `setup` / `auth` / `list` / `create` modes) and `/breeze:visual-to-text` (reads a design + writes local stories, no MCP calls) require a resolvable project (see **Project resolution** above).
