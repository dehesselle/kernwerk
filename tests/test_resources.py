# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

import json
import shutil
import subprocess
import sys

import httpx
import pytest
from conftest import HERE, PROJECT, flavor, image, snapshot, task, volume

PUBLIC = "ssh-ed25519 AAAAC3Nza me@example"
KEYS = f"/cloud/v1/ssh_keys/{PROJECT}"
VOLUMES = f"/cloud/v1/volumes/{HERE}"
SNAPSHOTS = f"/cloud/v1/snapshots/{HERE}"


def accept_key(request):
    sent = json.loads(request.content)
    return {"id": "key-1", "fingerprint": "f", "state": "ACTIVE", **sent}


def test_ssh_key_from_file(kw, fake, tmp_path):
    fake.on("POST", KEYS, accept_key)
    (tmp_path / "id.pub").write_text(PUBLIC + "\n")
    code, _, _ = kw(
        "ssh-key", "create", "me", "--public-key-file", f"{tmp_path}/id.pub"
    )
    assert code == 0
    assert fake.body("POST", KEYS) == {"name": "me", "public_key": PUBLIC}


def test_private_key_is_never_sent(kw, fake, tmp_path):
    (tmp_path / "id").write_text("-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n")
    code, _, err = kw("ssh-key", "create", "me", "--public-key-file", f"{tmp_path}/id")
    assert code == 1 and "not a public key" in err
    assert not fake.changes


@pytest.mark.skipif(not shutil.which("ssh-keygen"), reason="needs ssh-keygen")
def test_generated_key_pair(kw, fake, tmp_path):
    fake.on("POST", KEYS, accept_key)
    path = tmp_path / "keys" / "id"
    assert kw("ssh-key", "create", "me", "--generate", str(path))[0] == 0
    sent = fake.body("POST", KEYS)["public_key"]
    derived = subprocess.run(
        ["ssh-keygen", "-y", "-P", "", "-f", path],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert sent.startswith("ssh-ed25519 ") and derived.split()[:2] == sent.split()[:2]
    # An existing key is never replaced.
    assert kw("ssh-key", "create", "me", "--generate", str(path))[0] == 1
    assert len(fake.changes) == 1


def test_flavors_come_with_prices(kw, fake):
    base = f"/cloud/v1/projects/{PROJECT}"
    fake.listing(
        f"{base}/instances/flavors", flavor(), flavor("g2-standard-4-8", vcpus=4)
    )
    price = {
        "flavor_name": "g2-standard-2-4",
        "currency": "EUR",
        "hourly": 0.0245,
        "monthly": 17.86,
        "region_id": 7,
    }
    fake.listing(f"{base}/pricing/instances/flavors", price)
    code, out, _ = kw("flavor", "list", "--os", "linux")
    assert code == 0
    assert ["g2-standard-2-4", "linux", "x86_64", "2", "4", "GiB"] in [
        line.split()[:6] for line in out.splitlines()
    ]
    assert "17.86" in out
    (request,) = fake.calls("GET", f"{base}/instances/flavors")
    assert request.url.params["os_types"] == "linux"


def test_images_by_os(kw, fake):
    fake.listing(f"/cloud/v1/images/{HERE}", image(), image("w", "win", "windows"))
    assert "ubuntu" not in kw("image", "list", "--os", "windows")[1]


def test_volume_from_image_takes_the_minimum_size(kw, fake):
    fake.listing(f"/cloud/v1/images/{HERE}", image(min_disk=25))
    fake.on("POST", VOLUMES, {"tasks": ["t"]})
    fake.tasks(task("t", volumes=["vol-1"]))
    fake.on("GET", f"{VOLUMES}/vol-1", volume())
    assert kw("volume", "create", "data", "--image", "ubuntu-24.04-x64")[0] == 0
    body = fake.body("POST", VOLUMES)
    assert (body["source"], body["size"]) == ("image", 25)


def test_a_create_is_not_repeated_when_the_answer_is_lost(kw, fake):
    fake.on("POST", VOLUMES, httpx.ReadTimeout("slow"))
    code, _, err = kw("volume", "create", "data", "--size", "5")
    assert code == 1 and "Look before you repeat it" in err
    assert len(fake.changes) == 1


def test_volume_with_snapshots_is_kept(kw, fake):
    fake.listing(VOLUMES, volume())
    fake.listing(SNAPSHOTS, snapshot(), snapshot("other", "vol-2"))
    code, _, err = kw("volume", "delete", "data")
    assert code == 1 and "1 snapshot" in err and not fake.changes

    fake.on("DELETE", f"{VOLUMES}/vol-1", {"tasks": ["t"]})
    fake.tasks(task("t"))
    assert kw("volume", "delete", "data", "--delete-snapshots")[0] == 0
    (request,) = fake.calls("DELETE")
    assert request.url.params["snapshots"] == "snap-1"


def test_volume_cannot_shrink(kw, fake):
    fake.listing(VOLUMES, volume(size=10))
    assert kw("volume", "resize", "data", "--size", "10")[0] == 1
    assert not fake.changes


def test_detach_uses_the_attached_instance(kw, fake):
    fake.listing(VOLUMES, volume(instance="i-1"))
    path = f"/cloud/v2/volumes/{HERE}/vol-1/detach"
    fake.on("POST", path, {"tasks": ["t"]})
    fake.tasks(task("t"))
    assert kw("volume", "detach", "data")[0] == 0
    assert fake.body("POST", path) == {"instance_id": "i-1"}


def test_help_does_not_load_the_sdk():
    code = (
        "import sys\nfrom kernwerk.cli import build_parser\nbuild_parser()\n"
        "sys.exit('gcore' in sys.modules)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0


def test_image_of_an_attached_volume_is_refused_with_a_way_out(kw, fake):
    fake.listing(VOLUMES, volume(instance="i-1"))
    code, _, err = kw("image", "create", "own", "--volume", "data")
    assert code == 1 and "snapshot create" in err and not fake.changes
