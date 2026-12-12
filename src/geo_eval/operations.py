"""Supported operations on a plan snapshot. No run import or freeze."""

from .contract import loads
from .planner import compare, prepare
from .storage import publish
from .storage.manifest import verified
from .validation.diagnostics import Failure

BASE = {"plan.json", "plan-sha256.txt", "provenance/spec.json"}
LAYOUTS = [BASE, BASE | {"provenance/queries.csv"}]


def _payload(plan):
    return {"plan.json": plan.data, "plan-sha256.txt": (plan.digest + "\n").encode(),
            **{"provenance/" + k: v for k, v in plan.originals.items()}}


def _inspect(ws, path, expected=None):
    files = verified(ws, path, LAYOUTS)
    plan = prepare(files["provenance/spec.json"], files.get("provenance/queries.csv"))
    if _payload(plan) != files:
        raise Failure("integrity_error")
    if loads(plan.data)["anchor_origin"] != "prospective":
        raise Failure("analysis_incomplete", field="anchor_origin")
    return files, compare(plan, expected)


def plan(ws, spec, out, queries=None):
    names = [ws.name(spec)]
    if queries is not None:
        names.append(ws.name(queries))
    target = ws.name(out)
    inputs = [ws.read(name) for name in names]
    result = prepare(*(source.data for source in inputs))
    if loads(result.data)["anchor_origin"] != "prospective":
        raise Failure("analysis_incomplete", field="anchor_origin")
    return publish(ws, result.study, target, inputs, _payload(result),
                   lambda path: _inspect(ws, path)[0])


def validate(ws, bundle, expected_plan_sha256=None, require_frozen=False):
    path = ws.name(bundle)
    if require_frozen and expected_plan_sha256 is None:
        raise Failure("anchor_missing")
    if ws.exists(path + "/dataset.json") and not ws.exists(path + "/plan-sha256.txt"):
        raise Failure("analysis_incomplete", field="dataset")
    _, status = _inspect(ws, path, expected_plan_sha256)
    if require_frozen:
        raise Failure("analysis_incomplete", anchor_status=status)
    return status
