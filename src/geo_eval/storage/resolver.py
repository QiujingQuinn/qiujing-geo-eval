"""Explicit workspace boundary and bounded, stable reads."""

from contextlib import contextmanager, ExitStack
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import re
import stat

from ..contract import FILE_LIMIT
from ..validation.diagnostics import Failure
from ..validation.paths import component, fold, relative

if os.name == "nt":
    from . import windows

BATCH_LIMIT = 100 * 1024**2
RESERVED = {"locks", "staging", "independent-anchors", ".git", ".venv"}


@dataclass(frozen=True)
class Source:
    name: str
    identity: tuple
    data: bytes

    @property
    def digest(self):
        return sha256(self.data).hexdigest()


def _signature(info):
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_ino:
        raise Failure("unsafe_path")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _pieces(raw):
    raw = os.fspath(raw).replace("\\", "/")
    if raw.startswith("/") or not raw:
        raise Failure("unsafe_path")
    drive = raw[:3] if re.match("^[a-zA-Z]:/", raw) else ""
    return drive.upper(), relative(raw[len(drive):])


def _exists(parent, name):
    found = False
    wanted = fold(name)
    with os.scandir(parent) as entries:
        for entry in entries:
            if fold(entry.name) == wanted:
                if name != entry.name or found:
                    raise Failure("unsafe_path")
                found = True
    # Short names and other Windows aliases must not bypass exact spelling.
    try:
        info = (parent / name).lstat()
    except FileNotFoundError:
        if found:
            raise Failure("unsafe_path") from None
        return False
    if not found or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise Failure("unsafe_path")
    return True


class Workspace:
    def __init__(self, root):
        if os.name != "nt":
            raise Failure("unsafe_path")
        if os.fspath(root) == ".":
            root = Path.cwd()
        drive, parts = _pieces(root)
        self.root = (Path(drive) if drive else Path.cwd()).joinpath(*parts)
        source = Path(__file__).absolute().parents[3]
        if (self.root.is_relative_to(source) or source.is_relative_to(self.root)
                or any(fold(part) in RESERVED for part in self.root.parts[1:])
                or not re.fullmatch(r"[A-Z]:\\", self.root.anchor)):
            raise Failure("unsafe_path")
        windows.local(self.root.anchor)
        self.identities = {}
        with self.directory() as path:
            if _exists(path, "manifest.sha256"):
                raise Failure("unsafe_path")

    def name(self, raw):
        drive, parts = _pieces(raw)
        if drive:
            offset = len(self.root.parts) - 1
            if drive != self.root.anchor.replace("\\", "/") or parts[:offset] != self.root.parts[1:]:
                raise Failure("unsafe_path")
            parts = parts[offset:]
        if not parts or any(fold(part) in RESERVED for part in parts):
            raise Failure("unsafe_path")
        return "/".join(parts)

    @contextmanager
    def directory(self, parts=(), create=False):
        """Pin each directory, rejecting unexpected replacement across opens."""
        with ExitStack() as stack:
            path = Path(self.root.anchor)
            root_depth = len(self.root.parts) - 1
            for level, part in enumerate((None, *self.root.parts[1:], *parts)):
                if part is not None:
                    component(part)
                    if level > root_depth and not _exists(path, part):
                        if not create:
                            raise FileNotFoundError
                        try:
                            (path / part).mkdir()
                        except FileExistsError:
                            if not _exists(path, part):
                                raise Failure("unsafe_path") from None
                    path = path / part
                ident = stack.enter_context(windows.opened(
                    path, directory=True, private=level >= root_depth))
                if self.identities.setdefault(path, ident) != ident:
                    raise Failure("unsafe_path")
                if level <= root_depth:
                    # Only probe the marker's metadata on pinned ancestors.
                    # Never enumerate unrelated siblings outside the workspace.
                    # Descending into a bundle for validation must remain possible.
                    try:
                        (path / "manifest.sha256").lstat()
                    except FileNotFoundError:
                        pass
                    else:
                        raise Failure("unsafe_path")
            yield path

    def exists(self, name):
        *parts, leaf = relative(name)
        with self.directory(parts) as parent:
            return _exists(parent, leaf)

    def read(self, name, remaining=BATCH_LIMIT):
        *parts, leaf = relative(name)
        with self.directory(parts) as parent:
            path = parent / leaf
            if not _exists(parent, leaf):
                raise FileNotFoundError
            original = _signature(path.lstat())
            if original[2] > min(FILE_LIMIT, remaining):
                raise Failure("resource_limit")
            with windows.opened(path) as fd:
                if _signature(os.fstat(fd)) != original:
                    raise Failure("unsafe_path")
                data = bytearray()
                while block := os.read(fd, 65536):
                    if len(data) + len(block) > original[2]:
                        raise Failure("integrity_error")
                    data.extend(block)
                if (len(data) != original[2] or _signature(os.fstat(fd)) != original
                        or _signature(path.lstat()) != original):
                    raise Failure("integrity_error")
            return Source(name, original, bytes(data))

    def recheck(self, source):
        try:
            current = self.read(source.name)
        except FileNotFoundError:
            raise Failure("integrity_error") from None
        if current.identity != source.identity or source.digest != current.digest:
            raise Failure("integrity_error")

    def write(self, name, data):
        if len(data) > FILE_LIMIT:
            raise Failure("resource_limit")
        *parts, leaf = relative(name)
        with self.directory(parts, create=True) as parent:
            if _exists(parent, leaf):
                raise FileExistsError
            with windows.opened(parent / leaf, create=True) as fd:
                view = memoryview(data)
                while view:
                    n = os.write(fd, view)
                    if n <= 0:
                        raise OSError
                    view = view[n:]
                os.fsync(fd)

    @contextmanager
    def hold_lock(self, source, *, release=False):
        *parts, leaf = relative(source.name)
        with self.directory(parts) as parent:
            if not _exists(parent, leaf):
                raise Failure("integrity_error")
            with windows.opened(parent / leaf, remove=release) as fd:
                if (_signature(os.fstat(fd)) != source.identity
                        or os.read(fd, len(source.data)+1) != source.data):
                    raise Failure("integrity_error")
                yield

    def unlock(self, source):
        with self.hold_lock(source, release=True):
            pass

    def target(self, name):
        parts = relative(name)
        if any(fold(part) in RESERVED for part in parts):
            raise Failure("unsafe_path")
        for i in range(1, len(parts)):
            with self.directory(parts[:i]) as path:
                if any(_exists(path, item) for item in ("manifest.sha256", "plan.json", "dataset.json")):
                    raise Failure("unsafe_path")
        return self.exists(name)

    def commit(self, stage, destination):
        *parts, leaf = relative(destination)
        source_dir, source_name = relative(stage)
        with self.directory((source_dir,)) as src, self.directory(parts) as dst:
            with self.directory((source_dir, source_name)) as path:
                if path.stat().st_dev != dst.stat().st_dev:
                    raise Failure("unsafe_path")
            try:
                # On Windows os.rename uses MoveFileExW without REPLACE_EXISTING
                # or COPY_ALLOWED. Never emulate this using an existence probe.
                os.rename(src / source_name, dst / leaf)
            except FileExistsError:
                raise Failure("conflict") from None
