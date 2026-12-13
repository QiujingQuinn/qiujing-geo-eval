"""Redacted CLI boundary. Machine output is always UTF-8 with a single LF."""

import argparse
import json
import sys

from . import __version__
from .validation.diagnostics import Failure, report

ANALYSIS = {
    "evaluate": ("bundle config out expected-plan-sha256", ""),
    "reproduce": ("bundle analysis out expected-plan-sha256", ""),
}

REVIEW = {
    "annotation-export": ("bundle out", "expected-plan-sha256"),
    "annotation-import": ("bundle input out data-version", "expected-plan-sha256 assets"),
    "freeze": ("bundle out data-version", "expected-plan-sha256"),
}

TRANSFERS = {
    "migrate-v1": ("input out data-version", "expected-v1-plan-sha256"),
    "revise-migrated-plan": ("bundle spec out data-version author reason recorded-at",
                             "expected-plan-sha256 expected-new-plan-sha256 assets"),
    "claim-matrix-import": ("input mapping out", ""),
}


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Failure("invalid_argument")


class Once(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, None) is not None:
            raise Failure("invalid_argument")
        setattr(namespace, self.dest, values)


def _parser():
    parser = Parser(prog="geo-eval", allow_abbrev=False,
                    description="GEO Eval (unreleased). Plans, human review, freeze, analysis and reproduction. "
                                "See README for commands and workspace requirements.")
    parser.add_argument("--version", action="version",
                        version=f"%(prog)s {__version__} (unreleased)")
    parser.add_argument("--workspace", required=True, action=Once)
    parser.add_argument("--json", action="store_true")
    commands = parser.add_subparsers(required=True, dest="operation", metavar="COMMAND")
    plan = commands.add_parser("plan", allow_abbrev=False)
    plan.add_argument("--spec", required=True, action=Once)
    plan.add_argument("--out", required=True, action=Once)
    plan.add_argument("--queries", action=Once)
    ingest = commands.add_parser("import", allow_abbrev=False)
    for name in ("plan", "input", "format", "out", "data-version"):
        ingest.add_argument("--" + name, required=True, action=Once)
    for name in ("expected-plan-sha256", "parent", "citations"):
        ingest.add_argument("--" + name, action=Once)
    ingest.add_argument("--dry-run", action="store_true")
    validate = commands.add_parser("validate", allow_abbrev=False)
    validate.add_argument("--bundle", required=True, action=Once)
    validate.add_argument("--expected-plan-sha256", action=Once)
    validate.add_argument("--require-frozen", action="store_true")
    for op, (required, optional) in (TRANSFERS | REVIEW | ANALYSIS).items():
        command = commands.add_parser(op, allow_abbrev=False)
        for name in required.split():
            command.add_argument("--" + name, required=True, action=Once)
        for name in optional.split():
            command.add_argument("--" + name, action=Once)
    return parser


def _execute(args):
    from . import operations
    from .storage import Workspace

    values = vars(args).copy()
    ws = Workspace(values.pop("workspace"))
    values.pop("json")
    op = values.pop("operation")
    if op == "plan":
        outcome = operations.plan(ws, **values)
        return "unanchored", outcome, "Plan candidate only. Preserve a separate digest."
    if op == "import":
        outcome = operations.import_runs(ws, **values)
        return "matched", outcome, "Draft import checked. Manual review remains pending."
    if op in ANALYSIS:
        from .analysis import execute

        anchor, outcome = execute(ws, **values)
        return anchor, outcome, ("All six payloads reproduced." if op == "reproduce"
                                 else "Private analysis checked. Inspect gates and limitations.")
    if op in REVIEW:
        from .review import execute

        anchor, outcome = execute(ws, op, **values)
        return anchor, outcome, {
            "annotation-export": "Template only. Replace author, timestamp, reason and advance version.",
            "annotation-import": "Human view recorded in a new draft.",
            "freeze": "Frozen snapshot created or verified. No evaluation performed.",
        }[op]
    if op in TRANSFERS:
        from . import transfers

        outcome = getattr(transfers, op.replace("-", "_"))(ws, **values)
        if op == "claim-matrix-import":
            return "not_checked", outcome, "Private candidates only. Review before use."
        return "historical_migration", outcome, "Historical draft only. No prospective freeze."
    anchor, kind = operations.inspect_bundle(ws, **values)
    if kind == "sidecar":
        return anchor, kind, "Private candidates replayed. No independent plan anchor."
    if kind == "historical_draft":
        return anchor, kind, "Historical replay only. Original timing and origin unproven."
    if kind == "frozen":
        return anchor, kind, "Frozen dataset replayed. Check anchor status separately."
    if kind == "draft":
        return anchor, kind, "Draft only. Manual review remains pending."
    return anchor, kind, "Plan snapshot only."


def main():
    argv = sys.argv[1:]
    machine = "--json" in argv
    op = next((arg for arg in argv if arg in ("plan", "validate", "import", *TRANSFERS, *REVIEW, *ANALYSIS)), "cli")
    anchor = "not_checked"
    try:
        if (any(arg in {"-h", "--help", "--version"} for arg in argv)
                and argv not in (["-h"], ["--help"], ["--version"])):
            raise Failure("invalid_argument")
        args = _parser().parse_args(argv)
        op = args.operation
        anchor, code, message = _execute(args)
        output = report([]).as_dict()
        output["status"] = "diagnostic_only" if anchor == "unanchored" else "ok"
        kind = "Analysis" if op in ANALYSIS else "Plan"
        if (op in ("import", "migrate-v1", "revise-migrated-plan", *REVIEW)
                or code in ("draft", "historical_draft", "frozen")):
            kind = "Dataset"
        if op == "claim-matrix-import" or code == "sidecar":
            kind = "ClaimMatrixSidecar"
        output["diagnostics"].append(dict(code=code, severity="info", object_type=kind,
                                          object_id=None, field=None, input_location=None,
                                          message=message))
    except (Exception, KeyboardInterrupt) as err:
        if isinstance(err, Failure):
            issue = err
        elif isinstance(err, KeyboardInterrupt):
            issue = Failure("interrupted")
        elif isinstance(err, (OSError, MemoryError)):
            issue = Failure("io_error" if isinstance(err, OSError) else "resource_limit")
        else:
            issue = Failure("internal_error")
        anchor = issue.anchor_status
        if issue.code == "anchor_mismatch":
            anchor = "mismatch"
        elif issue.code == "anchor_missing":
            anchor = "unanchored"
        output = (issue.details or report([issue])).as_dict()
    output.update(operation=op, anchor_status=anchor)
    if machine:
        sys.stdout.buffer.write(json.dumps(output, separators=(",", ":")).encode() + b"\n")
    else:
        first = output["diagnostics"][0]
        print(op, output["status"], anchor, first["code"], first["message"],
              file=sys.stderr if output["exit_code"] else sys.stdout)
    return output["exit_code"]
