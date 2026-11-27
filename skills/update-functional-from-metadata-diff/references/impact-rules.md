# Metadata diff → impact rules

> Read this before Phase 3 of `update-functional-from-metadata-diff`.
>
> The record-type semantics themselves (what a `MAPL` is, the `MAPLQ` verb → action mapping,
> `apis[]` typing, the field-capture gate) live in
> `../../generate-functional-from-metadata/references/rules.md` and the SSOT under
> `../../shared/functional/`. This file adds only what is specific to a **diff**: which apps a
> changed path affects, and how much of the graph that invalidates.

---

## §A — File → application (the reverse index)

`applications.json` from the baseline run already holds, per app, the `screens[]`, `filters[]`,
`writeHandlers[]`, `ajaxEndpoints[]` and `steps[]` that discovery parsed out of its `MAPL`. That is
the reverse index: a changed record maps back to every app that referenced it.

| Changed path | Resolves to | How |
|---|---|---|
| `json/MAPL(<id>).json` | app `<id>` | the id is in the filename |
| `json/MSCR(<s>).json` | every app whose `screens[]` contains `<s>` | index lookup |
| `json/MCAP(<s>).json` | every app whose `screens[]` contains `<s>` | index lookup |
| `json/MFLT(<h>).json` | every app whose `filters[]` contains `<h>` | index lookup |
| `json/MFID(<g>).json` | **not in the index** — see §A.1 | grep, then repo fallback |
| `json/CRUD(<mod_table>).json` | Flavor B / `customHtml` apps in that repo; if none, every app in the repo | index + flavor |
| `json/MMSG(<id>_<code>).json` | app `<id>` | the app id is the filename prefix |
| `json/PNTC(<id>_<code>).json` | app `<id>` | filename prefix |
| `json/WWZA(*)`, `WWSC(*)`, `WWSS(*)` | wizard apps in that repo (apps whose `steps[]` reference the wizard runtime) | index + repo |
| `json/MAAP(*)`, `json/MASC(*)` | that batch app | filename |
| `**/CustomFilter<X>.java` | every app whose `filters[]` contains `$CustomFilter<X>` | index lookup |
| `**/writedata/*.java`, `**/WriteData*.java` | every app whose `writeHandlers[]` names it | index lookup |
| `src/main/resources/web/*.js`, `*.html` | Flavor B apps in that repo | index |
| other `src/main/java/**` in the repo's **own** `app/` package | every app in that repo *(coarse — the verticle is shared)* | repo fallback |
| `src/main/java/**/submodules/**` | **SHARED** — every app in every repo carrying that file | §A.2 |
| `mod.json`, `batch_config.json` | repo identity / schedule only — no functional impact unless an **address or schedule** changed; diff the hunk before deciding | hunk inspection |
| `build.gradle*`, `gradle/**`, `lib/**`, `*.md`, tests, CI | **irrelevant** | skip |

### §A.1 — `MFID` has no index entry

Discovery deliberately never opens `MSCR`/`MFID` (that depth belongs to the per-app agent), so the
index records *which screens* an app shows but not *which field groups* those screens pull from.
Resolve an `MFID(<g>)` change in this order:

1. `grep -l "<g>" <repoPath>/**/json/MSCR(*).json` → the screens that reference the group → index
   lookup on those screen ids. This is cheap and exact.
2. No hit → **repo fallback**: every app in that repo. Over-inclusive on purpose; the alternative is
   missing a field change, which the coverage gate exists to prevent.

Record which route was used in `reasons[]` — a run that leaned on the fallback a lot is a hint the
index should carry field groups.

### §A.2 — The shared-framework case

`src/main/java/**/submodules/**` is platform code copied byte-identical into every repo. A change
there is **one logical change that lands in N repos**, and git will report it once per repo as the
clones are updated.

1. Collapse it: group by the path **relative to `src/main/java`** and `md5sum` the new blob. One
   distinct hash = one logical change, however many repos report it.
2. Affected apps = every app in every repo that carries that file — not just the repos whose diff
   happened to include it (a repo may simply not have been updated yet).
3. Always route through the **Phase 4 fan-out gate**. Never process it silently.
4. Classify per §B against the *content* of the change: a role branch or a visibility rule is
   structural (REBUILD); a log line or a comment is no-impact.

---

## §B — PATCH or REBUILD

Classify **every** change; an app takes the strongest mode any of its changes earns.

### REBUILD — the shape of the subtree may change

| Change | Why |
|---|---|
| `MAPLQ` steps added, removed or reordered | the step list *is* the scenario skeleton |
| a `MAPLQ02` verb changed | the step may move between the human and system halves |
| `MAPLQ03` target changed | points at a different screen/filter/handler |
| `MAPLR` / `MAPLS` changed | branch structure ⇒ scenario count (`Err` vs `Main` routes are distinct scenarios) |
| `MAPLP` parameter names changed | `@`-prefixed `GoApplication` targets re-resolve |
| `MSCR` grid changed — any field code added or removed | the declared field set changed ⇒ coverage |
| `MFID` / `MCAP` — a field code **added or removed**, or a `type` changed (text → dropdown) | field set / widget class ⇒ action count and verb |
| `MFLT` / `CRUD` — output columns or joins added or removed | system-half field coverage |
| a new `$.ajax` endpoint, or a new registered EventBus address | new `apis[]` entry on a new action |
| a Java handler gains or loses a persisted field, an address, or a role branch | structural behaviour |
| `MAPL(*)` **added** | brand-new app — see §E |
| more than **3 records** changed for one app, or the `MAPL` hunk exceeds **40 changed lines** | too much moved to patch with confidence |
| anything the classifier cannot place with certainty | **the tie-breaker** |

### PATCH — a value changed, the shape did not

| Change | What the patch agent does |
|---|---|
| `MFID` / `MCAP` label text for an existing field code | update that action's name and/or description |
| `MFID` `required` Y↔N, or a length/format constraint | update that action's description |
| `MMSG` message text | update the owning action's description (or the error-branch scenario's) |
| `MAPLD01` title **reworded for the same capability** | update the Outcome description — **not** its name unless the user asks (the name is the Human↔System join) |
| `MAPLD02` description | update the Outcome/Scenario description |
| `MFLT` condition or threshold changed (`C05=101` → `C05=102`), same columns | update that system action's description |
| `PNTC` notification subject/body | update the notification action's description |
| a Java handler's internal logic, same I/O and no new branch | update that action's description |

### Explicitly NO-OP

Formatting, comments, whitespace, a reordered JSON key with no value change, a log statement, a
version bump, a dependency change, test files, CI. Report them as examined-and-skipped; never spawn
an agent.

> **`MAPLD01` renaming is the one trap in the PATCH column.** Both halves of an app join on the
> Outcome *name*. Changing it on one half breaks the join; changing it on both is a rename of a
> shared node that other apps may also sit under. So a PATCH never renames an Outcome — it updates
> the description and reports the title drift for the user to decide.

---

## §C — Escalation

The patch agent is the last line of classification, because it is the only thing that has seen both
the diff hunk **and** the live nodes. It returns `ESCALATE_REBUILD` when:

- the node it expected to patch does not exist (the graph is further from the metadata than the diff
  suggested);
- the change turns out to add or remove a field, step or branch;
- the edit would need more than **3** node writes, or would need to create a Step;
- the app's Outcome resolves to more than one candidate, or to none.

The parent moves that app to the REBUILD queue — it never tries a partial patch and never leaves the
app unprocessed. Repeated escalations of the same kind mean §B needs a row.

---

## §D — Deletions

**No functional node is ever deleted by this skill.** Report and move on:

| Deleted in git | Report as |
|---|---|
| `MAPL(<id>)` | app retired — name the Outcome and the scenarios/steps/actions still live under it, per persona |
| `MSCR` / `MFID` / `MCAP` referenced by a live app | the app is REBUILT (its field set shrank); list the actions that will no longer be re-emitted |
| `MFLT` / `CRUD` / a Java handler | same — REBUILD the app, list the system actions affected |
| a whole repo removed from disk | report every app it held |

A rebuild **merges by name**: it refreshes what it emits but does not remove what it no longer
emits. So an action for a deleted field survives the rebuild and must appear in the report's
*flagged* list. This is deliberate — losing a flow costs more than carrying a stale action until
someone confirms.

---

## §E — New apps

An added `MAPL(*)` with no index entry is a generation, not an update:

1. Parse it as discovery would — `MAPLD01/02`, `steps[]`, `declaredParams[]`, `hasRouting`,
   `screens[]`, `filters[]`, `writeHandlers[]`, `appTransitions[]`, plus `ajaxEndpoints[]` for
   Flavor B.
2. Resolve `personaSystem` mechanically. Resolve `personaHuman` per the metadata persona rules —
   **title above repo name, per app, never per repo** — and **confirm it with the user**, reusing an
   existing graph persona name verbatim where one fits. Never stamp an inference as authoritative.
3. REBUILD it through the standard per-app agent.
4. Append it to `applications.json` (or `applications.index.json`) so the next diff run can find it.
   Without this step, every later run re-treats it as new.
