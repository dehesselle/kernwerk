# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

"""Balance and spending."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any

from .api import Cloud
from .errors import KernwerkError

# What the Gcore portal itself asks for. It is not documented, and neither the
# documentation nor the SDK has another way: the documented
# /billing/org/v1/accounting/balances refuses even administrators' tokens.
ACCOUNT = "/billing/v2/clients/me"


def balance(cloud: Cloud) -> dict[str, Any]:
    """The balance, and what was used but not collected yet."""
    answer = cloud.client.get(ACCOUNT, cast_to=object)
    if not isinstance(answer, dict) or "balances" not in answer:
        raise KernwerkError(
            "Gcore changed how it reports the balance; please look in the portal"
        )
    return answer


def uncollected(answer: dict[str, Any]) -> dict[str, float]:
    """Per currency, what Gcore has metered but not taken from the balance."""
    sums: dict[str, float] = defaultdict(float)
    for entry in answer.get("accounting_balances") or []:
        if entry.get("acc") == "expense.uncreated":
            currency = str(entry.get("unit_code")).removeprefix("currency.")
            sums[currency] += entry.get("debit_amount") or 0
            sums[currency] -= entry.get("credit_amount") or 0
    return sums


def today() -> date:
    return datetime.now(UTC).date()


def costs(cloud: Cloud, days: int, by: str) -> list[Any]:
    """Daily costs, including today's so far."""
    # The report ends before the day in time_to begins.
    end = today() + timedelta(days=1)
    report = cloud.client.cloud.cost_reports.get_breakdown(
        time_from=(end - timedelta(days=days)).isoformat(),
        time_to=end.isoformat(),
        group_by=by,
    )
    return report.results


def quotas(cloud: Cloud) -> list[dict[str, Any]]:
    """Limits and usage of the account and of one region."""
    answer = cloud.client.cloud.quotas.get_all().to_dict()
    found = [("account", answer.get("global_quotas") or {})]
    for region in answer.get("regional_quotas") or []:
        if region.get("region_id") == cloud.region_id:
            found.append((cloud.region_name(cloud.region_id), region))
    return [
        {
            "name": key.removesuffix("_limit"),
            "scope": scope,
            "used": values.get(key.removesuffix("_limit") + "_usage"),
            "limit": limit,
        }
        for scope, values in found
        for key, limit in values.items()
        if key.endswith("_limit")
    ]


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
