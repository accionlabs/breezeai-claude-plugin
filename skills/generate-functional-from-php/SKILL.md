---
name: generate-functional-from-php
description: >
  Generate BOTH halves of the functional graph (human and System) for a server-rendered PHP application where screens
  and backend live in one repo: SuiteCRM, SugarCRM CE and forks (full support: fields, related lists and actions are
  read from the module metadata by script), and other PHP apps with controllers and templates (Smarty, Twig, Blade,
  plain PHP — read by the agent). One agent run per (entry point, persona), both halves under a shared Outcome, joined
  on the request URL; then scheduled jobs and public entry points. Use when: "generate functional from PHP", SuiteCRM,
  SugarCRM, vardefs, "PHP monolith". Not for a headless PHP REST API (use generate-functional-from-backend) or a
  separate SPA in front of it (use generate-functional-from-ui).
argument-hint: "[repo-path]"
---

# Functional graph from a PHP monolith

## Project

This skill is project-bound — it needs a `projectUuid`. Resolve it per `CLAUDE.md` at the plugin root: a
`--project <name|uuid>` flag, a bare UUID, or a natural-language project hint in the prompt → otherwise the `projectUuid`
in `.breeze.json`. A per-invocation override applies to that invocation only and must NOT mutate `.breeze.json`. Announce
the active project first: `Project: <name> (<uuid>)`. Writes need the Breeze API key (env `BREEZE_API_KEY` or
`.breeze.json`).

## Why a separate skill

In these applications a screen is not in one file. SuiteCRM builds it at runtime from `metadata/*defs.php` (layout),
`vardefs.php` plus inherited templates (types, rules), language files (labels) and view classes, so an agent reading
templates finds almost nothing. All of it is declared as PHP arrays, so a script can read it exactly.

| Script | Does |
|---|---|
| `scripts/php_module_facts.py <root> --list` | One line per module: metadata, controller actions, views, files, sub-panels |
| `scripts/php_module_facts.py <root> <Module>` | Exact fields, options, related lists, actions, hooks. Static: PHP is never run |
| `scripts/php_template_fields.py` | Inputs and likely labels of hand-written screens that have no metadata |
| `scripts/php_draft.py` | Drafts both halves of what the framework does alike for every module |
| `scripts/php_commit.py` | All validators, cited-file check, join check, then one sync-nodes write |
| `scripts/php_framework_routes.py` | After all runs: adds the System scenarios for the shared edit form and related-list routes |
| `scripts/php_vardefs_to_ddl.py` | vardefs and relationship metadata → approximate DDL for `/breeze:generate-architecture` |
| `scripts/php_design.py` | Design graph from the finished human halves, one page per `module + action`, no agents |

The agent `breeze:php-monolith-flow-structuring-agent` checks the draft against the module's code and adds what is
specific to it. A draft is never written as it is.

## Steps

### 0 — Confirm the stack

- `modules/*/vardefs.php` and `include/MVC/` → SugarCRM family: all steps.
- Other PHP with templates and controllers → skip the scripts' facts and draft; the agent reads route, controller,
  template and model. Say in the report that fields were read by the agent, not by script.
- Only JSON routes → stop, use `/breeze:generate-functional-from-backend`.

Work on a copy or clone at the indexed commit. Outputs go to one folder outside the user's checkout, or `.breeze-output/`.

### 1 — Entry points

From `--list`, `include/modules.php`, `adminpaneldefs.php`, `entry_point_registry.php` and the scheduler job list, build
`entrypoints.json` (`id, title, persona, outcome, singular, plural, modules[], actions[], notes, status`):

- **One entry point per module a person opens.** Detail-only modules (line items, conditions, revisions, options) join
  the module that shows them, in `modules[]`.
- **Admin screens by area**, as the administration page groups them: users and access, system settings, email, studio…
- **Framework-wide flows once**, as their own entry points: sign-in, dashboard, global search, import, export, mass
  update, merging duplicates, favourites. Pass them to the others as `SHARED_OUTCOMES`.
- **Public entry points** (`'auth' => false`) → the public persona, or External System when another system calls them.
- **Scheduled jobs** → System only (human half `-`), grouped by purpose.
- REST / SOAP APIs → `/breeze:generate-functional-from-backend`, unless the run is asked to include them.

**Fix the Outcome names here**, one per capability in business words (`Manage Accounts`, `Run Email Campaigns`). Agents
run in parallel, so names they choose themselves do not match. Every folder under `modules/` must be in an entry point
or listed as `notCovered` with a reason.

### 2 — Personas

Evidence: `is_admin` / `adminpaneldefs.php` → administrator; signed-in users limited by roles → one user persona;
`'auth' => false` pages → a public persona. Roles and security groups are configured per installation, and menu groups
(Sales, Marketing, Support) only arrange the menu: neither is a persona. Confirm with the user unless already confirmed.

### 3 — Show the plan, then run

Show entry points × personas and ask for confirmation (skip when run unattended). **Run one typical module with
`WRITE: no` first** and read its payloads: are the module's own rules there, is anything invented, is the draft's
boilerplate corrected? Then run the rest, up to 5 at once. If the agent type is not available, use a `general-purpose`
agent told to read `agents/php-monolith-flow-structuring-agent.md` as its instructions.

After each run update `entrypoints.json`. `FAIL · upsert` → send the same files again with `php_commit.py`; no new run
needed. `FAIL · validation` → one new run.

### 4 — Finish

1. Every entry point is `done` or explained; every module covered or in `notCovered`.
2. Framework routes: `EditView` and `SubPanelViewer` are served by shared code, so the System halves tend to miss them.
   Run `php_framework_routes.py <human> <system> --repo-root … --repo-name …` per entry point, pass the routes other
   System halves already handle with `--handled`, and write the changed System files again with `php_commit.py <or ->`.
   Then run `skills/onboard-project/scripts/join.py`: what is left with `NO HANDLER` is worth reading in the code.
3. Outcomes: list them per persona, and merge the same capability under two names (`Merge_Functional_Nodes`). Below
   Outcome, merge only true duplicates within one persona.
4. Read three finished entry points against the code, at least one with heavy custom logic.
5. Report scenarios and actions per persona, not-covered modules, agent warnings and unresolved facts.

## Design (optional, SugarCRM family)

`/breeze:generate-design-from-ui` reads component code that this stack does not have. The human payloads already say
which screen each step is on, so `php_design.py` derives the design graph from them:

```
php_design.py build <functional dir> --repo-root DIR --repo-name NAME --out DIR [--pages pages.json]
php_design.py ids   <out dir> --project UUID      # live scenario / step / action ids
php_design.py write <out dir> --project UUID      # one write per outcome; resumes where it stopped
```

Read the page list in `existingpages.json` after `build`: correct raw route names, and set requests without a screen of
their own to `null`, in `pages.json`; then build again. A request that opens a dialog over the current page is not a
screen: set it to `["<Name> Dialog", "OVERLAY", "<page that opens it>"]` and it becomes a component of that page (without
the third value: of the page the steps before it are on, else the outcome's main page). Validate with `/breeze:validate-design-graph`. Approximation:
one flow per scenario, alternative paths inside a screen are not split.

## Known limits

- `/breeze:update-graph` has no PHP update mode yet: after code changes, re-run the affected entry points.

- Fields added in Studio on a live system are in its database, not in the repo.
- `php_module_facts.py` reads literals. Arrays built by functions are listed under `unresolved`.
- Roles are per installation, so the graph says what the code allows, not what one customer configured.
