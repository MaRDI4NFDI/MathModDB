#!/usr/bin/env python3
"""
mmdb_rules.py -- rule-based validation of the MathModDB subgraph of the MaRDI
knowledge graph, extended by candidate rules that are mined from the graph and
approved by an expert.

Workflow
  1. init           Convert the existing validation script (MathModDB_validate.py)
                    into rules.json -- one rule per check.
  2. mine           Query the MathModDB subgraph (items with P1495 = Q6534265) and
                    propose candidates:
                      * new rules for properties / qualifiers no rule covers yet,
                      * extensions of existing rules for value classes or
                        qualifier values that occur systematically.
  3. review         An expert approves, edits, rejects or defers each candidate,
                    interactively, or via export-review / import-review with a
                    spreadsheet. Only approved candidates change rules.json;
                    rejected ones are not proposed again.
  4. build          Generate the SPARQL validation queries from rules.json
                    (one .rq file per class, optionally a standalone script in
                    the style of MathModDB_validate.py).
  5. validate       Run the generated queries and report violations.
     status         Show rules and candidates at a glance.

Files (in the working directory, change with --dir):
  rules.json        settings + rules (the single source of truth)
  candidates.json   mined candidates and the expert's decisions
  labels.json       label cache for readable output

Only the Python standard library is needed.

Examples
  python3 mmdb_rules.py init --from MathModDB_validate.py
  python3 mmdb_rules.py mine
  python3 mmdb_rules.py review --reviewer "A. Shehu"
  python3 mmdb_rules.py export-review review.csv      # or review in a spreadsheet
  python3 mmdb_rules.py import-review review.csv --reviewer "A. Shehu"
  python3 mmdb_rules.py build --standalone MathModDB_validate_generated.py
  python3 mmdb_rules.py validate --csv violations.csv
"""

import argparse
import ast
import csv
import datetime as dt
import hashlib
import inspect
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from xml.sax.saxutils import escape as xml_escape
from collections import Counter, defaultdict

DEFAULT_ENDPOINT = "https://query.portal.mardi4nfdi.de/sparql"
DEFAULT_TIMEOUT = 120
ITEM_URL = "https://portal.mardi4nfdi.de/wiki/Item:{}"

DEFAULT_SETTINGS = {
    "endpoint": DEFAULT_ENDPOINT,
    "community_property": "P1495",
    "community": "Q6534265",
    "classes": [
        {"qid": "Q60231", "name": "Academic Discipline"},
        {"qid": "Q6534292", "name": "Research Problem"},
        {"qid": "Q68663", "name": "Mathematical Model"},
        {"qid": "Q96183", "name": "Formula"},
        {"qid": "Q6534247", "name": "Computational Task"},
        {"qid": "Q6534237", "name": "Quantity"},
        {"qid": "Q6534245", "name": "Quantity Kind"},
    ],
    # properties never proposed by the miner (instance of, community, ...)
    "exclude_properties": ["P31", "P1495", "P1460"],  # instance of, community, MaRDI profile type
    # properties never used for required / cardinality / requires proposals
    "structure_exclude_properties": ["P31", "P1495"],
    "mining": {
        "min_support": 1,         # 1 = every pattern is proposed (review every pattern)
        "min_items": 1,
        "min_share": 0.0,
        "rare_below": 3,          # patterns seen fewer times are marked [rare]; new rules start
                                  # with the frequent values, rare ones come as single extensions
        "max_examples": 5,
        "max_literal_values": 20, # literal qualifiers with more distinct values are skipped
        "required_min_share": 0.5,       # propose "every item must have P" if >= 50 % of items have P
        "dominant_value_share": 0.9,     # ... "with value V" if >= 90 % of those have the same value
        "max_one_min_share": 0.9,        # propose "at most one P" if >= 90 % of items with P have one
        "requires_min_confidence": 0.9,  # propose "P requires Q" if >= 90 % of items with P have Q
        "requires_min_items": 3,
        "structure_min_items": 10,       # "at most one" and "P requires Q" only for properties on >= 10 items
        "structure_min_share": 0.1,      # ... and on >= 10 % of the items of the class
        "requires_max_then_share": 0.9,  # ... unless Q is on almost all items anyway
    },
}

def mining_settings(settings):
    """Mining thresholds from rules.json, with defaults for keys added in later versions."""
    return {**DEFAULT_SETTINGS["mining"], **settings.get("mining", {})}


RULE_KINDS = (
    "value_type",            # value of a property must be an instance of one of the allowed classes
    "qualifier_values",      # qualifier value must be in an allowed set (optionally only for certain value classes)
    "literal",               # value must be a literal
    "co_occurrence",         # two properties must both be present or both absent
    "forbidden_value_class", # value must NOT be an instance of these classes
    "required_property",     # every item must have the property (optionally with one of required_values)
    "max_count",             # at most `max` statements of the property per item
    "requires",              # an item with `property` must also have `then_property`
    "qualifier_required",    # every `property` statement must have `qualifier` (optionally only for certain value classes)
    "custom",                # raw SPARQL block, kept verbatim
)

ENTITY_RE = re.compile(r"([PQL]\d+)$")
QID_RE = re.compile(r"Q\d+")


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def today():
    return dt.date.today().isoformat()


def eid(iri):
    """Entity ID (Q.../P...) from a full IRI, or None."""
    m = ENTITY_RE.search(iri or "")
    return m.group(1) if m else None


def camel(text):
    words = re.findall(r"[A-Za-z0-9]+", text)
    if not words:
        return text
    return words[0].lower() + "".join(w[:1].upper() + w[1:] for w in words[1:])


def slug(text):
    return re.sub(r"[^A-Za-z0-9]+", "", text.title()) or "Rule"


def sparql_str(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


class Workspace:
    def __init__(self, directory):
        self.dir = directory
        self.rules_path = os.path.join(directory, "rules.json")
        self.cand_path = os.path.join(directory, "candidates.json")
        self.labels_path = os.path.join(directory, "labels.json")
        self.log_path = os.path.join(directory, "log.json")
        self.initial_path = os.path.join(directory, "rules.initial.json")

    def class_dir(self, class_name):
        return os.path.join(self.dir, re.sub(r"[^a-z0-9]+", "_", class_name.lower()).strip("_"))

    def review_path(self, class_name):
        return os.path.join(self.class_dir(class_name), "review.xlsx")

    def load_rules(self):
        doc = load_json(self.rules_path)
        if doc is None:
            sys.exit(f"{self.rules_path} not found -- run 'init' first.")
        return doc

    def save_rules(self, doc):
        save_json(self.rules_path, doc)

    def load_candidates(self):
        return load_json(self.cand_path, {"candidates": []})

    def save_candidates(self, doc):
        save_json(self.cand_path, doc)

    def load_labels(self, settings=None):
        labels = load_json(self.labels_path, {})
        for c in (settings or {}).get("classes", []):
            labels.setdefault(c["qid"], c["name"])
        return labels

    def save_labels(self, labels):
        save_json(self.labels_path, labels)


def class_names(settings):
    return {c["qid"]: c["name"] for c in settings["classes"]}


def lab(labels, i):
    if not i:
        return ""
    name = labels.get(i)
    return f"{name} ({i})" if name and name != i else i


# --------------------------------------------------------------------------
# 1. init: parse the existing validation script into rules
# --------------------------------------------------------------------------

def _match_brace(s, open_idx):
    """Index of the '}' matching the '{' at open_idx (ignores strings and # comments)."""
    depth, i, in_str = 0, open_idx, False
    while i < len(s):
        ch = s[i]
        if in_str:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch == "#":
            nl = s.find("\n", i)
            i = len(s) if nl == -1 else nl
            continue
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise ValueError("unbalanced braces in SPARQL query")


def _where_body(query):
    start = query.index("{", query.upper().index("WHERE"))
    return query[start + 1:_match_brace(query, start)]


def _top_blocks(body):
    blocks, i = [], 0
    while True:
        j = body.find("{", i)
        if j == -1:
            return blocks
        k = _match_brace(body, j)
        blocks.append(body[j + 1:k])
        i = k + 1


def _split_filters(block):
    """Return (outer text without FILTER NOT EXISTS {...}, [filter bodies])."""
    filters, outer, i = [], "", 0
    for m in re.finditer(r"FILTER\s+NOT\s+EXISTS\s*\{", block):
        if m.start() < i:
            continue
        open_idx = m.end() - 1
        close = _match_brace(block, open_idx)
        filters.append(block[open_idx + 1:close])
        outer += block[i:m.start()]
        i = close + 1
    outer += block[i:]
    return outer, filters


def _comment_and_code(block):
    comments, code = [], []
    for line in block.splitlines():
        s = line.strip()
        if s.startswith("#"):
            comments.append(re.sub(r"^#\s*(\d+\.\s*)?", "", s) if not comments else s.lstrip("# "))
        else:
            code.append(line)
    return (" ".join(comments) or None), "\n".join(code)


def _classes_of_relvalue(text):
    """Classes required for ?relatedValue via 'wdt:P31 wd:Q' or 'wdt:P31 ?v . VALUES ?v {...}'."""
    found = re.findall(r"\?relatedValue\s+wdt:P31\s+wd:(Q\d+)", text)
    for var in re.findall(r"\?relatedValue\s+wdt:P31\s+\?(\w+)", text):
        m = re.search(r"VALUES\s+\?" + var + r"\s*\{([^}]*)\}", text)
        if m:
            found += re.findall(r"wd:(Q\d+)", m.group(1))
    return list(dict.fromkeys(found))


def parse_block(block, settings):
    comm = settings["community"]
    description, code = _comment_and_code(block)
    flat = " ".join(code.split())
    m_cls = re.search(r"\?item wdt:P31 wd:(Q\d+)", flat)
    m_vt = re.search(r'BIND\(\s*"([^"]*)"\s+AS\s+\?violationType\s*\)', flat)
    m_det = re.search(r'BIND\(\s*"([^"]*)"\s+AS\s+\?detail\s*\)', flat)
    m_cdet = re.search(r'BIND\(\s*CONCAT\(\s*"([^"]*)"\s*,\s*STR\(\?\w+\)\s*\)\s+AS\s+\?detail\s*\)', flat)
    rule = {
        "class": m_cls.group(1) if m_cls else None,
        "violation_type": m_vt.group(1) if m_vt else "violation",
        "detail": (m_det or m_cdet).group(1) if (m_det or m_cdet) else "",
        "description": description or "",
    }

    def custom():
        rule.update(kind="custom", sparql=block.strip("\n"))
        return rule

    if not m_cls or not m_vt:
        return custom()

    # co-occurrence: { ?item p:A ?s1 . FILTER NOT EXISTS { ?item p:B ?s2 } } UNION {...}
    s1 = re.findall(r"\?item p:(P\d+) \?s1", flat)
    s2 = re.findall(r"\?item p:(P\d+) \?s2", flat)
    if s1 and s2:
        rule.update(kind="co_occurrence", properties=[s1[0], s2[0]])
        return rule

    outer, filters = _split_filters(flat)
    m_stmt = re.search(r"\?item p:(P\d+) \?stmt", outer)
    m_direct = re.search(r"\?item wdt:(P\d+) \?relatedValue", outer)
    if m_stmt:
        prop, mode = m_stmt.group(1), "statement"
    elif m_direct:
        prop, mode = m_direct.group(1), "direct"
    else:
        return custom()
    rule["property"] = prop

    if "isLiteral(?relatedValue)" in outer.replace(" ", ""):
        if mode != "statement":
            return custom()
        rule["kind"] = "literal"
        return rule

    m_q = re.search(r"pq:(P\d+) \?(\w+)", outer)
    if m_q:
        var = m_q.group(2)
        m_in = re.search(r"FILTER\s*\(\s*\?" + var + r"\s+NOT\s+IN\s*\((.*?)\)\s*\)", outer)
        if not m_in or filters or mode != "statement":
            return custom()
        items = re.findall(r"wd:(Q\d+)", m_in.group(1))
        lits = re.findall(r'"([^"]*)"', m_in.group(1))
        if items and lits:
            return custom()
        rule.update(
            kind="qualifier_values", qualifier=m_q.group(1),
            value_classes=_classes_of_relvalue(outer),
            allowed_values=items or lits, literal_values=bool(lits) and not items,
        )
        return rule

    if len(filters) == 1:
        f = filters[0]
        allowed = [q for q in dict.fromkeys(re.findall(r"wd:(Q\d+)", f)) if q != comm]
        in_comm = bool(re.search(r"\?relatedValue\s+wdt:" + settings["community_property"], f))
        if not allowed:
            return custom()
        rule.update(kind="value_type", mode=mode, allowed_classes=allowed, value_in_community=in_comm)
        return rule

    if not filters:
        forbidden = _classes_of_relvalue(outer)
        if forbidden and mode == "statement":
            rule.update(kind="forbidden_value_class", forbidden_classes=forbidden)
            return rule

    return custom()


def read_queries_from_script(path):
    """Read the QUERIES list from a validation script without executing it."""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), filename=path)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "QUERIES" for t in node.targets
        ):
            return ast.literal_eval(node.value)
    sys.exit(f"No QUERIES list found in {path}")


def normalise_rule(rule, cls_name, used_ids, origin="initial"):
    base = f"{slug(cls_name)}.{rule['violation_type']}"
    rid, n = base, 2
    while rid in used_ids:
        rid, n = f"{base}.{n}", n + 1
    used_ids.add(rid)
    order = ["id", "class", "kind", "property", "mode", "allowed_classes", "value_in_community",
             "qualifier", "value_classes", "allowed_values", "literal_values", "forbidden_classes",
             "properties", "required_values", "max", "then_property", "sparql",
             "violation_type", "detail", "description"]
    out = {"id": rid}
    for k in order[1:]:
        if k in rule:
            out[k] = rule[k]
    out.update({"enabled": True, "origin": origin, "history": []})
    return out


def cmd_init(args, ws):
    if os.path.exists(ws.rules_path) and not args.force:
        sys.exit(f"{ws.rules_path} exists -- use --force to overwrite.")
    settings = json.loads(json.dumps(DEFAULT_SETTINGS))
    names = class_names(settings)
    rules, used, n_custom = [], set(), 0
    for name, query in read_queries_from_script(args.source):
        for block in _top_blocks(_where_body(query)):
            r = parse_block(block, settings)
            if r["class"] and r["class"] not in names:
                settings["classes"].append({"qid": r["class"], "name": name})
                names[r["class"]] = name
            r = normalise_rule(r, names.get(r["class"], name), used)
            n_custom += r["kind"] == "custom"
            rules.append(r)
    ws.save_rules({"settings": settings, "rules": rules})
    save_json(ws.initial_path, {"settings": settings, "rules": rules})  # baseline for reports
    kinds = Counter(r["kind"] for r in rules)
    print(f"Wrote {len(rules)} rules to {ws.rules_path}")
    for k, v in sorted(kinds.items()):
        print(f"  {k:24s} {v}")
    if n_custom:
        print(f"Note: {n_custom} block(s) kept verbatim as 'custom' rules (not recognised).")


# --------------------------------------------------------------------------
# 4. build: generate SPARQL from rules
# --------------------------------------------------------------------------

def _type_pattern(var, classes, tvar):
    if len(classes) == 1:
        return [f"{var} wdt:P31 wd:{classes[0]} ."]
    return [f"{var} wdt:P31 {tvar} .", f"VALUES {tvar} {{ " + " ".join("wd:" + c for c in classes) + " }"]


def rule_block(rule, settings):
    """SPARQL group pattern (without outer braces) for one rule."""
    if rule["kind"] == "custom":
        return rule["sparql"].strip("\n")
    cp, comm, P = settings["community_property"], settings["community"], rule.get("property")
    lines = []
    if rule.get("description"):
        lines.append(f"# {rule['description']}")
    lines += [f"?item wdt:P31 wd:{rule['class']} .", f"?item wdt:{cp} wd:{comm} ."]
    stmt = [f"?item p:{P} ?stmt .", f"?stmt ps:{P} ?relatedValue ."]
    detail = f"BIND({sparql_str(rule['detail'])} AS ?detail)"
    k = rule["kind"]

    if k == "value_type":
        lines += [f"?item wdt:{P} ?relatedValue ."] if rule.get("mode") == "direct" else stmt
        inner = _type_pattern("?relatedValue", rule["allowed_classes"], "?allowedType")
        if rule.get("value_in_community"):
            inner.append(f"?relatedValue wdt:{cp} wd:{comm} .")
        lines.append("FILTER NOT EXISTS {")
        lines += ["  " + x for x in inner]
        lines.append("}")
    elif k == "qualifier_values":
        lines += [f"?item p:{P} ?stmt .", f"?stmt ps:{P} ?relatedValue ;",
                  f"      pq:{rule['qualifier']} ?qualifierValue ."]
        if rule.get("value_classes"):
            lines += _type_pattern("?relatedValue", rule["value_classes"], "?valueType")
        vals = rule.get("allowed_values", [])
        if vals:
            fmt = sparql_str if rule.get("literal_values") else (lambda v: "wd:" + v)
            lines.append("FILTER (?qualifierValue NOT IN (" + ", ".join(fmt(v) for v in vals) + "))")
        detail = f"BIND(CONCAT({sparql_str(rule['detail'])}, STR(?qualifierValue)) AS ?detail)"
    elif k == "literal":
        lines += stmt + ["FILTER (!isLiteral(?relatedValue))"]
    elif k == "co_occurrence":
        a, b = rule["properties"]
        lines += ["{", f"  ?item p:{a} ?s1 .", f"  FILTER NOT EXISTS {{ ?item p:{b} ?s2 }}", "}", "UNION",
                  "{", f"  ?item p:{b} ?s2 .", f"  FILTER NOT EXISTS {{ ?item p:{a} ?s1 }}", "}"]
    elif k == "forbidden_value_class":
        lines += stmt + _type_pattern("?relatedValue", rule["forbidden_classes"], "?forbiddenType")
    elif k == "required_property":
        inner = [f"?item p:{P} ?reqStmt ."]
        if rule.get("required_values"):
            inner += [f"?reqStmt ps:{P} ?reqValue .",
                      "VALUES ?reqValue { " + " ".join("wd:" + v for v in rule["required_values"]) + " }"]
        lines.append("FILTER NOT EXISTS {")
        lines += ["  " + x for x in inner]
        lines.append("}")
    elif k == "max_count":
        lines += ["{", "  SELECT ?item (COUNT(DISTINCT ?cntStmt) AS ?count) WHERE {",
                  f"    ?item wdt:P31 wd:{rule['class']} .", f"    ?item p:{P} ?cntStmt .",
                  "  } GROUP BY ?item", "}", f"FILTER (?count > {int(rule['max'])})"]
        detail = f"BIND(CONCAT({sparql_str(rule['detail'])}, STR(?count)) AS ?detail)"
    elif k == "requires":
        lines += [f"?item p:{P} ?ifStmt .",
                  f"FILTER NOT EXISTS {{ ?item p:{rule['then_property']} ?thenStmt . }}"]
    elif k == "qualifier_required":
        lines += stmt
        if rule.get("value_classes"):
            lines += _type_pattern("?relatedValue", rule["value_classes"], "?valueType")
        lines.append(f"FILTER NOT EXISTS {{ ?stmt pq:{rule['qualifier']} ?reqQualifier . }}")
    else:
        raise ValueError(f"unknown rule kind {k!r} in rule {rule.get('id')}")
    lines += [f"BIND({sparql_str(rule['violation_type'])} AS ?violationType)", detail]
    return "\n".join(lines)


def build_queries(doc, only=None):
    """[(class name, query)] for every class with at least one enabled rule
    (only the classes in `only`, a set of QIDs, if given)."""
    settings, out = doc["settings"], []
    for c in settings["classes"]:
        if only and c["qid"] not in only:
            continue
        rules = [r for r in doc["rules"] if r.get("enabled", True) and r.get("class") == c["qid"]]
        if not rules:
            continue
        blocks = []
        for r in rules:
            body = "\n".join("    " + l if l.strip() else l for l in rule_block(r, settings).splitlines())
            blocks.append("  {\n" + body + "\n  }")
        q = ("PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>\n"
             "SELECT DISTINCT ?violationType ?itemLabel ?item ?relatedValueLabel ?relatedValue ?detail\nWHERE {\n"
             "  {\n"
             + "\n".join("  " + l if l.strip() else l for l in "\n  UNION\n".join(blocks).splitlines())
             + "\n  }\n"
             "  OPTIONAL { ?item rdfs:label ?itemLabel . FILTER(LANG(?itemLabel) = \"en\") }\n"
             "  OPTIONAL { ?relatedValue rdfs:label ?relatedValueLabel . FILTER(LANG(?relatedValueLabel) = \"en\") }\n"
             "}\nORDER BY ?violationType ?item\n")
        out.append((c["name"], q))
    return out


# --------------------------------------------------------------------------
# running queries (also copied into the generated standalone script)
# --------------------------------------------------------------------------

def run_query(endpoint, query, timeout):
    # POST (query + format in the URL-encoded request body)
    data = urllib.parse.urlencode({"query": query, "format": "json"}).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=data,
        headers={
            "Accept": "application/sparql-results+json",
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "MathModDB-validate/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read()
    return json.loads(body)


def extract_rows(result_json):
    bindings = result_json.get("results", {}).get("bindings", [])
    rows = []
    for b in bindings:
        row = {}
        for var in ("violationType", "itemLabel", "item", "relatedValueLabel", "relatedValue", "detail"):
            val = b.get(var)
            row[var] = val.get("value", "") if val else ""
        rows.append(row)
    return rows


def run_validation(queries, endpoint, timeout, csv_path=None, runner=None):
    """Run the validation queries, print a report, return the exit code."""
    runner = runner or run_query
    all_rows, any_violations, had_error = [], False, False
    print(f"MathModDB validation report -- endpoint: {endpoint}")
    print("=" * 70)
    for name, query in queries:
        print()
        print(f"### {name}")
        try:
            result_json = runner(endpoint, query, timeout)
        except urllib.error.HTTPError as err:
            print(f"  ERROR: HTTP {err.code} -- {err.reason}")
            had_error = True
            continue
        except urllib.error.URLError as err:
            print(f"  ERROR: could not reach endpoint -- {err.reason}")
            had_error = True
            continue
        except json.JSONDecodeError as err:
            print(f"  ERROR: could not parse response as JSON -- {err}")
            had_error = True
            continue
        rows = extract_rows(result_json)
        if not rows:
            print("  No violations.")
            continue
        any_violations = True
        print(f"  {len(rows)} violation(s):")
        for row in rows:
            all_rows.append({"query": name, **row})
            label = f"  ({row['itemLabel']})" if row.get("itemLabel") else ""
            print(f"    [{row['violationType']}] {row['item']}{label}")
            if row["relatedValue"]:
                vlabel = f"  ({row['relatedValueLabel']})" if row.get("relatedValueLabel") else ""
                print(f"        relatedValue: {row['relatedValue']}{vlabel}")
            print(f"        detail: {row['detail']}")
    print()
    print("=" * 70)
    if had_error:
        print("Completed with errors on one or more queries -- see above.")
    if not any_violations:
        print("No violations found across any category.")
    else:
        print(f"Total violations: {len(all_rows)}")
    if csv_path:
        fields = ["query", "violationType", "itemLabel", "item", "relatedValueLabel", "relatedValue", "detail"]
        if csv_path.lower().endswith(".xlsx"):
            write_xlsx(csv_path, fields, all_rows,
                       {"query": 20, "violationType": 30, "itemLabel": 35, "item": 45, "relatedValueLabel": 35, "relatedValue": 45,
                        "detail": 70})
        else:
            # utf-8-sig: the BOM makes Excel read special characters correctly
            with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.DictWriter(f, fieldnames=fields)
                writer.writeheader()
                writer.writerows(all_rows)
        print(f"Wrote {len(all_rows)} row(s) to {csv_path}")
    return 1 if had_error else 0


# Used by mining and validation; tests replace it with an offline runner.
RUNNER = run_query

STANDALONE_MAIN = '''

def main():
    parser = argparse.ArgumentParser(
        description="Report MathModDB SPARQL validation violations (only violations, if any)."
    )
    parser.add_argument("--xlsx", "--csv", dest="out", metavar="FILE",
                        help="also write every violation row to this file (.xlsx for Excel, or .csv)")
    parser.add_argument("--endpoint", default=DEFAULT_ENDPOINT,
                        help=f"SPARQL endpoint to query (default: {DEFAULT_ENDPOINT})")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT,
                        help=f"HTTP timeout in seconds per query (default: {DEFAULT_TIMEOUT})")
    args = parser.parse_args()
    sys.exit(run_validation(QUERIES, args.endpoint, args.timeout, args.out))


if __name__ == "__main__":
    main()
'''


def write_standalone(path, queries, endpoint, rules_doc):
    n_rules = sum(1 for r in rules_doc["rules"] if r.get("enabled", True))
    n_mined = sum(1 for r in rules_doc["rules"] if r.get("enabled", True) and r.get("origin") == "mined")
    parts = [
        "#!/usr/bin/env python3",
        '"""',
        "MathModDB validation script -- GENERATED by mmdb_rules.py, do not edit by hand.",
        f"Generated on {today()} from rules.json ({n_rules} rules, {n_mined} of them mined and expert-approved).",
        "",
        "Usage:",
        "    python3 " + os.path.basename(path) + " [--xlsx out.xlsx | --csv out.csv] [--endpoint URL] [--timeout SECONDS]",
        '"""',
        "",
        "import argparse", "import csv", "import json", "import re", "import sys",
        "import urllib.error", "import urllib.parse", "import urllib.request", "import zipfile",
        "from xml.sax.saxutils import escape as xml_escape",
        "",
        f"DEFAULT_ENDPOINT = {endpoint!r}",
        f"DEFAULT_TIMEOUT = {DEFAULT_TIMEOUT}",
        "",
        "QUERIES = [",
    ]
    for name, q in queries:
        body = q.replace("\\", "\\\\").replace('"""', '\\"\\"\\"')
        parts.append(f"    (\n        {name!r},\n        \"\"\"\n{body}\"\"\",\n    ),")
    parts += ["]", "", ""]
    src = "\n".join(parts)
    for fn in (run_query, extract_rows, _col_letter, write_xlsx, run_validation):
        src += "\n" + inspect.getsource(fn) + "\n"
    src += STANDALONE_MAIN
    with open(path, "w", encoding="utf-8") as f:
        f.write(src)


def cmd_build(args, ws):
    doc = ws.load_rules()
    queries = build_queries(doc)
    out = args.out if os.path.isabs(args.out) else os.path.join(ws.dir, args.out)
    os.makedirs(out, exist_ok=True)
    for name, q in queries:
        p = os.path.join(out, slug(name) + ".rq")
        with open(p, "w", encoding="utf-8") as f:
            f.write(q)
    print(f"Wrote {len(queries)} query file(s) to {out}/")
    if args.standalone:
        write_standalone(args.standalone, queries, doc["settings"]["endpoint"], doc)
        print(f"Wrote standalone validation script {args.standalone}")


def cmd_validate(args, ws):
    doc = ws.load_rules()
    endpoint = args.endpoint or doc["settings"]["endpoint"]
    only = {c["qid"] for c in resolve_classes(doc["settings"], args.cls)} if args.cls else None
    queries = build_queries(doc, only)
    if not queries:
        sys.exit("No rules for the given class(es).")
    sys.exit(run_validation(queries, endpoint, args.timeout, args.out, runner=RUNNER))


# --------------------------------------------------------------------------
# 2. mine: propose candidates from the MathModDB subgraph
# --------------------------------------------------------------------------

# Mining runs many small queries instead of one large one: the items of a class
# are fetched first, then each property is queried separately for batches of items.

MINE_ITEMS = """
SELECT ?item WHERE {{
  ?item wdt:P31 wd:{cls} ;
        wdt:{cp} wd:{comm} .
}}
"""

MINE_PROPERTIES = """
SELECT DISTINCT ?prop ?type WHERE {{
  VALUES ?item {{ {items} }}
  ?item ?p ?stmt .
  ?prop wikibase:claim ?p ;
        wikibase:propertyType ?type .
}}
"""

MINE_QUALIFIED_PROPERTIES = """
SELECT DISTINCT ?prop WHERE {{
  VALUES ?item {{ {items} }}
  ?item ?p ?stmt .
  ?prop wikibase:claim ?p .
  ?stmt ?pq ?qv .
  ?qprop wikibase:qualifier ?pq .
}}
"""

MINE_COUNTS = """
SELECT ?item ?prop (COUNT(?s) AS ?n) WHERE {{
  VALUES ?item {{ {items} }}
  ?item ?p ?s .
  ?prop wikibase:claim ?p .
}}
GROUP BY ?item ?prop
"""

MINE_VALUES = """
SELECT ?item ?value WHERE {{
  VALUES ?item {{ {items} }}
  ?item p:{prop} ?s .
  ?s ps:{prop} ?value .
}}
"""

MINE_STATEMENTS = """
SELECT ?stmt ?item ?value ?vc WHERE {{
  VALUES ?item {{ {items} }}
  ?item p:{prop} ?stmt .
  ?stmt ps:{prop} ?value .
  OPTIONAL {{ ?value wdt:P31 ?vc . }}
}}
"""

MINE_QUALIFIERS = """
SELECT ?stmt ?item ?value ?qprop ?qv ?vc WHERE {{
  VALUES ?item {{ {items} }}
  ?item p:{prop} ?stmt .
  ?stmt ps:{prop} ?value ;
        ?pq ?qv .
  ?qprop wikibase:qualifier ?pq .
  OPTIONAL {{ ?value wdt:P31 ?vc . }}
}}
"""

LABELS_QUERY = """
SELECT ?e ?label WHERE {{
  VALUES ?e {{ {ids} }}
  ?e rdfs:label ?label .
  FILTER(LANG(?label) = "en")
}}
"""


def _bindings(result):
    return result.get("results", {}).get("bindings", [])


def _val(b, var):
    v = b.get(var)
    return v.get("value", "") if v else ""


def _query(endpoint, q, timeout, tries=3):
    """RUNNER with retries for connection problems (not for HTTP 4xx errors)."""
    for k in range(tries):
        try:
            return RUNNER(endpoint, q, timeout)
        except urllib.error.HTTPError as err:
            if err.code < 500 or k == tries - 1:
                raise
        except urllib.error.URLError as err:
            if "timed out" in str(err) or k == tries - 1:
                raise
        print(f"    (connection problem -- retrying in {10 * (k + 1)} s)", flush=True)
        time.sleep(10 * (k + 1))


def _batched(template, items, state, endpoint, timeout, **fmt):
    """Run template for items in batches of state["batch"]; on timeout or server error
    halve the batch size (kept for the following queries) and retry."""
    out, i = [], 0
    while i < len(items):
        chunk = items[i:i + state["batch"]]
        q = template.format(items=" ".join("wd:" + x for x in chunk), **fmt)
        try:
            out += _bindings(_query(endpoint, q, timeout))
            i += len(chunk)
        except (TimeoutError, urllib.error.URLError) as err:
            server_error = isinstance(err, urllib.error.HTTPError) and err.code >= 500
            timed_out = isinstance(err, TimeoutError) or "timed out" in str(err)
            if (server_error or timed_out) and state["batch"] > 1:
                state["batch"] = max(1, state["batch"] // 2)
                print(f"    (timeout -- retrying with batches of {state['batch']} items)", flush=True)
                continue
            raise
    return out


def fetch_structure(items, settings, state, endpoint, timeout):
    """Per item: number of statements per property; for frequent item-valued properties
    also the values (to propose 'every item must have P = V')."""
    ms = mining_settings(settings)
    counts = {it: {} for it in items}
    types = {}
    for b in _batched(MINE_COUNTS, items, state, endpoint, timeout):
        it, p = eid(_val(b, "item")), eid(_val(b, "prop"))
        if it in counts and p:
            counts[it][p] = int(float(_val(b, "n") or 0))
    have = Counter(p for cs in counts.values() for p in cs)
    frequent = [p for p, n in have.items() if items and n / len(items) >= ms["required_min_share"]
                and p not in settings.get("structure_exclude_properties", ["P31", "P1495"])]
    values = {}
    for p in sorted(frequent):
        dist = defaultdict(set)
        for b in _batched(MINE_VALUES, items, state, endpoint, timeout, prop=p):
            v = b.get("value", {})
            if v.get("type") == "uri" and eid(v.get("value")):
                dist[eid(v["value"])].add(eid(_val(b, "item")))
        if dist:
            values[p] = dict(dist)
    print(f"  structure: {len(have)} properties counted, values fetched for {len(values)} frequent ones",
          flush=True)
    return {"items": list(items), "counts": counts, "values": values}


def fetch_class(cls, settings, endpoint, timeout, batch=200, exclude=()):
    """All statements and qualifiers of the MathModDB items of one class.

    Returns (stmts, quals): stmts are item-valued statements, quals are qualifier values
    (of statements with any value type)."""
    cp, comm = settings["community_property"], settings["community"]
    res = _query(endpoint, MINE_ITEMS.format(cls=cls, cp=cp, comm=comm), timeout)
    items = sorted({eid(_val(b, "item")) for b in _bindings(res)} - {None})
    print(f"  {len(items)} items", flush=True)
    if not items:
        return [], [], {"items": [], "counts": {}, "values": {}}
    state = {"batch": batch}
    props = {}
    for b in _batched(MINE_PROPERTIES, items, state, endpoint, timeout):
        p = eid(_val(b, "prop"))
        if p and p not in exclude:
            props[p] = _val(b, "type").endswith("#WikibaseItem")
    qualified = {eid(_val(b, "prop")) for b in _batched(MINE_QUALIFIED_PROPERTIES, items, state, endpoint, timeout)}
    work = [(p, iv, p in qualified) for p, iv in sorted(props.items()) if iv or p in qualified]
    print(f"  {len(props)} properties; querying {sum(iv for _, iv, _ in work)} item-valued, "
          f"{sum(q for _, _, q in work)} with qualifiers "
          f"({len(items)} items in batches of {state['batch']})", flush=True)
    stmts, quals = {}, {}
    for k, (p, item_valued, has_quals) in enumerate(work, 1):
        t0, n_st, n_q = time.time(), 0, 0
        if item_valued:
            for b in _batched(MINE_STATEMENTS, items, state, endpoint, timeout, prop=p):
                value = eid(_val(b, "value"))
                if not value:
                    continue  # unknown / no value
                key = _val(b, "stmt")
                if key not in stmts:
                    n_st += 1
                st = stmts.setdefault(key, {"prop": p, "item": eid(_val(b, "item")),
                                            "value": value, "classes": set()})
                if eid(_val(b, "vc")):
                    st["classes"].add(eid(_val(b, "vc")))
        if has_quals:
            for b in _batched(MINE_QUALIFIERS, items, state, endpoint, timeout, prop=p):
                qv = b.get("qv", {})
                literal = qv.get("type") != "uri"
                qval = qv.get("value", "") if literal else eid(qv.get("value", ""))
                qprop = eid(_val(b, "qprop"))
                if not (qprop and qval):
                    continue
                key = (_val(b, "stmt"), qprop, qval)
                if key not in quals:
                    n_q += 1
                q = quals.setdefault(key, {"prop": p, "qprop": qprop, "qv": qval, "literal": literal,
                                           "item": eid(_val(b, "item")),
                                           "value": eid(_val(b, "value")) or _val(b, "value"), "classes": set()})
                if eid(_val(b, "vc")):
                    q["classes"].add(eid(_val(b, "vc")))
        print(f"    [{k}/{len(work)}] {p}: {n_st} statements, {n_q} qualifier values "
              f"({time.time() - t0:.0f}s)", flush=True)
    struct = fetch_structure(items, settings, state, endpoint, timeout)
    return list(stmts.values()), list(quals.values()), struct


def fetch_labels(ids, labels, endpoint, timeout):
    missing = sorted(i for i in set(ids) if i and re.fullmatch(r"[PQ]\d+", i) and i not in labels)
    for k in range(0, len(missing), 80):
        chunk = missing[k:k + 80]
        try:
            res = RUNNER(endpoint, LABELS_QUERY.format(ids=" ".join("wd:" + i for i in chunk)), timeout)
        except Exception as err:  # labels are only cosmetic
            print(f"  (could not fetch labels: {err})")
            return
        for b in _bindings(res):
            i = eid(_val(b, "e"))
            if i:
                labels[i] = _val(b, "label")


def _cover(stmts, min_support, min_share, core):
    """Greedy set cover of statements by value classes."""
    n, remaining, chosen = len(stmts), list(stmts), []
    while remaining:
        counts = Counter(c for s in remaining for c in s["classes"])
        if not counts:
            break
        c, k = max(counts.items(), key=lambda kv: (kv[1], kv[0] in core, kv[0]))
        if k < min_support or k / n < min_share:
            break
        chosen.append((c, k))
        remaining = [s for s in remaining if c not in s["classes"]]
    return chosen, remaining


def _examples(stmts, m, with_qv=False):
    out = []
    for s in stmts[:m]:
        ex = {"item": s["item"], "value": s["value"]}
        if with_qv:
            ex["qualifier_value"] = s["qv"]
        out.append(ex)
    return out


def _cand(key, kind, cls, prop, qual, summary, evidence, **extra):
    key_str = json.dumps(key)
    c = {
        "id": hashlib.sha1(key_str.encode()).hexdigest()[:8],
        "key": key_str, "kind": kind, "status": "pending",
        "class": cls, "property": prop, "qualifier": qual,
        "summary": summary, "evidence": evidence,
    }
    c.update(extra)
    return c


def analyse_value_types(cls, stmts, doc, labels):
    s, names = doc["settings"], class_names(doc["settings"])
    ms, core = mining_settings(s), set(names)
    exclude = set(s.get("exclude_properties", []))
    by_prop = defaultdict(list)
    for st in stmts:
        if st["prop"] not in exclude:
            by_prop[st["prop"]].append(st)
    rules = [r for r in doc["rules"] if r.get("class") == cls and r.get("enabled", True)]
    cands = []
    for P, sts in sorted(by_prop.items()):
        n, n_items = len(sts), len({x["item"] for x in sts})
        vt = [r for r in rules if r["kind"] == "value_type" and r.get("property") == P]
        if any(r["kind"] in ("forbidden_value_class", "literal") and r.get("property") == P for r in rules):
            continue
        plabel = labels.get(P, P)
        if not vt:
            if n < ms["min_support"] or n_items < ms["min_items"]:
                continue
            chosen, uncovered = _cover(sts, ms["min_support"], ms["min_share"], core)
            if not chosen:
                continue
            allowed = [c for c, k in chosen if k >= ms["rare_below"]] or [chosen[0][0]]
            uncovered = [x for x in sts if not (x["classes"] & set(allowed))]
            rule = {
                "id": None, "class": cls, "kind": "value_type", "property": P, "mode": "statement",
                "allowed_classes": allowed, "value_in_community": False,
                "violation_type": f"{camel(plabel)}-wrongType",
                "detail": f"{plabel} value is not an instance of " + " or ".join(labels.get(c, c) for c in allowed),
                "description": f"`{plabel}` ({P}) value is not an instance of an allowed class (mined)",
            }
            covered = n - len(uncovered)
            summary = (f"NEW RULE for {names[cls]}: values of {lab(labels, P)} must be instances of "
                       + " or ".join(lab(labels, c) for c in allowed)
                       + f". Covers {covered} of {n} statements on {n_items} items; "
                       f"{len(uncovered)} statement(s) would become violations.")
            evidence = {
                "statements": n, "items": n_items,
                "classes": [{"class": c, "statements": k} for c, k in chosen],
                "uncovered": len(uncovered),
                "examples": _examples(sts, ms["max_examples"]),
                "uncovered_examples": _examples(uncovered, ms["max_examples"]),
            }
            cands.append(_cand(["new_value_type", cls, P], "new_rule", cls, P, None, summary, evidence,
                               proposed_rule=rule, values_field="allowed_classes", proposed_values=allowed))
        else:
            allowed = set().union(*(r["allowed_classes"] for r in vt))
            viol = [x for x in sts if not (x["classes"] & allowed)]
            per_class = defaultdict(list)
            for x in viol:
                for c in x["classes"]:
                    per_class[c].append(x)
            target = next((r for r in vt if r.get("mode") != "direct"), vt[0])
            for X, xs in sorted(per_class.items()):
                k, ki = len(xs), len({x["item"] for x in xs})
                if k < ms["min_support"] or ki < ms["min_items"]:
                    continue
                summary = (("[rare] " if k < ms["rare_below"] else "") +
                           f"EXTEND rule {target['id']}: also allow {lab(labels, X)} as value of "
                           f"{lab(labels, P)} on {names[cls]}. {k} statement(s) on {ki} items are "
                           f"currently violations only because of this class.")
                evidence = {"statements": k, "items": ki, "property_statements": n,
                            "examples": _examples(xs, ms["max_examples"])}
                cands.append(_cand(["extend_value_type", target["id"], X], "extend_rule", cls, P, None,
                                   summary, evidence, target_rule=target["id"],
                                   values_field="allowed_classes", proposed_values=[X]))
    return cands


def analyse_qualifiers(cls, quals, doc, labels):
    s, names = doc["settings"], class_names(doc["settings"])
    ms, core = mining_settings(s), set(names)
    exclude = set(s.get("exclude_properties", []))
    rules = [r for r in doc["rules"] if r.get("class") == cls and r.get("enabled", True)
             and r["kind"] == "qualifier_values"]
    groups = defaultdict(list)
    for q in quals:
        if q["prop"] not in exclude:
            groups[(q["prop"], q["qprop"])].append(q)
    cands = []
    for (P, Q), obs in sorted(groups.items()):
        rs = [r for r in rules if r.get("property") == P and r.get("qualifier") == Q]
        unmatched, ext = [], defaultdict(list)
        for o in obs:
            r = next((r for r in rs if not r.get("value_classes") or o["classes"] & set(r["value_classes"])), None)
            if r is None:
                unmatched.append(o)
            elif o["qv"] not in r.get("allowed_values", []):
                ext[(r["id"], o["qv"])].append(o)
        plabel, qlabel = labels.get(P, P), labels.get(Q, Q)

        for (rid, v), xs in sorted(ext.items()):
            k, ki = len(xs), len({x["item"] for x in xs})
            if k < ms["min_support"] or ki < ms["min_items"]:
                continue
            vtxt = lab(labels, v) if not xs[0]["literal"] else repr(v)
            summary = (("[rare] " if k < ms["rare_below"] else "") +
                       f"EXTEND rule {rid}: also allow {vtxt} as {lab(labels, Q)} qualifier on "
                       f"{lab(labels, P)} statements of {names[cls]}. Used {k} time(s) on {ki} items.")
            evidence = {"statements": k, "items": ki,
                        "examples": _examples(xs, ms["max_examples"], with_qv=True)}
            cands.append(_cand(["extend_qualifier_values", rid, v], "extend_rule", cls, P, Q, summary,
                               evidence, target_rule=rid, values_field="allowed_values", proposed_values=[v]))

        n, n_items = len(unmatched), len({x["item"] for x in unmatched})
        if n < ms["min_support"] or n_items < ms["min_items"]:
            continue
        literal = all(o["literal"] for o in unmatched)
        if not literal and any(o["literal"] for o in unmatched):
            continue
        counts = Counter(o["qv"] for o in unmatched)
        # free-text literals (names, labels in many languages) are not a closed value set:
        # require few distinct values that repeat
        if literal and (len(counts) > ms["max_literal_values"] or len(counts) > n / 2
                        or counts.most_common(1)[0][1] < ms["min_support"]):
            continue
        # literal qualifiers (e.g. ordinals): propose every observed value -- each one
        # is rare by nature; item values: only the frequent ones, rare ones are outliers
        allowed = [v for v, c in counts.most_common() if literal or c >= ms["rare_below"]] \
            or [v for v, _ in counts.most_common()]
        if not allowed:
            continue
        cond = []
        if all(o["classes"] & core for o in unmatched):
            cond = sorted({c for o in unmatched for c in o["classes"] & core})
        fmt = (lambda v: repr(v)) if literal else (lambda v: lab(labels, v))
        rule = {
            "id": None, "class": cls, "kind": "qualifier_values", "property": P, "qualifier": Q,
            "value_classes": cond, "allowed_values": allowed, "literal_values": literal,
            "violation_type": f"{camel(plabel)}-invalid{slug(qlabel)}",
            "detail": f"{plabel} {qlabel} qualifier is not an allowed value: ",
            "description": f"`{plabel}` ({P}) qualifier `{qlabel}` ({Q}) not in the allowed set (mined)",
        }
        outliers = [{"value": v, "count": c} for v, c in counts.most_common() if v not in allowed]
        summary = (f"NEW RULE for {names[cls]}: qualifier {lab(labels, Q)} on {lab(labels, P)}"
                   + (" (when the value is a " + " / ".join(lab(labels, c) for c in cond) + ")" if cond else "")
                   + " must be one of: " + ", ".join(fmt(v) for v in allowed)
                   + f". Seen {n} times on {n_items} items"
                   + (f"; {sum(o['count'] for o in outliers)} rarer value(s) would become violations." if outliers else "."))
        evidence = {
            "statements": n, "items": n_items,
            "values": [{"value": v, "count": c} for v, c in counts.most_common() if v in allowed],
            "outliers": outliers[:ms["max_examples"] * 2],
            "examples": _examples(unmatched, ms["max_examples"], with_qv=True),
        }
        cands.append(_cand(["new_qualifier_values", cls, P, Q, cond], "new_rule", cls, P, Q, summary, evidence,
                           proposed_rule=rule, values_field="allowed_values", proposed_values=allowed))
    return cands


def analyse_structure(cls, struct, doc, labels):
    """Proposals about which properties items have: required, at most one, P requires Q."""
    s, names = doc["settings"], class_names(doc["settings"])
    ms = mining_settings(s)
    excl = set(s.get("structure_exclude_properties", ["P31", "P1495"]))
    items, counts = struct["items"], struct["counts"]
    N = len(items)
    if not N:
        return []
    have = defaultdict(set)
    for it, cs in counts.items():
        for p in cs:
            have[p].add(it)
    rules = [r for r in doc["rules"] if r.get("class") == cls and r.get("enabled", True)]
    required = {r["property"] for r in rules if r["kind"] == "required_property"}
    max_ruled = {r["property"] for r in rules if r["kind"] == "max_count"}
    implied = {(r["property"], r["then_property"]) for r in rules if r["kind"] == "requires"}
    for r in rules:
        if r["kind"] == "co_occurrence":
            a, b = r["properties"]
            implied |= {(a, b), (b, a)}
    mx = ms["max_examples"]
    ex = lambda its, txt="": [{"item": i, "value": txt} for i in sorted(its)[:mx]]
    # properties on only a few items (e.g. external identifiers imported from Wikidata) would
    # produce one proposal per property and per pair -- skip them for "at most" and "requires"
    min_struct = max(ms["structure_min_items"], ms["structure_min_share"] * N)
    cands = []
    for P in sorted(have):
        if P in excl:
            continue
        hp, plabel = have[P], labels.get(P, P)
        share = len(hp) / N

        # 1. every item must have P (with value V if one value dominates)
        if share >= ms["required_min_share"] and P not in required:
            dist = sorted(struct["values"].get(P, {}).items(), key=lambda kv: -len(kv[1]))
            req = [dist[0][0]] if dist and len(dist[0][1]) / len(hp) >= ms["dominant_value_share"] else []
            missing = set(items) - hp
            wrong = (hp - dist[0][1]) if req else set()
            vtxt = f" with value {lab(labels, req[0])}" if req else ""
            rule = {"id": None, "class": cls, "kind": "required_property", "property": P, "required_values": req,
                    "violation_type": f"{camel(plabel)}-missing",
                    "detail": f"item has no {plabel} statement" + (f" with value {labels.get(req[0], req[0])}" if req else ""),
                    "description": f"every item must have `{plabel}` ({P}){vtxt} (mined)"}
            summary = (f"NEW RULE for {names[cls]}: every item must have {lab(labels, P)}{vtxt}. "
                       f"Present on {len(hp)} of {N} items; {len(missing) + len(wrong)} item(s) would become violations.")
            evidence = {"text": f"{len(hp)} of {N} items have it; {len(missing)} missing"
                                + (f", {len(wrong)} with another value" if req else ""),
                        "statements": len(hp), "items": N,
                        "values": [{"value": v, "count": len(i)} for v, i in dist[:8]],
                        "examples": ex(hp), "uncovered_examples": ex(missing, "(missing)") + ex(wrong, "(other value)")}
            cands.append(_cand(["new_required", cls, P], "new_rule", cls, P, None, summary, evidence,
                               proposed_rule=rule, values_field="required_values", proposed_values=req))

        # 2. at most one P per item
        multi = {it for it in hp if counts[it][P] > 1}
        if (P not in max_ruled and len(hp) >= max(ms["min_items"], min_struct)
                and (len(hp) - len(multi)) / len(hp) >= ms["max_one_min_share"]):
            hist = Counter(counts[it][P] for it in hp)
            rule = {"id": None, "class": cls, "kind": "max_count", "property": P, "max": 1,
                    "violation_type": f"{camel(plabel)}-tooMany",
                    "detail": f"more {plabel} statements than allowed; found: ",
                    "description": f"at most one `{plabel}` ({P}) statement per item (mined)"}
            summary = ((("[rare] " if len(hp) < ms["rare_below"] else "")) +
                       f"NEW RULE for {names[cls]}: at most one {lab(labels, P)} statement per item. "
                       f"{len(hp) - len(multi)} of {len(hp)} items with it have exactly one; "
                       f"{len(multi)} item(s) would become violations.")
            evidence = {"text": "statements per item: " + ", ".join(f"{k}x on {v} items" for k, v in sorted(hist.items())),
                        "statements": sum(counts[it][P] for it in hp), "items": len(hp),
                        "values": [{"value": f"{k} statement(s)", "count": v} for k, v in sorted(hist.items())],
                        "examples": ex(hp - multi), "uncovered_examples": ex(multi, "(several)")}
            cands.append(_cand(["new_max_count", cls, P], "new_rule", cls, P, None, summary, evidence,
                               proposed_rule=rule, values_field="max", proposed_values=["1"], values_literal=True))

        # 3. items with P must also have Q
        if len(hp) < max(ms["requires_min_items"], min_struct) or share >= ms["requires_max_then_share"]:
            continue  # P on (almost) every item: "P requires Q" would just be "Q required"
        for Q in sorted(have):
            if Q == P or Q in excl or Q in required or (P, Q) in implied:
                continue
            if len(have[Q]) / N >= ms["requires_max_then_share"]:
                continue  # Q is on almost every item: a 'required' rule fits better
            both = hp & have[Q]
            if len(both) / len(hp) < ms["requires_min_confidence"]:
                continue
            qlabel = labels.get(Q, Q)
            lacking = hp - have[Q]
            rule = {"id": None, "class": cls, "kind": "requires", "property": P, "then_property": Q,
                    "violation_type": f"{camel(plabel)}-without-{camel(qlabel)}",
                    "detail": f"item has {plabel} but no {qlabel}",
                    "description": f"items with `{plabel}` ({P}) must also have `{qlabel}` ({Q}) (mined)"}
            summary = (f"NEW RULE for {names[cls]}: items with {lab(labels, P)} must also have {lab(labels, Q)}. "
                       f"{len(both)} of {len(hp)} items with {plabel} have it; "
                       f"{len(lacking)} item(s) would become violations.")
            evidence = {"text": f"{len(both)} of {len(hp)} items with {P} also have {Q}",
                        "statements": len(both), "items": len(hp),
                        "examples": ex(both), "uncovered_examples": ex(lacking, f"(no {Q})")}
            cands.append(_cand(["new_requires", cls, P, Q], "new_rule", cls, P, None, summary, evidence,
                               proposed_rule=rule, values_field="then_property", proposed_values=[Q],
                               values_literal=True))
    return cands


def merge_candidates(cdoc, new, recheck_rejected=False, mined_classes=None):
    """Merge new proposals. Pending proposals of the mined classes that were not found again
    (e.g. after changing thresholds) are removed; decided and deferred ones are always kept."""
    if mined_classes:
        found = {c["key"] for c in new}
        before = len(cdoc["candidates"])
        cdoc["candidates"] = [c for c in cdoc["candidates"] if not (
            c["class"] in mined_classes and c["status"] == "pending" and c["key"] not in found)]
        dropped = before - len(cdoc["candidates"])
        if dropped:
            print(f"  removed {dropped} pending proposal(s) that were not found again")
    idx = {c["key"]: c for c in cdoc["candidates"]}
    for c in cdoc["candidates"]:
        if c["status"] in ("pending", "deferred"):
            c["still_observed"] = False
    added = updated = 0
    for c in new:
        old = idx.get(c["key"])
        if old is None:
            c.update(first_seen=today(), last_seen=today(), still_observed=True)
            cdoc["candidates"].append(c)
            idx[c["key"]] = c
            added += 1
        elif old["status"] in ("pending", "deferred") or (recheck_rejected and old["status"] == "rejected"):
            keep = {k: old[k] for k in ("first_seen", "reviewer", "decided_on", "note") if k in old}
            status = "pending" if old["status"] == "rejected" else old["status"]
            old.clear()
            old.update(c)
            old.update(keep)
            old.update(status=status, last_seen=today(), still_observed=True)
            updated += 1
    return added, updated


def mine_classes(ws, doc, classes, endpoint, timeout, batch=200, recheck_rejected=False):
    """Mine the given classes (list of class dicts) and merge candidates into candidates.json."""
    s = doc["settings"]
    labels = ws.load_labels(s)
    data = {}
    for c in classes:
        print(f"Mining {c['name']} ({c['qid']}) ...", flush=True)
        try:
            stmts, quals, struct = fetch_class(c["qid"], s, endpoint, timeout, batch,
                                               set(s.get("exclude_properties", [])))
        except (urllib.error.URLError, json.JSONDecodeError, TimeoutError) as err:
            print(f"  ERROR: {err} -- skipped")
            continue
        print(f"  {len(stmts)} item-valued statements, {len(quals)} qualifier values")
        data[c["qid"]] = (stmts, quals, struct)
    ids = set()
    for stmts, quals, struct in data.values():
        ids |= {p for cs in struct["counts"].values() for p in cs}
        ids |= {v for dist in struct["values"].values() for v in dist}
        for x in stmts:
            ids |= {x["prop"]} | x["classes"]
        for x in quals:
            ids |= {x["prop"], x["qprop"]} | x["classes"] | ({x["qv"]} if not x["literal"] else set())
    fetch_labels(ids, labels, endpoint, timeout)
    ws.save_labels(labels)
    new = []
    for cls, (stmts, quals, struct) in data.items():
        new += analyse_value_types(cls, stmts, doc, labels)
        new += analyse_qualifiers(cls, quals, doc, labels)
        new += analyse_structure(cls, struct, doc, labels)
    cdoc = ws.load_candidates()
    added, updated = merge_candidates(cdoc, new, recheck_rejected, set(data))
    ws.save_candidates(cdoc)
    # profile: statements per property, for the coverage metric in the report
    log = load_json(ws.log_path, {"runs": []})
    for cls, (_, _, struct) in data.items():
        props = Counter()
        for cs in struct["counts"].values():
            props.update(cs)
        log["runs"].append({"time": dt.datetime.now().isoformat(timespec="seconds"), "class": cls,
                            "phase": "profile", "items": len(struct["items"]), "properties": dict(props)})
    save_json(ws.log_path, log)
    return set(data), len(new), added, updated


def cmd_mine(args, ws):
    doc = ws.load_rules()
    s = doc["settings"]
    classes = resolve_classes(s, args.cls)
    _, n, added, updated = mine_classes(ws, doc, classes, args.endpoint or s["endpoint"], args.timeout,
                                        args.batch, args.recheck_rejected)
    pending = sum(c["status"] == "pending" for c in ws.load_candidates()["candidates"])
    print(f"\n{n} candidate(s) found: {added} new, {updated} updated. "
          f"{pending} pending review in {ws.cand_path}")


# --------------------------------------------------------------------------
# 3. review: expert decisions
# --------------------------------------------------------------------------

def _parse_values(text, literal):
    vals = [v for v in re.split(r"[,;\s]+", text.strip()) if v]
    if not literal:
        bad = [v for v in vals if not re.fullmatch(r"Q\d+", v)]
        if bad:
            raise ValueError(f"not QIDs: {', '.join(bad)}")
    return vals


def _is_literal(cand):
    if cand.get("values_literal"):
        return True
    if cand["kind"] == "new_rule":
        return bool(cand["proposed_rule"].get("literal_values"))
    return not all(re.fullmatch(r"Q\d+", str(v)) for v in cand["proposed_values"])


def apply_decision(doc, cand, decision, reviewer, note="", values=None):
    """decision: approve | reject | defer. values: optional edited value list."""
    cand.update(reviewer=reviewer, decided_on=today(), note=note or cand.get("note", ""))
    if decision in ("reject", "defer"):
        cand["status"] = "rejected" if decision == "reject" else "deferred"
        return None
    if decision != "approve":
        raise ValueError(decision)
    vals = list(values) if values else list(cand["proposed_values"])
    if cand["kind"] == "new_rule":
        old_rule = next((r for r in doc["rules"] if r.get("candidate_id") == cand["id"]), None)
        if old_rule is not None:  # approved before, withdrawn, now approved again
            old_rule[cand["values_field"]] = vals
            if cand["values_field"] == "max":
                old_rule["max"] = int(vals[0])
            elif cand["values_field"] == "then_property":
                old_rule["then_property"] = vals[0]
            old_rule["enabled"] = True
            old_rule.setdefault("history", []).append(
                {"date": today(), "reviewer": reviewer, "action": "re-enabled", "values": vals,
                 "candidate_id": cand["id"], "note": note})
            cand.update(status="approved", applied_to_rule=old_rule["id"], approved_values=vals)
            return old_rule["id"]
        rule = json.loads(json.dumps(cand["proposed_rule"]))
        rule[cand["values_field"]] = vals
        if cand["values_field"] == "max":
            rule["max"] = int(vals[0])
        elif cand["values_field"] == "then_property":
            rule["then_property"] = vals[0]
        if rule["kind"] == "value_type" and values:
            rule["detail"] = rule["detail"].split(" value is not an instance of ")[0] + \
                " value is not an instance of an allowed class"
        names = class_names(doc["settings"])
        used = {r["id"] for r in doc["rules"]}
        rule = normalise_rule(rule, names.get(rule["class"], rule["class"]), used, origin="mined")
        rule.update(approved_by=reviewer, approved_on=today(), candidate_id=cand["id"], note=note)
        doc["rules"].append(rule)
        rid = rule["id"]
    else:
        rule = next((r for r in doc["rules"] if r["id"] == cand["target_rule"]), None)
        if rule is None:
            raise ValueError(f"target rule {cand['target_rule']} no longer exists")
        field = cand["values_field"]
        added = [v for v in vals if v not in rule.get(field, [])]
        rule.setdefault(field, []).extend(added)
        rule.setdefault("history", []).append(
            {"date": today(), "reviewer": reviewer, "added": added, "field": field,
             "candidate_id": cand["id"], "note": note})
        rid = rule["id"]
    cand.update(status="approved", applied_to_rule=rid, approved_values=vals)
    return rid


def undo_approval(doc, cand, reviewer, note=""):
    """Withdraw an earlier approval: disable the mined rule, or remove the values an
    extension added. The rule history keeps a record of both steps."""
    if cand["kind"] == "new_rule":
        rule = next((r for r in doc["rules"] if r.get("candidate_id") == cand["id"]), None)
        if rule is not None:
            rule["enabled"] = False
            rule.setdefault("history", []).append(
                {"date": today(), "reviewer": reviewer, "action": "disabled",
                 "candidate_id": cand["id"], "note": note})
    else:
        rule = next((r for r in doc["rules"] if r["id"] == cand.get("target_rule")), None)
        if rule is not None:
            field = cand["values_field"]
            added = [v for h in rule.get("history", []) if h.get("candidate_id") == cand["id"]
                     for v in h.get("added", [])]
            rule[field] = [v for v in rule.get(field, []) if v not in added]
            rule.setdefault("history", []).append(
                {"date": today(), "reviewer": reviewer, "removed": added, "field": field,
                 "candidate_id": cand["id"], "note": note})
    cand["status"] = "pending"


STATUS_OF = {"approve": "approved", "reject": "rejected", "defer": "deferred"}
DECISION_OF = {v: k for k, v in STATUS_OF.items()}


def set_decision(doc, cand, decision, reviewer, note="", values=None):
    """Apply a decision, also when it changes an earlier one. Returns 'unchanged' or the new status."""
    old = cand["status"]
    new = STATUS_OF[decision]
    vals = [str(v) for v in values] if values else None
    if old == new:
        same_vals = new != "approved" or vals is None or vals == [str(v) for v in cand.get("approved_values", [])]
        if same_vals:
            if note and note != cand.get("note"):
                cand["note"] = note
            return "unchanged"
    if old == "approved":
        undo_approval(doc, cand, reviewer, note)
    apply_decision(doc, cand, decision, reviewer, note, vals)
    return cand["status"] if old in ("pending", "deferred") or old == new else f"{old} -> {cand['status']}"


def _print_candidate(c, labels, i, n):
    print("\n" + "=" * 78)
    print(f"[{i}/{n}] candidate {c['id']}  ({c['kind'].replace('_', ' ')}, status {c['status']})")
    print("-" * 78)
    print(c["summary"])
    ev = c["evidence"]
    for k in ("classes", "values"):
        if ev.get(k):
            print(f"  {k}:")
            for e in ev[k]:
                v = e.get("class", e.get("value"))
                shown = lab(labels, v) if QID_RE.fullmatch(str(v)) else repr(v)
                print(f"    {shown:50s} {e.get('statements', e.get('count'))}")
    if ev.get("outliers"):
        print("  rarer values (would be violations): " +
              ", ".join((lab(labels, o['value']) if QID_RE.fullmatch(str(o['value'])) else repr(o['value'])) + f" ×{o['count']}"
                        for o in ev["outliers"]))
    for title, key in (("examples", "examples"), ("would-be violations", "uncovered_examples")):
        if ev.get(key):
            print(f"  {title}:")
            for e in ev[key]:
                extra = f"  [{e['qualifier_value']}]" if "qualifier_value" in e else ""
                print(f"    {ITEM_URL.format(e['item'])}  ->  {lab(labels, e['value'])}{extra}")
    if c.get("still_observed") is False:
        print("  NOTE: not observed in the latest mining run.")


def cmd_review(args, ws):
    doc, cdoc = ws.load_rules(), ws.load_candidates()
    labels = ws.load_labels(doc["settings"])
    states = ("pending", "deferred") if args.include_deferred else ("pending",)
    todo = [c for c in cdoc["candidates"] if c["status"] in states]
    if not todo:
        print("Nothing to review.")
        return
    reviewer = args.reviewer or input("Reviewer name: ").strip() or "unknown"
    for i, c in enumerate(todo, 1):
        _print_candidate(c, labels, i, len(todo))
        while True:
            ans = input("\n[a]pprove  [e]dit values + approve  [r]eject  [d]efer  [s]kip  [q]uit > ").strip().lower()
            if ans in ("a", "e", "r", "d", "s", "q"):
                break
        if ans == "q":
            break
        if ans == "s":
            continue
        values = None
        if ans == "e":
            literal = _is_literal(c)
            while True:
                txt = input(f"Values (space separated) [{' '.join(map(str, c['proposed_values']))}]: ")
                if not txt.strip():
                    break
                try:
                    values = _parse_values(txt, literal)
                    break
                except ValueError as err:
                    print(f"  {err}")
        r = input("Reason [i]ntended / [d]ata-error / i[r]relevant / [u]nsure (optional): ").strip().lower()
        reason = {"i": "INTENDED", "d": "DATA-ERROR", "r": "IRRELEVANT", "u": "UNSURE"}.get(r[:1], "")
        note = input("Note (optional): ").strip()
        decision = {"a": "approve", "e": "approve", "r": "reject", "d": "defer"}[ans]
        if reason:
            c["reason"] = reason
        try:
            rid = apply_decision(doc, c, decision, reviewer, note, values)
        except ValueError as err:
            print(f"  could not apply: {err}")
            continue
        ws.save_rules(doc)
        ws.save_candidates(cdoc)
        print(f"  -> {c['status']}" + (f", rule {rid}" if rid else ""))
    print("\nDone. Run 'build' to regenerate the validation queries.")


REASONS = ["INTENDED", "DATA-ERROR", "IRRELEVANT", "UNSURE"]
PROPOSAL_TYPES = {
    "new_value_type": "new: value type", "extend_value_type": "extend: value type",
    "new_qualifier_values": "new: qualifier values", "extend_qualifier_values": "extend: qualifier values",
    "new_required": "new: required property", "new_max_count": "new: at most N", "new_requires": "new: requires",
}


def proposal_type(cand):
    return PROPOSAL_TYPES.get(json.loads(cand["key"])[0], cand["kind"])


REVIEW_COLUMNS = ["id", "decision", "reason", "values", "note", "reviewer", "summary", "evidence",
                  "type", "class", "property", "qualifier", "kind", "status", "examples"]
REVIEW_WIDTHS = {"id": 10, "decision": 11, "reason": 13, "values": 22, "note": 28, "reviewer": 12, "summary": 80,
                 "evidence": 26, "type": 20, "class": 22, "property": 24, "qualifier": 22, "kind": 12,
                 "status": 10, "examples": 60}
REVIEW_CHOICES = {"decision": ["approve", "reject", "defer"], "reason": REASONS}


def _col_letter(i):
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def write_xlsx(path, columns, rows, widths=None, choices=None, name="data", extra_sheets=()):
    """Minimal .xlsx writer (stdlib only): bold frozen header, wrapped text, filter, drop-down
    lists for the columns given in choices {column: [values]}. extra_sheets: further sheets as
    dicts with keys name, columns, rows and optionally widths, choices."""
    sheets = [{"name": name, "columns": columns, "rows": rows, "widths": widths or {}, "choices": choices or {}}]
    sheets += [{"widths": {}, "choices": {}, **x} for x in extra_sheets]

    def cell(ref, text, style):
        if isinstance(text, (int, float)) and not isinstance(text, bool):
            return f'<c r="{ref}" s="{style}"><v>{text}</v></c>'
        return (f'<c r="{ref}" t="inlineStr" s="{style}"><is><t xml:space="preserve">'
                f'{xml_escape(str(text))}</t></is></c>')

    def sheet_xml(sh):
        cols_, rows_ = sh["columns"], sh["rows"]
        xml_rows = ['<row r="1">' + "".join(cell(f"{_col_letter(j)}1", c, 1) for j, c in enumerate(cols_)) + "</row>"]
        for i, r in enumerate(rows_, 2):
            xml_rows.append(f'<row r="{i}">' + "".join(
                cell(f"{_col_letter(j)}{i}", r.get(c, ""), 3 if c in sh["choices"] else 2)
                for j, c in enumerate(cols_)) + "</row>")
        last = f"{_col_letter(len(cols_) - 1)}{len(rows_) + 1}"
        cols = "".join(f'<col min="{j+1}" max="{j+1}" width="{sh["widths"].get(c, 15)}" customWidth="1"/>'
                       for j, c in enumerate(cols_))
        dv = ""
        items = []
        for c, vals in sh["choices"].items():
            if c in cols_ and rows_:
                L = _col_letter(cols_.index(c))
                items.append(f'<dataValidation type="list" allowBlank="1" showErrorMessage="1" sqref="{L}2:{L}{len(rows_)+1}">'
                             f'<formula1>"{",".join(vals)}"</formula1></dataValidation>')
        if items:
            dv = f'<dataValidations count="{len(items)}">' + "".join(items) + "</dataValidations>"
        return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
                '</sheetView></sheetViews><sheetFormatPr defaultRowHeight="15"/>'
                f'<cols>{cols}</cols><sheetData>{"".join(xml_rows)}</sheetData>'
                f'<autoFilter ref="A1:{last}"/>{dv}</worksheet>')

    styles = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
              '<fonts count="2"><font><sz val="11"/><name val="Calibri"/><family val="2"/></font>'
              '<font><b/><sz val="11"/><name val="Calibri"/><family val="2"/></font></fonts>'
              '<fills count="4"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
              '<fill><patternFill patternType="solid"><fgColor rgb="FFD9E1F2"/><bgColor indexed="64"/></patternFill></fill>'
              '<fill><patternFill patternType="solid"><fgColor rgb="FFFFF2CC"/><bgColor indexed="64"/></patternFill></fill></fills>'
              '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
              '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
              '<cellXfs count="4">'
              '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
              '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1">'
              '<alignment vertical="top" wrapText="1"/></xf>'
              '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1">'
              '<alignment vertical="top" wrapText="1"/></xf>'
              '<xf numFmtId="0" fontId="0" fillId="3" borderId="0" xfId="0" applyFill="1" applyAlignment="1">'
              '<alignment vertical="top" wrapText="1"/></xf>'
              '</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
              '</styleSheet>')
    n = len(sheets)
    names = [re.sub(r"[\[\]:*?/\\]", " ", sh["name"])[:31] for sh in sheets]
    files = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            + "".join(f'<Override PartName="/xl/worksheets/sheet{k}.xml" '
                      'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                      for k in range(1, n + 1)) +
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            '</Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            '</Relationships>',
        "xl/workbook.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
            + "".join(f'<sheet name="{xml_escape(nm)}" sheetId="{k}" r:id="rId{k}"/>' for k, nm in enumerate(names, 1))
            + '</sheets><definedNames>'
            + "".join(f'<definedName name="_xlnm._FilterDatabase" localSheetId="{k}" hidden="1">'
                      f"'{xml_escape(nm)}'!$A$1:${_col_letter(len(sh['columns']) - 1)}${len(sh['rows']) + 1}</definedName>"
                      for k, (nm, sh) in enumerate(zip(names, sheets)))
            + '</definedNames></workbook>',
        "xl/_rels/workbook.xml.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(f'<Relationship Id="rId{k}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{k}.xml"/>'
                      for k in range(1, n + 1))
            + f'<Relationship Id="rId{n + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            '</Relationships>',
        "xl/styles.xml": styles,
    }
    for k, sh in enumerate(sheets, 1):
        files[f"xl/worksheets/sheet{k}.xml"] = sheet_xml(sh)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for fname, data in files.items():
            z.writestr(fname, data)


def read_xlsx(path):
    """Rows of the first worksheet as dicts keyed by the header row (stdlib only)."""
    import xml.etree.ElementTree as ET
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
          "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
                shared.append("".join(t.text or "" for t in si.iter("{%s}t" % ns["m"])))
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rid = wb.find("m:sheets/m:sheet", ns).get("{%s}id" % ns["r"])
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        target = next(r.get("Target") for r in rels if r.get("Id") == rid)
        target = target.lstrip("/")
        sheet = ET.fromstring(z.read(target if target.startswith("xl/") else "xl/" + target))
    table = []
    for row in sheet.iter("{%s}row" % ns["m"]):
        vals = {}
        for c in row.findall("m:c", ns):
            col = re.match(r"[A-Z]+", c.get("r")).group(0)
            idx = 0
            for ch in col:
                idx = idx * 26 + ord(ch) - 64
            t = c.get("t")
            if t == "inlineStr":
                v = "".join(x.text or "" for x in c.iter("{%s}t" % ns["m"]))
            else:
                ve = c.find("m:v", ns)
                v = "" if ve is None else (ve.text or "")
                if t == "s" and v:
                    v = shared[int(v)]
            vals[idx - 1] = v
        if vals:
            table.append([vals.get(i, "") for i in range(max(vals) + 1)])
    if not table:
        return []
    header = table[0]
    return [{h: (r[i] if i < len(r) else "") for i, h in enumerate(header)} for r in table[1:]]


def review_rows(cands, labels):
    rows = []
    order = {"pending": 0, "deferred": 1, "approved": 2, "rejected": 3}
    for c in sorted(cands, key=lambda c: (order.get(c["status"], 9), c["class"], c["property"] or "")):
        ev = c["evidence"]
        evtxt = ev.get("text") or f"{ev.get('statements')} statements on {ev.get('items')} items"
        if ev.get("uncovered"):
            evtxt += f"; {ev['uncovered']} would become violations"
        exs = ev.get("uncovered_examples", []) + ev.get("examples", [])
        vals = c.get("approved_values") if c["status"] == "approved" else c["proposed_values"]
        rows.append({
            "id": c["id"], "status": c["status"], "kind": c["kind"],
            "class": lab(labels, c["class"]), "property": lab(labels, c["property"]),
            "qualifier": lab(labels, c.get("qualifier")), "summary": c["summary"], "evidence": evtxt,
            "examples": "\n".join(ITEM_URL.format(e["item"]) for e in exs),
            "decision": DECISION_OF.get(c["status"], ""), "values": " ".join(map(str, vals)),
            "reviewer": c.get("reviewer", ""), "note": c.get("note", ""),
            "reason": c.get("reason", ""), "type": proposal_type(c),
        })
    return rows


def write_review(path, rows, delimiter=","):
    if path.lower().endswith(".xlsx"):
        write_xlsx(path, REVIEW_COLUMNS, rows, REVIEW_WIDTHS, REVIEW_CHOICES, name="review")
    else:
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=REVIEW_COLUMNS, delimiter=delimiter)
            w.writeheader()
            w.writerows(rows)


def read_review(path):
    if path.lower().endswith(".xlsx"):
        return read_xlsx(path)
    with open(path, newline="", encoding="utf-8-sig") as f:
        header = f.readline()
        f.seek(0)
        delim = max(",;\t", key=header.count)  # header has no quoted fields
        return list(csv.DictReader(f, delimiter=delim))


DECISION_WORDS = {"a": "approve", "approve": "approve", "approved": "approve", "y": "approve", "yes": "approve",
                  "r": "reject", "reject": "reject", "rejected": "reject", "n": "reject", "no": "reject",
                  "d": "defer", "defer": "defer", "deferred": "defer"}


def _row_decision(row, cand):
    """(decision, values) requested by a review row, or (None, None) if the row asks for nothing."""
    dec = DECISION_WORDS.get((row.get("decision") or "").strip().lower())
    if not dec:
        return None, None
    values = None
    txt = (row.get("values") or "").strip()
    if dec == "approve" and txt:
        parsed = _parse_values(txt, _is_literal(cand))
        current = cand.get("approved_values") if cand["status"] == "approved" else cand["proposed_values"]
        if parsed != [str(v) for v in current]:
            values = parsed
    return dec, values


def unapplied_rows(rows, cdoc):
    """Rows whose decision differs from what is stored -- i.e. not imported yet."""
    by_id = {c["id"]: c for c in cdoc["candidates"]}
    out = []
    for row in rows:
        c = by_id.get((row.get("id") or "").strip())
        if c is None:
            continue
        try:
            dec, values = _row_decision(row, c)
        except ValueError:
            out.append(row)
            continue
        reason = _row_reason(row)
        if (dec and (STATUS_OF[dec] != c["status"] or values)) or (reason and reason != c.get("reason", "")):
            out.append(row)
    return out


def _row_reason(row):
    r = (row.get("reason") or "").strip().upper().replace(" ", "-").replace("_", "-")
    if not r:
        return ""
    for code in REASONS:
        if r == code or code.startswith(r):
            return code
    return "?" + r


def import_rows(doc, cdoc, rows, default_reviewer=None):
    by_id = {c["id"]: c for c in cdoc["candidates"]}
    done = Counter()
    for row in rows:
        c = by_id.get((row.get("id") or "").strip())
        if c is None:
            if (row.get("decision") or "").strip():
                print(f"  unknown candidate id {row.get('id')!r} -- skipped "
                      "(was the file exported from another folder?)")
            continue
        try:
            dec, values = _row_decision(row, c)
        except ValueError as err:
            print(f"  {c['id']}: {err} -- skipped")
            continue
        reason = _row_reason(row)
        if reason.startswith("?"):
            print(f"  {c['id']}: unknown reason {reason[1:]!r} (use {', '.join(REASONS)}) -- reason ignored")
            reason = ""
        if not dec:
            if reason and reason != c.get("reason"):
                c["reason"] = reason
                done["reason only"] += 1
            continue
        reviewer = (row.get("reviewer") or "").strip() or default_reviewer or "unknown"
        try:
            result = set_decision(doc, c, dec, reviewer, (row.get("note") or "").strip(), values)
        except ValueError as err:
            print(f"  {c['id']}: could not apply -- {err}")
            continue
        if reason and reason != c.get("reason"):
            c["reason"] = reason
            if result == "unchanged":
                result = "reason updated"
        done[result] += 1
        if "->" in result:
            print(f"  {c['id']}: changed {result}")
    return done


def _done_text(done):
    return ", ".join(f"{v} {k}" for k, v in sorted(done.items())) or "nothing"


def cmd_export_review(args, ws):
    doc, cdoc = ws.load_rules(), ws.load_candidates()
    labels = ws.load_labels(doc["settings"])
    rows = review_rows([c for c in cdoc["candidates"] if c["status"] in args.status], labels)
    write_review(args.file, rows, args.delimiter)
    print(f"Wrote {len(rows)} candidate(s) to {args.file}. "
          "Fill in 'decision' (approve / reject / defer), optionally edit 'values', then run import-review.")


def cmd_import_review(args, ws):
    doc, cdoc = ws.load_rules(), ws.load_candidates()
    done = import_rows(doc, cdoc, read_review(args.file), args.reviewer)
    ws.save_rules(doc)
    ws.save_candidates(cdoc)
    print("Applied: " + _done_text(done) + ". Run 'build' to regenerate the validation queries.")


def cmd_status(args, ws):
    doc, cdoc = ws.load_rules(), ws.load_candidates()
    rules = doc["rules"]
    print(f"Rules: {len(rules)} ({sum(not r.get('enabled', True) for r in rules)} disabled)")
    for (o, k), v in sorted(Counter((r.get("origin"), r["kind"]) for r in rules).items()):
        print(f"  {o:8s} {k:24s} {v}")
    ext = sum(len(r.get("history", [])) for r in rules)
    print(f"  extensions applied to rules: {ext}")
    print(f"Candidates: {len(cdoc['candidates'])}")
    for k, v in sorted(Counter(c["status"] for c in cdoc["candidates"]).items()):
        print(f"  {k:10s} {v}")


# --------------------------------------------------------------------------
# workflow: prepare -> (expert edits review.xlsx) -> apply -> report
# --------------------------------------------------------------------------

def folder_name(name):
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def resolve_classes(settings, specs):
    """Class dicts for QIDs, names or folder names; all classes if specs is empty."""
    if not specs:
        return list(settings["classes"])
    out = []
    for spec in specs:
        key = spec.strip().lower()
        match = next((c for c in settings["classes"]
                      if key in (c["qid"].lower(), c["name"].lower(), folder_name(c["name"]))), None)
        if match is None:
            names = ", ".join(f"{c['qid']} ({folder_name(c['name'])})" for c in settings["classes"])
            sys.exit(f"Unknown class {spec!r}. Use one of: {names}")
        if match not in out:
            out.append(match)
    return out


def collect_violations(queries, endpoint, timeout):
    rows, errors = [], []
    for name, q in queries:
        try:
            for r in extract_rows(_query(endpoint, q, timeout)):
                rows.append({"query": name, **r})
        except (urllib.error.URLError, json.JSONDecodeError, TimeoutError) as err:
            errors.append(f"{name}: {err}")
    return rows, errors


VIOLATION_COLUMNS = ["query", "violationType", "itemLabel", "item", "relatedValueLabel", "relatedValue", "detail"]
VIOLATION_WIDTHS = {"query": 20, "violationType": 30, "itemLabel": 35, "item": 45, "relatedValueLabel": 35, "relatedValue": 45,
                    "detail": 70}


def snapshot(ws, doc, cls, phase, endpoint, timeout, sink=None):
    """Validate one class with the current rules, write <folder>/<phase>.xlsx, log the count.
    If `sink` is a list, the violation rows are also appended to it."""
    queries = build_queries(doc, {cls["qid"]})
    rows, errors = collect_violations(queries, endpoint, timeout)
    if sink is not None:
        sink.extend(rows)
    folder = ws.class_dir(cls["name"])
    path = os.path.join(folder, f"{phase}.xlsx")
    _write_or_explain(path, lambda: write_xlsx(
        path, VIOLATION_COLUMNS, rows, VIOLATION_WIDTHS))
    log = load_json(ws.log_path, {"runs": []})
    n_rules = sum(1 for r in doc["rules"] if r.get("class") == cls["qid"] and r.get("enabled", True))
    log["runs"].append({"time": dt.datetime.now().isoformat(timespec="seconds"), "class": cls["qid"],
                        "phase": phase, "violations": len(rows), "rules": n_rules, "errors": errors})
    save_json(ws.log_path, log)
    by_type = Counter(r["violationType"] for r in rows)
    print(f"  {phase}: {len(rows)} violation(s) with {n_rules} rules -> {path}")
    for t, n in by_type.most_common(5):
        print(f"      {n:5d}  {t}")
    for e in errors:
        print(f"  ERROR {e}")
    return len(rows)


def _write_or_explain(path, write):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    try:
        write()
    except PermissionError:
        sys.exit(f"Cannot write {path} -- is it open in Excel? Close it and run the command again.")


def cmd_prepare(args, ws):
    """mine -> review.xlsx (all candidates of the class, decisions prefilled) -> before.xlsx"""
    doc = ws.load_rules()
    s = doc["settings"]
    endpoint = args.endpoint or s["endpoint"]
    classes = resolve_classes(s, args.cls)
    # do not overwrite review files that contain decisions not imported yet
    cdoc = ws.load_candidates()
    for c in classes:
        path = ws.review_path(c["name"])
        if os.path.exists(path) and not args.force:
            try:
                pending = unapplied_rows(read_review(path), cdoc)
            except PermissionError:
                sys.exit(f"Cannot read {path} -- is it open in Excel? Close it first.")
            if pending:
                sys.exit(f"{path} has {len(pending)} decision(s) that were not applied yet.\n"
                         f"Run:  py mmdb_rules.py apply --class {folder_name(c['name'])}\n"
                         "(or add --force to overwrite the file).")
    mined, *_ = mine_classes(ws, doc, classes, endpoint, args.timeout, args.batch)
    cdoc = ws.load_candidates()
    labels = ws.load_labels(s)
    print()
    for c in classes:
        if c["qid"] not in mined:
            print(f"{c['name']}: mining failed -- review file not updated")
            continue
        cands = [x for x in cdoc["candidates"] if x["class"] == c["qid"]]
        path = ws.review_path(c["name"])
        _write_or_explain(path, lambda: write_review(path, review_rows(cands, labels)))
        if args.second_copy:
            second = os.path.join(ws.class_dir(c["name"]), "review_second.xlsx")
            if os.path.exists(second) and any((r.get("decision") or "").strip() for r in read_review(second)):
                print(f"  {second} already has decisions -- kept")
            else:
                blank = [{**r, "decision": "", "reason": "", "note": "", "reviewer": ""}
                         for r in review_rows(cands, labels)]
                _write_or_explain(second, lambda: write_review(second, blank))
                print(f"  blank copy for a second reviewer -> {second}")
        st = Counter(x["status"] for x in cands)
        print(f"{c['name']}: {st.get('pending', 0)} to decide, {st.get('deferred', 0)} deferred, "
              f"{st.get('approved', 0)} approved, {st.get('rejected', 0)} rejected -> {path}")
        if not args.no_validate:
            snapshot(ws, doc, c, "before", endpoint, args.timeout)
            initial = load_json(ws.initial_path)
            if initial:
                snapshot(ws, initial, c, "initial", endpoint, args.timeout)
    print("\nNext: fill in the 'decision' column in each review.xlsx (you can also change earlier "
          "decisions there), save, close Excel, then run 'apply' with the same --class options.")


def cmd_apply(args, ws):
    """import review.xlsx -> build -> after.xlsx -> report"""
    doc, cdoc = ws.load_rules(), ws.load_candidates()
    s = doc["settings"]
    endpoint = args.endpoint or s["endpoint"]
    classes = [c for c in resolve_classes(s, args.cls) if os.path.exists(ws.review_path(c["name"]))]
    if not classes:
        sys.exit("No review.xlsx found -- run 'prepare' first.")
    for c in classes:
        path = ws.review_path(c["name"])
        try:
            rows = read_review(path)
        except PermissionError:
            sys.exit(f"Cannot read {path} -- is it open in Excel? Close it first.")
        done = import_rows(doc, cdoc, rows, args.reviewer)
        print(f"{c['name']}: {_done_text(done)}")
    ws.save_rules(doc)
    ws.save_candidates(cdoc)
    queries = build_queries(doc)
    out = os.path.join(ws.dir, "queries")
    os.makedirs(out, exist_ok=True)
    for name, q in queries:
        with open(os.path.join(out, slug(name) + ".rq"), "w", encoding="utf-8") as f:
            f.write(q)
    standalone = os.path.join(ws.dir, "MathModDB_validate_generated.py")
    write_standalone(standalone, queries, s["endpoint"], doc)
    print(f"Rebuilt queries/ and {standalone}")
    if not args.no_validate:
        all_rows = []
        for c in classes:
            print(c["name"])
            snapshot(ws, doc, c, "after", endpoint, args.timeout, sink=all_rows)
        write_violations_csv(ws, all_rows)
    print()
    write_report(ws, doc, cdoc)


def write_violations_csv(ws, rows):
    """Record the violations of this run as violations/violations_<date>_<time>.csv
    (same format as 'validate --xlsx violations/....csv')."""
    folder = os.path.join(ws.dir, "violations")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"violations_{dt.datetime.now():%Y-%m-%d_%H%M}.csv")
    fields = VIOLATION_COLUMNS

    def write():
        # utf-8-sig: the BOM makes Excel read special characters correctly
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
    _write_or_explain(path, write)
    print(f"Wrote {len(rows)} violation row(s) to {path}")


def rule_properties(rule):
    """Properties whose statements a rule checks."""
    if rule["kind"] == "custom":
        return set(re.findall(r"\b(?:p|wdt|ps):(P\d+)", rule.get("sparql", ""))) - {"P31", "P1495"}
    out = {rule.get("property"), rule.get("then_property")} | set(rule.get("properties", []))
    return {p for p in out if p}


def coverage(doc, cls, profile, settings):
    """(share of statements, share of properties) of a class checked by at least one rule."""
    excl = set(settings.get("structure_exclude_properties", ["P31", "P1495"]))
    props = {p: n for p, n in profile["properties"].items() if p not in excl}
    if not props:
        return None, None
    checked = set()
    for r in doc["rules"]:
        if r.get("class") == cls and r.get("enabled", True):
            checked |= rule_properties(r)
    stmts = sum(props.values())
    cov_s = sum(n for p, n in props.items() if p in checked) / stmts if stmts else None
    cov_p = sum(1 for p in props if p in checked) / len(props)
    return cov_s, cov_p


def _pct(x):
    return "" if x is None else round(100 * x, 1)


def read_precision(path):
    """(judged, real errors, false alarms, unsure) from <class>/precision.xlsx."""
    if not os.path.exists(path):
        return None
    try:
        rows = read_xlsx(path)
    except PermissionError:
        print(f"  (cannot read {path} -- open in Excel?)")
        return None
    j = Counter((r.get("judgement") or "").strip().lower() for r in rows)
    real, false, unsure = j.get("real-error", 0), j.get("false-alarm", 0), j.get("unsure", 0)
    return {"sample": len(rows), "real": real, "false": false, "unsure": unsure}


def write_report(ws, doc, cdoc=None):
    cdoc = cdoc or ws.load_candidates()
    s = doc["settings"]
    log = load_json(ws.log_path, {"runs": []})["runs"]
    initial = load_json(ws.initial_path)
    labels = ws.load_labels(s)
    rows, prop_rows, rule_rows, err_rows = [], [], [], []
    for c in s["classes"]:
        cands = [x for x in cdoc["candidates"] if x["class"] == c["qid"]]
        st = Counter(x["status"] for x in cands)
        rules = [r for r in doc["rules"] if r.get("class") == c["qid"]]
        last = lambda ph: next((r for r in reversed(log) if r["class"] == c["qid"] and r["phase"] == ph), None)
        b, a, i, prof = last("before"), last("after"), last("initial"), last("profile")
        cov_now = coverage(doc, c["qid"], prof, s) if prof else (None, None)
        cov_ini = coverage(initial, c["qid"], prof, s) if (prof and initial) else (None, None)
        prec = read_precision(os.path.join(ws.class_dir(c["name"]), "precision.xlsx"))
        decided = st.get("approved", 0) + st.get("rejected", 0)
        rows.append({
            "class": c["name"], "qid": c["qid"],
            "items": prof["items"] if prof else "",
            "statements": sum(prof["properties"].values()) if prof else "",
            "properties used": len(prof["properties"]) if prof else "",
            "candidates": len(cands), "pending": st.get("pending", 0), "deferred": st.get("deferred", 0),
            "approved": st.get("approved", 0), "rejected": st.get("rejected", 0),
            "approval rate %": _pct(st.get("approved", 0) / decided) if decided else "",
            "reason DATA-ERROR": sum(1 for x in cands if x.get("reason") == "DATA-ERROR"),
            "rules initial": sum(1 for r in rules if r.get("origin") == "initial" and r.get("enabled", True)),
            "rules mined": sum(1 for r in rules if r.get("origin") == "mined" and r.get("enabled", True)),
            "rules manual": sum(1 for r in rules if r.get("origin") not in ("initial", "mined") and r.get("enabled", True)),
            "coverage statements initial %": _pct(cov_ini[0]), "coverage statements now %": _pct(cov_now[0]),
            "coverage properties initial %": _pct(cov_ini[1]), "coverage properties now %": _pct(cov_now[1]),
            "violations initial rules": "" if i is None else i["violations"],
            "violations before": "" if b is None else b["violations"],
            "violations after": "" if a is None else a["violations"],
            "precision sample": prec["sample"] if prec else "",
            "precision real errors": prec["real"] if prec else "",
            "precision false alarms": prec["false"] if prec else "",
            "precision %": _pct(prec["real"] / (prec["real"] + prec["false"])) if prec and prec["real"] + prec["false"] else "",
            "profile date": "" if prof is None else prof["time"][:10],
            "after date": "" if a is None else a["time"][:10],
        })
        # proposals by type and reason
        by_type = defaultdict(list)
        for x in cands:
            by_type[proposal_type(x)].append(x)
        for t, xs in sorted(by_type.items()):
            stt = Counter(x["status"] for x in xs)
            rs = Counter(x.get("reason") or "(none)" for x in xs)
            dec = stt.get("approved", 0) + stt.get("rejected", 0)
            prop_rows.append({"class": c["name"], "type": t, "proposals": len(xs),
                              "pending": stt.get("pending", 0), "deferred": stt.get("deferred", 0),
                              "approved": stt.get("approved", 0), "rejected": stt.get("rejected", 0),
                              "approval rate %": _pct(stt.get("approved", 0) / dec) if dec else "",
                              **{r: rs.get(r, 0) for r in REASONS}, "no reason": rs.get("(none)", 0)})
        # rules by kind and origin
        for (kind, origin), n in sorted(Counter((r["kind"], r.get("origin", "")) for r in rules
                                                if r.get("enabled", True)).items()):
            rule_rows.append({"class": c["name"], "kind": kind, "origin": origin, "rules": n})
        # data errors found while reviewing
        for x in cands:
            if x.get("reason") == "DATA-ERROR":
                ev = x["evidence"]
                exs = ev.get("uncovered_examples", []) + ev.get("examples", [])
                err_rows.append({"class": c["name"], "id": x["id"], "type": proposal_type(x),
                                 "summary": x["summary"], "note": x.get("note", ""),
                                 "items": "\n".join(ITEM_URL.format(e["item"]) for e in exs),
                                 "fixed": ""})
    # totals over all classes per proposal type
    tot = defaultdict(Counter)
    for r in prop_rows:
        for k, v in r.items():
            if isinstance(v, int):
                tot[r["type"]][k] += v
    for t, cnt in sorted(tot.items()):
        dec = cnt["approved"] + cnt["rejected"]
        prop_rows.append({"class": "ALL", "type": t, **cnt, "approval rate %": _pct(cnt["approved"] / dec) if dec else ""})
    cols = list(rows[0])
    pcols = ["class", "type", "proposals", "pending", "deferred", "approved", "rejected", "approval rate %"] + REASONS + ["no reason"]
    path = os.path.join(ws.dir, "report.xlsx")
    _write_or_explain(path, lambda: write_xlsx(
        path, cols, rows, {c: (22 if c == "class" else 13) for c in cols}, name="classes",
        extra_sheets=[
            {"name": "proposals", "columns": pcols, "rows": prop_rows, "widths": {"class": 22, "type": 24}},
            {"name": "rules", "columns": ["class", "kind", "origin", "rules"], "rows": rule_rows,
             "widths": {"class": 22, "kind": 24}},
            {"name": "data errors", "columns": ["class", "id", "type", "summary", "note", "items", "fixed"],
             "rows": err_rows, "widths": {"class": 20, "type": 22, "summary": 80, "note": 30, "items": 55},
             "choices": {"fixed": ["yes", "no"]}},
        ]))
    print(f"{'class':20} {'cand.':>6} {'appr.':>6} {'rej.':>6} {'pend.':>6} {'cov% ini':>9} {'cov% now':>9}"
          f" {'initial':>8} {'before':>7} {'after':>7}")
    for r in rows:
        print(f"{r['class'][:20]:20} {r['candidates']:>6} {r['approved']:>6} {r['rejected']:>6} {r['pending']:>6} "
              f"{str(r['coverage statements initial %']):>9} {str(r['coverage statements now %']):>9} "
              f"{str(r['violations initial rules']):>8} {str(r['violations before']):>7} {str(r['violations after']):>7}")
    print(f"-> {path}")


def cohen_kappa(pairs):
    """Cohen's kappa for a list of (label_a, label_b)."""
    n = len(pairs)
    if not n:
        return None, None
    po = sum(a == b for a, b in pairs) / n
    ca, cb = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    kappa = 1.0 if pe == 1 else (po - pe) / (1 - pe)
    return po, kappa


def cmd_agreement(args, ws):
    """Compare a second reviewer's files with the first reviewer's, per class and in total."""
    doc = ws.load_rules()
    classes = resolve_classes(doc["settings"], args.cls)
    pairs = []  # (class, type, id, summary, dec_a, dec_b, reason_a, reason_b)
    for c in classes:
        folder = ws.class_dir(c["name"])
        fa, fb = os.path.join(folder, args.first), os.path.join(folder, args.second)
        if not (os.path.exists(fa) and os.path.exists(fb)):
            continue
        ra = {r.get("id"): r for r in read_review(fa)}
        rb = {r.get("id"): r for r in read_review(fb)}
        for i in sorted(set(ra) & set(rb)):
            da = DECISION_WORDS.get((ra[i].get("decision") or "").strip().lower())
            db = DECISION_WORDS.get((rb[i].get("decision") or "").strip().lower())
            if da and db:
                pairs.append((c["name"], ra[i].get("type", ""), i, ra[i].get("summary", ""), da, db,
                              _row_reason(ra[i]), _row_reason(rb[i])))
    if not pairs:
        sys.exit(f"No proposals decided in both {args.first} and {args.second} -- check the file names.")

    def stats(group, name):
        po, k = cohen_kappa([(p[4], p[5]) for p in group])
        rp = [(p[6], p[7]) for p in group if p[6] and p[7]]
        rpo, rk = cohen_kappa(rp)
        return {"group": name, "proposals": len(group), "agreement %": _pct(po),
                "kappa decision": "" if k is None else round(k, 3),
                "with reasons": len(rp), "reason agreement %": _pct(rpo),
                "kappa reason": "" if rk is None else round(rk, 3)}

    rows = [stats(pairs, "ALL")]
    for name in sorted({p[0] for p in pairs}):
        rows.append(stats([p for p in pairs if p[0] == name], f"class: {name}"))
    for t in sorted({p[1] for p in pairs}):
        rows.append(stats([p for p in pairs if p[1] == t], f"type: {t}"))
    dis = [{"class": p[0], "type": p[1], "id": p[2], "summary": p[3], "first decision": p[4],
            "second decision": p[5], "first reason": p[6], "second reason": p[7]}
           for p in pairs if p[4] != p[5] or (p[6] and p[7] and p[6] != p[7])]
    path = os.path.join(ws.dir, args.out)
    cols = list(rows[0])
    _write_or_explain(path, lambda: write_xlsx(
        path, cols, rows, {"group": 34}, name="agreement",
        extra_sheets=[{"name": "disagreements", "columns": list(dis[0]) if dis else ["class"], "rows": dis,
                       "widths": {"class": 20, "type": 22, "summary": 80}}]))
    for r in rows:
        print(f"{r['group'][:40]:40} n={r['proposals']:>4}  agree {r['agreement %']:>5}%  kappa {r['kappa decision']}")
    print(f"{len(dis)} disagreement(s) -> {path}")


def cmd_sample(args, ws):
    """Random sample of the violations in <class>/after.xlsx to judge by hand."""
    import random
    doc = ws.load_rules()
    for c in resolve_classes(doc["settings"], args.cls):
        folder = ws.class_dir(c["name"])
        src, dst = os.path.join(folder, "after.xlsx"), os.path.join(folder, "precision.xlsx")
        if not os.path.exists(src):
            continue
        if os.path.exists(dst) and not args.force:
            judged = read_precision(dst)
            if judged and judged["real"] + judged["false"] + judged["unsure"]:
                print(f"{c['name']}: {dst} already has judgements -- kept (use --force to draw a new sample)")
                continue
        rows = read_xlsx(src)
        sample = rows if len(rows) <= args.n else random.Random(args.seed).sample(rows, args.n)
        for r in sample:
            r["judgement"], r["note"] = "", ""
        cols = ["judgement", "note"] + VIOLATION_COLUMNS
        _write_or_explain(dst, lambda: write_xlsx(
            dst, cols, sample, {"judgement": 13, "note": 30, **VIOLATION_WIDTHS}, {"judgement": ["real-error", "false-alarm", "unsure"]},
            name="sample"))
        print(f"{c['name']}: {len(sample)} of {len(rows)} violation(s) -> {dst}")
    print("Judge each row (real-error / false-alarm / unsure), save, close Excel, then run 'report'.")


def cmd_archive(args, ws):
    """Copy the current state into runs/<date>_<label>/ -- a frozen record without git."""
    import hashlib as _h
    import shutil
    stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M")
    label = re.sub(r"[^A-Za-z0-9_-]+", "_", args.label).strip("_")
    dest = os.path.join(ws.dir, "runs", f"{stamp}_{label}")
    os.makedirs(dest, exist_ok=False)
    copied = []
    for f in ["rules.json", "rules.initial.json", "candidates.json", "labels.json", "log.json",
              "report.xlsx", "agreement.xlsx", "MathModDB_validate.py", "MathModDB_validate_generated.py",
              "README.md", "PROTOCOL.md"]:
        if os.path.exists(os.path.join(ws.dir, f)):
            shutil.copy2(os.path.join(ws.dir, f), dest)
            copied.append(f)
    for f in sorted(os.listdir(ws.dir)):
        if f.endswith(".log"):
            shutil.copy2(os.path.join(ws.dir, f), dest)
            copied.append(f)
    shutil.copy2(os.path.abspath(__file__), os.path.join(dest, "mmdb_rules.py"))
    copied.append("mmdb_rules.py")
    if os.path.isdir(os.path.join(ws.dir, "queries")):
        shutil.copytree(os.path.join(ws.dir, "queries"), os.path.join(dest, "queries"))
        copied.append("queries/")
    for c in ws.load_rules()["settings"]["classes"]:
        folder = ws.class_dir(c["name"])
        if os.path.isdir(folder):
            shutil.copytree(folder, os.path.join(dest, os.path.basename(folder)))
            copied.append(os.path.basename(folder) + "/")
    doc, cdoc = ws.load_rules(), ws.load_candidates()
    sha = lambda f: _h.sha256(open(f, "rb").read()).hexdigest()[:16]
    info = [f"label: {args.label}", f"archived: {dt.datetime.now().isoformat(timespec='seconds')}",
            f"note: {args.note or ''}",
            f"mmdb_rules.py sha256: {sha(os.path.abspath(__file__))}",
            f"rules.json sha256: {sha(ws.rules_path)}",
            f"rules enabled: {sum(1 for r in doc['rules'] if r.get('enabled', True))} "
            + str(dict(Counter(r.get('origin') for r in doc['rules'] if r.get('enabled', True)))),
            f"candidates: {len(cdoc['candidates'])} " + str(dict(Counter(c['status'] for c in cdoc['candidates']))),
            "files: " + ", ".join(copied)]
    with open(os.path.join(dest, "RUN_INFO.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(info) + "\n")
    print(f"Archived to {dest}")


def cmd_add_rule(args, ws):
    """Add a structural rule by hand (no mining needed)."""
    doc = ws.load_rules()
    s = doc["settings"]
    if args.cls.strip().lower() == "all":
        classes = list(s["classes"])
    else:
        classes = resolve_classes(s, [args.cls])
    labels = ws.load_labels(s)
    P = args.property.upper()
    ids = [P] + [v.upper() for v in (args.value or [])] + ([args.then.upper()] if args.then else [])
    if any(i not in labels for i in ids):
        fetch_labels(ids, labels, s["endpoint"], 30)  # online, only for readable texts
        ws.save_labels(labels)
    pl = labels.get(P, P)
    used = {r["id"] for r in doc["rules"]}
    for cls in classes:
        if args.kind == "required":
            vals = [v.upper() for v in (args.value or [])]
            vtxt = (" with value " + " or ".join(labels.get(v, v) for v in vals)) if vals else ""
            rule = {"class": cls["qid"], "kind": "required_property", "property": P, "required_values": vals,
                    "violation_type": f"{camel(pl)}-missing", "detail": f"item has no {pl} statement{vtxt}",
                    "description": f"every item must have `{pl}` ({P}){vtxt}"}
        elif args.kind == "qualifier":
            if not args.qualifier:
                sys.exit("--qualifier is required for a 'qualifier' rule")
            Q = args.qualifier.upper()
            vcls = [v.upper() for v in (args.value_class or [])]
            if any(i not in labels for i in [Q] + vcls):
                fetch_labels([Q] + vcls, labels, s["endpoint"], 30)
                ws.save_labels(labels)
            ql = labels.get(Q, Q)
            vtxt = (" whose value is a " + " or ".join(labels.get(v, v) for v in vcls)) if vcls else ""
            rule = {"class": cls["qid"], "kind": "qualifier_required", "property": P, "qualifier": Q,
                    "value_classes": vcls,
                    "violation_type": f"{camel(pl)}-without-{camel(ql)}",
                    "detail": f"{pl} statement has no {ql} qualifier",
                    "description": f"every `{pl}` ({P}) statement{vtxt} must have the qualifier `{ql}` ({Q})"}
        elif args.kind == "max":
            if args.max is None:
                sys.exit("--max is required for a 'max' rule")
            rule = {"class": cls["qid"], "kind": "max_count", "property": P, "max": args.max,
                    "violation_type": f"{camel(pl)}-tooMany", "detail": f"more {pl} statements than allowed; found: ",
                    "description": f"at most {args.max} `{pl}` ({P}) statement(s) per item"}
        else:
            if not args.then:
                sys.exit("--then is required for a 'requires' rule")
            Q = args.then.upper()
            ql = labels.get(Q, Q)
            rule = {"class": cls["qid"], "kind": "requires", "property": P, "then_property": Q,
                    "violation_type": f"{camel(pl)}-without-{camel(ql)}", "detail": f"item has {pl} but no {ql}",
                    "description": f"items with `{pl}` ({P}) must also have `{ql}` ({Q})"}
        rule = normalise_rule(rule, cls["name"], used, origin="manual")
        rule.update(added_by=args.reviewer or "unknown", added_on=today())
        doc["rules"].append(rule)
        print(f"Added rule {rule['id']}: {rule['description']}")
    ws.save_rules(doc)
    print("Run 'apply' (or 'build') to include it in the validation.")


def cmd_report(args, ws):
    write_report(ws, ws.load_rules())


# --------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", default=".", help="working directory with rules.json etc. (default: .)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("prepare", help="mine, write <class>/review.xlsx and <class>/before.xlsx (all classes by default)")
    p.add_argument("--class", dest="cls", action="append", help="QID, name or folder name, e.g. academic_discipline (repeatable)")
    p.add_argument("--endpoint")
    p.add_argument("--timeout", type=int, default=60)
    p.add_argument("--batch", type=int, default=200)
    p.add_argument("--no-validate", action="store_true", help="skip before.xlsx / initial.xlsx")
    p.add_argument("--force", action="store_true", help="overwrite review files with decisions not applied yet")
    p.add_argument("--second-copy", action="store_true",
                   help="also write an empty <class>/review_second.xlsx for an optional second reviewer")
    p.set_defaults(func=cmd_prepare)

    p = sub.add_parser("apply", help="import <class>/review.xlsx, rebuild, write <class>/after.xlsx and report.xlsx")
    p.add_argument("--class", dest="cls", action="append", help="QID, name or folder name (repeatable)")
    p.add_argument("--reviewer", help="used where the reviewer column is empty")
    p.add_argument("--endpoint")
    p.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    p.add_argument("--no-validate", action="store_true", help="skip after.xlsx")
    p.set_defaults(func=cmd_apply)

    p = sub.add_parser("add-rule", help="add a required / max / requires / qualifier rule by hand")
    p.add_argument("kind", choices=["required", "max", "requires", "qualifier"])
    p.add_argument("--class", dest="cls", required=True, help="QID, name or folder name, or 'all' for every class")
    p.add_argument("--property", required=True, help="e.g. P1460")
    p.add_argument("--value", action="append", help="required: allowed value QID (repeatable, optional)")
    p.add_argument("--max", type=int, help="max: maximum number of statements")
    p.add_argument("--then", help="requires: the property that must also be present")
    p.add_argument("--qualifier", help="qualifier: the qualifier every statement of --property must have, e.g. P1674")
    p.add_argument("--value-class", action="append",
                   help="qualifier: only check statements whose value is an instance of this class (repeatable, optional)")
    p.add_argument("--reviewer")
    p.set_defaults(func=cmd_add_rule)

    p = sub.add_parser("sample", help="random sample of violations in <class>/after.xlsx -> <class>/precision.xlsx")
    p.add_argument("--class", dest="cls", action="append")
    p.add_argument("--n", type=int, default=20, help="sample size per class (default 20)")
    p.add_argument("--seed", type=int, default=1, help="random seed, for a reproducible sample")
    p.add_argument("--force", action="store_true", help="replace a sample that already has judgements")
    p.set_defaults(func=cmd_sample)

    p = sub.add_parser("agreement", help="compare two reviewers' files (optional second reviewer)")
    p.add_argument("--first", default="review.xlsx", help="file name of the first review in each class folder")
    p.add_argument("--second", default="review_second.xlsx", help="file name of the second review")
    p.add_argument("--class", dest="cls", action="append")
    p.add_argument("--out", default="agreement.xlsx")
    p.set_defaults(func=cmd_agreement)

    p = sub.add_parser("archive", help="copy the current state into runs/<date>_<label>/")
    p.add_argument("label", help="e.g. round1-after-apply")
    p.add_argument("--note", help="free text stored in RUN_INFO.txt")
    p.set_defaults(func=cmd_archive)

    p = sub.add_parser("report", help="write report.xlsx: candidates, decisions, rules and violations per class")
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("init", help="convert an existing validation script into rules.json")
    p.add_argument("--from", dest="source", required=True, help="path to MathModDB_validate.py")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("mine", help="propose candidate rules from the MathModDB subgraph")
    p.add_argument("--endpoint")
    p.add_argument("--timeout", type=int, default=60, help="seconds per query (default 60)")
    p.add_argument("--class", dest="cls", action="append", help="QID, name or folder name (repeatable)")
    p.add_argument("--batch", type=int, default=200, help="items per query (default 200; halved automatically on timeouts)")
    p.add_argument("--recheck-rejected", action="store_true", help="propose rejected candidates again")
    p.set_defaults(func=cmd_mine)

    p = sub.add_parser("review", help="review pending candidates interactively")
    p.add_argument("--reviewer")
    p.add_argument("--include-deferred", action="store_true")
    p.set_defaults(func=cmd_review)

    p = sub.add_parser("export-review", help="write candidates to .xlsx (recommended) or .csv for review")
    p.add_argument("file")
    p.add_argument("--status", nargs="+", default=["pending", "deferred"])
    p.add_argument("--delimiter", default=",", help="CSV only: field separator")
    p.set_defaults(func=cmd_export_review)

    p = sub.add_parser("import-review", help="apply decisions from a reviewed .xlsx or .csv")
    p.add_argument("file")
    p.add_argument("--reviewer", help="default reviewer if the CSV column is empty")
    p.set_defaults(func=cmd_import_review)

    p = sub.add_parser("build", help="generate SPARQL queries from rules.json")
    p.add_argument("--out", default="queries")
    p.add_argument("--standalone", metavar="FILE", help="also write a standalone validation script")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("validate", help="run the generated queries and report violations")
    p.add_argument("--xlsx", "--csv", dest="out", metavar="FILE",
                   help="also write the violations to this file (.xlsx for Excel, or .csv)")
    p.add_argument("--class", dest="cls", action="append", help="QID, name or folder name (repeatable)")
    p.add_argument("--endpoint")
    p.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("status", help="summary of rules and candidates")
    p.set_defaults(func=cmd_status)

    args = ap.parse_args(argv)
    ws = Workspace(args.dir)
    os.makedirs(args.dir, exist_ok=True)
    args.func(args, ws)


if __name__ == "__main__":
    main()
