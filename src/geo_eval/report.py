"""Deterministic six-file projection of a validated analysis."""

import csv
from functools import lru_cache
from io import StringIO
import json
import re

from .contract import FILE_LIMIT, canonical_number, loads
from .exchange import require
from .metrics.statistics import Z
from .planner import encode
from .scoring import validate_records

DETAIL = ("group_id", "metric_id", "unit_type", "unit_ids", "role", "label",
          "numerator", "denominator", "weight", "value", "reason_codes")
ISSUE = ("group_id", "metric_id", "code", "severity", "object_type", "object_id", "message")
QUOTED = {"unit_ids", "reason_codes", "label", "object_type", "message"}
NUMBERS = {"numerator", "denominator", "weight", "value"}
PAYLOADS = ("metrics.json", "groups.json", "gates.json", "details.csv", "issues.csv", "report.md")


def compact(value):
    if type(value) is str:
        return json.encoder.encode_basestring_ascii(value)
    if type(value) is list and all(type(v) is str for v in value):
        return "[" + ",".join(map(json.encoder.encode_basestring_ascii, value)) + "]"
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"))


def _key(row, fields):
    if fields == DETAIL:
        return (row["group_id"], row["metric_id"], row["unit_type"],
                compact(row["unit_ids"]), row["role"])
    return tuple((row[k] is not None, row[k]) for k in fields)


def cell(key, value):
    if value is None:
        return ""
    if key in QUOTED:
        return compact(value)
    if key in NUMBERS:
        return canonical_number(value)
    require(isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", value))
    return value


def parse_cell(key, value):
    if value == "":
        return None
    if key in QUOTED or key in NUMBERS:
        return loads(value.encode("ascii"))
    return value


def table(fields, rows):
    # Keep decoded cells local to one table. No parsed list escapes this call.
    decode = lru_cache(maxsize=4096)(parse_cell)
    if fields == ISSUE:
        rows = {tuple(row[k] for k in fields): row for row in rows}.values()
    ordered = sorted(rows, key=lambda row: _key(row, fields))
    buf = StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(fields)
    for row in ordered:
        writer.writerow([cell(k, row[k]) for k in fields])
        require(buf.tell() <= FILE_LIMIT, "resource_limit")
    raw = buf.getvalue().encode("ascii")
    buf.seek(0)
    reader = csv.reader(buf, strict=True)
    require(tuple(next(reader)) == fields)
    for row, parsed in zip(ordered, reader, strict=True):
        require(len(parsed) == len(fields) and
                all(decode(k, v) == row[k] for k, v in zip(fields, parsed)), "integrity_error")
    return raw


def number(x):
    return "N/A" if x is None else canonical_number(x)


def safe(text):
    # Only controlled identifiers, codes, digests and versions reach this renderer.
    return "".join(c if c.isascii() and (c.isalnum() or c in "_-") else f"&#{ord(c)};"
                   for c in text)


def markdown(view, aid, source, records, gates):
    p = view.plan
    policy = p["analysis_policy"]
    valid = [s for s in view.samples if s.valid]
    attempts = sum(len(s.attempts) for s in view.samples)
    retries = sum(max(0, len(s.attempts)-1) for s in view.samples)
    lines = [
        "# GEO Eval · Private research report",
        "",
        f"Study {safe(p['study_id'])} · analysis {safe(aid)} · evidence {safe(p['evidence_kind'])} "
        f"· {safe(p['anchor_origin'])} · disclosure {safe(p['disclosure_scope'])}",
        "",
        f"Protocol {p['protocol_version']} · data {view.data['data_version']} · "
        f"annotations {view.data['annotation_version']} · rubric {policy['rubric_version']} · "
        f"analysis and report template {policy['analysis_version']}",
        "",
        "## First attempts and displayed citations",
        "",
        f"{len(view.samples)} planned slots, {attempts} attempts, {retries} retries retained, "
        f"{len(valid)} valid first answers. Technical failures and unrun slots are excluded from mention rates.",
        "",
        f"{sum(len(s.citations) for s in valid)} citation records, "
        f"{sum(len(s.edges) for s in valid)} reviewed edges, "
        f"{sum(len(s.joints) for s in valid)} joint assessments. Display alone cannot establish support.",
        "",
        "## Scope and interpretation",
        "",
        "The study describes all slots. Compare only matched strata. Unknown conditions, changed "
        "versions and missing windows preclude drift inference. Repeats do not represent independent users. "
        "Low dispersion or high similarity can coexist with poor answers.",
        "",
        "Visibility, accuracy, citation, coverage, stability and freshness use separate populations. "
        "Confirmed proportions count verified positives. Conditional values describe known subsets only. "
        "Pair means exclude empty unions. Core means and window dispersion use equal weights. "
        "Group rows overlap and must never be added. See groups.json and details.csv for members, "
        "exclusions, pair coverage and window sample sizes.",
        "",
        f"Logical bounds describe missing labels. Wilson 95% uses z = {Z} only for justified independent "
        "binary samples. N/A means unavailable or inapplicable. See reasons and issues.csv. "
        "An incomplete metric leaves the evaluation partial.",
        "",
        "## Risk decisions",
        "",
        "| Group | Rule | Decision | Reasons | Critical instances |",
        "|---|---|---|---|---|",
    ]
    for gate in gates:
        lines.append("| " + " | ".join(safe(t) for t in (
            gate["group_id"], gate["risk_rule_id"] or "N/A", gate["status"],
            ", ".join(gate["reason_codes"]), ", ".join(gate["claim_instance_ids"]))) + " |")
    for out in records:
        g = out.scope
        lines += ["", f"## {safe(g['group_type'])} · {safe(out.gid)}", "",
                  f"{len(g['slot_ids'])} slots · {len(g['member_group_ids'])} related groups", "",
                  "| Metric | Status | Value | Num / Den | Eligible | Known | Unknown | "
                  "Uncertain eligibility | Logical bounds | Conditional | Wilson 95% | Reasons |",
                  "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for name, r in sorted(out.metrics.items()):
            interval = r["interval"]
            ci = (number(interval["lower"]) + " – " + number(interval["upper"]) if interval else "N/A")
            cells = [safe(name), safe(r["status"]), number(r["value"]),
                     number(r["numerator"]) + " / " + number(r["denominator"]),
                     *(number(r[k]) for k in ("eligible_count", "known_count", "unknown_count",
                                              "unknown_applicability_count")),
                     number(r["lower_bound"]) + " – " + number(r["upper_bound"]),
                     number(r["conditional_value"]), ci, ", ".join(map(safe, r["reason_codes"]))]
            lines.append("| " + " | ".join(cells) + " |")
    lines += ["", "## Reproduction and limitations", "",
              "Run reproduce with the retained frozen bundle and independently held Plan digest. "
              "Compare all six deterministic payloads. Internal hashes alone cannot authenticate origin. "
              "Historical migration cannot prove prospective registration. Recalculation cannot confirm "
              "label quality, repeat external generation or establish causality or platform rankings. "
              "Synthetic examples provide no evidence of real platform performance.", "",
              "Plan SHA-256 " + view.data["plan_digest"], "", "Input manifest SHA-256 " + source, ""]
    raw = "\n".join(lines).encode("utf8")
    require(len(raw) <= FILE_LIMIT, "resource_limit")
    return raw


def payloads(view, aid, source, records, gates):
    for r in records:
        r._weighted.clear()
    validate_records(records, gates, view=view, complete=True)
    ordered = sorted(records, key=lambda r: r.gid)
    decisions = sorted(gates, key=lambda g: (g["group_id"], g["risk_rule_id"] or ""))
    metrics = [r.metrics[k] for r in ordered for k in sorted(r.metrics)]
    files = {}
    for name, items in zip(PAYLOADS, (metrics, [r.scope for r in ordered], decisions)):
        raw = encode(items) + b"\n"
        require(loads(raw) == items, "integrity_error")
        files[name] = raw
    files["details.csv"] = table(DETAIL, (d for r in ordered for d in r.details))
    files["issues.csv"] = table(ISSUE, (d for r in ordered for d in r.issues))
    files["report.md"] = markdown(view, aid, source, ordered, decisions)
    return files
