"""Only informational invocations are available."""

import argparse
import sys

from . import __version__


def main():
    parser = argparse.ArgumentParser(prog="geo-eval", allow_abbrev=False,
                                     description="GEO Eval (unreleased)")
    parser.add_argument("--version", action="version",
                        version=f"%(prog)s {__version__} (unreleased)")
    # Reject mixed flags before argparse can exit early or echo arbitrary arguments.
    if sys.argv[1:] not in (["-h"], ["--help"], ["--version"]):
        parser.error("invalid_argument: use --help or --version")
    parser.parse_args()
