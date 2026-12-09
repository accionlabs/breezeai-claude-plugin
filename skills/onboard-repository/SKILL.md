---
name: onboard-repository
description: >
  Get one repository, a list of repositories, a whole GitHub organisation /
  GitLab group, or a monorepo into the Breeze code graph for the current
  project. Default mode is GIT LINK: the repo is connected to Breeze
  (GitHub, GitLab, Bitbucket, Azure DevOps) and parsed server-side, with
  ignore patterns stored on the repo and applied on every sync — nothing is
  generated on disk. LOCAL mode runs the `breezeai-cog` parser via `uvx`
  (with template capture when needed) and uploads automatically or hands
  over an ndjson for manual upload. Every run proposes ignore patterns
  (vendored libraries, generated code, build output, …), polls the server
  ingest status until each repo is indexed or errored, retries failures,
  audits the result, and keeps a resumable state file + log under
  `.breeze/onboarding/` so a stopped run picks up where it left off. Scales
  to hundreds of repos (discover → triage → batch confirm → throttled
  connect). Use when: "onboard repo", "onboard repos", "connect github org",
  "add gitlab group", "upload repository", "index repo into breeze", "add repo
  to project", "ingest codebase", "register code graph", "clean up
  .repoignore", or whenever a Breeze skill reports the project has no code
  ontology yet.
argument-hint: "[repo path | repo URL | org/group URL | list file] [--local] [--autonomous] [--project <uuid>]"
---

## What this skill does

Gets source code into the Breeze **code graph** — files, classes, functions, routes,
call chains and method-level statements — which every downstream skill reads
(`generate-functional-from-*`, `generate-architecture`, `generate-design-from-ui`,
`search`, `impact-analysis`, `generate-code`).

It handles **one repo or hundreds** in the same flow:

```
Step 1  mode: git link (default) or local
Step 2  scope: one repo · list · org/group · monorepo  → state file
Step 3  triage (batches): pick what is in scope
Step 4  ignore patterns: propose per repo from its file list → confirm (one approval per batch)
Step 5  ingest: git link → connect + server sync · local → COG run + upload
Step 6  status: poll until every repo is indexed / errored; retry errored + stalled
        (later: re-sync new commits, remove or re-add a repo — see "Re-sync, remove or re-add")
Step 7  audit: counts, templates, unsupported languages, empty repos
Step 8  report + next steps
```

Everything is recorded in `.breeze/onboarding/` (in the current working directory,
which should be the workspace — not inside one of the repos):

| File | What it holds |
|---|---|
| `repos.json` | One entry per repo: url, branch, provider, `selected`, `status`, `codeOntologyId`, counts, last error, attempts |
| `log.jsonl` | Append-only event log: discover, connect, status changes, retries, failures |
| `ignore/<repo>.repoignore`, `ignore/_default.repoignore` | Confirmed patterns per repo / shared |
| `trees/<repo>.txt` | Remote file list used to propose patterns |

**Resume rule:** at the start of every run, if `.breeze/onboarding/repos.json` exists, show its summary
(counts by status, last 5 log events) and continue from it. Never re-connect a repo that already has a
`codeOntologyId` — re-sync it instead (Step 6).

The helper script `scripts/git_onboard.py` (stdlib Python) does all remote calls in git-link mode so the
logic is deterministic and resumable. Run it as
`python3 <skill dir>/scripts/git_onboard.py <cmd> --project <uuid>`.

## Project

This skill is project-bound — it needs a `projectUuid`. Resolve it per `CLAUDE.md` at the plugin root: a `--project <name|uuid>` flag, a bare UUID, or a natural-language project hint in the prompt → otherwise the `projectUuid` in `.breeze.json`. A per-invocation override applies to that invocation only and must NOT mutate `.breeze.json`. If no project resolves, list accessible projects via `Call_List_Project_` and ask the user to pick (or run `/breeze:project setup`). Announce the active project on the first response line: `Project: <name> (<uuid>)`. Auth handling on Breeze MCP 401s is also covered in `CLAUDE.md` (point the user at `/breeze:project auth`).

URLs (`apiBase`, `uiBaseUrl`) come from `breeze.config.json`, overridable per project in `.breeze.json`
(see `CLAUDE.md` → "Service URLs"). `<apiBase>` / `<uiBaseUrl>` below are placeholders.

### Secrets

- **Breeze API key** (git link and local automatic upload): check it at the start, before any repo is
  connected or parsed: `python3 <plugin root>/skills/shared/breeze_key.py check --verify` (env `BREEZE_API_KEY`,
  then `.breeze.json` here or in a parent folder, then `~/.breeze.json`; prints where it was found, never the key).
  For the local parser pass it as env `API_KEY` from that same source. If none is found or it is refused, ask the user to generate one at `<uiBaseUrl>/mcp/generate/key` and
  save it to `.breeze.json` (reply only "API key saved"). `.breeze.json` must be gitignored.
- **Git token** (private repos): a token file (`--token-file`), env `GITHUB_TOKEN` / `GITLAB_TOKEN` /
  `BITBUCKET_TOKEN` / `AZURE_DEVOPS_TOKEN`, or the logged-in `gh` / `glab` CLI. **Never ask the user to
  paste a token into chat.** How to collect one is under gate G3 below. Recommend a read-only,
  fine-grained token. Breeze stores it on each connected repo to run later syncs.

### Interactive (default) vs `--autonomous`

Interactive runs stop at three gates; autonomous runs decide them and log the decision to
`log.jsonl` (`{"event":"gate", "gate", "decision", "detail"}`):

| Gate | Interactive: show and ask | Autonomous |
|---|---|---|
| **G1 Repos** (Step 3) | Repos found, the ones suggested for skipping and why | Take the suggestions (N = 24 months) |
| **G2 Ignore patterns** (Step 4) | Per-batch table of kept / excluded / biggest exclusions | Accept the proposals |
| **G3 Git integration** (Step 1, confirmed before Step 5) | Mode, provider, branch per repo, and that Breeze stores the token; then collect the token | Git link if every repo has a remote and a token is already available (or the repos are public); else local. Never prompts for a token; repos that need one are reported as `blocked: token` |

**Collecting a token at G3** — in order: (1) `gh auth status` / `glab auth status` already logged in;
(2) ask the user to run `! gh auth login` / `! glab auth login`; (3) ask the user to run
`! read -rs T && mkdir -p ~/.config/breeze && printf %s "$T" > ~/.config/breeze/<provider>_token && chmod 600 ~/.config/breeze/<provider>_token`
and pass `--token-file` to the script. Public repos need no token.
- Never print either secret, never write the git token to a file.

---

## Step 1 — Pick the mode

Ask once (skip if the prompt already says, e.g. a local path + "local"):

> How should Breeze get the code?
> **A. Git link (recommended)** — connect the repos from GitHub / GitLab / Bitbucket / Azure DevOps.
> Breeze parses them on the server, keeps the ignore patterns on each repo and can re-sync later.
> Nothing is generated on your machine.
> **B. Local** — run the parser here on a checked-out copy, then upload (automatic with an API key, or
> manual through the UI). Use this when the server can't reach the git host, there is no token, or the
> code isn't in git.

Record `mode` in `repos.json` (`"mode": "git" | "local"`).

**Templates.** UI repos with markup views (AngularJS/Angular `.html`, Razor `.cshtml`, Web Forms
`.aspx/.ascx`, Vue `.vue`) need them in the graph for the UI functional pass. Locally, pass
`--capture-templates`. On the server it is a deploy-time analyzer setting (`BREEZEAI_COG_CAPTURE_TEMPLATES`)
the API can't read; the dev deployment had it **on** (verified 2026-11-01: all 39 `.cshtml` views of a
git-linked repo were indexed). So don't warn up front — the Step 7 audit checks for template File nodes,
and only if they are missing re-onboard that repo locally with `--capture-templates`.

---

## Step 2 — Scope → state file

Accept any of these; several can be combined:

| Input | Git link | Local |
|---|---|---|
| One repo URL | `git_onboard.py add --url <url> [--branch B]` (no `--branch` = the repo's real default branch; a private repo needs its token first) | — |
| List of URLs (file or pasted) | `add` once per line (`url[,branch]`) | — |
| GitHub org / user | `git_onboard.py discover --provider github --org <org>` | — |
| GitLab group (incl. subgroups, self-hosted via `--host`) | `git_onboard.py discover --provider gitlab --org <group path>` | — |
| Bitbucket workspace / Azure DevOps project | `add` per repo (no discovery API in the script yet) | — |
| Local path(s) | — | one entry per path |
| Monorepo | one repo entry; note its apps for `/breeze:onboard-project` | one entry |

Local paths must exist and look like source (`.git`, or a manifest such as `package.json`, `pom.xml`,
`*.csproj`, `pyproject.toml`, `go.mod`). If the path is the Breeze plugin repo itself, warn — the user
almost certainly means another folder.

---

## Step 3 — Triage (any time there are more than ~10 repos)

Show a table from `repos.json`: name, language, size, last push, archived, fork, empty. Suggest
**excluding** archived repos, forks, empty repos, and repos with no push in the last N months (ask N;
default 24). Group the rest so the user can decide quickly (by language, or by name prefix such as
`payroll-*`, `hr-*`). Set `selected: true/false` for every repo and save.

For one to a few repos, skip the table and just confirm the list.

Unsupported languages produce no code nodes. The parser's own list is authoritative —
`uvx --python 3.12 --from "$WHEEL" breezeai-cog capabilities` (its `languages` field; the command is explained under Step 5 → Local).
As of Nov 2026 it parses 15 programming languages — TypeScript/JavaScript, Python, Java, C#, VB.NET, PHP, Ruby,
Go, Kotlin, Scala, Groovy, Apex, C, C++, CUDA — plus templates (HTML, JSP, Razor, Twig, Vue), schemas and IaC
(GraphQL, Prisma, XSD, WSDL, Terraform/HCL) and docs/config. Flag repos whose main language is not on the list
(Rust, Swift, Dart, Elixir, RPG, COBOL, …) as **unsupported** in the state file and tell the user now rather
than after the sync. When in doubt, run `capabilities` rather than trusting this paragraph.

---

## Step 4 — Ignore patterns

Follow [references/ignore-catalog.md](references/ignore-catalog.md):

1. Git link: `git_onboard.py tree` fetches each selected repo's file list (GitHub / GitLab) into
   `trees/`. Local: list the folder.
2. Propose patterns per repo — only for paths that exist, never repeating COG's built-in defaults.
   Patterns shared by every repo go to `ignore/_default.repoignore`.
3. Save the proposals to `ignore/`, then run `git_onboard.py preview`: it applies COG's built-in
   defaults plus your patterns to each file list with gitignore semantics and prints, per repo, files not
   parsed (unsupported type), excluded by built-ins, excluded by each of your patterns, kept, and any
   pattern that matched nothing. "Kept" counts parseable source only; the server's `fileCount` also
   includes config files, so it will be higher.
   Show **one table for the batch** from that output (gate **G2**). Let the user open any repo's detail.
   One confirmation per batch.
4. Local mode: write the confirmed patterns to `<repo>/.repoignore` (merged with an existing file).

Keep each repo's patterns under 10,000 characters (server limit); prefer `**/dir/` over long file lists.

---

## Step 5 — Ingest

### Git link

```bash
python3 <skill dir>/scripts/git_onboard.py run --project <uuid> --max-inflight 5 --interval 60
```

`run` loops until every selected repo is `indexed` or out of retries:

- connects repos (`POST <apiBase>/code-ontology/generate-from-git` with `projectUuid, name, repoUrl,
  gitBranch, gitProvider, gitToken?, ignorePatterns?`). The backend creates the code ontology and starts
  the first sync itself;
- keeps at most `--max-inflight` ingests running at once (start with 5; the analyzer and embedding queue
  are shared — raise it only if status keeps up);
- polls status and retries (Step 6).

Run it in the background for large batches and report progress from `log.jsonl`. If the session stops,
re-running the same command resumes: connected repos are never re-created.

Before connecting, the script checks the project's existing repositories: a repo with the **same URL and
branch** (for example one added earlier in the UI or with the `Manage_Repository` MCP tool) is **adopted**
(its id goes into the state, nothing is created). A different repo with the **same name** is reported as
`connect_failed` — give it another `displayName` in `repos.json`.

**One or two repos without the script:** the `Manage_Repository` MCP tool (`action="create"`) connects a
git repo with no Breeze API key and no shell — useful when the user has only the MCP tools. Pass a git
token only if the user offers one; prefer the script (token from `gh` / env, never seen by the model) for
private repos and for anything more than a handful.

### Local

Prerequisites: `uv` only (`curl -LsSf https://astral.sh/uv/install.sh | sh`). `uvx` downloads Python 3.12
itself; no git, GitHub access or compiler is needed.

The parser is installed from the compiled builds published on
[accionlabs/breezeai-cog-releases](https://github.com/accionlabs/breezeai-cog-releases) (the source repo is
private). `--index` points uv at the package index of all releases; `@latest` takes the newest release (and
makes `uvx` check for a newer one instead of reusing its cached copy), and uv picks the build for the user's OS
and CPU, so the command is the same everywhere: Linux x86_64 / arm64 (glibc 2.17+), macOS 11+ (Apple silicon
and Intel), Windows x64 and WSL. Use `--index`, not `--find-links`: with `--index`, uv takes `breezeai-cog`
only from that index, never a same-named package from PyPI. To pin a release, replace `@latest` with
`==<version>`. **Never use `git+https://github.com/accionlabs/breezeai-cog`**: it is private, so it fails or
opens a GitHub login.

**Get the wheel first, resumably** (default): `uvx` downloads the ~35 MB wheel itself and gives up on a slow link —
each read times out after ~30 s and every retry starts from byte 0 (Dec 2026: a throttled office network at ~20 KB/s
never finished). `scripts/cog_wheel.py` downloads the newest build for this OS/CPU with HTTP Range resume, checks the
sha256 the index publishes, keeps it in `~/.cache/breeze/cog/`, and prints `{"wheel": "<path>"}`; later runs reuse it
with no network (`--offline` forces that; an unreachable index falls back to the newest cached wheel). Run it in the
background — on a slow link it can take many minutes, and the progress survives a stall:

```bash
WHEEL=$(python3 <skill dir>/scripts/cog_wheel.py | python3 -c 'import json,sys;print(json.load(sys.stdin)["wheel"])')
```

Then per repo, from the file (`--from` the wheel replaces `--index … @latest`; same commands and flags):

```bash
uvx --python 3.12 --from "$WHEEL" breezeai-cog repo-to-json-tree \
  --repo <repo path> --out <output dir> [--capture-templates] \
  [--upload --uuid <projectUuid> --baseurl <apiBase>]      # automatic upload; key from env API_KEY
```

- Statements are captured by default (`--no-capture-statements` turns them off — don't).
- Add `--capture-templates` for UI repos with markup views (Step 1).
- Without `--upload` the parser writes `<repo>-project-analysis.ndjson.gz`; the user uploads it at
  `<uiBaseUrl>/code-ontology/<projectUuid>?page=1` (substitute real values).
- Pass the API key as env `API_KEY=…` for the command only; don't put it on the command line.
- After an automatic upload, the server still ingests asynchronously. Add the repo to the state file
  with `"status": "uploaded"` and `"displayName"` set to the name the parser used (the repo folder name);
  `git_onboard.py status` then matches it to its code ontology by name and tracks it like a git-linked
  repo (Step 6). Retries don't apply to local uploads — on `error`, re-run the parser.

Common local failures: `uvx: command not found` → install uv; the parser download times out or keeps restarting
→ use `cog_wheel.py` above (it resumes), or download the wheel for this OS from the release page in a browser and
put it in `~/.cache/breeze/cog/`; Python 3.12 itself downloading slowly → the same GitHub release host, so either
wait it out once or install Python 3.12 another way (`uv python install 3.12` retries, the OS package manager); "no compatible distribution" → an OS / CPU
without a build (e.g. Windows on ARM, 32-bit) — use WSL or a Linux machine; a GitHub login prompt → an old `git+https://…/breezeai-cog` command, use the one
above;
no ndjson produced → wrong `--out` or no supported files; `401` → bad API key; `404 Project not found` →
wrong project UUID. Surface errors verbatim.

---

## Step 6 — Status, stalls and retries

Status comes from `GET <apiBase>/code-ontology?filters[projectUuid][$eq]=<uuid>` (full rows — the
`selectFields` allowlist drops `gitBranch`, `commitId` and `progressAt`). `git_onboard.py status` wraps it
and updates `repos.json`; without the script, `Call_List_Repositories_` returns the same fields.

| `fileGraphStatus` | Meaning | State |
|---|---|---|
| `started`, `node_creation`, `relationship_creation`, `creating_embeddings`, `metadata_addition` | ingest running | `ingesting` |
| `active` | done | `indexed` |
| `error` | failed — read `failedStep` + `statusMessage` | `error` |

- **Errored** → retry: `GET /code-ontology/check-update/:id` for the latest commit, then
  `POST /code-ontology/sync/:id?projectUuid=<uuid> {incomingCommitId}`. Up to `--max-retries` (default 2),
  then leave it as `error` and report the reason. If `check-update` itself fails (the branch can't be read:
  missing or expired token, renamed branch), that counts as an attempt too — report it and point the user at
  the repo's **Edit Git Config** in the UI rather than retrying.
- **Suspected stall** → a repo `ingesting` with no stage change for 30 minutes is probed with the same
  `POST /sync/:id`. The backend answers **409** while the ingest's heartbeat is fresh (it is just big) and
  starts a new sync only if the old one has died. So the probe is safe; the log records `still_running` or
  `retried`.
- `connect_failed` (HTTP error on connect, e.g. bad token or URL) → fix the cause, set the repo back to
  `discovered`, re-run.

Report progress as counts (`indexed=…, ingesting=…, error=…`) rather than per-repo lines once there are
more than ~10 repos.

---

## Re-sync, remove or re-add a repo

After onboarding, the same state file handles maintenance:

| Need | Command | Without the script (MCP) |
|---|---|---|
| New commits on indexed repos | `git_onboard.py sync [--only key,...]` — `check-update`, then sync only where the branch moved | `Manage_Repository action="retry"` |
| Wrong branch, duplicate, or retries used up → start over | `git_onboard.py delete --only <key> --confirm <name> --force --readd [--branch B]`, then `connect` / `run` | `Manage_Repository action="delete"`, then `action="create"` |
| Remove a repo from the project | `git_onboard.py delete --only <key> --confirm <name> [--force]` | `Manage_Repository action="delete"` |

**Deleting is irreversible** (the repo's whole code graph goes, and anything built on it must be regenerated):

- Never delete to retry — `run` / `sync` / `retry` re-sync in place.
- Delete only when the user asked for that repo, one repo per command. Show the repo's name, status and file
  count first and get an explicit yes; `--confirm` / `confirmName` must be the exact name in Breeze.
- An **indexed or ingesting** repo needs `--force` (`allowIndexed=true`): use it only when the user
  explicitly asked to remove that indexed repo. Otherwise suggest they delete it in the UI on
  `<uiBaseUrl>/code-ontology/<projectUuid>`.
- In `--autonomous` mode never delete; report the repo instead.

---

## Step 7 — Audit

For every `indexed` repo (sample if there are many, but always list problems for all):

- **Counts:** files, classes, functions from the status row; flag zero classes/functions (unsupported
  language or everything ignored).
- **Expected vs. indexed files:** compare the tree / local file count minus excluded patterns with
  `fileCount`; explain large gaps.
- **Templates:** for UI repos, check `.html` / `.cshtml` / `.aspx` / `.vue` File nodes exist
  (`Get_Code_Nodes_By_Label` label `File`, filter on path). Missing → re-onboard that repo locally with
  `--capture-templates`.
- **Noise that got through:** large vendored files in the File list (library names, versions in names) →
  add patterns, `PUT <apiBase>/code-ontology/:id {"ignorePatterns": …}`, then re-sync (Step 6).

For a deep single-repo audit (ghost files after re-index, LOC deltas against an ndjson), run
`/breeze:code-ontology-audit-check <repo>`.

Record audit results per repo in `repos.json` (`audit: {ok, notes[]}`).

---

## Step 8 — Report and next steps

Summarise: repos indexed / errored / unsupported / skipped, files and LOC, any template or noise issues,
and where the state and log live. Then:

- One or two repos → the next skill per repo type (`generate-functional-from-ui` for a UI,
  `generate-functional-from-backend` for a service, …).
- Several repos, a monorepo, or a whole estate → `/breeze:onboard-project`, which classifies units,
  detects personas once, and runs the functional, design and architecture skills in order with its own
  resumable plan.

## What this skill does NOT do

- Functional, design or architecture graphs (see `/breeze:onboard-project`).
- Documents (use `/breeze:analyze-functional` or `/breeze:visual-to-text`).
- Store git tokens anywhere except the Breeze repo record the user asked to create.
