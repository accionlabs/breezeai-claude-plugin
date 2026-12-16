#!/usr/bin/env python3
"""Bare MySQL DDL for a SugarCRM / SuiteCRM-family repo, read statically from its vardefs (PHP is never executed).

  php_vardefs_to_ddl.py <repo root> --out <file.sql> [--report <file.json>] [--no-audit] [--no-comments]

Emits one CREATE TABLE per table that the installer creates: the tables of the beans registered in include/modules.php
(modules/*/vardefs.php + the SugarObjects templates named in VardefManager::createVardef + custom/Extension vardefs),
the relationship tables that modules/TableDictionary.php includes, and a <table>_audit table per audited bean.

Column SQL follows DBManager::oneColumnSQLRep + MysqlManager::oneColumnSQLRep / keysSQL, with MysqlManager's own $type_map
(read from the repo). Fields whose 'source' is set and is not 'db' are skipped, as in DBManager::columnSQLRep.

FOREIGN KEYs are LOGICAL: they come from the 'relationships' arrays, the framework never creates them in the database.
  logical_<relationship>[_lhs|_rhs]   the column always points at that table
  logical_poly_<relationship>[...]    polymorphic: the column points at one of several tables, chosen by a type column
Indexes are written as CREATE INDEX statements after their table, and nullable columns carry no NULL keyword: same schema,
in the form the Breeze bulk ingest reads correctly.
Nothing is guessed: whatever cannot be resolved is listed in the report.
"""
import argparse
import json
import os
import re
import sys
from glob import glob

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from php_module_facts import Parser, load, tokenize  # noqa: E402

LEN_TYPES = ("nvarchar", "nchar", "varchar", "varchar2", "char", "clob", "blob", "text")
CHAR_TYPES = ("nvarchar", "nchar", "varchar", "varchar2", "char")
SQL_TYPES = {"int", "bigint", "smallint", "tinyint", "mediumint", "bool", "double", "float", "decimal", "char", "varchar", "text",
             "mediumtext", "longtext", "blob", "longblob", "date", "datetime", "time", "timestamp"}


def empty(v):
    """PHP empty()."""
    return v in (None, False, "", "0", 0, {})


def php_str(v):
    return {True: "1", False: "", None: ""}[v] if v is None or isinstance(v, bool) else str(v)


def array_merge(a, b):
    """PHP array_merge: string keys override in place, integer keys are appended."""
    out = {}
    for src in (a, b):
        for k, v in src.items():
            out[sum(isinstance(x, int) for x in out) if isinstance(k, int) else k] = v
    return out


def rd(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


class Repo:
    def __init__(self, root):
        self.root = root
        self.notes = {k: [] for k in ("unresolvedFields", "unknownTypes", "skippedRelationships", "skippedIndexColumns",
                                      "vardefTablesWithoutBean", "beansWithoutVardefTable", "metadataNotInTableDictionary")}
        self.tables = {}  # table → {"source", "fields", "indices", "comment", "audited"}
        self.rels = {}    # relationship name → definition
        src = rd(os.path.join(root, "include/database/MysqlManager.php"))
        m = re.search(r"\$type_map\s*=\s*array", src)
        self.type_map = load_expr(src[m.start():])

    def glob(self, pat):
        return sorted(glob(os.path.join(self.root, pat)))

    def rel(self, path):
        return os.path.relpath(path, self.root).replace(os.sep, "/")

    # ── dictionaries ────────────────────────────────────────────────────────────────────────────
    def template(self, name, module, obj, table):
        name = "basic" if name == "default" else name
        for kind in ("templates", "implements"):
            path = os.path.join(self.root, f"include/SugarObjects/{kind}/{name}/vardefs.php")
            if os.path.isfile(path):
                return load(path, {"$module": module, "$object": obj, "$object_name": obj, "$_object_name": obj.lower(),
                                   "$table_name": table}).get("$vardefs", {})
        return {}

    def module_dictionary(self, module):
        path = os.path.join(self.root, f"modules/{module}/vardefs.php")
        src, env = rd(path), {}
        for inc in re.findall(r"(?:include|require)(?:_once)?\s*\(?\s*['\"]((?:modules/\w+/vardefs|metadata/\w+)\.php)", src):
            env = load(os.path.join(self.root, inc), env)
        inherited = set(env.get("$dictionary", {}))
        own = load(path, env).get("$dictionary", {})
        for ext in self.glob(f"custom/Extension/modules/{module}/Ext/Vardefs/*.php"):
            own = load(ext, {"$dictionary": own}).get("$dictionary", own)
        for call in re.finditer(r"^\s*VardefManager::createVardef\s*\(", src, re.M):
            p = Parser(tokenize("<?php " + src[call.end() - 1:]), {})
            p.i = 1
            args = list(p.array(")").values())
            mod, obj = args[0], args[1]
            names = list(args[2].values()) if len(args) > 2 and isinstance(args[2], dict) else ["default"]
            d = own.setdefault(obj, {})
            table = d.get("table") or str(mod).lower()
            for t in reversed(names):
                tpl = self.template(t, mod, obj, table)
                for part in ("fields", "relationships", "indices"):
                    if part == "fields" or tpl.get(part):
                        d[part] = array_merge(tpl.get(part) or {}, d.get(part) or {})
        return {k: v for k, v in own.items() if isinstance(v, dict) and k not in inherited}

    def add(self, d, source):
        table = d.get("table")
        for name, r in (d.get("relationships") or {}).items():
            if isinstance(r, dict):
                self.rels.setdefault(str(name), {**r, "_from": source})
        if not isinstance(table, str) or not table or table == "does_not_exist" or not isinstance(d.get("fields"), dict):
            return
        if table not in self.tables:
            self.tables[table] = {"source": source, "fields": d["fields"], "indices": d.get("indices") or {},
                                  "comment": d.get("comment"), "audited": not empty(d.get("audited"))}

    def collect(self):
        bean_files = re.findall(r"^\s*\$beanFiles\['(\w+)'\]\s*=\s*'([^']+)'", rd(os.path.join(self.root, "include/modules.php")), re.M)
        modules, bean_tables = {}, {}
        for bean, path in bean_files:
            mod = path.split("/")[1]
            modules.setdefault(mod, []).append(bean)
            full = os.path.join(self.root, path)
            m = re.search(r"\$(?:this->)?table_name\s*=\s*['\"](\w+)", rd(full)) if os.path.isfile(full) else None
            if m:
                bean_tables[bean] = m.group(1)
        wanted = set(bean_tables.values())
        for path in self.glob("modules/*/vardefs.php"):
            mod = self.rel(path).split("/")[1]
            for obj, d in self.module_dictionary(mod).items():
                if mod in modules and (d.get("table") in wanted or not all(b in bean_tables for b in modules[mod])):
                    self.add(d, self.rel(path))
                elif d.get("table") not in (None, "does_not_exist"):
                    self.notes["vardefTablesWithoutBean"].append(f"{self.rel(path)}: {obj} → {d['table']}")
        td = re.sub(r"^\s*//.*$", "", rd(os.path.join(self.root, "modules/TableDictionary.php")), flags=re.M)
        listed = re.findall(r"include\s*\(?\s*['\"](metadata/[\w./]+\.php)", td)
        extra = [self.rel(p) for p in self.glob("custom/Extension/application/Ext/TableDictionary/*.php")]
        for f in extra:
            listed += [x for x in re.findall(r"include\s*\(?\s*['\"]([\w./]+\.php)", rd(os.path.join(self.root, f)))]
        for f in listed:
            for d in load(os.path.join(self.root, f)).get("$dictionary", {}).values():
                if isinstance(d, dict):
                    self.add(d, f)
        self.notes["metadataNotInTableDictionary"] = [self.rel(p) for p in self.glob("metadata/*.php") if self.rel(p) not in listed]
        self.notes["beansWithoutVardefTable"] = sorted(f"{b} → {t}" for b, t in bean_tables.items() if t not in self.tables)

    def audit(self):
        tpl = load(os.path.join(self.root, "metadata/audit_templateMetaData.php"))["$dictionary"]["audit"]
        for t in [t for t, d in self.tables.items() if d["audited"]]:
            self.tables[t + "_audit"] = {
                "source": "metadata/audit_templateMetaData.php", "fields": tpl["fields"], "audited": False,
                "comment": f"Field-level change history of {t}",
                "indices": {i: {**x, "name": f"idx_{t.lower()}_{x['name']}"} for i, x in tpl["indices"].items()}}

    # ── SQL ─────────────────────────────────────────────────────────────────────────────────────
    def column(self, table, f):
        name = f.get("name")
        raw = next((f[k] for k in ("dbType", "dbtype", "type", "Type", "data_type") if not empty(f.get(k))), None)
        if not isinstance(name, str) or not isinstance(raw, str):
            self.notes["unresolvedFields"].append(f"{table}.{name}: {json.dumps(f)[:120]}")
            return None
        col = self.type_map.get(raw, raw)
        parts = re.match(r"(\w+)\s*(?:\((\w+))?", col)
        base, ln = parts.group(1), f.get("len")
        if base not in SQL_TYPES:
            self.notes["unknownTypes"].append(f"{table}.{name}: {raw}")
        if not empty(ln) and not isinstance(ln, dict):
            if base in LEN_TYPES:
                col = f"{base}({ln})"
            elif base in ("decimal", "float"):
                pr = f.get("precision")
                col = f"{base}({ln},{pr})" if not empty(pr) and str(pr).isdigit() and "," not in str(ln) else f"{base}({ln})"
            elif col == "int":
                col = f"int({ln})"
        elif base in CHAR_TYPES:
            col = f"{base}({parts.group(2) or 255})"
        sql = f"`{name}` {col}"
        dflt = f.get("default")
        if empty(f.get("no_default")) and not isinstance(dflt, dict) and php_str(dflt) and \
                base not in ("text", "blob", "longtext", "longblob"):
            sql += " DEFAULT " + quote(php_str(dflt))
        isnull = php_str(f.get("isnull")).lower()
        auto, req = not empty(f.get("auto_increment")), not empty(f.get("required"))
        not_null = (empty(f.get("isnull")) or isnull == "false") and (auto or name == "id" or (f.get("type") == "id" and req))
        not_null = not_null or ("isnull" in f and (isnull == "false" or f["isnull"] is False) and req)
        # no explicit NULL: it is MySQL's default, and the Breeze DDL parser reads "NULL" as NOT NULL
        return sql + (" NOT NULL" if not_null else "") + (" AUTO_INCREMENT" if auto else "")

    def foreign_keys(self, cols):
        by_lower = {t.lower(): t for t in cols}
        found = {}  # (table, column, ref table, ref column) → [name, polymorphic]

        def add(rel, table, col, ref, refcol, poly, side=""):
            if not all(isinstance(x, str) for x in (table, col, ref, refcol)):
                return skip(rel, "not literal")
            table, ref = (x if x in cols else by_lower.get(x.lower(), x) for x in (table, ref))  # case differs in some vardefs
            for t, c in ((table, col), (ref, refcol)):
                if c not in cols.get(t, ()):
                    return skip(rel, f"no column {t}.{c}")
            found.setdefault((table, col, ref, refcol), [rel + side, False])[1] |= poly

        def skip(rel, why):
            self.notes["skippedRelationships"].append(f"{rel}: {why}")

        for name, r in self.rels.items():
            kind, role, val = r.get("relationship_type"), r.get("relationship_role_column"), r.get("relationship_role_column_value")
            lhs, rhs = (r.get("lhs_table"), r.get("lhs_key")), (r.get("rhs_table"), r.get("rhs_key"))
            if r.get("join_table"):
                for side, (t, k) in (("lhs", lhs), ("rhs", rhs)):
                    add(name, r["join_table"], r.get(f"join_key_{side}"), t, k, bool(role) and val == r.get(f"{side}_module"), "_" + side)
            elif kind in ("one-to-many", "one-to-one"):
                if rhs[1] == "id" and lhs[1] != "id":  # declared the other way round: the key column is on the left side
                    lhs, rhs = rhs, lhs
                add(name, *rhs, *lhs, bool(role))
            else:
                skip(name, f"type {kind} without a join table")
        targets = {}
        for (t, c, ref, _), _v in found.items():
            targets.setdefault((t, c), set()).add(ref)
        out, used = {}, set()
        for (t, c, ref, rc), (name, poly) in found.items():
            poly = poly or len(targets[(t, c)]) > 1
            con = base = ("logical_poly_" if poly else "logical_") + re.sub(r"\W", "_", name)
            n = 2
            while con in used:
                con, n = f"{base}_{n}", n + 1
            used.add(con)
            out.setdefault(t, []).append((con, c, ref, rc, poly))
        return out

    def ddl(self, comments=True):
        rows, cols = {}, {}
        for t, d in self.tables.items():
            seen = rows.setdefault(t, {})
            for f in d["fields"].values():
                if not isinstance(f, dict) or (f.get("source") is not None and f.get("source") != "db"):
                    continue
                sql = self.column(t, f)
                if sql and f["name"].lower() not in seen:
                    c = f.get("comment")
                    seen[f["name"].lower()] = sql + (f" COMMENT {quote(c)}" if comments and isinstance(c, str) and c.strip() else "")
            cols[t] = {re.match(r"`(\w+)`", s).group(1) for s in seen.values()}
        fks, out, stats = self.foreign_keys(cols), [], {}
        for t in sorted(rows):
            lines, st = list(rows[t].values()), {"columns": len(rows[t]), "source": self.tables[t]["source"],
                                                 "pk": [], "unique": 0, "indexes": 0, "fks": 0, "polyFks": 0}
            names, after, defs = set(), [], self.tables[t]["indices"]
            for ix in (defs.values() if "type" not in defs else [defs]):
                if not isinstance(ix, dict) or (ix.get("source") not in (None, "db")) or ix.get("db") not in (None, "", "mysql"):
                    continue
                fl = ix.get("fields")
                fl = [x for x in (fl.values() if isinstance(fl, dict) else str(fl).split(",")) if isinstance(x, str)]
                bad = [x for x in fl if re.sub(r"\(.*", "", x).strip() not in cols[t]]
                if bad or not fl:
                    self.notes["skippedIndexColumns"].append(f"{t}.{ix.get('name')}: {bad}")
                    continue
                keys = ", ".join(re.sub(r"^(\w+)", r"`\1`", x.strip()) for x in fl)
                if ix.get("type") == "primary":
                    if not st["pk"]:
                        st["pk"] = fl
                        lines.append(f"PRIMARY KEY ({keys})")
                elif ix.get("name") not in names:
                    names.add(ix.get("name"))
                    uniq = ix.get("type") == "unique"
                    st["unique" if uniq else "indexes"] += 1
                    # separate statements: the Breeze DDL parser ignores KEY clauses inside CREATE TABLE
                    after.append(f"CREATE {'UNIQUE ' if uniq else ''}INDEX `{ix['name']}` ON `{t}` ({keys});\n")
            for con, c, ref, rc, poly in fks.get(t, []):
                st["polyFks" if poly else "fks"] += 1
                lines.append(f"CONSTRAINT `{con}` FOREIGN KEY (`{c}`) REFERENCES `{ref}` (`{rc}`)")
            tail = self.tables[t]["comment"]
            tail = f" COMMENT={quote(tail)}" if comments and isinstance(tail, str) and tail.strip() else ""
            out.append(f"CREATE TABLE `{t}` (\n  " + ",\n  ".join(lines) + f"\n){tail};\n" + "".join(after))
            stats[t] = st
        return "\n".join(out), stats


def quote(s):
    return "'" + re.sub(r"\s+", " ", s).strip().replace("\\", "\\\\").replace("'", "''") + "'"


def load_expr(src):
    """The array literal assigned at the start of a source fragment."""
    p = Parser(tokenize("<?php " + src), {})
    while p.peek()[1] != "=":
        p.i += 1
    p.i += 1
    return p.expr()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root")
    ap.add_argument("--out", required=True)
    ap.add_argument("--report")
    ap.add_argument("--no-audit", action="store_true")
    ap.add_argument("--no-comments", action="store_true")
    a = ap.parse_args()
    if not os.path.isfile(os.path.join(a.root, "modules/TableDictionary.php")):
        sys.exit("no modules/TableDictionary.php: not a SugarCRM-family repo")
    r = Repo(a.root)
    r.collect()
    if not a.no_audit:
        r.audit()
    sql, stats = r.ddl(not a.no_comments)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(sql)
    total = {"tables": len(stats), "auditTables": sum(t.endswith("_audit") for t in stats),
             "primaryKeys": sum(bool(s["pk"]) for s in stats.values()),
             **{k: sum(s[k] for s in stats.values()) for k in ("columns", "unique", "indexes", "fks", "polyFks")}}
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            json.dump({"totals": total, "notes": r.notes, "tables": stats}, f, indent=1)
    print(json.dumps({**total, "notes": {k: len(v) for k, v in r.notes.items()}}))


if __name__ == "__main__":
    main()
