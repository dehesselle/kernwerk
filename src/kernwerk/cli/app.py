# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

"""What every command handler gets, and how commands are declared."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from functools import cached_property
from typing import TYPE_CHECKING

from .. import config
from .output import Output

if TYPE_CHECKING:
    from ..api import Cloud


class App:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.out = Output(args.output)

    @cached_property
    def cloud(self) -> Cloud:
        from ..api import Cloud

        return Cloud(
            config.resolve(self.args.context), self.args.project, self.args.region
        )


type Handler = Callable[[App, argparse.Namespace], int | None]


def add_globals(parser: argparse.ArgumentParser, top: bool = False) -> None:
    """The global options, accepted before and after the command.

    Only the top-level parser sets defaults. A default on a subcommand would
    overwrite what was given before it.
    """

    def default(value: str | None) -> str | None:
        return value if top else argparse.SUPPRESS

    group = parser.add_argument_group("global options")
    group.add_argument(
        "--context",
        metavar="NAME",
        default=default(None),
        help="context to use instead of the active one",
    )
    group.add_argument(
        "--project",
        metavar="PROJECT",
        default=default(None),
        help="project ID or name",
    )
    group.add_argument(
        "--region", metavar="REGION", default=default(None), help="region ID or name"
    )
    group.add_argument(
        "-o",
        "--output",
        choices=("table", "json"),
        default=default("table"),
        help="output format (default: table)",
    )


class Resource:
    """A resource such as `instance`, to which modules add verbs."""

    def __init__(self, subparsers, name: str, help: str):
        parser = subparsers.add_parser(name, help=help, description=help)
        self._verbs = parser.add_subparsers(dest="verb", metavar="VERB", required=True)

    def verb(
        self, name: str, run: Handler, help: str, **kwargs
    ) -> argparse.ArgumentParser:
        parser = self._verbs.add_parser(name, help=help, description=help, **kwargs)
        add_globals(parser)
        parser.set_defaults(run=run)
        return parser


def positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def tag(value: str) -> tuple[str, str]:
    key, sep, val = value.partition("=")
    if not (key and sep and val):
        raise argparse.ArgumentTypeError("must be KEY=VALUE")
    return key, val
