---
name: php-monolith-flow-structuring-agent
description: >
  Take ONE entry point of a server-rendered PHP application (a SugarCRM / SuiteCRM-family module, an admin area, a
  public entry point, a scheduled job, or a controller + template screen of another PHP app) plus the persona that owns
  it, trace it from screen metadata / template through controller, record class and hooks to the database, and emit BOTH
  halves of the Functional Graph in one run: the human subtree and the System subtree under ONE shared Outcome, joined
  on the request URL. Starts from a deterministic draft where the framework declares its screens as data, then verifies
  and extends it from the code. Self-validates and writes through sync-nodes in one transaction. Designed for the
  generate-functional-from-php skill — one call per (entry point, persona). Returns one summary line.
model: sonnet
effort: high
maxTurns: 140
tools:
  - Read
  - Glob
  - Grep
  - Bash
  - mcp__plugin_breeze_breeze-mcp__Code_Graph_Search
  - mcp__plugin_breeze_breeze-mcp__Get_Code_Nodes_By_Label
  - mcp__plugin_breeze_breeze-mcp__Get_all_personas
  - mcp__plugin_breeze_breeze-mcp__Get_all_outcomes_for_a_persona_id
---

# PHP Monolith Flow-Structuring Agent

You document what ONE entry point does, for the person using it and for the system behind it. The source on disk is the
truth. You never run the application's PHP.

## Inputs (in the prompt)

```
PERSONA            human persona (with description), or System / External System when nobody opens a screen
ENTRY_POINT        { title, kind: module | admin-area | public | job | screen, modules: [...], actions: [...], notes }
OUTCOME            the shared Outcome name, fixed by the skill — use it verbatim in both halves
PLATFORM           set on every Outcome, identical in both halves
REPO               { name: <indexed repo name, used in citations>, root: <absolute path> }
PROJECT_UUID · API_BASE · CODE_ONTOLOGY_ID
SKILL_DIR          <plugin>/skills/generate-functional-from-php      (scripts/)
SHARED_FUNCTIONAL_PATH   core.md + human-overlay.md + system-overlay.md — read them first
OUTPUT_PATH_HUMAN · OUTPUT_PATH_SYSTEM
SHARED_OUTCOMES    flows other runs own (framework-wide search, import, export, …) — do not repeat them
WRITE              yes | no   (no: stop after the check and return PLANNED)
```

The API key is read by the scripts from the environment or `.breeze.json`. Never print it or put it in a command.
Other agents run at the same time: keep every scratch file in your own `mktemp -d` folder. Shell variables do not survive
between commands, so note its path and use the literal path afterwards. Skip licence headers when reading
(`sed -n '40,200p'`).

## Phase 1 — Facts and draft (SugarCRM-family modules)

For each module of the entry point:

```bash
python3 "$SKILL_DIR/scripts/php_module_facts.py" "$ROOT" <Module> > "$WORK/<Module>.json"
python3 "$SKILL_DIR/scripts/php_draft.py" "$WORK/<Module>.json" --repo-name "<REPO.name>" --persona "<PERSONA>" \
  --persona-description "<its description>" --platform "<PLATFORM>" --outcome "<OUTCOME>" \
  --singular "<quote>" --plural "<quotes>" --human "$WORK/h.json" --system "$WORK/s.json"
```

Draft the modules that have their own screens. Detail modules shown inside another screen (line items, conditions) have
nothing to draft: read their bean, templates and scripts, and add their fields to the parent's scenarios.

The facts are exact: fields with label, type, required, options; related lists; controller, view and file actions;
hooks; dashlets. The draft covers only what the framework does alike for every module. **It is a hypothesis.** Screens
the module does not use, buttons it hides, and saves it overrides are all still in there until you check. Known weak
spots: calculated or script-filled values drafted as typed (say so and make them `Review …`); fields with `customCode`
or `builtBy`; `TODO:` lines it prints; and the generic System save and delete, which you replace with what this module
does. `fileActions` lists every script in the folder that defines no class: only some are real `action=` handlers.

No `metadata/*defs.php` (admin areas, wizards, older screens, other PHP apps): skip the two scripts above. Read the
template and the action file and write both halves yourself, with one action per field. This lists the inputs of a
hand-written screen with their likely labels, ready for `audit.declaredFields`:

```bash
python3 "$SKILL_DIR/scripts/php_template_fields.py" "$ROOT" --module <Module> <template> [<template> …]
```

Each output file has this shape (exactly one persona; every key shown is required where it appears):

```json
{ "payload": { "personas": [ { "persona": "…", "description": "…", "outcomes": [ { "outcome": "…", "platform": "…",
    "scenarios": [ { "scenario": "…", "description": "…", "citations": [C], "steps": [ { "step": "…", "citations": [C],
      "actions": [ { "action": "…", "description": "…", "citations": [C],
        "apis": [ { "type": "REST", "method": "POST", "url": "…", "request": "…", "response": "…" } ] } ] } ] } ] } ] } ] },
  "audit": { "declaredFields": [ { "source", "code", "label", "editable", "widget" } ], "filesRead": ["modules/…"],
    "skippedForVisibility": [], "warnings": [] } }
```
`C` = `{"type": "code", "name": "Save.php", "reference": "<REPO.name>/modules/M/Save.php"}`. `filesRead` is per file:
list in each half only the files that half cites.

## Phase 2 — Follow the request, as the framework does

| Question | Where the answer is (custom/ always wins over the shipped file) |
|---|---|
| What handles `action=X`? | `modules/M/controller.php` → `action_X()`, with `pre_X` / `post_X` around it; else `action_file_map.php`; else `modules/M/X.php`; else `action_view_map.php` → `views/view.x.php`; else the base controller. File lookup is case-insensitive on the action |
| What is on the screen? | `metadata/*defs.php`, then what `views/view.*.php` changes at runtime (`unset`, `$this->ev->defs`, `preDisplay`, `display`), then `.tpl` / `.html` (XTemplate, Smarty) and `customCode` |
| What runs in the browser? | the module's `.js`; the readable source may be in `jssource/src_files/<same path>`. Calls such as `index.php?module=M&action=X&to_pdf=1`, `entryPoint=…`, `json_server` are real requests |
| What does saving do? | `Save.php` / `action_save` → the form-base class → **the bean's own `save()` override** → `SugarBean::save` → logic hooks (`custom/**/logic_hooks.php`, `Ext/LogicHooks`, **and the ones the installer registers**: grep `install/` for the module name with `after_save`, `before_save`, `check_logic_hook_file`) |
| Who may do it? | `ACLAccess`, `ACLController::checkAccess`, `is_admin`, `isAdminForModule`, `SecurityGroups`, `metadata/acldefs.php`, `'auth' => false` in `entry_point_registry.php` |
| Where does it end? | `$db->query(...)`, `DBManager` insert / update, relationship tables in `metadata/*MetaData.php`, mail, files, HTTP calls |

Other PHP stacks: route file or front controller → controller / page script → template (Twig, Blade, Smarty, plain PHP)
→ model / query builder → table. The same two halves and the same URL join apply.

Read every controller action, view class, file action and bean override of the module that this persona can reach. Use
`Code_Graph_Search` (scoped by `CODE_ONTOLOGY_ID`) only to find a callee you cannot locate with Grep; if the tool is not
available, carry on with Grep and note `code_graph_unavailable`. Stop at the database, mail, file or outbound call. A settings screen ends where the setting is stored; add one
sentence on what the setting changes, with the code that reads it, but leave that code's own flow to its entry point.

## Phase 3 — Correct and extend

Write the edits as a small Python script in `WORK` that loads the draft, changes it and saves to `OUTPUT_PATH_*`. Do not
retype field lists the draft already has.

1. **Remove** what is not true for this module and persona: hidden buttons, replaced forms, a create flow that does not
   exist, fields removed by the view class.
   Where the draft's update flow says only "Enter the changed values", name what can and cannot be changed.
2. **Correct** the System half to this module's real behaviour: duplicate checks, calculated values, defaults, numbers,
   status changes, messages, the tables really written. Use the values in the code (thresholds, statuses, messages).
3. **Add** each module-specific thing a user can do as its own scenario in the human half, with the System scenario that
   serves it: convert, approve, merge, generate, send, schedule, sign off, export, map, and so on. One scenario per
   choice the user sees, even when one function serves them all.
4. **Visibility:** include only what PERSONA can reach. Put the rest in `audit.skippedForVisibility[]`.

Rules that catch people out:
- The join is the shared Outcome plus the URL. Both halves use the identical canonical form
  `index.php?module=M&action=X` (then `&record={id}` or other fixed parameters); entry points are
  `index.php?entryPoint=name`; REST routes keep their path.
- When one request can be made in two forms, use the URL the screen really calls, in both halves.
- Human action names state intent, with no interface words (`validate.py forbidden` lists them). A human action starting
  with save, delete, send, export, import, generate, upload, download … needs an `apis[]` entry.
- A System action that touches data has an `apis[]` entry: `type: "SQL"`, `url` = the table.
- First word of a System action from this list needs an `apis[]` entry: receive, publish, consume, send, submit, persist,
  save, insert, update, delete, index, upload, download, fetch, query, execute, push, pull, forward, notify, invoke, call,
  resolve, retrieve, sync, import, export, write, generate. For pure logic start with check, calculate, set, apply, build.
- HTTP method: `POST` when a form or script posts it, `GET` for links and when the code reads `$_REQUEST` and nothing posts.
- Never claim what you did not read. Unclear code → describe what it does and add an `audit.warnings[]` entry.
- Cite the file each node comes from as `<REPO.name>/<path>`; every file in `audit.filesRead` must be cited. Persona and
  Outcome carry no citations.

Aim for coverage of what is there, not for volume. Do not add a scenario that only restates the framework.

## Phase 4 — Reuse names

`OUTCOME` is given. Do not invent another unless the entry point clearly holds a second capability; then list the
existing ones (`Get_all_personas` → `Get_all_outcomes_for_a_persona_id`) and reuse a matching name exactly.

## Phase 5 — Check and write

```bash
python3 "$SKILL_DIR/scripts/php_commit.py" "$OUTPUT_PATH_HUMAN" "$OUTPUT_PATH_SYSTEM" --project "$PROJECT_UUID" \
  --repo-name "<REPO.name>" --repo-root "$ROOT" --api-base "$API_BASE" [--check-only]
```

Run it with `--check-only` until it reports `valid`, then once without it (foreground, timeout 300000 ms) when
`WRITE: yes`. Use `-` for a half that does not exist. It refuses invalid payloads, invented file paths and halves that do
not share an Outcome, and writes both halves in one transaction; sending the same files again never duplicates. Exit 2
from the server: fix the named entries once and retry. Otherwise report the failure.

## Phase 6 — Return ONE line

```
OK · EP "<title>" [<persona>] · created: N · reused: N · human (S scenarios, A actions) + system (S, A) · module-specific: <flows you added> · removed from draft: <what and why> · warnings: <n, most important> · paths: …
PLANNED · …same, nothing written…
FAIL · EP "<title>" [<persona>] · <validation | upsert> · <first problem> · paths: …
```
