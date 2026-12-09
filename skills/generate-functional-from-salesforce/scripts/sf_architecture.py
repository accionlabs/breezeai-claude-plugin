#!/usr/bin/env python3
"""Turn Salesforce org inventories into an 8-layer architecture proposal and a DataLake schema.

    sf_architecture.py --inv <inventory.json> --org "<Org label>" [--inv … --org …]
                       [--services services.json] --out <dir>

Inputs are the inventories written by sf_inventory.py (one per org / repo). Outputs in <dir>:

  architecture-inventory.json   every proposed node: layer, name, description, technologies,
                                citation, code_ontology_id hint, and the evidence it came from
  ops.json                      the same nodes as sync-nodes operations ({"nodes": [...]}) for
                                `sync_nodes.py ops` (generate-architecture Phase 8)
  ddl/<org-slug>.sql            bare `;`-separated DDL for the org database: one CREATE TABLE per
                                custom object, custom metadata type, big object and every standard
                                object the code reads or writes or that has custom fields; columns
                                with types, NOT NULL, UNIQUE; lookup / master-detail fields as
                                `REFERENCES <Object>(Id)` (stub tables for referenced objects that
                                are not in the export). Ready for POST /db-ontology/stream-ingest.
  service-clusters.json         Apex classes grouped by reference (connected components), with the
                                Flows and entry points that reach them — the raw material for
                                naming Services when no --services file is given

Mapping (per org; node names are prefixed with the org label so several orgs share a project):

  UserExperience   Lightning Experience (apps, pages, LWC/Aura) · Experience Cloud sites ·
                   Embedded messaging / voice channels (Embedded Service, Messaging, voice agent)
  ApiGateway       Salesforce platform API surface: Apex REST resources, connected / external client
                   apps (OAuth), CORS / CSP / remote-site allow-lists
  Services         one per business service (--services, else one per Apex cluster of 2+ classes);
                   Flow automation (record-triggered / scheduled / routing); Omni-Channel routing;
                   external integrations behind named credentials (category "External Integration")
  Agents           one per Agentforce agent (latest version) with its actions as tools; prompt templates
  EventQueue       Platform Event bus (topics: __e events, change-data-capture channel members);
                   Apex async job queue (topics: Queueable / Batchable / Schedulable classes)
  DataLake         the org database (Relational, schema from objects/); Data Cloud when present
  ObservabilityMonitoring  Agentforce agent scorers, Apex exception emails, debug levels, alert flows
  Infrastructure   the Salesforce org itself (SaaS, multi-tenant) with its sites / domains
"""

import argparse
import json
import os
import re
import xml.etree.ElementTree as ET
from collections import defaultdict


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def xml(path):
    try:
        it = ET.iterparse(path)
        for _, el in it:
            if "}" in el.tag:
                el.tag = el.tag.split("}", 1)[1]
        return it.root
    except (ET.ParseError, OSError):
        return None


def t(el, p):
    f = el.find(p) if el is not None else None
    return f.text.strip() if f is not None and f.text else None


# ── objects → DDL ─────────────────────────────────────────────────────────────────────────────────

def object_fields(root):
    """{object: {"label", "fields": [field dicts], "path"}} for every object folder / file."""
    out = {}
    for mroot in metadata_roots(root):
        odir = os.path.join(mroot, "objects")
        if not os.path.isdir(odir):
            continue
        for entry in sorted(os.listdir(odir)):
            p = os.path.join(odir, entry)
            if os.path.isdir(p):  # source format
                name = entry
                meta = next((os.path.join(p, f) for f in os.listdir(p) if f.endswith(".object-meta.xml")), None)
                r = xml(meta) if meta else None
                fields = []
                fdir = os.path.join(p, "fields")
                if os.path.isdir(fdir):
                    for fn in sorted(os.listdir(fdir)):
                        if fn.endswith(".field-meta.xml"):
                            fr = xml(os.path.join(fdir, fn))
                            if fr is not None:
                                fields.append(field(fr, fn[: -len(".field-meta.xml")]))
                out[name] = {"label": t(r, "label"), "fields": fields, "path": meta or p,
                             "description": t(r, "description")}
            elif entry.endswith(".object"):
                name = entry[:-7]
                r = xml(p)
                fields = [field(f, t(f, "fullName")) for f in (r.findall("fields") if r is not None else []) if t(f, "fullName")]
                out[name] = {"label": t(r, "label"), "fields": fields, "path": p, "description": t(r, "description")}
    return out


def field(fr, name):
    return {"name": name, "label": t(fr, "label"), "type": t(fr, "type"), "length": t(fr, "length"),
            "precision": t(fr, "precision"), "scale": t(fr, "scale"), "required": t(fr, "required") == "true",
            "unique": t(fr, "unique") == "true", "externalId": t(fr, "externalId") == "true",
            "referenceTo": t(fr, "referenceTo"), "formula": t(fr, "formula") is not None,
            "description": t(fr, "description") or t(fr, "inlineHelpText")}


def sql_type(f):
    ty = (f["type"] or "").lower()
    if ty in ("text", "encryptedtext"):
        return f"VARCHAR({f['length'] or 255})"
    if ty in ("textarea", "longtextarea", "html", "multiselectpicklist"):
        return "TEXT"
    if ty in ("number", "currency", "percent", "summary"):
        p, s = f["precision"] or "18", f["scale"] or "0"
        return f"DECIMAL({p},{s})"
    if ty == "checkbox":
        return "BOOLEAN"
    if ty == "date":
        return "DATE"
    if ty == "datetime":
        return "TIMESTAMP"
    if ty == "time":
        return "TIME"
    if ty in ("lookup", "masterdetail", "hierarchy", "metadatarelationship", "externallookup", "indirectlookup"):
        return "VARCHAR(18)"
    if ty in ("autonumber",):
        return "VARCHAR(30)"
    if ty in ("location",):
        return "VARCHAR(64)"
    return "VARCHAR(255)"


def comment_sql(s):
    return (s or "").replace("'", "''").replace("\n", " ")[:250]


def ddl_for_org(objects, wanted):
    """Bare DDL for the wanted objects plus stub tables for lookup targets missing from the export."""
    lines, stubs, made = [], set(), set()
    for name in sorted(wanted):
        o = objects.get(name)
        if o is None:
            continue
        cols = ["  Id VARCHAR(18) NOT NULL PRIMARY KEY"]
        names = {"Id"}
        if not any(f["name"] == "Name" for f in o["fields"]) and not name.endswith("__mdt"):
            cols.append("  Name VARCHAR(255)")
            names.add("Name")
        if name.endswith("__mdt"):
            cols += ["  DeveloperName VARCHAR(40) NOT NULL", "  MasterLabel VARCHAR(40)"]
            names |= {"DeveloperName", "MasterLabel"}
        idx, fks = [], []
        for f in o["fields"]:
            n = f["name"]
            if not n or n in names or not re.fullmatch(r"\w+", n):
                continue
            names.add(n)
            c = f"  {n} {sql_type(f)}"
            if f["required"] and not f["formula"]:
                c += " NOT NULL"
            if f["unique"]:
                c += " UNIQUE"
            ref = f["referenceTo"]
            if ref and re.fullmatch(r"\w+", ref) and (f["type"] or "").lower() in ("lookup", "masterdetail", "hierarchy"):
                # a named table-level constraint per lookup: the ingest names unnamed ones
                # "<table>_FOREIGN_KEY" and keeps only one per table
                fks.append(f"  CONSTRAINT fk_{name}_{n} FOREIGN KEY ({n}) REFERENCES {ref}(Id)")
                if ref not in wanted:
                    stubs.add(ref)
            cols.append(c)
            if f["externalId"] and not f["unique"]:
                idx.append(n)
        lines.append(f"CREATE TABLE {name} (\n" + ",\n".join(cols + fks) + "\n);")
        made.add(name)
        for n in idx:
            lines.append(f"CREATE INDEX ix_{name}_{n} ON {name} ({n});")
    for s in sorted(stubs - made):
        lines.insert(0, f"CREATE TABLE {s} (\n  Id VARCHAR(18) NOT NULL PRIMARY KEY,\n  Name VARCHAR(255)\n);")
    return "\n\n".join(lines) + "\n", made | stubs


def metadata_roots(repo):
    roots = []
    for dirpath, dirnames, _ in os.walk(repo):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d != "node_modules"]
        if "objects" in dirnames or "classes" in dirnames:
            roots.append(dirpath)
            dirnames[:] = []
    return roots


# ── build ─────────────────────────────────────────────────────────────────────────────────────────

def clusters(inv):
    ap = {a["name"]: a for a in inv["apex"] if not a["isTest"]}
    adj = {n: set() for n in ap}
    for n, a in ap.items():
        for x in a["references"]:
            if x in ap:
                adj[n].add(x)
                adj[x].add(n)
    seen, comps = set(), []
    for n in sorted(ap):
        if n in seen:
            continue
        st, c = [n], set()
        while st:
            x = st.pop()
            if x not in c:
                c.add(x)
                st += adj[x]
        seen |= c
        eps = sorted({e["id"] for e in inv["entryPoints"] if set(e["apex"]) & c})
        flows = sorted({f["name"] for f in inv["flows"] if set(f.get("apexActions", [])) & c})
        comps.append({"classes": sorted(c), "entryPoints": eps, "flows": flows,
                      "callouts": sorted({x for k in c for x in ap[k]["callouts"]}),
                      "objects": sorted({x for k in c for x in ap[k]["soqlObjects"] + ap[k]["dml"]})})
    return sorted(comps, key=lambda c: -len(c["classes"]))


def build(org, inv, services, root):
    P = org
    nodes = []

    def node(layer, name, desc, cite, **kw):
        n = {"layer": layer, "name": f"{P} — {name}", "description": desc, "citation": cite,
             "repositoryName": inv["repo"], **kw}
        nodes.append(n)
        return n

    rp = inv["repo"]
    apps = [a for a in inv["apps"] if not a["name"].startswith("standard__") or a.get("utilityBar")]
    custom_pages = [p for p in inv["flexipages"] if any(c in {x["name"] for x in inv["lwc"] + inv["aura"]} for c in p["components"])]
    # UserExperience
    node("UserExperience", "Lightning Experience",
         f"Internal users' desktop Lightning Experience: apps {', '.join(sorted(a['label'] or a['name'] for a in apps if not a['name'].startswith('standard__')))}; "
         f"{len(custom_pages)} Lightning pages host custom components ({', '.join(sorted(e['id'].split(':')[1] for e in inv['entryPoints'] if e['kind'] == 'lwc'))}).",
         f"{rp}/applications", technologies=["Salesforce Lightning Experience", "Lightning Web Components", "Aura"], protocols=["HTTPS"])
    allsites = inv.get("sites", [])
    sites = [s for s in allsites if not s["name"].startswith("ESW")]  # ESW_* sites back Embedded Service deployments
    if sites:
        node("UserExperience", "Experience Cloud sites",
             f"Customer-facing sites: {', '.join(sorted(s['label'] or s['name'] for s in sites))}.",
             f"{rp}/sites", technologies=["Salesforce Experience Cloud"], protocols=["HTTPS"])
    esw = [s for s in allsites if s["name"].startswith("ESW")] or [v for v in inv["vfPages"] if v["name"].startswith("ESW")]
    customer_agents = [a for a in inv["agents"] if a["audience"] == "customer"]
    if esw or customer_agents:
        node("UserExperience", "Messaging and voice channels",
             f"Customer conversations through Embedded Service / Messaging for Web ({len(esw)} deployments) and voice, served by the customer-facing agents: "
             f"{', '.join(a['label'] or a['bot'] for a in customer_agents)}.",
             f"{rp}/bots", technologies=["Salesforce Embedded Service", "Messaging for In-App and Web", "Agentforce Voice"], protocols=["HTTPS", "WebSocket"])
    # ApiGateway
    rest = [a for a in inv["apex"] if a["rest"]]
    if rest:
        node("ApiGateway", "Apex REST API",
             "Salesforce platform REST endpoint exposing custom Apex resources: " +
             "; ".join(f"/services/apexrest{a['rest']['urlMapping']} ({', '.join(m['verb'] for m in a['rest']['methods'])} → {a['name']})" for a in rest),
             rest[0]["path"], technologies=["Salesforce Platform API", "Apex REST"], protocols=["HTTPS", "REST"],
             capabilities=["routing to Apex resources", "OAuth 2.0 session"], auth_methods=["OAuth 2.0"])
    # Services
    cl = clusters(inv)
    svc = services or {}
    assigned = set()
    for name, s in svc.items():
        classes = s.get("classes", [])
        assigned |= set(classes)
        cite = next((a["path"] for a in inv["apex"] if a["name"] in classes), f"{rp}/classes")
        node("Services", name, s["description"], cite, domain=s.get("domain", []), category=s.get("category", "Custom Service"),
             technologies=s.get("technologies", ["Apex"]), classes=classes)
    if not svc:
        for c in cl:
            if len(c["classes"]) < 2:
                continue
            node("Services", f"Apex service: {c['classes'][0]} …", f"Apex classes {', '.join(c['classes'])}",
                 next(a["path"] for a in inv["apex"] if a["name"] == c["classes"][0]), technologies=["Apex"], classes=c["classes"], draft=True)
    auto = [f for f in inv["flows"] if (f.get("trigger") or {}).get("type") or f.get("processType") in ("AutoLaunchedFlow", "RoutingFlow")]
    if auto:
        node("Services", "Flow automation",
             f"Declarative automation: {sum(1 for f in auto if (f.get('trigger') or {}).get('type', '').startswith('Record'))} record-triggered, "
             f"{sum(1 for f in auto if (f.get('trigger') or {}).get('type') == 'Scheduled')} scheduled, "
             f"{sum(1 for f in auto if f.get('processType') == 'RoutingFlow')} Omni-Channel routing and "
             f"{sum(1 for f in auto if f.get('processType') == 'AutoLaunchedFlow' and not (f.get('trigger') or {}).get('type'))} autolaunched Flows "
             f"(agent actions and subflows): {', '.join(sorted(f['label'] or f['name'] for f in auto))[:600]}.",
             auto[0]["path"], technologies=["Salesforce Flow"], category="Platform Service", domain=["automation"])
    for nc in inv["namedCredentials"]:
        users = sorted({a["name"] for a in inv["apex"] if nc["name"] in a["callouts"] and not a["isTest"]})
        node("Services", f"External API: {nc['label'] or nc['name']}",
             f"External service called through named credential {nc['name']}"
             f"{' (' + nc['endpoint'] + ')' if nc.get('endpoint') else ''}{'; external credential ' + nc['externalCredential'] if nc.get('externalCredential') else ''}. "
             f"Called by: {', '.join(users) or 'no Apex in the export'}.",
             nc["path"], technologies=["REST", "Named Credential"], category="External Integration", protocols=["HTTPS"])
    # Agents
    for a in inv["agents"]:
        tools = sorted({x["label"] or x["name"] for tp in a["topics"] for x in tp["actions"]} | {x["label"] or x["name"] for x in a["plannerActions"]})
        node("Agents", f"Agentforce agent: {a['label'] or a['bot']}",
             f"{'Customer-facing service' if a['audience'] == 'customer' else 'Employee'} agent ({a['agentType']}); "
             f"topics: {'; '.join((tp['label'] or tp['name']) for tp in a['topics'])}. Latest version {a['planner']}"
             f"{' (planner bundle missing from the export; topics from the agent definition version)' if a.get('missingPlanner') else ''}.",
             a.get("plannerPath") or a.get("botPath"), model_backend="Salesforce Agentforce (Atlas reasoning engine, Einstein LLM gateway)",
             tools_available=tools[:40], technologies=["Agentforce"])
    for pt in inv.get("promptTemplates", []):
        node("Agents", f"Prompt template: {pt['label'] or pt['name']}", f"Einstein Prompt Builder template {pt['name']}.",
             pt["path"], model_backend="Einstein LLM gateway", tools_available=[], technologies=["Prompt Builder"])
    # EventQueue
    pe = inv["objects"]["platformEvents"]
    if pe:
        q = node("EventQueue", "Platform Event bus", f"Salesforce event bus carrying platform events {', '.join(pe)}.",
                 f"{rp}/objects", technologies=["Salesforce Platform Events"], protocols=["CometD", "Pub/Sub API"])
        q["topics"] = [{"name": e, "kind": "topic", "role": "main", "description": f"Platform event {e}"} for e in pe]
    jobs = [a for a in inv["apex"] if not a["isTest"] and set(a["implements"]) & {"Queueable", "Batchable", "Schedulable"}]
    if jobs:
        q = node("EventQueue", "Apex async job queue",
                 "Salesforce asynchronous Apex queue running queueable, batch and scheduled jobs: " +
                 ", ".join(f"{a['name']} ({'/'.join(sorted(set(a['implements']) & {'Queueable', 'Batchable', 'Schedulable'}))})" for a in jobs),
                 jobs[0]["path"], technologies=["Apex Queueable", "Apex Batch", "Apex Scheduler"])
        q["topics"] = [{"name": a["name"], "kind": "queue", "role": "main",
                        "description": f"{'/'.join(sorted(set(a['implements']) & {'Queueable', 'Batchable', 'Schedulable'}))} job; started by "
                                       f"{', '.join(a['referencedBy']) or 'the scheduler / setup'}"} for a in jobs]
    # DataLake
    node("DataLake", "Salesforce database",
         f"The org's multi-tenant database: {inv['objects']['count']} objects in the export, {len(inv['objects']['custom'])} custom, "
         f"{len(inv['objects']['customMetadataTypes'])} custom metadata types, {len(inv['objects']['bigObjects'])} big objects.",
         f"{rp}/objects", type="Relational", model_type="relational", vector_db="", technologies=["Salesforce Database", "SOQL", "SOSL"], schema=True)
    dc = os.path.isdir(os.path.join(root, *inv["metadataRoots"][0].split("/")[1:], "dataStreamDefinitions")) if inv["metadataRoots"] else False
    if dc or any("__dlm" in o for a in inv["apex"] for o in a["soqlObjects"]):
        node("DataLake", "Data Cloud", "Salesforce Data Cloud: data streams, data model objects (__dlm) and calculated insights (__cio) read by Apex for account facts and scoring.",
             f"{rp}/mktCalcInsightObjectDefs" if dc else f"{rp}/classes", type="Relational", model_type="warehouse", vector_db="", technologies=["Salesforce Data Cloud"])
    # Observability
    obs = []
    if any(os.path.isdir(os.path.join(root, *r.split("/")[1:], "aiAgentScorerDefinitions")) for r in inv["metadataRoots"]):
        obs.append("Agentforce agent scorers (abandonment / quality scores)")
    alert = [f for f in inv["flows"] if "alert" in (f["name"] or "").lower()]
    if alert:
        obs.append("alert flows " + ", ".join(f["name"] for f in alert))
    if obs:
        node("ObservabilityMonitoring", "Agent and usage monitoring", "; ".join(obs) + ".", f"{rp}/aiAgentScorerDefinitions",
             pillers=["metrics"], alert_channels=["email"], self_monitored=False, technologies=["Agentforce analytics"])
    # Infrastructure
    node("Infrastructure", "Salesforce org", f"Salesforce sandbox org ({inv['format']} export) — SaaS, multi-tenant; platform-managed compute, storage and network.",
         inv["metadataRoots"][0] if inv["metadataRoots"] else rp, cloud_provider="Salesforce", deployment_model="SaaS (multi-tenant)",
         technologies=["Salesforce Platform"])
    return nodes, cl


LEVEL = {"UserExperience": 1, "ApiGateway": 2, "Services": 3, "Agents": 3, "EventQueue": 4, "DataLake": 5,
         "ObservabilityMonitoring": 6, "Infrastructure": 7}
SKIP = {"layer", "topics", "classes", "draft", "schema"}


def to_ops(nodes):
    ops = []
    for n in sorted(nodes, key=lambda x: LEVEL[x["layer"]]):
        ref = slug(n["name"])
        ops.append({"op": "create", "label": n["layer"], "ref": ref,
                    "set": {**{k: v for k, v in n.items() if k not in SKIP}, "level": LEVEL[n["layer"]]}})
        for tp in n.get("topics", []):
            ops.append({"op": "create", "label": "EventTopic", "ref": f"{ref}--{slug(tp['name'])}",
                        "links": [{"label": "EventQueue", "refs": [ref]}], "set": tp})
    return {"nodes": ops}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--inv", action="append", required=True)
    ap.add_argument("--org", action="append", required=True)
    ap.add_argument("--services", help='{"<org label>": {"<service name>": {description, classes[], domain[], category}}}')
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(os.path.join(a.out, "ddl"), exist_ok=True)
    services = json.load(open(a.services)) if a.services else {}
    allnodes, report = [], {}
    for path, org in zip(a.inv, a.org):
        inv = json.load(open(path))
        nodes, cl = build(org, inv, services.get(org), inv["root"])
        allnodes += nodes
        objects = object_fields(inv["root"])
        used = {o for x in inv["apex"] if not x["isTest"] for o in x["soqlObjects"] + x["dml"]}
        used |= {op["object"] for f in inv["flows"] for op in f.get("recordOps", []) if not op["object"].startswith("$")}
        wanted = {o for o in objects if o.endswith(("__c", "__mdt", "__b")) or (o in used) or any(f["name"].endswith("__c") for f in objects[o]["fields"])}
        wanted = {o for o in wanted if not o.endswith(("__e", "__x", "__dlm", "__cio")) and "__" not in o.replace("__c", "").replace("__mdt", "").replace("__b", "")}
        ddl, tables = ddl_for_org(objects, wanted)
        f = os.path.join(a.out, "ddl", f"{slug(org)}.sql")
        open(f, "w").write(ddl)
        report[org] = {"nodes": len(nodes), "tables": len(tables), "ddl": f, "clusters": len(cl)}
        json.dump(cl, open(os.path.join(a.out, f"service-clusters-{slug(org)}.json"), "w"), indent=1)
    json.dump(allnodes, open(os.path.join(a.out, "architecture-inventory.json"), "w"), indent=1)
    json.dump(to_ops(allnodes), open(os.path.join(a.out, "ops.json"), "w"), indent=1)
    by = defaultdict(int)
    for n in allnodes:
        by[n["layer"]] += 1
    print(json.dumps({"layers": by, "orgs": report}))


if __name__ == "__main__":
    main()
