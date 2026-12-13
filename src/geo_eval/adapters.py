"""Read one original batch. The storage boundary supplies all file bytes."""

import re
from contextlib import contextmanager

from .contract import FILE_LIMIT, TEXT_LIMIT, loads
from .contract.schema import validator
from .planner import _CELL
from .validation import _issues
from .validation.diagnostics import Failure
from .validation.paths import relative

LINE_LIMIT = 2 * 1024**2


@contextmanager
def located(location):
    try:
        yield
    except Failure as exc:
        if not exc.location or exc.location.startswith("input"):
            exc.location = location + (" " + exc.location if exc.location else "")
        raise


def _convert(value, spec):
    choices = spec.get("anyOf", [spec])
    types = {option.get("type") for option in choices}
    if not value:
        if "null" in types:
            return None
        raise Failure("invalid_csv")
    if "object" in types:
        result = loads(value.encode())
        if not isinstance(result, dict):
            raise Failure("invalid_csv")
        return result
    if len(value.encode()) > TEXT_LIMIT:
        raise Failure("resource_limit")
    if "integer" in types:
        if not re.fullmatch("0|[1-9][0-9]*", value):
            raise Failure("invalid_csv")
        return loads(value.encode())
    if "boolean" in types:
        if value not in ("true", "false"):
            raise Failure("invalid_csv")
        return value == "true"
    return value


def _csv(data, properties):
    try:
        text = data.decode("utf-8-sig")
    except UnicodeError:
        raise Failure("invalid_csv", location="csv encoding") from None
    if not text:
        raise Failure("invalid_csv", location="csv header")
    pos = record = 0
    while pos < len(text):
        record += 1
        cells = []
        for _ in properties:
            match = _CELL.match(text, pos)
            if not match:
                raise Failure("invalid_csv", location=f"csv record {record}")
            cells.append(match[2] if match[1] is None else match[1].replace('""', '"'))
            pos = match.end()
            if match[3] != ",":
                break
        if len(cells) != len(properties) or match[3] == ",":
            raise Failure("invalid_csv", location=f"csv record {record}")
        if record == 1:
            if cells != list(properties):
                raise Failure("invalid_csv", location="csv header")
            continue
        row = {}
        for (key, spec), cell in zip(properties.items(), cells):
            try:
                row[key] = _convert(cell, spec)
            except Failure as exc:
                exc.field = key
                raise
        yield row


def _jsonl(data):
    if not data:
        raise Failure("parse_error")
    start = 0
    while start < len(data):
        end = data.find(b"\n", start, start + LINE_LIMIT + 1)
        if end == -1:
            end = len(data)
        if end - start > LINE_LIMIT:
            raise Failure("resource_limit")
        yield loads(data[start:end])
        start = end + 1


def admit(checker, row):
    issue = next(_issues(checker, row), None)
    if issue:
        raise issue


def stream(data, kind, checker):
    if len(data) > FILE_LIMIT:
        raise Failure("resource_limit")
    jsonl = kind == "RunEnvelope"
    records = _jsonl(data) if jsonl else _csv(data, checker.schema["$defs"][kind]["properties"])
    number = 0
    while True:
        number += 1
        location = (f"runs.jsonl line {number}" if jsonl else
                    f"{'citations' if kind == 'Citation' else 'runs'}.csv record {number + 1}")
        with located(location):
            row = next(records, _END)
            if row is _END:
                return
            if isinstance(row, dict) and isinstance(row.get("raw_input_path"), str):
                path = row["raw_input_path"]
                if not re.fullmatch(r"inbox/[A-Za-z0-9_-]+\.txt", path):
                    raise Failure("unsafe_path", field="raw_input_path")
                relative(path)
            admit(checker, row)
        yield row, location


_END = object()


class Readers:
    """Reuse private validators within a single import, never across callers."""

    def __init__(self):
        self.checkers = {}

    def rows(self, data, kind):
        if kind not in self.checkers:
            self.checkers[kind] = validator(kind)
        return stream(data, kind, self.checkers[kind])
