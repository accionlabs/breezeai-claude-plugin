# Per-call inputs template — metadata flow-structuring agent, REBUILD on a diff

The skill renders this file (substitutes `{{...}}`) and passes the result as the `prompt` argument
when invoking `subagent_type: "breeze:metadata-flow-structuring-agent"`, ONCE per application on the
REBUILD queue.

This is the **same agent, same contract** as `generate-functional-from-metadata` uses — its
methodology lives in `agents/metadata-flow-structuring-agent.md` and nothing here overrides it. The
agent re-reads the app's `MAPL` and every referenced record, enumerates 100% of declared fields,
rebuilds both halves and POSTs both upserts; the v2 upsert merges by name, so the app is refreshed in
place rather than duplicated.

Two inputs are added for the diff context — `CHANGED_RECORDS` and `REBUILD_REASON`. They are
**orientation only**: the agent still enumerates every field, not just the changed ones, because the
coverage gate is computed over the whole app.

`PERSONA_HUMAN` / `PERSONA_SYSTEM` come from the baseline run's `applications.json` (already
confirmed) — or, for a brand-new app, from this run's one-app persona confirmation. Either way the
agent uses them verbatim and never re-infers.

---

APP_ID:                {{app_id}}
REPO_NAME:             {{repo_name}}
REPO_PATH:             {{repo_path}}
FLAVOR:                {{flavor}}
PERSONA_HUMAN:         {{persona_human}}
PERSONA_SYSTEM:        {{persona_system}}
MODULE_TYPE:           {{module_type}}
MAPL_PATH:             {{mapl_path}}
STEPS:                 {{steps_json}}
AJAX_ENDPOINTS:        {{ajax_endpoints_json}}
UNDECLARED_ENTRY_POINTS: {{undeclared_entry_points_json}}
SHARED_FRAMEWORK_BRIEF:
{{shared_framework_brief}}
CHANGED_RECORDS:       {{changed_records_json}}   # what moved since the baseline commit — orientation only
REBUILD_REASON:        {{rebuild_reason}}         # e.g. "MSCR S8KE: 2 field codes added" / "escalated from patch"
PROJECT_UUID:          {{project_uuid}}
PROJECT_NAME:          {{project_name}}
PLATFORM:              {{platform}}
LLM_PLATFORM:          {{llm_platform}}
API_BASE:              {{api_base}}
API_KEY_FILE:          {{api_key_file}}   # path to JSON holding `apiKey` — read it at POST time; never inline the literal
HUMAN_UPSERT_PATH:     {{human_upsert_path}}
SYSTEM_UPSERT_PATH:    {{system_upsert_path}}
OUTPUT_PATH_HUMAN:     {{output_path_human}}
OUTPUT_PATH_SYSTEM:    {{output_path_system}}
VALIDATORS_PATH:       {{validators_path}}
SHARED_FUNCTIONAL_PATH: {{shared_functional_path}}
RULES_PATH:            {{rules_path}}

# (no EXISTING_NEIGHBORHOOD — the agent builds its own persona-scoped dedup read-back from the live graph)

Begin Phase 1. Read the recipe + targets, enumerate 100% of declared fields (Phase 2) — the full set,
not only CHANGED_RECORDS — build the two linked subtrees (Phase 3), self-validate both incl.
field-coverage==1.0 (Phase 6), write to the two OUTPUT_PATHs (Phase 7), POST both upserts with the
`api-key:` header (Phase 8), and return ONLY the `OK · …` / `FAIL_…` summary line per the agent's
Return spec.

Reuse the existing Outcome name verbatim where the live graph already holds this app's capability —
the shared Outcome name is what joins the two halves, so a rebuild must not mint a second spelling.
