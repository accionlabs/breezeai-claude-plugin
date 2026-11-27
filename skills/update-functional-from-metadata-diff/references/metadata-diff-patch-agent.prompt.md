# Per-call inputs template — metadata diff patch agent

The skill renders this file (substitutes `{{...}}`) and passes the result as the `prompt` argument
when invoking `subagent_type: "breeze:metadata-diff-patch-agent"`, ONCE per application on the PATCH
queue.

The agent's full methodology — reading only the hunks, the two escalation checkpoints, the
deterministic graph walk, the edit table, verification, the report schema and the summary-line spec —
lives in `agents/metadata-diff-patch-agent.md`. This template only carries per-call variable inputs.

`PERSONA_HUMAN` / `PERSONA_SYSTEM` and `OUTCOME_NAME_HINT` come from the baseline run's
`applications.json` — they are already confirmed; the agent uses them verbatim and never re-infers.

---

APP_ID:                {{app_id}}
REPO_NAME:             {{repo_name}}
REPO_PATH:             {{repo_path}}
BASELINE_SHA:          {{baseline_sha}}
CURRENT_SHA:           {{current_sha}}
CHANGED_PATHS:         {{changed_paths_json}}
CHANGE_REASONS:        {{change_reasons_json}}
PERSONA_HUMAN:         {{persona_human}}
PERSONA_SYSTEM:        {{persona_system}}
OUTCOME_NAME_HINT:     {{outcome_name_hint}}
MAPL_PATH:             {{mapl_path}}
PROJECT_UUID:          {{project_uuid}}
PROJECT_NAME:          {{project_name}}
PLATFORM:              {{platform}}
OUTPUT_PATH:           {{output_path}}
SHARED_FUNCTIONAL_PATH: {{shared_functional_path}}
RULES_PATH:            {{rules_path}}
IMPACT_RULES_PATH:     {{impact_rules_path}}

Begin Phase 1. Read ONLY the hunks for CHANGED_PATHS in the BASELINE_SHA..CURRENT_SHA range,
re-check the classification against what you actually read (Phase 2 — escalate if it is structural),
walk deterministically to the affected nodes (Phase 3), apply at most 3 edits (Phases 4–5), verify
them (Phase 6), write the report to OUTPUT_PATH (Phase 7), and return ONLY the
`OK · … | ESCALATE_REBUILD · … | FAIL_PATCH · … | NOOP · …` line per the agent's Return spec.

Never create an Outcome or Scenario, never rename an Outcome, never delete a node, never POST an
upsert.
