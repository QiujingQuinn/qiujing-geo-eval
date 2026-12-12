"""Byte-level manifests. The caller supplies a separate payload allowlist."""

from hashlib import sha256
import os
import re
import stat

from ..contract import FILE_LIMIT
from ..validation.diagnostics import Failure
from ..validation.paths import component, fold, relative
from .resolver import BATCH_LIMIT

MANIFEST = "manifest.sha256"


def _names(names):
    seen = {}
    for name in names:
        parts = relative(name)
        if fold(parts[0]) == MANIFEST:
            raise Failure("integrity_error")
        for n in range(1, len(parts)+1):
            path = "/".join(parts[:n])
            marker = path, n == len(parts)
            if seen.setdefault(fold(path), marker) != marker:
                raise Failure("unsafe_path")


def manifest(files):
    _names(files)
    lines = bytearray()
    total = 0
    for name, data in sorted(files.items()):
        total += len(data)
        lines.extend(f"{sha256(data).hexdigest()}  {name}\n".encode())
        if len(data) > FILE_LIMIT or len(lines) > FILE_LIMIT or total+len(lines) > BATCH_LIMIT:
            raise Failure("resource_limit")
    return bytes(lines)


def parse(raw):
    if len(raw) > FILE_LIMIT:
        raise Failure("resource_limit")
    try:
        text = raw.decode("utf8")
    except UnicodeError:
        raise Failure("integrity_error") from None
    if not text.endswith("\n"):
        raise Failure("integrity_error")
    hashes = {}
    previous = ""
    pos = 0
    while pos < len(text):
        end = text.index("\n", pos)
        match = re.fullmatch(r"([a-f0-9]{64})  (.+)", text[pos:end])
        pos = end + 1
        if not match or match[2] <= previous:
            raise Failure("integrity_error")
        previous = match[2]
        hashes[previous] = match[1]
    _names(hashes)
    return hashes


def _inventory(ws, base, files):
    tree = {}
    for name in {*files, MANIFEST}:
        parts = relative(name)
        for i, part in enumerate(parts):
            tree.setdefault(parts[:i], {})[part] = i < len(parts)-1
    for parts, expected in tree.items():
        with ws.directory((*base, *parts)) as path, os.scandir(path) as entries:
            remaining = expected.copy()
            for entry in entries:
                name = component(entry.name)
                info = entry.stat(follow_symlinks=False)
                if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise Failure("unsafe_path")
                if name not in remaining:
                    raise Failure("integrity_error")
                if remaining.pop(name) != stat.S_ISDIR(info.st_mode):
                    raise Failure("unsafe_path")
            if remaining:
                raise Failure("integrity_error")


def verified(ws, base, layouts):
    """Require one complete known layout, including all intermediate dirs."""
    try:
        control = ws.read(base + "/" + MANIFEST)
        # A known layout fixes the maximum byte length before tokenization.
        largest = max(sum(67 + len(n.encode()) for n in layout) for layout in layouts)
        if len(control.data) > largest:
            raise Failure("integrity_error")
        hashes = parse(control.data)
        if set(hashes) not in layouts:
            raise Failure("integrity_error")
        _inventory(ws, relative(base), hashes)
        remaining = BATCH_LIMIT - len(control.data)
        sources = {}
        for name, digest in hashes.items():
            source = ws.read(base + "/" + name, remaining)
            remaining -= len(source.data)
            if source.digest != digest:
                raise Failure("integrity_error")
            sources[name] = source
        for source in (*sources.values(), control):
            ws.recheck(source)
        _inventory(ws, relative(base), hashes)
        return {name: source.data for name, source in sources.items()}
    except FileNotFoundError:
        raise Failure("integrity_error") from None
