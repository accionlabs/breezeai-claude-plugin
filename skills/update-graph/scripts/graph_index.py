#!/usr/bin/env python3
"""Local index of a project's graphs for update-graph: which nodes describe which code files.

  graph_index.py export  --project <uuid> --out <dir> [--ontologies functional,design,architecture]
  graph_index.py impact  --index <dir> --repo <git dir> --range <base>..<head> [--cite-prefix <name>]
  graph_index.py subtree --index <dir> --scenario <id> [--scenario <id> ...]

export   Pages every node of the chosen ontologies through the REST label endpoints (the MCP "complete
         graph" tools cap silently) and resolves every citation id to its file. Writes <dir>/nodes.json
         ({label: [node...]}), <dir>/citations.json ({id: reference}) and <dir>/by_file.json
         ({file: [{label, id}]}).
impact   Lists the files changed in <range> (git diff --name-status, renames followed) and, for each,
         the nodes that cite it, grouped by Scenario / design UserJourney / architecture node. Files
         with no citing node are listed as "uncovered" (new code, or code the graph never cited).
         --cite-prefix: the first path segment the graph uses for this repo in citations (default: the
         repo folder name), e.g. "breezeai-backend". Files cited by more than --shared-threshold scenarios
         are flagged "shared": check their hunks before treating their scenarios as changed.
         --grep <regex> (repeatable): also list scenarios whose nodes NAME a removed / renamed identifier (env
         var, config key, route, error message) — text the citations cannot find.
subtree  Prints the existing functional subtree of the given scenarios as a payload
         ({"personas":[...]}) where every node carries its "id" and its parents carry "_context": true:
         the input an update agent edits into the after state (see sync_nodes.py).

Auth and API base as sync_nodes.py (env BREEZE_API_KEY / .breeze.json; --api-base or config).
"""
import argparse
import collections
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "shared", "sync"))
import sync_nodes as sn  # noqa: E402  (shared config + connect handling)

LABELS = {
    "functional": ("/functional-graph/{p}/{L}", ["Persona", "Outcome", "Scenario", "Step", "Action", "Api"]),
    "design": ("/design-ontology-graph/{p}/{L}", ["UserJourney", "Flow", "Page", "Component"]),
    "architecture": ("/architectural-graph/{p}/{L}", ["UserExperience", "ApiGateway", "Services", "Agents",
                                                       "EventQueue", "DataLake", "ObservabilityMonitoring",
                                                       "Infrastructure"]),
}
NAME = {"Persona": "persona", "Outcome": "outcome", "Scenario": "scenario", "Step": "step", "Action": "action"}


def get(base, key, path, tries=5):
    """GET with retries; sync_nodes.get answers (status, body) and never raises."""
    for i in range(tries):
        st, body = sn.get(base + path, key, timeout=180)
        if st == 200:
            return body
        if 400 <= st < 500 and st not in (408, 429):
            raise RuntimeError(f"GET {path}: HTTP {st} {str(body)[:200]}")
        time.sleep(5 * (i + 1))
    raise RuntimeError(f"GET {path}: HTTP {st} {str(body)[:200]} after {tries} tries")


def rows(resp):
    """The node list of a label endpoint answer ({data:[...]}, {data:{data|nodes|items:[...]}} or a bare list)."""
    d = resp.get("data", resp) if isinstance(resp, dict) else resp
    while isinstance(d, dict):
        d = next((d[k] for k in ("data", "nodes", "items", "records") if k in d), [])
    return [x for x in (d or []) if isinstance(x, dict) and x.get("id") is not None or isinstance(x, dict) and "_id" in x]


def export(a):
    key, base, cfg_project = sn.config()
    base = (a.api_base or base).rstrip("/")
    project = a.project or cfg_project
    os.makedirs(a.out, exist_ok=True)
    jobs = []
    for ont in a.ontologies.split(","):
        tmpl, labels = LABELS[ont.strip()]
        jobs += [(L, tmpl.format(p=project, L=L)) for L in labels]

    def page_all(job):
        label, path = job
        out, pg = [], 1
        while True:
            d = rows(get(base, key, f"{path}?page={pg}&limit=1000"))
            out += d
            if len(d) < 1000:
                return label, out
            pg += 1

    nodes = {}
    with ThreadPoolExecutor(3) as ex:          # the dev backend does not like more than a few readers
        for label, d in ex.map(page_all, jobs):
            nodes[label] = d
            print(f"{label}: {len(d)}", file=sys.stderr)
    ids = sorted({str(c) for d in nodes.values() for n in d for c in (n.get("citationRefs") or [])})

    def resolve(chunk):
        return rows(get(base, key, f"/node-citations?ids={','.join(chunk)}&projectUuid={project}&limit=200"))

    cites = {}
    with ThreadPoolExecutor(3) as ex:
        for d in ex.map(resolve, [ids[i:i + 100] for i in range(0, len(ids), 100)]):
            for c in d:
                cites[str(c.get("_id", c.get("id")))] = (c.get("reference") or c.get("name") or "").split("#")[0]
    by_file = collections.defaultdict(list)
    for label, d in nodes.items():
        for n in d:
            for c in n.get("citationRefs") or []:
                ref = cites.get(str(c))
                if ref:
                    by_file[ref.lstrip("/")].append({"label": label, "id": n["id"]})
    json.dump(nodes, open(os.path.join(a.out, "nodes.json"), "w"))
    json.dump(cites, open(os.path.join(a.out, "citations.json"), "w"))
    json.dump(by_file, open(os.path.join(a.out, "by_file.json"), "w"))
    print(json.dumps({"labels": {k: len(v) for k, v in nodes.items()}, "citations": len(cites),
                      "files": len(by_file)}))


def load_index(d):
    nodes = json.load(open(os.path.join(d, "nodes.json")))
    by_id = {n["id"]: (label, n) for label, lst in nodes.items() for n in lst}
    return nodes, by_id, json.load(open(os.path.join(d, "by_file.json")))


def scenario_of(by_id, label, n):
    """Walk Action -> Step -> Scenario (and Api -> Action ...). Returns the scenario id or None."""
    for _ in range(4):
        if label == "Scenario":
            return n["id"]
        parent = n.get("actionId") or n.get("stepId") or n.get("scenarioId")
        if not parent or parent not in by_id:
            return None
        label, n = by_id[parent]
    return None


def impact(a):
    nodes, by_id, by_file = load_index(a.index)
    prefix = a.cite_prefix or os.path.basename(os.path.abspath(a.repo))
    out = subprocess.run(["git", "-C", a.repo, "diff", "--name-status", "-M", a.range],
                         capture_output=True, text=True, check=True).stdout
    files, scenarios, other, uncovered = [], collections.defaultdict(set), collections.defaultdict(set), []
    for line in out.splitlines():
        parts = line.split("\t")
        status, paths = parts[0][0], parts[1:]
        files.append({"status": status, "paths": paths})
        hits = [h for p in paths for h in by_file.get(f"{prefix}/{p}", [])]
        if not hits:
            uncovered.append({"status": status, "path": paths[-1]})
        for h in hits:
            label, n = by_id.get(h["id"], (h["label"], None))
            if n is None:
                continue
            sid = scenario_of(by_id, label, n) if label in ("Scenario", "Step", "Action", "Api") else None
            if sid:
                scenarios[sid].add(paths[-1])
            else:
                other[f"{label}:{h['id']}"].add(paths[-1])
    # Text search: a removed / renamed identifier (env var, config key, constant, route, message) the graph names
    # in descriptions and Api urls, whether or not the node cites the changed file.
    grep_hits = collections.defaultdict(set)
    if a.grep:
        import re
        pat = re.compile("|".join(a.grep))
        for label in ("Scenario", "Step", "Action", "Api"):
            for n in nodes.get(label, []):
                text = " ".join(str(n.get(k) or "") for k in ("scenario", "step", "action", "description", "url",
                                                                 "request", "response"))
                m = pat.search(text)
                if m:
                    sid = scenario_of(by_id, label, n)
                    if sid:
                        scenarios[sid].add(f"text:{m.group(0)}")
                        grep_hits[sid].add(f"{label}:{n['id']}")
    sc_out = []
    for sid, fs in sorted(scenarios.items(), key=lambda kv: -len(kv[1])):
        s = by_id[sid][1]
        o = by_id.get(s.get("outcomeId"), (None, {}))[1]
        p = by_id.get(o.get("personaId"), (None, {}))[1]
        row = {"scenarioId": sid, "persona": p.get("persona"), "outcome": o.get("outcome"),
               "scenario": s.get("scenario"), "files": sorted(fs)}
        if grep_hits.get(sid):
            row["textHits"] = sorted(grep_hits[sid])
        sc_out.append(row)
    # A file cited by many scenarios is shared code (config, client, base class): its scenarios are candidates
    # only — most edits to it change nothing they describe. Flag it so the reader checks the hunks first.
    per_file = collections.Counter(f for fs in scenarios.values() for f in fs if not f.startswith("text:"))
    for f in files:
        f["citingScenarios"] = per_file.get(f["paths"][-1], 0)
        f["shared"] = f["citingScenarios"] > a.shared_threshold
    print(json.dumps({"range": a.range, "changedFiles": len(files), "files": files,
                      "scenarios": sc_out,
                      "otherNodes": [{"node": k, "files": sorted(v)} for k, v in other.items()],
                      "uncovered": uncovered}, indent=1))


def subtree(a):
    nodes, by_id, _ = load_index(a.index)
    kids = collections.defaultdict(list)
    for label, lst in nodes.items():
        for n in lst:
            parent = n.get("personaId") or n.get("outcomeId") or n.get("scenarioId") or n.get("stepId") or n.get("actionId")
            if parent:
                kids[parent].append((label, n))

    def node(label, n, context=False):
        out = {"id": n["id"]}
        if context:
            out["_context"] = True
        if label in NAME:
            out[NAME[label]] = n.get(NAME[label])
        for k in ("description", "platform", "method", "url", "type", "request", "response"):
            if not context and n.get(k) not in (None, ""):
                out[k] = n[k]
        return out

    personas = {}
    for sid in a.scenario:
        _, s = by_id[sid]
        _, o = by_id[s["outcomeId"]]
        _, p = by_id[o["personaId"]]
        pn = personas.setdefault(p["id"], dict(node("Persona", p, True), outcomes={}))
        on = pn["outcomes"].setdefault(o["id"], dict(node("Outcome", o, True), scenarios=[]))
        sn_ = node("Scenario", s)
        sn_["steps"] = []
        for _, st in sorted(kids[sid], key=lambda x: x[1].get("createdAt", "")):
            stn = dict(node("Step", st), actions=[])
            for _, ac in sorted(kids[st["id"]], key=lambda x: x[1].get("createdAt", "")):
                acn = node("Action", ac)
                apis = [node("Api", ap) for lbl, ap in kids[ac["id"]] if lbl == "Api"]
                if apis:
                    acn["apis"] = apis
                stn["actions"].append(acn)
            sn_["steps"].append(stn)
        on["scenarios"].append(sn_)
    payload = {"personas": [dict(p, outcomes=list(p["outcomes"].values())) for p in personas.values()]}
    print(json.dumps({"payload": payload}, indent=1, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("--project")
    e.add_argument("--out", required=True)
    e.add_argument("--api-base")
    e.add_argument("--ontologies", default="functional,design,architecture")
    i = sub.add_parser("impact")
    i.add_argument("--index", required=True)
    i.add_argument("--repo", required=True)
    i.add_argument("--range", required=True)
    i.add_argument("--cite-prefix")
    i.add_argument("--grep", action="append", default=[],
                   help="regex for an identifier the diff removed or renamed (env var, config key, route, message); "
                        "repeatable. Nodes whose text names it are added with textHits")
    i.add_argument("--shared-threshold", type=int, default=15,
                   help="a file cited by more scenarios than this is flagged shared (default 15)")
    s = sub.add_parser("subtree")
    s.add_argument("--index", required=True)
    s.add_argument("--scenario", action="append", required=True)
    a = ap.parse_args()
    {"export": export, "impact": impact, "subtree": subtree}[a.cmd](a)


if __name__ == "__main__":
    main()
