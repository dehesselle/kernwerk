# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

"""The `kernwerk` command."""

from __future__ import annotations

import argparse

from ..version_info import version


def build_parser() -> argparse.ArgumentParser:
    # prog is fixed because argparse would otherwise name the program after
    # sys.argv[0], which is "__main__.py" under `python -m kernwerk`.
    parser = argparse.ArgumentParser(
        prog="kernwerk", description="Manage Gcore cloud instances from the terminal."
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {version()}")
    return parser


def main(argv: list[str] | None = None) -> None:
    build_parser().parse_args(argv)
