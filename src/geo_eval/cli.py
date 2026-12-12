"""Redacted CLI boundary. Machine output is always UTF-8 with a single LF."""

import argparse
import json
import sys

from . import __version__
from .validation.diagnostics import Failure, report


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
                    description="GEO Eval (unreleased). Create or check local plans. "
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
    validate = commands.add_parser("validate", allow_abbrev=False)
    validate.add_argument("--bundle", required=True, action=Once)
    validate.add_argument("--expected-plan-sha256", action=Once)
    validate.add_argument("--require-frozen", action="store_true")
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
    anchor = operations.validate(ws, **values)
    return anchor, "plan_only", "Plan snapshot only. Dataset and freeze checks unavailable."


def main():
    argv = sys.argv[1:]
    machine = "--json" in argv
    op = next((arg for arg in argv if arg in ("plan", "validate")), "cli")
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
        output["diagnostics"].append(dict(code=code, severity="info", object_type="Plan",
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
