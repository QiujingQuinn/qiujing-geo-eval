"""Import-specific inventory and accounting over the NTFS workspace."""

import os
import re
import stat

from .manifest import MANIFEST, _inventory, parse, verified
from .resolver import BATCH_LIMIT, RESERVED
from ..validation.diagnostics import Failure
from ..validation.paths import component, fold, relative

_ASSET = re.compile(r"raw/[a-f0-9]{64}\.txt|provenance/import-[a-f0-9]{64}"
                    r"\.(?:json|runs\.csv|runs\.jsonl|citations\.csv)")


class Batch:
    """Charge distinct inputs before reading. Retain handles' signatures for publish."""

    def __init__(self, ws):
        self.ws = ws
        self.directory = ws.directory
        self.recheck = ws.recheck
        self.sources = {}
        self.layouts = {}
        self.remaining = BATCH_LIMIT

    def read(self, name, remaining=BATCH_LIMIT):
        if name not in self.sources:
            source = self.ws.read(name, min(remaining, self.remaining))
            self.sources[name] = source
            self.remaining -= len(source.data)
        return self.sources[name]

    def package(self, path, layouts=None):
        if layouts is None:
            try:
                control = self.read(path + "/" + MANIFEST)
            except FileNotFoundError:
                raise Failure("integrity_error") from None
            names = set(parse(control.data))
            if not {"dataset.json", "plan.json"} <= names:
                raise Failure("integrity_error")
            if any(not _ASSET.fullmatch(n) for n in names - {"dataset.json", "plan.json"}):
                raise Failure("analysis_incomplete", field="provenance")
            layouts = [names]
        files = verified(self, path, layouts)
        self.layouts[path] = set(files)
        return files

    def check_layouts(self):
        for path, layout in self.layouts.items():
            _inventory(self.ws, relative(path), layout)


def check_version(ws, target, marker):
    """Inspect directory names only in this explicit private workspace.

    Committed imports carry a study/version-specific provenance filename.
    Never descend into a package, runtime directory or link to find snapshots.
    """
    pending = [()]
    while pending:
        parts = pending.pop()
        base = "/".join(parts)
        if base == target:
            continue
        with ws.directory(parts) as directory:
            if base and ws.exists(base + "/" + MANIFEST):
                if ws.exists(base + "/dataset.json") and ws.exists(base + "/provenance"):
                    if ws.exists(base + "/" + marker):
                        raise Failure("conflict", field="data_version")
                continue
            with os.scandir(directory) as entries:
                for entry in entries:
                    if fold(entry.name) in RESERVED:
                        continue
                    info = entry.stat(follow_symlinks=False)
                    if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                        raise Failure("unsafe_path")
                    if stat.S_ISDIR(info.st_mode):
                        pending.append((*parts, component(entry.name)))
