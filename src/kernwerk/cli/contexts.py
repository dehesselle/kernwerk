# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

"""kernwerk context"""

from __future__ import annotations

import getpass
import os
import sys

from .. import config
from ..errors import KernwerkError
from .app import App, Resource


def register(subparsers) -> None:
    r = Resource(subparsers, "context", "stored tokens, each with a project and region")
    p = r.verb(
        "create",
        create,
        "store an API token; asks for it, or reads it from stdin if that is no terminal",
    )
    p.add_argument("name")
    r.verb("list", list_, "list contexts")
    p = r.verb("use", use, "make a context the active one")
    p.add_argument("name")
    p = r.verb(
        "set", set_, "store --project and --region in the active or given context"
    )
    p = r.verb("delete", delete, "forget a context and its token")
    p.add_argument("name")


def create(app: App, args) -> None:
    from ..api import Cloud

    cfg = config.load()
    if args.name in cfg.contexts:
        raise KernwerkError(
            f"context {args.name!r} exists; `kernwerk context delete` it first"
        )
    if sys.stdin.isatty():
        token = getpass.getpass("Gcore API token: ").strip()
    else:
        token = sys.stdin.read().strip()
    if not token:
        raise KernwerkError("no token given")
    if len(token.split()) > 1:
        raise KernwerkError("that is more than a token: it contains spaces or lines")

    # Looking up the project also checks the token before it is stored.
    cloud = Cloud(config.Context(token), args.project, args.region)
    context = config.Context(token, cloud.project_id)
    if args.region:
        context.region_id = cloud.region_id
    cfg.contexts[args.name] = context
    cfg.active = args.name
    where = config.save(cfg)
    project = next(p.name for p in cloud.projects if p.id == context.project_id)
    app.out.done(
        f"Context {args.name!r} is stored in {where} and active, "
        f"with project {project!r}."
    )
    if not args.region:
        print(
            "Choose a default region with `kernwerk context set --region NAME`; "
            "`kernwerk region list` shows them.",
            file=sys.stderr,
        )


def list_(app: App, args) -> None:
    cfg = config.load()
    # The token is left out on purpose, in JSON too.
    rows = [
        {
            "name": name,
            "active": name == cfg.active,
            "project_id": c.project_id,
            "region_id": c.region_id,
        }
        for name, c in cfg.contexts.items()
    ]
    app.out.list(
        rows,
        {
            "ACTIVE": lambda r: "*" if r["active"] else " ",
            "NAME": lambda r: r["name"],
            "PROJECT": lambda r: r["project_id"],
            "REGION": lambda r: r["region_id"],
        },
    )
    if os.environ.get("GCORE_API_KEY"):
        print("GCORE_API_KEY is set and wins over the active one.", file=sys.stderr)


def use(app: App, args) -> None:
    cfg = config.load()
    cfg.get(args.name)
    cfg.active = args.name
    config.save(cfg)
    app.out.done(f"Context {args.name!r} is active.")


def set_(app: App, args) -> None:
    from ..api import Cloud

    if not (args.project or args.region):
        raise KernwerkError("give --project, --region or both")
    cfg = config.load()
    name = args.context or cfg.active
    if not name:
        raise KernwerkError("no active context")
    context = cfg.get(name)
    cloud = Cloud(context, args.project, args.region)
    if args.project:
        context.project_id = cloud.project_id
    if args.region:
        context.region_id = cloud.region_id
    config.save(cfg)
    app.out.done(f"Context {name!r} is updated.")


def delete(app: App, args) -> None:
    cfg = config.load()
    cfg.get(args.name)
    del cfg.contexts[args.name]
    if cfg.active == args.name:
        cfg.active = None
    config.save(cfg)
    app.out.done(
        f"Context {args.name!r} is deleted. The token itself stays valid until "
        "you delete it in the Gcore portal."
    )
