"""graph_index verify (list fields, Page.routes) and impact --grep on Pages.

Run: python3 -m pytest skills/update-graph/scripts/test_graph_index.py
"""
import importlib.util
import json
import os
import subprocess
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("graph_index", os.path.join(HERE, "graph_index.py"))
gi = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gi)

PAGE = "page-1"


def write_index(d, pages, **extra):
    os.makedirs(d, exist_ok=True)
    nodes = dict({"Page": pages}, **extra)
    json.dump(nodes, open(os.path.join(d, "nodes.json"), "w"))
    json.dump({}, open(os.path.join(d, "by_file.json"), "w"))
    return d


def run_verify(tmp_path, capsys, before_routes, after_page, *sets):
    """sets: the `set` of each routes update op, in write order (one ops file each)."""
    before = write_index(str(tmp_path / "before"), [{"id": PAGE, "name": "Orders", "routes": before_routes}])
    after = write_index(str(tmp_path / "after"), [dict({"id": PAGE, "name": "Orders"}, **after_page)])
    payloads = []
    for i, s in enumerate(sets):
        p = tmp_path / f"ops{i}.json"
        p.write_text(json.dumps({"nodes": [{"op": "update", "label": "Page", "ref": PAGE, "set": s}]}))
        payloads.append(f"ops:{p}")
    with pytest.raises(SystemExit) as e:
        gi.verify(types.SimpleNamespace(before=before, after=after, payload=payloads))
    report = json.loads(capsys.readouterr().out)
    assert (e.value.code == 0) == report["ok"]
    return report


def not_applied(report):
    return [(x["id"], x["field"]) for x in report["updatesNotApplied"]]


# ── verify: null clears ──────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("after_page", [{}, {"routes": None}, {"routes": []}, {"routes": "[]"}])
def test_null_cleared(tmp_path, capsys, after_page):
    r = run_verify(tmp_path, capsys, ["/orders"], after_page, {"routes": None})
    assert r["ok"], r


@pytest.mark.parametrize("stale", [["/orders"], "['/orders']", "/orders"])
def test_null_still_present_is_reported(tmp_path, capsys, stale):
    r = run_verify(tmp_path, capsys, ["/orders"], {"routes": stale}, {"routes": None})
    assert not_applied(r) == [(PAGE, "routes")]


def test_null_on_non_list_field_is_not_checked(tmp_path, capsys):
    r = run_verify(tmp_path, capsys, ["/orders"], {"description": "old"}, {"description": None})
    assert r["ok"], r


# ── verify: an empty list is ignored by the backend ──────────────────────────────────────────────

def test_empty_list_is_reported_as_an_ignored_clear(tmp_path, capsys):
    # [] keeps the stored routes, so a Page meant to lose them still has them: the clear must be sent as null
    r = run_verify(tmp_path, capsys, ["/orders"], {"routes": ["/orders"]}, {"routes": []})
    assert not r["ok"] and not_applied(r) == []
    assert r["routeClearsIgnored"] == [{"label": "Page", "id": PAGE, "routes": []}]


def test_junk_list_is_not_taken_as_a_clear(tmp_path, capsys):
    r = run_verify(tmp_path, capsys, ["/orders"], {"routes": ["/orders"]}, {"routes": ["  ", 5]})
    assert r["ok"] and r["routeClearsIgnored"] == [], r


@pytest.mark.parametrize("routes", [None, []])
def test_design_payload_page_clearing_routes_is_reported(tmp_path, capsys, routes):
    before = write_index(str(tmp_path / "before"), [{"id": PAGE, "name": "Orders", "routes": ["/orders"]}])
    after = write_index(str(tmp_path / "after"), [{"id": PAGE, "name": "Orders", "routes": ["/orders"]}])
    p = tmp_path / "design.json"
    page = {"name": "Orders", "pageType": "LIST", "routes": routes}
    p.write_text(json.dumps({"userJourneys": [{"name": "J", "flows": [{"name": "F", "pages": [page]}]}]}))
    with pytest.raises(SystemExit) as e:
        gi.verify(types.SimpleNamespace(before=before, after=after, payload=[f"design:{p}"]))
    report = json.loads(capsys.readouterr().out)
    assert e.value.code == 1 and not report["ok"]
    assert report["routeClearsIgnored"] == [{"label": "Page", "name": "Orders", "routes": routes}]


def test_design_payload_page_with_routes_is_not_reported():
    body = {"userJourneys": [{"flows": [{"pages": [{"name": "A", "routes": ["/a"]}, {"name": "B"}]}]}]}
    assert gi.design_route_clears(body) == []


def test_empty_list_after_a_real_list_keeps_the_earlier_value(tmp_path, capsys):
    # [] is ignored, so the list sent before it is what must be stored
    r = run_verify(tmp_path, capsys, [], {"routes": ["/a"]}, {"routes": ["/a"]}, {"routes": ["  ", 5]})
    assert r["ok"], r
    r = run_verify(tmp_path, capsys, [], {"routes": ["/old"]}, {"routes": ["/a"]}, {"routes": []})
    assert not_applied(r) == [(PAGE, "routes")]


# ── verify: missing key ──────────────────────────────────────────────────────────────────────────

def test_missing_key_for_non_empty_list_is_reported(tmp_path, capsys):
    r = run_verify(tmp_path, capsys, None, {}, {"routes": ["/orders"]})
    assert not_applied(r) == [(PAGE, "routes")]


def test_missing_key_for_text_field_keeps_old_behaviour(tmp_path, capsys):
    r = run_verify(tmp_path, capsys, None, {}, {"description": "new"})
    assert r["ok"], r


def test_null_stored_for_non_empty_list_is_reported(tmp_path, capsys):
    r = run_verify(tmp_path, capsys, None, {"routes": None}, {"routes": ["/orders"]})
    assert not_applied(r) == [(PAGE, "routes")]


# ── verify: backend cleaning ─────────────────────────────────────────────────────────────────────

def test_order_and_duplicates_ignored(tmp_path, capsys):
    r = run_verify(tmp_path, capsys, [], {"routes": ["/b", "/a"]}, {"routes": [" /a", "/b", "/a ", "", 7]})
    assert r["ok"], r


def test_repr_string_stored(tmp_path, capsys):
    r = run_verify(tmp_path, capsys, [], {"routes": "['/a', \"/it's\"]"}, {"routes": ["/it's", "/a"]})
    assert r["ok"], r


def test_string_sent_is_one_route(tmp_path, capsys):
    r = run_verify(tmp_path, capsys, [], {"routes": ["/a"]}, {"routes": " /a "})
    assert r["ok"], r


def test_caps_applied(tmp_path, capsys):
    long_route = "/" + "x" * 300
    sent = [long_route] + [f"/r{i}" for i in range(25)]
    stored = [f"/r{i}" for i in range(20)]
    r = run_verify(tmp_path, capsys, [], {"routes": stored}, {"routes": sent})
    assert r["ok"], r


def test_wrong_list_reported(tmp_path, capsys):
    r = run_verify(tmp_path, capsys, ["/a"], {"routes": ["/a"]}, {"routes": ["/b"]})
    assert not_applied(r) == [(PAGE, "routes")]


def test_clean_list_other_fields_keep_current_cleaning():
    assert gi.clean_list("tags", [" a", "", 3, "a"]) == ["a", "3"]
    assert len(gi.clean_list("tags", ["x" * 400] * 1 + [str(i) for i in range(30)])) == 31


# ── impact --grep on Pages ───────────────────────────────────────────────────────────────────────

@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    git = ["git", "-C", str(r), "-c", "user.email=t@t", "-c", "user.name=t"]
    (r / "a.txt").write_text("1")
    subprocess.run(git + ["init", "-q"], check=True)
    subprocess.run(git + ["add", "."], check=True)
    subprocess.run(git + ["commit", "-qm", "one"], check=True)
    (r / "a.txt").write_text("2")
    subprocess.run(git + ["commit", "-qam", "two"], check=True)
    return str(r)


def run_impact(tmp_path, capsys, repo, pages, grep):
    idx = write_index(str(tmp_path / "index"), pages)
    gi.impact(types.SimpleNamespace(index=idx, repo=repo, range="HEAD~1..HEAD", cite_prefix="repo", grep=grep,
                                    shared_threshold=15))
    out = json.loads(capsys.readouterr().out)
    return {o["node"]: o["files"] for o in out["otherNodes"]}


def test_grep_int_routes_does_not_crash(tmp_path, capsys, repo):
    hits = run_impact(tmp_path, capsys, repo, [{"id": "p1", "name": "Codes", "routes": 404},
                                              {"id": "p2", "name": "X", "routes": ["/orders/:id"]}], ["404"])
    assert hits == {"Page:p1": ["text:404"]}


def test_grep_repr_string_with_quote(tmp_path, capsys, repo):
    hits = run_impact(tmp_path, capsys, repo, [{"id": "p1", "name": "X", "routes": "['/a', \"/it's\"]"}],
                      ["/it's"])
    assert hits == {"Page:p1": ["text:/it's"]}


def test_grep_unparsable_list_string_searched_raw(tmp_path, capsys, repo):
    hits = run_impact(tmp_path, capsys, repo, [{"id": "p1", "name": "X", "routes": "[/broken"}], ["/broken"])
    assert hits == {"Page:p1": ["text:/broken"]}


def test_grep_bad_regex_escapes_only_that_term(tmp_path, capsys, repo):
    pages = [{"id": "p1", "name": "X", "routes": ["/users/("]},
             {"id": "p2", "name": "Y", "routes": ["/orders/42"]}]
    hits = run_impact(tmp_path, capsys, repo, pages, ["/users/(", r"/orders/\d+"])
    # the good term still works as a regex (it would not match literally)
    assert hits == {"Page:p1": ["text:/users/("], "Page:p2": ["text:/orders/42"]}


def test_grep_matches_api_text_literally_when_the_term_holds_regex_characters(tmp_path, capsys, repo):
    idx = write_index(str(tmp_path / "index"), [],
                      Scenario=[{"id": "sc1", "scenario": "Leads"}],
                      Step=[{"id": "st1", "step": "Open", "scenarioId": "sc1"}],
                      Action=[{"id": "a1", "action": "Load", "stepId": "st1"}],
                      Api=[{"id": "api1", "url": "/index.php?module=Leads", "actionId": "a1"}])
    gi.impact(types.SimpleNamespace(index=idx, repo=repo, range="HEAD~1..HEAD", cite_prefix="repo",
                                    grep=["/index.php?module=Leads"], shared_threshold=15))
    out = json.loads(capsys.readouterr().out)
    assert [(s["scenarioId"], s["files"]) for s in out["scenarios"]] == [("sc1", ["text:/index.php?module=Leads"])]
