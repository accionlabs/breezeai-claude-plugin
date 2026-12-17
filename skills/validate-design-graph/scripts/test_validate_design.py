"""overlay_pages: a Page is a route; dialogs, drawers, tabs and wizard steps saved as Pages are flagged.

Run: python3 -m pytest skills/validate-design-graph/scripts/test_validate_design.py
"""
import importlib.util
import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "validate-design.py")
_spec = importlib.util.spec_from_file_location("validate_design", SCRIPT)
vd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vd)


def page(name, file=None, description="What the screen shows.", **kw):
    node = {"id": name.lower().replace(" ", "-"), "name": name, "pageType": "FORM", "flowIds": ["f1"],
            "description": description, **kw}
    if file:
        node["citations"] = [{"type": "code", "name": file, "reference": f"webui/{file}"}]
    return node


def flagged(pages, page_registry=None, component_registry=None):
    items, _ = vd.find_overlay_pages(pages, page_registry, component_registry)
    return {i["name"]: i for i in items}


@pytest.mark.parametrize("path", [
    "src/EditUserDialog.tsx", "src/app/users/edit-user-dialog.component.ts", "src/edit_user_modal.jsx",
    "src/UserSidePanel.tsx", "src/ShareTabPanel.tsx", "src/billing-tab.component.ts",
    "src/PaymentStep.vue", "src/Step2.tsx", "src/step-3.component.html", "src/OnboardingWizardStep.tsx",
    "src/HTMLDialog.tsx", "src/app/tabs/general.tsx", "src/features/modals/Share.tsx",
])
def test_overlay_files(path):
    assert vd._is_overlay_file(path)


@pytest.mark.parametrize("path", [
    "src/Table.tsx", "src/Stepper.tsx", "src/Tabular.tsx", "src/Multimodal.tsx", "src/pages/Settings.tsx",
    "src/Catalog.tsx", "src/BalanceSheet.tsx", "src/AdminPanel.tsx", "src/Desktop.tsx", "src/Prefab.tsx",
    "docs/dialogs.md", "", "src/SharePopUp.tsx", "src/ProductPopup.php.tsx", "src/popups/Pick.tsx",
])
def test_screen_files(path):
    assert not vd._is_overlay_file(path)


@pytest.mark.parametrize("text,hit", [
    ("A dialog that edits users.", True), ("Modal for sharing.", True), ("Drawer shown when saving.", True), ("Pop-up shown when saving.", False),
    ("Side panel showing the schema.", True), ("A small confirmation dialog.", True), ("Dialog", True),
    ("Shows the dialog history log.", False), ("Lists every modal setting in a table", False),
    ("Dashboard with overlay charts", False), ("The settings screen.", False),
])
def test_overlay_descriptions(text, hit):
    assert bool(vd.OVERLAY_DESCRIPTION.search(text)) is hit


@pytest.mark.parametrize("name", ["Admin Panel", "Balance Sheet", "Expense Form", "Project Detail", "Dialog Settings", "Product Selection Popup",
                                  "Share Pop-up"])
def test_screens_people_navigate_to_are_not_flagged(name):
    assert flagged([page(name)]) == {}


def test_name_only_is_medium():
    item = flagged([page("Billing Tab")])["Billing Tab"]
    assert item["confidence"] == "medium"
    assert item["signals"] == ["name ends in 'Tab'"]


def test_overlay_file_is_high():
    item = flagged([page("Edit User", "src/app/users/dialogs/edit-user/edit-user.component.ts")])["Edit User"]
    assert item["confidence"] == "high"


def test_description_only_is_low():
    assert flagged([page("Schema Viewer", description="A side panel that shows the schema.")])["Schema Viewer"][
        "confidence"] == "low"


def test_two_weak_signals_are_high():
    item = flagged([page("Share Section", description="A dialog that shares the project.")])["Share Section"]
    assert item["confidence"] == "high" and len(item["signals"]) == 2


def test_shared_file_without_registry_is_low_on_both():
    found = flagged([page("Project List", "src/pages/projects-list.tsx"),
                     page("Create Project", "src/pages/projects-list.tsx")])
    assert found["Create Project"]["confidence"] == found["Project List"]["confidence"] == "low"
    assert found["Create Project"]["suggestedParent"] == ["Project List"]


ROUTES = {
    "Project List|LIST|WEB": {"name": "Project List", "kind": "route", "sourceFile": "src/pages/projects-list.tsx",
                              "overlays": [{"name": "ShareProjectDialog", "legacyPage": "Share Project",
                                            "kind": "dialog", "sourceFile": "src/pages/ShareProjectDialog.tsx"}]},
    "Onboarding Section|FORM|WEB": {"name": "Onboarding Section", "kind": "route", "sourceFile": "src/onboarding.tsx"},
}


def test_inline_dialog_in_a_route_file_is_high_with_the_registry():
    found = flagged([page("Project List", "src/pages/projects-list.tsx"),
                     page("Create Project", "src/pages/projects-list.tsx")], ROUTES)
    assert "Project List" not in found
    assert found["Create Project"]["confidence"] == "high"
    assert found["Create Project"]["suggestedParent"] == ["Project List"]


def test_registry_route_is_exempt_even_with_an_overlay_name():
    items, exempt = vd.find_overlay_pages([page("Onboarding Section"), page("Onboarding Section Page")], ROUTES)
    assert items == [] and exempt == 2


def test_legacy_page_in_the_page_registry_is_high():
    item = flagged([page("Share Project")], ROUTES)["Share Project"]
    assert item["confidence"] == "high" and item["suggestedParent"] == ["Project List"]


def test_overlay_entry_of_an_old_page_registry_is_high():
    old = {"Create Project Dialog|FORM|WEB": {"name": "Create Project Dialog", "kind": "dialog",
                                              "openedFrom": ["Project List"], "sourceFile": "src/CreateProject.tsx"}}
    item = flagged([page("Create Project", "src/CreateProject.tsx")], old)["Create Project"]
    assert item["confidence"] == "high" and item["suggestedParent"] == ["Project List"]


def test_component_registry_kind_matches_by_name_ignoring_spaces():
    comps = {"ORGANISM": {"SchemaViewer": {"name": "SchemaViewer", "kind": "panel", "openedFrom": ["/schema"],
                                           "sourceFile": "src/x/SchemaViewer.tsx"}}}
    item = flagged([page("Schema Viewer")], component_registry=comps)["Schema Viewer"]
    assert item["confidence"] == "high" and item["suggestedParent"] == ["/schema"]


def test_component_without_kind_does_not_flag():
    comps = {"ORGANISM": {"ProjectList": {"name": "ProjectList", "sourceFile": "src/pages/projects-list.tsx"}}}
    assert flagged([page("Project List", "src/pages/projects-list.tsx")], component_registry=comps) == {}


def test_same_file_matches_across_repo_prefix_only_at_a_folder_boundary():
    assert vd._same_file("webui/src/a/X.tsx", "src/a/X.tsx")
    assert not vd._same_file("webui/src/a/MyX.tsx", "X.tsx")
    assert not vd._same_file("", "src/a/X.tsx")


def run_cli(tmp_path, pages, *extra):
    graph = tmp_path / "design.json"
    graph.write_text(json.dumps({"UserJourney": [{"id": "u1", "name": "J", "scenarioId": "s1"}],
                                 "Flow": [{"id": "f1", "name": "F", "modality": "WEB", "userJourneyIds": ["u1"]}],
                                 "Page": pages, "Component": []}))
    return subprocess.run([sys.executable, SCRIPT, str(graph), *extra], capture_output=True, text=True)


def test_report_counts_high_and_medium_only(tmp_path):
    out = run_cli(tmp_path, [page("Edit User", "src/EditUserDialog.tsx"), page("Billing Tab"),
                             page("Schema Viewer", description="A side panel that shows the schema."),
                             page("Admin Panel")])
    check = json.loads(out.stdout)["checks"]["overlay_pages"]
    assert (check["count"], check["high"], check["medium"], check["low"]) == (2, 1, 1, 1)
    assert [i["name"] for i in check["items"]] == ["Edit User", "Billing Tab", "Schema Viewer"]
    assert check["registries"] == {"page": False, "component": False}


def test_cli_reads_the_registries(tmp_path):
    reg = tmp_path / "existingpages.json"
    reg.write_text(json.dumps(ROUTES))
    out = run_cli(tmp_path, [page("Onboarding Section"), page("Share Project")], "--page-registry", str(reg))
    check = json.loads(out.stdout)["checks"]["overlay_pages"]
    assert check["routeExempt"] == 1 and [i["name"] for i in check["items"]] == ["Share Project"]
    assert check["registries"]["page"] is True


def test_cli_missing_registry_file_fails(tmp_path):
    out = run_cli(tmp_path, [page("Billing Tab")], "--component-registry", str(tmp_path / "missing.json"))
    assert out.returncode == 1 and "--component-registry file not found" in out.stderr
