"""Read large immutable inventories in pinned directories, one pass per check."""

from collections import defaultdict
from hashlib import sha256
import os

from ..contract import FILE_LIMIT
from ..validation.diagnostics import Failure
from ..validation.paths import relative
from .imports import Batch
from .manifest import MANIFEST, _inventory, parse
from .resolver import Source, _signature


class AnalysisBatch(Batch):
    """A complete manifest fixes all names before any bulk read.

    Check exact spelling and absence of aliases by whole-tree inventory before
    and after each pass. Retain the resolver's directory and file handle checks.
    """

    def _pass(self, base, hashes, first):
        from . import windows

        _inventory(self.ws, relative(base), hashes)
        folders = defaultdict(list)
        for name in hashes:
            folders[relative(name)[:-1]].append(name)
        for folder, names in folders.items():
            with self.ws.directory((*relative(base), *folder)) as path:
                for name in names:
                    full = base + "/" + name
                    leaf = path / relative(name)[-1]
                    before = _signature(leaf.lstat())
                    if before[2] > FILE_LIMIT or first and before[2] > self.remaining:
                        raise Failure("resource_limit")
                    with windows.opened(leaf) as fd:
                        if _signature(os.fstat(fd)) != before:
                            raise Failure("unsafe_path")
                        data = bytearray()
                        while block := os.read(fd, 65536):
                            data.extend(block)
                            if len(data) > before[2]:
                                raise Failure("integrity_error")
                        if (len(data) != before[2] or _signature(os.fstat(fd)) != before
                                or _signature(leaf.lstat()) != before
                                or sha256(data).hexdigest() != hashes[name]):
                            raise Failure("integrity_error")
                        if first:
                            self.remaining -= len(data)
                            self.sources[full] = Source(full, before, bytes(data))
                        elif before != self.sources[full].identity or data != self.sources[full].data:
                            raise Failure("integrity_error")
        self.ws.recheck(self.sources[base + "/" + MANIFEST])
        _inventory(self.ws, relative(base), hashes)

    def frozen_files(self, base, names):
        if len(names) < 256:
            return self.package(base, [names])
        hashes = parse(self.read(base + "/" + MANIFEST).data)
        if hashes.keys() != names:
            raise Failure("integrity_error")
        try:
            self._pass(base, hashes, True)
            self._pass(base, hashes, False)
        except FileNotFoundError:
            raise Failure("integrity_error") from None
        self.large = base, hashes
        return {n: self.sources[base + "/" + n].data for n in names}

    def stable(self):
        large = getattr(self, "large", None)
        if large:
            try:
                self._pass(*large, False)
            except FileNotFoundError:
                raise Failure("integrity_error") from None
        for name, source in self.sources.items():
            if not large or not name.startswith(large[0] + "/"):
                yield source
        self.check_layouts()
