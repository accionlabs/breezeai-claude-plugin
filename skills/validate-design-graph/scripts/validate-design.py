#!/usr/bin/env python3
"""
Validate a design graph exported from Breeze MCP.

Usage:
    python3 validate-design.py <design-nodes-json-file> [output-json-file] [--functional <functional-graph-json>]
        [--page-registry <existingpages.json>] [--component-registry <existingcomponents.json>]

Input:
    design-nodes-json-file: JSON file with all design nodes (UserJourney, Flow, Page, Component).
    output-json-file:       Where to write the report (default: stdout).
    --functional:           Optional functional graph JSON to cross-validate linkage.
    --page-registry:        Optional existingpages.json: sharpens the overlay-pages check (routes are exempt).
    --component-registry:   Optional existingcomponents.json: components with a `kind` mark overlay files.

Output: A JSON report with all validation results.

Exit codes:
    0 = validation complete (may have findings)
    1 = input error (file not found, parse failure)
"""

import json
import re
import sys
import os
from collections import Counter, defaultdict
from datetime import datetime, timezone
from itertools import combinations


# --- Valid enum values ---
VALID_MODALITIES = {"WEB", "MOBILE", "TABLET", "DESKTOP", "VOICE", "API", "KIOSK", "WATCH", "TV"}
VALID_PAGE_TYPES = {"LIST", "DETAIL", "FORM", "DASHBOARD"}
VALID_COMPONENT_TYPES = {"ATOM", "MOLECULE", "ORGANISM", "TEMPLATE"}
VALID_LAYOUT_TYPES = {"GRID", "FLEX", "SIDEBAR", "FULL"}

EXPECTED_TEMPLATES = {
    "FORM": "FormPageLayout",
    "LIST": "ListPageLayout",
    "DETAIL": "DetailPageLayout",
    "DASHBOARD": "DashboardLayout",
}

# A Page is a route. A Page whose name ends in one of these is an overlay or a part of a screen.
# Panel, Sheet and Form are left out: "Admin Panel", "Balance Sheet" and "Expense Form" are
# screens people navigate to.
PART_OF_SCREEN = re.compile(
    r"\b(dialog|modal|popup|pop-up|popover|drawer|overlay|tab|section|wizard step|step \d+)\s*$",
    re.IGNORECASE,
)
# The file a Page cites is an overlay when the last word of its name is one of these (EditUserDialog.tsx,
# edit-user-dialog.component.ts, BillingTab.vue, PaymentStep.tsx, Step2.tsx) or its last two are (UserSidePanel.tsx).
# Whole words only, so Multimodal.tsx and Stepper.tsx are not. Same exclusions as PART_OF_SCREEN.
OVERLAY_FILE_WORDS = {"dialog", "modal", "popup", "popover", "drawer", "overlay", "tab", "step"}
OVERLAY_FILE_PAIRS = {("side", "panel"), ("tab", "panel"), ("pop", "up"), ("wizard", "step")}
UI_FILE = re.compile(r"\.(tsx|jsx|ts|js|vue|svelte|html)$", re.IGNORECASE)
OVERLAY_DIR = re.compile(r"(^|/)(dialogs|modals|drawers|sheets|overlays|popups|tabs|steps|wizard)/", re.IGNORECASE)
# The description says what the Page is: "A dialog that…", "Modal for…", "Pop-up shown when…". Not "Shows the
# dialog history" or "Lists every modal setting", where the word names something else.
OVERLAY_DESCRIPTION = re.compile(
    r"^\s*(an?\s+|the\s+)?(\w+\s+){0,2}?(dialog|modal|pop-?up|popover|drawer|side panel|overlay)"
    r"\s*(that|which|for|to|where|when|shown|opened|used|with|listing|showing|,|\.|$)",
    re.IGNORECASE,
)
OVERLAY_KINDS = {"dialog", "drawer", "panel", "tab", "step"}

MIN_SUPPORTING_COMPONENTS = {
    "TEMPLATE": 2,
    "ORGANISM": 2,
    "MOLECULE": 2,
    "ATOM": 0,
}

# Synonyms for near-duplicate detection — word pairs that are semantically
# equivalent in UI/design contexts. Checked bidirectionally.
SYNONYM_PAIRS = [
    ("login", "signin"), ("login", "sign-in"), ("signin", "sign-in"),
    ("logout", "signout"), ("logout", "sign-out"), ("signout", "sign-out"),
    ("register", "signup"), ("register", "sign-up"), ("signup", "sign-up"),
    ("search", "find"), ("delete", "remove"),
    ("edit", "modify"), ("edit", "update"),
    ("list", "table"), ("detail", "details"), ("detail", "view"),
    ("form", "input"), ("dialog", "modal"), ("drawer", "panel"),
    ("btn", "button"), ("nav", "navigation"), ("img", "image"),
    ("pwd", "password"), ("auth", "authentication"),
    ("config", "configuration"), ("info", "information"),
]
_SYNONYM_MAP = defaultdict(set)
for a, b in SYNONYM_PAIRS:
    _SYNONYM_MAP[a].add(b)
    _SYNONYM_MAP[b].add(a)


def _tokenize(name):
    """Split a PascalCase/camelCase/kebab/snake name into lowercase tokens."""
    # Insert space before uppercase runs: "LoginForm" -> "Login Form"
    s = re.sub(r'([a-z])([A-Z])', r'\1 \2', name)
    s = re.sub(r'([A-Z]+)([A-Z][a-z])', r'\1 \2', s)
    # Split on non-alphanumeric
    tokens = re.split(r'[^a-zA-Z0-9]+', s.lower())
    return set(t for t in tokens if t)


def _replace_synonyms(tokens):
    """Expand each token with its synonyms for comparison."""
    canonical = set()
    for t in tokens:
        canonical.add(t)
        canonical.update(_SYNONYM_MAP.get(t, set()))
    return canonical


def _similarity(name_a, name_b):
    """
    Token-set similarity with synonym expansion.
    Returns a float 0.0–1.0.
    """
    tokens_a = _tokenize(name_a)
    tokens_b = _tokenize(name_b)
    if not tokens_a or not tokens_b:
        return 0.0

    # Direct token overlap
    intersection = tokens_a & tokens_b
    union = tokens_a | tokens_b
    direct = len(intersection) / len(union) if union else 0.0

    # Synonym-expanded overlap
    expanded_a = _replace_synonyms(tokens_a)
    expanded_b = _replace_synonyms(tokens_b)
    syn_intersection = expanded_a & expanded_b
    syn_union = expanded_a | expanded_b
    synonym = len(syn_intersection) / len(syn_union) if syn_union else 0.0

    # Use the higher score
    return max(direct, synonym)


def _platform_key(platform):
    """Canonical platform, as the backend stores it: trimmed, lowercase, blank → 'default'."""
    return (platform or "").strip().lower() or "default"


def _all_user_journeys(nodes_by_label, user_journeys):
    """
    Every platform's journeys (AllUserJourneys) plus this run's, one entry per id: paging
    overlaps, or the filtered and unfiltered lists joined, would otherwise report one journey
    as its own duplicate.
    """
    out, seen = [], set()
    for uj in (nodes_by_label.get("AllUserJourneys") or []) + user_journeys:
        uid = uj.get("id")
        if uid in seen:
            continue
        if uid:
            seen.add(uid)
        out.append(uj)
    return out


def _find_near_duplicates(nodes, name_key="name", group_keys=None, threshold=0.6):
    """
    Find near-duplicate nodes by fuzzy name matching.
    Only compares nodes on the SAME platform — cross-platform name
    similarities are expected and not flagged.

    Args:
        nodes: list of node dicts
        name_key: field to compare
        group_keys: optional list of fields to include in output for context
        threshold: similarity threshold (0.6 = 60% token overlap)

    Returns list of near-duplicate pairs with similarity scores.
    """
    near_dupes = []
    seen_exact = set()

    # Group nodes by platform, then only compare within each group
    by_platform = defaultdict(list)
    for n in nodes:
        if n.get(name_key):
            platform = _platform_key(n.get("platform"))
            by_platform[platform].append((n.get(name_key, ""), n))

    for platform, named in by_platform.items():
        for (name_a, node_a), (name_b, node_b) in combinations(named, 2):
            # Skip exact duplicates (caught by CHECK 3)
            if name_a.lower() == name_b.lower():
                continue

            sim = _similarity(name_a, name_b)
            if sim >= threshold:
                pair_key = (platform, tuple(sorted([name_a.lower(), name_b.lower()])))
                if pair_key in seen_exact:
                    continue
                seen_exact.add(pair_key)

                entry = {
                    "name_a": name_a,
                    "name_b": name_b,
                    "id_a": node_a.get("id"),
                    "id_b": node_b.get("id"),
                    "platform": platform,
                    "similarity": round(sim, 2),
                }
                if group_keys:
                    for gk in group_keys:
                        entry[f"{gk}_a"] = node_a.get(gk)
                        entry[f"{gk}_b"] = node_b.get(gk)
                near_dupes.append(entry)

    # Sort by similarity descending
    near_dupes.sort(key=lambda x: x["similarity"], reverse=True)
    return near_dupes


def parse_design_file(filepath):
    """Parse the design graph JSON file into a list of nodes."""
    with open(filepath, "r", encoding="utf-8") as f:
        data = json.load(f)

    # Handle MCP tool output wrapping: [{type, text}] -> text -> ...
    if isinstance(data, list) and len(data) > 0 and isinstance(data[0], dict):
        if "text" in data[0]:
            text = data[0]["text"]
            data = json.loads(text)
            if isinstance(data, list) and len(data) > 0 and "text" in data[0]:
                data = json.loads(data[0]["text"])
            if isinstance(data, list) and len(data) > 0:
                result = data[0]
                data = result.get("data", result)
    return data


def parse_nodes_by_label(data):
    """
    Extract nodes grouped by label from the design graph data.
    Handles multiple input formats:
    - Dict with label keys: {"UserJourney": [...], "Flow": [...], ...}
    - List of nodes with a "label" field
    - Dict with "nodes" key containing a list
    """
    labels = {"UserJourney": [], "Flow": [], "Page": [], "Component": [], "AllUserJourneys": []}

    if isinstance(data, dict):
        for label in labels:
            if label in data:
                items = data[label]
                if isinstance(items, list):
                    labels[label] = items
        if all(len(v) == 0 for v in labels.values()):
            # Try "nodes" key
            nodes = data.get("nodes", data.get("data", []))
            if isinstance(nodes, list):
                for n in nodes:
                    lbl = n.get("label", n.get("type", ""))
                    if lbl in labels:
                        labels[lbl].append(n)
    elif isinstance(data, list):
        for n in data:
            if isinstance(n, dict):
                lbl = n.get("label", n.get("type", ""))
                if lbl in labels:
                    labels[lbl].append(n)

    return labels


def _cited_files(node):
    """The file paths a node cites (citation `reference` is "<repo>/<path>", `name` the path)."""
    files = []
    for c in node.get("citations") or []:
        if isinstance(c, dict) and (c.get("type") in (None, "code")):
            for key in ("reference", "name"):
                if c.get(key):
                    files.append(str(c[key]).strip().replace("\\", "/"))
    return files


def _is_overlay_file(path):
    """Whether a cited UI file is a dialog, drawer, side panel, tab or wizard step, by its folder or name."""
    if not UI_FILE.search(path or ""):
        return False
    if OVERLAY_DIR.search(path):
        return True
    base = re.sub(r"(\.component)?\.[a-z]+$", "", path.rsplit("/", 1)[-1], flags=re.IGNORECASE)
    words = [w.lower() for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", base)]
    while words and words[-1].isdigit():  # Step2, step-3
        words.pop()
    return bool(words) and (words[-1] in OVERLAY_FILE_WORDS or tuple(words[-2:]) in OVERLAY_FILE_PAIRS)


def _same_file(a, b):
    """One path is the other, or ends with it at a folder boundary ("repo/src/x.tsx" vs "src/x.tsx")."""
    if not a or not b:
        return False
    a, b = a.lower().lstrip("./"), b.lower().lstrip("./")
    longer, shorter = (a, b) if len(a) >= len(b) else (b, a)
    return longer == shorter or longer.endswith("/" + shorter)


def _norm_name(name):
    """"Schema Viewer", "SchemaViewer" and "Schema Viewer Page" compare equal."""
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\s*page$", "", (name or "").strip().lower()))


def _registry_overlays(page_registry, component_registry):
    """Overlays the registries know, as (name, sourceFile, parent pages, source) rows."""
    rows = []
    for entry in (page_registry or {}).values():
        if not isinstance(entry, dict):
            continue
        kind = (entry.get("kind") or "route").lower()
        if kind != "route":  # registry made before 3.24.0: the overlay is an entry of its own
            rows.append((entry.get("name"), entry.get("sourceFile"), entry.get("openedFrom") or [],
                         f"page registry lists it as a {kind}, not a route"))
        for ov in entry.get("overlays") or []:
            for nm in (ov.get("name"), ov.get("legacyPage")):
                if nm:
                    rows.append((nm, ov.get("sourceFile"), [entry.get("name")],
                                 f"page registry lists it as an overlay of '{entry.get('name')}'"))
    for level in (component_registry or {}).values():
        if not isinstance(level, dict):
            continue
        for nm, comp in level.items():
            if isinstance(comp, dict) and (comp.get("kind") or "").lower() in OVERLAY_KINDS:
                rows.append((comp.get("name") or nm, comp.get("sourceFile"), comp.get("openedFrom") or [],
                             f"component registry has it as a {comp['kind']} component"))
    return rows


def find_overlay_pages(pages, page_registry=None, component_registry=None):
    """Pages that are really a part of a screen, each with the signals that say so.

    Returns (items, route_exempt): items sorted high → low confidence; route_exempt counts Pages the
    page registry lists as routes, which are never flagged.
    """
    routes = {}
    for entry in (page_registry or {}).values():
        if isinstance(entry, dict) and (entry.get("kind") or "route").lower() == "route" and entry.get("name"):
            routes[_norm_name(entry["name"])] = entry
    known = _registry_overlays(page_registry, component_registry)

    files_of = {id(p): _cited_files(p) for p in pages}
    # Pages by cited file's base name, so finding Pages that share a file is not a scan of every pair.
    by_base = defaultdict(list)
    for p in pages:
        for f in set(files_of[id(p)]):
            by_base[f.lower().rsplit("/", 1)[-1]].append((p, f))
    items, route_exempt = [], 0
    for p in pages:
        name = p.get("name") or ""
        if _norm_name(name) in routes:
            route_exempt += 1
            continue
        files = files_of[id(p)]
        signals, parents, strong = [], [], False

        overlay_files = [f for f in files if _is_overlay_file(f)]
        if overlay_files:
            signals.append(f"cites an overlay file: {overlay_files[0]}")
            strong = True
        for nm, src, opened_from, why in known:
            if _norm_name(nm) == _norm_name(name) or any(_same_file(src, f) for f in files):
                signals.append(why)
                parents += [x for x in opened_from if x]
                strong = True
                break
        # A dialog written inline in a route's file cites that file: the registry says which page is the route.
        if not strong:
            for route in routes.values():
                if any(_same_file(route.get("sourceFile"), f) for f in files):
                    signals.append(f"cites the file of route page '{route.get('name')}' but is not that route "
                                   f"(likely a dialog or tab written inside it)")
                    parents.append(route.get("name"))
                    strong = True
                    break
        if PART_OF_SCREEN.search(name):
            signals.append(f"name ends in '{PART_OF_SCREEN.search(name).group(1)}'")
        # Without a registry, two Pages citing one file only hint at it: one may be a dialog inside the other.
        sharing = sorted({q.get("name") for f in files for q, g in by_base[f.lower().rsplit("/", 1)[-1]]
                          if q is not p and _same_file(f, g)} - {None})
        if sharing and not strong:
            signals.append(f"cites the same file as page(s) {', '.join(sharing[:3])}")
            parents += [s for s in sharing if not PART_OF_SCREEN.search(s)]
        description_hit = bool(OVERLAY_DESCRIPTION.search(p.get("description") or ""))
        if description_hit:
            signals.append("description calls it a dialog / modal / pop-up / drawer / side panel")

        if not signals:
            continue
        if strong or len(signals) >= 2:
            confidence = "high"
        elif PART_OF_SCREEN.search(name):
            confidence = "medium"
        else:
            confidence = "low"
        items.append({
            "name": name or "N/A",
            "id": p.get("id"),
            "pageType": p.get("pageType", ""),
            "confidence": confidence,
            "signals": signals,
            "suggestedParent": sorted(set(parents))[:3] or "the page that opens it (from its code)",
            "flows": len(p.get("flowIds") or []),
            "steps": len(p.get("stepIds") or []),
            "issue": "looks like an overlay or part of a screen — make it a component (ORGANISM) on its "
                     "parent page and move its steps there",
        })
    rank = {"high": 0, "medium": 1, "low": 2}
    items.sort(key=lambda i: (rank[i["confidence"]], i["name"].lower()))
    return items, route_exempt


def run_checks(nodes_by_label, functional_graph=None, page_registry=None, component_registry=None):
    """Run all validation checks and return structured results."""
    user_journeys = nodes_by_label["UserJourney"]
    flows = nodes_by_label["Flow"]
    pages = nodes_by_label["Page"]
    components = nodes_by_label["Component"]

    report = {
        "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        "summary": {
            "userJourneys": len(user_journeys),
            "flows": len(flows),
            "pages": len(pages),
            "components": len(components),
            "atoms": 0,
            "molecules": 0,
            "organisms": 0,
            "templates": 0,
        },
        "checks": {},
    }

    # Count component types
    comp_type_counts = Counter(c.get("type", "UNKNOWN") for c in components)
    report["summary"]["atoms"] = comp_type_counts.get("ATOM", 0)
    report["summary"]["molecules"] = comp_type_counts.get("MOLECULE", 0)
    report["summary"]["organisms"] = comp_type_counts.get("ORGANISM", 0)
    report["summary"]["templates"] = comp_type_counts.get("TEMPLATE", 0)

    # Build lookup maps
    flow_by_id = {f.get("id"): f for f in flows if f.get("id")}
    page_by_id = {p.get("id"): p for p in pages if p.get("id")}
    comp_by_id = {c.get("id"): c for c in components if c.get("id")}
    comp_by_name = defaultdict(list)
    for c in components:
        comp_by_name[c.get("name", "").lower()].append(c)

    # === CHECK 1: Orphan Nodes (no parent linkage) ===
    orphan_flows = []
    for f in flows:
        uj_ids = f.get("userJourneyIds") or []
        if not uj_ids:
            orphan_flows.append({
                "name": f.get("name", "N/A"),
                "id": f.get("id"),
                "issue": "Flow has no parent UserJourney (empty userJourneyIds)",
            })

    orphan_pages = []
    for p in pages:
        flow_ids = p.get("flowIds") or []
        if not flow_ids:
            orphan_pages.append({
                "name": p.get("name", "N/A"),
                "id": p.get("id"),
                "issue": "Page has no parent Flow (empty flowIds)",
            })

    orphan_components = []
    for c in components:
        page_ids = c.get("pageIds") or []
        if not page_ids:
            orphan_components.append({
                "name": c.get("name", "N/A"),
                "id": c.get("id"),
                "type": c.get("type", "N/A"),
                "issue": "Component has no parent Page (empty pageIds)",
            })

    report["checks"]["orphan_nodes"] = {
        "severity": "P1",
        "orphan_flows": len(orphan_flows),
        "orphan_pages": len(orphan_pages),
        "orphan_components": len(orphan_components),
        "total": len(orphan_flows) + len(orphan_pages) + len(orphan_components),
        "items": (orphan_flows + orphan_pages + orphan_components)[:30],
    }

    # === CHECK 1b: Dangling Parent References ===
    # Parent ID arrays reference IDs that don't exist in the graph
    uj_id_set = {uj.get("id") for uj in user_journeys if uj.get("id")}
    flow_id_set = {f.get("id") for f in flows if f.get("id")}
    page_id_set = {p.get("id") for p in pages if p.get("id")}

    dangling_refs = []

    for f in flows:
        for uid in (f.get("userJourneyIds") or []):
            if uid not in uj_id_set:
                dangling_refs.append({
                    "node": "Flow",
                    "name": f.get("name", "N/A"),
                    "id": f.get("id"),
                    "field": "userJourneyIds",
                    "dangling_id": uid,
                    "issue": f"References UserJourney '{uid}' which does not exist",
                })

    for p in pages:
        for fid in (p.get("flowIds") or []):
            if fid not in flow_id_set:
                dangling_refs.append({
                    "node": "Page",
                    "name": p.get("name", "N/A"),
                    "id": p.get("id"),
                    "field": "flowIds",
                    "dangling_id": fid,
                    "issue": f"References Flow '{fid}' which does not exist",
                })

    for c in components:
        for pid in (c.get("pageIds") or []):
            if pid not in page_id_set:
                dangling_refs.append({
                    "node": "Component",
                    "name": c.get("name", "N/A"),
                    "id": c.get("id"),
                    "field": "pageIds",
                    "dangling_id": pid,
                    "issue": f"References Page '{pid}' which does not exist",
                })

    report["checks"]["dangling_parent_refs"] = {
        "severity": "P0",
        "count": len(dangling_refs),
        "items": dangling_refs[:30],
    }

    # === CHECK 1c: Broken Hierarchy Chains ===
    # Verify full chain: Component → Page → Flow → UserJourney is unbroken.
    # A component on Page P, where P is in Flow F, where F is in UserJourney UJ
    # — if any link in that chain is broken, the node is effectively unreachable.
    broken_chains = []

    for c in components:
        cname = c.get("name", "N/A")
        c_page_ids = c.get("pageIds") or []
        if not c_page_ids:
            continue  # already caught by orphan check

        for pid in c_page_ids:
            page = page_by_id.get(pid)
            if not page:
                continue  # already caught by dangling refs

            p_flow_ids = page.get("flowIds") or []
            if not p_flow_ids:
                broken_chains.append({
                    "component": cname,
                    "page": page.get("name", "N/A"),
                    "issue": f"Component '{cname}' → Page '{page.get('name', 'N/A')}' → (no Flow) — chain broken at Page level",
                })
                continue

            for fid in p_flow_ids:
                flow = flow_by_id.get(fid)
                if not flow:
                    continue  # dangling ref

                f_uj_ids = flow.get("userJourneyIds") or []
                if not f_uj_ids:
                    broken_chains.append({
                        "component": cname,
                        "page": page.get("name", "N/A"),
                        "flow": flow.get("name", "N/A"),
                        "issue": f"Component '{cname}' → Page → Flow '{flow.get('name', 'N/A')}' → (no UserJourney) — chain broken at Flow level",
                    })
                    continue

                has_valid_uj = any(uid in uj_id_set for uid in f_uj_ids)
                if not has_valid_uj:
                    broken_chains.append({
                        "component": cname,
                        "page": page.get("name", "N/A"),
                        "flow": flow.get("name", "N/A"),
                        "issue": f"Flow '{flow.get('name', 'N/A')}' references UserJourney IDs that don't exist — chain broken",
                    })

    # Deduplicate broken chains (same issue reported via multiple paths)
    seen_chain_issues = set()
    unique_broken = []
    for bc in broken_chains:
        key = bc["issue"]
        if key not in seen_chain_issues:
            seen_chain_issues.add(key)
            unique_broken.append(bc)

    report["checks"]["broken_chains"] = {
        "severity": "P0",
        "count": len(unique_broken),
        "items": unique_broken[:30],
    }

    # === CHECK 1d: Duplicate Linkage (same parent ID repeated in array) ===
    dup_links = []

    def _check_dup_ids(node, node_type, field):
        ids = node.get(field) or []
        if len(ids) != len(set(ids)):
            counts = Counter(ids)
            dupes = {k: v for k, v in counts.items() if v > 1}
            dup_links.append({
                "node": node_type,
                "name": node.get("name", "N/A"),
                "id": node.get("id"),
                "field": field,
                "duplicates": dupes,
                "issue": f"{field} contains duplicate IDs: {list(dupes.keys())}",
            })

    for f in flows:
        _check_dup_ids(f, "Flow", "userJourneyIds")
        _check_dup_ids(f, "Flow", "stepIds")
    for p in pages:
        _check_dup_ids(p, "Page", "flowIds")
        _check_dup_ids(p, "Page", "stepIds")
    for c in components:
        _check_dup_ids(c, "Component", "pageIds")
        _check_dup_ids(c, "Component", "actionIds")

    report["checks"]["duplicate_linkage"] = {
        "severity": "P1",
        "count": len(dup_links),
        "items": dup_links[:30],
    }

    # === CHECK 2: Empty Hierarchy (nodes with no children) ===
    # UserJourneys with no Flows
    uj_ids_in_flows = set()
    for f in flows:
        for uid in (f.get("userJourneyIds") or []):
            uj_ids_in_flows.add(uid)

    empty_journeys = []
    for uj in user_journeys:
        uid = uj.get("id")
        if uid and uid not in uj_ids_in_flows:
            empty_journeys.append({
                "name": uj.get("name", "N/A"),
                "id": uid,
                "issue": "UserJourney has no Flows",
            })

    # Flows with no Pages
    flow_ids_in_pages = set()
    for p in pages:
        for fid in (p.get("flowIds") or []):
            flow_ids_in_pages.add(fid)

    empty_flows = []
    for f in flows:
        fid = f.get("id")
        if fid and fid not in flow_ids_in_pages:
            empty_flows.append({
                "name": f.get("name", "N/A"),
                "id": fid,
                "issue": "Flow has no Pages",
            })

    # Pages with no Components
    page_ids_in_comps = set()
    for c in components:
        for pid in (c.get("pageIds") or []):
            page_ids_in_comps.add(pid)

    empty_pages = []
    for p in pages:
        pid = p.get("id")
        if pid and pid not in page_ids_in_comps:
            empty_pages.append({
                "name": p.get("name", "N/A"),
                "id": pid,
                "issue": "Page has no Components",
            })

    report["checks"]["empty_hierarchy"] = {
        "severity": "P0",
        "empty_journeys": len(empty_journeys),
        "empty_flows": len(empty_flows),
        "empty_pages": len(empty_pages),
        "total": len(empty_journeys) + len(empty_flows) + len(empty_pages),
        "items": (empty_journeys + empty_flows + empty_pages)[:30],
    }

    # === CHECK 3: Duplicate Names (keyed on name + platform) ===
    # Two nodes with the same name on different platforms are NOT duplicates.
    # UserJourneys are not checked here: a UJ is keyed by its Scenario, not its
    # name, so two personas may each own a same-named UJ (BREEZEAI-1436).
    # Duplicate UJs are caught by CHECK 4b (scenarioId). Platforms compare canonically.
    flow_name_modal = Counter(
        (f.get("name", ""), f.get("modality", ""), _platform_key(f.get("platform")))
        for f in flows
    )
    dup_flows = [
        {"name": nm, "modality": mod, "platform": plat, "count": count}
        for (nm, mod, plat), count in flow_name_modal.items()
        if count > 1 and nm
    ]

    page_name_type = Counter(
        (p.get("name", ""), p.get("pageType", ""), _platform_key(p.get("platform")))
        for p in pages
    )
    dup_pages = [
        {"name": nm, "pageType": pt, "platform": plat, "count": count}
        for (nm, pt, plat), count in page_name_type.items()
        if count > 1 and nm
    ]

    comp_name_type_plat = Counter(
        (c.get("name", ""), c.get("type", ""), _platform_key(c.get("platform")))
        for c in components
    )
    dup_components = [
        {"name": nm, "type": tp, "platform": plat, "count": count}
        for (nm, tp, plat), count in comp_name_type_plat.items()
        if count > 1 and nm
    ]

    report["checks"]["duplicate_names"] = {
        "severity": "P1",
        "duplicate_flows": len(dup_flows),
        "duplicate_pages": len(dup_pages),
        "duplicate_components": len(dup_components),
        "total": len(dup_flows) + len(dup_pages) + len(dup_components),
        "items": {
            "flows": dup_flows[:10],
            "pages": dup_pages[:10],
            "components": dup_components[:10],
        },
    }

    # === CHECK 3b: Near-Duplicate Names (fuzzy matching) ===
    near_dup_flows = _find_near_duplicates(
        flows, name_key="name", group_keys=["modality"], threshold=0.6,
    )
    near_dup_pages = _find_near_duplicates(
        pages, name_key="name", group_keys=["pageType"], threshold=0.6,
    )
    near_dup_components = _find_near_duplicates(
        components, name_key="name", group_keys=["type"], threshold=0.6,
    )

    report["checks"]["near_duplicate_names"] = {
        "severity": "P1",
        "near_duplicate_flows": len(near_dup_flows),
        "near_duplicate_pages": len(near_dup_pages),
        "near_duplicate_components": len(near_dup_components),
        "total": len(near_dup_flows) + len(near_dup_pages) + len(near_dup_components),
        "items": {
            "flows": near_dup_flows[:15],
            "pages": near_dup_pages[:15],
            "components": near_dup_components[:15],
        },
    }

    # === CHECK 4: Missing scenarioId on UserJourneys ===
    missing_scenario_id = []
    for uj in user_journeys:
        if not uj.get("scenarioId"):
            missing_scenario_id.append({
                "name": uj.get("name", "N/A"),
                "id": uj.get("id"),
            })

    report["checks"]["missing_scenario_id"] = {
        "severity": "P0",
        "count": len(missing_scenario_id),
        "items": missing_scenario_id[:20],
    }

    # === CHECK 4b: Duplicate scenarioId across UserJourneys ===
    # A scenarioId is 1:1 with a UserJourney — the backend's (projectUuid, scenarioId)
    # unique key, on any platform (BREEZEAI-1436/1508/1537). Two UJs for one
    # scenario are legacy data; the admin scenario-link repair merges them.
    # Checked over every platform's journeys when the export carries them (AllUserJourneys):
    # one scenario's journeys on two platforms are a duplicate too.
    all_user_journeys = _all_user_journeys(nodes_by_label, user_journeys)
    # This run's journeys (e.g. one APP_SUFFIX). Findings that touch none of them belong to
    # another app: reported, but not counted toward this graph's health.
    own_uj_ids = {uj.get("id") for uj in user_journeys if uj.get("id")}
    scenario_id_to_ujs = defaultdict(list)
    for uj in all_user_journeys:
        sid = (uj.get("scenarioId") or "").strip()
        if sid:
            scenario_id_to_ujs[sid].append({
                "name": uj.get("name", "N/A"),
                "id": uj.get("id"),
                "platform": uj.get("platform", ""),
            })

    dup_scenario_ids = [
        {
            "scenarioId": sid,
            "count": len(ujs),
            "userJourneys": ujs,
            "issue": (
                "Several UJs for one scenario — legacy data; run the scenario-link repair "
                "(POST /design-ontology-graph/{uuid}/user-journeys/repair-scenario-links)"
            ),
        }
        for sid, ujs in scenario_id_to_ujs.items()
        if len(ujs) > 1
    ]
    own_dups = [d for d in dup_scenario_ids if any(u["id"] in own_uj_ids for u in d["userJourneys"])]
    other_dups = [d for d in dup_scenario_ids if d not in own_dups]

    report["checks"]["duplicate_scenario_ids"] = {
        "severity": "P0",
        "count": len(own_dups),
        "note": (
            "Each scenarioId must map to exactly one UserJourney, on any platform. "
            "The backend enforces this; duplicates are legacy data that the admin "
            "scenario-link repair merges. otherPlatforms: duplicates among other apps' "
            "journeys only (not counted)."
        ),
        "items": own_dups[:20],
        "otherPlatforms": other_dups[:20],
    }

    # === CHECK 4c: Child on another platform than its journey ===
    # Flows, Pages and Components sit on their journey's platform (BREEZEAI-1537). Each node is
    # compared with the platform of the journey(s) above it, handed down the tree, so a correct
    # Page under a misplaced Flow is not flagged and a misplaced Page under a misplaced Flow is.
    journey_platform = {uj.get("id"): _platform_key(uj.get("platform")) for uj in user_journeys if uj.get("id")}
    parent_fields = [
        ("Flow", flows, "userJourneyIds"),
        ("Page", pages, "flowIds"),
        ("Component", components, "pageIds"),
    ]
    child_platform_mismatch = []
    for label, nodes, field in parent_fields:
        for n in nodes:
            own = _platform_key(n.get("platform"))
            expected = sorted({journey_platform[pid] for pid in (n.get(field) or []) if pid in journey_platform})
            if not expected:
                continue
            # Hand the journey platform down: one parent platform → that; several → the node's own
            # when it is among them (the others are flagged here), else the first.
            if n.get("id"):
                journey_platform[n.get("id")] = own if own in expected else expected[0]
            if expected == [own]:
                continue
            child_platform_mismatch.append({
                "label": label,
                "name": n.get("name", "N/A"),
                "id": n.get("id"),
                "platform": own,
                "journeyPlatforms": expected,
                "issue": "not on its journey's platform" if own not in expected
                         else "shared by journeys on different platforms",
            })

    report["checks"]["child_platform_mismatch"] = {
        "severity": "P0",
        "count": len(child_platform_mismatch),
        "note": "A Flow/Page/Component must be on its journey's platform; the admin scenario-link repair realigns it.",
        "items": child_platform_mismatch[:20],
    }

    # === CHECK 4d: Pages that are parts of a screen ===
    # A Page is a route. A dialog, drawer, tab, section or wizard step is a component on the page
    # that opens it; as a Page it splits one screen in two.
    overlay_pages, route_exempt = find_overlay_pages(pages, page_registry, component_registry)
    by_confidence = Counter(item["confidence"] for item in overlay_pages)

    report["checks"]["overlay_pages"] = {
        "severity": "P1",
        "count": by_confidence["high"] + by_confidence["medium"],
        "high": by_confidence["high"],
        "medium": by_confidence["medium"],
        "low": by_confidence["low"],
        "routeExempt": route_exempt,
        "registries": {"page": page_registry is not None, "component": component_registry is not None},
        "note": (
            "A Page is a route. Each item is a Page that looks like a dialog, drawer, side panel, tab, section "
            "or wizard step: make it a component (ORGANISM) on suggestedParent and move its steps there. "
            "high = its code, a registry or two signals say so; medium = its name only; low = its description "
            "only (not counted). Pages the page registry lists as routes are never flagged. Existing nodes are "
            "not changed by this check."
        ),
        "items": overlay_pages[:40],
    }

    # === CHECK 5: Invalid Enum Values ===
    invalid_enums = []

    for f in flows:
        mod = f.get("modality", "")
        if mod and mod not in VALID_MODALITIES:
            invalid_enums.append({
                "node": "Flow",
                "name": f.get("name", "N/A"),
                "field": "modality",
                "value": mod,
                "valid": sorted(VALID_MODALITIES),
            })

    for p in pages:
        pt = p.get("pageType", "")
        if pt and pt not in VALID_PAGE_TYPES:
            invalid_enums.append({
                "node": "Page",
                "name": p.get("name", "N/A"),
                "field": "pageType",
                "value": pt,
                "valid": sorted(VALID_PAGE_TYPES),
            })

    for c in components:
        ct = c.get("type", "")
        if ct and ct not in VALID_COMPONENT_TYPES:
            invalid_enums.append({
                "node": "Component",
                "name": c.get("name", "N/A"),
                "field": "type",
                "value": ct,
                "valid": sorted(VALID_COMPONENT_TYPES),
            })
        lt = c.get("layoutType", "")
        if lt and lt not in VALID_LAYOUT_TYPES:
            invalid_enums.append({
                "node": "Component",
                "name": c.get("name", "N/A"),
                "field": "layoutType",
                "value": lt,
                "valid": sorted(VALID_LAYOUT_TYPES),
            })

    # Check for lowercase enum values (common mistake)
    lowercase_enums = []
    for f in flows:
        mod = f.get("modality", "")
        if mod and mod != mod.upper() and mod.upper() in VALID_MODALITIES:
            lowercase_enums.append({
                "node": "Flow",
                "name": f.get("name", "N/A"),
                "field": "modality",
                "value": mod,
                "should_be": mod.upper(),
            })
    for p in pages:
        pt = p.get("pageType", "")
        if pt and pt != pt.upper() and pt.upper() in VALID_PAGE_TYPES:
            lowercase_enums.append({
                "node": "Page",
                "name": p.get("name", "N/A"),
                "field": "pageType",
                "value": pt,
                "should_be": pt.upper(),
            })
    for c in components:
        ct = c.get("type", "")
        if ct and ct != ct.upper() and ct.upper() in VALID_COMPONENT_TYPES:
            lowercase_enums.append({
                "node": "Component",
                "name": c.get("name", "N/A"),
                "field": "type",
                "value": ct,
                "should_be": ct.upper(),
            })

    report["checks"]["invalid_enums"] = {
        "severity": "P0",
        "invalid_count": len(invalid_enums),
        "lowercase_count": len(lowercase_enums),
        "items": invalid_enums[:20],
        "lowercase_items": lowercase_enums[:20],
    }

    # === CHECK 6: Template Compliance ===
    # Every page must have exactly one TEMPLATE component
    templates_by_page_id = defaultdict(list)
    for c in components:
        if c.get("type") == "TEMPLATE":
            for pid in (c.get("pageIds") or []):
                templates_by_page_id[pid].append(c.get("name", "N/A"))

    pages_missing_template = []
    pages_multiple_templates = []
    for p in pages:
        pid = p.get("id")
        if not pid:
            continue
        tpls = templates_by_page_id.get(pid, [])
        if len(tpls) == 0:
            pages_missing_template.append({
                "name": p.get("name", "N/A"),
                "id": pid,
                "pageType": p.get("pageType", "N/A"),
            })
        elif len(tpls) > 1:
            pages_multiple_templates.append({
                "name": p.get("name", "N/A"),
                "id": pid,
                "templates": tpls,
            })

    # Check template naming matches pageType
    wrong_template_name = []
    for p in pages:
        pid = p.get("id")
        pt = p.get("pageType", "")
        if not pid or not pt:
            continue
        expected = EXPECTED_TEMPLATES.get(pt)
        if not expected:
            continue
        tpls = templates_by_page_id.get(pid, [])
        for tname in tpls:
            if tname != expected:
                wrong_template_name.append({
                    "page": p.get("name", "N/A"),
                    "pageType": pt,
                    "template": tname,
                    "expected": expected,
                })

    report["checks"]["template_compliance"] = {
        "severity": "P0",
        "pages_missing_template": len(pages_missing_template),
        "pages_multiple_templates": len(pages_multiple_templates),
        "wrong_template_name": len(wrong_template_name),
        "missing_items": pages_missing_template[:20],
        "multiple_items": pages_multiple_templates[:10],
        "wrong_name_items": wrong_template_name[:10],
    }

    # === CHECK 7: supportingComponents Validation ===
    sc_violations = []
    all_component_names = {c.get("name", "").lower() for c in components}

    for c in components:
        ctype = c.get("type", "")
        cname = c.get("name", "N/A")
        sc = c.get("supportingComponents") or []
        min_req = MIN_SUPPORTING_COMPONENTS.get(ctype, 0)

        if len(sc) < min_req:
            sc_violations.append({
                "name": cname,
                "type": ctype,
                "supportingComponents": sc,
                "count": len(sc),
                "minimum": min_req,
                "issue": f"{ctype} requires >= {min_req} supportingComponents, has {len(sc)}",
            })

        # Check if referenced components actually exist
        for ref_name in sc:
            if ref_name.lower() not in all_component_names:
                sc_violations.append({
                    "name": cname,
                    "type": ctype,
                    "issue": f"supportingComponent '{ref_name}' does not exist in the graph",
                    "missing_ref": ref_name,
                })

    # Check TEMPLATE only references ORGANISMs
    template_ref_violations = []
    comp_type_by_name = {c.get("name", "").lower(): c.get("type", "") for c in components}
    for c in components:
        if c.get("type") != "TEMPLATE":
            continue
        sc = c.get("supportingComponents") or []
        for ref_name in sc:
            ref_type = comp_type_by_name.get(ref_name.lower(), "")
            if ref_type and ref_type != "ORGANISM":
                template_ref_violations.append({
                    "template": c.get("name", "N/A"),
                    "references": ref_name,
                    "ref_type": ref_type,
                    "issue": f"TEMPLATE should only reference ORGANISMs, but references {ref_type} '{ref_name}'",
                })

    report["checks"]["supporting_components"] = {
        "severity": "P1",
        "minimum_violations": sum(1 for v in sc_violations if "requires >=" in v.get("issue", "")),
        "missing_ref_violations": sum(1 for v in sc_violations if "does not exist" in v.get("issue", "")),
        "template_ref_violations": len(template_ref_violations),
        "total": len(sc_violations) + len(template_ref_violations),
        "items": sc_violations[:20],
        "template_items": template_ref_violations[:10],
    }

    # === CHECK 8: actionIds on Pages (should be empty) ===
    pages_with_actions = []
    for p in pages:
        action_ids = p.get("actionIds") or []
        if action_ids:
            pages_with_actions.append({
                "name": p.get("name", "N/A"),
                "id": p.get("id"),
                "actionIds_count": len(action_ids),
                "issue": "Pages must NOT have actionIds — actions map to Components only",
            })

    report["checks"]["action_ids_on_pages"] = {
        "severity": "P1",
        "count": len(pages_with_actions),
        "items": pages_with_actions[:20],
    }

    # === CHECK 8b: Description Coverage ===
    # Every node should have a non-empty description
    def _is_valid_desc(desc):
        if not desc:
            return False
        d = desc.strip()
        if not d or len(d) < 5:
            return False
        # Reject placeholder descriptions
        placeholders = {"n/a", "na", "tbd", "todo", "-", ".", "none", "skip",
                        "description", "desc", "placeholder"}
        if d.lower() in placeholders:
            return False
        return True

    missing_desc = {"UserJourney": [], "Flow": [], "Page": [], "Component": []}

    for uj in user_journeys:
        if not _is_valid_desc(uj.get("description")):
            missing_desc["UserJourney"].append({
                "name": uj.get("name", "N/A"),
                "id": uj.get("id"),
                "description": uj.get("description"),
            })

    for f in flows:
        if not _is_valid_desc(f.get("description")):
            missing_desc["Flow"].append({
                "name": f.get("name", "N/A"),
                "id": f.get("id"),
                "description": f.get("description"),
            })

    for p in pages:
        if not _is_valid_desc(p.get("description")):
            missing_desc["Page"].append({
                "name": p.get("name", "N/A"),
                "id": p.get("id"),
                "description": p.get("description"),
            })

    for c in components:
        if not _is_valid_desc(c.get("description")):
            missing_desc["Component"].append({
                "name": c.get("name", "N/A"),
                "id": c.get("id"),
                "type": c.get("type", "N/A"),
                "description": c.get("description"),
            })

    total_nodes = len(user_journeys) + len(flows) + len(pages) + len(components)
    total_missing = sum(len(v) for v in missing_desc.values())
    total_with_desc = total_nodes - total_missing

    report["checks"]["description_coverage"] = {
        "severity": "P1" if total_missing > 0 else "INFO",
        "total_nodes": total_nodes,
        "with_valid_description": total_with_desc,
        "missing_description": total_missing,
        "coverage_pct": round(total_with_desc / total_nodes * 100, 1) if total_nodes else 0,
        "by_type": {
            "UserJourney": {
                "total": len(user_journeys),
                "missing": len(missing_desc["UserJourney"]),
                "items": missing_desc["UserJourney"][:10],
            },
            "Flow": {
                "total": len(flows),
                "missing": len(missing_desc["Flow"]),
                "items": missing_desc["Flow"][:10],
            },
            "Page": {
                "total": len(pages),
                "missing": len(missing_desc["Page"]),
                "items": missing_desc["Page"][:10],
            },
            "Component": {
                "total": len(components),
                "missing": len(missing_desc["Component"]),
                "items": missing_desc["Component"][:10],
            },
        },
    }

    # === CHECK 9: Modality Coverage ===
    modalities_used = Counter(f.get("modality", "UNKNOWN") for f in flows)
    report["checks"]["modality_coverage"] = {
        "severity": "INFO",
        "modalities": dict(modalities_used),
        "total_flows": len(flows),
    }

    # === CHECK 10: Component Type Distribution ===
    type_dist = dict(comp_type_counts)
    unknown_types = comp_type_counts.get("UNKNOWN", 0) + sum(
        v for k, v in comp_type_counts.items() if k not in VALID_COMPONENT_TYPES
    )
    report["checks"]["component_distribution"] = {
        "severity": "INFO" if unknown_types == 0 else "P1",
        "distribution": type_dist,
        "unknown_or_invalid": unknown_types,
    }

    # === CHECK 11: Functional Graph Cross-Validation (optional) ===
    if functional_graph:
        _run_functional_cross_check(report, nodes_by_label, functional_graph)
    else:
        report["checks"]["functional_linkage"] = {
            "severity": "N/A",
            "note": "No functional graph provided. Use --functional <file.json> to cross-validate.",
        }

    # === OVERALL SCORE ===
    p0_count = (
        report["checks"]["empty_hierarchy"]["total"]
        + report["checks"]["missing_scenario_id"]["count"]
        + report["checks"]["duplicate_scenario_ids"]["count"]
        + report["checks"]["invalid_enums"]["invalid_count"]
        + report["checks"]["template_compliance"]["pages_missing_template"]
        + report["checks"]["dangling_parent_refs"]["count"]
        + report["checks"]["broken_chains"]["count"]
        + report["checks"]["child_platform_mismatch"]["count"]
        + report["checks"].get("journey_platform_mismatch", {}).get("count", 0)
    )

    p1_count = (
        report["checks"]["orphan_nodes"]["total"]
        + report["checks"]["duplicate_names"]["total"]
        + report["checks"]["near_duplicate_names"]["total"]
        + report["checks"]["duplicate_linkage"]["count"]
        + report["checks"]["supporting_components"]["total"]
        + report["checks"]["action_ids_on_pages"]["count"]
        + report["checks"]["invalid_enums"]["lowercase_count"]
        + report["checks"]["description_coverage"]["missing_description"]
    )

    p2_count = (
        report["checks"]["template_compliance"]["wrong_template_name"]
        + report["checks"]["template_compliance"]["pages_multiple_templates"]
    )

    report["overall"] = {
        "p0_issues": p0_count,
        "p1_issues": p1_count,
        "p2_issues": p2_count,
        "health": (
            "HEALTHY" if p0_count == 0 and p1_count <= 3
            else "NEEDS_ATTENTION" if p0_count == 0
            else "CRITICAL"
        ),
    }

    return report


def _run_functional_cross_check(report, nodes_by_label, functional_graph):
    """Cross-validate design graph against functional graph."""
    user_journeys = nodes_by_label["UserJourney"]
    flows = nodes_by_label["Flow"]
    pages = nodes_by_label["Page"]
    components = nodes_by_label["Component"]

    # Extract all IDs from functional graph, plus build step→action map
    func_scenario_ids = set()
    func_step_ids = set()
    func_action_ids = set()
    func_step_to_actions = defaultdict(set)  # stepId → set of actionIds
    func_action_to_step = {}                 # actionId → stepId
    func_action_details = {}                 # actionId → {persona, scenario, step, action}

    system_personas = {"system", "external system"}
    personas = functional_graph.get("personas", [])
    for p in personas:
        pname = p.get("persona", "")
        is_system = pname.lower() in system_personas
        for o in p.get("outcomes", []):
            for s in o.get("scenarios", []):
                sid = s.get("id")
                if sid:
                    func_scenario_ids.add(sid)
                for st in s.get("steps", []):
                    stid = st.get("id")
                    if stid:
                        func_step_ids.add(stid)
                    for a in st.get("actions", []):
                        aid = a.get("id")
                        if aid:
                            func_action_ids.add(aid)
                            if stid:
                                func_step_to_actions[stid].add(aid)
                                func_action_to_step[aid] = stid
                            func_action_details[aid] = {
                                "persona": pname,
                                "scenario": s.get("scenario", "N/A"),
                                "step": st.get("step", "N/A"),
                                "action": a.get("action", "N/A"),
                                "is_system": is_system,
                            }

    # --- Journey platform vs Outcome platform (BREEZEAI-1537) ---
    # Needs Outcome `platform` in the functional graph (newer backends return it).
    scenario_platforms = defaultdict(set)
    outcomes_have_platform = False
    for p in personas:
        for o in p.get("outcomes", []):
            if "platform" in o:
                outcomes_have_platform = True
            for s in o.get("scenarios", []):
                if s.get("id"):
                    scenario_platforms[s["id"]].add(_platform_key(o.get("platform")))
    journey_platform_mismatch = []
    ambiguous_outcomes = []
    all_user_journeys = _all_user_journeys(nodes_by_label, user_journeys)
    own_uj_ids = {uj.get("id") for uj in user_journeys if uj.get("id")}
    if outcomes_have_platform:
        for uj in all_user_journeys:
            sid = (uj.get("scenarioId") or "").strip()
            plats = scenario_platforms.get(sid)
            if not plats:
                continue
            if len(plats) > 1:
                ambiguous_outcomes.append({
                    "userJourney": uj.get("name", "N/A"), "id": uj.get("id"), "scenarioId": sid,
                    "outcomePlatforms": sorted(plats),
                    "issue": "scenario sits under several Outcomes on different platforms",
                })
                continue
            target = next(iter(plats))
            if _platform_key(uj.get("platform")) != target:
                journey_platform_mismatch.append({
                    "userJourney": uj.get("name", "N/A"), "id": uj.get("id"), "scenarioId": sid,
                    "platform": _platform_key(uj.get("platform")), "outcomePlatform": target,
                    "issue": "UserJourney not on its Outcome's platform",
                })
    # Other apps' journeys: reported, not counted (see CHECK 4b).
    other_platform_items = [i for i in journey_platform_mismatch + ambiguous_outcomes if i["id"] not in own_uj_ids]
    journey_platform_mismatch = [i for i in journey_platform_mismatch if i["id"] in own_uj_ids]
    ambiguous_outcomes = [i for i in ambiguous_outcomes if i["id"] in own_uj_ids]
    report["checks"]["journey_platform_mismatch"] = {
        "severity": "P0",
        "otherPlatforms": other_platform_items[:20],
        "count": len(journey_platform_mismatch) + len(ambiguous_outcomes),
        "note": (
            "A UserJourney must be on its Scenario's Outcome's platform; the admin scenario-link "
            "repair realigns it." if outcomes_have_platform else
            "Skipped: the functional graph has no Outcome platform (older backend)."
        ),
        "items": (journey_platform_mismatch + ambiguous_outcomes)[:20],
    }

    # --- Scenario coverage ---
    dangling_scenario_refs = []
    for uj in user_journeys:
        sid = (uj.get("scenarioId") or "").strip()
        if sid and sid not in func_scenario_ids:
            dangling_scenario_refs.append({
                "userJourney": uj.get("name", "N/A"),
                "scenarioId": sid,
                "issue": "scenarioId not found in functional graph",
            })

    design_scenario_ids = {(uj.get("scenarioId") or "").strip() for uj in user_journeys if (uj.get("scenarioId") or "").strip()}
    uncovered_scenarios = []
    for p in personas:
        pname = p.get("persona", "")
        if pname.lower() in system_personas:
            continue
        for o in p.get("outcomes", []):
            for s in o.get("scenarios", []):
                sid = s.get("id")
                if sid and sid not in design_scenario_ids:
                    uncovered_scenarios.append({
                        "persona": pname,
                        "outcome": o.get("outcome", "N/A"),
                        "scenario": s.get("scenario", "N/A"),
                        "scenarioId": sid,
                    })

    # --- stepIds validation on Flows and Pages ---
    dangling_step_refs = []
    design_step_ids = set()

    for f in flows:
        for stid in (f.get("stepIds") or []):
            design_step_ids.add(stid)
            if stid not in func_step_ids:
                dangling_step_refs.append({
                    "node": "Flow",
                    "name": f.get("name", "N/A"),
                    "stepId": stid,
                    "issue": "stepId not found in functional graph",
                })

    for pg in pages:
        for stid in (pg.get("stepIds") or []):
            design_step_ids.add(stid)
            if stid not in func_step_ids:
                dangling_step_refs.append({
                    "node": "Page",
                    "name": pg.get("name", "N/A"),
                    "stepId": stid,
                    "issue": "stepId not found in functional graph",
                })

    # Steps in covered scenarios that are not referenced by any Flow or Page
    unmapped_steps = []
    for p in personas:
        pname = p.get("persona", "")
        if pname.lower() in system_personas:
            continue
        for o in p.get("outcomes", []):
            for s in o.get("scenarios", []):
                sid = s.get("id")
                if sid not in design_scenario_ids:
                    continue
                for st in s.get("steps", []):
                    stid = st.get("id")
                    if stid and stid not in design_step_ids:
                        unmapped_steps.append({
                            "persona": pname,
                            "scenario": s.get("scenario", "N/A"),
                            "step": st.get("step", "N/A"),
                            "stepId": stid,
                        })

    # --- actionIds validation on Components ---
    dangling_action_refs = []
    design_action_ids = set()
    for c in components:
        for aid in (c.get("actionIds") or []):
            design_action_ids.add(aid)
            if aid not in func_action_ids:
                dangling_action_refs.append({
                    "component": c.get("name", "N/A"),
                    "actionId": aid,
                    "issue": "actionId not found in functional graph",
                })

    # Actions in covered scenarios not mapped to any Component
    unmapped_actions = []
    for p in personas:
        pname = p.get("persona", "")
        if pname.lower() in system_personas:
            continue
        for o in p.get("outcomes", []):
            for s in o.get("scenarios", []):
                sid = s.get("id")
                if sid not in design_scenario_ids:
                    continue
                for st in s.get("steps", []):
                    for a in st.get("actions", []):
                        aid = a.get("id")
                        if aid and aid not in design_action_ids:
                            unmapped_actions.append({
                                "persona": pname,
                                "scenario": s.get("scenario", "N/A"),
                                "step": st.get("step", "N/A"),
                                "action": a.get("action", "N/A"),
                                "actionId": aid,
                            })

    # --- Step-to-action consistency ---
    # If a Component has actionIds, the parent step of each action should
    # appear in a Flow's stepIds that shares a common ancestor with
    # the Component's page. This is a deep consistency check.
    step_action_mismatches = []
    # Build: pageId → set of flowIds (from page.flowIds)
    page_to_flows = defaultdict(set)
    for pg in pages:
        pid = pg.get("id")
        if pid:
            for fid in (pg.get("flowIds") or []):
                page_to_flows[pid].add(fid)

    # Build: flowId → set of stepIds
    flow_to_steps = defaultdict(set)
    for f in flows:
        fid = f.get("id")
        if fid:
            for stid in (f.get("stepIds") or []):
                flow_to_steps[fid].add(stid)

    for c in components:
        c_action_ids = c.get("actionIds") or []
        c_page_ids = c.get("pageIds") or []
        if not c_action_ids or not c_page_ids:
            continue

        # Collect all stepIds from all flows that the component's pages belong to
        reachable_steps = set()
        for pid in c_page_ids:
            for fid in page_to_flows.get(pid, set()):
                reachable_steps.update(flow_to_steps.get(fid, set()))

        for aid in c_action_ids:
            parent_step = func_action_to_step.get(aid)
            if parent_step and reachable_steps and parent_step not in reachable_steps:
                detail = func_action_details.get(aid, {})
                step_action_mismatches.append({
                    "component": c.get("name", "N/A"),
                    "actionId": aid,
                    "action": detail.get("action", "N/A"),
                    "expected_stepId": parent_step,
                    "step": detail.get("step", "N/A"),
                    "issue": "Action's parent step is not in any Flow that contains this component's page",
                })

    # --- Coverage stats ---
    total_covered = len(func_scenario_ids & design_scenario_ids)
    human_scenario_count = 0
    human_step_count = 0
    human_action_count = 0
    for p in personas:
        if p.get("persona", "").lower() in system_personas:
            continue
        for o in p.get("outcomes", []):
            for s in o.get("scenarios", []):
                human_scenario_count += 1
                for st in s.get("steps", []):
                    human_step_count += 1
                    human_action_count += len(st.get("actions", []))

    report["checks"]["functional_linkage"] = {
        "severity": "P1" if (dangling_scenario_refs or uncovered_scenarios
                             or dangling_step_refs or dangling_action_refs) else "INFO",
        "scenario_coverage": {
            "functional_total": len(func_scenario_ids),
            "functional_human": human_scenario_count,
            "design_covered": total_covered,
            "coverage_pct": round(total_covered / human_scenario_count * 100, 1) if human_scenario_count else 0,
            "dangling_refs": len(dangling_scenario_refs),
            "uncovered": len(uncovered_scenarios),
            "dangling_items": dangling_scenario_refs[:10],
            "uncovered_items": uncovered_scenarios[:20],
        },
        "step_coverage": {
            "functional_human_steps": human_step_count,
            "design_step_refs": len(design_step_ids),
            "dangling_refs": len(dangling_step_refs),
            "unmapped": len(unmapped_steps),
            "dangling_items": dangling_step_refs[:10],
            "unmapped_items": unmapped_steps[:15],
        },
        "action_coverage": {
            "functional_human_actions": human_action_count,
            "design_action_refs": len(design_action_ids),
            "dangling_refs": len(dangling_action_refs),
            "unmapped": len(unmapped_actions),
            "dangling_items": dangling_action_refs[:10],
            "unmapped_items": unmapped_actions[:15],
        },
        "step_action_consistency": {
            "mismatches": len(step_action_mismatches),
            "items": step_action_mismatches[:15],
        },
    }


def main():
    if len(sys.argv) < 2:
        print(
            "Usage: python3 validate-design.py <design-json-file> "
            "[output-json-file] [--functional <functional-graph.json>] "
            "[--page-registry <existingpages.json>] [--component-registry <existingcomponents.json>]",
            file=sys.stderr,
        )
        sys.exit(1)

    args = sys.argv[1:]
    input_file = args[0]
    output_file = None
    functional_file = None
    registry_files = {}

    i = 1
    while i < len(args):
        if args[i] == "--functional" and i + 1 < len(args):
            functional_file = args[i + 1]
            i += 2
        elif args[i] in ("--page-registry", "--component-registry") and i + 1 < len(args):
            registry_files[args[i]] = args[i + 1]
            i += 2
        elif output_file is None and not args[i].startswith("--"):
            output_file = args[i]
            i += 1
        else:
            i += 1

    if not os.path.exists(input_file):
        print(f"Error: File not found: {input_file}", file=sys.stderr)
        sys.exit(1)

    try:
        data = parse_design_file(input_file)
        nodes_by_label = parse_nodes_by_label(data)
    except (json.JSONDecodeError, KeyError, IndexError) as e:
        print(f"Error: Failed to parse design file: {e}", file=sys.stderr)
        sys.exit(1)

    functional_graph = None
    if functional_file:
        if not os.path.exists(functional_file):
            print(f"Error: Functional graph file not found: {functional_file}", file=sys.stderr)
            sys.exit(1)
        try:
            from validate_graph import parse_graph_file
            functional_graph = parse_graph_file(functional_file)
        except ImportError:
            # Inline parse
            with open(functional_file, "r", encoding="utf-8") as f:
                fdata = json.load(f)
            if isinstance(fdata, list) and fdata and "text" in fdata[0]:
                text = fdata[0]["text"]
                fdata = json.loads(text)
                if isinstance(fdata, list) and fdata and "text" in fdata[0]:
                    fdata = json.loads(fdata[0]["text"])
                if isinstance(fdata, list):
                    fdata = fdata[0]
                functional_graph = fdata.get("data", fdata)
            else:
                functional_graph = fdata

    registries = {}
    for flag, path in registry_files.items():
        if not os.path.exists(path):
            print(f"Error: {flag} file not found: {path}", file=sys.stderr)
            sys.exit(1)
        try:
            with open(path, "r", encoding="utf-8") as f:
                registries[flag] = json.load(f)
        except json.JSONDecodeError as e:
            print(f"Error: Failed to parse {flag} file: {e}", file=sys.stderr)
            sys.exit(1)

    report = run_checks(nodes_by_label, functional_graph=functional_graph,
                        page_registry=registries.get("--page-registry"),
                        component_registry=registries.get("--component-registry"))

    output = json.dumps(report, indent=2, default=str)

    if output_file:
        with open(output_file, "w", encoding="utf-8") as f:
            f.write(output)
        print(f"Report written to {output_file}", file=sys.stderr)
    else:
        print(output)


if __name__ == "__main__":
    main()
