#!/usr/bin/env python3
"""Check that every Apex seam a person (or external caller) uses has a System half that receives it.

    sf_join_check.py <outDir> [--json report.json]

Reads every *.human.json / *.system.json payload under <outDir> (the files the
salesforce-flow-structuring-agent wrote; each is {"payload": {...}, "audit": {...}} or a bare payload).

  seam used     an action on a non-System persona with apis[] of type Apex (url Class/method), a Flow
                launch or a Prompt template
  seam served   a System action whose text is "Receive <Class/method>" or whose apis[] carries the same
                url with method Receive / Invocable / AuraEnabled / REST
Joins are per platform (the Outcome's platform). Prints unmatched seams and exits 1 when any remain.
"""
import argparse, glob, json, os, re, sys, collections

SYSTEM = {"system", "external system"}


def payload(path):
    d = json.load(open(path))
    return d.get("payload", d)


def walk(p):
    for P in p.get("personas", []):
        for o in P.get("outcomes", []):
            for sc in o.get("scenarios", []):
                for st in sc.get("steps", []):
                    for a in st.get("actions", []):
                        yield P.get("persona", ""), o.get("platform") or "default", o.get("outcome"), sc.get("scenario"), a


def norm(url):
    u = (url or "").strip()
    u = re.sub(r"^(Apex\s+)?(Invocable\s+|AuraEnabled\s+)?", "", u)
    return u.replace(".", "/") if re.fullmatch(r"[A-Za-z_]\w*\.\w+", u) else u


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("outdir")
    ap.add_argument("--json")
    a = ap.parse_args()
    used, served = collections.defaultdict(list), collections.defaultdict(set)
    files = sorted(glob.glob(os.path.join(a.outdir, "**", "*.json"), recursive=True))
    for f in files:
        if not (f.endswith(".human.json") or f.endswith(".system.json")):
            continue
        try:
            p = payload(f)
        except (ValueError, OSError):
            continue
        for persona, plat, outcome, scen, act in walk(p):
            sysp = persona.strip().lower() in SYSTEM
            text = act.get("action", "") or ""
            m = re.match(r"\s*Receive\s+(\S+)", text)
            if sysp and m:
                served[plat].add(norm(m.group(1)))
            for api in act.get("apis", []) or []:
                t, meth, url = (api.get("type") or ""), (api.get("method") or ""), norm(api.get("url"))
                if not url:
                    continue
                if sysp and meth.lower() in ("receive", "invocable", "auraenabled", "rest") and text.lower().startswith("receive"):
                    served[plat].add(url)
                if not sysp and t.lower() in ("apex",) and "/" in url and not url.startswith("/"):
                    used[plat].append({"seam": url, "persona": persona, "outcome": outcome, "scenario": scen,
                                       "file": os.path.relpath(f, a.outdir)})
    report = {"files": len(files), "platforms": {}}
    missing_total = 0
    for plat in sorted(set(used) | set(served)):
        seams = sorted({u["seam"] for u in used[plat]})
        missing = [s for s in seams if s not in served[plat]]
        missing_total += len(missing)
        report["platforms"][plat] = {"seamsUsed": len(seams), "served": len(seams) - len(missing),
                                     "missing": [{"seam": s, "usedBy": sorted({u["file"] for u in used[plat] if u["seam"] == s})}
                                                 for s in missing],
                                     "systemOnly": sorted(served[plat] - set(seams))}
        print(f"{plat}: {len(seams) - len(missing)}/{len(seams)} seams joined"
              + (f"; missing: {', '.join(missing)}" if missing else ""))
    if a.json:
        json.dump(report, open(a.json, "w"), indent=1)
    sys.exit(1 if missing_total else 0)


if __name__ == "__main__":
    main()
