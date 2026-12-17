#!/usr/bin/env python3
"""Turn existing Pages that are really dialogs, drawers, side panels, tabs, sections or wizard steps into components
on the page that opens them — the parent page takes their place in every flow and gets their steps.

  overlay_repair.py plan   --index <export dir> --out <run dir> [--page-registry F] [--component-registry F]
                           [--parents parents.json] [--keep keep.json] [--min-confidence high|medium]
  overlay_repair.py verify --before <export dir> --after <export dir> --plan <run dir>/plan.json

<export dir> is `graph_index.py export --ontologies functional,design --labels
Scenario,Step,UserJourney,Flow,Page,Component` (nodes.json + citations.json). Nothing here writes to Breeze: `plan`
writes <run dir>/plan.json, plan.md, unresolved.json and one sync-nodes batch per page (ops/NNN-<slug>.json) for
`sync_nodes.py ops`; `verify` compares two exports.

parents.json  {"<overlay page id>": {"parent": "<page id>", "source": "why"}}           one parent for every flow
              {"<overlay page id>": {"byFlow": {"<flow id>": "<page id>"}, "source": "why"}}
keep.json     ["<page id>", ...]  Pages that are real screens (routes / popup windows): never touched.

Exit: plan 0 (always; unresolved pages are listed, not written) · verify 0 ok / 1 problems.
"""
import argparse
import collections
import importlib.util
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location(
    "validate_design", os.path.join(HERE, "..", "..", "validate-design-graph", "scripts", "validate-design.py"))
vd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vd)

RANK = {"high": 0, "medium": 1, "low": 2}

# Every before → after situation the planner handles. Codes go into plan.json / plan.md so a reviewer sees which
# rule moved what.
CASES = {
    "F1": "parent already on the flow — nothing to add",
    "F2": "parent added to a flow it was not on",
    "F3": "overlay was the only page of the flow — the parent replaces it",
    "S1": "step already on the parent — nothing to add",
    "S2": "step linked to the parent of the flow that holds it",
    "S3": "step on no flow of the overlay — linked to the parent of its scenario's flow",
    "S4": "step placed on every parent: no flow or scenario says which of several parents (review)",
    "S5": "step on no flow or scenario of the overlay — linked to its only parent",
    "C1": "overlay content: its one ORGANISM becomes the overlay component on the parent",
    "C2": "overlay component created (ORGANISM named after the overlay) holding its molecules / atoms",
    "C3": "overlay component reused: a component with the overlay's name already exists",
    "C4": "several ORGANISMs on the overlay: each moves to the parent, no wrapper (organisms do not nest)",
    "C5": "component already on the parent — only its overlay link goes (with the delete)",
    "C6": "component moved to the parent (it keeps its other pages)",
    "C7": "TEMPLATE of the overlay left behind — the parent keeps its own layout",
    "A1": "actions of the overlay page linked to the overlay component",
    "A2": "actions of the overlay page linked to the largest ORGANISM (several organisms)",
    "P1": "parent from the page registry (overlay listed under it, from the code)",
    "P2": "parent from the component registry (openedFrom route, from the code)",
    "P3": "parent given in parents.json (code graph search or a person)",
    "P4": "parent from the flow: the one other page of the flow",
    "P5": "parent reused from another flow of the same overlay",
    "P6": "parent was itself an overlay — followed up to the page that opens it",
    "M1": "one overlay page opened from several parents — component on each, steps split by flow",
}
# Ready repairs a person should look at before the write; they are planned, but listed first in plan.md.
REVIEW = {
    "R1": "a parent is named like a panel / sheet (screen or side panel? check the code)",
    "R2": "steps placed on every parent (S4)",
    "R3": "actions put on the largest of several organisms (A2)",
    "R4": "more than three parents",
    "R5": "parent only from the flow (P4/P5) and the overlay matched by name only (medium)",
}
PANELISH = re.compile(r"(?i)\b(panel|sheet|sidebar)\s*$")

UNRESOLVED = {
    "U1": "no parent found for a flow (several or no candidate pages, nothing in the registries)",
    "U2": "overlay is on no flow",
    "U3": "parent on another platform",
    "U4": "parent chain loops back to an overlay",
    "U5": "a step of the overlay would end on no page",
}


def norm(name):
    return vd._norm_name(name)


def load(path, default=None):
    if not path:
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")[:40] or "page"


def as_list(v):
    if isinstance(v, list):
        return v
    if isinstance(v, str) and v.startswith("["):
        try:
            return json.loads(v)
        except ValueError:
            return []
    return [] if v in (None, "") else [v]


class Graph:
    def __init__(self, index_dir):
        nodes = load(os.path.join(index_dir, "nodes.json"), {})
        cites = load(os.path.join(index_dir, "citations.json"), {}) if os.path.exists(
            os.path.join(index_dir, "citations.json")) else {}
        self.pages = {p["id"]: p for p in nodes.get("Page", [])}
        self.flows = {f["id"]: f for f in nodes.get("Flow", [])}
        self.comps = {c["id"]: c for c in nodes.get("Component", [])}
        self.journeys = {j["id"]: j for j in nodes.get("UserJourney", [])}
        self.steps = {s["id"]: s for s in nodes.get("Step", [])}
        self.scenarios = {s["id"]: s for s in nodes.get("Scenario", [])}
        for p in self.pages.values():   # the validator reads code citations as {"type": "code", "reference": file}
            refs = [cites.get(str(c)) for c in as_list(p.get("citationRefs"))]
            p.setdefault("citations", [{"type": "code", "reference": r} for r in refs if r])
        self.flows_of = {pid: set(as_list(p.get("flowIds"))) & set(self.flows) for pid, p in self.pages.items()}
        self.pages_of_flow = collections.defaultdict(set)
        for pid, fids in self.flows_of.items():
            for fid in fids:
                self.pages_of_flow[fid].add(pid)
        self.comps_of = collections.defaultdict(list)
        for c in self.comps.values():
            for pid in as_list(c.get("pageIds")):
                self.comps_of[pid].append(c)
        self.page_by_name = collections.defaultdict(list)
        for p in self.pages.values():
            self.page_by_name[norm(p.get("name"))].append(p)
        self.comp_by_name = collections.defaultdict(list)
        for c in self.comps.values():
            self.comp_by_name[norm(c.get("name"))].append(c)

    def scenario_of_flow(self, fid):
        for jid in as_list(self.flows[fid].get("userJourneyIds")):
            sid = (self.journeys.get(jid) or {}).get("scenarioId")
            if sid:
                return sid
        return None

    def page_named(self, name, platform):
        hits = [p for p in self.page_by_name.get(norm(name), []) if vd._platform_key(p.get("platform")) == platform]
        return hits[0] if len(hits) == 1 else None


def registry_parents(g, page, page_registry, component_registry):
    """Parent page ids the registries (built from the code) give for this overlay page, with the case code."""
    plat = vd._platform_key(page.get("platform"))
    files = vd._cited_files(page)
    names = set()
    for entry in (page_registry or {}).values():
        if not isinstance(entry, dict):
            continue
        for ov in entry.get("overlays") or []:
            if norm(page.get("name")) in {norm(ov.get("name")), norm(ov.get("legacyPage"))} or any(
                    vd._same_file(ov.get("sourceFile"), f) for f in files):
                names.add(entry.get("name"))
        if (entry.get("kind") or "route") != "route" and norm(entry.get("name")) == norm(page.get("name")):
            names.update(x for x in as_list(entry.get("openedFrom")) if x)
    found = [p["id"] for n in sorted(names) if (p := g.page_named(n, plat))]
    if found:
        return found, "P1"
    routes = collections.defaultdict(list)   # route -> page registry names
    for entry in (page_registry or {}).values():
        if isinstance(entry, dict):
            for r in as_list(entry.get("routes")):
                routes[r].append(entry.get("name"))
    for level in (component_registry or {}).values():
        for nm, c in (level or {}).items() if isinstance(level, dict) else []:
            if not isinstance(c, dict) or (c.get("kind") or "").lower() not in vd.OVERLAY_KINDS:
                continue
            if norm(c.get("name") or nm) == norm(page.get("name")) or any(
                    vd._same_file(c.get("sourceFile"), f) for f in files):
                for opener in as_list(c.get("openedFrom")):
                    for n in routes.get(opener, []) + [opener]:
                        if (p := g.page_named(n, plat)) and p["id"] not in found:
                            found.append(p["id"])
    return (found, "P2") if found else ([], None)


def plan(a):
    g = Graph(a.index)
    page_registry = load(a.page_registry)
    component_registry = load(a.component_registry)
    overrides = load(a.parents, {}) or {}
    keep = set(load(a.keep, []) or [])
    floor = RANK[a.min_confidence]

    items, exempt = vd.find_overlay_pages(list(g.pages.values()), page_registry, component_registry)
    found = {i["id"]: i for i in items if i["id"] not in keep and (RANK[i["confidence"]] <= floor or i["id"] in overrides)}
    for pid in overrides:                       # a person may name a page the detector missed
        if pid in g.pages and pid not in found and pid not in keep:
            found[pid] = {"id": pid, "name": g.pages[pid].get("name"), "confidence": "given", "signals": ["parents.json"]}
    overlays = set(found)

    def direct_parents(pid):
        """{flow id: (parent id, case)} for one overlay page, before following parents that are overlays."""
        page = g.pages[pid]
        out, why = {}, {}
        ov = overrides.get(pid) or {}
        reg, reg_case = registry_parents(g, page, page_registry, component_registry)
        for fid in sorted(g.flows_of[pid]):
            if ov.get("byFlow", {}).get(fid):
                out[fid], why[fid] = ov["byFlow"][fid], "P3"
            elif ov.get("parent"):
                out[fid], why[fid] = ov["parent"], "P3"
            elif reg:
                in_flow = [r for r in reg if fid in g.flows_of.get(r, set())]
                out[fid], why[fid] = (in_flow or reg)[0], reg_case
            else:
                sibs = [s for s in g.pages_of_flow[fid] if s != pid and s not in overlays]
                if len(sibs) == 1:
                    out[fid], why[fid] = sibs[0], "P4"
        known = {p for p in out.values()}
        for fid in g.flows_of[pid]:
            if fid not in out and len(known) == 1:
                out[fid], why[fid] = next(iter(known)), "P5"
        return out, why

    direct = {pid: direct_parents(pid) for pid in overlays}

    def root(pid, fid, seen=()):
        """The non-overlay page an overlay opens from in one flow, following overlays opened from overlays."""
        parents, why = direct[pid]
        par = parents.get(fid)
        if par is None:
            return None, None
        if par in seen or par == pid:
            return "LOOP", None
        if par in overlays:
            flows = [fid] if fid in g.flows_of.get(par, set()) else sorted(g.flows_of.get(par, set()))
            for f2 in flows:
                r, _ = root(par, f2, seen + (pid,))
                if r:
                    return r, "P6"
            return None, None
        return par, why[fid]

    repairs, unresolved = [], []
    for pid in sorted(overlays, key=lambda x: (g.pages[x].get("name") or "").lower()):
        page = g.pages[pid]
        plat = vd._platform_key(page.get("platform"))
        info = {"id": pid, "name": page.get("name"), "pageType": page.get("pageType"), "platform": page.get("platform"),
                "confidence": found[pid]["confidence"], "signals": found[pid].get("signals", [])}
        flows = sorted(g.flows_of[pid])
        if not flows:
            unresolved.append({**info, "reason": "U2", "why": UNRESOLVED["U2"]})
            continue
        parent_of, cases, problem = {}, set(), None
        for fid in flows:
            par, case = root(pid, fid)
            if par == "LOOP":
                problem = "U4"
                break
            if par is None or par not in g.pages:
                problem = "U1"
                break
            if vd._platform_key(g.pages[par].get("platform")) != plat:
                problem = "U3"
                break
            parent_of[fid] = par
            cases.add(case)
        if problem:
            unresolved.append({**info, "reason": problem, "why": UNRESOLVED[problem], "flows": [
                {"id": f, "name": g.flows[f].get("name"),
                 "candidates": sorted(g.pages[s].get("name") for s in g.pages_of_flow[f] if s != pid and s not in overlays)}
                for f in flows]})
            continue
        parents = sorted(set(parent_of.values()))
        if len(parents) > 1:
            cases.add("M1")

        # flows: the parent takes the overlay's place
        add_flow = collections.defaultdict(list)
        for fid, par in parent_of.items():
            if fid in g.flows_of.get(par, set()):
                cases.add("F1")
            else:
                add_flow[par].append(fid)
                cases.add("F3" if g.pages_of_flow[fid] <= {pid} | overlays else "F2")

        # steps: each goes to the parent of the flow that holds it
        add_step = collections.defaultdict(list)
        step_place = {}
        for sid in as_list(page.get("stepIds")):
            targets = sorted({parent_of[f] for f in flows if sid in as_list(g.flows[f].get("stepIds"))})
            case = "S2"
            if not targets:
                scen = (g.steps.get(sid) or {}).get("scenarioId")
                targets = sorted({parent_of[f] for f in flows if scen and g.scenario_of_flow(f) == scen})
                case = "S3"
            if not targets:
                targets, case = parents, ("S4" if len(parents) > 1 else "S5")
            if not targets:
                problem = "U5"
                break
            step_place[sid] = targets
            for par in targets:
                if sid in as_list(g.pages[par].get("stepIds")):
                    cases.add("S1")
                else:
                    add_step[par].append(sid)
                    cases.add(case)
        if problem:
            unresolved.append({**info, "reason": problem, "why": UNRESOLVED[problem]})
            continue

        # components: the overlay becomes a component on its parent(s)
        comps = g.comps_of.get(pid, [])
        templates = [c for c in comps if c.get("type") == "TEMPLATE"]
        organisms = [c for c in comps if c.get("type") == "ORGANISM"]
        others = [c for c in comps if c.get("type") != "TEMPLATE"]
        if templates:
            cases.add("C7")
        same_name = [c for c in g.comp_by_name.get(norm(page.get("name")), [])
                     if vd._platform_key(c.get("platform")) == plat]
        target, create = None, None
        if same_name:
            target = same_name[0]
            cases.add("C3")
        elif len(organisms) == 1:
            target = organisms[0]
            cases.add("C1")
        elif not organisms:
            create = {"name": page.get("name"), "type": "ORGANISM", "platform": page.get("platform"),
                      "description": page.get("description") or f"{page.get('name')}, opened from "
                                     + ", ".join(g.pages[p].get("name") for p in parents) + ".",
                      "supportingComponents": sorted({c.get("name") for c in others if c.get("name")})}
            cases.add("C2")
        else:
            cases.add("C4")
        actions = as_list(page.get("actionIds"))

        ops, refs = [], {}
        for par in parents:   # parent page: new flows + new steps (update only ever adds links)
            links = []
            if add_flow.get(par):
                links.append({"label": "Flow", "refs": sorted(add_flow[par])})
            if add_step.get(par):
                links.append({"label": "Step", "refs": sorted(set(add_step[par]))})
            if links:
                ops.append({"op": "update", "label": "Page", "ref": par, "links": links})
        if create:
            refs["overlay"] = f"ov-{pid}"     # unique, so several pages can share one batch
            op = {"op": "create", "label": "Component", "ref": refs["overlay"], "ifExists": "reuse",
                  "set": {k: v for k, v in create.items() if v not in (None, "", [])},
                  "links": [{"label": "Page", "refs": parents}]}
            if actions:
                op["links"].append({"label": "Action", "refs": actions})
                cases.add("A1")
            if page.get("citationRefs"):
                op["citationRefs"] = as_list(page.get("citationRefs"))
            ops.append(op)
        moved = []
        for c in others:
            on = set(as_list(c.get("pageIds")))
            missing = [p for p in parents if p not in on]
            if not missing:
                cases.add("C5")
                continue
            op = {"op": "move", "label": "Component", "ref": c["id"],
                  "links": [{"label": "Page", "refs": missing}], "unlink": [{"label": "Page", "refs": [pid]}]}
            moved.append(c["id"])
            cases.add("C6")
            ops.append(op)
        if target is not None:
            links = [{"label": "Page", "refs": [p for p in parents if p not in as_list(target.get("pageIds"))]}]
            links = [x for x in links if x["refs"]]
            new_actions = [x for x in actions if x not in as_list(target.get("actionIds"))]
            if new_actions:
                links.append({"label": "Action", "refs": new_actions})
                cases.add("A1")
            if links and target["id"] not in moved:
                ops.append({"op": "update", "label": "Component", "ref": target["id"], "links": links})
            elif new_actions:   # moved above: add the actions on their own
                ops.append({"op": "update", "label": "Component", "ref": target["id"],
                            "links": [{"label": "Action", "refs": new_actions}]})
        elif organisms and actions:
            big = max(organisms, key=lambda c: len(as_list(c.get("actionIds"))))
            new_actions = [x for x in actions if x not in as_list(big.get("actionIds"))]
            if new_actions:
                ops.append({"op": "update", "label": "Component", "ref": big["id"],
                            "links": [{"label": "Action", "refs": new_actions}]})
                cases.add("A2")
        ops.append({"op": "delete", "label": "Page", "ref": pid})

        review = []
        if any(PANELISH.search(g.pages[p].get("name") or "") for p in parents):
            review.append("R1")
        if "S4" in cases:
            review.append("R2")
        if "A2" in cases:
            review.append("R3")
        if len(parents) > 3:
            review.append("R4")
        if found[pid]["confidence"] == "medium" and cases & {"P4", "P5"} and not cases & {"P1", "P2", "P3"}:
            review.append("R5")
        repairs.append({**info, "review": review,
                        "parents": [{"id": p, "name": g.pages[p].get("name")} for p in parents],
                        "parentByFlow": {f: p for f, p in parent_of.items()},
                        "cases": sorted(cases), "steps": step_place, "actions": actions,
                        "components": {"moved": moved, "templatesLeft": [c["id"] for c in templates],
                                       "overlayComponent": target["id"] if target else ("new" if create else None)},
                        "ops": ops})

    # scenarios before / after: which pages each scenario's steps sit on
    scen = collections.defaultdict(lambda: {"before": set(), "after": set()})
    removed = {r["id"]: r for r in repairs}
    for pid, p in g.pages.items():
        for sid in as_list(p.get("stepIds")):
            s = (g.steps.get(sid) or {}).get("scenarioId") or "?"
            scen[s]["before"].add(p.get("name"))
            if pid not in removed:
                scen[s]["after"].add(p.get("name"))
    for r in repairs:
        for sid, targets in r["steps"].items():
            s = (g.steps.get(sid) or {}).get("scenarioId") or "?"
            scen[s]["after"].update(g.pages[t].get("name") for t in targets)
    touched = {(g.steps.get(sid) or {}).get("scenarioId") or "?" for r in repairs for sid in r["steps"]}
    scenarios = [{"id": s, "name": (g.scenarios.get(s) or {}).get("scenario") or (g.scenarios.get(s) or {}).get("name"),
                  "before": sorted(x for x in scen[s]["before"] if x), "after": sorted(x for x in scen[s]["after"] if x)}
                 for s in sorted(touched)]

    repairs.sort(key=lambda r: (not r["review"], (r["name"] or "").lower()))
    os.makedirs(os.path.join(a.out, "ops"), exist_ok=True)
    size = max(1, a.pages_per_batch)
    for n, start in enumerate(range(0, len(repairs), size), 1):
        group = repairs[start:start + size]
        name = f"ops/{n:03d}-{slug(group[0]['name'])}" + (f"-and-{len(group) - 1}-more" if len(group) > 1 else "") + ".json"
        for r in group:
            r["batch"] = name
        with open(os.path.join(a.out, name), "w", encoding="utf-8") as f:
            json.dump({"nodes": [op for r in group for op in r["ops"]]}, f, indent=1, ensure_ascii=False)

    # The backend's Page delete prunes EVERY Component of the project that no Page or Component contains — not only
    # the deleted page's children. Components already orphaned before this run disappear with the first delete.
    already_orphan = sorted((c.get("name") or c["id"]) for c in g.comps.values()
                            if not as_list(c.get("pageIds")) and not c.get("parentComponentId"))
    case_count = collections.Counter(c for r in repairs for c in r["cases"])
    summary = {"pages": len(g.pages), "overlayPages": len(overlays), "routeExempt": exempt, "kept": len(keep),
               "ready": len(repairs), "unresolved": len(unresolved),
               "unresolvedBy": dict(collections.Counter(u["reason"] for u in unresolved)),
               "cases": {k: case_count[k] for k in CASES if case_count[k]}, "scenariosTouched": len(scenarios),
               "review": dict(collections.Counter(x for r in repairs for x in r["review"])),
               "batches": len({r["batch"] for r in repairs}),
               "orphanComponentsBackendWillPrune": len(already_orphan)}
    out = {"summary": summary, "caseLegend": {**CASES, **UNRESOLVED, **REVIEW}, "repairs": repairs, "unresolved": unresolved,
           "scenarios": scenarios, "orphanComponents": already_orphan}
    with open(os.path.join(a.out, "plan.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)
    with open(os.path.join(a.out, "unresolved.json"), "w", encoding="utf-8") as f:
        json.dump(unresolved, f, indent=1, ensure_ascii=False)
    with open(os.path.join(a.out, "plan.md"), "w", encoding="utf-8") as f:
        f.write(render(out))
    print(json.dumps(summary))


def render(p):
    s, lines = p["summary"], []
    lines += ["# Overlay page repair plan", "",
              f"{s['overlayPages']} overlay pages of {s['pages']} · ready {s['ready']} · unresolved {s['unresolved']} "
              f"{s['unresolvedBy'] or ''} · scenarios touched {s['scenariosTouched']}", "", "## Cases", "",
              "| Code | Pages | Meaning |", "|---|---|---|"]
    lines += [f"| {k} | {v} | {p['caseLegend'][k]} |" for k, v in s["cases"].items()]
    if s.get("orphanComponentsBackendWillPrune"):
        lines += ["", f"## ⚠ {s['orphanComponentsBackendWillPrune']} components are already on no page",
                  "", "The backend deletes every such component of the project on the first Page delete of this run "
                  "(not only the repaired pages' children). Re-link the ones to keep, or accept their removal, before "
                  "writing: " + ", ".join(p.get("orphanComponents", [])[:30])
                  + (" …" if len(p.get("orphanComponents", [])) > 30 else "")]
    if s.get("review"):
        lines += ["", "## Review before writing", "", "| Code | Pages | Why |", "|---|---|---|"]
        lines += [f"| {k} | {v} | {p['caseLegend'][k]} |" for k, v in sorted(s["review"].items())]
    lines += ["", "## Ready (pages to review first)", "", "| Overlay page | → Parent(s) | Steps | Cases | Review | Batch |",
              "|---|---|---|---|---|---|"]
    lines += [f"| {r['name']} ({r['confidence']}) | {', '.join(x['name'] for x in r['parents'])} | {len(r['steps'])} | "
              f"{' '.join(r['cases'])} | {' '.join(r['review'])} | {r['batch']} |" for r in p["repairs"]]
    lines += ["", "## Unresolved (not written — give a parent in parents.json, mark as a real screen in keep.json, "
              "or re-generate the scenario)", "", "| Overlay page | Reason | Candidates per flow |", "|---|---|---|"]
    for u in p["unresolved"]:
        cands = "; ".join(f"{f['name']}: {', '.join(f['candidates']) or '—'}" for f in u.get("flows", []))
        lines.append(f"| {u['name']} | {u['reason']} {u['why']} | {cands} |")
    lines += ["", "## Scenarios before → after (pages their steps sit on)", "", "| Scenario | Before | After |",
              "|---|---|---|"]
    lines += [f"| {x['name'] or x['id']} | {', '.join(x['before'])} | {', '.join(x['after'])} |" for x in p["scenarios"]]
    return "\n".join(lines) + "\n"


def verify(a):
    before, after = Graph(a.before), Graph(a.after)
    p = load(a.plan)
    problems = []
    for r in p["repairs"]:
        if r["id"] in after.pages:
            if r["id"] in before.pages:
                problems.append({"page": r["name"], "issue": "overlay page still present (batch not written?)"})
            continue
        for fid, par in r["parentByFlow"].items():
            if fid in after.flows and fid not in after.flows_of.get(par, set()):
                problems.append({"page": r["name"], "issue": f"parent {par} not on flow {fid}"})
        for sid, targets in r["steps"].items():
            for par in targets:
                if par in after.pages and sid not in as_list(after.pages[par].get("stepIds")):
                    problems.append({"page": r["name"], "issue": f"step {sid} not on parent {par}"})
        for cid in r["components"]["moved"]:
            c = after.comps.get(cid)
            if c is None:
                problems.append({"page": r["name"], "issue": f"moved component {cid} is gone"})
            elif not set(as_list(c.get("pageIds"))) & {x["id"] for x in r["parents"]}:
                problems.append({"page": r["name"], "issue": f"component {cid} not on a parent"})
        if r["actions"]:
            linked = {x for c in after.comps.values() for x in as_list(c.get("actionIds"))}
            lost = [x for x in r["actions"] if x not in linked]
            if lost:
                problems.append({"page": r["name"], "issue": f"actions linked to no component: {lost[:5]}"})
    for fid in {f for r in p["repairs"] for f in r["parentByFlow"]}:
        if fid in after.flows and not after.pages_of_flow.get(fid):
            problems.append({"flow": fid, "issue": "flow has no page"})
    lost_steps = []   # every step a page held before is still on a page
    on_before = {s for pg in before.pages.values() for s in as_list(pg.get("stepIds"))}
    on_after = {s for pg in after.pages.values() for s in as_list(pg.get("stepIds"))}
    for sid in sorted(on_before - on_after):
        if sid in after.steps or not after.steps:
            lost_steps.append(sid)
    if lost_steps:
        problems.append({"issue": "steps on a page before, on none after", "steps": lost_steps[:30],
                         "count": len(lost_steps)})
    orphans = [c["name"] for c in after.comps.values() if not as_list(c.get("pageIds")) and c.get("type") != "TEMPLATE"
               and not c.get("parentComponentId")]
    before_orphans = {c["name"] for c in before.comps.values() if not as_list(c.get("pageIds"))}
    new_orphans = sorted(set(orphans) - before_orphans)
    if new_orphans:
        problems.append({"issue": "components on no page after the repair", "components": new_orphans[:30]})
    print(json.dumps({"ok": not problems, "checked": len(p["repairs"]), "problems": problems}, indent=1))
    sys.exit(0 if not problems else 1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    pl = sub.add_parser("plan")
    pl.add_argument("--index", required=True)
    pl.add_argument("--out", required=True)
    pl.add_argument("--page-registry")
    pl.add_argument("--component-registry")
    pl.add_argument("--parents")
    pl.add_argument("--keep")
    pl.add_argument("--min-confidence", choices=["high", "medium"], default="medium")
    pl.add_argument("--pages-per-batch", type=int, default=1,
                    help="overlay pages per sync-nodes request (one transaction each); default 1")
    ve = sub.add_parser("verify")
    ve.add_argument("--before", required=True)
    ve.add_argument("--after", required=True)
    ve.add_argument("--plan", required=True)
    a = ap.parse_args()
    plan(a) if a.cmd == "plan" else verify(a)


if __name__ == "__main__":
    main()
