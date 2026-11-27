---
name: update-functional-from-metadata-diff
description: >
  Incrementally update the functional graph of a Vert.x metadata-driven tree
  (MAPL/MSCR/MFID/MFLT/CRUD JSON) from per-repo git diffs. You supply a text
  file of baseline commit ids — one per repo, the point the graph was last
  generated to. The skill resolves each repo's current commit, diffs it,
  resolves every changed metadata record / Java handler / JS file to the
  applications it affects (via the baseline run's applications.json reverse
  index), classifies each affected app as a small PATCH or a structural
  REBUILD, gates any shared-record fan-out, then patches nodes in place or
  re-runs the per-app agent, and finally writes the new commit ids back to the
  baseline file. Use when: "update functional from metadata diff", "sync the
  MAPL graph with latest commits", "incremental functional update for the
  metadata tree", "I have a commit-id file for each repo".
argument-hint: "[baseline-file] [--fetch] [--repos a,b] [--apps ID,ID] [--mode rebuild|patch] [--max-apps N] [--all-on-shared] [--dry-run]"
---

> ### ⚠️ Is this the right diff skill?
> | Repo shape | Use |
> |---|---|
> | One imperative repo (SPA / REST / monorepo), two commit SHAs on the command line | `/breeze:update-functional-from-diff` |
> | Design graph from UI changes | `/breeze:update-design-from-diff` |
> | **◀ A tree of Vert.x metadata repos, one baseline commit per repo in a file — THIS SKILL** | `/breeze:update-functional-from-metadata-diff` |
> | The metadata graph does not exist yet (first ever run) | `/breeze:generate-functional-from-metadata` |
>
> This skill **updates** what `generate-functional-from-metadata` created. It is not a first-pass
> generator: it needs that run's `applications.json` as its file→app index.

## Project

Project-bound — needs a `projectUuid`. Resolve per `CLAUDE.md` at the plugin root: a
`--project <name|uuid>` flag, a bare UUID, or a project hint in the prompt → otherwise the
`projectUuid` in `.breeze.json`. A per-invocation override applies to that invocation ONLY and must
not mutate `.breeze.json`. If none resolves, list projects via `Call_List_Project_` and ask the user
to pick. Announce the active project on line 1: `Project: <name> (<uuid>)`. Then load
`metadata.projectContext` per `CLAUDE.md` Step 4 — it is authoritative over any general default.
Breeze MCP 401 handling is in `CLAUDE.md` (`/breeze:project auth`).

> **API key:** required for the REBUILD path only (the per-app agent POSTs upserts). The PATCH path
> writes through MCP tools and needs no key. Collected on-demand in Bootstrap.

## What this skill does

```
baseline file          current commits        diff              affected apps         update
repo → commit    →     git rev-parse    →   name-status   →   reverse index    →   PATCH or REBUILD
(you supply)           (--fetch opt-in)      per repo         applications.json     per app
```

The premise is that the graph is already correct as of the baseline commits. So the work is: find
what moved, decide how much of the graph that invalidates, and change only that much.

**Two update modes, chosen per app** (`references/impact-rules.md` holds the decision table):

| Mode | When | How |
|---|---|---|
| **PATCH** | the diff is localised and non-structural — a field label, a message, a filter condition, a Java branch, a description | `breeze:metadata-diff-patch-agent` walks to the live nodes and edits them with `Call_Update_Functional_Node_` / `Call_Create_Functional_Node_` |
| **REBUILD** | the diff is structural — the `MAPLQ` step list, `MAPLR`/`MAPLS` routing, fields added or removed, new endpoints, or a brand-new app | `breeze:metadata-flow-structuring-agent` re-emits both halves; the v2 upsert merges by name, so the app is refreshed in place |

**The tie-breaker: when in doubt, REBUILD.** A patch cannot prove the 100%-field-coverage gate on a
partial subtree, so anything that might change the field set is a rebuild. A patch agent that
discovers mid-run that its change is structural returns `ESCALATE_REBUILD` and the parent re-queues
that app for the rebuild path — the safety valve that makes the hybrid safe.

**Never deletes a graph node.** A removed record, screen, field or whole app is reported for review
only. (Same rule as `update-functional-from-diff` §Safety.)

## Resources

- `references/impact-rules.md` — the change → app → mode decision tables: file→app reverse index,
  PATCH vs REBUILD classification, escalation, deletions, new apps. **Read this before Phase 3.**
- `references/metadata-diff-patch-agent.prompt.md` — PATCH input renderer.
- `references/metadata-rebuild-agent.prompt.md` — REBUILD input renderer (adds `CHANGED_RECORDS` +
  `REBUILD_REASON` to the standard per-app inputs so the agent knows why it was called).
- **PATCH agent** `agents/metadata-diff-patch-agent.md` → `breeze:metadata-diff-patch-agent`.
- **REBUILD agent** `agents/metadata-flow-structuring-agent.md` → `breeze:metadata-flow-structuring-agent`
  (unchanged, shared with `generate-functional-from-metadata`).
- Mapping rules: `../generate-functional-from-metadata/references/rules.md` (the metadata MAPL
  overlay) — do NOT restate it here.
- SSOT: `../shared/functional/{core.md, human-overlay.md, system-overlay.md, upsert.schema.json, validate.py, verbs.json}` (ADR 0001).
- Validators: `../generate-functional-from-metadata/validators/` — passed to the REBUILD agent as
  `VALIDATORS_PATH`. This skill adds no validator of its own.

## Inputs / Outputs

- **Input:** the **baseline commit file** (argument, or `.breeze.json → targetRepos.metadataBaselineFile`),
  the metadata tree root (`.breeze.json → targetRepos.metadataRoot`), and the baseline run's
  `{metadataRoot}/.breeze-metadata-output/applications.json`.
- **Output:** functional graph updated in place; the baseline file rewritten with the new commit
  ids; a run record and a human-readable change report under
  `{metadataRoot}/.breeze-metadata-output/diff-runs/<runId>/`.

### The baseline commit file

One repo per line, `<repo> <commit>`. Parsing is deliberately liberal:

```
# payroll tree — graph generated to these commits on 2026-11-10
pippen-leave                 8f2c1ab9d4e07c3b51aa0f6e2d8c94173b5ea620
apy-account-unknown-list     3d9e4f1
epy-agenda-control@a71bc90
pippen-navigate, 55c1d02e9f3a4b8c7d6e5f0a1b2c3d4e5f607182
```

- Separator: whitespace, a comma, or `@`. Blank lines and `#` comments are kept verbatim on write-back.
- `<repo>` may be a bare basename, a path relative to `metadataRoot`, or an absolute path. Resolve a
  basename against `metadataRoot` with a glob; **if a basename matches two directories, stop and ask** —
  never guess which repo was meant.
- `<commit>` may be abbreviated; resolve with `git -C <repo> rev-parse <sha>^{commit}`.
- A repo in the tree but **absent from the file** has no baseline: list these and ask whether to
  skip them or treat them as new (full generation). Do not silently diff them from the empty tree.
- A repo in the file that no longer exists on disk: report and skip.

## Write-back contract ⛔

After the run, each repo's line is updated to its **current** commit **only if every app affected in
that repo completed successfully**. A repo with any `failed[]` app keeps its old baseline, so the
next invocation retries exactly that work. This is the whole resume story — get it wrong and failures
are silently dropped.

- Preserve comments, ordering and spacing; replace only the sha token.
- Write `<baseline-file>.bak` once before the first rewrite.
- `--no-write-back` skips it entirely (useful with `--dry-run`, which never writes anyway).

---

# PHASES

## Bootstrap (ONCE)

1. Resolve `projectUuid` per **## Project**, print the `Project:` line, load `projectContext`.
2. Resolve `apiBase` / `uiBaseUrl` from `breeze.config.json`, overridable in `.breeze.json`.
3. Resolve `metadataRoot` — argument → `.breeze.json → targetRepos.metadataRoot` → ask. Validate it
   holds at least one `**/json/MAPL(*).json`.
4. Resolve the **baseline file** — first non-flag argument → `.breeze.json →
   targetRepos.metadataBaselineFile` → ask. Persist the path to `.breeze.json`.
5. **Load the index.** Read `{metadataRoot}/.breeze-metadata-output/applications.json`.
   - **Missing?** The reverse index is what makes this skill cheap. Offer to build an index-only copy:
     spawn `breeze:metadata-application-discovery-agent` (per `generate-functional-from-metadata`
     Phase 0) with `OUTPUT_PATH = {metadataRoot}/.breeze-metadata-output/applications.index.json`.
     **Never** write it to `applications.json` — that filename is the generator's resume checkpoint
     and a fresh one would make a later generate run think nothing had been done.
   - Cache per app: `appId`, `repo`, `repoPath`, `flavor`, `personaHuman`, `personaSystem`,
     `moduleType`, `screens[]`, `filters[]`, `writeHandlers[]`, `ajaxEndpoints[]`, `steps[]`.
6. `apiKey` — needed only if any app ends up on the REBUILD path. Resolve lazily (before Phase 6,
   once the plan is known) from `.breeze.json`; if absent, prompt with
   `<uiBaseUrl>/mcp/generate/key`, save under `apiKey`, reply only "API key saved." **Never echo it.**
7. `runId = <UTC yyyymmdd-HHMMSS>`; `RUN_DIR = {metadataRoot}/.breeze-metadata-output/diff-runs/{runId}`.
   `mkdir -p`. **If a `diff-runs/*/run.json` exists with `status != "done"`, offer to resume it
   instead** (same contract as the generator's checkpoint) — do not start a second run over the same
   baseline.

## Phase 1 — Resolve current commits

Per repo in the baseline file (honour `--repos` if given):

1. Confirm it is a git work tree: `git -C <repoPath> rev-parse --git-dir`.
2. `--fetch` given → `git -C <repoPath> fetch --quiet` first. **Default is local only** — the
   "latest commit" is the local `HEAD`. Say which you used in the Phase 2 table; on a stale clone a
   local-only run will quietly find no changes.
3. `CURRENT = git -C <repoPath> rev-parse HEAD`.
4. Verify the baseline is reachable: `git -C <repoPath> cat-file -e <baseline>^{commit}`.
   - **Not found** (shallow clone, force-push, wrong sha) → mark the repo
     `BASELINE_UNREACHABLE`. Do **not** fall back to diffing from the root commit — that would
     rebuild the whole repo. List these repos and ask: deepen the clone (`git fetch --unshallow`),
     correct the sha, or skip.
5. `baseline == CURRENT` → repo unchanged; drop it from this run (it still gets its line preserved).

## Phase 2 — Diff each changed repo

```bash
git -C <repoPath> diff --name-status <baseline> <CURRENT>
```

Record status (`A`/`M`/`D`/`R`) per path. Then drop the irrelevant: `*.md`, `*.txt`, `*.lock`,
`*.log`, `.gitignore`, `build.gradle*`, `gradle/**`, `settings.gradle`, `lib/**` binaries, tests
(`*Test.java`, `src/test/**`), CI (`.github/**`, `azure-pipelines/**`, `Jenkinsfile`), `docs/**`,
`.idea/**`, `.vscode/**`. **`*.json` is NOT irrelevant here** — in a metadata tree the JSON *is* the
source. Keep `json/**`, `mod.json`, `batch_config.json`.

Print a per-repo table — repo, baseline→current (short shas), commits spanned
(`git rev-list --count`), files kept, files skipped.

## Phase 3 — Resolve changed files to applications

**Read `references/impact-rules.md` first.** For every kept path, resolve the affected app ids via
the reverse index (§A of that file), then classify the change (§B) into `PATCH` or `REBUILD`.

Per affected app, accumulate: `{appId, repo, mode, reasons[], changedRecords[], changedPaths[]}`.
A single app may collect several changes — **the strongest mode wins** (`REBUILD` beats `PATCH`).
`--mode rebuild|patch` forces every app onto one path; `--apps ID,ID` restricts the run to those ids
(and still reports what else the diff touched).

Three cases that are not an app update, handled per §D/§E of the rules file:

- **New app** — an added `MAPL(*)` with no entry in the index. It has no confirmed persona, so it
  needs one: resolve a candidate per the metadata persona rules and **confirm it with the user**
  (a one-app version of the generator's persona gate). Then REBUILD.
- **Deleted app** — a deleted `MAPL(*)`. Report the app id, its Outcome name and what sits under it.
  **Never delete graph nodes.**
- **Deleted record inside a live app** — a removed screen/filter/field. REBUILD the app (its field
  set changed) and list the removal in the report for review.

## Phase 4 — Shared fan-out gate ⛔

A change under `src/main/java/**/submodules/**`, or to a record shared by many apps, can resolve to
hundreds of apps. Before any work:

1. Compute the affected-app count and the repos spanned.
2. If it exceeds `--max-apps` (**default 25**), stop and present the picture:

   ```
   ⛔ Shared change detected

   submodules/CustomFormal_BTN_Verify_base.java   (1 distinct version, 63 repos)
     → 312 apps affected across 63 repos
     → all REBUILD (role-conditional visibility ⇒ scenario structure)
     → est. ~70k tokens/app · multi-session

   Everything else in this diff: 9 apps (4 PATCH, 5 REBUILD)

   Process all 312 / cap at N / skip the shared change and do the other 9 / list and stop?
   ```
3. Wait. `--all-on-shared` pre-answers "process all" for unattended runs; `--dry-run` always stops here.

A shared-framework change is also a reason to refresh `shared-framework-brief.md` — re-run the
generator's Phase 0b for the affected file before rebuilding apps that depend on it, and pass the
updated brief to every agent in this run.

## Phase 5 — Present the plan and wait ⛔

```
Diff plan · payroll tree · 11 repos changed of 94

repo                      base→cur    apps  PATCH  REBUILD   reason
pippen-leave              8f2c1ab→a4d  3      2       1       MFID label ×2; MAPLQ step added
apy-account-unknown-list  3d9e4f1→77c  1      0       1       MSCR S8KE: 2 fields added
pippen-navigate           55c1d02→91b  2      2       0       MMSG text; CustomFilter branch
…

new apps:      CEPAY0901 (pippen-leave) — persona to confirm
deleted apps:  none
removals:      MFID(LEAVE) F004 dropped → review (no node deleted)

totals: 9 apps · 4 PATCH · 5 REBUILD · 0 skipped
write-back: enabled (per repo, only on full success)
```

**Wait for confirmation.** `--dry-run` stops here for good and writes the report only.

If the plan is **empty** — every changed file classified as no functional impact — report it the way
`update-functional-from-diff` does: *"No functional impact detected in this diff. No graph updates
needed."*, list what was examined and why, and still write the baseline back (the graph is correct
at the new commits).

## Phase 6 — Execute

Two queues, both in batches of up to 3 (drop to 1 near context budget). Run the PATCH queue first —
it is cheap, and a `ESCALATE_REBUILD` from it adds to the REBUILD queue before that queue starts.

### 6a · PATCH queue

Render `references/metadata-diff-patch-agent.prompt.md` per app and spawn
`breeze:metadata-diff-patch-agent`. Each returns ONE line:

```
OK · app: <id> · mode: patch · updated: <n> · created: <n> · flagged: <n> · report: <path>
ESCALATE_REBUILD · app: <id> · reason: <why the change is structural>
FAIL_PATCH · app: <id> · <reason>
```

`ESCALATE_REBUILD` → move the app to the REBUILD queue (record the escalation; it is the signal that
§B of the impact rules mis-classified something, worth reading later).

### 6b · REBUILD queue

Render `references/metadata-rebuild-agent.prompt.md` and spawn
`breeze:metadata-flow-structuring-agent` — the same agent the generator uses, with the same contract.
Paths:

```
OUTPUT_DIR         = {metadataRoot}/.breeze-metadata-output/{repo_name}
OUTPUT_PATH_HUMAN  = {OUTPUT_DIR}/metadata_app{APP_ID}_{personaHuman_slug}.json
OUTPUT_PATH_SYSTEM = {OUTPUT_DIR}/metadata_app{APP_ID}_System.json
```

Same paths the generator used, so a rebuild overwrites that app's payload artifacts — the file on
disk stays the current replay artifact. **Never** write under `{repo_path}`.

Personas come from the index (already confirmed in the baseline run) — do **not** re-infer them. The
only exception is a new app, confirmed in Phase 3.

`fields: N/N` must be equal; `10/9` is a `FAIL_VALIDATE`. The parent never runs validators and never
POSTs — the agent owns both.

### 6c · Checkpoint

After **every** batch, rewrite `{RUN_DIR}/run.json`:

```json
{
  "runId": "20261124-091500", "status": "running",
  "projectUuid": "…", "metadataRoot": "…", "baselineFile": "…",
  "fetched": false,
  "repos": [{ "repo": "pippen-leave", "baseline": "8f2c1ab…", "current": "a4d91e…",
              "apps": ["CEPAY0558"], "writeBackEligible": false }],
  "completed": [{ "appId": "CEPAY0558", "mode": "rebuild", "outcomeName": "…",
                  "human": 200, "system": 200, "fieldsDeclared": 4, "fieldsReferenced": 4,
                  "completedAt": "…" }],
  "escalated": [{ "appId": "CEPAY0612", "from": "patch", "reason": "…" }],
  "failed": [{ "appId": "CEPAY0560", "stage": "rebuild", "prefix": "FAIL_VALIDATE", "reason": "…" }],
  "remaining": ["CEPAY0561", "…"],
  "flagged": [{ "kind": "record-removed", "appId": "…", "detail": "…" }]
}
```

Resume reads `run.json`, skips `completed[]`, and continues `remaining[]` — the commits are pinned in
the file, so a resumed run diffs exactly the same range even if someone has since pushed.

## Phase 7 — Verify

1. For 2–3 updated scenarios, `Functional_Graph_Search` and confirm `score > 0.4`.
2. For each REBUILT app, confirm both persona halves still resolve under the **one shared Outcome**
   (the rebuild must not have minted a second outcome name — if it did, fix it in Phase 8).
3. For each PATCHED app, re-read the specific node that was edited
   (`Get_all_steps_actions_for_a_scenario_id`) and confirm the new value is live.

## Phase 8 — Reconcile (outcome-level only)

Only if this run **minted** an Outcome (a new app, or a rebuild that renamed one). Then, exactly as
the generator's finalization: list all Outcomes, merge same-capability duplicates to one canonical
name via `Merge_Functional_Nodes`, never merge distinct capabilities, and **never merge below the
Outcome** — below-outcome nodes are coverage, and in a diff run they are the very thing you just
updated. Record merges in `run.json → reconciliation`.

If no Outcome was minted, skip this phase and say so.

## Phase 9 — Journey map delta + write-back + report

1. If any rebuilt app's `audit.appTransitions[]` changed, regenerate
   `{metadataRoot}/.breeze-metadata-output/journey-map.md` from the union of all payload files on
   disk (not just this run's — a partial rewrite would drop every untouched hand-off).
2. **Write the baseline file back** per the **Write-back contract** above: a repo's sha advances only
   if none of its apps are in `failed[]`. Print exactly which repos advanced and which were held.
3. Write `{RUN_DIR}/report.md` and print the summary:

```
## Metadata diff update · 20261124-091500

Project: Payroll Modernisation (ea2681cb-…)
Repos changed: 11 of 94 · commits local HEAD (no fetch)

| mode    | apps | ok | failed | escalated |
|---------|------|----|--------|-----------|
| patch   |  4   | 3  |   0    |     1     |
| rebuild |  6   | 6  |   0    |     —     |

Nodes: outcomes 0 new · scenarios 2 new, 4 updated · steps 3 new · actions 11 new, 9 updated
Fields: 100% coverage held on every rebuilt app (7/7, 4/4, 9/9, …)

Flagged for review (nothing deleted):
  · MFID(LEAVE) F004 removed — action "Enter the reason" still live under CEPAY0558
  · CEPAY0450 MAPL deleted — Outcome "Allowance Correction" retained

Baseline advanced: 10 repos · held at old sha: 1 (pippen-navigate — 1 app failed)
```

---

# REFERENCE

## Cost
A PATCH app is ~10–25k tokens. A REBUILD app matches the generator: small ~30k, medium ~70k, large
~150k+. A typical sprint diff (a handful of repos) is one session; a shared-framework change is not.

## Failure recovery
| prefix | meaning | fix |
|---|---|---|
| `FAIL_PATCH` | node walk or write failed | re-spawn; if it repeats, force `--mode rebuild` for that app |
| `ESCALATE_REBUILD` | the change was structural after all | automatic — it moves queues; review §B of the impact rules if it recurs |
| `FAIL_VALIDATE` | rebuild broke a hard gate (usually field coverage) | inspect the payload file on disk, re-spawn |
| `FAIL_UPSERT` | POST failed | re-curl the saved payload with the `api-key:` header — no re-spawn |
| `BASELINE_UNREACHABLE` | baseline sha not in the clone | `git fetch --unshallow`, or correct the sha in the file |

Clear the app from `failed[]`, re-add to `remaining[]`, resume. The repo's baseline was held, so a
plain re-invocation also works.

## Safety rules
1. **Never delete a functional node.** Removals are reported, never applied.
2. **Never advance a repo's baseline on partial success.**
3. **Never re-infer a persona** for an app that already has one in the index.
4. **Never diff from the root commit** when a baseline sha is unreachable.
5. **Never write generated artifacts into a source repo** — everything goes under
   `.breeze-metadata-output/`.
6. **Never print the API key.**
7. Present the plan and wait before writing, except under `--all-on-shared` (which pre-answers the
   fan-out gate only, not the Phase 5 plan).

## When NOT to use
- The metadata graph has never been generated → `/breeze:generate-functional-from-metadata`.
- A single imperative repo with two SHAs → `/breeze:update-functional-from-diff`.
- Design graph → `/breeze:update-design-from-diff`.

## See also
- `/breeze:generate-functional-from-metadata` — the first-pass generator this skill maintains.
- `/breeze:validate-functional-graph` — post-update quality checks.
- `/breeze:impact-analysis` — what a proposed change would touch, before it is made.
