"""Workspace boundary for private human review and freeze."""

import re

from . import annotation
from .contract import loads
from .drafts import prefix
from .exchange import require
from .storage import publish
from .storage.imports import Batch, check_version
from .storage.manifest import MANIFEST, manifest, parse
from .transfers import _control
from .validation.diagnostics import Failure
from .validation.paths import fold, relative


def dataset(batch, path, expected):
    names = set(parse(_control(batch, path)))
    require({"plan.json", "dataset.json"} <= names, "invalid_state")
    for name in names - {"plan.json", "dataset.json"}:
        require(re.fullmatch(r"raw/[A-Za-z0-9_-]+\.txt|provenance/[A-Za-z0-9_.-]+", name),
                "integrity_error")
    files = batch.package(path, [names])
    return files, annotation.replay(files, expected)


def asset_reader(batch, folder):
    root = batch.ws.name(folder)
    with batch.ws.directory(relative(root)):
        pass

    def read(name, required):
        try:
            return batch.read(batch.ws.name(root + "/" + name)).data
        except FileNotFoundError:
            if required:
                raise Failure("integrity_error") from None
            return None

    return read


def execute(ws, operation, bundle, out, expected_plan_sha256=None, data_version=None,
            input=None, assets=None):
    require(expected_plan_sha256 is not None, "anchor_missing")
    target = ws.name(out)
    require(fold(target.split("/")[-1]) not in {MANIFEST, "plan.json", "dataset.json", "sidecar.json"},
            "unsafe_path")
    exists = ws.target(target)
    batch = Batch(ws)
    reader = asset_reader(batch, assets) if assets is not None else None
    raw = batch.read(ws.name(input)).data if input is not None else None
    parent, anchor = dataset(batch, ws.name(bundle), expected_plan_sha256)
    data = loads(parent["dataset.json"])
    study = data["plan"]["study_id"]
    markers = []
    if operation == "annotation-export":
        files = annotation.export(parent)
    else:
        require((operation == "freeze") == (raw is None), "invalid_argument")
        files = annotation.advance(parent, data_version, raw, reader)
        markers.append(prefix(study, data_version) + ".json")
        if raw is not None:
            markers.append(annotation.view_marker(study, loads(raw)["annotation_version"]))
    manifest(files)
    existing = Batch(ws)

    def inspect(path):
        require(ws.exists(path + "/" + MANIFEST), "conflict")
        if markers:
            return dataset(existing, path, expected_plan_sha256)[0]
        return existing.package(path, [annotation.LAYOUT])

    def stable():
        if not existing.sources:
            for marker in markers:
                check_version(ws, target, marker)
        for group in (batch, existing):
            yield from group.sources.values()
            group.check_layouts()

    if not exists:
        for marker in markers:
            check_version(ws, target, marker)
    return anchor, publish(ws, study, target, stable(), files, inspect)
