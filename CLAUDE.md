# Breeze plugin — Claude Code preamble

Auto-loaded by Claude Code at the start of every session in a repo where this
plugin is installed. Central precondition for all skills under `skills/`. Skills
should NOT duplicate this — they defer to this file for project resolution and
auth handling.

## When a skill needs a project

Every Breeze skill that makes an MCP call is **project-bound**: it needs a
`projectUuid`. Resolve it using the flow below.

### Step 1: Derive from the prompt

Look for a project reference in the current invocation. Three forms are
accepted, in this order of preference:

- **`--project <value>` (or `--project=<value>`)** anywhere in `$ARGUMENTS`.
- **Bare UUID** matching `[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}`
  anywhere in the prompt — use directly, no lookup needed.
- **Project name or substring** appearing in the prompt (e.g., *"for Lead
  Manager V2: ..."*, *"on OneBid: ..."*, *"... in the ETL & Harvestor
  project"*). Call `Call_List_Project_` and match against accessible project
  names (case-insensitive substring).

Then resolve:

- **Exactly one match** → use that UUID for this invocation only. Do NOT mutate
  `.breeze.json`. Strip the override tokens (`--project <value>` or the
  natural-language project phrase) from `$ARGUMENTS` before processing the rest
  of the prompt.
- **Multiple matches** → list them numbered, with names + UUIDs, and ask the
  user to pick one. Wait for the choice before continuing.
- **Zero matches / no project mentioned** → fall through to Step 2. Do **not**
  error — many prompts simply don't include a project hint.

This is the mechanism for cross-project parallel skill runs (different terminals
/ Claude sessions targeting different projects without re-linking
`.breeze.json`).

### Step 2: `.breeze.json` fallback

If Step 1 didn't resolve a project, read `.breeze.json` from the repo root:

- **Has `projectUuid`** → use it.
- **File missing OR `projectUuid` absent** → call `Call_List_Project_`, present
  the accessible projects numbered with names + UUIDs, and ask the user to pick
  one. Use that UUID for this invocation only — do NOT mutate `.breeze.json`. To
  persist the choice, the user should follow up with
  `/breeze:project use <name|uuid>` (or run `/breeze:project setup`).

### Step 3: Announce the active project

Begin the response with one line so the user can verify scope at a glance:

    Project: <name> (<uuid>)

### Step 4: Load project context

Immediately after announcing the project, call `Call_Get_Project_Details_` with the resolved UUID and read `metadata.description` and `metadata.projectContext` into the active context. Do this **before** making any graph search or graph write tool calls (`Functional_Graph_Search`, `Code_Graph_Search`, `Design_Graph_Search`, `Architecture_Graph_Search`, `Call_Create_Functional_Node_`, `Call_Update_Functional_Node_`, etc.).

The `projectContext` field contains project-specific terminology rules, architectural conventions, and known caveats that must be respected in all responses and graph operations for this project. Treat it as authoritative — if it contradicts a general default, the projectContext wins.

This step is skipped only for skills explicitly listed as exempt in the table below (they make no graph calls).

## Persistent project mapping

`.breeze.json` is mutated ONLY by these skill modes:

- `/breeze:project setup` — initial link (or full bootstrap).
- `/breeze:project use <name|uuid>` — switch the persistent default.
- `/breeze:project create <name>` — create a new project and link it.

A successful `--project` override, bare UUID, or natural-language hint applies to
that invocation only; it does not change `.breeze.json`. For cross-project
queries *within* a single invocation, pass the resolved `uuid` directly to each
MCP tool call rather than rewriting `.breeze.json`.

## Auth (Breeze MCP)

MCP tool calls authenticate via Keycloak SSO, handled by Claude Code at sign-in.
Tokens last roughly 7 days from the last successful handshake.

If a Breeze MCP tool call fails with a 401 / unauthenticated error (including
the very first call when the session has never been authenticated), stop and
tell the user:

> *"Breeze MCP server requires authentication. Please open this URL in your
> browser to authorize..."*

Claude Code typically surfaces the actual login URL automatically when an MCP
server needs auth. If it doesn't appear in the user's terminal, escalate via
`/breeze:project auth` to trigger the handshake explicitly.

The `apiKey` in `.breeze.json` is **not** used for MCP tool calls. It is only
for non-MCP consumers:

- `/breeze:onboard-repository` in **git-link** mode (REST calls to connect repos
  and poll ingest status) and in local **automatic upload** mode (the
  `breezeai-cog` CLI),
- the REST **sync-nodes** writes (`POST /graph-sync/<projectUuid>/sync-nodes`, sent by
  `skills/shared/sync/sync_nodes.py` with an `api-key:` header). Every skill that writes the functional, design
  or architecture graph uses it: the generate-functional-from-* skills (UI, backend, Web Forms, Razor, metadata —
  via their flow-structuring sub-agents), `/breeze:generate-design-from-ui`, `/breeze:generate-architecture`,
  `/breeze:update-graph`, `/breeze:detect-personas` (and `-monorepo`), `/breeze:generate-component-registry`,
  the `--write` modes of `/breeze:analyze-functional`, `/breeze:analyze-design` and `/breeze:analyze-architecture`,
  and the fixes of `/breeze:validate-functional-graph` / `/breeze:validate-design-graph`. Every create reuses an
  existing node of the same name under the same parent, and a resend of the same payload replays, so re-runs never
  duplicate;
- `/breeze:generate-code` in **ticket mode** (reads a ticket's saved Scope Analysis from
  `GET /ticket-items`).

**Where the key is found** (every script, via `skills/shared/breeze_key.py`): env `BREEZE_API_KEY`, then
`apiKey` in the nearest `.breeze.json` from the current folder up, then `~/.breeze.json` (on WSL also the Windows
profile's, when exactly one profile has one). Check it with
`python3 <plugin root>/skills/shared/breeze_key.py check --verify` — it says where the key came from and whether
the server accepts it, never the key itself.

**When to ask:** a skill that will need the key checks it **before it creates anything** (a project, a plan, a
repo connection, an upload) and asks then — orchestrators (`/breeze:onboard-project`) in their preflight gate,
even in autonomous mode. A single skill run on its own may ask when it reaches the write. Point the user at
`<uiBaseUrl>/mcp/generate/key`. MCP-only and manual-upload workflows never need a key.

## Service URLs

All Breeze service URLs resolve in this order:

1. Per-project override in `.breeze.json` (`uiBaseUrl`, `apiBase`).
2. Plugin-wide defaults in `breeze.config.json` at the plugin root
   (`uiBaseUrl: https://ai.accionbreeze.com`,
   `apiBase: https://isometric-backend.accionbreeze.com`).
3. Hardcoded fallback in the individual SKILL.md (last resort).

To repoint every skill at a different Breeze deployment, edit
`breeze.config.json` once.

## Skills that don't need a project

These skills are exempt from the resolution flow above — run them as requested:

| Skill / mode | Why exempt |
|---|---|
| `/breeze:project setup` | Creates `.breeze.json`. |
| `/breeze:project auth` | OAuth handshake only. |
| `/breeze:project list` | Lists accessible projects. |
| `/breeze:project create <name>` | Creates a new project and links it. |
| `/breeze:visual-to-text` | Reads a design (Figma / PDF / image) and writes local user stories — makes no Breeze MCP calls. |

All other skills are project-bound and follow Steps 1–3 above.
`/breeze:onboard-repository` needs a resolvable `projectUuid` but never probes
the graph — it follows the same flow.

## Notes

- Never print API keys or AWS credentials in output.
- When adding a new skill to `skills/`: if it makes any Breeze MCP call, it is
  project-bound by default — add a short `## Project` section that defers to this
  file rather than re-deriving the guard. If it genuinely doesn't need a project,
  add it to the exempt table above in the same commit.
