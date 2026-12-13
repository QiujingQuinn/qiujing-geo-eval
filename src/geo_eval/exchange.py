"""Shared exchange invariants. Never treat an internal digest as an external anchor."""

import json
from decimal import Decimal
from hashlib import sha256

from . import contract
from .adapters import admit
from .contract import loads, schema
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


def _rules(checker):
    # Include the isolated definition tree and actual format registrations.
    schema._pinned_bytes()
    return (schema._PIN, digest(repr(checker.schema).encode()),
            tuple(checker.format_checker.checkers.items()), type(checker),
            contract._PRECISION, contract._MAX_EXPONENT, contract._MIN_ORDER,
            contract._MAX_ORDER, contract.FILE_LIMIT, contract.TEXT_LIMIT,
            contract.DEPTH_LIMIT)


class _ReplayChecks:
    """Positive proofs for one reverse/forward replay, at most 32 MiB."""

    def __init__(self):
        self._proofs = set()
        self._remaining = contract.FILE_LIMIT

    def matches(self, kind, raw):
        return (type(raw) is bytes and bool(self._proofs)
                and (kind, _rules(validator(kind)), raw) in self._proofs)

    def fresh(self, kind, raw):
        # Only strict, canonical bytes can hit. All numbers are now plain
        # integers (at most 128 digits) or exact, finite decimal literals.
        # Construct fresh containers, never share a mutable parsed result.
        if self.matches(kind, raw):
            return json.loads(raw.decode("utf-8"), parse_float=Decimal)
        return loads(raw)


def _original(kind, raw, before, proofs):
    value = loads(raw)
    # Read-only header checks keep their original precedence. The base
    # draft has its own admission order in operations or history.
    if not before(value):
        return value
    checker = validator(kind)
    admit(checker, value)
    if (proofs is None or type(raw) is not bytes or len(raw) > proofs._remaining
            or len(proofs._proofs) >= 32):
        return value
    try:
        canonical = encode(value)
    except (Failure, KeyError, TypeError, ValueError):
        # Optional work cannot move a forward error ahead of history.
        return value
    if canonical == raw:
        proofs._proofs.add((kind, _rules(checker), raw))
        proofs._remaining -= len(raw)
    return value


def document(kind, value, *, proofs=None):
    raw = encode(value)
    if proofs is not None and proofs.matches(kind, raw):
        return raw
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
