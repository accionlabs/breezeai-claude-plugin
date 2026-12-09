#!/usr/bin/env python3
"""Write the task brief for one run group of salesforce-flow-structuring-agent.

    sf_brief.py --config .breeze/sf/sf-config.json --run D1 [--only ep-id ...] [--out prompt-D1.txt]

sf-config.json (written by the orchestrator in step 3 of the skill):
{
  "workspace": "/abs/workspace", "pluginRoot": "/abs/plugin", "graphTools": "mcp__plugin_breeze_breeze-mcp__",
  "projectUuid": "...", "projectName": "...", "apiBase": "https://...",
  "repos": {"<indexed repo name>": {"root": "/abs/working/copy", "codeOntologyId": 123,
                                    "platform": "support org", "inventory": "/abs/x.inventory.json"}},
  "personas": {"Support Agent": "description", ...},          # closed set, incl. System / External System
  "outcomes": ["Resolve Customer Support Cases", ...],        # canonical Outcome names
  "runs": {"D1": {"repo": "...", "persona": "Support Agent", "eps": ["lwc:x", ...], "extra": "optional note"}},
  "outDir": "/abs/workspace/.breeze/out/fn"
}
The agent is pointed at its instruction file rather than given a summary of it.
"""
import argparse, json, sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--run", required=True)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--out")
    a = ap.parse_args()
    C = json.load(open(a.config))
    R = C["runs"][a.run]
    repo = C["repos"][R["repo"]]
    inv = json.load(open(repo["inventory"]))
    eps = {e["id"]: e for e in inv["entryPoints"]}
    ids = a.only or R["eps"]
    PL, GT, per = C["pluginRoot"], C.get("graphTools", "mcp__plugin_breeze_breeze-mcp__"), C["personas"]
    lines = [f"""You are running as the Breeze **salesforce-flow-structuring-agent**. Read your full instructions first:
`{PL}/agents/salesforce-flow-structuring-agent.md` (for graph reads use the tools whose names start with `{GT}`, e.g. {GT}Get_all_personas; GRAPH_TOOLS = {GT}). Then follow it for EACH entry point below, one after another (one sync-nodes write per entry point; entry points that clearly form one flow may share an Outcome).

Run every shell command from `{C['workspace']}` (the sync script finds the API key in its .breeze.json or BREEZE_API_KEY; never print the key).

Inputs:
- RUN: {a.run}
- PERSONA (human half): {R['persona']} — description: {per.get(R['persona'], '')}
- Other personas (closed set; system-only entry points use System / External System): {json.dumps(per)}
- REPO: {{"name": "{R['repo']}", "root": "{repo['root']}"}}
- INVENTORY: {repo['inventory']}
- CODE_ONTOLOGY_ID: {repo.get('codeOntologyId')}
- PROJECT_UUID: {C['projectUuid']} · PROJECT_NAME: {C.get('projectName', '')}
- PLATFORM: {repo.get('platform', 'default')}
- SHARED_FUNCTIONAL_PATH: {PL}/skills/shared/functional
- SYNC_SCRIPT: {PL}/skills/shared/sync/sync_nodes.py · API_BASE: {C['apiBase']}
- OUTPUT dir: {C['outDir']}/{a.run}/ → OUTPUT_PATH_HUMAN = <dir>/<ep id with : replaced by _>.human.json, OUTPUT_PATH_SYSTEM = <dir>/<same>.system.json
- EXISTING_OUTCOMES: read them live with {GT}Get_all_personas + {GT}Get_all_outcomes_for_a_persona_id before each entry point (other runs write in parallel).
- CANONICAL_OUTCOMES (prefer these exact names; mint a new Outcome only when none is the same capability): {json.dumps(C.get('outcomes', []))}
- WRITE: {'yes' if C.get('write', True) else 'no (dry-run)'}
- Paths: inventory paths are `<repo name>/<path from repo root>`; that same string is the citation `reference`; the file on disk is `<REPO.root>/<path from repo root>`."""]
    if R.get("extra"):
        lines.append(f"- Extra scope: {R['extra']}")
    lines.append("\nEntry points (from the inventory):")
    for i in ids:
        lines.append(json.dumps(eps.get(i, {"id": i, "note": "not an inventory entry point; locate it in INVENTORY"})))
    lines.append("\nReturn ONLY the Phase 9 summary lines (one per entry point), plus at most 5 short lines of notable "
                 "findings (code defects, missing metadata, boundaries).")
    text = "\n".join(lines) + "\n"
    if a.out:
        open(a.out, "w").write(text)
        print(a.out)
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
