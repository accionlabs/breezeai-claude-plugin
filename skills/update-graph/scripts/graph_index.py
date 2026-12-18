#!/usr/bin/env python3
"""Local index of a project's graphs for update-graph: which nodes describe which code files.

  graph_index.py export  --project <uuid> --out <dir> [--ontologies functional,design,architecture,schema]
                         [--labels Step,Action,...]
  graph_index.py impact  --index <dir> --repo <git dir> --range <base>..<head> [--cite-prefix <name>]
  graph_index.py subtree --index <dir> --scenario <id> [--scenario <id> ...]
  graph_index.py repos   --project <uuid>
  graph_index.py ontology-commit --project <uuid> --repo-id <code ontology _id> --commit <40-char sha>
  graph_index.py verify  --before <index dir> --after <index dir> [--payload <kind>:<file> ...]

export   Pages every node of the chosen ontologies through the REST label endpoints (the MCP "complete
         graph" tools cap silently) and resolves every citation id to its file. Writes <dir>/nodes.json
         ({label: [node...]}), <dir>/citations.json ({id: reference}) and <dir>/by_file.json
         ({file: [{label, id}]}). `schema` pages the DDL / ES / NoSQL / graph-DB nodes of every DataLake
         (GET /db-ontology/<dataLakeId>/<label>); each such node gets "dataLakeId".
         --labels keeps only those labels (e.g. `--ontologies functional,design --labels Step,Action,Flow,Page,
         Component,UserJourney` after a write): a few minutes less than the whole graph on a large project.
impact   Lists the files changed in <range> (git diff --name-status, renames followed) and, for each,
         the nodes that cite it, grouped by Scenario / design UserJourney / architecture node. Files
         with no citing node are listed as "uncovered" (new code, or code the graph never cited).
         --cite-prefix: the first path segment the graph uses for this repo in citations (default: the
         repo folder name), e.g. "breezeai-backend". Files cited by more than --shared-threshold scenarios
         are flagged "shared": check their hunks before treating their scenarios as changed.
         --grep <regex> (repeatable): also list scenarios whose nodes NAME a removed / renamed identifier (env
         var, config key, route, error message) — text the citations cannot find. Design Pages are searched
         too (routes, description, name; a term also matches literally): hits come back in otherNodes as
         "Page:<id>" with "text:<match>" entries, not file paths.
repos    REST fallback for the MCP Call_List_Repositories_ (prefer the MCP tool): one row per repo with
         _id, name, gitBranch, repoUrl, commitId, ontologyCommitId, fileGraphStatus. Use it when the MCP
         server is older and its answer has no ontologyCommitId field.
ontology-commit
         Records that the derived graphs (functional, design, architecture) of a repo now reflect <commit>:
         PATCH /code-ontology/<id>/ontology-commit. No MCP tool sets it. Project OWNER / ADMIN only; the SHA
         must be on the repo's branch (the tip or an ancestor of it). Prints {status, ontologyCommitId}.
verify   After Phase 6: compares the run's index (--before) with an export taken after the writes (--after) against
         the payloads that were written (--payload functional:<f> | design:<f> | ops:<f>, repeatable, in write order). Reports
         deleted nodes still present, updated text fields that differ from what was sent (a list field compared as the
         backend cleans it; one sent as null must be gone after the write), and every NEW step /
         action of a scenario that has a design journey but is linked by no Flow / Page (step) or Component
         (action): a design write that dropped its links. Prints JSON; exit 1 when anything is reported.
subtree  Prints the existing functional subtree of the given scenarios as a payload
         ({"personas":[...]}) where every node carries its "id" and its parents carry "_context": true:
         the input an update agent edits into the after state (see sync_nodes.py).

Auth and API base as sync_nodes.py (env BREEZE_API_KEY / .breeze.json; --api-base or config).
"""
import argparse
import ast
import collections
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "shared", "sync"))
import sync_nodes as sn  # noqa: E402  (shared config + connect handling)

LABELS = {
    "functional": ("/functional-graph/{p}/{L}", ["Persona", "Outcome", "Scenario", "Step", "Action", "Api"]),
    "design": ("/design-ontology-graph/{p}/{L}", ["UserJourney", "Flow", "Page", "Component"]),
    "architecture": ("/architectural-graph/{p}/{L}", ["UserExperience", "ApiGateway", "Services", "Agents",
                                                       "EventQueue", "EventTopic", "DataLake",
                                                       "ObservabilityMonitoring", "Infrastructure"]),
}
# Schema nodes hang off a DataLake (an architecture node) and are read per DataLake.
SCHEMA_LABELS = ["DDLTable", "DDLColumn", "DDLConstraint", "DDLIndex", "DDLView", "DDLProcedure", "DDLSequence",
                 "ESIndex", "ESField", "ESAlias", "NoSQLCollection", "NoSQLField", "NoSQLIndex",
                 "GraphNodeType", "GraphEdgeType", "GraphIndex"]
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


def page_all(base, key, label, path, limit=1000):
    """Every row of a paged list endpoint. A server may cap `limit` below what was asked, so a page shorter than
    the one asked for does not end the list: it ends on an empty page, a page shorter than the first one, or a
    page that repeats the previous one (a server that ignores `page`)."""
    sep = "&" if "?" in path else "?"
    out, pg, size, first_ids = [], 1, None, None
    while True:
        d = rows(get(base, key, f"{path}{sep}page={pg}&limit={limit}"))
        ids = [x.get("id", x.get("_id")) for x in d[:3]]
        if not d or ids == first_ids:
            return label, out
        out += d
        size = size or len(d)
        if len(d) < size:
            return label, out
        first_ids, pg = ids, pg + 1


def ctx(a):
    key, base, cfg_project = sn.config()
    if not key:
        sys.exit("no API key: set BREEZE_API_KEY or apiKey in .breeze.json")
    return key, (a.api_base or base).rstrip("/"), a.project or cfg_project


def export(a):
    key, base, project = ctx(a)
    os.makedirs(a.out, exist_ok=True)
    onts = [o.strip() for o in a.ontologies.split(",") if o.strip()]
    unknown = [o for o in onts if o not in LABELS and o != "schema"]
    if unknown:
        sys.exit(f"unknown ontology {unknown}; choose from {sorted(LABELS) + ['schema']}")
    keep = {x.strip() for x in (a.labels or "").split(",") if x.strip()}
    jobs = []
    for ont in onts:
        if ont in LABELS:
            tmpl, labels = LABELS[ont]
            jobs += [(L, tmpl.format(p=project, L=L)) for L in labels if not keep or L in keep]
    if "schema" in onts and "architecture" not in onts:   # schema is read per DataLake
        jobs.append(("DataLake", LABELS["architecture"][0].format(p=project, L="DataLake")))

    nodes = {}
    with ThreadPoolExecutor(3) as ex:          # the dev backend does not like more than a few readers
        for label, d in ex.map(lambda j: page_all(base, key, *j), jobs):
            nodes[label] = d
            print(f"{label}: {len(d)}", file=sys.stderr)
    if "schema" in onts:
        lakes = [n["id"] for n in nodes.get("DataLake", [])]
        sjobs = [(L, lake, f"/db-ontology/{lake}/{L}?projectUuid={project}") for lake in lakes for L in SCHEMA_LABELS
                 if not keep or L in keep]

        def lake_page(job):
            label, lake, path = job
            _, d = page_all(base, key, label, path, limit=500)
            return label, [dict(n, dataLakeId=lake) for n in d]
        with ThreadPoolExecutor(3) as ex:
            for label, d in ex.map(lake_page, sjobs):
                nodes.setdefault(label, []).extend(d)
        for L in SCHEMA_LABELS:
            print(f"{L}: {len(nodes.get(L, []))}", file=sys.stderr)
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


def repos(a):
    key, base, project = ctx(a)
    _, d = page_all(base, key, "repos", f"/code-ontology?filters[projectUuid][$eq]={project}", limit=100)
    keep = ("_id", "name", "gitBranch", "repoUrl", "commitId", "ontologyCommitId", "fileGraphStatus", "progressAt")
    print(json.dumps([{k: r.get(k) for k in keep} for r in d], indent=1))


def ontology_commit(a):
    key, base, project = ctx(a)
    if not (len(a.commit) == 40 and all(c in "0123456789abcdef" for c in a.commit)):
        sys.exit("--commit must be the full 40-character lowercase SHA (git rev-parse <ref>)")
    url = f"{base}/code-ontology/{a.repo_id}/ontology-commit?projectUuid={project}"
    data = json.dumps({"commitId": a.commit}).encode()
    req = urllib.request.Request(url, data=data, method="PATCH",
                                    headers={"api-key": key, "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            st, body = r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            st, body = e.code, json.loads(raw)
        except Exception:
            st, body = e.code, {"message": raw[:300].decode(errors="replace")}
    except Exception as e:
        st, body = 0, {"message": f"{type(e).__name__}: {e}"}
    d = body.get("data", body) if isinstance(body, dict) else {}
    out = {"status": st, "repoId": a.repo_id, "ontologyCommitId": (d or {}).get("ontologyCommitId")}
    if st != 200:
        out["message"] = str(body.get("message", body) if isinstance(body, dict) else body)[:300]
    print(json.dumps(out))
    sys.exit(0 if st == 200 else 1)


def parse_list(s):
    """A list stored as its JSON or Python-repr string ("['/a', \"/it's\"]"), or None when it is not one."""
    for load in (json.loads, ast.literal_eval):
        try:
            v = load(s)
        except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
            continue
        if isinstance(v, (list, tuple)):
            return list(v)
    return None


def as_list(v):
    """stepIds / actionIds / pageIds come back as a list or as its JSON / Python-repr string."""
    if isinstance(v, list):
        return v
    if isinstance(v, str) and v.startswith("["):
        return parse_list(v) or []
    return []


def field_list(v):
    """A list field's stored value as a list: a list, a list string, a bare string (one entry) or nothing."""
    if v is None:
        return []
    if isinstance(v, list):
        return v
    if isinstance(v, str) and v.startswith("["):
        parsed = parse_list(v)
        if parsed is not None:
            return parsed
    return [v]


def text_of(v):
    """Searchable text of a field that may be a list, a list string, a plain string or any other value."""
    if v is None:
        return ""
    if isinstance(v, str) and v.startswith("["):
        parsed = parse_list(v)
        return " ".join(map(str, parsed)) if parsed is not None else v
    if isinstance(v, (list, tuple)):
        return " ".join(map(str, v))
    return str(v)


ROUTE_MAX_LEN, ROUTE_MAX_COUNT = 300, 20   # the backend's caps on Page.routes (BREEZEAI-1848)
LIST_FIELDS = {"routes"}                     # list fields an update may clear with null


def clean_list(k, v):
    """The list the backend stores for `set: {k: v}`. routes: a string is one route; non-strings and blanks dropped,
    trimmed, entries over 300 chars dropped, deduped, first 20 kept. Other list fields: trimmed, blanks dropped."""
    if k != "routes":
        return [s for s in dict.fromkeys(str(x).strip() for x in v) if s]
    out = []
    for x in [v] if isinstance(v, str) else v:
        if not isinstance(x, str):
            continue
        x = x.strip()
        if x and len(x) <= ROUTE_MAX_LEN and x not in out:
            out.append(x)
    return out[:ROUTE_MAX_COUNT]


def design_route_clears(body):
    """Pages in a design payload that try to clear their routes with null or []. Neither clears: the payload drops a
    null and the backend ignores an empty list, so the stale route stays. A clear goes in an ops file as null."""
    return [{"label": "Page", "name": pg.get("name"), "routes": pg["routes"]}
            for uj in body.get("userJourneys") or [] for fl in uj.get("flows") or [] for pg in fl.get("pages") or []
            if "routes" in pg and pg["routes"] in (None, [])]


def verify(a):
    before = json.load(open(os.path.join(a.before, "nodes.json")))
    after = json.load(open(os.path.join(a.after, "nodes.json")))
    was = {n["id"] for lst in before.values() for n in lst}
    now = {n["id"]: n for lst in after.values() for n in lst}
    ops, route_clears = [], []
    for spec in a.payload:
        kind, _, path = spec.partition(":")
        src = json.load(open(path))
        if kind == "functional":
            body = src.get("payload", src)
            ops += sn.functional_ops(body) + sn.tail_ops(body)
        elif kind == "design":
            body = src.get("data", src.get("payload", src))
            ops += sn.design_ops(body) + sn.tail_ops(body)
            route_clears += design_route_clears(body)
        else:
            ops += sn.ready_ops(src)
    report = {"payloadOps": len(ops), "deletesStillPresent": [], "updatesNotApplied": [], "unlinkedNew": [],
              "routeClearsIgnored": route_clears}
    last = {}   # (label, id, field) -> value: payloads in write order, so a later update of a field wins
    for op in ops:
        if op["op"] == "delete" and op["ref"] in now:
            report["deletesStillPresent"].append({"label": op["label"], "id": op["ref"]})
        if op["op"] == "update":
            for k, v in (op.get("set") or {}).items():
                key = (op["label"], op["ref"], k)
                if isinstance(v, list) or (k == "routes" and isinstance(v, str)):
                    sent, v = v, clean_list(k, v)
                    if v:                 # the backend ignores an empty list: the stored value is kept
                        last[key] = v
                    elif k == "routes" and sent == []:   # meant as a clear, but [] clears nothing: send null
                        report["routeClearsIgnored"].append({"label": op["label"], "id": op["ref"], "routes": []})
                elif isinstance(v, str) or (v is None and k in LIST_FIELDS):
                    last[key] = v         # null clears a list field
    for (label, ref, k), v in last.items():
        n = now.get(ref)
        if n is None:
            continue
        if v is None:             # cleared: absent, null or empty after the write
            differs = bool(clean_list(k, field_list(n.get(k))))
        elif isinstance(v, list):  # `set` replaces the list; order and duplicates do not matter
            differs = k not in n or sorted(set(clean_list(k, field_list(n[k])))) != sorted(set(v))
        elif k not in n:
            continue
        else:
            differs = n[k] != v
        if differs:
            report["updatesNotApplied"].append({"label": label, "id": ref, "field": k})
    # design coverage of new functional nodes (only when the after export has both sides)
    if after.get("Step") and after.get("UserJourney") is not None:
        steps = {n["id"]: n for n in after.get("Step", [])}
        designed = {u.get("scenarioId") for u in after.get("UserJourney", [])}
        linked_steps = {s for L in ("Flow", "Page") for n in after.get(L, []) for s in as_list(n.get("stepIds"))}
        linked_actions = {x for n in after.get("Component", []) for x in as_list(n.get("actionIds"))}
        for n in after.get("Step", []):
            if n["id"] not in was and n.get("scenarioId") in designed and n["id"] not in linked_steps:
                report["unlinkedNew"].append({"label": "Step", "id": n["id"], "name": n.get("step")})
        for n in after.get("Action", []):
            sc = steps.get(n.get("stepId"), {}).get("scenarioId")
            if n["id"] not in was and sc in designed and n["id"] not in linked_actions:
                report["unlinkedNew"].append({"label": "Action", "id": n["id"], "name": n.get("action")})
    report["newNodes"] = sum(1 for i in now if i not in was)
    report["ok"] = not (report["deletesStillPresent"] or report["updatesNotApplied"] or report["unlinkedNew"]
                        or report["routeClearsIgnored"])
    print(json.dumps(report, indent=1, ensure_ascii=False))
    sys.exit(0 if report["ok"] else 1)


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
    # in descriptions, Api urls and Page routes, whether or not the node cites the changed file.
    grep_hits = collections.defaultdict(set)
    if a.grep:
        import re
        terms = []
        for g in a.grep:   # a term that is not a valid pattern (a route like "/a/(b") alone matches literally
            try:
                re.compile(g)
                terms.append(g)
            except re.error:
                terms.append(re.escape(g))
        try:
            pat = re.compile("|".join(terms))
        except re.error:   # terms valid alone but not together (e.g. a global flag mid-pattern)
            pat = re.compile("|".join(map(re.escape, a.grep)))
        def grep_hit(text):
            # Urls and routes hold regex characters ("/index.php?module=X", "/:id(\d+)"): a term also matches literally.
            m = pat.search(text)
            return m.group(0) if m else next((g for g in a.grep if g in text), None)

        for label in ("Scenario", "Step", "Action", "Api"):
            for n in nodes.get(label, []):
                text = " ".join(str(n.get(k) or "") for k in ("scenario", "step", "action", "description", "url",
                                                                 "request", "response"))
                hit = grep_hit(text)
                if hit:
                    sid = scenario_of(by_id, label, n)
                    if sid:
                        scenarios[sid].add(f"text:{hit}")
                        grep_hits[sid].add(f"{label}:{n['id']}")
        # Pages have no scenario: a hit (a route the diff changed) goes to otherNodes.
        for n in nodes.get("Page", []):
            text = " ".join([text_of(n.get("routes")), str(n.get("description") or ""), str(n.get("name") or "")])
            hit = grep_hit(text)
            if hit:
                other[f"Page:{n['id']}"].add(f"text:{hit}")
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
    e.add_argument("--ontologies", default="functional,design,architecture",
                   help="comma list of functional, design, architecture, schema")
    e.add_argument("--labels", help="comma list: export only these labels of the chosen ontologies")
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
    r = sub.add_parser("repos")
    r.add_argument("--project")
    r.add_argument("--api-base")
    o = sub.add_parser("ontology-commit")
    o.add_argument("--project")
    o.add_argument("--api-base")
    o.add_argument("--repo-id", type=int, required=True, help="the repo's _id from Call_List_Repositories_")
    o.add_argument("--commit", required=True, help="full 40-character SHA the graphs now reflect")
    v = sub.add_parser("verify")
    v.add_argument("--before", required=True, help="the run's index (Phase 2)")
    v.add_argument("--after", required=True, help="an export taken after the writes")
    v.add_argument("--payload", action="append", default=[], help="<functional|design|ops>:<file>, repeatable")
    a = ap.parse_args()
    {"verify": verify, "export": export, "impact": impact, "subtree": subtree, "repos": repos,
     "ontology-commit": ontology_commit}[a.cmd](a)


if __name__ == "__main__":
    main()
