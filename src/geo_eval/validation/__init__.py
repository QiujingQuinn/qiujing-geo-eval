"""Structural validation only. Do not include instance data in error output."""

from jsonschema.exceptions import SchemaError
from referencing.exceptions import Unresolvable

from .diagnostics import DiagnosticReport, Failure, report


def _issues(validator, instance):
    for error in validator.iter_errors(instance):
        # Schema paths originate in the pinned document. Instance keys can be secrets.
        schema_path = list(error.absolute_schema_path)
        fields = [name for parent, name in zip(schema_path, schema_path[1:])
                  if parent == "properties"]
        if error.validator == "required":
            # The error path ends at the parent. Only expose a matching schema name.
            fields.extend(name for name in error.validator_value
                          if error.message == f"{name!r} is a required property")
        indices = "".join(f"[{i}]" for i in error.absolute_path if type(i) is int)
        yield Failure("invalid_schema", field=".".join(fields) or None,
                      location="input" + indices, rule=error.validator)


def check(data: bytes, kind="Dataset") -> DiagnosticReport:
    """Check one byte string against a named definition in the built-in contract."""
    from ..contract import loads
    from ..contract.schema import validator

    try:
        instance = loads(data)
        selected = validator(kind)
        # Local references can be resolved lazily during iteration.
        return report(_issues(selected, instance), kind)
    except Failure as failure:
        return report([failure])
    except (Unresolvable, SchemaError):
        return report([Failure("integrity_error")])
