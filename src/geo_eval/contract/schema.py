"""Pinned single-document Draft 2020-12 resource. Never resolve outside it."""

import hashlib
import json
import re
from copy import deepcopy
from decimal import Decimal
from functools import cache
from importlib.resources import files

from jsonschema import Draft202012Validator, validators
from jsonschema.exceptions import SchemaError, ValidationError
from referencing import Registry

from ..validation.diagnostics import Failure, VERSION
from ..validation.formats import CHECKER

_PIN = "c86d046eefbc47b71c9a1121550d5129d87c1b7b41d1c2e2094a5b9c98e17123"
_METADATA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "urn:quinn:geo-eval:design:d0.2",
    "title": "GEO Eval D0.2 draft contract — NOT released",
    "$ref": "#/$defs/Dataset",
}


def _integer(checker, value):
    return type(value) is int or (isinstance(value, Decimal) and value == value.to_integral_value())


def _pattern(validator, pattern, instance, schema):
    # In the pinned document only the doubly anchored patterns describe whole
    # fields. Python's '$' alone can match before a final LF.
    if pattern.startswith("^") and pattern.endswith("$"):
        if validator.is_type(instance, "string") and not re.fullmatch(pattern, instance):
            yield ValidationError("Invalid whole-field value.")
    else:
        yield from Draft202012Validator.VALIDATORS["pattern"](validator, pattern, instance, schema)


_Validator = validators.extend(
    Draft202012Validator,
    validators={"pattern": _pattern},
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine("integer", _integer),
)


def _read():
    return files(__package__).joinpath("geo-eval-contract.schema.json").read_bytes()


def _verify(doc):
    if any(doc.get(k) != v for k, v in _METADATA.items()):
        raise Failure("integrity_error")
    defs = doc["$defs"]
    for name, key in (("Plan", "schema_version"), ("DiagnosticReport", "contract_version")):
        if defs[name]["properties"][key]["const"] != VERSION:
            raise Failure("integrity_error")
    pointers = {"#/$defs/" + name for name in defs}

    def visit(node):
        if isinstance(node, dict):
            if ("$dynamicRef" in node or ("$id" in node and node is not doc)
                    or ("$ref" in node and node["$ref"] not in pointers)
                    or ("format" in node and node["format"] not in CHECKER.checkers)):
                raise Failure("integrity_error")
            for child in node.values():
                visit(child)
        elif isinstance(node, list):
            for child in node:
                visit(child)

    visit(doc)
    Draft202012Validator.check_schema(doc)


def _pinned_bytes():
    try:
        data = _read()
    except OSError:
        raise Failure("io_error") from None
    if hashlib.sha256(data).hexdigest() != _PIN:
        raise Failure("integrity_error")
    return data


def _load():
    data = _pinned_bytes()
    try:
        doc = json.loads(data.decode("utf-8"), parse_float=Decimal)
        _verify(doc)
    except (ValueError, KeyError, TypeError, SchemaError):
        raise Failure("integrity_error") from None
    return doc


@cache
def _contract():
    return _load()


def validator(kind):
    doc = _contract()
    if not isinstance(kind, str) or kind not in doc["$defs"]:
        raise Failure("invalid_argument")
    # Both the nested schema and format registry are mutable through a validator.
    # Never hand a caller a reference to either shared template.
    root = deepcopy(doc)
    root["$ref"] = "#/$defs/" + kind
    # Empty registry has no retrieval callback. All pointers resolve in root.
    return _Validator(root, registry=Registry(), format_checker=deepcopy(CHECKER))
