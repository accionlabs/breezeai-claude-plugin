# Vert.x metadata-driven → Functional Graph mapping rules — adapter

> **Read the single source of truth FIRST** (ADR 0001): `../../shared/functional/core.md`
> + `human-overlay.md` (human half) + `system-overlay.md` (System/External half). This
> file is the **metadata source-extraction adapter** — record types, MAPLQ verb mapping, metadata
> persona resolutions, apis[] typing, the field-capture gate. It refines, never overrides,
> the shared rules; hard gates are enforced by the shared `validate.py` (shimmed in this
> skill's `validators/`).

This targets a Vert.x metadata-driven platform: ~hundreds of Vert.x/Java
Gradle modules sharing a `webapp-engine`. Behaviour is **declared in JSON metadata**,
not imperative code. The functional flow for every feature is already written down in
a `MAPL` record. This file is the canonical mapping; it is embedded in both metadata agents'
system prompts.

---

## The record types you will read

| Record (filename `TYPE(KEY).json`) | Meaning | Used for |
|---|---|---|
| `MAPL(<appId>)` | **Application recipe** — the ordered step flow | Scenario skeleton + steps + action verbs |
| `MSCR(<screenId>)` | Screen layout — a positional grid of **widget tokens** in `MSCRP.<date>.<row>.MSCRP01`. It does **NOT** list field codes | screen shape; row positions |
| `MFID(<screenId>)` | **One record per field, MANY records per file** — the file is keyed by screen and its `values[]` array holds every field of that screen, commonly tens, sometimes hundreds. Per record: `MFIDAK3` = the full field code, `MFIDC01` = its screen, `MFIDP01` = its label, `MFIDP02` = its section, `MFIDP09` = a list/reference id where present | 100% field enumeration |
| `MFLT(<filterId>)` | Declarative DB query. `MFLTD01` business name, `MFLTC01` base table, `MFLTP01` = **primary conditions**, `MFLTP02` secondary conditions, `MFLTP03` joins, `MFLTP04` output columns, `MFLTP05` sort, `MFLTP06` aggregates, `MFLTP07` parameter defaults, `MFLTP08` empty/default handling | System data-read actions + field detail |
| `MWRT(<writeId>)` | **DataWrite definition** — target table (`MWRTC01`) + the full declared column map (`MWRTP`). The declared shape of what a `WriteData` persists | System write actions **and field enumeration** (the provable column list for a `WriteData`, which the Java handler is not) |
| `CRUD(<module_table>)` | Per-table CRUD access (custom-HTML modules) | System data actions + columns |
| `MMSG(<appId_code>)` | User/validation messages | action descriptions / error branches |
| `MCAP(<screenId>)` | **Screen caption / label definitions** (`MCAPP01` = label text) | **field labels for custom-HTML screens that have NO `MFID`** — a second field source for the 100% gate |
| `PNTC(<appId_code>)` / `MYLD` / `MERR` | Call-script, letter/mail and error-notification templates (subject, body, `${ReplaceKey}` tokens) | System-half contact, delivery and failure-notification action descriptions — what is sent, to whom, against what deadline |
| `CCTC(<appId>_<seq>)` | Custom tab/content record — `CCTCD01..04` tab id/label/anchor/init call, `CCTCD05` **embedded JavaScript, including `$.ajax` calls** | human tab flows + `REST` apis[] — endpoints live HERE, not only in `web/*.js` |
| `MYSC(<scriptId>)` | **Judgment-script table** — declarative decision rules (condition columns `MYSCC*`, field refs `MYSCD*`, rule text `MYSCS*`) | System decision/validation actions; the business rules behind a judgment app |
| `POUT` / `PFOR` / `PFIN` / `PTET` | Output-data / print-form / finish / test definitions. `POUT` names its **source filter** | System output-generation actions + the filter they read |
| `MCNT` | Counter / sequence definition | System action detail where a number is issued |
| `WWZA` / `WWSC` / `WWSS` | Wizard definition / Wizard screen definition / Wizard sub-screen (questions + inputs) | Wizard-driven apps — the definition trio the Wizard runtime renders |
| `MAAP(<appId>)` | **Batch application definition** — `MAAPP01` title, `MAAPP02` description, `MAAPQ` input parameters. Has **NO step flow** (no `MAPLQ`) | System persona; Outcome + Scenario name. See "Batch applications with no MAPL" |
| `MASC(<appId>_E####)` | **Error / exit-code catalogue** for one batch app (`MASCP01` level, `MASCP02` cause, `MASCP03` message, `MASCP04` operator instruction). NOT a schedule definition and **NOT an application** | System-half error-branch actions |
| `mod.json` | Vert.x module descriptor | module identity |

> **Filename reality check.** Most records are `TYPE(KEY).json`, but some repos hold
> **non-standard filter filenames** such as `Filter_<appId>_<filterId>.json` — real filters that a
> `MFLT(*)` glob never matches. Always glob `**/json/*.json` as a backstop and classify by the
> record's own `*AK1` type field, not by filename alone. Unclassified files in a `json/` folder are
> a finding, not noise — list them in `audit.warnings[]` / `unclassifiedRecords[]`.

> **`MCAP` matters for the hard gate.** Some modules declare their fields ONLY in `MCAP` —
> custom-HTML screens with no `MFID` at all. If you enumerate from `MFID`/`MFLT`/`CRUD` alone,
> `audit.declaredFields[]` comes back EMPTY and `field-coverage` passes **vacuously at 0/0**: the
> financial-completeness guarantee silently does not hold. Whenever a screen resolves no `MFID`,
> look for `MCAP` before concluding the app declares no fields.

### Field codes: derived, and often not declared locally

A field code is **composed**, not listed: `<screenId><row><typeLetter><seq>` — the row comes from the
`MSCR` grid position, the type letter from the widget token at that position. **The `MAPLQ04`
parameter lists are the most reliable local inventory of the field codes an app actually uses** —
harvest them from there as well as from `MFID`.

Expect codes with **no local `MFID` record** (no label available in the tree). That is normal, not a
parsing error. When it happens: use the code itself in the action, say what it does from the `MAPL`
step and the filter it feeds, and record the codes in `audit.warnings[]` as `"field codes referenced
with no local MFID: …"`. **Never invent a label.** Do NOT add an undeclared code to
`audit.declaredFields[]` — the `field-coverage` gate is asserted against what is declared; padding
it with unlabelled codes converts a clean pass into a false one.

### MAPL internals

- `MAPLD01` = feature title, `MAPLD02` = description.
- `MAPLD03` = **entry/control handler name, NOT a role code.** Observed values are control
  identifiers (`StartControl`, `SS01`, `DF01`, `WD01`, `BackNavigate`, `WDRoleCheck`), and the SAME
  value appears under apps owned by different business roles. **Never treat it as a persona seed** —
  see "Persona rules" below for what to do instead.
- `MAPLQ.<date>.<NN>` = ordered steps. Each step:
  - `MAPLQ01` = step name
  - `MAPLQ02` = **verb** — `ShowScreen` | `DoFilter` | `WriteData` | `GoApplication` | `EndApplication` (+ `DetermineRoleByWebAppEngine` etc.)
  - `MAPLQ03` = target id (screen id / filter id / `$CustomFilterXXXX` / WriteData handler / target app id)
  - `MAPLQ04` = parameters
- `MAPLP.<date>.<NN>.MAPLP01` = **declared parameter names** (`endAppId`, `backPrm3…10`, …). These
  resolve the `@`-prefixed `GoApplication` targets — `@endAppId` is satisfied by the `endAppId`
  parameter declared here.
- `MAPLR.<date>.<NN>` = **button → routing table**: `MAPLR04` = button/handler name (`Back`, `End`,
  `WDKitAssersion`), `MAPLR06` = screen+button id (`S9UR02B01`), `MAPLR07` = route class
  (`Main` / `Err`). This is the branch structure — which button leads where, and which path is the
  error path.
- `MAPLS.<date>.<NN>` = **step transition chain**: `MAPLS01` = transition kind (`CNT` = continue),
  `MAPLS02` = from-step, `MAPLS03` = to-step. Together with `MAPLR` this is the app's state machine.

> **`MAPLR`/`MAPLS` are branch structure, and the graph has no lateral edges.** The upsert schema is
> a strict tree (`persona → outcome → scenario → step → action`) with no `next`/`link`/`transition`
> field. So express branching as **distinct Scenarios** (one per materially different path — e.g.
> the `Err` route vs the `Main` route) and as explicit step ordering, never as an invented edge.
> Do not silently flatten several routes into one linear scenario.

### MAPLQ verb → functional meaning

| `MAPLQ02` verb | Half | Functional action |
|---|---|---|
| `ShowScreen <S###>` | **Human** | a UI step — user provides/reviews the fields on that screen (`MSCR`+`MFID`) |
| `DoFilter <H###>` | **System** | a data-read — resolve `MFLT(<H###>)`; action describes the query, joins, conditions |
| `DoFilter $CustomFilterXXXX` | **System** | a custom read. Resolve it per "Resolving a handler target" below — the class is almost always in the tree — and where `MFLT(XXXX)` also exists that record carries the query (`$CustomFilter<filterId>` ⇒ `MFLT(<filterId>)`). Read both when both exist |
| `WriteData <Handler>` | **System** | a write/side-effect. `MAPLQ03` is an **EventBus address, not a file path** — resolve it per "Resolving a handler target" below, and read the `MWRT` it writes (declared column map) where one exists; describe the persisted/output data |
| `WriteData DetermineRoleByWebAppEngine` | **System** | role resolution — the engine resolves the signed-in user's role into `$role` at runtime. Emit ONE System action ("Resolve the operator's role"); if later steps branch on `$role`, the app serves MORE THAN ONE human persona — see "Persona rules" |
| `GoApplication <appId>` | **Both** | a **hand-off to another application** — NOT terminal, NOT an ordinary leaf action. See "Application chaining" below |
| `GoApplication @<param>` | **Both** | same, target resolved at runtime — resolve `@<param>` against the `MAPLP` parameter names and the `MAPLQ04` candidate list before giving up |
| `EndApplication` | — | terminal; not emitted as an action |

## Application chaining (`GoApplication`) — do NOT drop it

`GoApplication` is a first-class, high-frequency verb (it can outnumber `ShowScreen` in
navigation-heavy trees, and is routinely among the most common verbs in a tree). Dropping it turns
every application into an island and loses the multi-app journeys the business actually runs — e.g.
one real-world life event that chains several modules together. `MAPLQ03` holds the target: a
literal app id, or a runtime variable (`@endAppId`, `@fromAppId`, `@backAppId`) whose candidate ids
are listed in `MAPLQ04` / declared in `MAPLP`.

Treat it as a **flow edge, not a leaf**:

1. **Emit it as the closing Step of the scenario**, named for the business hand-off —
   `Continue to <target capability>` (human half) / `Hand off to <target capability>` (System half).
   Name the capability, never the raw app id; the action's description MUST name the target app id
   and what is carried over (the `MAPLQ04` parameters). Never use a UI-flavoured
   "navigate"/"redirect" word — the forbidden-word gate rejects those.
2. **Resolve the target.** A literal app id is used directly. An `@`-prefixed target is a runtime
   parameter — resolve it against `MAPLP` parameter names, and against the caller's `MAPLQ04` where
   the caller is known. If it still cannot be resolved, emit the step and record `resolved: false` —
   **never invent a target.**
3. **Record the edge for the journey map.** Append every hand-off to
   `audit.appTransitions[] = [{ fromAppId, toAppId, candidates[], step, resolved, via, external,
   self }]`. The orchestrating skill aggregates these into a journey map artifact.
4. **A `GoApplication` target that is itself an app in the tree is a SUB-APP, not an entry point.**
   Its own MAPL run produces its own Outcome; when the target's capability is a continuation of the
   caller's (same business task, next screen), **reuse the caller's Outcome name** rather than
   minting a second one — the Outcome is the unit of business capability, not the unit of MAPL file.
   Use the live-graph dedup read-back to find it.
5. **A target NOT present in the tree is an external application.** Still emit the hand-off; mark it
   `external: true` and say so in the description. Do not invent its behaviour.
6. **A self-target** (`fromAppId == toAppId`) is a re-entry / refresh loop, not a chain — one action
   describing the repeat condition, and no Outcome-reuse question.
7. **Do NOT fabricate a graph edge.** The schema is a tree; there is no relation field. The hand-off
   lives as a step + action + description + the `audit` record — nothing else.

---

## ⚠️ Every record file is an ARRAY: read `values[]`, never `values[0]`

A metadata file is `{"values":[ … ]}`. Most record types hold exactly one element, so `values[0]`
looks right — and for `MFID` and `MMSG` it is catastrophically wrong.

`MFID` is the one that matters most: the file is keyed by SCREEN and its `values[]` array holds one
record per field of that screen — commonly tens, sometimes hundreds. `MMSG` also carries several.
`MAPL`, `MSCR`, `MFLT`, `CRUD`, `MWRT`, `MAAP`, `MASC`, `MCAP`, `CCTC` and `MYSC` normally hold one
record each, which is exactly why `values[0]` passes unnoticed until it reaches `MFID`.

Reading `values[0]` of an `MFID` file yields ONE field for a screen that declares dozens, which
collapses the field universe by an order of magnitude — and because `field-coverage` asserts against
whatever you enumerated, it then reports a clean `N/N`. A silent, self-certifying failure.
**Always iterate `values[]`.** If a screen appears to declare one field, that is this bug, not the
data.

Confirm the records-per-type ratio for the tree in front of you before the first app, and put it in
the run notes:

```bash
python3 - <<'PY'
import json,glob,collections
c=collections.Counter()
for p in glob.glob('*/json/*(*).json'):
    t=p.split('/')[-1].split('(')[0]
    try: c[t]+=len(json.load(open(p))['values'])
    except Exception: pass
print(sorted(c.items()))
PY
```

## Field labels: an input's label is the `L` record in its own row

On this platform `MFIDP01` is **empty on most input widgets** — the engine renders an input box with
no caption of its own. The label the user actually reads is a **separate `L`-type field in the same
screen row**, the caption drawn beside the input:

| Input field | Its label record | where the label text sits |
|---|---|---|
| `<screen>03E01` | `<screen>03L01` | that record's `MFIDP01` |
| `<screen>04E01` | `<screen>04L01` | that record's `MFIDP01` |

(The row is the two digits after the screen id, so the pairing is exact, not a guess.)

Resolve a field's label in this order: its own `MFIDP01` → the `MFIDP01` of `<screen><same row>L01`
→ the `MCAP` caption for that screen → the bare code, recorded in `audit.warnings[]`. Row pairing is
what recovers the great majority of input labels; skipping it leaves most input actions reading
`Enter <field code>` instead of `Enter <business field name>`, which is the difference between a
reviewable graph and a code dump. **Report the three counts** (own label / paired / unresolved) in
`audit` so the run's label quality is visible per tree rather than assumed.

Widget letters seen in these codes: `E` input · `D`/`U` date and picker inputs · `L` label ·
`H` header · `T`/`I`/`P` display and grid columns · `B` button · `R` formatted result. Treat this as
the usual convention and confirm it against the tree's own `MSCR` tokens; a project may add letters.

## Resolving a handler target (`WriteData` / `$CustomFilter`)

`MAPLQ03` for a handler step is the handler's **EventBus address**, declared inside the implementing
class as `public static final String BUS_NAME = "<that exact string>"` and bound in the module's
`ServiceServer.java` (`serviceEventBus.put(X.BUS_NAME, new X())`). The address takes the form
`<repo-or-appId>/<Name>` or a bare `<Name>`.

**The class filename is frequently NOT the address**, so a `Glob` for `<Name>.java` fails even
though the handler is right there in the named repo. The filename commonly differs from the address
by word order or by an added prefix:

| Address in the `MAPL` | Implementing file |
|---|---|
| `<repo>/WriteData<Thing>` | `<Thing>WriteData.java` |
| `<repo>/<Thing>` | `WriteData<Thing>.java` |

On a large tree this accounts for the great majority of handlers a filename glob reports as missing.
So a failed `Glob` says nothing — go through the order below, and do not give up before the last
step:

1. `Grep` the **whole target string** (the `<repo>/<Name>` form included, quoted) under the named
   repo, or under the current repo for a bare name. The hit is the `BUS_NAME` line of the
   implementing class — read that file.
2. No hit: `Grep` the target in the repo's `ServiceServer.java` / `*Server.java` registry and follow
   the class it binds.
3. Still nothing: `Glob` `**/<Name>.java`, then the word-swapped forms (`<X>WriteData` ⇄
   `WriteData<X>`).
4. Only after all of those: treat it as engine-provided or out-of-tree — an `engine/*` address,
   `DetermineRoleByWebAppEngine`, or a `<repo>/…` address whose repo is not in this tree. Describe
   the operation from the `MAPLQ04` parameters, cite the `MAPL` step, and log `audit.warnings[]`.
   Expect this to be a small minority of targets; **count them and report the count**, because a
   high number means either a genuinely missing repository (raise it with the caller) or that steps
   1–3 were not really tried.

Never cite a path you did not read, and never claim a handler is missing before step 4.

## Batch applications with no MAPL (`MAAP`)

A large share of a metadata tree is batch modules that have a `MAAP` record but **no `MAPL`** — so
there is **no declared step flow at all**. `MAAP` gives you only the title (`MAAPP01`), description
(`MAAPP02`) and input parameters (`MAAPQ`). The flow lives in **imperative Java**.

Rules for these:

- Persona is **`System`** (or `External System` for boundary-crossing ingest/dispatch). There is
  **no human half** — `personaHuman` is `null`.
- **Outcome / Scenario** name comes from `MAAPP01` / `MAAPP02`.
- **Steps/Actions come from the Java entry point**, not from metadata: find the verticle / `main` /
  `*Batch*` / `*Starter*` class, then follow its injected services, the `MFLT`/`MWRT`/`CRUD` records
  it references, and its SQL. Cite every `.java` file you read.
- **The `MASC` catalogue is your error-branch source.** Each `MASC(<appId>_E####)` is one declared
  failure mode: emit a System **action** naming the condition (`MASCP02`) and the operator
  instruction (`MASCP04`) — a step carries no description, so the branch cannot live there. An app
  with N `MASC` records has N declared failure modes; covering zero of them is a defect.
- **`field-coverage` still applies, but its universe is different and MUST be scoped the same way on
  every batch app** — otherwise the gate is meaningless: the same graph can pass at `N/N` or fail
  every check depending on what you put in `declaredFields[]`.

  `declaredFields[]` for a batch app = **the `MAAPQ` input parameters** (always), **plus** any
  `MFLT` output column / `MWRT` column / `CRUD` column the module genuinely declares.

  **Do NOT put raw database columns in `declaredFields[]`.** Many batch modules hold **no
  `MFLT`/`MWRT`/`CRUD` records at all** — data access runs through the Java Data API, and the column
  universe lives in Java table beans (`src/main/java/**/datamodel/table/*.java`, each bean declaring
  its columns as `"<TABLE><FIELD>"` string literals). Those are a data dictionary, not business
  fields: listing them all turns the scenario into a column dump, and listing some of them makes the
  coverage ratio arbitrary.

  Instead: name the **tables** the module reads and writes in the relevant action descriptions,
  record the bean inventory in `audit.warnings[]` (`"<N> columns across <M> Java table beans — not
  metadata-declared"`), and let `field-coverage` assert the `MAAPQ` parameters. Say so plainly in the
  summary: the ratio covers declared inputs, not every persisted column.
- If the module has **no `MAAP` and no `MAPL`** (a pure Java library, an empty placeholder, or a real
  Vert.x REST service with a `Router`), it is **out of scope for this skill** — see "Module
  classification".

---

## ⛔ Entry points are METADATA **plus** CODE — MAPL alone is incomplete

The `MAPL` record declares the **screen flow**. It does NOT declare every endpoint the running app
exposes. Modules routinely register EventBus addresses that the browser calls directly and that no
`MAPLQ` step mentions — inline field validation being the most important, plus resource lookups and
shared formal-screen renderers.

Treating MAPL as the complete entry-point list therefore **silently drops real user-facing
behaviour**. In a financial app that is a correctness problem, not a cosmetic one: it is how a graph
ends up saying *"Enter the change date"* while omitting *"must be 8 digits and a valid calendar
date, else MSG70001"* — because the rule lives behind an endpoint MAPL never names.

**Always reconcile the two sources:**

1. **Declared** — every `MAPLQ03` target across the app's `MAPL` records.
2. **Exposed** — bus addresses / handler registrations in the repo's own `app/` package. A cheap
   grep for quoted `"<module>/<path>"` string constants and `registerHandler(...)` finds them.
3. **Called** — the URLs in `src/main/resources/**/*.js` (`url:` in `$.ajax`), which prove an
   address is reachable from the browser rather than dead.
4. **Diff.** Anything **exposed and/or called but not declared** is an additional entry point.
   Record it in `audit.undeclaredEntryPoints[]` and model its behaviour like any other — do not
   discard it because MAPL is silent.

Typical undeclared addresses (verified in real modules): `<module>/validation`,
`<module>/resources`, `pippen/approver/formal`, `pippen/kit/formal`.

## Reading depth — follow references, do not stop at the MAPL targets

Reading only the classes MAPL names captures the **spine** and misses the leaves: the handlers it
names delegate to validators, services, components and domain classes that hold the actual rules.
Measured on a real module, a MAPL-targets-only pass read **11 of 65** app-package classes (17%).

From each class you read, follow same-repo `import jp.co.payroll.p3.**.app.**` references to
**depth 2**, skipping framework imports (`org.vertx.*`, `java.*`, `org.apache.*`). This is
name-agnostic — it finds services and components, not just things called `*Validator`. Bound it to
classes reachable from fields already enumerated; do NOT read the whole package.

Capture what you find **on the field's own action**: `Enter <field>` should carry the concrete rule
(format, length, range, message code), not just the label.

## Screen templates — read the HTML

`src/main/resources/template/**/*.html` is the actual markup for a screen. `MSCR`/`MFID`/`MCAP`
give codes and labels; the template shows **which fields render, in what widget, and whether they
are editable**. A pass that never opens the templates is guessing at editability. Read the templates
for the screens in scope.

### Caption codes are scoped to a SCREEN (`MCAPAK4`), not to the application ⛔

`MCAP` records are keyed `MCAP(<appId>_<screenId>)`, and the codes inside restart per screen. **The
same `$CAP…$` code means different text on different screens of the same app.**

Worked example (`pippen-navigate`, CEPAY0557): `$CAP0000001$` is *"1. First items to enter"* on
screen `S8VY`, but *"The specified application has a separately saved application"* on screen
`S8VZ`. `holdingUser.html` uses `$CAP0000001$` and belongs to `S8VZ` — resolving it against the app's
main screen yields a confident, completely wrong label.

So: resolve every template's codes against **its own owning screen**. Establish the
template→screen mapping first (via the `ShowScreen` step that renders it), then look the codes up in
that screen's `MCAP`. Never build one flat app-wide code→text dictionary.

### Captions are also injected from Java — templates alone are not the full set

Some captions never appear in markup; the handler puts them into the template engine at runtime,
typically `ctx.getCaptions().get("CAP…")` / `hte.put(...)`. These render as real on-screen text and
must be captured.

Worked example (CEPAY0557): `CAP0000034` *"Enter information regarding family members"* — a visible
guide-card title — is injected at `NavigaterCustomFormalForm:707`, and `CAP0000048` is injected as an
error string. Neither appears in any `.html`. On that screen a template-only sweep resolves 45 of 54
declared codes and silently drops both.

So: after sweeping `$CAP…$` in templates, **grep the app's Java for `CAP\d{7}`** and fold in what you
find. A code declared in `MCAP` but absent from both is a candidate dead caption — say so, do not
invent a purpose for it.

### UI assembled from a remote call is a BOUNDARY — declare it, do not claim it

A template placeholder may be filled with markup fetched over the EventBus rather than rendered
locally. The fields inside that markup are **not reachable** from this repo, and field coverage must
not be presented as covering them.

Worked example: `navigater/main.html` ends with `$$kitHtml$$` and `$$approvalHtml$$`;
`NavigaterCustomFormalForm` fills them from `pippen/kit/formal` and `pippen/approver/formal`
(`body.getString("data")`), gated on `LNAVP16` / `LNAVP08`. The same two calls are made by
`CustomFormal_FormBase`, so **every** Pippen form embeds them. Neither service is implemented in the
repo set.

So: record the call in `apis[]` on the action that triggers it (this part already works), and state
in the action description that the region's fields are supplied by that service and are outside this
repo. Do **not** enumerate or estimate them.

## Shared `submodules/` — analyse ONCE, never per app

`src/main/java/**/submodules/**` is shared platform code **physically copied into every repo**
(same file, identical bytes, in 60+ repos). Re-reading it per application is pure waste.

But it is not empty of behaviour — e.g. `CustomFormal_BTN_Verify_base` hides the approve/reject
button pair when the session role is `040` (Overall HR) or `060` (Payer HR), which is real
persona-conditional UI behaviour and the ONLY role branch in the whole application layer.

So: the orchestrating skill analyses the shared framework **once** and passes the findings to every
per-app agent as context. The per-app agent does NOT re-read `submodules/`; it applies the brief it
is given.

## The two linked subtrees (the metadata-app advantage)

A single `MAPL` yields BOTH halves of the functional graph, joined by the **app id**:

- **Human subtree** — persona = resolved human role (see Persona rules). Built from the
  `ShowScreen` steps. Actions = what the user provides/reviews/confirms (platform-agnostic).
- **System subtree** — persona = `System` (or `External System` for inbound integrations /
  SOAP-Axis / partner callbacks). Built from the `DoFilter`/`WriteData` steps. Actions = internal
  processing, each with a required description + `apis[]`.

**Link rule:** both subtrees use the **same Outcome name** (derived from `MAPLD01` /
business capability). The upsert merges by name, so the human "what" and the System
"how" attach to one Outcome. Use the agent's own persona-scoped dedup read-back (live graph) to reuse existing
Outcomes/Scenarios — never create a second Outcome that means the same thing.

---

## apis[] typing (metadata)

`apis[].type ∈ {REST, GraphQL, gRPC, WebSocket, Event}`. For this metadata model:

- **`Event`** — internal Vert.x EventBus calls, `DoFilter` (Data-API filter), custom-filter
  EventBus addresses, `WriteData` handlers. `method` = verb (`DoFilter`/`WriteData`/address),
  `url` = filter id / handler name, `request`/`response` = field shapes **serialised as STRINGS**.
- **`REST`** — the explicit browser `$.ajax` calls in custom-HTML modules
  (`src/main/resources/web/*.js`) **and the ones embedded in `CCTCD05`**, e.g.
  `POST /apy-common-screen/Script`. `method` = HTTP verb, `url` = the endpoint path.

> ⚠️ **Schema reality (hard gate):** in `upsert.schema.json` every `apis[]` entry requires `type`,
> `method`, `url`, `request`, `response` and **all five are `string`**. Passing an object for
> `request`/`response` fails `validate.py schema` with exit 2. Write them as compact JSON *text*,
> e.g. `"request": "{\"ServiceNo\":\"string\",\"UnitNo\":\"string\"}"`.
>
> ⚠️ **A `step` accepts only `step`, `citations`, `actions` — there is NO `description` on a step**
> (the schema sets `additionalProperties: false`). Step-level context belongs in the first action's
> `description`. Only `scenario` and `action` carry descriptions, and both are required and
> non-empty.

Engine-rendered (Flavor A) screens make NO REST call from the page — leave human-side
`apis[]` empty; the call surfaces on the System side as `Event`.

---

## Field capture + action atomicity (financial-app hard requirement)

Every field is declared, so capture is provable (`field-coverage` == 1.0 is the hard gate).
Coverage alone, though, can be satisfied by clubbing every field into one description — which
defeats granularity. So **prefer atomic actions: one user-editable field = one action.**

**Atomicity is a PREFERENCE, not a universal hard rule:**
- It does **NOT** apply to **System / External System** personas — a `DoFilter`/`WriteData`
  processing action is one atomic operation, and its field list is the request payload of that
  single call. Leave System actions as one-per-filter/write.
- For **human** personas it is the default/expected shape, but **not mandatory in every case**
  — some screens are naturally one action (a single field, or a tightly-coupled set). Use
  judgement; the `atomicity` check is advisory (warnings), not a blocking gate.

Classify every declared field by its screen widget (from the `MSCR` layout + `MFID` type):

- **Editable** — text entry, numeric, date, dropdown / pulldown, radio, checkbox, file upload
  (the input + selection widgets; in these metadata widget codes these are the `E`-type and picker widgets).
  These are the fields a user actually fills or chooses.
- **Read-only** — headers (`H`), labels (`L`), formatted / result holders (`R`), grid / list
  display columns (`I` / `P`), and navigation buttons (`B`).

Rules:

1. **Enumerate** all field codes+labels from **every** declaring record the app touches:
   - every `MFID` referenced by the app's screens — **iterating the whole `values[]` array** (one
     record per field; see "Every record file is an ARRAY"), each label resolved by row pairing (see
     "Field labels"),
   - every `MFLT` output-column map (`MFLTP04`) — entries are `[<alias>, <source expression>,
     <flag>]` triples with **no human label**: use the alias as the code and the expression as its
     detail,
   - every **`MWRT` column map (`MWRTP`)** — the declared shape of each `WriteData` target. Do NOT
     rely on reading the Java handler alone: the handler shows logic, `MWRT` shows the declared
     columns, and only the latter is provably complete,
   - every `CRUD` column list,
   - every field rendered or posted by a **`CCTC`** record's embedded JS (`CCTCD05`),
   - for a batch app, every **`MAAPQ`** input parameter,
   - **and every `MCAP` caption record (`MCAPP01`) for screens that resolve no `MFID`**.

   Record them in `audit.declaredFields[]` as
   `{source, code, label, editable:<true|false>, widget:"<E|L|H|R|I|P|B|…>"}`. `MFLT`, `MWRT`,
   `CRUD` and `MAAPQ` entries are `editable:false` (data, not user input). `MCAP` entries carry a
   label but no widget code — infer `editable` from the surrounding HTML input element and set
   `widget:"MCAP"`. Where a screen has an `MCAP` caption, prefer it for the **human action label**
   (it is the wording the user actually sees, and `MCAPP01_en` gives you the English directly).

   **If the app has screens but you end up with ZERO declared fields, that is a finding, not a
   pass.** Say so explicitly in `audit.warnings[]` — `field-coverage` will report 0/0 and succeed
   soft, which looks identical to real coverage. Check for `MCAP` and for custom HTML before
   accepting an empty enumeration.

   **Cite the caption code in the action description.** When an action covers a field or control
   whose label came from `MCAP`/`MFID`, name the code — `(caption CAP0000025)`, `(field: lastName;
   captions CAP0000018, CAP0000031)`. An action that describes a field only in translated English is
   *functionally* correct but not traceable: an auditor re-deriving the declared set from source
   cannot match it, and the field looks uncovered. Measured on a real app, this alone was the
   difference between an apparent 46% and an actual ~94% coverage — the content was there, the
   references were not.
2. **One atomic action per editable field.** Each editable input / selection field becomes its
   OWN action — `Enter <field>` for text/number/date, `Select <field>` for dropdown / radio /
   checkbox. The action references exactly that one field. Do NOT list multiple editable fields
   in one action's description.
3. **Read-only fields do NOT each need an action.** List display / grid columns, labels and
   headers inside the relevant `Review …` action's description so they are covered. Navigation
   buttons are not actions — except a mutually-exclusive pair (back/continue, submit/cancel),
   which is ONE branch decision: a single `Indicate whether to …` action. Never split a button
   pair into two actions.
4. **The backend call is its own action.** A field-entry action makes NO API call — typing a
   field hits no endpoint. The validate / submit / persist call (`DoFilter` / `WriteData` /
   `$.ajax`) belongs on a dedicated `Validate …` / `Submit …` / `Persist …` action that OWNS
   the `apis[]`, ordered AFTER the entry actions. Input / selection actions therefore have
   empty `apis[]`. (System-half `DoFilter`/`WriteData` processing actions are already atomic —
   one filter/write = one action; their field list is the request payload of that one call.)
5. **Scope the audit to its own half — the gates are per payload file.** `field-coverage` and
   `citation-completeness` run against the `audit` sitting in the SAME file, so a single shared audit
   makes both halves fail: the System half would have to recite screen field labels and cite
   `MSCR`/`MFID` files, and the human half would have to recite every filter output column. This is
   a HARD requirement, not a preference — split them:
   - **human half** → `declaredFields[]` = the `MFID` / screen-declared (and `MCAP`) fields;
     `filesRead[]` = `MAPL`, `MSCR`, `MFID`, `MCAP`, `MMSG`, `CCTC`, `.js`, the templates
   - **System half** → `declaredFields[]` = `MFLT` output columns, `MWRT` columns, `CRUD` columns,
     `MAAPQ` parameters; `filesRead[]` = `MAPL`, `MFLT`, `MWRT`, `CRUD`, `.java`

   A file read for both halves (the `MAPL`) is cited in both. Keep the union in
   `audit.declaredFieldsAll[]` on either half if you want the full inventory recorded.
6. **`field-coverage` matches literally.** It normalises whitespace/case and looks for each field's
   code **or** label as a substring of the action name + description. A range
   (`"<CODE>001 through <CODE>007"`) does NOT cover the codes in between — enumerate every code
   explicitly, comma-separated, in the action that owns them.
7. **Assert** in Phase 6: `field-coverage` == 1.0 — this is the HARD gate (financial
   completeness). `atomicity` is an ADVISORY check (human half only; skipped for System) that
   surfaces clubbed input actions, input actions carrying `apis[]`, and editable fields with no
   dedicated action — review its warnings and split where it makes sense, but it does NOT block
   the run.

Also capture, where present in `MFLT`: filter conditions (`==`, `~`, `>=`), status codes
(e.g. `C05=101`), date windows (`C06 >= $hireDate`), join tables, and sort order — these go in
the System action description (thresholds/field names are required there).

---

## Persona rules (metadata-app-specific)

Follow the single source of truth — `../../shared/functional/core.md` plus
`../../shared/functional/human-overlay.md` (human half) and
`../../shared/functional/system-overlay.md` (System / External half) — with these metadata resolutions:

- **Human persona — a caller-supplied persona map wins outright.** If the caller passes a
  `PERSONA_MAP` / `PERSONA_MAP_ENTRY` (an app id → human persona mapping **confirmed by the
  customer**), that is **authoritative**: use the name verbatim, do not re-derive it, and record
  `confidence: "mapped"` with `personaHumanSource: "persona map"`. Only apps the map does not mention
  fall through to the ladder below.
- **Human persona — `MAPLD03` is NOT a reliable role source.** It holds the entry/control handler
  name (`StartControl`, `SS01`, `DF01`, `WD01`), and the same value legitimately appears under apps
  owned by different business roles. A code→name lookup on it is therefore not possible in the
  general case, and pretending otherwise is what produced silently-unverified personas.

  Resolve in this order, and **record which source you used**:
  1. A genuine role field, if the tree has one (a role master / `LNAV`-style mapping / an explicit
     role code that is *not* `MAPLD03`) → `confidence: "mapped"`.
  2. Otherwise **infer** from repo name, `MAPLD01` title and screen content (e.g. a `store-*` module
     → "Store Manager"). This is a reasonable heuristic and you SHOULD do it — but it is a guess:
     set **`confidence: "inferred"`**, and record the evidence in `personaHumanEvidence`.
  3. Nothing usable at all → emit the raw value with `confidence: "raw"`.

  **`mapped` means "read from an authoritative role source" — nothing else.** Do NOT stamp an
  inference as `mapped`. The parent's confirmation gate keys off anything that is not `mapped`; if
  inferences are mislabelled the gate has nothing to show and 100% of personas ship unreviewed.
  Never invent a role that no evidence supports.

  ⚠️ **If the tree DOES carry a role-code field, verify it is the audience axis before trusting it
  — a role code is an engine access key, and often not the audience.** The twin test: if one role
  code appears on apps whose names carry *different* audience markers (a plain screen and its
  `（for HR)` / `-for-center` / `-for-process` / `-for-employee` twin), then the code does not
  identify the user, and the audience must come from the app/repo naming axis or from the customer.
  Report that to the parent and ask for the persona *set* and the routing rule, rather than mapping
  the code 1:1. Codes that are plainly screen mechanics (`*Header`, `Select*`, `Branching*`,
  `*Confirmation`) are never personas.

- **One app can serve several human personas.** If the app resolves `$role`
  (`DetermineRoleByWebAppEngine` / `DetermineRole*`) and branches on it, emit **one human half per
  persona**, all sharing the single Outcome name — not one blended persona.

- **Audience variants share one Outcome.** `X` and `X_（for HR)` (or `-for-center`, `-for-process`,
  `-for-employee` twins) are the SAME capability for different audiences: ONE Outcome name, one
  human-persona subtree each. Never mint a second Outcome for the twin.
- **System persona** — `DoFilter`/`WriteData`-only apps, `*-starter` async modules, `pippen-*`
  batch workers, every `MAAP`-only batch app, internal EventBus handlers.
- **External System persona** — any flow that crosses the organisation's boundary, in **either**
  direction:
  - *inbound* — SOAP/Axis (`lib/axis.jar`), partner callbacks, file-ingest (`fileg-*`);
  - *outbound* — a module that calls a **third-party / vendor API**. Signals: an HTTP client posting
    to a configured non-internal host, an `apiKey`/token passed to it, the vendor's or service's own
    name in a class, constant or response type, or a `REST`-typed call whose `url` is not one of this
    platform's own paths. A module like this is **not** plain `System` — the third party is a
    participant in the flow and must be visible in the graph.

  When the module both serves internal callers and calls out, emit the internal processing under
  `System` and the boundary-crossing call under `External System`, sharing the Outcome name.
- **Config-driven endpoints.** Batch and integration modules usually build their URL at runtime (a
  prefix in `batch_config.json` plus a path supplied by configuration), so there is no literal URL to
  cite. Write `apis[].url` as `<VendorOrService>/<path>` with the vendor named, put the configuration
  source in the action description, and **never invent a hostname**.
- Forbidden persona names (engine/tech): never `Engine`, `Verticle`, `Filter`, `Handler`,
  `Module`, `API`, `WebAppEngine`, etc.

---

## Module classification (for discovery)

| Signal | Class | Default persona side |
|---|---|---|
| has `MAPL` + `ShowScreen` steps + `MSCR`/`MFID` | web app (Flavor A) | Human + System |
| has `MAPL` + `src/main/resources/web/*.html` + `*.js` `$.ajax` | web app (Flavor B) | Human + System (REST apis) |
| has `MAPL` + `GoApplication` only into other in-tree apps, and is itself a `GoApplication` target | **sub-app** (continuation, not an entry point) | inherits the caller's Outcome |
| name `*-starter`, has `batch_config.json` / `MAAP` / `MASC` | async/batch trigger | System |
| `pippen-*` | batch worker | System |
| has `MAAP` but **no `MAPL`** | batch app, **no declared step flow** → steps from Java | System only (`personaHuman: null`) |
| `lib/axis.jar`, SOAP client; or an outbound third-party/vendor call | integration | External System |
| **no `MAPL` and no `MAAP`**, only `.java` (e.g. `*-library-*`, `*-interface`) | **pure library / shared code — no entry point** | SKIP → `skipped[]`, reason `"library, no entry point"` |
| **no `MAPL`/`MAAP`** but Java has a Vert.x `Router` with `router.get/post(...)` | **real REST service — WRONG SKILL** | SKIP → `skipped[]`, reason `"REST service → use /breeze:generate-functional-from-backend"`, and name it in the summary |
| no `json/` folder and no `.java` at all (empty or `.git`-only clone, any naming) | EMPTY placeholder (`epy-*`) | SKIP → `skipped[]`, reason `"empty module"` |

**Every skip goes in `skipped[]` with its reason and appears in the discovery summary line — a
silent skip is a coverage hole.** Classify **every** directory under the root, not only those that
hold a `MAPL`.
