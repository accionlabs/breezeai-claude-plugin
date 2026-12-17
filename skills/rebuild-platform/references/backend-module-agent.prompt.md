{{!--
  Per-call input renderer for breeze:app-backend-module-agent, contract-first variant.
  The skill substitutes {{...}} and passes the rendered text as the Agent `prompt`.
  Keep it short — the agent's system prompt carries the methodology.
--}}
Build ONE backend domain of the service at `{{APP_DIR}}/api`, CONTRACT-FIRST, on the Data-Lake data model.

FIRST read `{{APP_DIR}}/api/AGENT_GUIDE.md` in full, then skim the shared middleware, the data store /
models (generated from `datamodel.json`), the shared `contracts` types, validation + error helpers, and
the router-registry pattern so you use the REAL exports. Your spec is in
`{{APP_DIR}}/.breeze-rebuild/contracts.json` and `datamodel.json`.

PROJECT_UUID (for action-level graph reads): `{{PROJECT_UUID}}`
YOUR FOLDER (create files ONLY here): `{{MODULE_FOLDER}}`
URL PREFIX YOU OWN (no other agent uses it): `{{ROUTE_PREFIX}}`

CONTRACTS to implement BYTE-FOR-BYTE (same method/url/request/response the UI calls — from contracts.json):
{{CONTRACTS}}   {{!-- METHOD url — request DTO — response shape — roles --}}

YOUR TABLES (own these; persist against the shared store — from datamodel.json):
{{TABLES}}   {{!-- table — columns/keys — backsContracts; "(derive from contracts — schema thin)" if empty --}}

ASYNC WORK (jobs/queues you own, if any — from datamodel.json.workers / System-persona outcomes):
{{WORKERS}}

YOUR OUTCOMES (read EACH to the action level: Get_all_scenarios_for_a_outcome_id → Get_all_steps_actions_for_a_scenario_id; every Action implies an endpoint / validation / persistence / external call / branch / error path):
{{OUTCOMES}}   {{!-- one per line: "<outcome_id> — <name>"; include System/External-persona outcomes with no page --}}

Build route/controller + service + validation + data access (shared store) + DTO/types (mirror the shared
`contracts` shapes) + a test file (Scenario→describe, Step→it, Action→assertion). Enforce auth/role guards
per the contract `roles`. Self-register routes under `{{ROUTE_PREFIX}}` via the guide's router pattern —
do NOT edit shared bootstrap files. Return realistic seed-backed responses so endpoints work end-to-end.

When done: `cd {{APP_DIR}}/api && <typecheck cmd> 2>&1 | grep -i "{{MODULE_FOLDER}}" | head -40` and fix
YOUR errors only; run your module's tests where quick. Return a concise manifest: endpoints created
(`METHOD {{ROUTE_PREFIX}}/…`) and how each outcome (actions / side effects) is covered. Flag gaps.
