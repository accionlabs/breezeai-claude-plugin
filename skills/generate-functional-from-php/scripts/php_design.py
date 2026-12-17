#!/usr/bin/env python3
"""Design graph (UserJourney -> Flow -> Page -> Component) for a metadata-driven PHP monolith, without an agent per outcome.

  php_design.py build <functional dir> --repo-root DIR --repo-name NAME --out DIR [--exclude FILE] [--pages FILE]
  php_design.py ids   <out dir> --project UUID [--api-base URL]      live scenario / step / action ids -> ids.json
  php_design.py write <out dir> --project UUID [--api-base URL] [--only SLUG,..]   one sync-nodes write per outcome

Screens in this stack are fixed by `module + action`, and every step of the *_human.json payloads says which screen it
is on (its REST url, or the view metadata / template it cites). So pages are named once for the whole application:
  module=M&action=index -> "<M> List", DetailView -> "<M> Detail", EditView -> "<M> Form", any other screen -> its action.
Organisms are the sections of a page (search form, list table, edit / detail panels, subpanels, action bar); atoms are
the framework's field widgets (include/SugarFields). Approximation to report: one flow per scenario (alternative paths
inside one screen are not split).
Dialogs and popups have a URL in this stack too, but open over a page: they become an organism of that page, never a page.
--pages: project file that corrects the derived screens, {"Module.action": "Page Name" | ["Page Name", "FORM"] |
["Dialog Name", "OVERLAY", "Page that opens it"] | null}
(lower case keys; null = the request has no screen of its own, the step stays on the screen before it;
"outcome:<name>": ["Page", "TYPE"] for an outcome none of whose steps name a screen).
`build` is offline; it writes existingpages.json and design_<slug>.json. --exclude: scenario names, one per line.
"""
import argparse
import collections
import glob
import http.client
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from php_framework_routes import noun_of, singulars  # noqa: E402

SYNC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../shared/sync/sync_nodes.py")
sys.path.insert(0, os.path.dirname(SYNC))
import sync_nodes  # noqa: E402,F401  (its connect handling: short window per address, several rounds)
NOT_SCREEN = re.compile(r"^(get|set|save|check|add|apply|update|refresh|retrieve|delete|remove|export|mark|send|move|run|reset|"
                        r"create_|import(?!v)|dynamicaction|download|log(?!view|in)|redirect|deploy|install_|authenticate|"
                        r"subpanel(?!viewer)|emailuiajax|jsonserver|massupdate|geocod|\{)|save$|delete$|commit$|ajax$", re.I)
PUBLIC_SCREENS = {"responseentrypoint": "Event Response", "acceptdecline": "Invitation Response", "changenewpassword": "Set New Password",
                  "survey": "Survey Response Page", "surveythanks": "Survey Thank You", "removeme": "Unsubscribe",
                  "confirmoptin": "Opt-in Confirmation", "reschedule": ("Reschedule Call Dialog", "OVERLAY"), "generatepassword": None}
OVERLAY_ACTIONS = {"popup": "Selection Popup", "quickcreate": "Quick Create Dialog", "quickedit": "Quick Edit Dialog"}
ADMIN = {"Administration", "Configurator", "ModuleBuilder", "Home", "MergeRecords", "Connectors", "UpgradeWizard"}
FIELD = re.compile(r"^(Enter|Select|Choose|Indicate|Provide|Specify|Set|Upload|Map|Change)\b")
WIDGETS = [  # (pattern over the field type, class directory under include/SugarFields/Fields)
    (r"multi", "Multienum"), (r"radio", "Radioenum"), (r"dynamicenum", "Dynamicenum"), (r"relate|lookup|user|parent|autocomplete", "Relate"),
    (r"bool|yes/no|checkbox", "Bool"), (r"enum|select|choice|list|folder", "Enum"), (r"datetime", "Datetimecombo"), (r"^time|hour", "Time"),
    (r"date", "Datetime"), (r"currency", "Currency"), (r"password", "Password"), (r"phone", "Phone"), (r"url|web address", "URL"),
    (r"image", "Image"), (r"file", "File"), (r"rich|html|wysiwyg", "Wysiwyg"), (r"float|decimal", "Float"), (r"int|number", "Int"),
    (r"longtext|text ?area|^text$", "Text")]
KIND_OF = {"List": "LIST", "Detail": "DETAIL", "Form": "FORM"}
TEMPLATES = {"FORM": ("FormPageLayout", "FLEX"), "LIST": ("ListPageLayout", "FLEX"), "DETAIL": ("DetailPageLayout", "FLEX"),
             "DASHBOARD": ("DashboardLayout", "GRID")}


def title(s):
    s = re.sub(r"OAuth", "Oauth", s)
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", s.replace("_", " ").replace("-", " "))
    s = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", s)
    return " ".join(w if w.isupper() else w[:1].upper() + w[1:] for w in s.split()).replace("Oauth", "OAuth")


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


class Pages:
    def __init__(self, root, repo, fixed):
        self.fixed = fixed
        self.names, self.root, self.repo = singulars(root), root, repo
        self.reg = {}
        self.overlays = {}   # dialogs and popups: components of the page that opens them, never pages

    def noun(self, module):
        return title(noun_of(module, self.names))

    def page(self, name, kind, file=None, route=None, module=None):
        p = (self.overlays if kind == "OVERLAY" else self.reg).setdefault(name, {"name": name, "kind": kind, "files": [], "routes": [], "module": module,
                                       "personas": set(), "fields": 0, "reviews": 0})
        if file and file not in p["files"]:
            p["files"].append(file)
        if route and route not in p["routes"]:
            p["routes"].append(route)
        return p

    def from_url(self, url, file):
        q = {k.lower(): v for k, v in urllib.parse.parse_qsl(url.partition("?")[2].split("#")[0])}
        ep, mod, act = q.get("entrypoint"), q.get("module"), q.get("action")
        if ep:
            name = PUBLIC_SCREENS.get(ep.lower())
            name, kind = name if isinstance(name, tuple) else (name, "custom")
            return self.page(name, kind, file, f"index.php?entryPoint={ep}") if name else None
        if url.startswith("install.php"):
            return self.page("Installation Wizard", "FORM", file, "install.php")
        if not mod or not act or not re.match(r"^\w+$", mod):
            return None
        a, route = act.lower(), f"index.php?module={mod}&action={act}"
        if f"{mod}.{act}".lower() in self.fixed:
            fix = self.fixed[f"{mod}.{act}".lower()]
            if fix is None:
                return None
            name, kind, *host = (fix, "custom") if isinstance(fix, str) else fix
            p = self.page(name, kind, file, route, mod)
            p["host"] = host[0] if host else None
            return p
        if mod == "Home" and a in ("index", "dynamicaction"):
            return self.page("Home Dashboard", "DASHBOARD", file, "index.php?module=Home&action=index", mod)
        if a in ("index", "listview"):
            return self.page(f"{self.noun(mod)} List", "LIST", file, route, mod)
        if a in ("detailview", "subpanelviewer"):
            return self.page(f"{self.noun(mod)} Detail", "DETAIL", file, f"index.php?module={mod}&action=DetailView", mod)
        if a == "editview":
            return self.page(f"{self.noun(mod)} Form", "FORM", file, route, mod)
        if a in OVERLAY_ACTIONS:
            return self.page(f"{self.noun(mod)} {OVERLAY_ACTIONS[a]}", "OVERLAY", file, route, mod)
        if NOT_SCREEN.search(act):
            return None
        name, noun = title(act), self.noun(mod)
        if mod not in ADMIN and not set(noun.lower().split()) & set(name.lower().split()):
            name = f"{noun} {name}"
        return self.page(name, "custom", file, route, mod)

    def from_file(self, path):
        m = re.match(r"modules/(\w+)/metadata/(\w+?)defs\.php$", path or "")
        kind = {"listview": "index", "search": "index", "detailview": "DetailView", "subpanel": "DetailView", "editview": "EditView"}.get(m.group(2)) if m else None
        return self.from_url(f"index.php?module={m.group(1)}&action={kind}", path) if kind else None


def widget(action, desc):
    m = re.search(r"(?:^|; )type: ([^;.]+)", desc or "")
    if m:
        for pat, w in WIDGETS:
            if re.search(pat, m.group(1).strip(), re.I):
                return "SugarField" + w
        return "SugarFieldBase"
    if FIELD.match(action):
        return "SugarFieldBase"
    return "Link" if re.match(r"^(Request|Open|Review|Follow|Show|Download)\b", action) else "Button"


def section(page, step, action):
    """Organism (name, what it is) of one action on a page."""
    name = page["name"]
    base = re.sub(r" (List|Detail|Form)$", "", name) if page["kind"] != "custom" else name
    if page["kind"] == "LIST":
        if re.match(r"^(Filter|Search)\b", action) or re.search(r"\b(narrow|filter|search)\b", step, re.I):
            return f"{base} Search Form", "search criteria above the list"
        return f"{base} List Table", "rows found, with their columns and row actions"
    if page["kind"] == "DETAIL":
        m = re.match(r"^Work with related (.+)$", step)
        if m:
            return f"{base} {title(m.group(1))} Subpanel", "related records with their add and link choices"
        m = re.match(r"^Review (.+?) details$", step)
        if m and action.startswith("Review"):
            return f"{base} {title(m.group(1))} Detail Panel", "read-only field group"
        return (f"{base} Detail View", "the record's values") if action.startswith("Review") else (f"{base} Detail Actions", "actions offered on the record")
    if page["kind"] == "FORM":
        m = re.match(r"^Provide (.+?) details$", step)
        if m and FIELD.match(action):
            return f"{base} {title(m.group(1))} Edit Panel", "editable field group"
        return (f"{base} Edit Form", "editable values") if FIELD.match(action) or action.startswith("Review") else (f"{base} Form Buttons", "save, cancel and other form actions")
    return f"{name} - {title(step)}", "section of the screen"


def build(a):
    skip = {x.strip().lower() for x in open(a.exclude, encoding="utf-8")} if a.exclude else set()
    P = Pages(a.repo_root, a.repo_name, {k.lower(): v for k, v in json.load(open(a.pages, encoding="utf-8")).items()} if a.pages else {})
    work = []
    for f in sorted(glob.glob(os.path.join(a.source, "*_human.json"))):
        ep = os.path.basename(f)[:-len("_human.json")]
        for per in json.load(open(f, encoding="utf-8"))["payload"]["personas"]:
            for o in per["outcomes"]:
                scen = []
                for s in o["scenarios"]:
                    if s["scenario"].lower() in skip:
                        continue
                    steps, cur = [], None
                    for t in s["steps"]:
                        files = [c["reference"].split("/", 1)[1] for c in t.get("citations") or [] if "/" in c["reference"]]
                        pg, over = None, {}   # over: action -> the dialog it happens in
                        for x in t["actions"]:
                            cf = [c["reference"].split("/", 1)[1] for c in x.get("citations") or [] if "/" in c["reference"]]
                            for api in x.get("apis") or []:
                                if (api.get("type") or "").upper() == "REST":
                                    hit = P.from_url(api.get("url") or "", (cf or files or [None])[0])
                                    if hit and hit["kind"] == "OVERLAY":
                                        over.setdefault(x["action"], hit)
                                    else:
                                        pg = pg or hit
                        if over and not pg:   # the whole step happens in the dialog, on the page already open
                            over = {x["action"]: over.get(x["action"]) or next(iter(over.values())) for x in t["actions"]}
                            host = next((d["host"] for d in over.values() if d.get("host")), None)
                            pg = P.page(host, KIND_OF.get(host.rsplit(" ", 1)[-1], "custom")) if host else cur
                        for p in files:
                            pg = pg or P.from_file(p)
                        cur = pg or cur
                        steps.append([t, cur, over])
                    first = next((p for _, p, _ in steps if p), None)
                    scen.append((s, steps, first))
                # a scenario whose steps name no screen happens on the outcome's main screen
                main = collections.Counter(p["name"] for _, st, _ in scen for _, p, _ in st if p).most_common(1)
                fix = P.fixed.get("outcome:" + o["outcome"].lower())
                default = P.reg[main[0][0]] if main else P.page(*fix) if fix else P.page(f"{title(re.sub('^Manage ', '', o['outcome']))} Screen", "custom")
                for s, steps, first in scen:
                    for st in steps:
                        st[1] = st[1] or first or default
                        st[1]["personas"].add(per["persona"])
                        for x in st[0]["actions"]:
                            st[1]["fields" if FIELD.match(x["action"]) else "reviews"] += 1
                            for c in x.get("citations") or []:
                                if not st[1]["files"] and "/" in c["reference"]:
                                    st[1]["files"].append(c["reference"].split("/", 1)[1])
                work.append((ep, per["persona"], o, scen))

    def cite(*files):
        return [{"type": "code", "name": f.rsplit("/", 1)[-1], "reference": f"{a.repo_name}/{f}"} for f in dict.fromkeys(files) if f]

    def ptype(p):
        if p["kind"] != "custom":
            return p["kind"]
        if re.search(r"\b(Form|Wizard|Settings|Config|Login|Password|Edit|Create|Step ?\d)\b", p["name"]):
            return "FORM"
        return "LIST" if re.search(r"\b(List|History|Log|Index)\b", p["name"]) else "FORM" if p["fields"] >= p["reviews"] and p["fields"] else "DETAIL"

    def exists(*cands):
        return next((c for c in cands if os.path.exists(os.path.join(a.repo_root, c))), None)

    nav = exists("themes/SuiteP/tpls/_headerModuleList.tpl", "themes/SuiteP/tpls/header.tpl")
    foot = exists("themes/SuiteP/tpls/footer.tpl")
    button = exists("include/Smarty/plugins/function.sugar_button.php")

    def atom(n, plat):
        d = {"Button": ("Starts an action on the screen.", button), "Link": ("Opens a record, list or file.", nav)}.get(n)
        if not d:
            w = n[len("SugarField"):]
            d = (f"Field widget that shows and edits a {title(w).lower()} value.", exists(f"include/SugarFields/Fields/{w}/{n}.php", f"include/SugarFields/Fields/{w}/EditView.tpl"))
        return {"name": n, "platform": plat, "type": "ATOM", "description": d[0], "supportingComponents": [], "citations": cite(d[1])}

    os.makedirs(a.out, exist_ok=True)
    flows, used, stats = set(), set(), collections.Counter()
    for ep, persona, o, scen in work:
        plat = o.get("platform") or "default"
        ujs = []
        for s, steps, _ in scen:
            pages, order = {}, []
            for t, p, over in steps:
                if p["name"] not in pages:
                    order.append(p)
                    pages[p["name"]] = {"steps": [], "orgs": {}}
                slot = pages[p["name"]]
                slot["steps"].append(t["step"])
                for x in t["actions"]:
                    dlg = over.get(x["action"])
                    n, what = (dlg["name"], "opens over the page") if dlg else section(p, t["step"], x["action"])
                    org = slot["orgs"].setdefault(n, {"what": what, "actions": [], "atoms": [], "files": []})
                    org["actions"].append([t["step"], x["action"]])
                    w = widget(x["action"], x.get("description"))
                    if w not in org["atoms"]:
                        org["atoms"].append(w)
                    org["files"] += [c["reference"].split("/", 1)[1] for c in x.get("citations") or [] if "/" in c["reference"]]
            out_pages = []
            for p in order:
                slot, pt = pages[p["name"]], ptype(p)
                tpl, layout = TEMPLATES[pt]
                comps, atoms = [], ["Link", "Button"]
                for n, org in slot["orgs"].items():
                    sup = org["atoms"] + [x for x in ("Button", "Link") if x not in org["atoms"]][:max(0, 2 - len(org["atoms"]))]
                    atoms += [x for x in sup if x not in atoms]
                    comps.append({"name": n, "platform": plat, "type": "ORGANISM", "description": f"{p['name']}: {org['what']}.",
                                  "actionIds": org["actions"], "supportingComponents": sup, "citations": cite(*org["files"][:40])[:3]})
                shell = [{"name": "Main Navigation Bar", "platform": plat, "type": "ORGANISM", "description": "Module menu, quick create, search and user menu at the top of signed-in screens.",
                          "supportingComponents": ["Link", "Button"], "citations": cite(nav)},
                         {"name": "Page Footer", "platform": plat, "type": "ORGANISM", "description": "Footer with notices and links.",
                          "supportingComponents": ["Link", "Button"], "citations": cite(foot)}]
                top = {"name": tpl, "platform": plat, "type": "TEMPLATE", "layoutType": layout, "description": f"Layout of {pt.lower()} screens: navigation, content sections, footer.",
                       "supportingComponents": ["Main Navigation Bar", "Page Footer"], "citations": cite(nav)}
                route = f" ({p['routes'][0]})" if p["routes"] else ""
                out_pages.append({"name": p["name"], "platform": plat, "pageType": pt, "requiresAuth": p["personas"] != {"Public Visitor"},
                                  "allowedRoles": sorted(p["personas"]), "description": f"{p['name']} screen{route}.", "stepIds": slot["steps"],
                                  "citations": cite(*p["files"][:3]), "components": [top, *shell, *comps, *[atom(x, plat) for x in atoms]]})
                stats[p["name"]] += 1
            fname = s["scenario"]
            if fname.lower() in flows:
                fname = f"{s['scenario']} ({o['outcome']}, {persona})"
            flows.add(fname.lower())
            files = [c["reference"].split("/", 1)[1] for c in s.get("citations") or [] if "/" in c["reference"]]
            ujs.append({"name": s["scenario"], "platform": plat, "description": s.get("description") or s["scenario"], "scenarioId": s["scenario"],
                        "citations": cite(*files[:3]), "flows": [{"name": fname, "platform": plat, "modality": "WEB",
                        "description": "Screens in order: " + " > ".join(p["name"] for p in order) + ".", "stepIds": [t["step"] for t, _, _ in steps], "pages": out_pages}]})
        if ujs:
            name = slug(ep) if slug(ep) not in used else slug(f"{ep} {persona} {o['outcome']}")   # an entry point may hold several outcomes
            used.add(name)
            json.dump({"ep": ep, "persona": persona, "outcome": o["outcome"], "platform": plat, "payload": {"userJourneys": ujs}},
                      open(os.path.join(a.out, f"design_{name}.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    reg = {f"{p['name']}|{ptype(p)}|WEB": {"id": None, "name": p["name"], "pageType": ptype(p), "modality": "WEB", "kind": "route", "routes": p["routes"],
           "roles": sorted(p["personas"]), "sourceFile": (p["files"] or [None])[0], "citations": cite(*p["files"][:3]), "scenarios": stats[p["name"]]}
           for p in P.reg.values() if stats[p["name"]]}
    json.dump(reg, open(os.path.join(a.out, "existingpages.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print(json.dumps({"outcomes": len(work), "journeys": len(flows), "pages": len(reg), "types": collections.Counter(v["pageType"] for v in reg.values())}))


def reader(a):
    """GET over one kept-open connection: a run makes about a hundred reads, and opening a connection can be slow."""
    c = json.load(open(".breeze.json")) if os.path.exists(".breeze.json") else {}
    key = os.environ.get("BREEZE_API_KEY") or c.get("apiKey")
    base = urllib.parse.urlsplit(a.api_base or c.get("apiBase") or "https://isometric-backend.accionbreeze.com")
    kind = http.client.HTTPConnection if base.scheme == "http" else http.client.HTTPSConnection
    held = {"conn": None}

    def get(path, **q):
        url = f"{base.path.rstrip('/')}{path}?{urllib.parse.urlencode(q)}"
        for i in range(6):
            try:
                held["conn"] = held["conn"] or kind(base.netloc, timeout=120)
                held["conn"].request("GET", url, headers={"api-key": key})
                r = held["conn"].getresponse()
                body = r.read()
                if r.status == 200:
                    return json.loads(body)
                err = f"HTTP {r.status}"
            except (OSError, http.client.HTTPException, ValueError) as e:
                err = str(e) or type(e).__name__
            held["conn"] = None
            if err in ("HTTP 401", "HTTP 403", "HTTP 404"):
                break
            time.sleep(2 * (i + 1))
        raise SystemExit(f"GET {path} failed: {err}")

    def rows(label, graph="functional-graph"):
        out, page = {}, 1
        while True:
            d = get(f"/{graph}/{a.project}/{label}", page=page, limit=500)
            out.update((n["id"], n) for n in d.get("data", []))
            if not d.get("data") or page * 500 >= d.get("total", 0):
                if len(out) < d.get("total", 0):
                    print(f"warning: {label}: read {len(out)} of {d['total']}", file=sys.stderr)
                return out
            page += 1
    return rows


def ids(a):
    """<out>/ids.json: persona | outcome | scenario -> {id, steps: {step: {id, actions: {action: id}}}} (all lower case)"""
    rows = reader(a)
    low = lambda n, k: (n.get(k) or n.get("name") or "").strip().lower()
    P, O, S, T, A = (rows(x) for x in ("Persona", "Outcome", "Scenario", "Step", "Action"))
    tree, steps = {}, {}
    for s in S.values():
        o = O.get(s.get("outcomeId")) or {}
        e = {"id": s["id"], "name": s["scenario"], "steps": {}}
        tree["|".join((low(P.get(o.get("personaId")) or {}, "persona"), low(o, "outcome"), low(s, "scenario")))] = e
        steps[s["id"]] = e["steps"]
    at = {}
    for t in T.values():
        if t.get("scenarioId") in steps:
            at[t["id"]] = steps[t["scenarioId"]].setdefault(low(t, "step"), {"id": t["id"], "actions": {}})["actions"]
    for x in A.values():
        if x.get("stepId") in at:
            at[x["stepId"]][low(x, "action")] = x["id"]
    json.dump(tree, open(os.path.join(a.source, "ids.json"), "w", encoding="utf-8"), ensure_ascii=False)
    missing = []
    for f in sorted(glob.glob(os.path.join(a.source, "design_*.json"))):
        d = json.load(open(f, encoding="utf-8"))
        missing += [k for u in d["payload"]["userJourneys"] if (k := f"{d['persona']}|{d['outcome']}|{u['scenarioId'].strip()}".lower()) not in tree]
    print(json.dumps({"scenarios": len(S), "steps": len(T), "actions": len(A), "actionsPlaced": sum(len(t["actions"]) for e in tree.values() for t in e["steps"].values()),
                      "journeysWithoutScenario": missing}, ensure_ascii=False))


def write(a):
    tree = json.load(open(os.path.join(a.source, "ids.json"), encoding="utf-8"))
    only, bad = set(filter(None, (a.only or "").split(","))), 0
    for f in sorted(glob.glob(os.path.join(a.source, "design_*.json"))):
        sl = os.path.basename(f)[7:-5]
        done = os.path.join(a.source, "written", sl + ".json")
        if (only and sl not in only) or (not only and os.path.exists(done)):
            continue
        d = json.load(open(f, encoding="utf-8"))
        lost = []
        for u in list(d["payload"]["userJourneys"]):
            e = tree.get(f"{d['persona']}|{d['outcome']}|{u['scenarioId'].strip()}".lower())
            if not e:
                lost.append(f"scenario {u['name']}")
                d["payload"]["userJourneys"].remove(u)
                continue
            u["scenarioId"] = e["id"]
            sid = lambda n: (e["steps"].get(n.strip().lower()) or {}).get("id")
            for fl in u["flows"]:
                lost += [f"step {x}" for x in fl["stepIds"] if not sid(x)]
                fl["stepIds"] = list(dict.fromkeys(filter(None, map(sid, fl["stepIds"]))))
                for p in fl["pages"]:
                    p["stepIds"] = list(dict.fromkeys(filter(None, map(sid, p["stepIds"]))))
                    for c in p["components"]:
                        if c.get("actionIds"):
                            pairs = [((e["steps"].get(s.strip().lower()) or {}).get("actions", {}).get(x.strip().lower()), x) for s, x in c["actionIds"]]
                            lost += [f"action {x}" for i, x in pairs if not i]
                            c["actionIds"] = list(dict.fromkeys(i for i, _ in pairs if i))
        tmp = os.path.join(a.source, f".sync_{sl}.json")
        json.dump(d["payload"], open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
        cmd = [sys.executable, SYNC, "design", tmp, "--project", a.project] + (["--api-base", a.api_base] if a.api_base else [])
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 1:  # network / server error: an identical batch replays, it never writes twice
            time.sleep(30)
            r = subprocess.run(cmd, capture_output=True, text=True)
        ok = r.returncode == 0
        bad += not ok
        print(sl, "ok" if ok else f"FAILED {r.returncode}", (r.stdout or r.stderr).strip()[-300:], f"unmatched: {lost[:5]} ({len(lost)})" if lost else "", flush=True)
        if ok:
            os.makedirs(os.path.dirname(done), exist_ok=True)
            json.dump({"lost": lost}, open(done, "w", encoding="utf-8"))
    raise SystemExit(1 if bad else 0)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["build", "ids", "write"])
    ap.add_argument("source")
    for x in ("repo-root", "repo-name", "out", "exclude", "pages", "project", "api-base", "only"):
        ap.add_argument("--" + x)
    a = ap.parse_args()
    {"build": build, "ids": ids, "write": write}[a.cmd](a)


if __name__ == "__main__":
    main()
