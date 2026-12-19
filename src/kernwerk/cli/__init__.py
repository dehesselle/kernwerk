# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

"""The `kernwerk` command: kernwerk RESOURCE VERB [options]."""

from __future__ import annotations

import argparse
import os
import sys

from ..errors import KernwerkError
from ..version_info import version
from . import accounts, contexts, images, networks, ssh_keys, volumes
from .app import App, add_globals

MODULES = (contexts, accounts, ssh_keys, images, volumes, networks)


def build_parser() -> argparse.ArgumentParser:
    # prog is fixed because argparse would otherwise name the program after
    # sys.argv[0], which is "__main__.py" under `python -m kernwerk`.
    parser = argparse.ArgumentParser(
        prog="kernwerk", description="Manage Gcore cloud instances from the terminal."
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {version()}")
    add_globals(parser, top=True)
    subparsers = parser.add_subparsers(
        dest="resource", metavar="RESOURCE", required=True
    )
    for module in MODULES:
        module.register(subparsers)
    return parser


def run(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.run(App(args), args) or 0
    except KernwerkError as e:
        message = str(e)
    except BrokenPipeError:
        # `kernwerk ... | head`: the reader has seen enough. Python would
        # complain again when it flushes stdout at exit.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as e:
        # The SDK is loaded by now if this is one of its errors.
        from gcore import APIError

        from ..api import describe

        if not isinstance(e, APIError):
            raise
        message = describe(e)
    print(f"kernwerk: {message}", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> None:
    sys.exit(run(argv))
