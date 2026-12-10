#!/usr/bin/env python3
"""Inventory the entry points of a Salesforce org export (source format or Metadata API format).

Reads the files on disk only: no org connection, no Breeze calls. Writes one JSON document that
the generate-functional-from-salesforce skill, the design pass and the architecture pass read.

    sf_inventory.py <repo root> [--out inventory.json] [--repo-name NAME] [--summary]

<repo root> is the folder that holds the metadata: a project with sfdx-project.json
(force-app/main/default, retrieved/main/default, any package directory), a Metadata API
retrieve (a folder holding package.xml and objects/, classes/, flows/ ...), or a mixed repo
where Salesforce code is only a part (the script finds every metadata root under it).

What it extracts (each item keeps the repo-relative paths of the files it came from):

  apex         classes: REST resource + HTTP methods, @AuraEnabled, @InvocableMethod,
               Schedulable / Queueable / Batchable / InboundEmailHandler, callouts
               (named credentials, HttpRequest), objects touched by SOQL and DML, test flag
  triggers     object, events, the handler classes they call
  lwc / aura   exposed, targets, label, @salesforce/apex imports (Class.method), child
               components, Lightning message channels, navigation targets
  flexipages   type (App/Home/Record/UtilityBar/Community), object, components, flows placed
  apps / tabs  Lightning apps with tabs and utility bar; tabs -> page / LWC / object
  flows        process type, trigger (record before/after save, scheduled, platform event),
               object, screens, Apex actions, subflows, record lookups/creates/updates/deletes
  agents       bots with agent type; latest planner bundle; topics with instructions;
               actions with their target (apex / flow / prompt template / standard)
  vfPages      controller / extensions; Salesforce community scaffold pages flagged
  sites, namedCredentials, externalCredentials, platformEvents, customMetadataTypes, emailServices

Then it derives `entryPoints`: one entry per thing a person or another system starts, with
`kind`, `personaKind` (human | system | external), the seed files to read, and the Apex
classes / Flows it reaches. Things only reached from another entry point (a child LWC, an
autolaunched Flow called by an agent, an invocable called by a Flow) are folded into that entry
point (`folds`), not listed on their own. Invocable Apex and autolaunched Flows that nothing in
the export calls are listed as `orphan` entries (an org process outside the export may call them).
"""

import argparse
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict

SF_NS = "http://soap.sforce.com/2006/04/metadata"

# Visualforce / Aura pages Salesforce generates for every Experience site.
COMMUNITY_SCAFFOLD = {
    "AnswersHome", "BandwidthExceeded", "ChangePassword", "CommunitiesLanding", "CommunitiesLogin",
    "CommunitiesSelfReg", "CommunitiesSelfRegConfirm", "CommunitiesTemplate", "Exception",
    "FileNotFound", "ForgotPassword", "ForgotPasswordConfirm", "IdeasHome", "InMaintenance",
    "MicrobatchSelfReg", "MyProfilePage", "SiteLogin", "SiteRegister", "SiteRegisterConfirm",
    "SiteTemplate", "StdExceptionTemplate", "Unauthorized", "UnderConstruction",
    "SiteFooter", "SiteHeader", "SitePoweredBy", "SiteLogin",
    "forgotPassword", "loginForm", "selfRegister", "setExpId", "setStartUrl",
}
SCAFFOLD_APEX = {
    "ChangePasswordController", "CommunitiesLandingController", "CommunitiesLoginController",
    "CommunitiesSelfRegConfirmController", "CommunitiesSelfRegController", "ForgotPasswordController",
    "LightningForgotPasswordController", "LightningLoginFormController", "LightningSelfRegisterController",
    "MicrobatchSelfRegController", "MyProfilePageController", "SiteLoginController",
    "SiteRegisterController",
}

# folder -> (metadata kind, file suffix in Metadata API format)
FOLDERS = {
    "classes": ("apex", ".cls"), "triggers": ("trigger", ".trigger"), "lwc": ("lwc", None),
    "aura": ("aura", None), "flexipages": ("flexipage", ".flexipage"),
    "applications": ("app", ".app"), "tabs": ("tab", ".tab"), "flows": ("flow", ".flow"),
    "bots": ("bot", None), "genAiPlannerBundles": ("planner", None),
    "genAiFunctions": ("function", None), "aiAgentDefinitionVersions": ("agentVersion", None), "genAiPlugins": ("plugin", ".genAiPlugin"),
    "genAiPromptTemplates": ("prompt", ".genAiPromptTemplate"), "pages": ("vf", ".page"),
    "components": ("vfc", ".component"), "objects": ("object", ".object"),
    "namedCredentials": ("namedCredential", ".namedCredential"),
    "externalCredentials": ("externalCredential", ".externalCredential"),
    "emailservices": ("emailService", ".xml"), "sites": ("site", ".site"),
    "networks": ("network", ".network"), "customMetadata": ("cmdRecord", ".md"),
    "messageChannels": ("messageChannel", ".messageChannel"),
    "permissionsets": ("permset", ".permissionset"), "profiles": ("profile", ".profile"),
    "permissionsetgroups": ("psg", ".permissionsetgroup"), "queues": ("queue", ".queue"),
}


def strip_meta(name):
    return name[:-9] if name.endswith("-meta.xml") else name


def base_name(fname, suffix):
    n = strip_meta(fname)
    if suffix and n.endswith(suffix):
        return n[: -len(suffix)]
    return n.split(".")[0]


def read(path, limit=None):
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            return f.read(limit) if limit else f.read()
    except OSError:
        return ""


def xml(path):
    """Parse a metadata XML file with the namespace stripped; None when it is not XML."""
    try:
        it = ET.iterparse(path)
        for _, el in it:
            if "}" in el.tag:
                el.tag = el.tag.split("}", 1)[1]
        return it.root
    except (ET.ParseError, OSError):
        return None


def txt(el, path, default=None):
    if el is None:
        return default
    f = el.find(path)
    return f.text.strip() if f is not None and f.text else default


def alltxt(el, path):
    return [f.text.strip() for f in el.findall(path) if f is not None and f.text] if el is not None else []


# ── discovery ─────────────────────────────────────────────────────────────────────────────────────

def metadata_roots(repo):
    """Folders that hold Salesforce metadata type folders (classes/, objects/, lwc/ ...)."""
    roots = []
    for dirpath, dirnames, _ in os.walk(repo):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in ("node_modules", "__tests__")]
        hits = [d for d in dirnames if d in FOLDERS]
        if len(hits) >= 2 or ("classes" in hits) or ("lwc" in hits) or ("flows" in hits):
            roots.append(dirpath)
            dirnames[:] = []  # do not descend into a root's type folders
    return roots


def collect(repo):
    files = defaultdict(list)  # kind -> [(name, abs path)]
    for root in metadata_roots(repo):
        for folder, (kind, suffix) in FOLDERS.items():
            fdir = os.path.join(root, folder)
            if not os.path.isdir(fdir):
                continue
            if kind in ("lwc", "aura", "bot", "planner", "function", "agentVersion"):
                for d in sorted(os.listdir(fdir)):
                    p = os.path.join(fdir, d)
                    if os.path.isdir(p) and not d.startswith("."):
                        files[kind].append((d, p))
                    elif kind == "bot" and d.endswith((".bot", ".bot-meta.xml")):
                        files[kind].append((base_name(d, ".bot"), p))
                    elif kind in ("agentVersion", "function") and os.path.isfile(p):
                        files[kind].append((strip_meta(d).split(".")[0], p))
                continue
            for dirpath, _, fnames in os.walk(fdir):
                for fn in sorted(fnames):
                    n = strip_meta(fn)
                    if kind == "object":
                        if os.path.dirname(dirpath) == fdir or dirpath == fdir:
                            if fn.endswith((".object", ".object-meta.xml")):
                                files[kind].append((base_name(fn, ".object"), os.path.join(dirpath, fn)))
                        continue
                    if kind == "apex" and not fn.endswith(".cls"):
                        continue
                    if kind == "trigger" and not fn.endswith(".trigger"):
                        continue
                    if kind in ("vf", "vfc") and not fn.endswith(suffix):
                        continue
                    if kind == "cmdRecord" and not (fn.endswith(".md") or fn.endswith(".md-meta.xml")):
                        continue
                    if kind not in ("apex", "trigger", "vf", "vfc", "cmdRecord") and not (fn.endswith("-meta.xml") or (suffix and fn.endswith(suffix))):
                        continue
                    if kind not in ("apex", "trigger", "vf", "vfc") and n == fn and fn.endswith("-meta.xml"):
                        continue
                    files[kind].append((base_name(fn, suffix), os.path.join(dirpath, fn)))
        # source-format objects: objects/<Obj>/<Obj>.object-meta.xml
        odir = os.path.join(root, "objects")
        if os.path.isdir(odir):
            for d in sorted(os.listdir(odir)):
                p = os.path.join(odir, d)
                if os.path.isdir(p):
                    files["object"].append((d, p))
    return files


# ── parsers per kind ──────────────────────────────────────────────────────────────────────────────

RE_REST = re.compile(r"@RestResource\s*\(\s*urlMapping\s*=\s*'([^']+)'", re.I)
RE_HTTP = re.compile(r"@Http(Get|Post|Put|Patch|Delete)\b[\s\S]{0,200}?\b(\w+)\s*\(", re.I)
RE_AURA = re.compile(r"@AuraEnabled(\s*\([^)]*\))?[\s\S]{0,250}?\b(\w+)\s*\(", re.I)
RE_INVOC = re.compile(r"@InvocableMethod\s*(\(([^)]*)\))?[\s\S]{0,250}?\b(\w+)\s*\(", re.I)
RE_CLASS = re.compile(r"\bclass\s+(\w+)[^{]*\{", re.I)
RE_IMPL = re.compile(r"\bimplements\s+([\w.<>,\s]+?)\s*\{", re.I)
RE_EXT = re.compile(r"\bextends\s+(\w+)", re.I)
RE_CALLOUT = re.compile(r"callout:(\w+)", re.I)
RE_SOQL = re.compile(r"\bFROM\s+(\w+)", re.I)
RE_DML = re.compile(r"\b(insert|update|upsert|delete|undelete)\s+(\w+)\s*;|Database\.(insert|update|upsert|delete)\s*\(", re.I)
RE_PUBLISH = re.compile(r"EventBus\.publish\s*\(", re.I)
RE_ENQ = re.compile(r"System\.enqueueJob\s*\(\s*new\s+(\w+)|Database\.executeBatch\s*\(\s*new\s+(\w+)|System\.schedule\s*\([^,]+,[^,]+,\s*new\s+(\w+)", re.I)
RE_NEW = re.compile(r"\bnew\s+([A-Z]\w+)\s*\(")
RE_STATIC = re.compile(r"\b([A-Z]\w+)\.(\w+)\s*\(")
RE_FLOW_START = re.compile(r"Flow\.Interview\.(\w+)|Flow\.Interview\.createInterview\s*\(\s*'(\w+)'", re.I)


def strip_comments(src):
    src = re.sub(r"/\*[\s\S]*?\*/", " ", src)
    return re.sub(r"//[^\n]*", " ", src)


def parse_apex(name, path, rel):
    src = strip_comments(read(path))
    low = src.lower()
    impl = " ".join(RE_IMPL.findall(src)).lower()
    info = {
        "name": name, "path": rel(path),
        "isTest": "@istest" in low,
        "rest": None, "auraEnabled": [], "invocable": [], "implements": [],
        "callouts": sorted(set(RE_CALLOUT.findall(src))),
        "httpCallout": "new httprequest" in low or "http.send" in low.replace(" ", "") or "new http()" in low,
        "soqlObjects": sorted({o for o in RE_SOQL.findall(src) if o[0].isupper() or "__" in o}),
        "dml": sorted({(m[1] or "").strip() for m in RE_DML.findall(src) if m[1]} - {""}),
        "publishesEvents": bool(RE_PUBLISH.search(src)),
        "starts": sorted({x for t in RE_ENQ.findall(src) for x in t if x}),
        "startsFlows": sorted({a or b for a, b in RE_FLOW_START.findall(src)}),
        "references": [],
        "extends": (RE_EXT.findall(src) or [None])[0],
    }
    m = RE_REST.search(src)
    if m:
        info["rest"] = {"urlMapping": m.group(1), "methods": [{"verb": v.upper(), "method": f} for v, f in RE_HTTP.findall(src)]}
    for opts, meth in RE_AURA.findall(src):
        if meth.lower() not in ("get", "set", "class", "static", "public", "global"):
            info["auraEnabled"].append({"method": meth, "cacheable": "cacheable=true" in opts.replace(" ", "").lower()})
    for _, opts, meth in RE_INVOC.findall(src):
        lab = re.search(r"label\s*=\s*'([^']*)'", opts or "")
        desc = re.search(r"description\s*=\s*'([^']*)'", opts or "")
        info["invocable"].append({"method": meth, "label": lab.group(1) if lab else None, "description": desc.group(1) if desc else None})
    for key, word in (("Schedulable", "schedulable"), ("Queueable", "queueable"), ("Batchable", "database.batchable"),
                      ("InboundEmailHandler", "messaging.inboundemailhandler"), ("Callable", "callable"),
                      ("Finalizer", "finalizer"), ("Comparable", "comparable")):
        if word in impl:
            info["implements"].append(key)
    info["_src"] = src
    return info


RE_TRIGGER = re.compile(r"trigger\s+(\w+)\s+on\s+(\w+)\s*\(([^)]*)\)", re.I)


def parse_trigger(name, path, rel):
    src = strip_comments(read(path))
    m = RE_TRIGGER.search(src)
    return {"name": name, "path": rel(path), "object": m.group(2) if m else None,
            "events": [e.strip() for e in m.group(3).split(",")] if m else [], "_src": src}


RE_APEX_IMPORT = re.compile(r"@salesforce/apex/(\w+)\.(\w+)")
RE_CHILD = re.compile(r"<c-([a-z0-9-]+)")
RE_LMS = re.compile(r"@salesforce/messageChannel/(\w+)")
RE_NAV = re.compile(r"type\s*:\s*['\"](standard__\w+|comm__\w+)['\"]")
RE_LABEL = re.compile(r"@salesforce/label/c\.(\w+)")


def kebab_to_camel(s):
    parts = s.split("-")
    return parts[0] + "".join(p[:1].upper() + p[1:] for p in parts[1:])


def parse_lwc(name, folder, rel):
    meta = None
    js, html = "", ""
    files = []
    for fn in sorted(os.listdir(folder)):
        p = os.path.join(folder, fn)
        if os.path.isdir(p):
            continue
        files.append(rel(p))
        if fn.endswith(".js-meta.xml"):
            meta = xml(p)
        elif fn.endswith(".js") and not fn.endswith(".test.js"):
            js += read(p) + "\n"
        elif fn.endswith(".html"):
            html += read(p) + "\n"
    return {
        "name": name, "folder": rel(folder), "files": files,
        "exposed": (txt(meta, "isExposed", "false") == "true"),
        "label": txt(meta, "masterLabel"), "description": txt(meta, "description"),
        "targets": alltxt(meta, "targets/target"),
        "objects": sorted(set(alltxt(meta, ".//objects/object"))),
        "apexCalls": sorted({f"{c}.{m}" for c, m in RE_APEX_IMPORT.findall(js)}),
        "children": sorted({kebab_to_camel(c) for c in RE_CHILD.findall(html)}),
        "messageChannels": sorted(set(RE_LMS.findall(js))),
        "navigates": sorted(set(RE_NAV.findall(js))),
        "usesFlowComponent": "lightning-flow" in html,
    }


RE_AURA_CTRL = re.compile(r'controller\s*=\s*"([\w.]+)"', re.I)
RE_AURA_IMPL = re.compile(r'implements\s*=\s*"([^"]+)"', re.I)
RE_AURA_CHILD = re.compile(r"<c:(\w+)")


def parse_aura(name, folder, rel):
    markup = ""
    files = []
    kind = "component"
    for fn in sorted(os.listdir(folder)):
        p = os.path.join(folder, fn)
        if os.path.isfile(p):
            files.append(rel(p))
            if fn.endswith((".cmp", ".app", ".evt", ".intf")):
                markup += read(p)
                kind = {"cmp": "component", "app": "app", "evt": "event", "intf": "interface"}[fn.rsplit(".", 1)[1]]
    impl = (RE_AURA_IMPL.findall(markup) or [""])[0]
    return {"name": name, "folder": rel(folder), "files": files, "kind": kind,
            "controller": (RE_AURA_CTRL.findall(markup) or [None])[0],
            "implements": [i.strip() for i in impl.split(",") if i.strip()],
            "children": sorted(set(RE_AURA_CHILD.findall(markup))),
            "scaffold": name in COMMUNITY_SCAFFOLD}


def parse_flexipage(name, path, rel):
    r = xml(path)
    comps, flows = [], []
    if r is not None:
        for ci in r.iter("componentInstance"):
            cn = txt(ci, "componentName")
            if cn:
                comps.append(cn.split(":")[-1])
                if cn in ("flowruntime:interview", "flowruntime__interview"):
                    for prop in ci.findall("componentInstanceProperties"):
                        if txt(prop, "name") == "flowName":
                            flows.append(txt(prop, "value"))
    return {"name": name, "path": rel(path), "label": txt(r, "masterLabel"), "type": txt(r, "type"),
            "object": txt(r, "sobjectType"), "components": sorted(set(comps)), "flows": sorted(set(f for f in flows if f))}


def parse_app(name, path, rel):
    r = xml(path)
    return {"name": name, "path": rel(path), "label": txt(r, "label"), "navType": txt(r, "navType"),
            "uiType": txt(r, "uiType"), "tabs": alltxt(r, "tabs"), "utilityBar": txt(r, "utilityBar"),
            "description": txt(r, "description"), "formFactors": alltxt(r, "formFactors")}


def parse_tab(name, path, rel):
    r = xml(path)
    return {"name": name, "path": rel(path), "label": txt(r, "label"), "flexiPage": txt(r, "flexiPage"),
            "lwcComponent": txt(r, "lwcComponent"), "auraComponent": txt(r, "auraComponent"),
            "page": txt(r, "page"), "url": txt(r, "url"), "customObject": txt(r, "customObject") == "true"}


def parse_flow(name, path, rel):
    r = xml(path)
    if r is None:
        return {"name": name, "path": rel(path), "parseError": True}
    start = r.find("start")
    trig = None
    if start is not None:
        tt = txt(start, "triggerType")
        if tt or txt(start, "object"):
            trig = {"type": tt, "object": txt(start, "object"), "recordTriggerType": txt(start, "recordTriggerType"),
                    "schedule": {"frequency": txt(start, "schedule/frequency"), "startDate": txt(start, "schedule/startDate"),
                                 "startTime": txt(start, "schedule/startTime")} if start.find("schedule") is not None else None,
                    "entryFilters": [f"{txt(f, 'field')} {txt(f, 'operator')}" for f in start.findall("filters")],
                    "filterFormula": txt(start, "filterFormula")}
    pe = txt(start, "object") if start is not None and (txt(start, "triggerType") == "PlatformEvent") else None
    actions = []
    for a in r.findall("actionCalls"):
        actions.append({"name": txt(a, "name"), "label": txt(a, "label"), "type": txt(a, "actionType"), "target": txt(a, "actionName")})
    ops = []
    for tag, op in (("recordLookups", "read"), ("recordCreates", "create"), ("recordUpdates", "update"), ("recordDeletes", "delete")):
        for e in r.findall(tag):
            ops.append({"op": op, "object": txt(e, "object") or ("$" + (txt(e, "inputReference") or "")), "label": txt(e, "label")})
    return {
        "name": name, "path": rel(path), "label": txt(r, "label"), "description": txt(r, "description"),
        "processType": txt(r, "processType"), "status": txt(r, "status"), "apiVersion": txt(r, "apiVersion"),
        "trigger": trig, "platformEvent": pe,
        "screens": [{"name": txt(s, "name"), "label": txt(s, "label"),
                     "fields": [txt(f, "fieldText") or txt(f, "name") for f in s.findall("fields")]} for s in r.findall("screens")],
        "apexActions": sorted({a["target"] for a in actions if a["type"] == "apex" and a["target"]}),
        "actions": actions,
        "subflows": sorted({txt(s, "flowName") for s in r.findall("subflows") if txt(s, "flowName")}),
        "recordOps": ops,
        "decisions": len(r.findall("decisions")), "loops": len(r.findall("loops")),
    }


def parse_planner(name, folder, rel):
    files = [os.path.join(dp, f) for dp, _, fs in os.walk(folder) for f in fs] if os.path.isdir(folder) else [folder]
    main = next((f for f in files if strip_meta(os.path.basename(f)).endswith((".genAiPlannerBundle", ".aiAgentDefinitionVersion"))), None)
    if main is None:
        main = next((f for f in files if "<localTopics>" in read(f, 400000)), None)
    r = xml(main) if main else None
    topics = []
    if r is not None:
        for t in r.iter("localTopics"):
            acts = []
            for a in t.iter("localActions"):
                acts.append({"name": txt(a, "localDeveloperName") or txt(a, "developerName"), "label": txt(a, "masterLabel"),
                             "description": txt(a, "description"), "target": txt(a, "invocationTarget"),
                             "targetType": txt(a, "invocationTargetType"),
                             "requiresConfirmation": txt(a, "isConfirmationRequired") == "true"})
            topics.append({"name": txt(t, "localDeveloperName") or txt(t, "developerName"), "label": txt(t, "masterLabel"),
                           "description": txt(t, "description"), "scope": txt(t, "scope"),
                           "instructions": [txt(i, "description") for i in t.findall("genAiPluginInstructions")],
                           "actions": acts, "sharedActions": alltxt(t, "genAiFunctions/functionName") + alltxt(t, "localActionLinks/functionName")})
        shared = [{"name": txt(a, "developerName") or txt(a, "fullName"), "label": txt(a, "masterLabel"),
                   "target": txt(a, "invocationTarget"), "targetType": txt(a, "invocationTargetType")}
                  for a in r.iter("plannerActions")]
        linked = alltxt(r, "genAiPlugins/genAiPluginName") + alltxt(r, "localTopicLinks/genAiPluginName")
    else:
        shared, linked = [], []
    return {"name": name, "folder": rel(folder), "path": rel(main) if main else None, "label": txt(r, "masterLabel"),
            "description": txt(r, "description"), "plannerType": txt(r, "plannerType"),
            "surfaces": alltxt(r, "plannerSurfaces/surfaceType"), "topics": topics, "plannerActions": shared,
            "linkedTopics": linked}


def parse_function(name, folder, rel):
    files = [os.path.join(dp, f) for dp, _, fs in os.walk(folder) for f in fs] if os.path.isdir(folder) else [folder]
    main = next((f for f in files if ".genAiFunction" in f), None)
    r = xml(main) if main else None
    return {"name": name, "path": rel(main) if main else rel(folder), "label": txt(r, "masterLabel"),
            "description": txt(r, "description"), "target": txt(r, "invocationTarget"), "targetType": txt(r, "invocationTargetType")}


def parse_bot(name, path, rel):
    files = [os.path.join(dp, f) for dp, _, fs in os.walk(path) for f in fs] if os.path.isdir(path) else [path]
    main = next((f for f in files if strip_meta(os.path.basename(f)).endswith(".bot")), files[0] if files else None)
    r = xml(main) if main else None
    blob = " ".join(read(f) for f in files)
    planners = sorted(set(re.findall(r"<planner>\s*([^<\s]+)", blob) + re.findall(r"<plannerName>([^<]+)", blob)))
    return {"name": name, "path": rel(main) if main else rel(path), "label": txt(r, "label"),
            "description": txt(r, "description"), "agentType": txt(r, "agentType") or (re.findall(r"<agentType>([^<]+)", blob) or [None])[0],
            "type": txt(r, "type"), "planners": planners,
            "versions": len([f for f in files if "botVersion" in f]) or len(re.findall(r"<botVersions>", blob))}


RE_VF_CTRL = re.compile(r'\b(controller|standardController|extensions)\s*=\s*"([^"]+)"', re.I)


def parse_vf(name, path, rel):
    src = read(path, 4000)
    attrs = {k.lower(): v for k, v in RE_VF_CTRL.findall(src)}
    return {"name": name, "path": rel(path), "controller": attrs.get("controller"),
            "standardController": attrs.get("standardcontroller"),
            "extensions": [e.strip() for e in attrs.get("extensions", "").split(",") if e.strip()],
            "scaffold": name in COMMUNITY_SCAFFOLD}


def parse_simple(kind, name, path, rel):
    r = xml(path)
    if kind == "namedCredential":
        return {"name": name, "path": rel(path), "label": txt(r, "label"),
                "endpoint": txt(r, "endpoint") or txt(r, "namedCredentialParameters/parameterValue"),
                "externalCredential": (re.findall(r"<externalCredential>([^<]+)", read(path)) or [None])[0]}
    if kind == "emailService":
        return {"name": name, "path": rel(path), "apexClass": txt(r, "apexClass"), "functionName": txt(r, "functionName"),
                "isActive": txt(r, "isActive")}
    if kind == "site":
        return {"name": name, "path": rel(path), "label": txt(r, "masterLabel"), "siteType": txt(r, "siteType"),
                "active": txt(r, "active"), "indexPage": txt(r, "indexPage")}
    return {"name": name, "path": rel(path), "label": txt(r, "label") or txt(r, "masterLabel")}


# ── build ─────────────────────────────────────────────────────────────────────────────────────────

def build(repo, repo_name):
    repo = os.path.abspath(repo)

    def rel(p):
        return f"{repo_name}/" + os.path.relpath(p, repo).replace(os.sep, "/")

    files = collect(repo)
    inv = {"repo": repo_name, "root": repo, "metadataRoots": [rel(r) for r in metadata_roots(repo)]}
    inv["format"] = "source" if any(p.endswith("-meta.xml") for _, p in files.get("flow", []) + files.get("app", [])) else "mdapi"
    inv["apex"] = [parse_apex(n, p, rel) for n, p in files["apex"]]
    inv["triggers"] = [parse_trigger(n, p, rel) for n, p in files["trigger"]]
    inv["lwc"] = [parse_lwc(n, p, rel) for n, p in files["lwc"] if not n.startswith("__")]
    inv["aura"] = [parse_aura(n, p, rel) for n, p in files["aura"]]
    inv["flexipages"] = [parse_flexipage(n, p, rel) for n, p in files["flexipage"]]
    inv["apps"] = [parse_app(n, p, rel) for n, p in files["app"]]
    inv["tabs"] = [parse_tab(n, p, rel) for n, p in files["tab"]]
    inv["flows"] = [parse_flow(n, p, rel) for n, p in files["flow"]]
    inv["planners"] = [parse_planner(n, p, rel) for n, p in files["planner"]]
    inv["agentVersions"] = [parse_planner(n, p, rel) for n, p in files["agentVersion"]]
    inv["functions"] = [parse_function(n, p, rel) for n, p in files["function"]]
    inv["bots"] = [parse_bot(n, p, rel) for n, p in files["bot"]]
    inv["vfPages"] = [parse_vf(n, p, rel) for n, p in files["vf"]]
    inv["vfComponents"] = [parse_vf(n, p, rel) for n, p in files["vfc"]]
    for kind, key in (("namedCredential", "namedCredentials"), ("externalCredential", "externalCredentials"),
                      ("emailService", "emailServices"), ("site", "sites"), ("network", "networks"),
                      ("messageChannel", "messageChannels"), ("prompt", "promptTemplates"), ("queue", "queues"),
                      ("permset", "permissionSets"), ("psg", "permissionSetGroups"), ("profile", "profiles")):
        inv[key] = [parse_simple(kind, n, p, rel) for n, p in files[kind]]
    objs = sorted({n for n, _ in files["object"]})
    inv["objects"] = {"count": len(objs), "custom": [o for o in objs if o.endswith("__c")],
                      "platformEvents": [o for o in objs if o.endswith("__e")],
                      "customMetadataTypes": [o for o in objs if o.endswith("__mdt")],
                      "bigObjects": [o for o in objs if o.endswith("__b")]}
    cmd = defaultdict(int)
    for n, _ in files["cmdRecord"]:
        cmd[n.split(".")[0]] += 1
    inv["customMetadataRecords"] = dict(sorted(cmd.items()))
    link(inv)
    return inv


def link(inv):
    apex = {a["name"]: a for a in inv["apex"]}
    lwc = {c["name"]: c for c in inv["lwc"]}
    aura = {c["name"]: c for c in inv["aura"]}
    flows = {f["name"]: f for f in inv["flows"]}
    tabs = {t["name"]: t for t in inv["tabs"]}
    pages = {p["name"]: p for p in inv["flexipages"]}
    funcs = {f["name"]: f for f in inv["functions"]}
    names = set(apex)

    # Apex -> Apex references (class names used in the body), and what references what.
    referenced_by = defaultdict(set)
    for a in inv["apex"]:
        src = a.pop("_src")
        refs = {m for m in RE_NEW.findall(src)} | {c for c, _ in RE_STATIC.findall(src)}
        refs |= {w for w in re.findall(r"\b([A-Z]\w+)\b", src) if w in names}
        a["references"] = sorted((refs & names) - {a["name"]})
        if not a["isTest"]:
            for r in a["references"]:
                referenced_by[r].add(f"apex:{a['name']}")
    for t in inv["triggers"]:
        src = t.pop("_src")
        t["calls"] = sorted({w for w in re.findall(r"\b([A-Z]\w+)\b", src) if w in names})
        for c in t["calls"]:
            referenced_by[c].add(f"trigger:{t['name']}")

    # Lightning pages, apps and tabs that place each component.
    placed = defaultdict(list)
    for p in inv["flexipages"]:
        for c in p["components"]:
            placed[c].append(p["name"])
    page_apps = defaultdict(set)
    for app in inv["apps"]:
        for tn in app["tabs"]:
            t = tabs.get(tn)
            if t and t.get("flexiPage"):
                page_apps[t["flexiPage"]].add(app["name"])
            if t and t.get("lwcComponent"):
                placed[t["lwcComponent"]].append(f"tab:{tn}")
        if app.get("utilityBar"):
            page_apps[app["utilityBar"]].add(app["name"])
    for c in inv["lwc"] + inv["aura"]:
        c["placedOn"] = sorted(set(placed.get(c["name"], [])))
        c["apps"] = sorted({a for p in c["placedOn"] for a in page_apps.get(p, set())})
        for call in c.get("apexCalls", []):
            referenced_by[call.split(".")[0]].add(f"lwc:{c['name']}")
        if c.get("controller"):
            referenced_by[c["controller"].split(".")[-1]].add(f"aura:{c['name']}")
    for p in inv["flexipages"]:
        p["apps"] = sorted(page_apps.get(p["name"], set()))
    child_of = defaultdict(set)
    for c in inv["lwc"] + inv["aura"]:
        for ch in c.get("children", []):
            child_of[ch].add(c["name"])
    for c in inv["lwc"] + inv["aura"]:
        c["usedBy"] = sorted(child_of.get(c["name"], set()))

    # Flows: callers.
    flow_called_by = defaultdict(set)
    for f in inv["flows"]:
        for s in f.get("subflows", []):
            flow_called_by[s].add(f"flow:{f['name']}")
        for t in f.get("apexActions", []):
            referenced_by[t].add(f"flow:{f['name']}")
    for p in inv["flexipages"]:
        for fl in p["flows"]:
            flow_called_by[fl].add(f"page:{p['name']}")
    for a in inv["apex"]:
        for fl in ([] if a["isTest"] else a["startsFlows"]):
            flow_called_by[fl].add(f"apex:{a['name']}")

    # Agents: bot -> latest planner bundle -> topics -> actions -> targets.
    planners = {p["name"]: p for p in inv["planners"]}

    def latest_planner(bot):
        cands = [p for p in bot["planners"] if p in planners]
        cands += [n for n in planners if n == bot["name"] or re.fullmatch(re.escape(bot["name"]) + r"_v\d+", n)]
        cands = sorted(set(cands), key=lambda n: int((re.findall(r"_v(\d+)$", n) or ["0"])[0]))
        return cands[-1] if cands else None

    agents = []
    covered_planners = set()
    for b in inv["bots"]:
        pn = latest_planner(b)
        allv = sorted(n for n in planners if n == b["name"] or re.fullmatch(re.escape(b["name"]) + r"_v\d+", n))
        covered_planners |= set(allv)
        p = planners.get(pn) if pn else None
        source = "plannerBundle"
        if p is None:  # planner bundle not retrieved: fall back to the latest agent definition version
            vers = sorted((v for v in inv["agentVersions"] if v["name"].split("#")[0] == b["name"]),
                          key=lambda v: int((re.findall(r"#(\d+)$", v["name"]) or ["0"])[0]))
            if vers and vers[-1]["topics"]:
                p, pn, source = vers[-1], vers[-1]["name"], "agentDefinitionVersion"
        ag = {"bot": b["name"], "label": b["label"] or (p or {}).get("label"), "agentType": b["agentType"],
              "audience": "customer" if (b["agentType"] or "").lower().startswith(("einsteinservice", "externalcopilot", "agentforceservice")) else "employee",
              "botPath": b["path"], "planner": pn, "plannerPath": (p or {}).get("path"), "plannerVersions": allv,
              "topics": (p or {}).get("topics", []), "plannerActions": (p or {}).get("plannerActions", []),
              "missingPlanner": source != "plannerBundle", "topicsFrom": source if p else None}
        targets = set()
        for t in ag["topics"]:
            for a in t["actions"]:
                targets.add((a["targetType"], a["target"]))
            for fn in t.get("sharedActions", []):
                f = funcs.get(fn) or funcs.get(re.sub(r"_[0-9A-Za-z]{15,18}$", "", fn))
                if f:
                    targets.add((f["targetType"], f["target"]))
        for a in ag["plannerActions"]:
            targets.add((a["targetType"], a["target"]))
        ag["targets"] = sorted([{"type": t, "target": n} for t, n in targets if n], key=lambda x: (x["type"] or "", x["target"]))
        for t in ag["targets"]:
            if t["type"] == "apex":
                referenced_by[t["target"]].add(f"agent:{b['name']}")
            elif t["type"] == "flow":
                flow_called_by[t["target"]].add(f"agent:{b['name']}")
        agents.append(ag)
    for p in inv["planners"]:
        if p["name"] not in covered_planners:  # planner bundle with no bot in the export
            ag = {"bot": None, "label": p["label"], "agentType": None, "audience": "unknown", "planner": p["name"],
                  "plannerPath": p["path"], "plannerVersions": [p["name"]], "topics": p["topics"],
                  "plannerActions": p["plannerActions"], "missingPlanner": False,
                  "targets": sorted([{"type": a["targetType"], "target": a["target"]} for t in p["topics"] for a in t["actions"] if a["target"]], key=lambda x: x["target"])}
            agents.append(ag)
    for f in inv["functions"]:
        if f["targetType"] == "apex" and f["target"]:
            referenced_by[f["target"]].add(f"function:{f['name']}")
        if f["targetType"] == "flow" and f["target"]:
            flow_called_by[f["target"]].add(f"function:{f['name']}")
    inv["agents"] = agents
    del inv["planners"], inv["bots"], inv["agentVersions"]

    for vf in inv["vfPages"] + inv["vfComponents"]:
        for c in [vf.get("controller")] + vf.get("extensions", []):
            if c:
                referenced_by[c].add(f"vf:{vf['name']}")
    for es in inv["emailServices"]:
        if es.get("apexClass"):
            referenced_by[es["apexClass"]].add(f"email:{es['name']}")
    for a in inv["apex"]:
        if not a["isTest"]:
            for s in a["starts"]:
                referenced_by[s].add(f"apex:{a['name']}")
    for a in inv["apex"]:
        a["referencedBy"] = sorted(referenced_by.get(a["name"], set()))
    for f in inv["flows"]:
        f["calledBy"] = sorted(flow_called_by.get(f["name"], set()))

    inv["entryPoints"] = entry_points(inv, apex, lwc, aura, flows)


def reach(apex, start, depth=4):
    """Apex classes reachable from a set of class names (non-test), breadth-first."""
    seen, frontier = set(), [s for s in start if s in apex]
    for _ in range(depth):
        nxt = []
        for c in frontier:
            if c in seen:
                continue
            seen.add(c)
            nxt += [r for r in apex[c]["references"] if r in apex and not apex[r]["isTest"]]
        frontier = nxt
    return sorted(seen)


def entry_points(inv, apex, lwc, aura, flows):
    eps = []

    def add(**kw):
        kw.setdefault("folds", [])
        kw["apex"] = reach(apex, kw.pop("apexSeeds", []))
        eps.append(kw)

    # Lightning Web Components a person opens: exposed with a page target, or placed on a page/tab.
    ui_targets = ("lightning__AppPage", "lightning__HomePage", "lightning__RecordPage", "lightning__Tab",
                  "lightning__UtilityBar", "lightningCommunity__Page", "lightningCommunity__Default",
                  "lightning__RecordAction", "lightning__FlowScreen", "lightning__Inbox", "lightning__UrlAddressable")
    for c in inv["lwc"]:
        is_output = "lightning__AgentforceOutput" in c["targets"]
        if c["usedBy"] and not c["placedOn"]:
            continue  # child component: folded into its parent below
        if not (c["placedOn"] or (c["exposed"] and any(t in ui_targets for t in c["targets"])) or is_output):
            continue
        kids, stack = [], list(c["children"])
        while stack:
            k = stack.pop()
            if k in kids or k not in lwc:
                continue
            kids.append(k)
            stack += lwc[k]["children"]
        calls = sorted(set(c["apexCalls"]) | {x for k in kids for x in lwc[k]["apexCalls"]})
        add(id=f"lwc:{c['name']}", kind="agent-output" if is_output else "lwc", personaKind="human",
            title=c["label"] or c["name"], seed=c["folder"], files=c["files"] + [f for k in kids for f in lwc[k]["files"]],
            targets=c["targets"], placedOn=c["placedOn"], apps=c["apps"], objects=c["objects"],
            folds=[f"lwc:{k}" for k in kids], apexCalls=calls, apexSeeds=[x.split(".")[0] for x in calls],
            notPlaced=not c["placedOn"])
    for c in inv["aura"]:
        if c["kind"] != "component" or c["usedBy"] and not c["placedOn"]:
            continue
        ui = [i for i in c["implements"] if i.startswith(("flexipage:", "forceCommunity:", "force:appHost", "force:lightningQuickAction", "lightning:"))]
        if not (ui or c["placedOn"]):
            continue
        add(id=f"aura:{c['name']}", kind="aura", personaKind="human", title=c["name"], seed=c["folder"], files=c["files"],
            implements=c["implements"], placedOn=c["placedOn"], apps=c["apps"], scaffold=c["scaffold"],
            apexSeeds=[c["controller"].split(".")[-1]] if c.get("controller") else [])

    # Agentforce agents.
    for ag in inv["agents"]:
        ap = [t["target"] for t in ag["targets"] if t["type"] == "apex"]
        fl = [t["target"] for t in ag["targets"] if t["type"] == "flow"]
        add(id=f"agent:{ag['bot'] or ag['planner']}", kind="agent",
            personaKind="human", audience=ag["audience"], title=ag["label"] or ag["bot"],
            seed=ag.get("plannerPath") or ag.get("botPath"), files=[x for x in (ag.get("botPath"), ag.get("plannerPath")) if x],
            topics=[t["label"] for t in ag["topics"]], missingPlanner=ag["missingPlanner"],
            folds=[f"flow:{f}" for f in fl if f in flows], standardActions=[t["target"] for t in ag["targets"] if t["type"] not in ("apex", "flow")],
            externalFlows=[f for f in fl if f not in flows], apexSeeds=ap)

    # Flows.
    for f in inv["flows"]:
        if f.get("parseError"):
            continue
        pt, trig = f["processType"], f["trigger"] or {}
        sub = [s for s in f["subflows"] if s in flows]
        common = dict(title=f["label"] or f["name"], seed=f["path"], files=[f["path"]], status=f["status"],
                      folds=[f"flow:{s}" for s in sub], apexSeeds=list(f["apexActions"]))
        if pt == "Flow":
            add(id=f"flow:{f['name']}", kind="screen-flow", personaKind="human", calledBy=f["calledBy"], **common)
        elif trig.get("type") in ("RecordAfterSave", "RecordBeforeSave", "RecordBeforeDelete"):
            add(id=f"flow:{f['name']}", kind="record-triggered-flow", personaKind="system", trigger=trig, **common)
        elif trig.get("type") == "Scheduled" or (trig.get("schedule")):
            add(id=f"flow:{f['name']}", kind="scheduled-flow", personaKind="system", trigger=trig, **common)
        elif trig.get("type") == "PlatformEvent" or f.get("platformEvent"):
            add(id=f"flow:{f['name']}", kind="platform-event-flow", personaKind="system", trigger=trig, **common)
        elif pt in ("RoutingFlow",):
            add(id=f"flow:{f['name']}", kind="routing-flow", personaKind="system", **common)
        elif not f["calledBy"]:
            add(id=f"flow:{f['name']}", kind="orphan-autolaunched-flow", personaKind="system", orphan=True, **common)

    # Apex surfaces nothing above starts.
    for a in inv["apex"]:
        if a["isTest"] or a["name"] in SCAFFOLD_APEX:
            continue
        seeds = [a["name"]]
        base = dict(title=a["name"], seed=a["path"], files=[a["path"]], apexSeeds=seeds)
        if a["rest"]:
            add(id=f"apex-rest:{a['name']}", kind="apex-rest", personaKind="external", rest=a["rest"], **base)
        if "Schedulable" in a["implements"] and not any(r.startswith("apex:") for r in a["referencedBy"]):
            add(id=f"apex-schedule:{a['name']}", kind="apex-schedule", personaKind="system", **base)
        if "Batchable" in a["implements"] and not a["referencedBy"]:
            add(id=f"apex-batch:{a['name']}", kind="apex-batch", personaKind="system", **base)
        if "InboundEmailHandler" in a["implements"]:
            add(id=f"apex-email:{a['name']}", kind="apex-email", personaKind="external", **base)
        if a["invocable"] and not a["referencedBy"]:
            add(id=f"apex-invocable:{a['name']}", kind="orphan-invocable", personaKind="system", orphan=True,
                invocable=a["invocable"], **base)
        if a["auraEnabled"] and not a["referencedBy"] and not a["rest"]:
            add(id=f"apex-aura:{a['name']}", kind="orphan-aura-enabled", personaKind="system", orphan=True,
                methods=[m["method"] for m in a["auraEnabled"]], **base)
    for t in inv["triggers"]:
        add(id=f"trigger:{t['name']}", kind="apex-trigger", personaKind="system", title=f"{t['name']} ({t['object']})",
            seed=t["path"], files=[t["path"]], object=t["object"], events=t["events"], apexSeeds=t["calls"])
    for vf in inv["vfPages"]:
        if vf["scaffold"]:
            continue
        add(id=f"vf:{vf['name']}", kind="visualforce", personaKind="human", title=vf["name"], seed=vf["path"], files=[vf["path"]],
            apexSeeds=[c for c in [vf["controller"]] + vf["extensions"] if c])
    for es in inv["emailServices"]:
        if es.get("apexClass") and not any(e["id"] == f"apex-email:{es['apexClass']}" for e in eps):
            add(id=f"email:{es['name']}", kind="email-service", personaKind="external", title=es["name"], seed=es["path"],
                files=[es["path"]], apexSeeds=[es["apexClass"]])
    return eps


def summary(inv):
    out = [f"repo {inv['repo']} · format {inv['format']} · roots {len(inv['metadataRoots'])}"]
    out.append(f"apex {len(inv['apex'])} (tests {sum(a['isTest'] for a in inv['apex'])}) · triggers {len(inv['triggers'])} · "
               f"lwc {len(inv['lwc'])} · aura {len(inv['aura'])} · flows {len(inv['flows'])} · agents {len(inv['agents'])} · "
               f"lightning pages {len(inv['flexipages'])} · apps {len(inv['apps'])} · vf {len(inv['vfPages'])} · "
               f"objects {inv['objects']['count']} · named credentials {len(inv['namedCredentials'])}")
    by = defaultdict(list)
    for e in inv["entryPoints"]:
        by[(e["personaKind"], e["kind"])].append(e["id"].split(":", 1)[1])
    for (pk, k), ids in sorted(by.items()):
        out.append(f"  {pk:8} {k:26} {len(ids):3}  {', '.join(ids)[:150]}")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("repo")
    ap.add_argument("--out")
    ap.add_argument("--repo-name", help="name used as the citation prefix (default: the folder name)")
    ap.add_argument("--summary", action="store_true", help="print a short summary instead of the JSON")
    a = ap.parse_args()
    name = a.repo_name or os.path.basename(os.path.abspath(a.repo))
    inv = build(a.repo, name)
    if a.out:
        with open(a.out, "w") as f:
            json.dump(inv, f, indent=1)
    if a.summary or a.out:
        print(summary(inv))
    else:
        json.dump(inv, sys.stdout, indent=1)


if __name__ == "__main__":
    main()
