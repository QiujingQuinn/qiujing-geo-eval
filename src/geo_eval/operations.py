"""Prospective plans and replayable draft snapshots."""

from hashlib import sha256

from .contract import loads
from .drafts import Draft, EMPTY, prefix, raw_name, version
from .exchange import _original
from .planner import compare, prepare
from .storage import publish
from .storage.imports import Batch, check_version
from .storage.manifest import manifest, verified
from .validation.diagnostics import Failure
from .validation.paths import fold

BASE = {"plan.json", "plan-sha256.txt", "provenance/spec.json"}
LAYOUTS = [BASE, BASE | {"provenance/queries.csv"}]


def _payload(plan):
    return {"plan.json": plan.data, "plan-sha256.txt": (plan.digest + "\n").encode(),
            **{"provenance/" + k: v for k, v in plan.originals.items()}}


def _plan_files(files, expected):
    plan = prepare(files["provenance/spec.json"], files.get("provenance/queries.csv"))
    if _payload(plan) != files:
        raise Failure("integrity_error")
    if loads(plan.data)["anchor_origin"] != "prospective":
        raise Failure("analysis_incomplete", field="anchor_origin")
    return files, compare(plan, expected)


def _inspect(ws, path, expected=None):
    return _plan_files(verified(ws, path, LAYOUTS), expected)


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


def _draft_header(data):
    if not isinstance(data, dict):
        raise Failure("invalid_schema")
    if (data.get("bundle_state") != "draft" or data.get("migration_ref") is not None
            or data.get("plan_revision_ref") is not None or any(data.get(k) for k in EMPTY)):
        raise Failure("analysis_incomplete", field="dataset")
    for key in ("runs", "attempts"):
        if isinstance(data.get(key), list) and len(data[key]) > 10000:
            raise Failure("resource_limit", field=key)
    return True


def _replay(files, expected, *, proofs=None):
    data = _original("Dataset", files["dataset.json"], _draft_header, proofs)
    plan = prepare(files["plan.json"])
    status = compare(plan, expected, data)
    if data["plan"]["anchor_origin"] != "prospective":
        raise Failure("analysis_incomplete", field="anchor_origin")
    if data.get("plan_digest") != plan.digest:
        raise Failure("integrity_error", field="plan_digest")
    draft = Draft(plan.data)
    chain = []
    number = data.get("data_version")
    while number is not None:
        key = version(number)
        name = prefix(draft.study, number)
        meta = loads(files[name + ".json"])
        if not isinstance(meta, dict) or meta.get("format") not in ("csv", "jsonl"):
            raise Failure("integrity_error")
        chain.append((number, name, meta))
        number = meta["parent_data_version"]
        if number is not None and version(number) >= key:
            raise Failure("conflict", field="parent_data_version")
    if not chain:
        raise Failure("invalid_schema")
    for number, name, meta in reversed(chain):
        fmt = meta["format"]
        table = files[name + ".citations.csv"] if meta["citations"] else None
        draft.append(number, fmt, files[name + ".runs." + fmt], table,
                     lambda row: files[raw_name(row)])
    if draft.payload(proofs=proofs) != files:
        raise Failure("integrity_error")
    return draft, status


def _draft(batch, path, expected):
    files = batch.package(path)
    try:
        draft, status = _replay(files, expected)
    except KeyError:
        raise Failure("integrity_error") from None
    return files, draft, status


def import_runs(ws, plan, input, format, out, data_version, expected_plan_sha256=None,
                citations=None, parent=None, dry_run=False):
    if expected_plan_sha256 is None:
        raise Failure("anchor_missing")
    target, source = ws.name(out), ws.name(input)
    if fold(target.split("/")[-1]) in {"manifest.sha256", "plan.json", "dataset.json"}:
        raise Failure("unsafe_path")
    directory = ws.name(plan)
    if parent is not None:
        parent = ws.name(parent)
    if citations is not None:
        citations = ws.name(citations)
    exists = ws.target(target)
    if format not in ("csv", "jsonl") or (format == "jsonl" and citations is not None):
        raise Failure("invalid_argument")
    batch = Batch(ws)
    plans, _ = _plan_files(batch.package(directory, LAYOUTS), expected_plan_sha256)
    if parent is None:
        draft = Draft(plans["plan.json"])
    else:
        _, draft, _ = _draft(batch, parent, expected_plan_sha256)
        if draft.files["plan.json"] != plans["plan.json"]:
            raise Failure("integrity_error")
    folder = source.rpartition("/")[0]

    def inbox(row):
        name = row["raw_input_path"]
        try:
            return batch.read(ws.name(folder + "/" + name if folder else name)).data
        except OSError:
            raise Failure("io_error", field="raw_input_path") from None

    main = batch.read(source).data
    table = batch.read(citations).data if citations is not None else None
    draft.append(data_version, format, main, table, inbox)
    files = draft.payload()
    manifest(files)  # Include normalized payload and the complete inventory even in dry runs.
    marker = prefix(draft.study, data_version) + ".json"
    existing = Batch(ws)

    def inspect(path):
        if not ws.exists(path + "/manifest.sha256"):
            if ws.exists(path + "/dataset.json") or ws.exists(path + "/plan.json"):
                raise Failure("integrity_error")
            raise Failure("conflict")
        return _draft(existing, path, expected_plan_sha256)[0]

    def inputs():
        # publish consumes this after staging or after full no-op verification,
        # while still holding the study lock. Dry runs consume it without writes.
        if not existing.sources:
            check_version(ws, target, marker)
        yield from batch.sources.values()
        yield from existing.sources.values()
        batch.check_layouts()
        existing.check_layouts()

    if not exists:
        check_version(ws, target, marker)
    if dry_run:
        if exists and inspect(target) != files:
            raise Failure("conflict")
        lock = "locks/" + sha256(draft.study.encode()).hexdigest() + ".lock"
        if ws.exists("locks") and ws.exists(lock):
            raise Failure("lock_busy")
        for item in inputs():
            ws.recheck(item)
        if ws.target(target) != exists:
            raise Failure("conflict")
        return "no_op" if exists else "dry_run"
    return publish(ws, draft.study, target, inputs(), files, inspect)


def inspect_bundle(ws, bundle, expected_plan_sha256=None, require_frozen=False):
    from .transfers import exchange
    from .review import dataset

    path = ws.name(bundle)
    if require_frozen and expected_plan_sha256 is None:
        raise Failure("anchor_missing")
    if ws.exists(path + "/sidecar.json"):
        if expected_plan_sha256 is not None:
            raise Failure("invalid_argument")
        exchange(Batch(ws), path)
        return "unanchored", "sidecar"
    if ws.exists(path + "/dataset.json") and not ws.exists(path + "/plan-sha256.txt"):
        files, status = dataset(Batch(ws), path, expected_plan_sha256)
        if loads(files["dataset.json"])["bundle_state"] == "frozen":
            return status, "frozen"
        kind = "historical_draft" if "provenance/migration.json" in files else "draft"
    else:
        _, status = _inspect(ws, path, expected_plan_sha256)
        kind = "plan_only"
    if require_frozen:
        raise Failure("analysis_incomplete", anchor_status=status)
    return status, kind


def validate(ws, bundle, expected_plan_sha256=None, require_frozen=False):
    return inspect_bundle(ws, bundle, expected_plan_sha256, require_frozen)[0]
