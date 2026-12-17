#!/usr/bin/env python3
"""Deterministic facts for one SugarCRM / SuiteCRM-family module, read statically (PHP is never executed).

  php_module_facts.py <repo root> <Module> [--lang en_us]   facts for one module, as JSON on stdout
  php_module_facts.py <repo root> --list                    one line per module: screens, actions, sub-panels

Resolves what the framework assembles at runtime: view fields (label, type, required, options) from
metadata/*defs.php + vardefs.php + the SugarObjects templates named in VardefManager::createVardef, related lists,
controller / file / view actions, dashlets and logic hooks. custom/ overrides win, as in the framework.
Expressions that are not literals are kept as {"_expr": "<source>"} and listed under "unresolved", never guessed.
"""
import argparse
import copy
import json
import os
import re
import sys
from glob import glob

TOKEN = re.compile(r"""
    (?P<skip>\s+|//[^\n]*|\#(?!\[)[^\n]*|/\*.*?\*/|<\?php|<\?=|\?>)
  | (?P<heredoc><<<[ \t]*(['"]?)(?P<tag>\w+)\3\r?\n.*?\n[ \t]*(?P=tag)\b)
  | (?P<str>'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*")
  | (?P<num>\d+(?:\.\d+)?)
  | (?P<var>\$\w+)
  | (?P<id>\\?[A-Za-z_][\w\\]*)
  | (?P<op>=>|->|::|===|!==|==|!=|<=|>=|&&|\|\||\?\?|\.=|[-+*/%.=<>!?:;,()\[\]{}&|@^~])
""", re.S | re.X)
CASE = {"strtolower": str.lower, "strtoupper": str.upper, "ucfirst": lambda s: s[:1].upper() + s[1:],
        "lcfirst": lambda s: s[:1].lower() + s[1:]}
OPEN, CLOSE = {"(": ")", "[": "]", "{": "}"}, {")", "]", "}"}


def tokenize(src):
    out, i = [], max(src.find("<?php"), 0)
    while i < len(src):
        m = TOKEN.match(src, i)
        if not m:
            i += 1
            continue
        i = m.end()
        kind = m.lastgroup if m.lastgroup != "tag" else "heredoc"
        if m.group("skip") is None:
            kind = next(k for k in ("heredoc", "str", "num", "var", "id", "op") if m.group(k) is not None)
            out.append((kind, m.group(kind)))
    return out


def unquote(s):
    q, body = s[0], s[1:-1]
    if q == "'":
        return re.sub(r"\\(['\\])", r"\1", body)
    return re.sub(r'\\(["\\$])', r"\1", body).replace("\\n", "\n").replace("\\t", "\t")


class Parser:
    """Evaluates array literals; anything else becomes {"_expr": ...}."""

    def __init__(self, toks, env):
        self.t, self.i, self.env = toks, 0, env

    def peek(self, k=0):
        return self.t[self.i + k] if self.i + k < len(self.t) else (None, None)

    def skip_expr(self, start):
        """Consume to the end of the expression (a , ) ] ; or => at depth 0)."""
        depth = 0
        while self.i < len(self.t):
            k, v = self.t[self.i]
            if k == "op":
                if depth == 0 and (v in (",", ";", "=>") or v in CLOSE):
                    break
                depth += (v in OPEN) - (v in CLOSE)
            self.i += 1
        return {"_expr": " ".join(v for _, v in self.t[start:self.i])[:200]}

    def ended(self):
        k, v = self.peek()
        return k is None or (k == "op" and v in (",", ")", "]", ";", "=>"))

    def primary(self):
        k, v = self.peek()
        if k == "str":
            self.i += 1
            if v[0] == '"' and re.search(r"(?<!\\)\$\w|\{\$", v):
                name = re.fullmatch(r'"\{?(\$\w+)\}?"', v)
                return (True, self.env[name.group(1)]) if name and name.group(1) in self.env else (False, None)
            return True, unquote(v)
        if k == "num":
            self.i += 1
            return True, float(v) if "." in v else int(v)
        if k == "op" and v == "-" and self.peek(1)[0] == "num":
            self.i += 1
            ok, n = self.primary()
            return ok, -n
        if k == "id" and v.lower() in ("true", "false", "null"):
            self.i += 1
            return True, {"true": True, "false": False, "null": None}[v.lower()]
        if (k == "id" and v.lower() == "array" and self.peek(1)[1] == "(") or (k == "op" and v == "["):
            self.i += 2 if k == "id" else 1
            return True, self.array(")" if k == "id" else "]")
        if k == "id" and v.lower() in CASE and self.peek(1)[1] == "(":
            self.i += 2
            val = self.expr()
            if isinstance(val, str) and self.peek()[1] == ")":
                self.i += 1
                return True, CASE[v.lower()](val)
            return False, None
        if k == "var" and v in self.env and self.peek(1)[1] != "->":
            self.i += 1
            val = self.env[v]
            while self.peek()[1] == "[":
                self.i += 1
                key = self.expr()
                self.i += 1
                if isinstance(key, dict) or not isinstance(val, dict) or key not in val:
                    return False, None
                val = val[key]
            return True, copy.deepcopy(val)
        return False, None

    def expr(self):
        start = self.i
        ok, val = self.primary()
        while ok and self.peek()[1] == "." and isinstance(val, (str, int, float)):
            self.i += 1
            ok, right = self.primary()
            if ok and isinstance(right, (str, int, float)):
                val = f"{val}{right}"
            else:
                ok = False
        if ok and self.ended():
            return val
        return self.skip_expr(start)

    def array(self, close):
        out, n = {}, 0
        while self.i < len(self.t) and self.peek()[1] != close:
            if self.peek()[1] == ",":
                self.i += 1
                continue
            before = self.i
            v = self.expr()
            if self.peek()[1] == "=>":
                self.i += 1
                key, v = v, self.expr()
                key = json.dumps(key) if isinstance(key, dict) else key
                if isinstance(key, int) and not isinstance(key, bool):
                    n = max(n, key + 1)
            else:
                key, n = n, n + 1
            out[key] = v
            if self.i == before:
                self.i += 1
        self.i += 1
        return out


def merge(a, b):
    for k, v in b.items():
        a[k] = merge(a[k], v) if isinstance(v, dict) and isinstance(a.get(k), dict) else v
    return a


def load(path, env=None):
    """Top-level `$var[..][..] = <literal>;` assignments of a file → {var: value}. Function bodies are skipped."""
    env = dict(env or {})
    try:
        src = open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return env
    p = Parser(tokenize(src), env)
    while p.i < len(p.t):
        k, v = p.peek()
        if k == "id" and v.lower() in ("function", "class", "trait", "interface"):
            while p.i < len(p.t) and p.peek()[1] not in ("{", ";"):
                p.i += 1
            depth = 0
            while p.i < len(p.t):
                depth += (p.peek()[1] == "{") - (p.peek()[1] == "}")
                p.i += 1
                if depth <= 0:
                    break
            continue
        if k != "var":
            p.i += 1
            continue
        name, keys, good = v, [], True
        p.i += 1
        while p.peek()[1] == "[":
            p.i += 1
            if p.peek()[1] == "]":
                keys.append(None)
            else:
                key = p.expr()
                good = good and not isinstance(key, dict)
                keys.append(key)
            p.i += 1
        if p.peek()[1] != "=":
            continue
        p.i += 1
        val = p.expr()
        if not good:
            continue
        if not keys:
            env[name] = val
            continue
        if not isinstance(env.get(name), dict):
            env[name] = {}
        node = env[name]
        for key in keys[:-1]:
            key = len(node) if key is None else key
            if not isinstance(node.get(key), dict):
                node[key] = {}
            node = node[key]
        node[len(node) if keys[-1] is None else keys[-1]] = val
    return env


class Module:
    def __init__(self, root, name, lang):
        self.root, self.name, self.lang = root, name, lang
        self.unresolved, self.files = [], []
        self.strings = {}
        base = self.read("include/language/%s.lang.php" % lang)
        self.app = base.get("$app_strings", {})
        self.lists = base.get("$app_list_strings", {})

    def read(self, rel, env=None):
        path = os.path.join(self.root, rel)
        if not os.path.isfile(path):
            return dict(env or {})
        if not rel.startswith("include/language/"):
            self.files.append(rel)
        return load(path, env)

    def first(self, rel):
        """custom/ override wins over the shipped file."""
        for r in ("custom/" + rel, rel):
            if os.path.isfile(os.path.join(self.root, r)):
                return r
        return None

    def glob(self, pat):
        return sorted(os.path.relpath(p, self.root).replace(os.sep, "/") for p in glob(os.path.join(self.root, pat)))

    def label(self, key):
        if not isinstance(key, str):
            return None
        s = self.strings.get(key, self.app.get(key))
        return re.sub(r"<[^>]+>", "", s).strip().rstrip(":") if isinstance(s, str) else None

    def vardefs(self):
        rel = f"modules/{self.name}/vardefs.php"
        path = os.path.join(self.root, rel)
        if not os.path.isfile(path):
            return None, {}, [], None
        src = open(path, encoding="utf-8", errors="replace").read()
        call = re.search(r"VardefManager::createVardef\s*\(", src)
        bean, templates = None, []
        if call:
            p = Parser(tokenize("<?php " + src[call.end() - 1:]), {})
            p.i = 1
            args = list(p.array(")").values())
            bean = args[1] if len(args) > 1 and isinstance(args[1], str) else None
            if len(args) > 2 and isinstance(args[2], dict):
                templates = [x for x in args[2].values() if isinstance(x, str)]
        env = {}
        for inc in re.findall(r"(?:include|require)(?:_once)?\s*\(?\s*['\"](modules/\w+/vardefs\.php)", src):  # e.g. Employees = Users
            env = self.read(inc, env)
        d = self.read(rel, env).get("$dictionary", {})
        bean = bean or next((k for k in d if k not in env.get("$dictionary", {})), None) or next((k for k in d), None)
        own = d.get(bean, {}) if isinstance(d.get(bean), dict) else {}
        fields, seen = {}, []

        def template(t):
            t = "basic" if t == "default" else t
            if t in seen:
                return
            seen.append(t)
            for kind in ("templates", "implements"):
                rel_t = f"include/SugarObjects/{kind}/{t}/vardefs.php"
                if os.path.isfile(os.path.join(self.root, rel_t)):
                    env = self.read(rel_t, {"$module": self.name, "$object_name": bean,
                                            "$_object_name": (bean or "").lower(), "$table_name": own.get("table")})
                    for k, v in (env.get("$vardefs", {}).get("fields") or {}).items():
                        if isinstance(v, dict):
                            fields.setdefault(k, {**v, "_from": t})
                    return
            self.unresolved.append(f"vardef template '{t}' not found")

        for t in templates:
            template(t)
        for k, v in (own.get("fields") or {}).items():
            if isinstance(v, dict):
                fields[v.get("name", k) if isinstance(v.get("name"), str) else k] = {**fields.get(k, {}), **v, "_from": "module"}
        for rel_e in self.glob(f"custom/Extension/modules/{self.name}/Ext/Vardefs/*.php"):
            for k, v in (self.read(rel_e).get("$dictionary", {}).get(bean, {}).get("fields") or {}).items():
                if isinstance(v, dict):
                    fields[k] = {**fields.get(k, {}), **v, "_from": "extension"}
        return bean, fields, seen, own.get("table")

    def field(self, entry, fields):
        params = entry if isinstance(entry, dict) else {}
        name = params.get("name") if params else entry
        if not isinstance(name, str) or not name:
            return None
        vd = fields.get(name) or fields.get(name.lower()) or {}
        dp = params.get("displayParams") if isinstance(params.get("displayParams"), dict) else {}
        out = {"name": name, "label": self.label(params.get("label")) or self.label(vd.get("vname")),
               "type": vd.get("type") if isinstance(vd.get("type"), str) else None,
               "required": dp.get("required", vd.get("required")) is True}
        opts = vd.get("options")
        # date and number fields carry options too, but those are the search operators ("Last 7 Days"), not values
        if isinstance(opts, str) and ("enum" in str(vd.get("type")) or vd.get("type") in ("parent_type", "radio", "parent")):
            vals = self.lists.get(opts)
            out["options"] = opts
            if isinstance(vals, dict):
                out["optionValues"] = [str(x) for x in vals.values() if x not in ("", None)][:25]
        if isinstance(vd.get("module"), str) and vd.get("type") == "relate":
            out["relatesTo"] = vd["module"]
        if params.get("type") == "readonly" or vd.get("calculated") is True or vd.get("readonly") is True:
            out["readOnly"] = True
        code = params.get("customCode")
        if code:
            out["customCode"] = re.sub(r"\s+", " ", str(code.get("_expr") if isinstance(code, dict) else code))[:300]
            if isinstance(code, str) and not re.search(r"<(input|select|textarea)|html_options|sugar_field|\{\$fields\.\w+\.(?!value)", code, re.I):
                out["readOnly"] = True
        if vd.get("type") == "function" or isinstance(vd.get("function"), (str, dict)) and "enum" not in str(vd.get("type")):
            out["builtBy"] = json.dumps(vd.get("function"))[:200]  # a PHP function renders it: read that function
        if not vd:
            out["noVardef"] = True
        return {k: v for k, v in out.items() if v not in (None, False)}

    def form(self, fname, view, fields):
        rel = self.first(f"modules/{self.name}/metadata/{fname}.php")
        if not rel:
            return None
        env = self.read(rel, {"$module_name": self.name, "$object_name": self.name, "$_module_name": self.name.lower()})
        d = env.get("$viewdefs", {})
        d = (d.get(self.name) or next((v for v in d.values() if isinstance(v, dict)), {})).get(view, {})
        panels = d.get("panels")
        if not isinstance(panels, dict):
            self.unresolved.append(f"{rel}: no literal panels for {view}")
            return {"source": rel, "panels": []}
        out = []
        for pname, rows in panels.items():
            if not isinstance(rows, dict):
                continue
            got = []
            for row in rows.values():
                cells = [row] if isinstance(row, str) or (isinstance(row, dict) and "name" in row) else \
                    list(row.values()) if isinstance(row, dict) else []
                got += [f for f in (self.field(c, fields) for c in cells) if f]
            if got:
                out.append({"panel": self.label(str(pname).upper()) or str(pname), "fields": got})
        meta = d.get("templateMeta") if isinstance(d.get("templateMeta"), dict) else {}
        form = meta.get("form") if isinstance(meta.get("form"), dict) else {}
        buttons = [b if isinstance(b, str) else "custom:" + str(next(iter(b.values()), ""))[:160] if isinstance(b, dict) else None
                   for b in (form.get("buttons") or {}).values()] if isinstance(form.get("buttons"), dict) else []
        return {"source": rel, "buttons": [b for b in buttons if b], "panels": out}

    def listing(self, fields):
        rel = self.first(f"modules/{self.name}/metadata/listviewdefs.php")
        if not rel:
            return None
        d = self.read(rel, {"$module_name": self.name, "$OBJECT_NAME": self.name.upper()}).get("$listViewDefs", {})
        d = d.get(self.name) or next((v for v in d.values() if isinstance(v, dict)), {})
        cols = []
        for k, v in d.items():
            if isinstance(v, dict):
                vd = fields.get(str(k).lower(), {})
                cols.append({"name": str(k).lower(), "label": self.label(v.get("label")) or self.label(vd.get("vname")),
                             "default": v.get("default") is True})
        return {"source": rel, "columns": cols}

    def search(self, fields):
        rel = self.first(f"modules/{self.name}/metadata/searchdefs.php")
        if not rel:
            return None
        d = self.read(rel, {"$module_name": self.name}).get("$searchdefs", {})
        d = (d.get(self.name) or next((v for v in d.values() if isinstance(v, dict)), {})).get("layout", {})
        out = {"source": rel}
        for kind in ("basic_search", "advanced_search"):
            rows = d.get(kind) if isinstance(d, dict) else None
            if isinstance(rows, dict):
                out[kind] = [{k: v for k, v in f.items() if k != "required"}  # no criterion is mandatory
                             for f in (self.field(c, fields) for c in rows.values()) if f]
        return out

    def subpanels(self):
        rel = self.first(f"modules/{self.name}/metadata/subpaneldefs.php")
        if not rel:
            return []
        d = self.read(rel, {"$module_name": self.name}).get("$layout_defs", {})
        d = (d.get(self.name) or next((v for v in d.values() if isinstance(v, dict)), {})).get("subpanel_setup", {})
        out = []
        for k, v in d.items():
            if isinstance(v, dict):
                btn = v.get("top_buttons") if isinstance(v.get("top_buttons"), dict) else {}
                col = v.get("collection_list") if isinstance(v.get("collection_list"), dict) else {}
                other = v.get("module") if isinstance(v.get("module"), str) else ""
                title = self.label(v.get("title_key")) or \
                    load(os.path.join(self.root, f"modules/{other}/language/{self.lang}.lang.php")).get("$mod_strings", {}).get("LBL_MODULE_NAME")
                out.append({"key": k, "title": title, "module": v.get("module"),
                            "collects": [c.get("module") for c in col.values() if isinstance(c, dict)],
                            "buttons": [b.get("widget_class") for b in btn.values() if isinstance(b, dict)]})
        return out

    def actions(self):
        ctl = []
        for rel in (f"modules/{self.name}/controller.php", f"custom/modules/{self.name}/controller.php"):
            path = os.path.join(self.root, rel)
            if os.path.isfile(path):
                self.files.append(rel)
                for n, line in enumerate(open(path, encoding="utf-8", errors="replace"), 1):
                    m = re.search(r"function\s+((?:pre_|post_)?(?:action_)?\w+)\s*\(", line)
                    if m and re.match(r"(action_|pre_|post_)", m.group(1)):
                        ctl.append({"method": m.group(1), "file": rel, "line": n})
        views = self.glob(f"modules/{self.name}/views/view.*.php") + self.glob(f"custom/modules/{self.name}/views/view.*.php")
        files = []
        for rel in self.glob(f"modules/{self.name}/*.php"):
            base = os.path.basename(rel)
            if base in ("vardefs.php", "controller.php", "field_arrays.php", "Forms.php", "Menu.php"):
                continue
            src = open(os.path.join(self.root, rel), encoding="utf-8", errors="replace").read()
            if not re.search(r"^\s*(?:abstract |final )?class \w+", src, re.M):
                files.append(rel)
        return {"controllerActions": ctl, "viewFiles": views, "fileActions": files}

    def facts(self):
        self.strings = self.read(f"modules/{self.name}/language/{self.lang}.lang.php").get("$mod_strings", {})
        bean, fields, templates, table = self.vardefs()
        base = "index.php?module=" + self.name
        hooks = self.glob(f"custom/modules/{self.name}/logic_hooks.php") + \
            self.glob(f"custom/Extension/modules/{self.name}/Ext/LogicHooks/*.php") + \
            self.glob("custom/Extension/application/Ext/LogicHooks/*.php")
        facts = {
            "module": self.name, "title": self.label("LBL_MODULE_NAME"), "bean": bean, "table": table,
            "vardefTemplates": templates, "baseUrl": base, "fieldCount": len(fields),
            "views": {"edit": self.form("editviewdefs", "EditView", fields),
                      "detail": self.form("detailviewdefs", "DetailView", fields),
                      "quickcreate": self.form("quickcreatedefs", "QuickCreate", fields),
                      "list": self.listing(fields), "search": self.search(fields)},
            "subpanels": self.subpanels(), **self.actions(),
            "dashlets": self.glob(f"modules/{self.name}/Dashlets/*/*.php"), "templates": self.glob(f"modules/{self.name}/tpls/*.tpl"),
            "logicHooks": hooks,
            "links": sorted({v["module"] for v in fields.values() if v.get("type") == "link" and isinstance(v.get("module"), str)}),
        }
        facts["views"] = {k: v for k, v in facts["views"].items() if v}
        facts["unresolved"] = self.unresolved
        facts["filesRead"] = sorted(set(self.files))
        return facts


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root")
    ap.add_argument("module", nargs="?")
    ap.add_argument("--lang", default="en_us")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    if not os.path.isdir(os.path.join(a.root, "modules")):
        sys.exit("no modules/ folder: not a SugarCRM-family repo")
    if a.list:
        for name in sorted(os.listdir(os.path.join(a.root, "modules"))):
            if os.path.isdir(os.path.join(a.root, "modules", name)):
                m = Module.__new__(Module)
                m.root, m.name, m.lang, m.files, m.unresolved, m.strings, m.app, m.lists = a.root, name, a.lang, [], [], {}, {}, {}
                act = m.actions()
                meta = [f for f in ("editviewdefs", "detailviewdefs", "listviewdefs") if m.first(f"modules/{name}/metadata/{f}.php")]
                print(f"{name}\tmetadata={len(meta)}\tcontroller={len(act['controllerActions'])}\tviews={len(act['viewFiles'])}"
                      f"\tfiles={len(act['fileActions'])}\tsubpanels={len(m.subpanels())}")
        return
    if not a.module or not os.path.isdir(os.path.join(a.root, "modules", a.module)):
        sys.exit(f"unknown module: {a.module}")
    json.dump(Module(a.root, a.module, a.lang).facts(), sys.stdout, indent=1, ensure_ascii=False)
    print()


if __name__ == "__main__":
    main()
