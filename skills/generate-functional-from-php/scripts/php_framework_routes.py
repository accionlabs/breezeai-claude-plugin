#!/usr/bin/env python3
"""Add the System scenarios for framework routes the human half calls and no System half handles.

  php_framework_routes.py <human.json> <system.json> --repo-root DIR --repo-name NAME [--handled FILE]

SugarCRM-style MVC serves two requests from shared code, so no module file shows them and the System half tends to
miss them; the UI <-> System join then reports NO HANDLER although the code answers:
  module=M&action=EditView       include/MVC (ViewEdit)               -> "Prepare the <singular> form"
  module=M&action=SubPanelViewer include/SubPanel/SubPanelViewer.php  -> "Retrieve records related to a <singular>"
The System file is edited in place (nothing is added twice) and the added routes are printed. --handled: text file with
one "module action" pair per line already handled by another entry point's System half.
"""
import argparse
import json
import os
import re
import urllib.parse


def rest_calls(doc):
    for p in doc["payload"]["personas"]:
        for o in p["outcomes"]:
            for s in o["scenarios"]:
                for st in s["steps"]:
                    for a in st["actions"]:
                        for x in a.get("apis") or []:
                            if (x.get("type") or "").upper() == "REST" and "?" in (x.get("url") or ""):
                                q = {k.lower(): v for k, v in urllib.parse.parse_qsl(x["url"].split("?", 1)[1].split("#")[0])}
                                if q.get("module") and q.get("action"):
                                    yield o["outcome"], q["module"], q["action"]


def singulars(root):
    path = os.path.join(root, "include/language/en_us.lang.php")
    text = open(path, encoding="utf-8", errors="replace").read()
    m = re.search(r"'moduleListSingular'\s*=>\s*(?:array\s*\(|\[)(.*?)\n\s*(?:\)|\]),", text, re.S)
    return dict(re.findall(r"'(\w+)'\s*=>\s*'([^']+)'", m.group(1))) if m else {}


def noun_of(module, names):
    """Readable singular: the language file's, else the module name without its package prefix, split and singular."""
    n = names.get(module)
    if not n:
        n = re.sub(r"^[A-Za-z]{2,4}_(?=[A-Za-z])", "", module).replace("_", " ")
        n = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", n)
        n = re.sub(r"ies$", "y", n) if n.endswith("ies") else re.sub(r"(?<!s)s$", "", n)
    return " ".join(w if w.isupper() or re.search(r"[a-z][A-Z]|[A-Z]{2}", w) else w.lower() for w in n.split())


def article(noun):
    return ("an " if noun[0].lower() in "aeiou" else "a ") + noun


def table_of(root, module):
    path = os.path.join(root, "modules", module, "vardefs.php")
    m = re.search(r"'table'\s*=>\s*'(\w+)'", open(path, encoding="utf-8", errors="replace").read()) if os.path.exists(path) else None
    return m.group(1) if m else module.lower()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("human")
    ap.add_argument("system")
    ap.add_argument("--repo-root", required=True)
    ap.add_argument("--repo-name", required=True)
    ap.add_argument("--handled")
    a = ap.parse_args()
    human = json.load(open(a.human, encoding="utf-8"))
    system = json.load(open(a.system, encoding="utf-8"))
    handled = {(m.lower(), x.lower()) for _, m, x in rest_calls(system)}
    if a.handled:
        handled |= {tuple(line.lower().split()) for line in open(a.handled, encoding="utf-8") if len(line.split()) == 2}
    names = singulars(a.repo_root)
    used = set()

    def cite(*paths):
        used.update(paths)
        return [{"type": "code", "name": p.rsplit("/", 1)[-1], "reference": f"{a.repo_name}/{p}"} for p in paths]

    def act(name, desc, files, api=None):
        return {"action": name, "description": desc, "citations": cite(*files), "apis": [api] if api else []}

    ctl, bean = "include/MVC/Controller/SugarController.php", "data/SugarBean.php"
    edit, viewer, lists = "include/EditView/EditView2.php", "include/SubPanel/SubPanelViewer.php", "include/ListView/ListView.php"

    def form(mod, noun):
        own = next((p for p in (f"modules/{mod}/EditView.php", f"modules/{mod}/views/view.edit.php")
                    if os.path.exists(os.path.join(a.repo_root, p))), None)
        legacy = bool(own) and own.endswith("/EditView.php")
        view = [own] if own else [edit]
        check = ([] if legacy else
                 [act("Check the user may edit the record", "ACLAccess for the edit view; without it the no-access page is returned.", [ctl])])
        return {"scenario": f"Prepare the {noun} form",
                "description": f"System returns the form for a new or existing {noun}, filled with the stored or default values.",
                "citations": cite(ctl, *view), "steps": [
            {"step": "Receive and check the request", "citations": cite(ctl), "actions": [
                act(f"Receive the {noun} form request", "Without a record id an empty form is returned.", [ctl],
                    {"type": "REST", "method": "GET", "url": f"index.php?module={mod}&action=EditView&record={{id}}",
                     "request": "record id (optional), return page", "response": "form with values"})] + check},
            {"step": "Build the form", "citations": cite(bean, *view), "actions": [
                act(f"Retrieve the {noun} values", "Reads the record when an id is given; otherwise the field defaults apply.", [bean],
                    {"type": "SQL", "method": "SELECT", "url": table_of(a.repo_root, mod), "request": "id, deleted = 0", "response": "one row"}),
                act(f"Return the {noun} form", (f"Built by the module's own {own.rsplit('/', 1)[-1]}." if own else
                                               "Built from the module's edit view metadata."), view)]}]}

    def related(mod, noun):
        return {"scenario": f"Retrieve records related to {article(noun)}",
                "description": f"System checks view access to the {noun} and returns one page of the records linked to it.",
                "citations": cite(viewer), "steps": [
            {"step": "Receive and check the request", "citations": cite(viewer), "actions": [
                act("Receive the related list request", "Parent module, record id and the name of the related list are mandatory.", [viewer],
                    {"type": "REST", "method": "GET", "url": f"index.php?module={mod}&action=SubPanelViewer&subpanel={{related list}}&record={{id}}",
                     "request": "record id, related list, page, sort order", "response": "related records"}),
                act("Check the user may view the parent record", "The no-access page is returned when the record is missing or the user may not view it.", [viewer])]},
            {"step": "Read the related records", "citations": cite(lists), "actions": [
                act("Query the related records", "One paged union query over the relationships the list collects; the list's definition sets columns and sort order.", [lists, bean],
                    {"type": "SQL", "method": "SELECT", "url": "relationship tables", "request": "parent id, deleted = 0, page, sort order", "response": "related rows"}),
                act("Return the related list", "Rows with the record actions the list allows, or only the count when the request asks for it.", [viewer])]}]}

    outcomes = system["payload"]["personas"][0]["outcomes"]
    have = {s["scenario"].lower() for o in outcomes for s in o["scenarios"]}
    added = []
    for outcome, mod, action in dict.fromkeys(rest_calls(human)):
        build = {"editview": form, "subpanelviewer": related}.get(action.lower())
        if not build or not re.match(r"^\w+$", mod) or (mod.lower(), action.lower()) in handled:
            continue
        handled.add((mod.lower(), action.lower()))
        noun = noun_of(mod, names)
        s = build(mod, noun)
        if s["scenario"].lower() in have:
            s["scenario"] += f" ({mod})"
        target = next((o for o in outcomes if o["outcome"] == outcome), outcomes[0])
        target["scenarios"].append(s)
        have.add(s["scenario"].lower())
        added.append(f"{mod} {action}")
    if added:
        files = system.setdefault("audit", {}).setdefault("filesRead", [])
        files += sorted(f for f in used if f not in files)
        json.dump(system, open(a.system, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    for x in added:
        print(x)


if __name__ == "__main__":
    main()
