#!/usr/bin/env python3
"""First draft of both functional halves for one SugarCRM / SuiteCRM module, from php_module_facts.py output.

  php_draft.py <facts.json> --repo-name NAME --persona P --platform PLATFORM --outcome "Manage Accounts"
               --singular account --plural accounts --human OUT.json --system OUT.json [--no-create] [--no-delete]

It covers only what the framework does the same way for every module: find, create, update, review, delete, related
lists. It is a starting point, NOT a result: the flow agent must check it against the module's own code (Save.php,
the bean's save(), controller actions, view classes, hooks), correct it, and add everything module-specific.
Nothing is drafted for a screen whose metadata the module does not have.
"""
import argparse
import json
import re

ENTER = {"varchar", "name", "text", "phone", "url", "int", "float", "decimal", "currency", "date", "datetime",
         "datetimecombo", "email", "fullname", "file", "image", "password", "wysiwyg", "longtext", "double", "time"}
SUBPANEL_VERB = (("Select", "select"), ("Create", "create"), ("QuickCreate", "create"), ("Schedule", "create"),
                 ("Compose", "compose"), ("Archive", "create"), ("Summary", "summary"), ("Filter", "filter"))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("facts")
    for f in ("repo-name", "persona", "platform", "outcome", "singular", "plural", "human", "system"):
        ap.add_argument("--" + f, required=True)
    ap.add_argument("--persona-description", help="put on the human persona; the writer clears a description it is not given")
    ap.add_argument("--no-create", action="store_true")
    ap.add_argument("--no-delete", action="store_true")
    a = ap.parse_args()
    f = json.load(open(a.facts, encoding="utf-8"))
    mod, views, base = f["module"], f["views"], f["baseUrl"]
    an = ("an " if a.singular[0].lower() in "aeiou" else "a ") + a.singular
    table = f.get("table") or mod.lower()
    bean_file = next((x for x in f["filesRead"] if x.endswith("vardefs.php")), f"modules/{mod}/vardefs.php")
    save_file = next((x for x in f["fileActions"] if x.endswith("/Save.php")), None)
    ctl_file = "include/MVC/Controller/SugarController.php"

    def cite(*paths):
        return [{"type": "code", "name": p.rsplit("/", 1)[-1], "reference": f"{a.repo_name}/{p}"} for p in dict.fromkeys(paths) if p]

    def act(name, desc, cites, api=None):
        return {"action": name, "description": desc, "citations": cite(*cites), "apis": [api] if api else []}

    def rest(method, action, req, res, extra=""):
        return {"type": "REST", "method": method, "url": f"{base}&action={action}{extra}", "request": req, "response": res}

    def sql(method, req, res, tbl=table):
        return {"type": "SQL", "method": method, "url": tbl, "request": req, "response": res}

    def step(name, cites, actions):
        return {"step": name, "citations": cite(*cites), "actions": actions}

    def scen(name, desc, cites, steps):
        return {"scenario": name, "description": desc, "citations": cite(*cites), "steps": [s for s in steps if s["actions"]]}

    def lab(x):
        return x.get("label") or x["name"].replace("_", " ")

    def meta(x):
        bits = [f"label: {lab(x)}", f"field: {x['name']}", f"type: {x.get('type') or 'unspecified'}",
                f"required: {'yes' if x.get('required') else 'no'}"]
        if x.get("relatesTo"):
            bits.append(f"looked up from {x['relatesTo']}")
        if x.get("optionValues"):
            bits.append("values: " + ", ".join(x["optionValues"][:12]) + (", …" if len(x["optionValues"]) > 12 else ""))
        return "; ".join(bits)

    def uniq(panels):
        seen = set()
        for p in panels:
            got = [x for x in p["fields"] if x["name"] not in seen and not seen.add(x["name"])]
            if got:
                yield {**p, "fields": got}

    human, system, declared, todo = [], [], [], []

    # ── find ──
    lst, search = views.get("list"), views.get("search")
    if lst:
        fields = {}
        for kind in ("basic_search", "advanced_search"):
            for x in (search or {}).get(kind, []):
                fields.setdefault(x["name"], x)
        src = [lst["source"]] + ([search["source"]] if search else [])
        cols = ", ".join((c["label"] or c["name"]) for c in lst["columns"] if c["default"]) or "the configured columns"
        declared += [{"source": "searchdefs", "code": x["name"], "label": lab(x), "editable": True, "widget": x.get("type")} for x in fields.values()]
        human.append(scen(f"Find {a.plural}", f"The user lists {a.plural}, narrows the list with search criteria and opens a match.", src, [
            step(f"Open the {a.singular} list", [lst["source"]], [act(
                f"Request the {a.singular} list", f"Shows the {a.plural} the user is allowed to list.", [lst["source"]],
                rest("GET", "index", "none", "page of matching records"))]),
            step("Narrow the list", src, [act(f"Filter by {lab(x)}", meta(x), [search["source"]]) for x in fields.values()] + [act(
                "Submit the search criteria", "Applies the criteria to the list; they can be kept as a saved search.", src,
                rest("POST", "index", "search criteria", "filtered page of records"))] if fields else []),
            step(f"Review the matching {a.plural}", [lst["source"]], [
                act(f"Review the matching {a.plural}", f"Default columns: {cols}.", [lst["source"]])])]))
        system.append(scen(f"List {a.plural} matching search criteria",
                           f"System checks list access, builds the query on {table} from the criteria and the user's record visibility, and returns one page.",
                           ["include/MVC/View/views/view.list.php", lst["source"]], [
            step("Receive the list request", ["include/MVC/View/views/view.list.php"], [
                act(f"Receive the {a.singular} list request", "Query and posted search criteria, sort column and page offset.",
                    ["include/MVC/View/views/view.list.php"], rest("GET", "index", "search criteria, sort, offset", "list page")),
                act("Check the user may list the module", "ACLAccess('list') on the record class; without it the no-access page is shown.",
                    ["include/MVC/View/views/view.list.php"])]),
            step("Read the matching records", ["data/SugarBean.php", lst["source"]], [
                act(f"Query {a.plural}", f"Reads non-deleted rows of table {table}; owner / security-group access limits are added to the filter.",
                    ["data/SugarBean.php"], sql("SELECT", "criteria, access limits, deleted = 0, sort, page", "page of rows"))])]))

    # ── create / update ──
    form = views.get("edit")
    if form and form["panels"]:
        src = form["source"]
        steps = []
        for p in uniq(form["panels"]):
            acts = []
            for x in p["fields"]:
                if x.get("builtBy"):  # e.g. line items: the agent reads the function and writes these itself
                    todo.append(f"{x['name']} ({lab(x)}) is rendered by {x['builtBy']}: read it and add its fields")
                    continue
                ro = x.get("readOnly")
                verb = "Review" if ro else "Enter" if (x.get("type") in ENTER or not x.get("type")) else "Select"
                acts.append(act(f"{verb} {lab(x)}", meta(x), [src]))
                declared.append({"source": "editviewdefs", "code": x["name"], "label": lab(x), "editable": not ro, "widget": x.get("type")})
            steps.append(step(f"Provide {p['panel'].lower()} details", [src], acts))
        saver = [save_file] if save_file else [ctl_file]
        req = "form fields"

        def save(kind):
            return step(f"Save the {a.singular}", saver, [act(f"Save the {a.singular}", f"Stores the {kind} {a.singular} and shows its details.", saver,
                                                             {"type": "REST", "method": "POST", "url": f"{base}&action=Save", "request": req, "response": "redirect to the record's details"})])
        if not a.no_create:
            human.append(scen(f"Create {an}", f"The user enters the details of a new {a.singular} and saves it.", [src], [
                step(f"Start a new {a.singular}", [src], [act(f"Request a new {a.singular} form", "Empty form with default values.", [src],
                                                             rest("GET", "EditView", "none", "empty form"))])] + steps + [save("new")]))
        req = "record id and changed fields"
        human.append(scen(f"Update {an}", f"The user changes the details of an existing {a.singular} and saves it.", [src], [
            step(f"Open the {a.singular} for changes", [src], [act(f"Request the {a.singular} with its current values", "The form is filled with the stored values.", [src],
                                                                  rest("GET", "EditView", "record id", "filled form", "&record={id}"))]),
            step("Change the details", [src], [act("Enter the changed values", "Any editable field of the create form.", [src])]),
            save("changed")]))
        system.append(scen(f"Save {an}",
                           f"System checks access, copies the posted fields onto the record, writes it to {table} and runs the save hooks.",
                           saver + ["data/SugarBean.php"], [
            step("Receive and check the save request", saver + [ctl_file], [
                act(f"Receive the {a.singular} save request", "Posted form fields; a record id means update, none means create.", saver,
                    rest("POST", "Save", "form fields", "redirect to the record's details")),
                act("Check the user may save the record", "ACLAccess('save'); without it the no-access page is shown.", [save_file or ctl_file])]),
            step("Store the record", ["data/SugarBean.php", bean_file], [
                act("Update related-record links", "Relationship changes are stored before the record itself.", ["data/SugarBean.php"],
                    sql("INSERT", "related record ids", "link rows", "relationship tables")),
                act(f"Persist the {a.singular}", f"Sets modified date / user (and created date / user and a new id on create), then writes the row of table {table}.",
                    ["data/SugarBean.php", bean_file], sql("INSERT|UPDATE", "record fields", "stored row"))]),
            step("Run follow-up processing", ["data/SugarBean.php"] + f["logicHooks"], [
                act("Notify the assigned user", "When the record is assigned to someone else and notifications are on.", ["data/SugarBean.php"],
                    {"type": "Event", "method": "send", "url": "mail:assignment-notification", "request": "record, assignee", "response": "none"}),
                act("Run the after-save rules", "after_save logic hooks, which include the workflow engine; audited field changes are recorded in the audit table.",
                    ["data/SugarBean.php"] + f["logicHooks"])])]))

    # ── review ──
    det = views.get("detail")
    if det and det["panels"]:
        src = det["source"]
        steps = []
        for p in uniq(det["panels"]):
            steps.append(step(f"Review {p['panel'].lower()} details", [src], [act(f"Review {lab(x)}", meta(x), [src]) for x in p["fields"]]))
            declared += [{"source": "detailviewdefs", "code": x["name"], "label": lab(x), "editable": False, "widget": x.get("type")} for x in p["fields"]]
        human.append(scen(f"Review {an}", f"The user opens {an} and reads its details.", [src], [
            step(f"Open the {a.singular}", [src], [act(f"Request the {a.singular} details", "Opens one record.", [src],
                                                      rest("GET", "DetailView", "record id", "record details", "&record={id}"))])] + steps))
        system.append(scen(f"Retrieve {an}", f"System checks view access, reads the {a.singular} with its related names and records the visit.",
                           [src, "data/SugarBean.php"], [
            step("Receive and check the request", [ctl_file], [
                act(f"Receive the {a.singular} details request", "Record id.", [ctl_file], rest("GET", "DetailView", "record id", "record details", "&record={id}")),
                act("Check the user may view the record", "ACLAccess on the view type; without it the no-access page is shown.", [ctl_file])]),
            step("Read the record", ["data/SugarBean.php"], [
                act(f"Retrieve the {a.singular}", f"Reads the non-deleted row of table {table} by id and fills related-record names.", ["data/SugarBean.php"],
                    sql("SELECT", "id, deleted = 0", "one row"))])]))

    # ── delete ──
    if det and not a.no_delete and "DELETE" in det["buttons"]:
        human.append(scen(f"Delete {an}", f"The user removes {an} after confirming.", [det["source"]], [
            step("Confirm the removal", [det["source"], ctl_file], [
                act("Confirm the removal", "The user is asked to confirm first.", [det["source"]]),
                act(f"Delete the {a.singular}", "The record no longer appears in lists.", [ctl_file],
                    rest("POST", "Delete", "record id", "redirect to the return page", "&record={id}"))])]))
        system.append(scen(f"Delete {an}", f"System checks delete access, marks the {a.singular} and its links as deleted and runs the delete hooks.",
                           [ctl_file, "data/SugarBean.php"], [
            step("Receive and check the request", [ctl_file], [
                act(f"Receive the {a.singular} delete request", "A record id is mandatory.", [ctl_file], rest("POST", "Delete", "record id", "redirect", "&record={id}")),
                act("Check the user may delete the record", "ACLAccess('Delete'); without it the no-access page is shown.", [ctl_file])]),
            step("Mark the record deleted", ["data/SugarBean.php"], [
                act("Delete the record's links", "mark_relationships_deleted on every relationship table of the record.", ["data/SugarBean.php"],
                    sql("UPDATE", "record id, deleted = 1", "affected rows", "relationship tables")),
                act(f"Update the {a.singular} as deleted", f"Sets deleted = 1 on table {table}; the row is kept.", ["data/SugarBean.php"],
                    sql("UPDATE", "id, deleted = 1, modified date / user", "one row")),
                act("Run the delete rules", "before_delete and after_delete logic hooks; the record is hidden from recently viewed lists.", ["data/SugarBean.php"])])]))

    # ── related lists ──
    sub = f["subpanels"]
    if sub:
        src = next((x for x in f["filesRead"] if x.endswith("subpaneldefs.php")), None)
        steps = []
        for s in sub:
            title = s.get("title") or s["key"].replace("_", " ")
            acts = [act(f"Review related {title.lower()}", f"Records of {', '.join(x for x in (s['collects'] or [s['module']]) if x)} linked to the {a.singular}.", [src],
                        {"type": "REST", "method": "GET", "url": f"{base}&action=SubPanelViewer&subpanel={s['key']}&record={{id}}", "request": "record id, page, sort", "response": "related records"})]
            kinds = {v for b in s["buttons"] if isinstance(b, str) for key, v in SUBPANEL_VERB if key in b}
            if "create" in kinds:
                acts.append(act(f"Open a new record for {title.lower()}", f"Creates a record already linked to the {a.singular}. Offered as: {', '.join(b for b in s['buttons'] if isinstance(b, str))}.", [src]))
            if "compose" in kinds:
                acts.append(act(f"Open a new email from {title.lower()}", f"Starts an email related to the {a.singular}.", [src]))
            if "select" in kinds:
                acts.append(act(f"Choose existing records for {title.lower()}", f"Links records that already exist to the {a.singular}.", [src],
                                {"type": "REST", "method": "POST", "url": f"{base}&action=Save2", "request": "record id, related ids, relationship", "response": "refreshed related records"}))
            steps.append(step(f"Work with related {title.lower()}", [src], acts))
        for i in range(0, len(steps), 8):
            more = " (continued)" if i else ""
            human.append(scen(f"Manage records related to {an}{more}", f"From the {a.singular}, the user reviews, adds and links related records.", [src], steps[i:i + 8]))
        system.append(scen(f"Link records to {an}", "System checks access, adds the relationship rows and returns the refreshed related list.",
                           ["include/generic/Save2.php", src], [
            step("Receive the link request", ["include/generic/Save2.php"], [
                act("Receive the link request", "Record id, related record ids and the relationship name.", ["include/generic/Save2.php"],
                    rest("POST", "Save2", "record id, related ids, relationship", "refreshed related records"))]),
            step("Store the links", ["include/generic/Save2.php"], [
                act("Persist the relationship", "Adds one row per related record.", ["include/generic/Save2.php"],
                    sql("INSERT", "record id, related id", "link rows", "relationship tables"))])]))

    for path, persona, scenarios, aud in ((a.human, a.persona, human, declared), (a.system, "System", system, [])):
        files = sorted({re.sub(r"^[^/]+/", "", c["reference"]) for s in scenarios for st in s["steps"] for ac in st["actions"] for c in ac["citations"]})
        who = {"persona": persona}
        if persona == a.persona and a.persona_description:
            who["description"] = a.persona_description
        out = {"payload": {"personas": [{**who, "outcomes": [{"outcome": a.outcome, "platform": a.platform, "scenarios": scenarios}]}]},
               "audit": {"draft": True, "declaredFields": aud, "filesRead": files, "unresolved": f["unresolved"], "todo": todo, "warnings": []}}
        json.dump(out, open(path, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
        n = sum(len(st["actions"]) for s in scenarios for st in s["steps"])
        print(f"{persona}: {len(scenarios)} scenarios, {n} actions -> {path}")
    for t in todo:
        print("TODO:", t)


if __name__ == "__main__":
    main()
