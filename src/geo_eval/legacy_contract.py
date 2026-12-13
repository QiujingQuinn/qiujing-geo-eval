"""Admission of an original GEO-16 bundle. Only the pinned data schema is interpreted."""

from collections import Counter
from decimal import Decimal
from fractions import Fraction
import json
import re

from jsonschema import Draft202012Validator
from referencing import Registry

from .contract import loads
from .exchange import digest, require
from .planner import encode
from .planner.relations import index, window
from .storage.manifest import parse
from .validation.diagnostics import Failure
from .validation.formats import CHECKER, utc

SCHEMA = "schema/dataset.schema.json"
PIN = "f845860083df2789c58da6f37df009993ec5231e6cf15f40841461f32514e853"
# This particular published release also has an independently known inventory.
# A local rewrite of both an answer and its manifest must not pass as that release.
RELEASE_ANCHOR = "91f6482be66f638a5b790a89b8f56226faab7e0e0bbe17b23ddac43bc5971ddb"
RELEASE_MANIFEST = "67e29464147cefaf39141aa1bc82e4a83a2ded1fbe9dafa5fd2bd52beb52a345"
CORE = {SCHEMA, "dataset.json", "expected-summary.json", "validate.py", "protocol.md",
        "tests/test_contract.py", "README.md", "requirements.txt"}
PLAN_KEYS = ("study_id", "schema_version", "protocol_version", "window_start", "window_end",
             "queries", "conditions", "slots", "gold_snapshots")
STATES = ("success", "refusal", "zero_result", "error", "inaccessible", "timeout", "not_run")
KEYS = dict(queries=("query_id", "query_version"), conditions=("condition_id",),
            slots=("slot_id",), runs=("run_id",), gold_snapshots=("gold_snapshot_id",),
            sources=("evidence_id", "evidence_version"), citations=("citation_id",),
            annotations=("annotation_id",), claim_evidence_links=("link_id",))


def inventory(control):
    hashes = parse(control)
    require(CORE <= hashes.keys() and hashes[SCHEMA] == PIN, "integrity_error")
    for name in hashes.keys() - CORE:
        require(re.fullmatch(r"raw/[A-Za-z0-9_-]+\.txt", name), "integrity_error")
    return hashes


def _legacy_display(a, b):
    """Reproduce the legacy ratio's shortest decimal using exact arithmetic.

    Counts satisfy 0 <= a <= b <= 10000. For a positive ratio, round
    to 53 significant bits with ties to even, then find the shortest
    decimal that rounds back to that point. Even the smallest ratio
    needs at most 20 fractional places (17 significant digits).
    """
    if not b:
        return None
    if not a:
        return Decimal(0)
    shift = max(0, b.bit_length() - a.bit_length())
    shift += (a << shift) < b
    grid = 1 << (52 + shift)
    point = round(Fraction(a * grid, b))
    for places in range(21):
        scale = 10**places
        digits = round(Fraction(point * scale, grid))
        if round(Fraction(digits * grid, scale)) == point:
            return Decimal(f"{digits}e-{places}")
    raise Failure("integrity_error")


def _summary(data):
    states = Counter(row["run_status"] for row in data["runs"])
    counts = Counter(row["mention"] for row in data["annotations"])
    planned = len(data["slots"])
    attempted = planned - states["not_run"]
    known = counts["yes"] + counts["no"]

    def rate(a, b):
        return dict(numerator=a, denominator=b, value=_legacy_display(a, b))

    return dict(study_id=data["study_id"], evidence_kind=data["evidence_kind"],
                data_version=data["data_version"], analysis_version=data["analysis_version"],
                planned=planned, attempted=attempted, status_counts={s: states[s] for s in STATES},
                mention_labels={s: counts[s] for s in ("yes", "no", "unknown")},
                attempt_coverage=rate(attempted, planned),
                known_label_coverage=rate(known, states["success"]),
                conditional_mention_rate=rate(counts["yes"], known),
                citation_records=len(data["citations"]),
                claim_evidence_links=len(data["claim_evidence_links"]))


def _relations(data, files):
    tables = {name: index(data[name], fields) for name, fields in KEYS.items()}
    index(data["slots"], ("query_id", "query_version", "condition_id", "replicate_id"))
    index(data["claim_evidence_links"], ("run_id", "citation_id", "gold_snapshot_id",
                                         "answer_claim_text"))
    slots = tables["slots"]
    require(index(data["runs"], ("slot_id",)).keys() == slots.keys(), "dangling_ref")
    successful = {(r["run_id"],) for r in data["runs"] if r["run_status"] == "success"}
    require(index(data["annotations"], ("run_id",)).keys() == successful, "dangling_ref")
    for table in ("annotations", "claim_evidence_links"):
        for row in data[table]:
            require(row["annotation_version"] == data["annotation_version"] and row["reason"].strip())

    synthetic = data["evidence_kind"] == "synthetic"
    require(synthetic == (data["disclosure_scope"] == "synthetic"))
    for condition in data["conditions"]:
        require(synthetic == (condition["interface"] == "synthetic"))
    start, end = window(data)
    periods = {}
    for g in data["gold_snapshots"]:
        a, b = utc(g["valid_from"]), g["valid_to"] and utc(g["valid_to"])
        require(b is None or a < b, "invalid_gold")
        periods[g["gold_snapshot_id"]] = a, b
    for slot in data["slots"]:
        query = tables["queries"][slot["query_id"], slot["query_version"]]
        require(query["language"] == tables["conditions"][slot["condition_id"],]["language"])
        for gid in slot["gold_snapshot_ids"]:
            require(tables["gold_snapshots"][gid,]["entity_id"] == query["target_entity_id"])

    texts = {}
    for row in data["runs"] + data["sources"]:
        path = row["raw_path"]
        if path is not None and path not in texts:
            require(path in files, "integrity_error")
            body = files[path].decode().replace("\r\n", "\n").replace("\r", "\n")
            require(body.strip(), "integrity_error")
            texts[path] = body
    require(set(files) == CORE | texts.keys(), "integrity_error")
    for row in data["runs"]:
        status = row["run_status"]
        reason = row["failure_reason"]
        if status == "not_run":
            require(row["timestamp"] is None and row["raw_path"] is None)
        else:
            require(row["timestamp"] is not None)
            when = utc(row["timestamp"])
            require(start <= when < end, "invalid_state")
            for gid in slots[row["slot_id"],]["gold_snapshot_ids"]:
                a, b = periods[gid]
                require(a <= when and (b is None or when < b), "invalid_gold")
        require(reason is None if status == "success" else reason and reason.strip())
        if status in {"success", "refusal", "zero_result"}:
            require(row["raw_path"] is not None, "integrity_error")

    for row in data["sources"]:
        require(CHECKER.conforms(row["source_url"], "uri"))
        utc(row["retrieved_at"])
        for field in ("access_scope", "disclosure_scope"):
            require((row[field] == "synthetic") == synthetic)
            if data["disclosure_scope"] == "public" and row["raw_path"]:
                require(row[field] == "public", "invalid_scope")
    for row in data["citations"]:
        require(CHECKER.conforms(row["displayed_url"], "uri") and (row["run_id"],) in successful)
        pair = row["evidence_id"], row["evidence_version"]
        require(pair == (None, None) or pair in tables["sources"], "dangling_ref")
    for edge in data["claim_evidence_links"]:
        cite = tables["citations"][edge["citation_id"],]
        run = tables["runs"][edge["run_id"],]
        require(all(edge[k] == cite[k] for k in ("run_id", "evidence_id", "evidence_version")))
        source = tables["sources"][edge["evidence_id"], edge["evidence_version"]]
        require(source["raw_path"] or edge["relation_label"] == "unknown")
        require(edge["gold_snapshot_id"] in slots[run["slot_id"],]["gold_snapshot_ids"])
        require(edge["answer_claim_text"] in texts[run["raw_path"]], "integrity_error")


def verify(files, control, expected):
    hashes = inventory(control)
    require(hashes == {k: digest(v) for k, v in files.items()}, "integrity_error")
    data = loads(files["dataset.json"])
    for table in ("slots", "runs"):
        if isinstance(data, dict) and isinstance(data.get(table), list):
            require(len(data[table]) <= 10000, "resource_limit")
    schema = loads(files[SCHEMA])
    require(Draft202012Validator(schema, registry=Registry()).is_valid(data))
    require(expected is not None, "anchor_missing")
    require(isinstance(expected, str) and re.fullmatch("[0-9a-f]{64}", expected), "invalid_argument")
    # Unlike v2, the original plan binds the input order of every array.
    projection = {k: data[k] for k in PLAN_KEYS}
    for slot in data["slots"]:
        require(type(slot["replicate_id"]) is int)
    raw = json.dumps(projection, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    require(digest(raw) == expected, "anchor_mismatch")
    if expected == RELEASE_ANCHOR:
        require(digest(control) == RELEASE_MANIFEST, "integrity_error")
    try:
        for name in CORE:
            files[name].decode("utf-8")
        _relations(data, files)
    except KeyError:
        raise Failure("dangling_ref") from None
    except (ValueError, OverflowError):
        raise Failure("invalid_state") from None
    summary = _summary(data)
    reference = loads(files["expected-summary.json"])
    require(summary == reference and encode(summary) == encode(reference), "integrity_error")
    return data, summary
