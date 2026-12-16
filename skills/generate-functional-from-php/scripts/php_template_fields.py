#!/usr/bin/env python3
"""Inputs of hand-written PHP screens (.tpl / .html / .php), as audit.declaredFields candidates on stdout.

  php_template_fields.py <repo root> --module M [--lang en_us] <template> [<template> ...]

For every <input>, <select> and <textarea>: name, widget, line and the closest label before it (Smarty {$MOD.LBL_X},
XTemplate {MOD.LBL_X}, {sugar_translate label='LBL_X'}, or $mod_strings['LBL_X']) resolved to its text. The label is
the nearest one, not a proven match: check it. Hidden inputs are listed apart; inputs built by PHP or JS are not seen.
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from php_module_facts import load  # noqa: E402

TAG = re.compile(r"<(input|select|textarea)\b((?:[^>\"']|\"[^\"]*\"|'[^']*')*)>", re.I | re.S)
ATTR = re.compile(r"(\w+)\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", re.S)
HELP = re.compile(r"\{sugar_help\b[^}]*(?:\{[^}]*\}[^}]*)*\}|\b(?:title|onmouseover|alt)\s*=\s*\"[^\"]*\"", re.I)
LABEL = re.compile(r"(?:MOD|APP|CONFIG|mod_strings|app_strings|label)\W{1,4}((?:LBL|ERR|LNK|NTC)_\w+)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root")
    ap.add_argument("templates", nargs="+")
    ap.add_argument("--module", required=True)
    ap.add_argument("--lang", default="en_us")
    a = ap.parse_args()
    strings = dict(load(os.path.join(a.root, f"include/language/{a.lang}.lang.php")).get("$app_strings", {}))
    strings.update(load(os.path.join(a.root, f"modules/{a.module}/language/{a.lang}.lang.php")).get("$mod_strings", {}))
    fields, hidden, seen = [], [], set()
    for rel in a.templates:
        src = open(os.path.join(a.root, rel), encoding="utf-8", errors="replace").read()
        plain = HELP.sub(lambda m: " " * len(m.group(0)), src)  # same length, so offsets still match
        labels = [(m.start(), m.group(1)) for m in LABEL.finditer(plain) if not re.search(r"_(DESC|HELP|NOTE|INFO|TOOLTIP|EXAMPLE)\w*$", m.group(1))]
        for m in TAG.finditer(src):
            at = {k.lower(): v.strip("\"'") for k, v in ATTR.findall(m.group(2))}
            name, kind = at.get("name") or at.get("id"), (at.get("type") or m.group(1)).lower()
            if not name or kind in ("submit", "button", "reset", "image") or (rel, name, kind) in seen:
                continue
            seen.add((rel, name, kind))
            if kind == "hidden":
                hidden.append(name)
                continue
            key = next((k for p, k in reversed(labels) if p < m.start()), None)
            text = strings.get(key)
            fields.append({"source": f"{rel}:{src.count(chr(10), 0, m.start()) + 1}", "code": name,
                           "label": re.sub(r"<[^>]+>", "", text).strip().rstrip(":") if isinstance(text, str) else name,
                           "labelKey": key, "editable": "disabled" not in at and "readonly" not in at, "widget": kind})
    json.dump({"declaredFields": fields, "hidden": sorted(set(hidden))}, sys.stdout, indent=1, ensure_ascii=False)
    print()


if __name__ == "__main__":
    main()
