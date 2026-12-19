# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

import base64
import json
from email import message_from_string
from types import SimpleNamespace

import httpx
import pytest
from conftest import HERE, NOW, PROJECT, REGION, flavor, image, network, task, volume

from kernwerk import provision, windows

BASE = f"/cloud/v1/projects/{PROJECT}"
INSTANCES = f"{BASE}/instances"
PORTS = f"{BASE}/ports"
VOLUMES = f"/cloud/v1/volumes/{HERE}"
V2 = f"/cloud/v2/instances/{HERE}"
PUBLIC = "ssh-ed25519 AAAAC3Nza me@example"
WINDOWS_FLAVOR = "g2w-standard-2-4"


def instance(id="i-1", name="web", **changes):
    return {
        "id": id,
        "name": name,
        "status": "active",
        "flavor_name": "g2-standard-2-4",
        "boot_volume_id": "vol-1",
        "data_volume_ids": [],
        "interfaces": [
            {
                "port_id": "port-1",
                "mac_address": "m",
                "network_id": "net-pub",
                "ip_assignments": [
                    {"ip_address": "92.38.1.2", "subnet_id": "s", "floating_ip": None}
                ],
            }
        ],
        "region_id": REGION,
        "system_tags": {},
        "tags": {},
        "created_at": NOW,
        "updated_at": NOW,
        **changes,
    }


def line(**extra):
    return {
        "hourly": 0.01,
        "monthly": 7.3,
        "monthly_before_discount": 7.3,
        "discount_percent": 0,
        **extra,
    }


PRICE = {
    "currency": "EUR",
    "tax_percent": 19,
    "hourly": 0.03,
    "monthly": 21.9,
    "monthly_before_discount": 21.9,
    "flavor": line(name="g2-standard-2-4", count=1),
    "boot_volume": line(size=20, type="standard"),
    "data_volumes": [],
    "external_ips": line(count=1),
    "floating_ips": line(count=0),
}


@pytest.fixture
def cloud(fake):
    """An account where creating an instance works."""
    fake.listing(INSTANCES)
    fake.listing(
        f"/cloud/v1/images/{HERE}",
        image(),
        image("img-win", "windows-server-2025", "windows", 40),
    )
    fake.listing(f"{INSTANCES}/flavors", flavor(), flavor(WINDOWS_FLAVOR, "windows"))
    fake.listing(
        f"/cloud/v1/ssh_keys/{PROJECT}",
        {"id": "key-1", "name": "me", "public_key": PUBLIC, "fingerprint": "f"},
    )
    fake.on("POST", f"{BASE}/pricing/instances", PRICE)
    fake.on("POST", VOLUMES, {"tasks": ["t-vol"]})
    fake.on("POST", PORTS, {"tasks": ["t-port"]})
    fake.on("POST", INSTANCES, {"tasks": ["t-inst"]})
    fake.on("POST", V2, {"tasks": ["t-inst"]})
    fake.on("GET", f"{INSTANCES}/i-1", instance())
    fake.on("DELETE", f"{VOLUMES}/vol-1", {"tasks": ["t-del"]})
    fake.on("DELETE", f"{PORTS}/port-1", {"tasks": ["t-del"]})
    fake.tasks(
        task("t-vol", volumes=["vol-1"]),
        task("t-port", ports=["port-1"]),
        task("t-inst", instances=["i-1"]),
        task("t-del"),
    )
    return fake


LINUX = (
    *("instance", "create", "web", "--image", "ubuntu-24.04-x64"),
    *("--flavor", "g2-standard-2-4"),
)
WINDOWS = (
    *("instance", "create", "web", "--image", "windows-server-2025"),
    *("--flavor", WINDOWS_FLAVOR),
)
PRICING = f"POST {BASE}/pricing/instances"


def test_create_linux(kw, cloud, tmp_path):
    (tmp_path / "init.yaml").write_text("#cloud-config\n", newline="\n")
    code, out, _ = kw(
        *(*LINUX, "--ssh-key", "me", "--tag", "a=b"),
        *("--user-data", str(tmp_path / "init.yaml")),
    )
    assert code == 0 and "92.38.1.2" in out and "ubuntu" in out
    assert cloud.body("POST", INSTANCES) == {
        "region_id": REGION,
        "name": "web",
        "flavor_name": "g2-standard-2-4",
        "boot_volume_id": "vol-1",
        "data_volume_ids": [],
        "interfaces": [{"port_id": "port-1"}],
        "ssh_key_id": "key-1",
        "user_data": base64.b64encode(b"#cloud-config\n").decode(),
        "tags": {"a": "b"},
    }
    boot = cloud.body("POST", VOLUMES)
    assert (boot["size"], boot["name"], boot["tags"]) == (20, "web-boot", {"a": "b"})


def test_dry_run_creates_nothing(kw, cloud):
    code, out, _ = kw(*LINUX, "--dry-run")
    assert code == 0 and "21.90/month" in out
    assert cloud.changes == [PRICING]


def test_windows_with_key_gets_password_and_script(kw, cloud):
    code, out, _ = kw(*WINDOWS, "--ssh-key", "me", "-o", "json")
    assert code == 0
    body = cloud.body("POST", V2)
    script = base64.b64decode(body["user_data"]).decode()
    assert script.startswith("#ps1_sysnative\n")
    assert f"'{PUBLIC}'" in script and "__PUBLIC_KEY__" not in script
    assert json.loads(out)["login"] == {"user": "Admin", "password": body["password"]}
    assert windows.problem(body["password"]) is None
    assert body["volumes"] == [
        {"source": "existing-volume", "volume_id": "vol-1", "boot_index": 0}
    ]
    assert body["interfaces"] == [{"type": "external"}]
    assert not cloud.calls("POST", PORTS)
    assert not cloud.calls("POST", INSTANCES)


def test_windows_without_key_uses_the_current_call(kw, cloud):
    assert kw(*WINDOWS)[0] == 0
    body = cloud.body("POST", INSTANCES)
    assert body["password"] and "user_data" not in body


def test_windows_sends_own_script_along(kw, cloud, tmp_path):
    (tmp_path / "own.ps1").write_text("#ps1_sysnative\necho hi\n")
    own = str(tmp_path / "own.ps1")
    assert kw(*WINDOWS, "--ssh-key", "me", "--user-data", own)[0] == 0
    data = base64.b64decode(cloud.body("POST", V2)["user_data"]).decode()
    parts = message_from_string(data).get_payload()
    assert [p.get_filename() for p in parts] == ["kernwerk-setup.ps1", "own.ps1"]


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        ((*LINUX, "--flavor", WINDOWS_FLAVOR), "is for windows"),
        ((*WINDOWS, "--flavor", "g2-standard-2-4"), "is for linux"),
        ((*LINUX, "--volume-size", "5"), "10 GiB or more"),
        ((*LINUX, "--no-public-ip"), "needs a --network"),
        ((*LINUX, "--flavor", "nope"), "no flavor"),
        ((*LINUX, "--wait-ssh"), "needs --ssh-key"),
        ((*WINDOWS, "--password", "short"), "8 to 16"),
        ((*WINDOWS, "--password", "xAdmin-12345"), "admin"),
    ],
)
def test_mistakes_cost_nothing(kw, cloud, argv, message):
    code, _, err = kw(*argv)
    assert code == 1 and message in err
    assert not cloud.changes


def test_password_with_user_data_is_refused_on_linux(kw, cloud, tmp_path):
    (tmp_path / "x").write_text("#cloud-config\n")
    code, _, err = kw(*LINUX, "--password", "p", "--user-data", str(tmp_path / "x"))
    assert code == 1 and "ignores user data" in err and not cloud.changes


def test_names_stay_unique(kw, cloud):
    cloud.listing(INSTANCES, instance())
    assert kw(*LINUX)[0] == 1
    assert not cloud.changes


# failures on the way

DELETED = [f"DELETE {VOLUMES}/vol-1", f"DELETE {PORTS}/port-1"]


def test_refused_instance_leaves_nothing_behind(kw, cloud):
    cloud.on("POST", INSTANCES, (400, {"detail": "Quota exceeded"}))
    code, _, err = kw(*LINUX, "--ssh-key", "me")
    assert code == 1 and "Quota exceeded" in err
    assert cloud.changes[-2:] == DELETED


def test_refused_port_cleans_up_the_volume_under_way(kw, cloud):
    cloud.on("POST", PORTS, (400, {"detail": "No address"}))
    cloud.on(
        "GET",
        "/cloud/v1/tasks/t-vol",
        task("t-vol", "RUNNING"),
        task("t-vol", volumes=["vol-1"]),
    )
    code, _, err = kw(*LINUX)
    assert code == 1 and "No address" in err
    assert cloud.changes[-1] == DELETED[0]
    assert not cloud.calls("POST", INSTANCES)


def test_failed_volume_cleans_up_the_port(kw, cloud):
    cloud.tasks(task("t-vol", "ERROR", "no space"))
    code, _, err = kw(*LINUX)
    assert code == 1 and "no space" in err
    assert cloud.changes[-1] == DELETED[1]


def test_failed_task_deletes_the_broken_instance_first(kw, cloud):
    cloud.tasks(task("t-inst", "ERROR", "no host", instances=["i-bad"]))
    cloud.on("DELETE", f"{INSTANCES}/i-bad", {"tasks": ["t-del"]})
    code, _, err = kw(*LINUX)
    assert code == 1 and "no host" in err
    assert cloud.changes[-3:] == [f"DELETE {INSTANCES}/i-bad", *DELETED]


def test_what_cannot_be_deleted_is_named(kw, cloud):
    cloud.on("POST", INSTANCES, (400, {"detail": "Quota exceeded"}))
    cloud.on("DELETE", f"{VOLUMES}/vol-1", (409, {"detail": "busy"}))
    code, _, err = kw(*LINUX)
    assert code == 1 and "Quota exceeded" in err
    assert "costs money: volume vol-1" in err


@pytest.mark.parametrize(
    "answer",
    [httpx.ReadTimeout("slow"), (500, {"detail": "oops"}), KeyboardInterrupt()],
)
def test_unknown_outcome_deletes_nothing(kw, cloud, answer):
    def reply(request):
        if isinstance(answer, KeyboardInterrupt):
            raise answer
        return answer

    cloud.on("POST", V2, reply)
    code, _, err = kw(*WINDOWS, "--ssh-key", "me")
    assert code == 1 and "nothing was deleted" in err
    assert "volume vol-1" in err
    # Sent once only, and the password is not lost if the instance does exist.
    (request,) = cloud.calls("POST", V2)
    assert json.loads(request.content)["password"] in err
    assert not cloud.calls("DELETE")


# delete


def cascade(*delete, keep=()):
    def items(pairs):
        return [{"type": t, "id": i, "name": None} for t, i in pairs]

    def reply(request):
        dry = request.url.params.get("dry_run") == "true"
        return {
            "tasks": [] if dry else ["t-del"],
            "resources_to_delete": items(delete),
            "resources_to_preserve": items(keep),
        }

    return reply


def test_delete_takes_boot_volume_and_ports(kw, cloud):
    cloud.listing(INSTANCES, instance(data_volume_ids=["vol-2"]))
    cloud.on("DELETE", f"{INSTANCES}/i-1", cascade(keep=[("volumes", "vol-2")]))
    code, out, _ = kw("instance", "delete", "web")
    assert code == 0 and "volumes vol-2" in out
    dry, real = cloud.calls("DELETE")
    assert dry.url.params["dry_run"] == "true" and "dry_run" not in real.url.params
    assert real.url.params["volume_ids"] == "vol-1"
    assert real.url.params["port_ids"] == "port-1"


def test_delete_protects_snapshots(kw, cloud):
    cloud.listing(INSTANCES, instance())
    cloud.on("DELETE", f"{INSTANCES}/i-1", cascade(("volume_snapshots", "snap-1")))
    code, _, err = kw("instance", "delete", "web")
    assert code == 1 and "snap-1" in err
    assert len(cloud.calls("DELETE")) == 1  # the dry run
    assert kw("instance", "delete", "web", "--delete-snapshots")[0] == 0


def test_delete_all(kw, cloud):
    cloud.listing(INSTANCES, instance())
    cloud.on("DELETE", f"{INSTANCES}/i-1", cascade())
    assert kw("instance", "delete", "web", "--all")[0] == 0
    params = cloud.calls("DELETE")[-1].url.params
    assert params["all_volumes"] == params["all_floating_ips"] == "true"
    assert "volume_ids" not in params


# the rest


def test_stop_waits(kw, cloud):
    cloud.listing(INSTANCES, instance())
    cloud.on("POST", f"{INSTANCES}/i-1/action", {"tasks": ["t-del"]})
    assert kw("instance", "stop", "web")[0] == 0
    assert cloud.body("POST", f"{INSTANCES}/i-1/action") == {"action": "stop"}


def test_list_is_for_all_regions_unless_one_is_given(kw, cloud):
    kw("instance", "list")
    kw("instance", "list", "--region", "frankfurt-2")
    everywhere, one = cloud.calls("GET", INSTANCES)
    assert "region_ids" not in everywhere.url.params
    assert one.url.params["region_ids"] == "8"


def test_ssh_takes_the_user_from_the_image(kw, cloud, monkeypatch):
    cloud.listing(INSTANCES, instance())
    boot = volume() | {"volume_image_metadata": {"os_type": "windows"}}
    cloud.on("GET", f"{VOLUMES}/vol-1", boot)
    calls = []
    monkeypatch.setattr("subprocess.call", lambda argv: calls.append(argv) or 3)
    monkeypatch.setattr("kernwerk.ssh.program", lambda name: name)
    assert kw("instance", "ssh", "web", "--", "dir", "-o", "x")[0] == 3
    assert kw("instance", "ssh", "web", "--user", "me", "-i", "k")[0] == 3
    assert calls == [
        ["ssh", "Admin@92.38.1.2", "dir", "-o", "x"],
        ["ssh", "-i", "k", "-o", "IdentitiesOnly=yes", "me@92.38.1.2"],
    ]


def test_only_ssh_takes_a_command(kw, cloud):
    with pytest.raises(SystemExit):
        kw("instance", "list", "--", "x")


def test_rebuild_refuses_windows(kw, cloud):
    cloud.listing(INSTANCES, instance())
    code, _, err = kw("instance", "rebuild", "web", "--image", "windows-server-2025")
    assert code == 1 and "password" in err and not cloud.changes


def test_addresses():
    def assignment(ip, floating=None):
        floating = floating and SimpleNamespace(ip_address=floating)
        return SimpleNamespace(ip_address=ip, floating_ip=floating)

    interfaces = [
        SimpleNamespace(
            ip_assignments=[assignment("2a03:90c0::1"), assignment("92.38.1.2")]
        ),
        SimpleNamespace(ip_assignments=[assignment("10.0.0.5", "92.38.9.9")]),
    ]
    i = SimpleNamespace(interfaces=interfaces)
    assert provision.ips(i) == ["92.38.1.2", "92.38.9.9", "2a03:90c0::1"]
    assert provision.ips(i, private=True) == ["10.0.0.5"]


def test_floating_ip_needs_one_private_interface(kw, cloud):
    cloud.listing(INSTANCES, instance())
    cloud.listing(f"/cloud/v1/networks/{HERE}", network("net-pub", external=True))
    code, _, err = kw("floating-ip", "create", "--instance", "web")
    assert code == 1 and "0 private interfaces" in err and not cloud.changes


def test_generated_passwords_are_accepted():
    for _ in range(200):
        assert windows.problem(windows.generate_password()) is None


def test_own_image_without_a_distribution(kw, cloud):
    nameless = image("img-own", "own") | {"os_distro": None}
    cloud.listing(f"/cloud/v1/images/{HERE}", nameless)
    own = ("instance", "create", "web", "--image", "own")
    own += ("--flavor", "g2-standard-2-4", "--ssh-key", "me")
    code, _, err = kw(*own, "--wait-ssh")
    assert code == 1 and "which user" in err and not cloud.changes
    code, out, _ = kw(*own)
    assert code == 0 and "92.38.1.2" in out
