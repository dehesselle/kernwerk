# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

"""kernwerk account, project, region and task"""

from __future__ import annotations

from .app import App, Resource, positive


def register(subparsers) -> None:
    r = Resource(subparsers, "account", "account details, balance and spending")
    r.verb("show", show, "show the account the token belongs to")
    r.verb("balance", balance, "show the account balance")
    p = r.verb("cost", cost, "show what the cloud resources cost")
    p.add_argument(
        "--days",
        type=positive,
        default=30,
        help="period up to today, at most 31 (default: 30)",
    )
    p.add_argument(
        "--by",
        choices=("type", "flavor", "project", "region"),
        default="type",
        help="what to sum up by (default: type)",
    )
    p.add_argument("--daily", action="store_true", help="one sum per day")

    r = Resource(subparsers, "project", "projects")
    r.verb("list", projects, "list projects")

    r = Resource(subparsers, "region", "regions")
    r.verb("list", regions, "list regions")

    r = Resource(subparsers, "task", "Gcore's background tasks")
    p = r.verb("list", tasks, "list the project's latest tasks")
    p.add_argument("--limit", type=positive, default=20, help="default: 20")
    p = r.verb("show", task, "show a task")
    p.add_argument("id")


def show(app: App, args) -> None:
    account = app.cloud.client.iam.get_account_overview()
    cloud = account.service_statuses.cloud
    app.out.show(
        account,
        {
            "ID": account.id,
            "Name": account.name,
            "Email": account.email,
            "Status": account.status,
            "Cloud": cloud.status if cloud else None,
        },
    )


def balance(app: App, args) -> None:
    from ..billing import balances

    app.out.list(
        balances(app.cloud),
        {
            "ACCOUNT": lambda b: b["acc"],
            "SERVICE": lambda b: b["service"],
            "CREDIT": lambda b: b["credit_amount"],
            "DEBIT": lambda b: b["debit_amount"],
            "UNIT": lambda b: b["unit_code"],
        },
    )


def cost(app: App, args) -> None:
    from ..billing import costs, total

    if args.days > 31:
        from ..errors import KernwerkError

        raise KernwerkError("Gcore reports at most 31 days at once")
    names = {
        "project": lambda i: next((p.name for p in app.cloud.projects if p.id == i), i),
        "region": app.cloud.region_name,
    }
    rows = total(costs(app.cloud, args.days, args.by), args.by, args.daily)
    name = names.get(args.by, lambda group: group)
    columns = {
        args.by.upper(): lambda r: name(r["group"]),
        "COST": lambda r: f"{r['cost']:.4f}",
        "CURRENCY": lambda r: r["currency"],
    }
    if args.daily:
        columns = {"DATE": lambda r: r["date"], **columns}
    app.out.list(rows, columns)


def projects(app: App, args) -> None:
    app.out.list(
        app.cloud.projects,
        {
            "ID": lambda p: p.id,
            "NAME": lambda p: p.name,
            "DEFAULT": lambda p: p.is_default,
            "STATE": lambda p: p.state,
            "CREATED": lambda p: p.created_at,
        },
    )


def regions(app: App, args) -> None:
    app.out.list(
        sorted(app.cloud.regions, key=lambda r: r.display_name),
        {
            "ID": lambda r: r.id,
            "NAME": lambda r: r.display_name,
            "COUNTRY": lambda r: r.country,
            "ZONE": lambda r: r.zone,
            "CLASS": lambda r: r.access_level,
            "INSTANCES": lambda r: r.has_kvm,
            "STATE": lambda r: r.state,
        },
    )


def tasks(app: App, args) -> None:
    page = app.cloud.client.cloud.tasks.list(
        project_id=[app.cloud.project_id], order_by="desc", limit=args.limit
    )
    app.out.list(
        page.results,  # only the first page, which holds the latest
        {
            "ID": lambda t: t.id,
            "TYPE": lambda t: t.task_type,
            "STATE": lambda t: t.state,
            "CREATED": lambda t: t.created_on,
            "ERROR": lambda t: t.error,
        },
    )


def task(app: App, args) -> None:
    t = app.cloud.client.cloud.tasks.get(args.id)
    created = t.created_resources.to_dict() if t.created_resources else {}
    app.out.show(
        t,
        {
            "ID": t.id,
            "Type": t.task_type,
            "State": t.state,
            "Created": t.created_on,
            "Finished": t.finished_on,
            "Error": t.error,
            "Resources": [
                f"{kind} {i}" for kind, ids in created.items() for i in ids or []
            ],
        },
    )
