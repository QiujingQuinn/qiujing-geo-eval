"""File boundary for historical bundles and private Claim Matrix sidecars."""

import re

from . import history, legacy, matrix
from .contract import loads
from .drafts import prefix
from .exchange import digest, require
from .legacy_contract import inventory
from .storage import publish
from .storage.imports import Batch, check_version
from .storage.manifest import MANIFEST, manifest, parse
from .validation.diagnostics import Failure
from .validation.paths import fold


def _control(batch, path):
    try:
        return batch.read(path + "/" + MANIFEST).data
    except FileNotFoundError:
        raise Failure("integrity_error") from None


def historical(batch, path, expected):
    names = set(parse(_control(batch, path)))
    require({"plan.json", "dataset.json"} <= names, "invalid_state")
    for name in names - {"plan.json", "dataset.json"}:
        require(re.fullmatch(r"raw/[A-Za-z0-9_-]+\.txt|provenance/[A-Za-z0-9_.-]+", name),
                "integrity_error")
    files = batch.package(path, [names])
    return files, history.replay(files, expected)


def exchange(batch, path):
    files = batch.package(path, [matrix.LAYOUT])
    require(files == matrix.sidecar(files[matrix.INPUT], files[matrix.MAPPING]), "integrity_error")
    return files


def _commit(batch, out, files):
    ws = batch.ws
    target = ws.name(out)
    require(fold(target.split("/")[-1]) not in {MANIFEST, "dataset.json", "plan.json", "sidecar.json"},
            "unsafe_path")
    manifest(files)
    marker = None
    if "dataset.json" in files:
        data = loads(files["dataset.json"])
        study = data["plan"]["study_id"]
        marker = prefix(study, data["data_version"]) + ".json"
    else:
        study = "CM." + digest(files[matrix.INPUT])
    existing = Batch(ws)

    def inspect(path):
        if not ws.exists(path + "/" + MANIFEST):
            for label in ("dataset.json", "plan.json", "sidecar.json"):
                require(not ws.exists(path + "/" + label), "integrity_error")
            raise Failure("conflict")
        if marker:
            require(ws.exists(path + "/provenance") and
                    ws.exists(path + "/" + legacy.MIGRATION), "conflict")
            return historical(existing, path, None)[0]
        require(ws.exists(path + "/sidecar.json"), "conflict")
        return exchange(existing, path)

    def stable():
        if marker and not existing.sources:
            check_version(ws, target, marker)
        for inputs in (batch, existing):
            yield from inputs.sources.values()
            inputs.check_layouts()

    if not ws.target(target) and marker:
        check_version(ws, target, marker)
    return publish(ws, study, target, stable(), files, inspect)


def migrate_v1(ws, input, out, data_version, expected_v1_plan_sha256=None):
    require(expected_v1_plan_sha256 is not None, "anchor_missing")
    batch = Batch(ws)
    path = ws.name(input)
    control = _control(batch, path)
    files = batch.package(path, [set(inventory(control))])
    return _commit(batch, out, legacy.migrate(files, control, expected_v1_plan_sha256, data_version))


def revise_migrated_plan(ws, bundle, spec, out, data_version, author, reason, recorded_at,
                         expected_plan_sha256=None, expected_new_plan_sha256=None, assets=None):
    require(expected_plan_sha256 is not None and expected_new_plan_sha256 is not None, "anchor_missing")
    batch = Batch(ws)
    parent, _ = historical(batch, ws.name(bundle), expected_plan_sha256)
    root = ws.name(assets) if assets is not None else None

    def asset(name):
        require(root is not None, "integrity_error")
        try:
            return batch.read(ws.name(root + "/" + name)).data
        except FileNotFoundError:
            raise Failure("integrity_error") from None

    raw = batch.read(ws.name(spec)).data
    files = history.revise(parent, raw, data_version, expected_new_plan_sha256,
                           author, reason, recorded_at, asset)
    return _commit(batch, out, files)


def claim_matrix_import(ws, input, mapping, out):
    batch = Batch(ws)
    source = batch.read(ws.name(input)).data
    config = batch.read(ws.name(mapping)).data
    return _commit(batch, out, matrix.sidecar(source, config))
