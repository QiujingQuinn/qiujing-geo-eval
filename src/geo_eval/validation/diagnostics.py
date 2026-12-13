"""Only trusted labels, positions and fixed messages cross the diagnostic boundary."""

from collections.abc import Iterable
from dataclasses import asdict, dataclass

VERSION = "2.0.0"
LIMIT = 1000
ERRORS = {
    "reproduce_mismatch": (6, "Deterministic payloads differ on reproduction."),
    "internal_error": (1, "Unexpected internal error."),
    "invalid_csv": (2, "Invalid CSV input."),
    "duplicate_key": (3, "Duplicate record or combination."),
    "dangling_ref": (3, "Referenced record is missing."),
    "invalid_state": (3, "Invalid state or time window."),
    "invalid_scope": (3, "Inconsistent scope, applicability or reason."),
    "invalid_gold": (3, "Invalid baseline or validity period."),
    "conflict": (3, "Conflicting inputs or existing target."),
    "analysis_incomplete": (3, "Required data or manual review incomplete."),
    "invalid_history": (3, "Invalid revision chain or current view."),
    "unsupported_evidence": (3, "Missing or inconsistent evidence."),
    "invalid_label": (3, "Inconsistent manual label."),
    "invalid_span": (3, "Invalid answer span."),
    "duplicate_claim": (3, "Duplicate fact in one answer."),
    "unsupported_judgment": (3, "Inconsistent verification basis."),
    "invalid_match": (3, "Invalid coverage relationship."),
    "cross_run": (3, "Inconsistent run references."),
    "invalid_joint": (3, "Invalid joint support relationship."),
    "unsafe_path": (4, "Unsafe path, file identity or shared access."),
    "anchor_missing": (4, "Independent digest required."),
    "anchor_mismatch": (4, "Independent digest does not match."),
    "lock_busy": (5, "Study lock already exists."),
    "interrupted": (5, "Operation interrupted. Inspect locks and staging."),
    "invalid_argument": (2, "Invalid argument or contract object."),
    "parse_error": (2, "Invalid JSON input."),
    "invalid_schema": (3, "Input violates a contract constraint."),
    "integrity_error": (4, "Integrity check failed."),
    "io_error": (5, "Cannot complete a local file operation."),
    "resource_limit": (5, "Input exceeds a resource limit."),
}
PRIORITY = (0, 1, 2, 3, 5, 4, 6)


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
    def __init__(self, code, *, field=None, location=None, rule=None,
                 details=None, anchor_status="not_checked"):
        self.details = details
        self.anchor_status = anchor_status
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
