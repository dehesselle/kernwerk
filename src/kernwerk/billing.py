# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

"""Balance and spending."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any

from .api import Cloud

BALANCES = "/billing/org/v1/accounting/balances"


def balances(cloud: Cloud) -> list[dict[str, Any]]:
    """The SDK has no method for this documented endpoint, only for the rest."""
    results: list[dict[str, Any]] = []
    while True:
        page = cloud.client.get(
            BALANCES,
            cast_to=object,
            options={"params": {"limit": 100, "offset": len(results)}},
        )
        results += page["results"]
        if not page["results"] or len(results) >= page["count"]:
            return results


def today() -> date:
    return datetime.now(UTC).date()


def costs(cloud: Cloud, days: int, by: str) -> list[Any]:
    """Daily costs, including today's so far."""
    end = today()
    report = cloud.client.cloud.cost_reports.get_breakdown(
        time_from=(end - timedelta(days=days - 1)).isoformat(),
        time_to=end.isoformat(),
        enable_last_day=True,
        group_by=by,
    )
    return report.results


def total(results: list[Any], by: str, daily: bool) -> list[dict[str, Any]]:
    """Costs summed per group, and per day if wanted."""
    field = {"project": "project_id", "region": "region_id"}.get(by, by)
    sums: dict[tuple, float] = defaultdict(float)
    for r in results:
        key = (r.date if daily else None, getattr(r, field), r.usage.currency)
        sums[key] += r.usage.cost or 0
    return [
        {"date": day, "group": group, "cost": cost, "currency": currency}
        for (day, group, currency), cost in sorted(
            sums.items(), key=lambda kv: (str(kv[0][0]), -kv[1])
        )
        if cost
    ]
