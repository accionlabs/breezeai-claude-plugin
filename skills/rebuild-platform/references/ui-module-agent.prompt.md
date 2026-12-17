{{!--
  Per-call input renderer for breeze:app-ui-module-agent, page-first variant.
  The skill substitutes {{...}} and passes the rendered text as the Agent `prompt`.
  Keep it short — the agent's system prompt carries the methodology.
--}}
Build ONE frontend domain of the app at `{{APP_DIR}}/web`, PAGE-FIRST, mock-first.

FIRST read `{{APP_DIR}}/web/AGENT_GUIDE.md` in full, then skim the shared design-system barrel, icon set,
the `AppRoute` route type, the gating module, and `{{APP_DIR}}/web/src/api/{client,contracts}` so you use
the REAL exported signatures. Your full spec is in `{{APP_DIR}}/.breeze-rebuild/pagespec.json` and
`contracts.json` — read the entries for your pages.

YOUR SPEC (read all of it; every action becomes UI behaviour): `{{APP_DIR}}/.breeze-rebuild/modules/{{DOMAIN}}.md`
PROJECT_UUID (only if that file is missing and Breeze tools are connected): `{{PROJECT_UUID}}`
YOUR FOLDER (create files ONLY here): `{{MODULE_FOLDER}}`
YOUR ROUTES FILE: `{{MODULE_FOLDER}}/routes.tsx` exporting `export const routes: AppRoute[]`.

YOUR PAGES (build each as one route — from pagespec.json; a popup/dialog is a component, not a route):
{{PAGES}}   {{!-- one per line: "<pageId> — <name>  → <owned route>  [pageType]  personas:[...]  components:[...]  journeys:[...]" --}}

SIDEBAR NAV (add `nav` ONLY to these routes, exactly as given):
{{NAV_SPEC}}

CROSS-LINKS (routes owned by other domains — <Link>/navigate to them, do NOT build them):
{{CROSS_LINKS}}

CONTRACTS your pages bind to (call via the shared `api` client; types in src/api/contracts — do NOT fetch directly):
{{CONTRACTS}}   {{!-- METHOD url — request — response; "(UI-only, no endpoint)" where an action has no HAS_API --}}

SLOTS you provide / use: {{SLOTS}}
MOCK HANDLERS you write (from contract-owners.json): {{MOCKS}}
SHAPES shared with a sibling still being built: {{SHARED_SHAPES}}

YOUR OUTCOMES (already in your spec file; without it read EACH to the action level: Get_all_scenarios_for_a_outcome_id → Get_all_steps_actions_for_a_scenario_id; every Action = a UI behaviour on one of your pages):
{{OUTCOMES}}   {{!-- one per line: "<outcome_id> — <name>" --}}

GATING (apply per-persona visibility exactly as the spec says — admin-only actions/fields, etc.):
{{GATING}}

Mock-first rule: every data call goes through the shared `api` client (resolves from mocks when
VITE_USE_MOCKS=true, else the real backend) — your pages must work identically in both modes. Add mock
handlers/seed for YOUR endpoints only if missing, shaped to the response contract.

When done: `cd {{APP_DIR}}/web && npx tsc -b --noEmit 2>&1 | grep -i "{{MODULE_FOLDER}}" | head -40` and
fix YOUR errors only. Type-checking is the minimum, not proof: trace each page's data from mock to
screen. Return a concise manifest: routes created (path + nav), and how each page (its
actions + contracts) is covered. Flag gaps.
