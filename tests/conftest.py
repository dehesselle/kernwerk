# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

from __future__ import annotations

import json
import re

import httpx
import pytest
from gcore import Gcore

from kernwerk import api, config
from kernwerk.cli import run

TOKEN = "1234$secret-token"
PROJECT = 11
REGION = 7
NOW = "2026-12-19T12:00:00+00:00"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    """Keep every test away from the real config and account."""
    for name in ("API_KEY", "CLOUD_PROJECT_ID", "CLOUD_REGION_ID", "BASE_URL"):
        monkeypatch.delenv(f"GCORE_{name}", raising=False)
    monkeypatch.setenv("KERNWERK_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(api, "POLL_INTERVAL", 0)
    return tmp_path / "home"


@pytest.fixture
def context(home):
    config.save(config.Config("test", {"test": config.Context(TOKEN, PROJECT, REGION)}))


def project(id=PROJECT, name="default", is_default=True):
    return {
        "id": id,
        "client_id": 1,
        "created_at": NOW,
        "is_default": is_default,
        "name": name,
        "state": "ACTIVE",
    }


def region(id=REGION, name="Luxembourg-2", slug="luxembourg-2"):
    return {
        "id": id,
        "display_name": name,
        "slug": slug,
        "keystone_name": slug,
        "country": "LU",
        "zone": "EMEA",
        "access_level": "core",
        "has_kvm": True,
        "state": "ACTIVE",
    }


def task(id, state="FINISHED", error=None, **created):
    return {
        "id": id,
        "state": state,
        "task_type": "test",
        "user_id": 1,
        "error": error,
        "created_resources": created or None,
    }


class FakeApi:
    """Route table for httpx.MockTransport; records every request."""

    def __init__(self):
        self.routes: dict[tuple[str, str], list] = {}
        self.requests: list[httpx.Request] = []

    def on(self, method: str, path: str, *answers) -> None:
        """Answer with the given items in order; the last one repeats.

        An item is a body, a (status, body) tuple, an exception to raise, or a
        function of the request that returns one of these.
        """
        self.routes[(method, path)] = list(answers)

    def listing(self, path: str, *items: dict) -> None:
        self.on("GET", path, {"count": len(items), "results": list(items)})

    def tasks(self, *tasks: dict) -> None:
        for t in tasks:
            self.on("GET", f"/cloud/v1/tasks/{t['id']}", t)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        key = (request.method, request.url.path)
        if key not in self.routes:
            return httpx.Response(404, json={"detail": f"no route {key}"})
        queue = self.routes[key]
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if callable(item):
            item = item(request)
        if isinstance(item, Exception):
            raise item
        status, body = item if isinstance(item, tuple) else (200, item)
        if status == 204:
            return httpx.Response(204)
        return httpx.Response(status, json=body)

    def calls(self, method: str = ".*", path: str = ".*") -> list[httpx.Request]:
        return [
            r
            for r in self.requests
            if re.fullmatch(method, r.method) and re.fullmatch(path, r.url.path)
        ]

    def body(self, method: str, path: str) -> dict:
        (request,) = self.calls(method, path)
        return json.loads(request.content)

    @property
    def changes(self) -> list[str]:
        return [f"{r.method} {r.url.path}" for r in self.requests if r.method != "GET"]


@pytest.fixture
def fake(monkeypatch):
    fake = FakeApi()
    fake.listing("/cloud/v1/projects", project())
    fake.listing("/cloud/v1/regions", region(), region(8, "Frankfurt-2", "frankfurt-2"))

    def make_client(token):
        return Gcore(
            api_key=token,
            http_client=httpx.Client(transport=httpx.MockTransport(fake)),
        )

    monkeypatch.setattr(api, "make_client", make_client)
    # The SDK waits between its own retries.
    monkeypatch.setattr("gcore._base_client.SyncAPIClient._sleep_for_retry", no_sleep)
    return fake


def no_sleep(self, **kwargs) -> None:
    pass


@pytest.fixture
def kw(capsys, context):
    """Run a command; returns its exit code, stdout and stderr."""

    def call(*argv: str):
        code = run(list(argv))
        out, err = capsys.readouterr()
        assert TOKEN not in out + err
        return code, out, err

    return call


# resources

HERE = f"{PROJECT}/{REGION}"


def volume(id="vol-1", name="data", size=10, instance=None):
    attachments = []
    if instance:
        attachments = [
            {
                "attachment_id": "att",
                "server_id": instance,
                "instance_name": instance,
                "volume_id": id,
            }
        ]
    return {
        "id": id,
        "name": name,
        "size": size,
        "status": "in-use" if instance else "available",
        "volume_type": "standard",
        "bootable": False,
        "is_root_volume": False,
        "attachments": attachments,
        "region": "Luxembourg-2",
        "region_id": REGION,
        "project_id": PROJECT,
        "created_at": NOW,
        "tags": [],
    }


def snapshot(id="snap-1", volume_id="vol-1"):
    return {"id": id, "name": id, "volume_id": volume_id, "size": 10}


def network(id="net-1", name="private", external=False):
    return {
        "id": id,
        "name": name,
        "external": external,
        "subnets": [],
        "type": "vxlan",
    }


def image(id="img-linux", name="ubuntu-24.04-x64", os="linux", min_disk=10):
    return {
        "id": id,
        "name": name,
        "os_type": os,
        "os_distro": "ubuntu" if os == "linux" else "windows",
        "os_version": "1",
        "architecture": "x86_64",
        "min_disk": min_disk,
        "min_ram": 1024,
        "is_baremetal": False,
        "visibility": "public",
        "status": "active",
        "created_at": NOW,
    }


def flavor(name="g2-standard-2-4", os="linux", vcpus=2, ram=4096):
    return {
        "name": name,
        "os_type": os,
        "vcpus": vcpus,
        "ram_mib": ram,
        "architecture": "x86_64",
        "available": True,
        "region_id": REGION,
    }
