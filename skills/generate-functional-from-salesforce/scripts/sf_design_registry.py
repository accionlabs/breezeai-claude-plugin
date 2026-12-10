#!/usr/bin/env python3
"""Build the page and component registries generate-design-from-ui needs, for a Salesforce org.

    sf_design_registry.py --inv x.inventory.json --platform "support org" --out-dir <OUTPUT_BASE> [--platform-id support-org]

Writes existingpages[.<platform-id>].json and existingcomponents[.<platform-id>].json in the
formats of generate-page-registry / generate-component-registry, so the design sub-agents copy
one name per screen and per component.

Salesforce mapping
  Page  (modality WEB):
    Lightning page (FlexiPage) holding a custom LWC or a Flow   -> DASHBOARD (App/Home), DETAIL (Record)
    Custom tab opening an LWC                                    -> page named after the tab
    Screen Flow screen                                           -> dialog overlay, FORM (input) / DETAIL (display only)
    Utility-bar LWC                                              -> panel overlay
    Agentforce employee agent                                    -> "Agentforce Assistant Panel" (panel overlay)
    Customer-facing agent (messaging / site)                     -> "<Agent label> Chat Window" (panel overlay)
    Experience-site Aura auth forms                              -> route pages (FORM)
  Component:
    custom LWC / Aura with Apex calls or reactive state          -> ORGANISM
    custom LWC composed of base components only                  -> MOLECULE
    Lightning base component used (lightning-*)                  -> ATOM, designSystemRef = tag (GLOBAL)
    Screen-flow field type (input / choice / display)            -> ATOM, designSystemRef = flow:<type>
    Agent conversation surface                                   -> ORGANISM "Agent Conversation" (+ atoms)
"""
import argparse, json, os, re, collections

BASE_ORGANISM_HINT = re.compile(r"@wire|@track|import\s+\w+\s+from\s+'@salesforce/apex/|this\.\w+\s*=", re.S)
FLOW_FIELD_ATOMS = {
    "InputField": "Flow Input Field", "LargeTextArea": "Flow Long Text Area", "DropdownBox": "Flow Picklist",
    "RadioButtons": "Flow Radio Group", "MultiSelectCheckboxes": "Flow Checkbox Group",
    "MultiSelectPicklist": "Flow Multi-Select Picklist", "DisplayText": "Flow Display Text",
    "ComponentInstance": None,  # custom/base component in a screen: resolved by its extensionName
    "PasswordField": "Flow Password Field", "Region": None, "RegionContainer": None,
}


def title(s):
    s = re.sub(r"[_\-]+", " ", s or "")
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", s)
    words = re.sub(r"\s+", " ", s).strip().split(" ")
    return " ".join(w[:1].upper() + w[1:] for w in words if w)


def disk(inv, p):
    repo, root = inv["repo"], inv.get("root") or ""
    return os.path.join(root, p[len(repo) + 1:]) if p.startswith(repo + "/") else p


def read(path):
    for c in (path, path + "-meta.xml"):
        if os.path.isfile(c):
            return open(c, encoding="utf-8", errors="replace").read()
    return ""


def cite(path):
    return [{"type": "code", "name": path.split("/", 1)[-1], "reference": path}]


class Reg:
    def __init__(self):
        self.pages, self.comps = {}, {"ATOM": {}, "MOLECULE": {}, "ORGANISM": {}, "TEMPLATE": {}}

    def page(self, name, ptype, kind, src, **kw):
        key = f"{name}|{ptype}|WEB"
        if key in self.pages:
            for k in ("routes", "openedFrom"):
                if kw.get(k):
                    self.pages[key][k] = sorted(set(self.pages[key].get(k, []) + kw[k]))
            return
        e = {"id": None, "name": name, "pageType": ptype, "modality": "WEB", "kind": kind,
             "routes": kw.get("routes", []), "app": kw.get("app"), "requiresAuth": kw.get("auth", True),
             "roles": kw.get("roles", []), "stepIds": [], "usedByScenarios": [],
             "sourceFile": src.split("/", 1)[-1] if src else None, "citations": cite(src) if src else [],
             "components": kw.get("components", [])}
        if kind != "route":
            e["openedFrom"] = kw.get("openedFrom", [])
        self.pages[key] = e

    def comp(self, level, name, desc, src=None, ref=None, children=(), scope="DOMAIN"):
        for lv in self.comps.values():
            if name in lv:
                lv[name]["supportingComponents"] = sorted(set(lv[name]["supportingComponents"]) | set(children))
                return name
        self.comps[level][name] = {"id": None, "name": name, "type": level, "description": desc,
                                   "designSystemRef": ref, "supportingComponents": sorted(set(children)),
                                   "scope": scope, "sourceFile": src.split("/", 1)[-1] if src else None,
                                   "citations": cite(src) if src else []}
        return name


def base_atom(reg, tag):
    nm = title(tag.replace("lightning-", "Lightning ").replace("-", " ")).title()
    return reg.comp("ATOM", nm, f"Salesforce Lightning base component <{tag}>.", ref=tag, scope="GLOBAL")


def build(inv):
    reg = Reg()
    lwc = {c["name"]: c for c in inv.get("lwc", [])}
    names = {}

    # 1. components: custom LWC (children first is not required: supportingComponents are names)
    for c in lwc.values():
        html = "".join(read(disk(inv, f)) for f in c["files"] if f.endswith(".html"))
        js = "".join(read(disk(inv, f)) for f in c["files"] if f.endswith(".js"))
        tags = sorted(set(re.findall(r"<(lightning-[a-z0-9\-]+)", html)))
        atoms = [base_atom(reg, t) for t in tags]
        kids = [k for k in c.get("children", []) if k in lwc]  # API names; replaced by labels below
        org = bool(c.get("apexCalls")) or bool(BASE_ORGANISM_HINT.search(js)) or len(kids) >= 2
        nm = title(c.get("label") or c["name"])
        names[c["name"]] = nm
        reg.comp("ORGANISM" if org else "MOLECULE", nm,
                 (c.get("description") or f"Custom Lightning web component {c['name']}.").strip(),
                 src=c["folder"] + f"/{c['name']}.js", children=atoms + kids,
                 scope="GLOBAL" if len(c.get("placedOn", [])) > 1 else "DOMAIN")
    for c in lwc.values():  # children named by label once all are known
        e = next(lv[names[c["name"]]] for lv in reg.comps.values() if names[c["name"]] in lv)
        e["supportingComponents"] = sorted({x for x in e["supportingComponents"] if x not in lwc} |
                                           {names[k] for k in c.get("children", []) if k in names})

    # page layouts the design agents attach to every page (Lightning page templates / dialog / panel shells)
    for nm, d, ref in (("DashboardLayout", "Lightning app / home page template: regions holding dashboard components.", "flexipage:appHomeTemplate"),
                       ("DetailPageLayout", "Lightning record page or side panel: header plus main region.", "flexipage:recordHomeTemplate"),
                       ("FormPageLayout", "Screen Flow dialog: screen fields above the navigation footer.", "flow:screen")):
        reg.comp("TEMPLATE", nm, d, ref=ref, scope="GLOBAL")

    # 2. pages: FlexiPages with custom content
    for fp in inv.get("flexipages", []):
        custom = [k for k in fp.get("components", []) if k in lwc]
        if (not custom and not fp.get("flows")) or fp.get("type") == "UtilityBar":
            continue
        ptype = "DETAIL" if fp.get("type") == "RecordPage" else "DASHBOARD"
        extra = []
        if fp.get("type") == "RecordPage":
            extra = [reg.comp("ORGANISM", "Record Highlights Panel", "Standard record header (force:highlightsPanel): key "
                              "fields and the quick-action buttons that launch screen Flows.",
                              ref="force:highlightsPanel", children=["Lightning Button", "Lightning Formatted Text"],
                              scope="GLOBAL")]
            base_atom(reg, "lightning-button"); base_atom(reg, "lightning-formatted-text")
        nm = re.sub(r"\s+Page$", "", fp.get("label") or title(fp["name"])) or title(fp["name"])
        reg.page(nm, ptype, "route", fp["path"], app=(fp.get("apps") or [None])[0],
                 routes=[f"/lightning/{'r/' + fp['object'] + '/:id/view' if fp.get('object') else 'n/' + fp['name']}"],
                 components=extra + [names[k] for k in custom])
    # tabs opening an LWC
    for t in inv.get("tabs", []):
        if t.get("lwcComponent") in lwc:
            c = lwc[t["lwcComponent"]]
            reg.page(title(t.get("label") or c.get("label") or t["name"]), "DASHBOARD", "route", t["path"],
                     routes=[f"/lightning/n/{t['name']}"], components=[names[c["name"]]])
    # utility-bar LWCs
    for c in lwc.values():
        if any(p.endswith("UtilityBar") for p in c.get("placedOn", [])):
            reg.page(re.sub(r"(\s+Utility)?$", "", names[c["name"]]) + " Utility Panel", "DETAIL", "panel", c["folder"] + f"/{c['name']}.js",
                     openedFrom=[p for p in c["placedOn"] if p.endswith("UtilityBar")], components=[names[c["name"]]])

    # 3. screen flows: one dialog per screen
    for f in inv.get("flows", []):
        if not f.get("screens"):
            continue
        xml = read(disk(inv, f["path"]))
        blocks = dict(re.findall(r"<screens>\s*.*?<name>(.*?)</name>(.*?)</screens>", xml, re.S)) if xml else {}
        for s in f["screens"]:
            body = blocks.get(s["name"], "")
            ftypes = re.findall(r"<fieldType>(.*?)</fieldType>", body)
            exts = re.findall(r"<extensionName>(.*?)</extensionName>", body)
            comps = [reg.comp("ATOM", FLOW_FIELD_ATOMS[t], f"Screen Flow {t} field.", ref=f"flow:{t}", scope="GLOBAL")
                     for t in ftypes if FLOW_FIELD_ATOMS.get(t)]
            for x in exts:
                if x == "flowruntime:datatable":
                    comps.append(reg.comp("ATOM", "Flow Data Table", "Screen Flow data table (flowruntime:datatable).",
                                          ref=x, scope="GLOBAL"))
                else:
                    comps.append(names.get(x.split(":")[-1]) or base_atom(reg, x.replace(":", "-")))
            comps.append(reg.comp("ATOM", "Flow Navigation Footer", "Screen Flow footer with Previous / Next / Finish buttons.",
                                  ref="flow:footer", scope="GLOBAL"))
            is_form = any(t not in ("DisplayText", "Region", "RegionContainer") for t in ftypes) or bool(exts)
            reg.page(f"{f.get('label') or title(f['name'])} — {s.get('label') or title(s['name'])}",
                     "FORM" if is_form else "DETAIL", "dialog", f["path"],
                     openedFrom=[f"flow:{f['name']}"], components=sorted(set(comps)))

    # 4. agents
    agents = inv.get("agents", [])
    if agents:
        atoms = [reg.comp("ATOM", n, d, ref=r, scope="GLOBAL") for n, d, r in (
            ("Chat Message Input", "Text box where the user types a message to the agent.", "agentforce:input"),
            ("Chat Message Bubble", "One user or agent message in the conversation.", "agentforce:message"),
            ("Suggested Action Chip", "A suggested reply or action the user can click.", "agentforce:suggestion"))]
        renderers = [names[c["name"]] for c in lwc.values() if "lightning__AgentforceOutput" in (c.get("targets") or [])]
        reg.comp("ORGANISM", "Agent Conversation", "Conversation surface of an Agentforce agent: message history, "
                 "input box, suggested actions and rich outputs rendered by custom components.",
                 ref="agentforce:conversation", children=atoms + renderers, scope="GLOBAL")
    emp = [a for a in agents if a.get("audience") == "employee"]
    if emp:
        reg.page("Agentforce Assistant Panel", "DETAIL", "panel", emp[0].get("plannerPath") or emp[0]["botPath"],
                 openedFrom=["Lightning Experience header / utility bar"], components=["Agent Conversation"])
    for a in agents:
        if a.get("audience") != "employee":
            reg.page(f"{a['label']} Chat Window", "DETAIL", "panel", a.get("plannerPath") or a["botPath"],
                     openedFrom=["Embedded messaging / Experience site"], components=["Agent Conversation"], auth=False)

    # 5. Experience-site auth forms (Aura)
    for c in inv.get("aura", []):
        n = c["name"]
        if re.search(r"login|register|password", n, re.I):
            nm = title(re.sub(r"Form$", "", n))
            reg.comp("ORGANISM", nm + " Form", f"Experience site {nm.lower()} form (Aura component {n}).",
                     src=c.get("folder", c.get("path", "")), children=[])
            reg.page(nm, "FORM", "route", c.get("folder", c.get("path", "")), routes=[f"/s/{n.lower()}"],
                     auth=False, components=[nm + " Form"])
    return reg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inv", required=True)
    ap.add_argument("--platform", required=True, help="the Outcome platform (as written on functional Outcomes)")
    ap.add_argument("--platform-id", default="")
    ap.add_argument("--out-dir", required=True)
    a = ap.parse_args()
    inv = json.load(open(a.inv))
    reg = build(inv)
    os.makedirs(a.out_dir, exist_ok=True)
    sfx = f".{a.platform_id}" if a.platform_id else ""
    pp, cp = os.path.join(a.out_dir, f"existingpages{sfx}.json"), os.path.join(a.out_dir, f"existingcomponents{sfx}.json")
    json.dump(reg.pages, open(pp, "w"), indent=1)
    json.dump(reg.comps, open(cp, "w"), indent=1)
    kinds = collections.Counter(p["kind"] for p in reg.pages.values())
    print(json.dumps({"platform": a.platform, "pages": len(reg.pages), "pageKinds": kinds,
                      "components": {k: len(v) for k, v in reg.comps.items()}, "files": [pp, cp]}))


if __name__ == "__main__":
    main()
