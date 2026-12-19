# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

import json
from datetime import timedelta
from types import SimpleNamespace

import httpx
import pytest
from conftest import PROJECT, REGION, TOKEN, task

from kernwerk import api, config
from kernwerk.billing import today
from kernwerk.errors import KernwerkError, TaskFailed, WaitTimeout


@pytest.fixture
def cloud(fake):
    return api.Cloud(config.Context(TOKEN, PROJECT, REGION), sleep=lambda s: None)


def item(id, name):
    return SimpleNamespace(id=id, name=name)


def test_find_prefers_the_id():
    a, b = item("1", "2"), item("2", "x")
    assert api.find([a, b], "2", "thing") is b


def test_find_refuses_an_ambiguous_name():
    with pytest.raises(KernwerkError, match="1, 2"):
        api.find([item("1", "x"), item("2", "x")], "x", "thing")


def test_find_wants_the_whole_name():
    with pytest.raises(KernwerkError, match="no thing 'we'"):
        api.find([item("1", "web")], "we", "thing")


def test_region_names_ignore_case(fake):
    cloud = api.Cloud(config.Context(TOKEN), region="LUXEMBOURG-2")
    assert cloud.region_id == REGION


def test_wait_waits_for_every_task(cloud, fake):
    fake.on("GET", "/cloud/v1/tasks/a", task("a", "RUNNING"), task("a"))
    fake.on("GET", "/cloud/v1/tasks/b", task("b", "NEW"), task("b"))
    assert [t.id for t in cloud.wait(["a", "b"], "test")] == ["a", "b"]


def test_wait_survives_a_lost_connection(cloud, fake):
    fake.on("GET", "/cloud/v1/tasks/a", *[httpx.ConnectError("gone")] * 4, task("a"))
    assert cloud.wait(["a"], "test")


def test_wait_reports_a_failed_task(cloud, fake):
    fake.tasks(task("a", "ERROR", "no host"))
    with pytest.raises(TaskFailed, match="no host"):
        cloud.wait(["a"], "Creating x")


def test_wait_gives_up(cloud, fake):
    fake.tasks(task("a", "RUNNING"))
    with pytest.raises(WaitTimeout) as e:
        cloud.wait(["a"], "Creating x", timeout=0)
    assert api.outcome_unknown(e.value)


def test_error_shows_detail_hint_and_fields(kw, fake):
    problem = {
        "type": "validation-error",
        "title": "Bad",
        "detail": "The request is wrong.",
        "hint": "Fix it.",
        "request_id": "r-1",
        "errors": [{"loc": ["body", "size"], "code": "x", "detail": "Too small"}],
    }
    fake.on("GET", "/cloud/v1/projects", (400, problem))
    code, out, err = kw("project", "list")
    assert code == 1 and out == ""
    assert err.splitlines() == [
        "kernwerk: The request is wrong. (HTTP 400, r-1)",
        "  body.size: Too small",
        "  Fix it.",
    ]


def test_balance(kw, fake):
    answer = {
        "balances": [{"amount": "10.00", "currency": "EUR"}],
        "accounting_balances": [
            {
                "acc": "expense.uncreated",
                "unit_code": "currency.EUR",
                "service": "CLOUD",
                "credit_amount": None,
                "debit_amount": 0.0318762,
            }
        ],
    }
    fake.on("GET", "/billing/v2/clients/me", answer)
    code, out, _ = kw("account", "balance")
    assert code == 0 and "10.00 EUR" in out and "0.0319 EUR" in out


def test_changed_balance_answer_is_no_traceback(kw, fake):
    fake.on("GET", "/billing/v2/clients/me", {"other": 1})
    code, _, err = kw("account", "balance")
    assert code == 1 and "portal" in err


def test_quotas(kw, fake):
    answer = {
        "global_quotas": {"keypair_count_limit": 100, "keypair_count_usage": 1},
        "regional_quotas": [
            {"region_id": 8, "cpu_count_limit": 1, "cpu_count_usage": 1},
            {
                "region_id": REGION,
                "cpu_count_limit": 64,
                "cpu_count_usage": 4,
                "ram_limit": 65536,
                "ram_usage": 0,
                "faas_cpu_count_limit": 5,
                "faas_cpu_count_usage": 0,
            },
        ],
    }
    fake.on("GET", "/cloud/v2/client_quotas", answer)
    code, out, _ = kw("quota", "list")
    assert code == 0
    assert [line.split() for line in out.splitlines()[1:]] == [
        ["vCPUs", "4", "64", "Luxembourg-2"],
        ["RAM", "0", "GiB", "64", "GiB", "Luxembourg-2"],
        ["SSH", "keys", "1", "100", "account"],
    ]
    assert "faas_cpu_count" in kw("quota", "list", "--all")[1]


def test_cost_sums_days(kw, fake):
    def row(day, type, cost):
        return {
            "date": f"2026-12-{day}",
            "type": type,
            "usage": {"cost": cost, "currency": "EUR", "unit": "minutes", "value": 1},
        }

    rows = [row(18, "volume", 0.5), row(19, "volume", 0.25), row(19, "instance", 2)]
    fake.on(
        "POST",
        "/cloud/v2/cost_report/breakdown",
        {"count": 3, "price_status": "show", "results": rows},
    )
    code, out, _ = kw("account", "cost")
    assert code == 0
    assert [line.split() for line in out.splitlines()] == [
        ["TYPE", "COST", "CURRENCY"],
        ["instance", "2.0000", "EUR"],
        ["volume", "0.7500", "EUR"],
    ]


def test_one_day_of_costs_is_today(kw, fake):
    path = "/cloud/v2/cost_report/breakdown"
    fake.on("POST", path, {"count": 0, "price_status": "show", "results": []})
    assert kw("account", "cost", "--days", "1")[0] == 0
    sent = fake.body("POST", path)
    tomorrow = today() + timedelta(days=1)
    assert sent["time_from"][:10] == today().isoformat()
    assert sent["time_to"][:10] == tomorrow.isoformat()


def test_options_work_before_and_after_the_command(kw, fake):
    before = kw("-o", "json", "region", "list")
    after = kw("region", "list", "-o", "json")
    assert before == after
    assert len(json.loads(before[1])) == 2
