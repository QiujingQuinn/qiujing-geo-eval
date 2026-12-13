"""Read-only indexes over the selected, replayed annotation view."""

from types import MappingProxyType
from dataclasses import dataclass
from collections import defaultdict

VALID = ("success", "zero_result", "refusal")
TECHNICAL = ("timeout", "error", "inaccessible")


def readonly(value):
    if isinstance(value, dict):
        return MappingProxyType({k: readonly(v) for k, v in value.items()})
    if isinstance(value, list):
        return tuple(map(readonly, value))
    return value


def index(rows, key):
    return MappingProxyType({row[key]: row for row in rows})


@dataclass(frozen=True)
class Sample:
    slot: object
    run: object
    query: object
    annotation: object
    facts: tuple
    coverage: tuple
    citations: tuple
    edges: tuple
    joints: tuple
    attempts: tuple

    @property
    def rid(self):
        return self.run["run_id"]

    @property
    def valid(self):
        return self.run["run_status"] in VALID


@dataclass(frozen=True)
class View:
    data: object
    samples: tuple
    gold: object
    targets: object
    sources: object

    @property
    def plan(self):
        return self.data["plan"]


def _project(dataset):
    """Internal projection. The analysis boundary must verify all relations first."""
    data = readonly(dataset)
    plan = data["plan"]
    runs = index(data["runs"], "slot_id")
    annotations = index(data["run_annotations"], "run_id")
    queries = {(q["query_id"], q["query_version"]): q for q in plan["queries"]}
    tables = []
    for name in ("claim_instances", "expected_coverage", "citations",
                 "claim_evidence_links", "joint_support", "attempts"):
        rows = defaultdict(list)
        for row in data[name]:
            rows[row["slot_id" if name == "attempts" else "run_id"]].append(row)
        tables.append(rows)
    samples = []
    for slot in plan["slots"]:
        sid = slot["slot_id"]
        run = runs[sid]
        rid = run["run_id"]
        query = queries[slot["query_id"], slot["query_version"]]
        samples.append(Sample(slot, run, query, annotations.get(rid),
                              *(tuple(t.get(rid, ())) for t in tables[:-1]),
                              tuple(tables[-1].get(sid, ()))))
    sources = {(s["evidence_id"], s["evidence_version"]): s for s in data["sources"]}
    return View(data, tuple(samples), index(plan["gold_snapshots"], "gold_snapshot_id"),
                index(plan["target_source_sets"], "set_id"), MappingProxyType(sources))
