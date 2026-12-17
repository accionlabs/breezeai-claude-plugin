"""overlay_repair: every before → after case on a small graph.

Run: python3 -m pytest skills/repair-overlay-pages/scripts/test_overlay_repair.py
"""
import copy
import importlib.util
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "overlay_repair.py")
_spec = importlib.util.spec_from_file_location("overlay_repair", SCRIPT)
orp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(orp)

W = "Web"


def page(pid, name, flows, steps=(), actions=(), ptype="FORM", platform=W, **kw):
    return {"id": pid, "name": name, "pageType": ptype, "platform": platform, "flowIds": list(flows),
            "stepIds": list(steps), "actionIds": list(actions), **kw}


def comp(cid, name, ctype, pages, actions=(), platform=W):
    return {"id": cid, "name": name, "type": ctype, "platform": platform, "pageIds": list(pages),
            "actionIds": list(actions)}


def base_graph():
    """Users List opens Edit User Dialog (same flow). Email Detail and Task Detail both open Quick Create Dialog.
    Archive Dialog is alone in its flow. Settings has two possible parents (unresolved). Delete Dialog is opened
    from Edit User Dialog (an overlay on an overlay)."""
    return {
        "Scenario": [{"id": "sc1", "scenario": "Edit a user"}, {"id": "sc2", "scenario": "Create a record from an email"},
                     {"id": "sc3", "scenario": "Create a task from a record"}, {"id": "sc4", "scenario": "Archive a user"},
                     {"id": "sc5", "scenario": "Change settings"}],
        "Step": [{"id": s, "scenarioId": sc} for s, sc in [("s1", "sc1"), ("s2", "sc1"), ("s3", "sc1"), ("s4", "sc2"),
                                                          ("s5", "sc2"), ("s6", "sc3"), ("s7", "sc3"), ("s8", "sc4"),
                                                          ("s9", "sc5"), ("s10", "sc1")]],
        "UserJourney": [{"id": f"uj{i}", "scenarioId": f"sc{i}"} for i in range(1, 6)],
        "Flow": [
            {"id": "f1", "name": "Edit a user", "userJourneyIds": ["uj1"], "stepIds": ["s1", "s2", "s3", "s10"]},
            {"id": "f2", "name": "Create from email", "userJourneyIds": ["uj2"], "stepIds": ["s4", "s5"]},
            {"id": "f3", "name": "Create from record", "userJourneyIds": ["uj3"], "stepIds": ["s6", "s7"]},
            {"id": "f4", "name": "Archive a user", "userJourneyIds": ["uj4"], "stepIds": ["s8"]},
            {"id": "f5", "name": "Change settings", "userJourneyIds": ["uj5"], "stepIds": ["s9"]},
            {"id": "f6", "name": "Pick a product", "userJourneyIds": [], "stepIds": []},
        ],
        "Page": [
            page("users", "Users List", ["f1"], ["s1"], ptype="LIST"),
            page("edit", "Edit User Dialog", ["f1"], ["s2", "s3"], ["a1"]),
            page("delete", "Delete User Dialog", ["f1"], ["s10"]),
            page("email", "Email Detail", ["f2"], ["s4"], ptype="DETAIL"),
            page("task", "Task Detail", ["f3"], ["s6"], ptype="DETAIL"),
            page("quick", "Quick Create Dialog", ["f2", "f3"], ["s5", "s7"]),
            page("archive", "Archive User Dialog", ["f4"], ["s8"]),
            page("setA", "Settings General", ["f5"], ptype="FORM"),
            page("setB", "Settings Advanced", ["f5"], ptype="FORM"),
            page("settab", "Settings Billing Tab", ["f5"], ["s9"]),
            page("orphan", "Lonely Modal", []),
            page("popup", "Product Selection Popup", ["f6"], ptype="LIST"),
        ],
        "Component": [
            comp("tpl", "FormPageLayout", "TEMPLATE", ["edit", "quick", "archive"]),
            comp("form", "Edit User Form", "ORGANISM", ["edit"], ["a0"]),
            comp("btn", "Primary Button", "ATOM", ["edit", "users", "quick"]),
            comp("inp", "Text Input", "ATOM", ["quick"]),
            comp("qf1", "Record Details Form", "ORGANISM", ["quick"]),
            comp("qf2", "Related Records Table", "ORGANISM", ["quick"], ["a5"]),
            comp("table", "Users Table", "ORGANISM", ["users"]),
        ],
    }


def write_index(tmp, nodes, cites=None):
    d = tmp / "index"
    d.mkdir(exist_ok=True)
    (d / "nodes.json").write_text(json.dumps(nodes))
    (d / "citations.json").write_text(json.dumps(cites or {}))
    return d


def run_plan(tmp, nodes, **files):
    idx = write_index(tmp, nodes)
    args = ["plan", "--index", str(idx), "--out", str(tmp / "run")]
    for k, v in files.items():
        f = tmp / f"{k}.json"
        f.write_text(json.dumps(v))
        args += [f"--{k.replace('_', '-')}", str(f)]
    out = subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads((tmp / "run" / "plan.json").read_text())


def by_name(p):
    return {r["name"]: r for r in p["repairs"]}, {u["name"]: u for u in p["unresolved"]}


def ops_of(r, op, label=None):
    return [o for o in r["ops"] if o["op"] == op and (label is None or o["label"] == label)]


def test_same_flow_parent_takes_steps_and_its_one_organism_becomes_the_component(tmp_path):
    ready, _ = by_name(run_plan(tmp_path, base_graph()))
    r = ready["Edit User Dialog"]
    assert [x["name"] for x in r["parents"]] == ["Users List"]
    assert {"P4", "F1", "S2", "C1", "C6", "C5", "C7", "A1"} <= set(r["cases"])
    up = ops_of(r, "update", "Page")[0]
    assert up["ref"] == "users" and up["links"] == [{"label": "Step", "refs": ["s2", "s3"]}]   # no Flow: already on f1
    move = {o["ref"]: o for o in ops_of(r, "move")}
    assert set(move) == {"form"}                      # Primary Button already on Users List (C5), template left (C7)
    assert move["form"]["unlink"] == [{"label": "Page", "refs": ["edit"]}]
    assert {"op": "update", "label": "Component", "ref": "form", "links": [{"label": "Action", "refs": ["a1"]}]} in r["ops"]
    assert r["ops"][-1] == {"op": "delete", "label": "Page", "ref": "edit"}


def test_one_overlay_opened_from_two_pages_splits_steps_by_flow(tmp_path):
    ready, _ = by_name(run_plan(tmp_path, base_graph()))
    r = ready["Quick Create Dialog"]
    assert sorted(x["name"] for x in r["parents"]) == ["Email Detail", "Task Detail"]
    assert "M1" in r["cases"] and r["steps"] == {"s5": ["email"], "s7": ["task"]}
    pages = {o["ref"]: o["links"] for o in ops_of(r, "update", "Page")}
    assert pages == {"email": [{"label": "Step", "refs": ["s5"]}], "task": [{"label": "Step", "refs": ["s7"]}]}
    assert "C4" in r["cases"]                         # two organisms: no wrapper, both moved to both parents
    moved = {o["ref"]: o["links"][0]["refs"] for o in ops_of(r, "move")}
    assert moved["qf1"] == ["email", "task"] and moved["inp"] == ["email", "task"] and moved["btn"] == ["email", "task"]


def test_overlay_alone_in_its_flow_uses_the_page_registry_and_the_parent_replaces_it(tmp_path):
    reg = {"Users List|LIST|Web": {"name": "Users List", "kind": "route", "routes": ["/users"],
                                   "overlays": [{"name": "ArchiveUserDialog", "legacyPage": "Archive User Dialog",
                                                 "kind": "dialog"}]}}
    ready, _ = by_name(run_plan(tmp_path, base_graph(), page_registry=reg))
    r = ready["Archive User Dialog"]
    assert {"P1", "F3", "C2"} <= set(r["cases"])
    assert ops_of(r, "update", "Page")[0]["links"] == [{"label": "Flow", "refs": ["f4"]}, {"label": "Step", "refs": ["s8"]}]
    create = ops_of(r, "create", "Component")[0]
    assert create["set"]["name"] == "Archive User Dialog" and create["set"]["type"] == "ORGANISM"
    assert create["links"][0] == {"label": "Page", "refs": ["users"]}


def test_without_registry_the_lonely_overlay_is_unresolved_not_written(tmp_path):
    _, unresolved = by_name(run_plan(tmp_path, base_graph()))
    assert unresolved["Archive User Dialog"]["reason"] == "U1"
    assert unresolved["Lonely Modal"]["reason"] == "U2"
    assert unresolved["Settings Billing Tab"]["reason"] == "U1"
    assert unresolved["Settings Billing Tab"]["flows"][0]["candidates"] == ["Settings Advanced", "Settings General"]
    assert not [f for f in os.listdir(tmp_path / "run" / "ops") if "archive" in f or "lonely" in f or "billing" in f]


def test_parents_json_resolves_a_page_with_several_candidates(tmp_path):
    ready, unresolved = by_name(run_plan(tmp_path, base_graph(), parents={"settab": {"parent": "setB", "source": "code"}}))
    assert "Settings Billing Tab" not in unresolved
    r = ready["Settings Billing Tab"]
    assert "P3" in r["cases"] and r["parents"][0]["name"] == "Settings Advanced"


def test_overlay_opened_from_an_overlay_goes_to_the_page_under_both(tmp_path):
    ready, _ = by_name(run_plan(tmp_path, base_graph(), parents={"delete": {"parent": "edit", "source": "code"}}))
    r = ready["Delete User Dialog"]
    assert r["parents"][0]["name"] == "Users List" and "P6" in r["cases"]


def test_parent_loop_is_unresolved(tmp_path):
    _, unresolved = by_name(run_plan(tmp_path, base_graph(), parents={"edit": {"parent": "delete"},
                                                                         "delete": {"parent": "edit"}}))
    assert unresolved["Edit User Dialog"]["reason"] == "U4"


def test_parent_on_another_platform_is_unresolved(tmp_path):
    g = base_graph()
    next(p for p in g["Page"] if p["id"] == "users")["platform"] = "Mobile"
    _, unresolved = by_name(run_plan(tmp_path, g, parents={"edit": {"parent": "users"}}))
    assert unresolved["Edit User Dialog"]["reason"] == "U3"


def test_existing_component_with_the_overlay_name_is_reused(tmp_path):
    g = base_graph()
    g["Component"].append(comp("named", "Edit User Dialog", "ORGANISM", []))
    ready, _ = by_name(run_plan(tmp_path, g))
    r = ready["Edit User Dialog"]
    assert "C3" in r["cases"] and r["components"]["overlayComponent"] == "named"
    assert {"op": "update", "label": "Component", "ref": "named",
            "links": [{"label": "Page", "refs": ["users"]}, {"label": "Action", "refs": ["a1"]}]} in r["ops"]


def test_step_on_no_flow_follows_its_scenario(tmp_path):
    g = base_graph()
    next(f for f in g["Flow"] if f["id"] == "f2")["stepIds"] = ["s4"]      # s5 dropped from the flow's list
    ready, _ = by_name(run_plan(tmp_path, g))
    r = ready["Quick Create Dialog"]
    assert r["steps"]["s5"] == ["email"] and "S3" in r["cases"]


def test_keep_and_popups_are_never_touched(tmp_path):
    p = run_plan(tmp_path, base_graph(), keep=["edit"])
    names = {r["name"] for r in p["repairs"]} | {u["name"] for u in p["unresolved"]}
    assert "Edit User Dialog" not in names and "Product Selection Popup" not in names


def test_scenarios_before_and_after(tmp_path):
    p = run_plan(tmp_path, base_graph())
    sc = {s["name"]: s for s in p["scenarios"]}
    assert sc["Edit a user"]["before"] == ["Delete User Dialog", "Edit User Dialog", "Users List"]
    assert "Edit User Dialog" not in sc["Edit a user"]["after"] and "Users List" in sc["Edit a user"]["after"]
    assert sc["Create a task from a record"]["after"] == ["Task Detail"]
    md = (tmp_path / "run" / "plan.md").read_text()
    assert "## Scenarios before → after" in md
    assert "| Quick Create Dialog (medium) | Email Detail, Task Detail |" in md
    assert "## Review before writing" in md


def test_batches_are_written_one_per_ready_page(tmp_path):
    p = run_plan(tmp_path, base_graph())
    files = sorted(os.listdir(tmp_path / "run" / "ops"))
    assert len(files) == len(p["repairs"]) and all(f.endswith(".json") for f in files)
    batch = json.loads((tmp_path / "run" / p["repairs"][0]["batch"]).read_text())
    assert batch["nodes"][-1]["op"] == "delete"


def apply(nodes, plan):
    """What the backend would hold after the batches: enough of sync-nodes for verify."""
    g = copy.deepcopy(nodes)
    pages = {x["id"]: x for x in g["Page"]}
    comps = {x["id"]: x for x in g["Component"]}
    for r in plan["repairs"]:
        for op in r["ops"]:
            tgt = pages if op["label"] == "Page" else comps
            if op["op"] == "delete":
                pages.pop(op["ref"], None)
                for c in comps.values():
                    c["pageIds"] = [x for x in c["pageIds"] if x != op["ref"]]
                continue
            if op["op"] == "create":
                comps[op["ref"]] = {"id": op["ref"], "name": op["set"]["name"], "type": "ORGANISM", "pageIds": [],
                                    "actionIds": [], "platform": W}
                tgt = comps
            node = tgt[op["ref"]]
            for l in op.get("unlink", []):
                node["pageIds"] = [x for x in node["pageIds"] if x not in l["refs"]]
            for l in op.get("links", []):
                field = {"Flow": "flowIds", "Step": "stepIds", "Page": "pageIds", "Action": "actionIds"}[l["label"]]
                node[field] = sorted(set(node.get(field, [])) | set(l["refs"]))
    g["Page"], g["Component"] = list(pages.values()), list(comps.values())
    return g


def test_verify_passes_after_the_planned_batches(tmp_path):
    nodes = base_graph()
    reg = {"U|LIST|Web": {"name": "Users List", "kind": "route",
                          "overlays": [{"name": "X", "legacyPage": "Archive User Dialog", "kind": "dialog"}]}}
    p = run_plan(tmp_path, nodes, page_registry=reg)
    after = tmp_path / "after"
    after.mkdir()
    (after / "nodes.json").write_text(json.dumps(apply(nodes, p)))
    out = subprocess.run([sys.executable, SCRIPT, "verify", "--before", str(tmp_path / "index"), "--after", str(after),
                          "--plan", str(tmp_path / "run" / "plan.json")], capture_output=True, text=True)
    assert out.returncode == 0, out.stdout


def test_verify_catches_a_lost_step(tmp_path):
    nodes = base_graph()
    p = run_plan(tmp_path, nodes)
    after_nodes = apply(nodes, p)
    users = next(x for x in after_nodes["Page"] if x["id"] == "users")
    users["stepIds"] = ["s1"]                          # the moved steps never arrived
    after = tmp_path / "after"
    after.mkdir()
    (after / "nodes.json").write_text(json.dumps(after_nodes))
    out = subprocess.run([sys.executable, SCRIPT, "verify", "--before", str(tmp_path / "index"), "--after", str(after),
                          "--plan", str(tmp_path / "run" / "plan.json")], capture_output=True, text=True)
    report = json.loads(out.stdout)
    assert out.returncode == 1
    assert any("not on parent users" in pr.get("issue", "") for pr in report["problems"])
    assert any(pr.get("issue") == "steps on a page before, on none after" for pr in report["problems"])


def test_every_case_code_has_a_meaning():
    assert set(orp.CASES).isdisjoint(orp.UNRESOLVED)
    assert all(v for v in {**orp.CASES, **orp.UNRESOLVED}.values())


def test_a_real_page_on_the_same_flow_makes_the_parent_ambiguous(tmp_path):
    g = base_graph()
    next(p for p in g["Page"] if p["id"] == "popup")["flowIds"] = ["f1"]   # a popup window is a page too
    _, unresolved = by_name(run_plan(tmp_path, g))
    u = unresolved["Edit User Dialog"]
    assert u["reason"] == "U1" and u["flows"][0]["candidates"] == ["Product Selection Popup", "Users List"]


def test_single_parent_fallback_is_s5_and_needs_no_review(tmp_path):
    g = base_graph()
    next(f for f in g["Flow"] if f["id"] == "f1")["stepIds"] = ["s1"]      # s2, s3 on no flow list
    next(s for s in g["Step"] if s["id"] == "s2")["scenarioId"] = "nope"
    ready, _ = by_name(run_plan(tmp_path, g))
    r = ready["Edit User Dialog"]
    assert "S5" in r["cases"] and "S4" not in r["cases"] and "R2" not in r["review"]


def test_review_flags_a_panel_parent_and_name_only_matches(tmp_path):
    g = base_graph()
    next(p for p in g["Page"] if p["id"] == "users")["name"] = "Users Side Panel"
    ready, _ = by_name(run_plan(tmp_path, g))
    r = ready["Edit User Dialog"]
    assert {"R1", "R5"} <= set(r["review"])
    p = json.loads((tmp_path / "run" / "plan.json").read_text())
    assert p["repairs"][0]["review"]                         # pages to review come first


def test_several_pages_per_batch_keep_unique_refs(tmp_path):
    p = run_plan(tmp_path, base_graph(), page_registry={"U|LIST|Web": {"name": "Users List", "kind": "route",
        "overlays": [{"name": "X", "legacyPage": "Archive User Dialog", "kind": "dialog"}]}})
    single = len(os.listdir(tmp_path / "run" / "ops"))
    idx = tmp_path / "index"
    reg = tmp_path / "page_registry.json"
    out = subprocess.run([sys.executable, SCRIPT, "plan", "--index", str(idx), "--out", str(tmp_path / "run2"),
                          "--page-registry", str(reg), "--pages-per-batch", "10"], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    files = os.listdir(tmp_path / "run2" / "ops")
    assert len(files) == 1 and single == len(p["repairs"]) > 1
    ops = json.loads((tmp_path / "run2" / "ops" / files[0]).read_text())["nodes"]
    refs = [o["ref"] for o in ops if o["op"] == "create"]
    assert len(refs) == len(set(refs))


def test_existing_orphan_components_are_reported(tmp_path):
    g = base_graph()
    g["Component"].append(comp("lost", "Old Banner", "MOLECULE", []))
    p = run_plan(tmp_path, g)
    assert p["summary"]["orphanComponentsBackendWillPrune"] == 1 and p["orphanComponents"] == ["Old Banner"]
    assert "already on no page" in (tmp_path / "run" / "plan.md").read_text()
