#!/usr/bin/env python3
"""Find the Breeze API key (and the project / API base next to it) the same way in every skill. Stdlib only.

Lookup order, first hit wins:
  1. env BREEZE_API_KEY
  2. `apiKey` in the nearest .breeze.json, from the current folder up to the filesystem root
  3. `apiKey` in ~/.breeze.json; on WSL also the Windows profile's .breeze.json (/mnt/c/Users/<name>), when exactly
     one real profile has one

The project uuid and apiBase come from the nearest .breeze.json (the workspace's own link), never from a key file
found further up, so a key in the home folder never points a workspace at another project.

CLI (the key itself is never printed):
  breeze_key.py check [--project <uuid>] [--verify]
    prints one JSON line: {"found": true|false, "source": "<env|path>", "project": ..., "apiBase": ...,
    "verified": true|false|null, "detail": "..."}; exit 0 when a key was found (and, with --verify, accepted).
  --verify makes one read-only call with the key (the project's repository list); 401/403 = key refused.
"""
import argparse
import glob
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_API_BASE = "https://isometric-backend.accionbreeze.com"


def _load(path):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return {}


def _walk_up(start=None):
    d = os.path.abspath(start or os.getcwd())
    while True:
        p = os.path.join(d, ".breeze.json")
        if os.path.isfile(p):
            yield p
        nd = os.path.dirname(d)
        if nd == d:
            return
        d = nd


SHARED_PROFILES = {"public", "default", "default user", "all users", "defaultappool"}


def _home_files():
    home = os.path.join(os.path.expanduser("~"), ".breeze.json")
    if os.path.isfile(home):
        yield home
    # WSL: the key is often set up from Windows, in the Windows profile. Used only when exactly one real profile has
    # one, so a shared machine never hands this user someone else's key.
    win = [p for p in glob.glob("/mnt/c/Users/*/.breeze.json")
           if os.path.basename(os.path.dirname(p)).lower() not in SHARED_PROFILES]
    if len(win) == 1 and win[0] != home:
        yield win[0]


def _plugin_api_base():
    here = os.path.dirname(os.path.abspath(__file__))
    return _load(os.path.join(here, "..", "..", "breeze.config.json")).get("apiBase")


def find(start=None):
    """(key, source, workspace_config). source is 'env', a file path, or '' when no key was found."""
    nearest = next(_walk_up(start), None)
    workspace = _load(nearest) if nearest else {}
    if os.environ.get("BREEZE_API_KEY"):
        return os.environ["BREEZE_API_KEY"].strip(), "env BREEZE_API_KEY", workspace
    for p in list(_walk_up(start)) + list(_home_files()):
        key = (_load(p).get("apiKey") or "").strip()
        if key:
            return key, p, workspace
    return "", "", workspace


def api_base(workspace=None, override=None):
    w = workspace if workspace is not None else find()[2]
    return (override or os.environ.get("BREEZE_API_BASE") or w.get("apiBase") or _plugin_api_base()
            or DEFAULT_API_BASE).rstrip("/")


def verify(key, base, project):
    """True / False (refused) / None (could not tell), with a short reason."""
    if not project:
        return None, "no project to check against"
    q = urllib.parse.urlencode({"filters[projectUuid][$eq]": project, "limit": 1})
    req = urllib.request.Request(f"{base}/code-ontology?{q}", headers={"api-key": key})
    try:
        urllib.request.urlopen(req, timeout=30).read()
        return True, "accepted"
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return False, f"refused ({e.code}): generate a new key"
        return None, f"HTTP {e.code}"
    except Exception as e:   # noqa: BLE001 — network trouble says nothing about the key
        return None, type(e).__name__


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["check"])
    ap.add_argument("--project", default="")
    ap.add_argument("--api-base", default="")
    ap.add_argument("--verify", action="store_true")
    a = ap.parse_args()
    key, source, workspace = find()
    project = a.project or workspace.get("projectUuid") or ""
    base = api_base(workspace, a.api_base)
    out = {"found": bool(key), "source": source or None, "project": project or None, "apiBase": base,
           "verified": None, "detail": "" if key else
           "no key in BREEZE_API_KEY, any .breeze.json from here up, or ~/.breeze.json"}
    if key and a.verify:
        out["verified"], out["detail"] = verify(key, base, project)
    print(json.dumps(out))
    sys.exit(0 if key and out["verified"] is not False else 1)


if __name__ == "__main__":
    main()
