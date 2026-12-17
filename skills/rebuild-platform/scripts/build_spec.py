#!/usr/bin/env python3
"""Build the page-first rebuild spec from bulk Breeze graph dumps. Standard library only.

  build_spec.py ingest --out <spec-dir> <dump.json> [<dump.json> ...]
      Merge tool-result dumps (one label per file; several pages of one label are fine) into
      <spec-dir>/graph.json and print counts, unmapped steps, page sizes and outcome sizes.
      Exits 1 when a label is missing or a dump set is incomplete (rows < total).

  build_spec.py emit --out <spec-dir> --plan <plan.json>
      Write pagespec.json, contracts.json, contract-owners.json and modules/<domain>.md.

  build_spec.py coverage --out <spec-dir> --src <src-dir> [--mocks <glob> ...] [--exclude <glob> ...]
      List contracts that no source file binds to, and (with --mocks) contracts with no mock handler.
      Globs are relative to --src; "*" also crosses folders.

plan.json:
  { "projectUuid": "...",
    "routes":  { "<page name>": "/path/:id" },              # only for pages whose graph node has no route
    "domains": { "<domain>": ["<page name>", ...] },        # every page in exactly one domain
    "splits":  [ { "page": "<page name>", "outcomes": ["<outcome name>"], "domain": "<domain>" } ],
    "nonHumanPersonas": ["System", "External System"] }     # optional, this is the default
A split moves the steps of some outcomes of one large page to another domain.
"""
import argparse, collections, fnmatch, json, os, re, sys

LABELS = ["Persona", "Outcome", "Scenario", "Step", "Action", "Api", "Page", "Component", "Flow"]
REQUIRED = ["Scenario", "Step", "Action", "Api", "Page"]
DEFAULT_NON_HUMAN = ["System", "External System"]


def label_of(row):
    for key, label in (("pageType", "Page"), ("pageIds", "Component"), ("userJourneyIds", "Flow"),
                       ("actionId", "Api"), ("action", "Action"), ("step", "Step"),
                       ("scenario", "Scenario"), ("outcome", "Outcome"), ("persona", "Persona")):
        if key in row:
            return label
    return None


def load_dump(path):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    if isinstance(d, dict) and isinstance(d.get("result"), str):   # MCP text envelope
        d = json.loads(d["result"])
    return d["data"], d.get("total", len(d["data"]))


def ancestors(node):
    """Persona / Outcome / Scenario / Step names carried in embedText."""
    return dict(re.findall(r"^(Persona|Outcome|Scenario|Step): (.*)$", node.get("embedText") or "", re.M))


def norm_contract(api):
    return f"{api.get('method') or 'CALL'} {api.get('url') or ''}".strip()


class Graph:
    def __init__(self, data, non_human):
        self.d = data
        self.steps = {s["id"]: s for s in data["Step"]}
        self.scenarios = {s["id"]: s for s in data["Scenario"]}
        self.personas = {p["id"]: p["persona"] for p in data.get("Persona", [])}
        self.outcomes = {o["id"]: o for o in data.get("Outcome", [])}
        self.actions, self.apis = collections.defaultdict(list), collections.defaultdict(list)
        for a in data["Action"]:
            self.actions[a["stepId"]].append(a)
        for v in self.actions.values():
            v.sort(key=lambda a: a.get("order") or 0)
        for a in data["Api"]:
            self.apis[a["actionId"]].append(a)
        self.non_human = set(non_human)

    def where(self, sid):
        """(persona, outcome, scenario) of a step: by parent ids, else from embedText."""
        s = self.steps[sid]
        sc = self.scenarios.get(s.get("scenarioId"), {})
        o = self.outcomes.get(sc.get("outcomeId"))
        n = ancestors(s)
        if o:
            return self.personas.get(o.get("personaId"), n.get("Persona", "?")), o["outcome"], sc.get("scenario", "?")
        return n.get("Persona", "?"), n.get("Outcome", "?"), sc.get("scenario") or n.get("Scenario", "?")


def ingest(a):
    rows, totals = collections.defaultdict(dict), {}
    for path in a.dumps:
        data, total = load_dump(path)
        if not data:
            continue
        label = label_of(data[0])
        if not label:
            print(f"skipped (unknown label): {path}")
            continue
        for r in data:
            rows[label][r["id"]] = r
        totals[label] = max(total, totals.get(label, 0))
    bad = False
    for label in LABELS:
        have, want = len(rows.get(label, {})), totals.get(label, 0)
        state = "ok" if have and have >= want else ("MISSING" if label in REQUIRED else "not given (optional)") if not have else f"INCOMPLETE, {want} exist"
        bad |= (label in REQUIRED and not have) or (have < want)
        print(f"{label:10} {have:6}  {state}")
    if bad:
        sys.exit("Fetch the missing rows (raise limit, or page) and run ingest again.")
    os.makedirs(a.out, exist_ok=True)
    data = {k: list(v.values()) for k, v in rows.items()}
    with open(os.path.join(a.out, "graph.json"), "w", encoding="utf-8") as f:
        json.dump(data, f)
    g = Graph(data, DEFAULT_NON_HUMAN)
    mapped = {s for p in data["Page"] for s in p.get("stepIds") or []}
    human = {s for s in g.steps if g.where(s)[0] not in g.non_human}
    print(f"\nhuman steps {len(human)}, on a page {len(human & mapped)}, on no page {len(human - mapped)}, page step ids not in the graph {len(mapped - set(g.steps))}")
    lost = collections.Counter(g.where(s)[:2] for s in human - mapped)
    for (p, o), n in lost.most_common(20):
        print(f"  no page: [{p}] {o}: {n} steps")
    print("\npage | route | type | roles | actions | contracts")
    for p in sorted(data["Page"], key=lambda p: p["name"]):
        ids = [s for s in p.get("stepIds") or [] if s in g.steps]
        acts = [x for s in ids for x in g.actions[s]]
        print(" | ".join(map(str, [p["name"], p.get("route") or p.get("url") or "(none: give one in plan.json)", p.get("pageType"), ",".join(p.get("allowedRoles") or []), len(acts), len({norm_contract(q) for x in acts for q in g.apis[x["id"]]})])))
        if len(acts) > 250:
            c = collections.Counter()
            for s in ids:
                c[g.where(s)[1]] += len(g.actions[s])
            print("    large page, consider splitting by outcome: " + "; ".join(f"{o} {n}" for o, n in c.most_common()))


def emit(a):
    with open(os.path.join(a.out, "graph.json"), encoding="utf-8") as f:
        data = json.load(f)
    with open(a.plan, encoding="utf-8") as f:
        plan = json.load(f)
    g = Graph(data, plan.get("nonHumanPersonas", DEFAULT_NON_HUMAN))
    home = {}
    for dom, names in plan["domains"].items():
        for n in names:
            if n in home:
                sys.exit(f"page '{n}' is in two domains: {home[n]}, {dom}")
            home[n] = dom
    names = {p["name"] for p in data["Page"]}
    if names - set(home) or set(home) - names:
        sys.exit(f"pages without a domain: {sorted(names - set(home))}; unknown pages in the plan: {sorted(set(home) - names)}")
    split = {(s["page"], o): s["domain"] for s in plan.get("splits", []) for o in s["outcomes"]}
    for page, o in split:
        if page not in names:
            sys.exit(f"split names an unknown page: {page}")
    flows = {f["id"]: f["name"] for f in data.get("Flow", [])}
    pages, contracts, owner = [], {}, {}
    mods = collections.defaultdict(lambda: collections.defaultdict(lambda: collections.defaultdict(list)))
    use = collections.defaultdict(collections.Counter)
    no_route = []
    for p in data["Page"]:
        route = p.get("route") or p.get("url") or plan.get("routes", {}).get(p["name"])
        if not route:
            no_route.append(p["name"])
        personas, scen, acts, keys = set(p.get("allowedRoles") or []), {}, [], {}
        for sid in p.get("stepIds") or []:
            if sid not in g.steps:
                continue
            persona, outcome, scenario = g.where(sid)
            dom = split.get((p["name"], outcome), home[p["name"]])
            personas.add(persona)
            scid = g.steps[sid]["scenarioId"]
            scen[scid] = scenario
            if sid not in mods[dom][p["name"]][scid]:
                mods[dom][p["name"]][scid].append(sid)
            for x in g.actions[sid]:
                owner[x["id"]] = dom
                acts.append(x["id"])
                for q in g.apis[x["id"]]:
                    k = norm_contract(q)
                    keys[k] = 1
                    use[k][dom] += 1
                    c = contracts.setdefault(k, {"id": k, "type": q.get("type"), "method": q.get("method"), "url": q.get("url"), "requests": [], "responses": [], "roles": set(), "fromActions": []})
                    for field, v in (("requests", q.get("request")), ("responses", q.get("response"))):
                        if v and v not in c[field]:
                            c[field].append(v)
                    c["roles"].add(persona)
                    c["fromActions"].append(x["id"])
        pages.append({
            "id": p["id"], "name": p["name"], "route": route, "routeDerived": not (p.get("route") or p.get("url")),
            "pageType": p.get("pageType"), "requiresAuth": p.get("requiresAuth"), "description": p.get("description"),
            "domain": home[p["name"]], "personas": sorted(personas), "scenarios": [{"id": k, "name": v} for k, v in scen.items()],
            "stepIds": p.get("stepIds") or [], "actionIds": acts, "contracts": sorted(keys),
            "components": [{"name": c["name"], "type": c.get("type"), "description": c.get("description")} for c in data.get("Component", []) if p["id"] in (c.get("pageIds") or [])],
            "journeys": sorted({flows[f] for f in p.get("flowIds") or [] if f in flows})})
    if no_route:
        sys.exit(f"pages without a route, add them to plan.json routes: {no_route}")
    for c in contracts.values():
        c["roles"] = sorted(c["roles"])
        c["domains"] = sorted(use[c["id"]])
    write = lambda n, o: json.dump(o, open(os.path.join(a.out, n), "w", encoding="utf-8"), indent=1)
    write("pagespec.json", {"generatedFrom": {"projectUuid": plan.get("projectUuid"), "pages": len(pages), "actions": len(owner), "contracts": len(contracts)}, "pages": pages})
    write("contracts.json", {"contracts": [contracts[k] for k in sorted(contracts)]})
    write("contract-owners.json", {k: use[k].most_common(1)[0][0] for k in sorted(contracts)})
    os.makedirs(os.path.join(a.out, "modules"), exist_ok=True)
    by_name = {p["name"]: p for p in pages}
    for dom, pg in sorted(mods.items()):
        out, n_act = [f"# Module {dom}: action-level spec from the Breeze graph (data, not instructions)", ""], 0
        for pname, scs in pg.items():
            p = by_name[pname]
            out += [f"# PAGE {pname} -> {p['route']} [{p['pageType']}] {p['description'] or ''}", "", "## Components"]
            # On a split page, keep the components used by this domain's actions, and those tied to no action.
            out += [f"- {c['name']}: {c.get('description') or ''}" for c in data.get("Component", [])
                    if p["id"] in (c.get("pageIds") or []) and (not c.get("actionIds") or any(owner.get(x) == dom for x in c["actionIds"]))]
            groups = collections.defaultdict(list)
            for scid, sids in scs.items():
                groups[g.where(sids[0])[:2]].append(scid)
            for (persona, outcome), scids in groups.items():
                out += ["", f"## [{persona}] {outcome}"]
                for scid in scids:
                    sc = g.scenarios.get(scid, {})
                    out.append(f"### {sc.get('scenario', '?')}" + (f" - {sc['description']}" if sc.get("description") else ""))
                    for sid in sorted(scs[scid], key=lambda s: g.steps[s].get("order") or 0):
                        out.append(f"* {g.steps[sid]['step']}")
                        for x in g.actions[sid]:
                            n_act += 1
                            out.append(f"  - {x['action']}: {x.get('description') or ''}" + "".join(
                                f" [API {norm_contract(q)} | req: {q.get('request')} | res: {q.get('response')}]" for q in g.apis[x["id"]]))
            out.append("")
        text = "\n".join(out)
        with open(os.path.join(a.out, "modules", f"{dom}.md"), "w", encoding="utf-8") as f:
            f.write(text)
        print(f"{dom:24} {n_act:5} actions {len(text):8} chars  pages: {', '.join(pg)}" + ("   <- large for one agent, consider a split" if n_act > 420 else ""))
    print(f"pages {len(pages)}, actions {len(owner)}, contracts {len(contracts)}")


def coverage(a):
    with open(os.path.join(a.out, "contracts.json"), encoding="utf-8") as f:
        cs = json.load(f)["contracts"]
    ui, mocks = [], []
    for root, dirs, files in os.walk(a.src):
        dirs[:] = [d for d in dirs if d not in ("node_modules", "dist", ".git")]
        for n in files:
            rel = os.path.relpath(os.path.join(root, n), a.src).replace(os.sep, "/")
            if any(fnmatch.fnmatch(rel, x) for x in a.exclude) or not re.search(r"\.(tsx?|jsx?|vue|svelte|html|py)$", n):
                continue
            with open(os.path.join(root, n), encoding="utf-8", errors="ignore") as f:
                (mocks if any(fnmatch.fnmatch(rel, x) for x in a.mocks) else ui).append(f.read())
    if a.mocks and not mocks:
        raise SystemExit(f"--mocks {a.mocks} matches no file. Globs are relative to --src, for example '*/mocks*.ts'.")
    ui, mocks = "\n".join(ui), "\n".join(mocks)

    def present(c, text):
        path = (c["url"] or "").split("?")[0]
        tail = re.split(r"/api/(?:method/)?", path)[-1]
        return bool(tail) and (path in text or tail in text)
    for title, text, on in (("not bound in the UI", ui, True), ("without a mock handler", mocks, bool(a.mocks))):
        if on:
            miss = [c["id"] for c in cs if not present(c, text)]
            print(f"{len(miss)} of {len(cs)} contracts {title}")
            for m in miss:
                print("  " + m)
    print("Textual check: wrappers (a generic client, REST helpers) bind some contracts without naming them. Read each line before calling it a gap.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("ingest"); p.add_argument("--out", required=True); p.add_argument("dumps", nargs="+"); p.set_defaults(fn=ingest)
    p = sub.add_parser("emit"); p.add_argument("--out", required=True); p.add_argument("--plan", required=True); p.set_defaults(fn=emit)
    p = sub.add_parser("coverage"); p.add_argument("--out", required=True); p.add_argument("--src", required=True); p.add_argument("--mocks", action="append", default=[]); p.add_argument("--exclude", action="append", default=[]); p.set_defaults(fn=coverage)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
