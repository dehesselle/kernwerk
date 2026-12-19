# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

import json

import pytest
from conftest import HERE, PROJECT, network, task

GROUPS = f"/cloud/v1/securitygroups/{HERE}"


def group(*rules):
    return {
        "id": "sg-1",
        "name": "web",
        "description": "",
        "security_group_rules": list(rules),
    }


def test_add_rule_once_per_cidr(kw, fake):
    fake.listing(GROUPS, group())
    path = f"/cloud/v2/security_groups/{HERE}/sg-1/rules"
    fake.on("POST", path, {"tasks": ["t"]})
    fake.tasks(task("t"))
    code, _, _ = kw(
        *("security-group", "add-rule", "web", "--port", "80-90"),
        *("--cidr", "203.0.113.7", "--cidr", "2001:db8::/32"),
    )
    assert code == 0
    bodies = [json.loads(r.content) for r in fake.calls("POST")]
    assert bodies[0] == {
        "direction": "ingress",
        "protocol": "tcp",
        "port_range_min": 80,
        "port_range_max": 90,
        "ethertype": "IPv4",
        "remote_ip_prefix": "203.0.113.7/32",
    }
    assert bodies[1]["ethertype"] == "IPv6"


def test_delete_rule_checks_the_group(kw, fake):
    fake.listing(GROUPS, group())
    assert kw("security-group", "delete-rule", "web", "nope")[0] == 1
    assert not fake.changes


@pytest.mark.parametrize("value", ["0", "90-80", "70000", "x"])
def test_bad_ports_are_refused(kw, fake, value):
    with pytest.raises(SystemExit):
        kw("security-group", "add-rule", "web", "--port", value)


def port(id, ip, attached_to=None):
    return {
        "id": id,
        "ip_assignments": [{"ip_address": ip, "subnet_id": "s"}],
        "network_id": "net-1",
        "attached_to": attached_to,
        "region_id": 7,
    }


def test_unattached_ports_and_delete_by_address(kw, fake):
    ports = f"/cloud/v1/projects/{PROJECT}/ports"
    fake.listing(f"/cloud/v1/networks/{HERE}", network())
    used = {"resource_id": "i-1", "resource_type": "instance"}
    fake.listing(ports, port("p-1", "10.0.0.1", used), port("p-2", "10.0.0.2"))
    out = kw("port", "list", "--unattached")[1]
    assert "p-2" in out and "p-1" not in out

    fake.on("DELETE", f"{ports}/p-2", {"tasks": ["t"]})
    fake.tasks(task("t"))
    assert kw("port", "delete", "10.0.0.2")[0] == 0


def test_floating_ip_unassign_sends_null(kw, fake):
    path = f"/cloud/v1/floatingips/{HERE}"
    fake.listing(path, {"id": "f-1", "floating_ip_address": "198.51.100.1"})
    change = f"/cloud/v2/floatingips/{HERE}/f-1"
    fake.on("PATCH", change, {"tasks": ["t"]})
    fake.tasks(task("t"))
    assert kw("floating-ip", "unassign", "198.51.100.1")[0] == 0
    assert fake.body("PATCH", change) == {"port_id": None}


def test_new_group_lets_nothing_in(kw, fake):
    path = f"/cloud/v2/security_groups/{HERE}"
    fake.on("POST", path, {"tasks": ["t"]})
    fake.tasks(task("t", security_groups=["sg-1"]))
    fake.on("GET", f"{GROUPS}/sg-1", group())
    code, out, _ = kw("security-group", "create", "web")
    assert code == 0 and "0 rule(s) for incoming" in out
    rules = fake.body("POST", path)["rules"]
    assert [r["direction"] for r in rules] == ["egress", "egress"]
