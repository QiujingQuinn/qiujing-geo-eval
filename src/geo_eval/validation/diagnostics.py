"""Only trusted labels, positions and fixed messages cross the diagnostic boundary."""

from collections.abc import Iterable
from dataclasses import asdict, dataclass

VERSION = "2.0.0"
LIMIT = 1000
ERRORS = {
    "invalid_argument": (2, "Unknown contract object."),
    "parse_error": (2, "Invalid JSON input."),
    "invalid_schema": (3, "Input violates a contract constraint."),
    "integrity_error": (4, "Built-in contract integrity check failed."),
    "io_error": (5, "Cannot read input or built-in resource."),
    "resource_limit": (5, "Input exceeds a resource limit."),
}
PRIORITY = (0, 2, 3, 5, 4)


@dataclass(frozen=True)
class Diagnostic:
    code: str
    severity: str
    object_type: str
    object_id: str | None
    field: str | None
    input_location: str | None
    message: str


class Failure(Exception):
    def __init__(self, code, *, field=None, location=None, rule=None):
        self.code = code
        self.exit_code, message = ERRORS[code]
        self.field = field
        self.location = location
        super().__init__(message if rule is None else f"{message} Rule: {rule}.")


@dataclass(frozen=True)
class DiagnosticReport:
    exit_code: int
    diagnostics: list[Diagnostic]

    def as_dict(self):
        return dict(contract_version=VERSION, operation="validate",
                    status="error" if self.exit_code else "ok", exit_code=self.exit_code,
                    anchor_status="not_checked", diagnostics=[asdict(d) for d in self.diagnostics])


def report(issues: Iterable[Failure], kind="input"):
    items = []
    status = count = 0
    for count, issue in enumerate(issues, 1):
        status = max(status, issue.exit_code, key=PRIORITY.index)
        if count <= LIMIT:
            items.append(Diagnostic(issue.code, "error", kind, None, issue.field,
                                    issue.location, str(issue)))
    if count > LIMIT:
        status = max(status, 5, key=PRIORITY.index)
        items[-1] = Diagnostic("resource_limit", "warning", kind, None, None, None,
                               f"Truncated {count} diagnostics to {LIMIT-1} plus this warning.")
    return DiagnosticReport(status, items)
