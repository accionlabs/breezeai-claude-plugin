#!/usr/bin/env python3
"""P5 join for /breeze:onboard-project: match every human REST call to a System handler.

Reads the LIVE functional graph (Api nodes over REST), never payload files — the
upsert dedups apis, so payloads and graph differ.

  python3 join.py [--project <uuid>] [--out .breeze/join_report.json]
                  [--verbless "/App/Home/SaveSnapshot,..."]   MVC actions with no verb attribute (match any method)

Rules
- key = METHOD + path; path lower-cased, query string and trailing "/" dropped, {param} → :p.
- PHP front controllers (index.php?module=M&action=A, index.php?entryPoint=E): key = file + those parameters,
  other parameters dropped; a leading "/" is optional and any method matches.
- A human call whose path matches a System handler but whose method differs is a match only if
  that path is listed in --verbless (an MVC action without [HttpGet]/[HttpPost] accepts any verb).
- Results: matched · verb-agnostic · method-mismatch · NO HANDLER (the code has nothing at that
  path — a finding for the customer, not a graph fix) · external (absolute URL to another host).
- System routes nobody calls are listed too (page GETs are expected there).

Credentials: env BREEZE_API_KEY or apiKey in .breeze.json (cwd). Never printed.
"""
import argparse
import http.client
import json
import os
import re
import sys
import time
import urllib.parse
from collections import Counter


sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../shared/sync"))
import sync_nodes  # noqa: E402,F401  (its connect handling: short window per address, several rounds)


def cfg(project):
    c = json.load(open(".breeze.json")) if os.path.exists(".breeze.json") else {}
    key = os.environ.get("BREEZE_API_KEY") or c.get("apiKey")
    if not key:
        raise SystemExit("no API key (BREEZE_API_KEY or .breeze.json apiKey)")
    return (c.get("apiBase") or "https://isometric-backend.accionbreeze.com").rstrip("/"), {"api-key": key}, project or c.get("projectUuid")


def fetch(base, hdr, uuid, label):
    """All nodes of a label over one kept-open connection (a big graph needs many pages)."""
    u = urllib.parse.urlsplit(base)
    conn, rows, page, tries = None, {}, 1, 0
    while True:
        q = urllib.parse.urlencode({"page": page, "limit": 500})
        try:
            conn = conn or (http.client.HTTPConnection if u.scheme == "http" else http.client.HTTPSConnection)(u.netloc, timeout=120)
            conn.request("GET", f"{u.path}/functional-graph/{uuid}/{label}?{q}", headers=hdr)
            r = conn.getresponse()
            raw = r.read()
            if r.status != 200:
                raise OSError(f"HTTP {r.status}")
        except (OSError, http.client.HTTPException) as e:
            conn, tries = None, tries + 1
            if tries > 5 or str(e) in ("HTTP 401", "HTTP 403", "HTTP 404"):
                raise SystemExit(f"GET {label} failed: {e}")
            time.sleep(2 * tries)
            continue
        tries, data = 0, json.loads(raw).get("data", [])
        rows.update((n["id"], n) for n in data)
        if len(data) < 500:
            return list(rows.values())
        page += 1


def is_front_controller(url):
    return bool(re.match(r"(?i)^/?([\w.-]+/)*[\w.-]+\.php(?=[?#]|$)", url or ""))


def norm(url):
    url = url or ""
    if is_front_controller(url):
        # PHP front controller: the query string picks the handler, so keep the parameters that do.
        path, _, rest = url.partition("?")
        query, _, frag = rest.partition("#")
        q = {k.lower(): v for k, v in urllib.parse.parse_qsl(query)}
        keys = ("entrypoint",) if q.get("entrypoint") else ("module", "action")
        pick = "&".join(f"{k}={q[k]}" for k in keys if q.get(k))
        u = path.lstrip("/") + (f"?{pick}" if pick else "") + (f"#{frag}" if frag else "")
    else:
        u = re.sub(r"\?.*", "", url).rstrip("/")
    return re.sub(r"\{[^}]+\}", ":p", u.lower())


def persona(api):
    m = re.match(r"Persona: (.*)", api.get("embedText") or "")
    return m.group(1).strip() if m else "?"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project")
    ap.add_argument("--out", default=".breeze/join_report.json")
    ap.add_argument("--verbless", default="")
    o = ap.parse_args()
    base, hdr, uuid = cfg(o.project)
    verbless = {norm(v) for v in o.verbless.split(",") if v}
    apis = [a for a in fetch(base, hdr, uuid, "Api") if (a.get("type") or "").upper() == "REST" and a.get("url")]
    system = [a for a in apis if persona(a) in ("System", "External System")]
    human = [a for a in apis if persona(a) not in ("System", "External System")]
    handlers = {}
    for a in system:
        handlers.setdefault(norm(a["url"]), set()).add((a.get("method") or "GET").upper())
    rows = []
    for a in human:
        url, m = a["url"], (a.get("method") or "GET").upper()
        if re.match(r"(?i)^(https?:)?//", url):
            res = "external"
        elif not url.startswith("/") and not is_front_controller(url):
            res = "relative-url"  # fix the generator: urls must be absolute paths (/<app>/<controller>/<action>)
        else:
            p = norm(url)
            if p not in handlers:
                res = "NO HANDLER"
            elif m in handlers[p]:
                res = "matched"
            elif p in verbless or is_front_controller(url):  # PHP pages read $_REQUEST: any method reaches them
                res = "verb-agnostic"
            else:
                res = f"method-mismatch (System has {','.join(sorted(handlers[p]))})"
        rows.append({"result": res, "persona": persona(a), "method": m, "url": url, "apiId": a["id"]})
    called = {norm(r["url"]) for r in rows}
    uncalled = sorted(f"{','.join(sorted(ms))} {p}" for p, ms in handlers.items() if p not in called)
    summary = Counter(r["result"].split(" (")[0] for r in rows)
    report = {"humanRestCalls": len(rows), "summary": dict(summary), "calls": rows, "systemRoutesNotCalledByHumans": uncalled}
    os.makedirs(os.path.dirname(o.out) or ".", exist_ok=True)
    json.dump(report, open(o.out, "w"), indent=1)
    print(json.dumps(report["summary"]))
    for r in rows:
        if r["result"] != "matched":
            print(f"  {r['result']:<34} {r['method']:<6} {r['url']}  [{r['persona']}]")
    print(f"report → {o.out}")


if __name__ == "__main__":
    main()
