"""Shared exchange invariants. Never treat an internal digest as an external anchor."""

from hashlib import sha256

from .adapters import admit
from .contract import loads
from .contract.schema import validator
from .planner import encode
from .validation.diagnostics import Failure


def digest(raw):
    return sha256(raw).hexdigest()


def require(condition, code="invalid_schema"):
    if not condition:
        raise Failure(code)


def checked(kind, value):
    admit(validator(kind), value)
    return value


def document(kind, value):
    raw = encode(value)
    require(encode(checked(kind, loads(raw))) == raw, "integrity_error")
    return raw


def explain(row, *states, reason):
    why = {}
    for key, value in row.items():
        if value is None or (key in states and value in ("unknown", "not_applicable")):
            kind = "not_applicable" if value == "not_applicable" else "unknown"
            why[key] = dict(kind=kind, reason=reason)
    return dict(row, uncertainty_reasons=why)


def pending(items, kind, identity, field, reason, ref):
    items.append(dict(pending_id="P." + str(len(items) + 1), object_type=kind,
                      object_id=identity, field=field, reason=reason, source_ref=ref,
                      uncertainty_reasons={}))
