#!/usr/bin/env python3
"""Inventory, readiness check and resumable plan for onboarding documents into Breeze.

Stdlib only. The plan lives in <workspace>/.breeze/documents/plan.json; every command reads and rewrites it, so a
stopped run continues from where it was.

  check <folder|file>...   type each document, give readiness hints (advice only: nothing blocks), suggest graphs,
                           exclusions, splits and an order; add it to the plan (existing entries keep their
                           upload / run state unless the file changed)
  show [--all] [--hints]   the plan as a table (included documents in order), then hints grouped by kind
  set <key> field=value... record a step's result (documentId, runId, status, include, graphs, order, note, ...)
  next <stage>             keys of included documents still waiting for a stage: upload | index | run | audit
  split <key>              split a large Markdown document at its level-2 headings into <name>--NN.md files
                           (the original is excluded, the parts are checked and added in its place)

Values given to `set` are JSON when they parse (numbers, true/false, lists), else plain text.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

PLAN_DIR = Path(".breeze/documents")
PLAN = PLAN_DIR / "plan.json"
TEXT_EXT = {".md", ".markdown", ".txt", ".text", ".rst", ".adoc", ".csv", ".json", ".html", ".htm"}
UPLOAD_EXT = TEXT_EXT | {".pdf", ".docx", ".pptx", ".xlsx", ".png", ".jpg", ".jpeg"}
SPLIT_CHARS = 20_000          # above this, many values get lost: split by section
SMALL_CHARS = 300             # below this, there is little to build from

# Document kinds, from the file name first, then the headings. Summary kinds repeat other documents.
KINDS = [
    ("readme", re.compile(r"(^|[^a-z])readme([^a-z]|$)", re.I)),
    ("epic", re.compile(r"(^|[^a-z])epic([^a-z]|$)|^e\d{1,3}[-_ ]", re.I)),
    ("appendix", re.compile(r"appendix|annex", re.I)),
    ("index", re.compile(r"(^|[^a-z])(index|toc|table-of-contents|summary|overview)([^a-z]|$)", re.I)),
    ("glossary", re.compile(r"glossary|terminology|definitions", re.I)),
    ("contract", re.compile(r"contract|shared|conventions|standards|principles|00[-_]", re.I)),
    ("data-model", re.compile(r"data[-_ ]?model|schema|erd|entities|ddl", re.I)),
    ("story", re.compile(r"story|ticket|[A-Z][A-Z0-9]+-\d+", re.I)),
]
SUMMARY_KINDS = {"readme", "epic", "appendix", "index"}
FOUNDATION_KINDS = {"glossary", "contract", "data-model"}

# A heading, a bold label ("**Acceptance criteria** — ...") or a line that starts with the label.
AC_HEADING = re.compile(r"^(#{1,6}\s*.*|\s*\**\s*)(acceptance criteria|\bACs?\b|definition of done|business rules)", re.I | re.M)
NUMBERED = re.compile(r"^\s*(\d+[.)]|AC[- ]?\d+\b|-\s*\[[ x]\])", re.I | re.M)
GWT = re.compile(r"^\s*[-*]?\s*(given|when|then)\b", re.I | re.M)
VALUE = re.compile(r"(?<![\w.])(\d[\d,]*(\.\d+)?\s*(%|percent|days?|hours?|minutes?|mins?|seconds?|secs?|ms|years?|"
                   r"months?|weeks?|times|attempts|characters|chars|digits|MB|GB|KB|INR|USD|EUR|₹|\$|lakh|crore)|"
                   r"[₹$€£]\s?\d[\d,]*)", re.I)
# Open items, and lower-case <slots> in names (dlq:<consumer>): the graph gets a node literally named after the pattern.
# Upper-case or CamelCase <LOB>, <CanonicalQuote> are format codes and type names, not flagged.
PLACEHOLDER = re.compile(r"\bTBD\b|\bTBC\b|\bTODO\b|\bXXX\b|\?\?\?|\{\{[^}]*\}\}|<[a-z][a-z_-]{1,30}>|"
                         r"\[(?:insert|placeholder)[^\]]*\]")
WILDCARD_NAME = re.compile(r"`[a-z][a-z0-9_]*\*`|\b[a-z][a-z0-9]*_\*")
TABLE_NAMED = re.compile(r"(?:\btable\s+`([a-z][a-z0-9_]{2,})`|`([a-z][a-z0-9_]{2,})`\s+table\b)", re.I)
MD_TABLE_HEADER = re.compile(r"^\|.*\|\s*\n\|[\s:|-]+\|\s*$", re.M)
# A Markdown table header naming both the column and its type (a "| Jira field | Value |" table is not a schema).
COLUMN_HEADER = re.compile(r"^\|(?=.*\b(column|field|attribute|name)\b)(?=.*\b(type|data ?type)\b).*\|\s*$", re.I | re.M)
# A table written inline with its columns: `policy_nominee(id, name, relationship, ...)`.
INLINE_TABLE = re.compile(r"`([a-z][a-z0-9_]{2,})\(\s*[a-z_][a-z0-9_]*[^,`]*,\s*[a-z_][a-z0-9_]*[^,`]*,", re.I)
COLUMN_LIST = re.compile(r"\bcolumns?\b\s*[:(]|\(\s*[a-z_]+\s+(uuid|text|varchar|int|bigint|numeric|timestamp|"
                         r"boolean|date|jsonb?)\b", re.I)
ARCH_TERMS = re.compile(r"\b(service|microservice|queue|topic|kafka|sqs|sns|event bus|redis|cache|s3|bucket|"
                        r"postgres|mysql|mongodb|dynamodb|elasticsearch|opensearch|api gateway|lambda|kubernetes|"
                        r"k8s|helm|terraform|cdn|load balancer|webhook|cron|scheduler|worker|dead.letter|dlq|"
                        r"integration|third.party|vendor api|ledger|audit log|observability|metrics|tracing)\b", re.I)
DESIGN_TERMS = re.compile(r"\b(screen|page|form|button|modal|dialog|tab|dropdown|field|wizard|stepper|banner|"
                          r"toast|navigation|menu|dashboard|card|table view|empty state|wireframe|figma|mockup)\b", re.I)
USER_TERMS = re.compile(r"\b(as an?|user|customer|agent|admin|operator|persona|role|can|should|must)\b", re.I)


def load() -> dict:
    if PLAN.exists():
        return json.loads(PLAN.read_text(encoding="utf-8"))
    return {"version": 1, "docs": {}}


def save(plan: dict) -> None:
    PLAN_DIR.mkdir(parents=True, exist_ok=True)
    tmp = PLAN.with_suffix(".tmp")
    tmp.write_text(json.dumps(plan, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, PLAN)


def natural_key(text: str) -> list:
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", text)]


def kind_of(name: str, text: str) -> str:
    for kind, pattern in KINDS:
        if pattern.search(name):
            return kind
    first = "\n".join(text.splitlines()[:5])
    for kind, pattern in KINDS:
        if kind not in ("story",) and pattern.search(first):
            return kind
    return "spec"


def front_matter(text: str) -> dict:
    """source_url / source_type / source_version written by the fetch step at the top of a file."""
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        return {}
    out = {}
    for line in m.group(1).splitlines():
        k, _, v = line.partition(":")
        if k.strip() in ("source_url", "source_type", "source_version", "title"):
            out[k.strip()] = v.strip().strip('"')
    return out


def shingles(text: str) -> set:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {" ".join(words[i:i + 5]) for i in range(0, max(0, len(words) - 4), 3)}


def check_text(name: str, text: str) -> dict:
    """Readiness of one text document: its kind, hints to improve it (advice, never a blocker), and the graphs."""
    kind = kind_of(name, text)
    chars = len(text)
    hints: list[str] = []
    ac_section = bool(AC_HEADING.search(text))
    numbered = len(NUMBERED.findall(text))
    gwt = len(GWT.findall(text))
    values = len(VALUE.findall(text))
    placeholders = sorted({m.group(0) for m in PLACEHOLDER.finditer(text)})[:5]
    wildcards = sorted({m.group(0) for m in WILDCARD_NAME.finditer(text)})[:5]
    inline = sorted(set(INLINE_TABLE.findall(text)))
    tables = sorted({a or b for a, b in TABLE_NAMED.findall(text)} | set(inline))
    md_tables = len(MD_TABLE_HEADER.findall(text))
    has_columns = bool(inline or COLUMN_HEADER.search(text) or COLUMN_LIST.search(text))
    arch = len(set(m.group(0).lower() for m in ARCH_TERMS.finditer(text)))
    design = len(set(m.group(0).lower() for m in DESIGN_TERMS.finditer(text)))
    user = len(USER_TERMS.findall(text))

    if kind in SUMMARY_KINDS:
        hints.append(f"{kind}: usually repeats other documents, so excluded by default (include it with set <key> include=true)")
    if chars > SPLIT_CHARS:
        hints.append(f"large ({chars // 1000}k chars): some values may get lost; splitting by section usually helps")
    if chars < SMALL_CHARS:
        hints.append("very short: there may be little to build from")
    if kind in ("story", "spec") and not (ac_section or gwt) and numbered < 3:
        hints.append("no acceptance criteria found: numbered criteria (one rule per line) give more precise scenarios")
    if kind in ("story", "spec", "contract") and values == 0 and chars > 1500:
        hints.append("few explicit values: limits, amounts and times written as numbers (3 attempts, 15 minutes) are kept exactly")
    if placeholders:
        hints.append("open items or name patterns: " + ", ".join(placeholders)
                     + " (if these name real things, list the concrete ones; a pattern may become a node named after it)")
    if wildcards:
        hints.append("wildcard names: " + ", ".join(wildcards) + " (naming each real table, topic or job avoids a node called after the pattern)")
    if tables and not has_columns:
        hints.append("tables without columns: " + ", ".join(tables[:6]) + " (listing columns fills the schema; otherwise the table is created empty)")

    graphs = []
    # Functional for every story, spec and contract; a pure data model only when it also states behaviour.
    if kind not in SUMMARY_KINDS and (kind != "data-model" or ac_section or gwt or user >= 10):
        graphs.append("functional")
        # Design goes with functional, always. The run designs only what a person uses (System / External System
        # scenarios get none), so it is safe for a document without screens; a document run without design can't get
        # it later, because a second run adds no design to scenarios that already exist.
        graphs.append("design")
    if tables or (md_tables and COLUMN_HEADER.search(text)) or arch >= 3 or kind == "data-model":
        graphs.append("architecture")
    if not graphs and kind not in SUMMARY_KINDS:
        graphs += ["functional", "design"]
    return {
        "kind": kind,
        "chars": chars,
        "hints": hints,
        "graphs": graphs,
        "include": kind not in SUMMARY_KINDS and chars >= SMALL_CHARS,
        "signals": {"criteria": numbered + gwt, "values": values, "tables": tables[:20], "arch_terms": arch,
                    "design_terms": design},
    }


def files_in(paths: list[str]) -> list[Path]:
    out: list[Path] = []
    for p in paths:
        path = Path(p)
        if path.is_dir():
            out += sorted((f for f in path.rglob("*") if f.is_file() and f.suffix.lower() in UPLOAD_EXT
                           and ".breeze" not in f.parts[:-1] or (f.is_file() and f.parent == PLAN_DIR / "source")),
                          key=lambda f: natural_key(str(f)))
        elif path.is_file():
            out.append(path)
        else:
            sys.exit(f"not found: {p}")
    return [f for f in dict.fromkeys(out) if f.suffix.lower() in UPLOAD_EXT]


def cmd_check(args) -> None:
    plan = load()
    docs = plan["docs"]
    texts: dict[str, str] = {}
    for f in files_in(args.paths):
        key = str(f)
        raw = f.read_bytes()
        digest = hashlib.sha1(raw).hexdigest()[:12]
        old = docs.get(key, {})
        entry = {"path": key, "fileName": f.name, "sha": digest}
        if f.suffix.lower() in TEXT_EXT:
            text = raw.decode("utf-8", errors="replace")
            texts[key] = text
            entry.update(check_text(f.name, text))
            entry["source"] = front_matter(text)
        else:
            entry.update({"kind": "binary", "chars": None, "hints": ["not text: uploaded as is, not checked"],
                          "graphs": ["functional", "design"], "include": True, "signals": {}})
        if old and old.get("sha") == digest:
            # Unchanged: keep the user's decisions and the upload / run state.
            for k in ("include", "graphs", "order", "documentId", "indexing", "runId", "runStatus", "note",
                      "audit", "excludedBy"):
                if k in old:
                    entry[k] = old[k]
        elif old.get("documentId"):
            entry["changedSince"] = old.get("documentId")   # re-upload and re-run this one
            entry["previousDocumentId"] = old["documentId"]
        docs[key] = entry

    # Near-duplicates: a document mostly contained in another one.
    keys = [k for k in texts if docs[k].get("include")]
    sh = {k: shingles(texts[k]) for k in keys}
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            if not sh[a] or not sh[b]:
                continue
            overlap = len(sh[a] & sh[b]) / min(len(sh[a]), len(sh[b]))
            if overlap > 0.6:
                small = a if len(sh[a]) <= len(sh[b]) else b
                other = b if small == a else a
                msg = f"mostly repeats {docs[other]['fileName']} ({overlap:.0%}): building both may duplicate nodes"
                if msg not in docs[small]["hints"]:
                    docs[small]["hints"].append(msg)

    # Order: foundation documents first, then the rest by name (ticket numbers in natural order).
    ranked = sorted(docs.values(), key=lambda d: (d.get("kind") not in FOUNDATION_KINDS, natural_key(d["fileName"])))
    for n, d in enumerate(ranked, 1):
        d.setdefault("order", n)
    save(plan)
    show(plan, all_docs=False)


def show(plan: dict, all_docs: bool, show_all_hints: bool = False) -> None:
    docs = sorted(plan["docs"].items(), key=lambda kv: (not kv[1].get("include"), kv[1].get("order", 0)))
    inc = [d for _, d in docs if d.get("include")]
    print(f"{len(inc)} included / {len(docs) - len(inc)} excluded; plan: {PLAN}")
    print(f"{'#':>3}  {'key':40}  {'kind':10} {'size':>6}  {'graphs':28} {'doc':>7} {'run':12} hints")
    for key, d in docs:
        if not d.get("include") and not all_docs:
            continue
        size = f"{(d.get('chars') or 0) // 1000}k" if d.get("chars") else "-"
        print(f"{d.get('order', ''):>3}  {key[-40:]:40}  {d.get('kind', ''):10} {size:>6}  "
              f"{'+'.join(d.get('graphs', [])):28} {str(d.get('documentId') or '-'):>7} "
              f"{(d.get('runStatus') or '-')[:12]:12} {len(d.get('hints', []))}")
    if not all_docs:
        excluded = [d["fileName"] for _, d in docs if not d.get("include")]
        if excluded:
            print("excluded:", ", ".join(excluded[:30]) + (" ..." if len(excluded) > 30 else ""))
    # Not run yet, functional without design: set by hand, or planned by a version that guessed design from UI words.
    no_design = [d["fileName"] for d in inc if "functional" in d.get("graphs", []) and "design" not in d["graphs"]
                 and not d.get("runId") and not d.get("runStatus")]
    if no_design:
        print(f"\nWARNING: {len(no_design)} document(s) will run without design, and design can't be added by a later run: "
              + ", ".join(no_design[:10]) + (" ..." if len(no_design) > 10 else "")
              + "\n  Keep it only for documents no person uses; else: set <key> 'graphs=[\"functional\",\"design\"]'"
              + " (keep \"architecture\" where it is listed)")
    hints = [(k, i) for k, d in docs if d.get("include") for i in d.get("hints", [])]
    if hints:
        # Grouped by kind with a few examples: a list per document buries the few that matter.
        groups: dict[str, list[tuple[str, str]]] = {}
        for k, i in hints:
            groups.setdefault(re.split(r"[:(]", i, 1)[0].strip(), []).append((k, i))
        print("\nhints (advice only, nothing blocks: fix what is worth fixing, or go ahead):")
        # The kinds that cost the most in the reference run first, then by how many documents have them.
        first = ["tables without columns", "large", "wildcard names", "open items or name patterns", "mostly repeats"]
        rank = lambda kind: next((n for n, f in enumerate(first) if kind.startswith(f)), len(first))
        for kind, items in sorted(groups.items(), key=lambda g: (rank(g[0]), -len(g[1]))):
            print(f"  {kind}: {len(items)} document(s)")
            for k, i in items[:3]:
                detail = i.split(":", 1)[1].strip() if ":" in i else ""
                print(f"    - {Path(k).name}" + (f": {detail[:110]}" if detail else ""))
            if len(items) > 3:
                print(f"    ... {len(items) - 3} more (show --hints lists every one)")
    if show_all_hints:
        for k, i in hints:
            print(f"  {Path(k).name}: {i}")


def cmd_set(args) -> None:
    plan = load()
    d = plan["docs"].get(args.key) or next((v for k, v in plan["docs"].items() if Path(k).name == args.key), None)
    if d is None:
        sys.exit(f"no document {args.key} in the plan")
    for pair in args.pairs:
        field, _, value = pair.partition("=")
        try:
            d[field] = json.loads(value)
        except json.JSONDecodeError:
            d[field] = value
    save(plan)


STAGES = {
    "upload": lambda d: not d.get("documentId") or d.get("changedSince"),
    "index": lambda d: d.get("documentId") and d.get("indexing") != "done",
    "run": lambda d: d.get("indexing") == "done" and d.get("runStatus") not in ("applied", "review", "queued", "running"),
    "audit": lambda d: d.get("runStatus") == "applied" and not d.get("audit"),
}


def cmd_next(args) -> None:
    plan = load()
    todo = sorted((d for d in plan["docs"].values() if d.get("include") and STAGES[args.stage](d)),
                  key=lambda d: d.get("order", 0))
    for d in todo:
        print(json.dumps({"key": d["path"], "fileName": d["fileName"], "documentId": d.get("documentId"),
                          "graphs": d.get("graphs"), "runId": d.get("runId"), "source": d.get("source") or {}},
                         ensure_ascii=False))


def cmd_split(args) -> None:
    plan = load()
    d = plan["docs"].get(args.key)
    if not d:
        sys.exit(f"no document {args.key} in the plan")
    path = Path(d["path"])
    text = path.read_text(encoding="utf-8")
    fm = re.match(r"^---\n.*?\n---\n", text, re.S)
    head = fm.group(0) if fm else ""
    body = text[len(head):]
    parts = re.split(r"(?m)^(?=## )", body)
    if len(parts) < 2:
        sys.exit("no level-2 headings to split at")
    intro, sections = (parts[0], parts[1:]) if not parts[0].startswith("## ") else ("", parts)
    out_dir = PLAN_DIR / "split"
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for n, section in enumerate(sections, 1):
        title = section.splitlines()[0].lstrip("# ").strip()
        out = out_dir / f"{path.stem}--{n:02d}.md"
        # Each part keeps the document's title and intro, so it reads on its own.
        out.write_text(head + intro.strip() + f"\n\n(Part {n} of {len(sections)}: {title})\n\n" + section,
                       encoding="utf-8")
        written.append(str(out))
    d["include"] = False
    d["excludedBy"] = "split"
    save(plan)
    cmd_check(argparse.Namespace(paths=written))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check"); c.add_argument("paths", nargs="+"); c.set_defaults(fn=cmd_check)
    s = sub.add_parser("show"); s.add_argument("--all", action="store_true")
    s.add_argument("--hints", action="store_true", help="list every hint, one per line")
    s.set_defaults(fn=lambda a: show(load(), a.all, a.hints))
    st = sub.add_parser("set"); st.add_argument("key"); st.add_argument("pairs", nargs="+"); st.set_defaults(fn=cmd_set)
    nx = sub.add_parser("next"); nx.add_argument("stage", choices=sorted(STAGES)); nx.set_defaults(fn=cmd_next)
    sp = sub.add_parser("split"); sp.add_argument("key"); sp.set_defaults(fn=cmd_split)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
