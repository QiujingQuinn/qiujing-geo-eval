"""Plan bytes and the independent digest boundary."""

import hashlib
import json
import re
from dataclasses import dataclass
from decimal import Decimal

from ..contract import FILE_LIMIT, TEXT_LIMIT, canonical_number, loads
from ..contract.schema import validator
from ..validation import _issues
from ..validation.diagnostics import Failure, report
from . import relations

# A doubled quote is the only escape in a quoted cell. A bare quote in an
# unquoted field is invalid even though csv.reader(strict=True) permits it.
_CELL = re.compile(r'(?:"([^"]*+(?:""[^"]*+)*+)"|([^,"\r\n]*+))(,|\r\n|\n|\r|\Z)')


def _queries(raw):
    if len(raw) > FILE_LIMIT:
        raise Failure("resource_limit")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeError:
        raise Failure("invalid_csv") from None
    schema = validator("Query").schema["$defs"]["Query"]["properties"]
    rows = []
    pos = line = 0
    while pos < len(text):
        line += 1
        location = f"queries.csv record {line}"
        fields = []
        while True:
            match = _CELL.match(text, pos)
            if not match or len(fields) >= len(schema):
                raise Failure("invalid_csv", location=location)
            fields.append(match[2] if match[1] is None else match[1].replace('""', '"'))
            pos = match.end()
            if match[3] != ",":
                break
        if len(fields) != len(schema) or (line == 1 and fields != list(schema)):
            raise Failure("invalid_csv", location=location)
        if line == 1:
            continue
        row = {}
        for name, value in zip(schema, fields):
            if not value:
                if name not in {"market", "demand_source", "constraints"}:
                    raise Failure("invalid_csv", field=name, location=location)
                value = None
            elif name == "uncertainty_reasons":
                try:
                    value = loads(value.encode())
                except Failure as err:
                    if err.exit_code != 2:
                        raise
                    raise Failure("invalid_csv", field=name, location=location) from None
            elif len(value.encode()) > TEXT_LIMIT:
                raise Failure("resource_limit", field=name, location=location)
            row[name] = value
        rows.append(row)
    if not line:
        raise Failure("invalid_csv")
    return rows


def encode(value):
    """Serialize a validated plan without changing any source object."""
    data = bytearray()

    def emit(token):
        if len(data) + len(token) > FILE_LIMIT:
            raise Failure("resource_limit")
        data.extend(token)

    def write(obj, name=None):
        if isinstance(obj, dict):
            emit(b"{")
            for i, field in enumerate(sorted(obj)):
                if i:
                    emit(b",")
                write(field)
                emit(b":")
                write(obj[field], field)
            emit(b"}")
        elif isinstance(obj, list):
            if name in relations.IDENTITY:
                fields = relations.IDENTITY[name]
                obj = sorted(obj, key=lambda row: relations.key(row, fields))
            elif name in relations.SETS:
                if len(set(obj)) != len(obj):
                    raise Failure("duplicate_key", field=name)
                obj = sorted(obj)
            emit(b"[")
            for i, item in enumerate(obj):
                if i:
                    emit(b",")
                write(item)
            emit(b"]")
        elif type(obj) in (int, Decimal):
            emit(canonical_number(obj).encode("ascii"))
        elif type(obj) is str:
            emit(json.encoder.encode_basestring_ascii(obj).encode("ascii"))
        elif obj is None or type(obj) is bool:
            emit(b"null" if obj is None else b"true" if obj else b"false")
        else:
            raise Failure("invalid_schema")

    write(value)
    return bytes(data)


def _validate(plan):
    if (isinstance(plan, dict) and isinstance(plan.get("slots"), list)
            and len(plan["slots"]) > 10000):
        raise Failure("resource_limit", field="slots")
    issues = report(_issues(validator("Plan"), plan), "Plan")
    if issues.exit_code:
        code = "resource_limit" if issues.exit_code == 5 else "invalid_schema"
        raise Failure(code, details=issues)
    relations.check(plan)


@dataclass(frozen=True)
class Prepared:
    study: str
    data: bytes
    originals: dict[str, bytes]

    @property
    def digest(self):
        return hashlib.sha256(self.data).hexdigest()


def prepare(spec: bytes, queries: bytes | None = None):
    plan = loads(spec)
    originals = {"spec.json": spec}
    if queries is not None:
        if not isinstance(plan, dict) or plan.get("queries") != []:
            raise Failure("conflict", field="queries")
        plan["queries"] = _queries(queries)
        originals["queries.csv"] = queries
    _validate(plan)
    data = encode(plan)
    reread = loads(data)
    _validate(reread)
    if encode(reread) != data:
        raise Failure("integrity_error")
    return Prepared(plan["study_id"], data, originals)


def compare(plan, expected, dataset=None):
    """Check the projection only. Never infer trust from adjacent files."""
    if expected is not None:
        if not re.fullmatch("[a-f0-9]{64}", expected):
            raise Failure("invalid_argument")
        if expected != plan.digest:
            raise Failure("anchor_mismatch")
    if dataset is not None:
        if not isinstance(dataset, dict) or "plan" not in dataset:
            raise Failure("invalid_schema", field="plan")
        _validate(dataset["plan"])
        if encode(dataset["plan"]) != plan.data:
            raise Failure("integrity_error", field="plan")
    return "matched" if expected is not None else "unanchored"
