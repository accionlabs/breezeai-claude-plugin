#!/usr/bin/env python3
"""Draft persona evidence and run groups from one or more sf_inventory.py outputs.

The orchestrator (Claude) decides the final personas and groups; this script only
gathers the evidence deterministically so the decision is quick and repeatable.

    sf_plan.py --inv org1.inventory.json [--inv org2.inventory.json ...] --out plan-draft.json [--max-eps 8]

Output (JSON):
  orgs[repo].humanSurfaces   one row per human entry point: kind, title, apps, pages,
                             agent audience, permission sets / profiles granting its Apex
  orgs[repo].accessClusters  permission sets / profiles -> human entry points they open
  orgs[repo].draftGroups     run groups: human groups by app (or audience), system groups by
                             shared Apex (connected components), each <= --max-eps entry points
  personaHints               candidate personas with the evidence for each
A short markdown table goes to stdout.
"""
import argparse, json, os, re, collections

ADMIN_PROFILES = {"Admin", "System Administrator"}


def grants(inv):
    """class name -> sorted list of 'permset:X' / 'profile:Y' that enable it."""
    out = collections.defaultdict(set)
    root = inv.get("root") or ""
    repo = inv["repo"]

    def scan(items, kind):
        for it in items:
            p = it["path"]
            disk = os.path.join(root, p[len(repo) + 1:]) if p.startswith(repo + "/") else p
            for cand in (disk, disk + "-meta.xml"):
                if os.path.isfile(cand):
                    try:
                        s = open(cand, encoding="utf-8", errors="replace").read()
                    except OSError:
                        continue
                    for blk in re.findall(r"<classAccesses>(.*?)</classAccesses>", s, re.S):
                        c = re.search(r"<apexClass>(.*?)</apexClass>", blk)
                        e = re.search(r"<enabled>(.*?)</enabled>", blk)
                        if c and e and e.group(1).strip() == "true":
                            out[c.group(1).strip()].add(f"{kind}:{it['name']}")
                    break
    scan(inv.get("permissionSets", []), "permset")
    scan(inv.get("profiles", []), "profile")
    return {k: sorted(v) for k, v in out.items()}


def human_rows(inv, g):
    rows = []
    for ep in inv["entryPoints"]:
        if ep.get("personaKind") != "human":
            continue
        apex = ep.get("apex", [])
        acc = sorted({a for c in apex for a in g.get(c, [])})
        only_admin = bool(apex) and acc and all(a.split(":", 1)[1] in ADMIN_PROFILES for a in acc)
        rows.append({
            "id": ep["id"], "kind": ep["kind"], "title": ep.get("title"),
            "apps": ep.get("apps", []), "pages": ep.get("placedOn", []),
            "audience": ep.get("audience"), "topics": ep.get("topics", []),
            "apex": apex, "access": acc,
            "flags": (["apex granted only to admin profile"] if only_admin else [])
                     + (["no access grant found for its apex"] if apex and not acc else [])
                     + (["not placed on any page/app"] if ep.get("notPlaced") else []),
        })
    return rows


def clusters(rows):
    c = collections.defaultdict(list)
    for r in rows:
        for a in r["access"]:
            c[a].append(r["id"])
    return dict(sorted(c.items(), key=lambda kv: -len(kv[1])))


def chunk(ids, n):
    return [ids[i:i + n] for i in range(0, len(ids), n)] or []


def draft_groups(inv, rows, n):
    groups = []
    # human: by first app, else by agent audience, else by first page, else 'unplaced'
    by = collections.defaultdict(list)
    for r in rows:
        key = (r["apps"][:1] or ([f"agents-{r['audience']}"] if r["audience"] else None)
               or r["pages"][:1] or ["unplaced"])[0]
        by[key].append(r["id"])
    for key, ids in sorted(by.items()):
        for i, part in enumerate(chunk(ids, n)):
            groups.append({"kind": "human", "key": key + (f"#{i+1}" if i else ""), "eps": part})
    # system: connected components over shared apex
    sys_eps = [e for e in inv["entryPoints"] if e.get("personaKind") != "human"]
    parent = {e["id"]: e["id"] for e in sys_eps}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    owner = {}
    for e in sys_eps:
        for c in e.get("apex", []):
            if c in owner:
                parent[find(e["id"])] = find(owner[c])
            else:
                owner[c] = e["id"]
    comp = collections.defaultdict(list)
    for e in sys_eps:
        comp[find(e["id"])].append(e["id"])
    for root_id, ids in sorted(comp.items()):
        for i, part in enumerate(chunk(sorted(ids), n)):
            groups.append({"kind": "system", "key": root_id + (f"#{i+1}" if i else ""), "eps": part})
    return groups


def persona_hints(all_rows):
    h = collections.defaultdict(lambda: {"evidence": [], "eps": []})
    for repo, rows in all_rows.items():
        for r in rows:
            if r["kind"] in ("agent", "agent-output") and r["audience"] in ("customer", "external"):
                k = "customer-facing (service agent / messaging / site)"
            elif r["kind"] == "agent" and r["audience"] == "employee":
                k = "employee agent users: name by the agent's topics"
            elif r["apps"]:
                k = "app users: " + ", ".join(r["apps"][:2])
            elif r["pages"]:
                k = "page users: " + ", ".join(r["pages"][:2])
            else:
                k = "unplaced surface (check quick actions / utility bars)"
            h[k]["eps"].append(f"{repo}:{r['id']}")
            if r["access"]:
                h[k]["evidence"].extend(r["access"][:3])
    for v in h.values():
        v["evidence"] = sorted(set(v["evidence"]))[:12]
    h["System"] = {"evidence": ["triggers, record-triggered / scheduled flows, schedulers, queueables, invocables"], "eps": []}
    h["External System"] = {"evidence": ["Apex REST resources, inbound email services, named credentials (outbound)"], "eps": []}
    return h


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inv", action="append", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-eps", type=int, default=8)
    a = ap.parse_args()
    result, all_rows = {"orgs": {}}, {}
    for path in a.inv:
        inv = json.load(open(path))
        g = grants(inv)
        rows = human_rows(inv, g)
        all_rows[inv["repo"]] = rows
        result["orgs"][inv["repo"]] = {
            "humanSurfaces": rows, "accessClusters": clusters(rows),
            "draftGroups": draft_groups(inv, rows, a.max_eps),
            "systemEntryPoints": [e["id"] for e in inv["entryPoints"] if e.get("personaKind") != "human"],
        }
    result["personaHints"] = persona_hints(all_rows)
    json.dump(result, open(a.out, "w"), indent=1)
    for repo, o in result["orgs"].items():
        print(f"\n## {repo}\n| entry point | kind | apps / pages | audience | access | flags |\n|---|---|---|---|---|---|")
        for r in o["humanSurfaces"]:
            print(f"| {r['id']} | {r['kind']} | {', '.join((r['apps'] + r['pages'])[:3])} | {r['audience'] or ''} | "
                  f"{', '.join(r['access'][:3])}{'…' if len(r['access']) > 3 else ''} | {'; '.join(r['flags'])} |")
        print(f"\ndraft groups: {len(o['draftGroups'])} ({sum(1 for x in o['draftGroups'] if x['kind']=='human')} human)")
    print(f"\npersona hints: {len(result['personaHints'])} -> {a.out}")


if __name__ == "__main__":
    main()
