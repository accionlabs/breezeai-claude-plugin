#!/usr/bin/env python3
"""Validate both halves of one entry point with the shared validator, then write them in ONE sync-nodes request.

  php_commit.py <human.json> [<system.json>] --project UUID --repo-name NAME --repo-root DIR [--api-base URL] [--check-only]

A file may be '-' when that half does not exist (a job has no human half). Exit 0 written / checks pass · 2 validation
or server refusal · 1 other error. The API key is read by sync_nodes.py (env BREEZE_API_KEY or .breeze.json), never here.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile

SHARED = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "shared"))
COMMON = ("schema", "rule-a", "persona", "citations", "descriptions", "citation-completeness")


def nodes(payload):
    for p in payload["personas"]:
        for o in p["outcomes"]:
            for s in o["scenarios"]:
                yield s
                for st in s["steps"]:
                    yield st
                    yield from st["actions"]


def check(path, kind, a):
    raw = open(path, encoding="utf-8").read()
    full, errs = json.loads(raw), []
    for c in COMMON + (("forbidden", "field-coverage") if kind == "human" else ()):
        r = subprocess.run([sys.executable, os.path.join(SHARED, "functional", "validate.py"), c, "--kind", kind,
                            "--repo-name", a.repo_name], input=raw, capture_output=True, text=True)
        if r.returncode == 3:
            print(f"note: {c} skipped ({r.stdout.strip()[:120]})", file=sys.stderr)
        elif r.returncode:
            try:
                found = json.loads(r.stdout).get("errors") or [r.stdout[:200]]
            except ValueError:
                found = [(r.stdout + r.stderr)[:300]]
            errs += [f"{kind} {c}: {json.dumps(e, ensure_ascii=False)[:260]}" for e in found[:15]]
    # a citation must name a file that exists: catches invented paths, which the shared validator cannot see
    refs = {c["reference"] for n in nodes(full["payload"]) for c in n.get("citations") or []}
    for ref in sorted(refs):
        rel = ref.split("/", 1)[1].split("#")[0].split(":")[0]
        if not os.path.isfile(os.path.join(a.repo_root, rel)):
            errs.append(f"{kind} citation-exists: {ref} is not a file in the repo")
    for p in full["payload"]["personas"]:
        for o in p["outcomes"]:
            if not o.get("platform"):
                errs.append(f"{kind} platform: missing on outcome {o['outcome']}")
            names = [s["scenario"].strip().lower() for s in o["scenarios"]]
            errs += [f"{kind} duplicate scenario: {n}" for n in {x for x in names if names.count(x) > 1}]
    return full, errs


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("human")
    ap.add_argument("system", nargs="?", default="-")
    for f in ("project", "repo-name", "repo-root"):
        ap.add_argument("--" + f, required=True)
    ap.add_argument("--api-base")
    ap.add_argument("--check-only", action="store_true")
    a = ap.parse_args()
    personas, errs, outcomes = [], [], {}
    for path, kind in ((a.human, "human"), (a.system, "system")):
        if path == "-":
            continue
        full, e = check(path, kind, a)
        errs += e
        personas += full["payload"]["personas"]
        outcomes[kind] = {(o["outcome"], o.get("platform")) for p in full["payload"]["personas"] for o in p["outcomes"]}
    if len(outcomes) == 2 and not outcomes["human"] & outcomes["system"]:
        errs.append(f"join: the halves share no outcome (human {sorted(outcomes['human'])}, system {sorted(outcomes['system'])})")
    if not personas:
        sys.exit("nothing to write: both halves are '-'")
    count = {}
    for p in personas:
        sc = [s for o in p["outcomes"] for s in o["scenarios"]]
        count[p["persona"]] = {"scenarios": len(sc), "actions": sum(len(st["actions"]) for s in sc for st in s["steps"])}
    if errs:
        print(json.dumps({"status": "invalid", "errors": errs}, indent=1, ensure_ascii=False))
        sys.exit(2)
    if a.check_only:
        print(json.dumps({"status": "valid", "counts": count}))
        return
    with tempfile.TemporaryDirectory() as tmp:
        body = os.path.join(tmp, "payload.json")
        json.dump({"payload": {"personas": personas}}, open(body, "w", encoding="utf-8"), ensure_ascii=False)
        cmd = [sys.executable, os.path.join(SHARED, "sync", "sync_nodes.py"), "functional", body, "--project", a.project]
        r = subprocess.run(cmd + (["--api-base", a.api_base] if a.api_base else []), capture_output=True, text=True)
    try:  # counts and problems only: the ref map is long and nobody reads it
        res = json.loads(r.stdout.strip().splitlines()[-1])
        res = {k: res[k] for k in ("status", "http", "created", "reused", "replayed", "ops", "problems") if k in res}
    except (ValueError, IndexError):
        res = {"status": "error", "detail": (r.stdout.strip() or r.stderr.strip())[:400]}
    print(json.dumps({"counts": count, **res}, ensure_ascii=False))
    sys.exit(r.returncode)


if __name__ == "__main__":
    main()
