# Per-call inputs template

The skill renders this file (substitutes the `{{...}}` placeholders) and
passes the result as the `prompt` argument when invoking
`subagent_type: "breeze:backend-flow-structuring-agent"`.

The agent's full methodology — phases, rules, schema, self-check, self-validate,
write-to-disk, upsert — lives in `agents/backend-flow-structuring-agent.md`
(installed when the plugin is installed). This template only carries the
per-call variable inputs.

`PERSONA` is computed mechanically by the parent from the EP type
(REST / GraphQL / internal route / queue consumer / scheduled job / Lambda → `System`;
webhook / partner callback / 3rd-party event stream / inbound webhook Lambda → `External System`).
The agent uses it verbatim and never derives a human role.

---

PERSONA:               {{persona}}
ENTRY_POINT:
  kind:                {{kind}}
  httpMethod:          {{http_method}}
  url:                 {{url}}
  operation:           {{operation}}
  graphqlKind:         {{graphql_kind}}
  transport:           {{transport}}
  queueName:           {{queue_name}}
  title:               {{title}}
  subType:             {{sub_type}}
SEED_FILE:             {{seed_file_absolute_path}}
SEED_LINE:             {{seed_line}}
REPO:
  name:                {{repo_name}}
  root:                {{repo_root_absolute_path}}
PROJECT_UUID:          {{project_uuid}}
PROJECT_NAME:          {{project_name}}
PLATFORM:              {{platform}}
LLM_PLATFORM:          {{llm_platform}}
OUTPUT_PATH:           {{output_path}}
API_BASE:              {{api_base}}
API_KEY:               {{api_key}}
SYNC_SCRIPT:           {{sync_script}}
CODE_ONTOLOGY_ID:      {{code_ontology_id}}
INDEXED_REPO_NAME:     {{indexed_repo_name}}
SHARED_FUNCTIONAL_PATH: {{shared_functional_path}}
VALIDATORS_PATH:       {{validators_path}}

# (no EXISTING_NEIGHBORHOOD — the agent builds its own persona-scoped dedup read-back from the live graph)

Begin Phase 1. Discover, enumerate, run the branch & error-path audit, self-validate (Phase 6), write to OUTPUT_PATH (Phase 7), POST the upsert with the `api-key:` header (Phase 8), and return ONLY the `OK · …` / `FAIL_…` summary line per the agent's Phase 8 Step 4 spec.
