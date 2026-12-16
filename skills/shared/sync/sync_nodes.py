#!/usr/bin/env python3
"""Write a generated graph payload to Breeze through sync-nodes.

The generation agents build the same nested payloads as before (functional: persona → outcome →
scenario → step → action → apis; design: userJourneys → flows → pages → components). This script
turns one payload into sync-nodes operations and sends it:

    POST <apiBase>/graph-sync/<projectUuid>/sync-nodes/dry-run   (validate, nothing written)
    POST <apiBase>/graph-sync/<projectUuid>/sync-nodes           (write, one transaction)

- Every create carries ifExists:"reuse": a node that already exists (same name under the same
  parent; Flow/Page/Component: same name + platform in the project) is reused, not duplicated,
  and only its empty fields are filled. Re-running a payload is therefore safe.
- The request carries a batchId derived from the payload, so a resend after a timeout (504)
  returns the first response instead of writing twice.
- Nested objects (Api request/response, Component props/states/slots) are sent as JSON strings.

Usage:
  sync_nodes.py functional <payload.json> --project <uuid> [--api-base URL] [--dry-run]
  sync_nodes.py design     <payload.json> --project <uuid> [--api-base URL] [--dry-run]
  sync_nodes.py ops        <ops.json>     --project <uuid> [--api-base URL] [--dry-run]

<payload.json> may be the bare payload, or a wrapper with "payload" (functional upsert body) or
"data" (design).

Update runs (update-graph) send the AFTER state of the nodes they touch: a node that carries "id"
is updated in place (its "set" = the given fields; its children are walked as usual); with
"_context": true it is not touched at all and only anchors its children; a node
without "id" is created (reused if an identical name exists under the same parent). Two optional
top-level keys finish the change in the same transaction:
  "deletes":  [{"label": "Scenario", "id": "<id>", "reason": "..."}]   -> delete ops
  "extraOps": [ready sync-nodes ops]                                    -> e.g. a "move" (links + unlink) to a new parent
An "update" op ADDS the links it carries (e.g. a Page's new Steps, a Component's new Actions) and never removes
one, so it never changes a node's parent: use "move" for that ("move" needs a non-empty "unlink"). `ops` sends a ready {"nodes": [...]} body (architecture) with the same retry,
batchId and reuse defaults.

Auth: env BREEZE_API_KEY, else apiKey in the nearest .breeze.json. API base: --api-base, env
BREEZE_API_BASE, else apiBase in .breeze.json / breeze.config.json. The key is never printed.

Prints ONE JSON line: {"status": "ok"|"invalid"|"error", "http": n, "byOp": {"create": n, "update": n,
"delete": n, "move": n}, "created": n (new nodes), "reused": n,
"replayed": bool, "ops": n, "batchId": "...", "refs": {ref: id}, "problems": [...]}.
Exit code 0 = written (or dry run valid), 2 = refused by validation, 1 = other error.
"""

import argparse
import http.client
import hashlib
import json
import os
import socket
import sys
import time
import urllib.parse

FUNCTIONAL_LEVELS = [
    # (payload list key, label, name field, child list key)
    ("personas", "Persona", "persona", "outcomes"),
    ("outcomes", "Outcome", "outcome", "scenarios"),
    ("scenarios", "Scenario", "scenario", "steps"),
    ("steps", "Step", "step", "actions"),
    ("actions", "Action", "action", "apis"),
]
# Keys of a payload node that are structure, not properties.
STRUCTURE_KEYS = {"id", "_context", "citations", "outcomes", "scenarios", "steps", "actions", "apis",
                  "flows", "pages", "components", "children", "stepIds", "actionIds",
                  "scenarioId", "pageIds"}


# ── helpers ──────────────────────────────────────────────────────────────────────────────────────

def find_up(name):
    d = os.getcwd()
    while True:
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
        nd = os.path.dirname(d)
        if nd == d:
            return None
        d = nd


def load_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return {}


def config():
    bj = find_up(".breeze.json")
    breeze = load_json(bj) if bj else {}
    here = os.path.dirname(os.path.abspath(__file__))
    plugin_cfg = load_json(os.path.join(here, "..", "..", "..", "breeze.config.json"))
    key = os.environ.get("BREEZE_API_KEY") or breeze.get("apiKey")
    base = (os.environ.get("BREEZE_API_BASE") or breeze.get("apiBase") or plugin_cfg.get("apiBase") or "").rstrip("/")
    return key, base, breeze.get("projectUuid")


def props(node):
    """The node's own properties for `set`: structure keys dropped, nested objects as JSON strings."""
    out = {}
    for k, v in node.items():
        if k in STRUCTURE_KEYS or v is None:
            continue
        if isinstance(v, dict) or (isinstance(v, list) and any(isinstance(x, (dict, list)) for x in v)):
            v = json.dumps(v, ensure_ascii=False)
        out[k] = v
    return out


class Builder:
    def __init__(self):
        self.ops = []
        self.n = 0

    def ref(self, prefix):
        self.n += 1
        return f"{prefix}{self.n}"

    def create(self, label, node, links, prefix):
        if node.get("id") and node.get("_context"):  # an unchanged ancestor, only there to hang children on
            return node["id"]
        if node.get("id"):  # an existing node named by id: update it in place, no create
            op = {"op": "update", "label": label, "ref": node["id"], "set": props(node)}
            if node.get("citations"):
                op["citations"] = node["citations"]
            if links:
                op["links"] = links
            if not op["set"]:
                op.pop("set")
            if len(op) > 3:
                self.ops.append(op)
            return node["id"]
        r = self.ref(prefix)
        op = {"op": "create", "label": label, "ref": r, "ifExists": "reuse", "set": props(node)}
        if links:
            op["links"] = links
        if node.get("citations"):
            op["citations"] = node["citations"]
        self.ops.append(op)
        return r


# ── payload → operations ─────────────────────────────────────────────────────────────────────────

def functional_ops(payload):
    b = Builder()

    def walk(items, depth, parent_ref):
        key, label, _name, child_key = FUNCTIONAL_LEVELS[depth]
        for node in items or []:
            links = [{"label": FUNCTIONAL_LEVELS[depth - 1][1], "refs": [parent_ref]}] if parent_ref else []
            r = b.create(label, node, links, label[0].lower())
            if depth + 1 < len(FUNCTIONAL_LEVELS):
                walk(node.get(child_key), depth + 1, r)
            else:
                for api in node.get("apis") or []:
                    b.create("Api", api, [{"label": "Action", "refs": [r]}], "api")

    walk(payload.get("personas"), 0, None)
    return b.ops


def design_ops(payload):
    b = Builder()

    def components(items, page_ref=None, comp_ref=None):
        for c in items or []:
            links = [{"label": "Page", "refs": [page_ref]}] if page_ref else [{"label": "Component", "refs": [comp_ref]}]
            if c.get("actionIds"):
                links.append({"label": "Action", "refs": list(c["actionIds"])})
            r = b.create("Component", c, links, "c")
            components(c.get("children"), comp_ref=r)

    for uj in payload.get("userJourneys") or []:
        links = [{"label": "Scenario", "refs": [uj["scenarioId"]]}] if uj.get("scenarioId") else []
        uj_ref = b.create("UserJourney", uj, links, "uj")
        for fl in uj.get("flows") or []:
            fl_links = [{"label": "UserJourney", "refs": [uj_ref]}]
            if fl.get("stepIds"):
                fl_links.append({"label": "Step", "refs": list(fl["stepIds"])})
            fl_ref = b.create("Flow", fl, fl_links, "f")
            for pg in fl.get("pages") or []:
                pg_links = [{"label": "Flow", "refs": [fl_ref]}]
                if pg.get("stepIds"):
                    pg_links.append({"label": "Step", "refs": list(pg["stepIds"])})
                pg_ref = b.create("Page", pg, pg_links, "p")
                components(pg.get("components"), page_ref=pg_ref)
    return merge_shared(b.ops)


SHARED_LABELS = ("Flow", "Page", "Component")


def merge_shared(ops):
    """One create per (label, name) in a batch: a Page shared by two flows or a Component on two pages is created
    once with all its parent links (the server refuses a second CREATE of the same name in one batch). Refs to the
    dropped copies are pointed at the kept one, then ops are ordered so every op follows the refs it links to."""
    first, alias, out = {}, {}, []
    for op in ops:
        name = str((op.get("set") or {}).get("name", "")).strip().lower()
        key = (op["label"], name) if op["op"] == "create" and op["label"] in SHARED_LABELS and name else None
        if key and key in first:
            keep = first[key]
            alias[op["ref"]] = keep["ref"]
            for ln in op.get("links") or []:
                ex = next((l for l in keep.setdefault("links", []) if l["label"] == ln["label"]), None)
                if ex is None:
                    keep["links"].append({"label": ln["label"], "refs": list(ln["refs"])})
                else:
                    ex["refs"] += [r for r in ln["refs"] if r not in ex["refs"]]
            for c in op.get("citations") or []:
                if c not in keep.setdefault("citations", []):
                    keep["citations"].append(c)
            continue
        if key:
            first[key] = op
        out.append(op)
    if not alias:
        return out
    for op in out:
        for ln in op.get("links") or []:
            ln["refs"] = list(dict.fromkeys(alias.get(r, r) for r in ln["refs"]))
    # stable topological order: an op after every in-batch ref it links to
    refs = {op["ref"]: op for op in out}
    done, ordered = set(), []
    def visit(op, stack=()):
        if op["ref"] in done or op["ref"] in stack:
            return
        for ln in op.get("links") or []:
            for r in ln["refs"]:
                if r in refs and r != op["ref"]:
                    visit(refs[r], stack + (op["ref"],))
        done.add(op["ref"]); ordered.append(op)
    for op in out:
        visit(op)
    return ordered


def ready_ops(body):
    nodes = body.get("nodes") if isinstance(body, dict) else body
    for op in nodes or []:
        if op.get("op") == "create":
            op.setdefault("ifExists", "reuse")
        # EventTopic payload / headers / routesTo / options are validated as real arrays / objects by the server
        # ("options must be an object"), so they are sent as-is; other labels get nested objects as JSON strings.
        if isinstance(op.get("set"), dict) and op.get("label") != "EventTopic":
            op["set"] = {k: (json.dumps(v, ensure_ascii=False) if isinstance(v, dict) else v) for k, v in op["set"].items()}
    return nodes or []


def tail_ops(body):
    """Deletes and extra ops an update run sends after its creates / updates (same transaction)."""
    out = []
    for d in body.get("deletes") or []:
        if d.get("label") and d.get("id"):
            out.append({"op": "delete", "label": d["label"], "ref": d["id"]})
    out += ready_ops(body.get("extraOps") or [])
    return out


# ── transport ────────────────────────────────────────────────────────────────────────────────────

# A load balancer publishes several addresses; when one does not answer, Python's default connect waits the full
# request timeout on it before trying the next (seen Dec 2026: one of three ALB IPs dead from a client network ->
# every write stalled 30-120 s). Give each address a short connect window, then the full timeout for the request.
# A lossy path drops connects on every address at random (seen Dec 2026: half of them), so go round the list several times.
_CONNECT_TIMEOUT = float(os.environ.get("BREEZE_CONNECT_TIMEOUT", "3"))
_CONNECT_ROUNDS = 4
_orig_create_connection = socket.create_connection
_fails = {}   # address -> connect failures in this run; fewest first


def _create_connection(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None, **kw):
    host, port = address
    last = None
    infos = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
    infos.sort(key=lambda i: _fails.get(i[4][0], 0))
    for family, socktype, proto, _, sa in infos * _CONNECT_ROUNDS:
        sock = None
        try:
            sock = socket.socket(family, socktype, proto)
            sock.settimeout(_CONNECT_TIMEOUT)
            if source_address:
                sock.bind(source_address)
            sock.connect(sa)
            if timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
                sock.settimeout(timeout)
            else:
                sock.settimeout(None)
            return sock
        except OSError as e:
            last = e
            _fails[sa[0]] = _fails.get(sa[0], 0) + 1
            if sock is not None:
                sock.close()
    if last is not None:
        raise last
    return _orig_create_connection(address, timeout, source_address)


socket.create_connection = _create_connection


_held = {}   # (scheme, host) -> open connection: a write makes one read per action with apis, so reuse it


def request(method, url, key, body=None, timeout=120):
    """(status, json). Status 0 = network failure. A resend is safe: reads, or writes that carry a batchId."""
    u = urllib.parse.urlsplit(url)
    at = (u.scheme, u.netloc)
    headers = {"api-key": key, **({"content-type": "application/json"} if body is not None else {})}
    data = json.dumps(body).encode() if body is not None else None
    for _ in range(2):
        reused = at in _held
        try:
            if not reused:
                _held[at] = (http.client.HTTPConnection if u.scheme == "http" else http.client.HTTPSConnection)(u.netloc, timeout=timeout)
            conn = _held[at]
            if conn.sock:
                conn.sock.settimeout(timeout)
            conn.request(method, u.path + (f"?{u.query}" if u.query else ""), body=data, headers=headers)
            r = conn.getresponse()
            raw = r.read()
            if r.will_close:
                _held.pop(at, None)
        except (OSError, http.client.HTTPException) as e:  # timeout, connection reset
            stale = _held.pop(at, None)
            if stale:
                stale.close()
            if reused and not isinstance(e, TimeoutError):
                continue   # the server had closed the idle connection: once more on a new one
            return 0, {"message": f"{type(e).__name__}: {e}"}
        try:
            return r.status, json.loads(raw or b"{}")
        except ValueError:
            return r.status, {"message": raw[:500].decode(errors="replace")}
    return 0, {"message": "connection closed"}


def post(url, body, key, timeout=120):
    return request("POST", url, key, body, timeout)


def problems_of(resp):
    out = []
    for n in (resp.get("nodes") or []) if isinstance(resp, dict) else []:
        for p in n.get("problems") or []:
            if p.get("severity") == "warning":
                continue
            out.append({"index": n.get("index"), "label": n.get("label"), "ref": n.get("ref"),
                        "code": p.get("code"), "message": p.get("message"), "existingId": p.get("existingId")})
    if not out and isinstance(resp, dict) and resp.get("message"):
        out.append({"message": resp["message"]})
    return out


def get(url, key, timeout=60):
    return request("GET", url, key, None, timeout)


def with_retry(fn, tries=4):
    """Network failures (connect hang, reset, 502/503/504) are retried; everything else is returned."""
    st, resp = 0, {}
    for i in range(tries):
        st, resp = fn()
        if st not in (0, 502, 503, 504):
            break
        time.sleep(5 * (i + 1))
    return st, resp


def retarget(nodes, old, new):
    """Point every link at `new` where it named the ref `old`."""
    for op in nodes:
        for ln in op.get("links") or []:
            ln["refs"] = [new if r == old else r for r in ln.get("refs") or []]


def existing_apis(base, project, key, action_id):
    q = urllib.parse.urlencode({"filters[projectUuid][$eq]": project, "filters[actionId][$eq]": action_id, "limit": 200})
    st, resp = with_retry(lambda: get(f"{base}/functional-graph/v2/get-nodes/Api?{q}", key))
    data = resp.get("data") if isinstance(resp, dict) else None
    rows = data.get("data", data) if isinstance(data, dict) else data
    return {(str(r.get("method", "")).upper(), str(r.get("url", "")).strip()) for r in rows or [] if isinstance(r, dict)}


def settle(nodes, project, base, key, extra):
    """Dry-run until the request is valid or cannot be fixed here. Two gaps of ifExists:"reuse" are closed:
    - a create the server reports as ALREADY_EXISTS with an existingId (a UserJourney, keyed by its scenario, is not
      matched by reuse) becomes an update of that node, and links to its ref point at the existing id;
    - Api has no merge key: an Api under a reused Action that already has the same method + url is dropped."""
    fixed_apis = False
    for _ in range(4):
        st, resp = with_retry(lambda: post(f"{base}/graph-sync/{project}/sync-nodes/dry-run", dict(extra, nodes=nodes), key))
        if st not in (200, 400) or not isinstance(resp, dict):
            return st, resp, nodes
        if resp.get("valid") is not False:
            if fixed_apis:
                return st, resp, nodes
            fixed_apis = True
            reused = {n.get("ref"): n["reusesExisting"] for n in resp.get("nodes") or [] if n.get("reusesExisting")}
            cache, drop = {}, set()
            for i, op in enumerate(nodes):
                if op.get("op") != "create" or op.get("label") != "Api":
                    continue
                parent = next((r for ln in op.get("links") or [] if ln.get("label") == "Action" for r in ln.get("refs") or []), None)
                action_id = reused.get(parent) or (parent if parent and parent not in {o["ref"] for o in nodes} else None)
                if not action_id:
                    continue
                if action_id not in cache:
                    cache[action_id] = existing_apis(base, project, key, action_id)
                s = op.get("set") or {}
                if (str(s.get("method", "")).upper(), str(s.get("url", "")).strip()) in cache[action_id]:
                    drop.add(i)
            if not drop:
                return st, resp, nodes
            nodes = [op for i, op in enumerate(nodes) if i not in drop]
            continue
        changed = False
        for n in resp.get("nodes") or []:
            for p in n.get("problems") or []:
                i = n.get("index")
                if p.get("code") == "ALREADY_EXISTS" and p.get("existingId") and i is not None and nodes[i].get("op") == "create":
                    op = nodes[i]
                    old = op["ref"]
                    op.update(op="update", ref=p["existingId"])
                    op.pop("ifExists", None)
                    op["links"] = [ln for ln in op.get("links") or [] if ln.get("label") != "Scenario"] or None
                    if not op["links"]:
                        op.pop("links")
                    retarget(nodes, old, p["existingId"])
                    changed = True
                    break
        if not changed:
            return st, resp, nodes
    return st, resp, nodes


def send(nodes, project, base, key, dry_run, extra):
    if not nodes:
        return 0, dict(ops=0, status="ok", http=200, created=0, reused=0, replayed=False, refs={}, problems=[])
    st, resp, nodes = settle(nodes, project, base, key, extra)
    body = dict(extra, nodes=nodes)
    batch = hashlib.sha256(json.dumps([project, body], sort_keys=True).encode()).hexdigest()[:40]
    by_op = {}
    for n in nodes:
        by_op[n.get("op")] = by_op.get(n.get("op"), 0) + 1
    summary = {"ops": len(nodes), "byOp": by_op, "batchId": f"plugin.{batch}"}
    if st != 200 or (isinstance(resp, dict) and resp.get("valid") is False):
        return 2 if st in (200, 400) else 1, dict(summary, status="invalid" if st in (200, 400) else "error",
                                                http=st, problems=problems_of(resp)[:25])
    if dry_run:
        reuses = sum(1 for n in resp.get("nodes") or [] if n.get("reusesExisting"))
        return 0, dict(summary, status="ok", http=st, dryRun=True, created=by_op.get("create", 0) - reuses,
                       reused=reuses, problems=[])

    body["batchId"] = summary["batchId"]
    delays = [0, 5, 15, 30, 60]
    for i, wait in enumerate(delays):
        time.sleep(wait)
        st, resp = post(f"{base}/graph-sync/{project}/sync-nodes", body, key)
        msg = (resp.get("message") or "") if isinstance(resp, dict) else ""
        retry = st in (0, 502, 503, 504) or (st == 409 and ("retry" in msg.lower() or "still being written" in msg))
        if not retry or i == len(delays) - 1:
            break
    if st == 200:
        refs = resp.get("data") or {}
        reused = resp.get("reused") or []
        return 0, dict(summary, status="ok", http=st, created=max(0, len(refs) - len(reused)), reused=len(reused),
                       replayed=bool(resp.get("replayed")), refs=refs, problems=[])
    return (2 if st == 400 else 1), dict(summary, status="invalid" if st == 400 else "error", http=st,
                                        problems=problems_of(resp)[:25])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("kind", choices=["functional", "design", "ops"])
    ap.add_argument("file")
    ap.add_argument("--project")
    ap.add_argument("--api-base")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--document-id", type=int)
    ap.add_argument("--print-ops", action="store_true", help="print the operations and exit (no network)")
    a = ap.parse_args()

    key, base, cfg_project = config()
    project = a.project or cfg_project
    base = (a.api_base or base).rstrip("/")
    src = load_json(a.file)
    if not src:
        print(json.dumps({"status": "error", "problems": [{"message": f"cannot read {a.file}"}]}))
        return 1
    if a.kind == "functional":
        body = src.get("payload", src)
        nodes = functional_ops(body)
    elif a.kind == "design":
        body = src.get("data", src.get("payload", src))
        nodes = design_ops(body)
    else:
        body = None
        nodes = ready_ops(src)
    if isinstance(body, dict):
        nodes += tail_ops(body)
    if a.print_ops:
        print(json.dumps({"nodes": nodes}, indent=1, ensure_ascii=False))
        return 0
    if not (key and base and project):
        print(json.dumps({"status": "error", "problems": [{"message": "missing api key, api base or project uuid"}]}))
        return 1
    extra = {"documentId": a.document_id} if a.document_id else {}
    code, summary = send(nodes, project, base, key, a.dry_run, extra)
    print(json.dumps(summary, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
