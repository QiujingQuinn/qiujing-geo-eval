"""Single-writer transactions for logical snapshots."""

from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import secrets

from ..validation.diagnostics import Failure
from .manifest import MANIFEST, manifest as build_manifest, verified
from .resolver import Workspace


@contextmanager
def locked(ws, study):
    name = "locks/" + sha256(study.encode()).hexdigest() + ".lock"
    token = secrets.token_hex(32)
    metadata = dict(token=token, operator="local-cli",
                    created_at=datetime.now(timezone.utc).isoformat())
    data = json.dumps(metadata, sort_keys=True).encode()
    try:
        ws.write(name, data)
    except FileExistsError:
        raise Failure("lock_busy") from None
    lock = ws.read(name)
    if lock.data != data:
        raise Failure("integrity_error")
    try:
        yield lock
    finally:
        ws.unlock(lock)


def publish(ws, study, target, inputs, files, verify_plan):
    """Only this transaction's own verified lock may be removed."""
    # Reject protected output parents before creating even a transient lock.
    # Recheck under the lock and again before the atomic commit.
    ws.target(target)
    with locked(ws, study) as lock:
        if ws.target(target):
            try:
                existing = verify_plan(target)
            except Failure as exc:
                if exc.exit_code == 3:
                    raise Failure("conflict") from None
                raise
            if existing != files:
                raise Failure("conflict")
            for source in inputs:
                ws.recheck(source)
            with ws.hold_lock(lock):
                return "no_op"

        token = secrets.token_hex(24)
        with ws.directory(("staging",), create=True) as parent:
            (parent / token).mkdir()
        stage = "staging/" + token
        for name, data in files.items():
            ws.write(stage + "/" + name, data)
        for name, data in files.items():
            if ws.read(stage + "/" + name).data != data:
                raise Failure("integrity_error")
        ws.write(stage + "/" + MANIFEST, build_manifest(files))
        if verified(ws, stage, [set(files)]) != files:
            raise Failure("integrity_error")
        for source in inputs:
            ws.recheck(source)
        if ws.target(target):
            raise Failure("conflict")
        with ws.hold_lock(lock):
            ws.commit(stage, target)
        return "created"
