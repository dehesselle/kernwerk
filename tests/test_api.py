# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

import json
from types import SimpleNamespace

import httpx
import pytest
from conftest import PROJECT, REGION, TOKEN, task

from kernwerk import api, config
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


def test_balance_reads_every_page(kw, fake):
    def page(request):
        offset = int(request.url.params["offset"])
        row = {
            "acc": f"acc{offset}",
            "service": "CLOUD",
            "unit_code": "EUR",
            "credit_amount": 1.5,
            "debit_amount": None,
        }
        return {"count": 2, "results": [row]}

    fake.on("GET", "/billing/org/v1/accounting/balances", page)
    code, out, _ = kw("account", "balance", "-o", "json")
    assert code == 0
    assert [row["acc"] for row in json.loads(out)] == ["acc0", "acc1"]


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
    assert fake.body("POST", ".*breakdown")["enable_last_day"] is True


def test_options_work_before_and_after_the_command(kw, fake):
    before = kw("-o", "json", "region", "list")
    after = kw("region", "list", "-o", "json")
    assert before == after
    assert len(json.loads(before[1])) == 2
