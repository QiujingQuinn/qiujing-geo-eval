"""Prospective observations only. Derive a draft from ordered original batches."""

from hashlib import sha256
import re

from .adapters import Readers, admit, located
from .contract import loads
from .contract.schema import validator
from .planner import encode
from .planner.relations import validity, window
from .storage.resolver import BATCH_LIMIT
from .validation.diagnostics import Failure
from .validation.formats import utc

VALID = {"success", "zero_result", "refusal"}
INITIAL = "1.0.0"
EMPTY = ("sources", "run_annotations", "claim_instances", "expected_coverage",
         "claim_evidence_links", "joint_support", "demand_assessments",
         "governance_reviews", "annotation_history")
ABSENT = dict(kind="not_applicable", reason="Not applicable to this prospective import.")
PENDING = dict(kind="pending", reason="Awaiting manual review.")


def version(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", value):
        raise Failure("invalid_argument", field="data_version")
    # Compare without converting unbounded components to machine integers.
    return tuple((len(part), part) for part in value.split("."))


def prefix(study, number):
    return "provenance/import-" + sha256(encode([study, number])).hexdigest()


def raw_name(row):
    return "raw/" + sha256(row["attempt_id"].encode()).hexdigest() + ".txt"


def reasons(row):
    why = row["uncertainty_reasons"]
    needed = {k for k, value in row.items() if value is None}
    states = {k for k in ("capture_complete", "citation_observable", "display_status")
              if row.get(k) in ("unknown", "uncertain")}
    needed.update(states)
    allowed = needed.copy()
    if row.get("capture_complete") == "no":
        allowed.add("capture_complete")
        # A documented failure or non-execution already explains no capture.
        if row["status"] in VALID:
            needed.add("capture_complete")
            states.add("capture_complete")
    if (not needed <= why.keys() <= allowed
            or any(not item["reason"].strip() for item in why.values())
            or any(why[k]["kind"] == "not_applicable" for k in states)):
        raise Failure("invalid_scope", field="uncertainty_reasons")
    for field in ("failure_reason", "retry_reason", "observed_condition_note",
                  "configuration_deviation", "displayed_locator"):
        if row.get(field) is not None and not row[field].strip():
            raise Failure("invalid_scope", field=field)


def _project(row, path, digest):
    why = row["uncertainty_reasons"].copy()
    missing = why.pop("raw_text", None)
    why.pop("raw_input_path", None)
    if path is None:
        why.update(raw_path=missing, raw_sha256=missing)
    shared = {k: row[k] for k in ("slot_id", "timestamp", "failure_reason",
                                 "citation_observable", "capture_complete",
                                 "configuration_deviation")}
    shared.update(raw_path=path, raw_sha256=digest)
    attempt = None
    if row["attempt_id"] is not None:
        attempt = dict(shared, attempt_id=row["attempt_id"], attempt_no=int(row["attempt_no"]),
                       status=row["status"], retry_reason=row["retry_reason"],
                       observed_condition_note=row["observed_condition_note"],
                       uncertainty_reasons=why.copy())
    why.pop("retry_reason", None)
    why.pop("attempt_no", None)
    if "attempt_id" in why:
        why["selected_attempt_id"] = why.pop("attempt_id")
    run = dict(shared, run_id=row["run_id"], run_status=row["status"],
               selected_attempt_id=row["attempt_id"], uncertainty_reasons=why)
    return run, attempt


def _bind(table, key, value, field):
    if table.setdefault(key, value) != value:
        raise Failure("conflict", field=field)


def _pending(kind, key, field, reason):
    return dict(pending_id="P." + sha256(encode([kind, key, field])).hexdigest(),
                object_type=kind, object_id=key, field=field, reason=reason,
                source_ref=None, uncertainty_reasons={"source_ref": ABSENT})


class Draft:
    def __init__(self, data):
        self.plan = loads(data)
        self.study = self.plan["study_id"]
        self.digest = sha256(data).hexdigest()
        self.slots = {s["slot_id"]: s for s in self.plan["slots"]}
        self.windows = {c["condition_id"]: window(c) for c in self.plan["conditions"]}
        self.gold = {g["gold_snapshot_id"]: validity(g) for g in self.plan["gold_snapshots"]}
        self.check_scope = {g["gold_snapshot_id"] for g in self.plan["gold_snapshots"]
                            if g["validity_state"] != "yes" or g["channel_scope"] is not None}
        self.readers = Readers()
        self.files = {"plan.json": data}
        self.size = len(data)
        self.current = self.parent = None
        self.by_run = {}
        self.by_slot = {}
        self.events = {}
        self.ids = {}
        self.runs = {}
        self.unattempted = {}
        self.citations = {}
        self.locations = {}

    def _asset(self, name, data):
        if name not in self.files:
            self.size += len(data)
            if self.size > BATCH_LIMIT:
                raise Failure("resource_limit")
        _bind(self.files, name, data, "asset")

    def _raw(self, row, read):
        text = row["raw_text"]
        data = None if text is None else text.encode()
        if row["raw_input_path"] is not None:
            original = read(row)
            try:
                original.decode("utf-8")
            except UnicodeError:
                raise Failure("parse_error", field="raw_input_path") from None
            if not original or (data is not None and original != data):
                raise Failure("integrity_error", field="raw_input_path")
            data = original
        if data is None:
            return None, None
        path = raw_name(row)
        self._asset(path, data)
        return path, sha256(data).hexdigest()

    def _observe(self, row, read, location):
        reasons(row)
        sid, rid = row["slot_id"], row["run_id"]
        if sid not in self.slots:
            raise Failure("dangling_ref", field="slot_id")
        _bind(self.by_slot, sid, rid, "run_id")
        _bind(self.by_run, rid, sid, "slot_id")
        number = row["attempt_no"]
        if number is None and "yes" in (row["capture_complete"], row["citation_observable"]):
            raise Failure("invalid_state", field="status")
        if number is None:
            # Run has no observed_condition_note column. Still protect this input
            # when the same not_run business key is supplied in a child version.
            _bind(self.unattempted, sid, row["observed_condition_note"], "observed_condition_note")
        if number is not None:
            if number > 10000:
                raise Failure("resource_limit", field="attempt_no")
            number = int(number)
            _bind(self.ids, row["attempt_id"], (sid, number), "attempt_id")
            if len(self.ids) > 10000:
                raise Failure("resource_limit", field="attempts")
        run, event = _project(row, *self._raw(row, read))
        if number in (None, 1):
            _bind(self.runs, sid, run, "slot_id")
        if event:
            _bind(self.events, (sid, number), event, "attempt_no")
            self.locations[sid, number] = location

    def _cite(self, item):
        reasons(item)
        run = self.runs[self.by_run[item["run_id"]]]
        if run["citation_observable"] == "no" and item["display_status"] == "displayed":
            raise Failure("invalid_state", field="citation_observable")
        if item["evidence_id"] is not None:
            raise Failure("dangling_ref", field="evidence_id")
        if item["position"] is not None:
            item["position"] = int(item["position"])
        _bind(self.citations, item["citation_id"], item, "citation_id")

    def _sequence(self, keys):
        # Earlier versions have already passed. Check each newly supplied
        # event against its explicit predecessor, regardless of input order.
        for key in sorted(keys):
            sid, n = key
            with located(self.locations[key]):
                instant = utc(self.events[key]["timestamp"])
                if n > 1:
                    prior = self.events.get((sid, n-1))
                    if prior is None:
                        raise Failure("invalid_state", field="attempt_no")
                    if instant < utc(prior["timestamp"]):
                        raise Failure("invalid_state", field="timestamp")
                else:
                    slot = self.slots[sid]
                    start, end = self.windows[slot["condition_id"]]
                    if not start <= instant < end:
                        raise Failure("invalid_state", field="timestamp")
                    for gid in slot["gold_snapshot_ids"]:
                        left, right = self.gold[gid]
                        if (left and instant < left) or (right and instant >= right):
                            raise Failure("invalid_gold", field="gold_snapshot_ids")

    def append(self, number, fmt, main, table, read):
        key = version(number)
        if ((self.current is None and number != INITIAL)
                or (self.current and key <= version(self.current))):
            raise Failure("conflict", field="data_version")
        if fmt not in ("csv", "jsonl") or (fmt == "jsonl" and table is not None):
            raise Failure("invalid_argument")
        name = prefix(self.study, number)
        meta = dict(data_version=number, parent_data_version=self.current,
                    plan_digest=self.digest, format=fmt, citations=table is not None)
        self._asset(name + ".json", encode(meta))
        self._asset(name + ".runs." + fmt, main)
        if table is not None:
            self._asset(name + ".citations.csv", table)
        first, seen, cited = set(), set(), set()

        def add_citation(item):
            if item["citation_id"] in cited:
                raise Failure("duplicate_key", field="citation_id")
            cited.add(item["citation_id"])
            self._cite(item)

        kind = "RunInput" if fmt == "csv" else "RunEnvelope"
        for row, location in self.readers.rows(main, kind):
            with located(location):
                identity = row["slot_id"], row["attempt_no"]
                if identity in seen:
                    raise Failure("duplicate_key", field="attempt_no")
                seen.add(identity)
                self._observe(row, read, location)
                if row["attempt_no"] == 1 and row["status"] in VALID:
                    first.add(row["run_id"])
                for item in row.get("citations", ()):
                    if (row["attempt_no"] != 1 or row["status"] not in VALID
                            or item["run_id"] != row["run_id"]):
                        raise Failure("invalid_state", field="citations")
                    add_citation(item)
        self._sequence((s, int(n)) for s, n in seen if n is not None)
        if table is not None:
            for item, location in self.readers.rows(table, "Citation"):
                with located(location):
                    if item["run_id"] not in first:
                        raise Failure("dangling_ref", field="run_id")
                    add_citation(item)
        self.parent, self.current = self.current, number

    def _pending(self):
        yield _pending("study", self.study, "governance_population_state", "Review population and scope.")
        if self.plan["demand_population_state"] != "no":
            yield _pending("study", self.study, "demand_assessments", "Review demand assessments.")
        for sid in sorted(self.slots):
            slot = self.slots[sid]
            if (slot["expected_facts_state"] == "unknown"
                    or self.check_scope.intersection(slot["gold_snapshot_ids"])):
                yield _pending("slot", sid, "gold_snapshot_ids", "Review validity and channel scope.")
            if sid not in self.runs:
                yield _pending("slot", sid, "run", "No observation supplied.")
                continue
            run = self.runs[sid]
            if run["run_status"] in VALID:
                rid = run["run_id"]
                yield _pending("run", rid, "run_annotation", "Review labels, facts and coverage.")
                yield _pending("run", rid, "citations", "Review display inventory and sources.")
                if run["capture_complete"] != "yes":
                    yield _pending("run", rid, "capture_complete", "Verify incomplete capture.")

    def payload(self):
        why = dict(migration_ref=ABSENT, governance_as_of=PENDING,
                   governance_population_state=PENDING)
        if self.parent is None:
            why["parent_data_version"] = ABSENT
        dataset = dict(plan=self.plan, plan_digest=self.digest, digest_algorithm="sha256-plan-v2",
                       data_version=self.current, parent_data_version=self.parent,
                       annotation_version=INITIAL, bundle_state="draft", migration_ref=None,
                       governance_population_state="unknown", governance_as_of=None,
                       uncertainty_reasons=why, pending_items=list(self._pending()),
                       runs=[self.runs[k] for k in sorted(self.runs)],
                       attempts=[self.events[k] for k in sorted(self.events)],
                       citations=[self.citations[k] for k in sorted(self.citations)],
                       **{key: [] for key in EMPTY})
        data = encode(dataset)
        reread = loads(data)
        admit(validator("Dataset"), reread)
        if encode(reread) != data:
            raise Failure("integrity_error")
        return {**self.files, "dataset.json": data}
