# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

"""Creating and deleting instances together with what belongs to them."""

from __future__ import annotations

import base64
import ipaddress
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import gcore

from . import windows
from .api import Cloud, describe, note, outcome_unknown
from .errors import KernwerkError, PartlyDone, TaskFailed

MAX_USER_DATA = 65535  # bytes, Gcore's limit before base64

# Where the login is not named like the distribution, by Gcore's os_distro.
LOGINS = {
    "centos": "cloud-user",
    "fedora-coreos": "core",
    "opensuse": "sles",  # what Gcore calls its SLES images
    "rockylinux": "rocky",
}

# Cleaning up goes on after any of these and reports what is left.
_ANY_FAILURE = (gcore.GcoreError, KernwerkError, KeyboardInterrupt)


@dataclass
class Spec:
    """Everything that is decided before the first request that costs money."""

    name: str
    image: Any
    flavor: Any
    volume_size: int
    volume_type: str = "standard"
    public: bool = True
    network_ids: list[str] = field(default_factory=list)
    security_group_ids: list[str] = field(default_factory=list)
    data_volume_ids: list[str] = field(default_factory=list)
    ssh_key: Any = None
    password: str | None = field(default=None, repr=False)
    user_data: str | None = field(default=None, repr=False)
    tags: dict[str, str] = field(default_factory=dict)

    @property
    def windows(self) -> bool:
        return self.image.os_type == "windows"

    @property
    def needs_v2(self) -> bool:
        """Gcore's current create call takes a password or user data, not both."""
        return bool(self.password and self.user_data)

    def ports(self) -> list[dict[str, Any]]:
        """One port per interface, the public one first."""
        ports: list[dict[str, Any]] = [{}] if self.public else []
        return ports + [{"network_id": n} for n in self.network_ids]

    def check(self) -> None:
        image, flavor = self.image, self.flavor
        if flavor.os_type in ("linux", "windows") and flavor.os_type != image.os_type:
            raise KernwerkError(
                f"flavor {flavor.name!r} is for {flavor.os_type}, but image "
                f"{image.name!r} is {image.os_type}; "
                f"see `kernwerk flavor list --os {image.os_type}`"
            )
        if flavor.architecture != image.architecture:
            raise KernwerkError(
                f"flavor {flavor.name!r} is {flavor.architecture}, but image "
                f"{image.name!r} is {image.architecture}"
            )
        if flavor.ram_mib < image.min_ram:
            raise KernwerkError(
                f"image {image.name!r} needs {image.min_ram} MiB of RAM, "
                f"flavor {flavor.name!r} has {flavor.ram_mib}"
            )
        if self.volume_size < image.min_disk:
            raise KernwerkError(
                f"image {image.name!r} needs a volume of {image.min_disk} GiB or more"
            )
        if not self.ports():
            raise KernwerkError("without a public IP, the instance needs a --network")
        if self.password and self.user_data and not self.windows:
            raise KernwerkError(
                "Gcore ignores user data on Linux when there is a password; "
                "set the password in the user data instead"
            )
        if self.user_data and len(self.user_data.encode()) > MAX_USER_DATA:
            raise KernwerkError(
                f"the user data is larger than Gcore's {MAX_USER_DATA} bytes"
            )


def flavor(cloud: Cloud, name: str) -> Any:
    flavors = cloud.client.cloud.instances.flavors.list(
        project_id=cloud.project_id, region_ids=[cloud.region_id]
    )
    for f in flavors:
        if f.name == name:
            if not f.available:
                raise KernwerkError(f"flavor {name!r} is not available right now")
            return f
    raise KernwerkError(f"no flavor {name!r} in this region")


def price(cloud: Cloud, spec: Spec) -> Any:
    """What the instance will cost, data volumes that exist already included."""
    return cloud.client.cloud.pricing.instances.preview(
        **cloud.here,
        flavor_name=spec.flavor.name,
        boot_volume={
            "size": spec.volume_size,
            "type": spec.volume_type,
            "source": {"type": "image", "id": spec.image.id},
        },
        data_volumes=[{"volume_id": v} for v in spec.data_volume_ids],
        interfaces=spec.ports(),
    )


# create


@dataclass
class _Started:
    """A request that Gcore accepted and whose result is not known yet."""

    kind: str
    tasks: list[str]
    what: str


def create(cloud: Cloud, spec: Spec) -> str:
    """Create the boot volume, the ports and the instance; returns its ID.

    When a step definitely fails, what was made before is deleted again. When
    the outcome of a step is unknown, nothing is deleted, because the instance
    may be running. Then the message lists everything.
    """
    started: list[_Started] = []
    made: dict[str, list[str]] = {"volumes": [], "ports": []}
    try:
        note("Creating the boot volume ...")
        response = cloud.once.cloud.volumes.create(
            **cloud.here,
            source="image",
            image_id=spec.image.id,
            name=f"{spec.name}-boot",
            size=spec.volume_size,
            type_name=spec.volume_type,
            tags=spec.tags,
        )
        started.append(_Started("volumes", response.tasks, "Creating the volume"))
        # The older call takes no ports that exist already and makes its own.
        for port in [] if spec.needs_v2 else spec.ports():
            response = cloud.once.cloud.ports.create(
                **cloud.here,
                **port,
                tags=spec.tags,
                **(
                    {"security_group_ids": spec.security_group_ids}
                    if spec.security_group_ids
                    else {}
                ),
            )
            started.append(_Started("ports", response.tasks, "Creating the port"))
        _settle(cloud, started, made)
        note("Creating the instance ...")
        response = _request(cloud, spec, made["volumes"][0], made["ports"])
        started.append(_Started("instances", response.tasks, "Creating the instance"))
        return cloud.created(response.tasks, "instances", "Creating the instance")
    except BaseException as e:
        if not isinstance(e, Exception | KeyboardInterrupt):
            raise
        if outcome_unknown(e):
            raise PartlyDone(_unknown(spec, started, made, e)) from e
        left = _clean_up(cloud, started, made, e)
        if left:
            raise PartlyDone(
                f"{_reason(e)}\n  This is left and costs money: {', '.join(left)}"
            ) from e
        raise


def _settle(cloud: Cloud, started: list[_Started], made: dict[str, list[str]]) -> None:
    """Wait for what was started, moving each result from started to made."""
    while started:
        s = started[0]
        made[s.kind].append(cloud.created(s.tasks, s.kind, s.what))
        started.pop(0)


def _request(cloud: Cloud, spec: Spec, volume_id: str, port_ids: list[str]) -> Any:
    if spec.needs_v2:
        return _request_v2(cloud, spec, volume_id)
    extra: dict[str, Any] = {}
    # On Windows the key is in the user data; Gcore supports keys only on Linux.
    if spec.ssh_key and not spec.windows:
        extra["ssh_key_id"] = spec.ssh_key.id
    if spec.password:
        extra["password"] = spec.password
    if spec.user_data:
        extra["user_data"] = _base64(spec.user_data)
    return cloud.once.cloud.instances.create(
        **cloud.here,
        name=spec.name,
        flavor_name=spec.flavor.name,
        boot_volume_id=volume_id,
        data_volume_ids=spec.data_volume_ids,
        interfaces=[{"port_id": p} for p in port_ids],
        tags=spec.tags,
        **extra,
    )


def _request_v2(cloud: Cloud, spec: Spec, volume_id: str) -> Any:
    """Gcore's older create call, which has no method in the SDK.

    Windows needs a password and, for SSH, user data too. The current call
    takes only one of them.
    """
    from gcore.types.cloud import TaskIDList

    groups = {"security_groups": [{"id": g} for g in spec.security_group_ids]}
    interfaces = [
        {"type": "any_subnet", **port} if port else {"type": "external"}
        for port in spec.ports()
    ]
    volumes = [volume_id, *spec.data_volume_ids]
    return cloud.once.post(
        f"/cloud/v2/instances/{cloud.project_id}/{cloud.region_id}",
        cast_to=TaskIDList,
        body={
            "name": spec.name,
            "flavor": spec.flavor.name,
            "volumes": [
                {"source": "existing-volume", "volume_id": v, "boot_index": index}
                # -1 keeps a volume out of the boot order.
                for v, index in zip(volumes, [0] + [-1] * len(spec.data_volume_ids))
            ],
            "interfaces": [
                i | (groups if spec.security_group_ids else {}) for i in interfaces
            ],
            "password": spec.password,
            "user_data": _base64(spec.user_data or ""),
            "tags": spec.tags,
        },
    )


def _base64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


def _reason(error: BaseException) -> str:
    if isinstance(error, KeyboardInterrupt):
        return "interrupted"
    if isinstance(error, gcore.APIError):
        return describe(error)
    return str(error)


def _unknown(
    spec: Spec,
    started: list[_Started],
    made: dict[str, list[str]],
    error: BaseException,
) -> str:
    lines = [
        _reason(error),
        "  It is not known how far this got, so nothing was deleted. Check:",
        f"  kernwerk instance list  (name: {spec.name})",
    ]
    lines += [f"  {kind[:-1]} {i}" for kind, ids in made.items() for i in ids]
    lines += [f"  kernwerk task show {t}" for s in started for t in s.tasks]
    if spec.windows and made["volumes"]:
        lines.append(f"  If it exists, its Admin password is {spec.password}")
    return "\n".join(lines)


def _clean_up(
    cloud: Cloud,
    started: list[_Started],
    made: dict[str, list[str]],
    error: BaseException,
) -> list[str]:
    """Delete what create() made; returns what could not be deleted."""
    note("That failed. Deleting what was created ...")
    sdk = cloud.client.cloud
    left: list[str] = []
    # The request that failed has nothing to show, but others may be under way.
    for s in started:
        try:
            made.setdefault(s.kind, []).append(cloud.created(s.tasks, s.kind, s.what))
        except TaskFailed:
            pass
        except _ANY_FAILURE:
            left += [f"whatever task {t} creates" for t in s.tasks]

    # A failed create can leave an instance in the state "error" behind, which
    # still holds the volume and the ports.
    broken = getattr(error, "task", None)
    broken = broken and broken.created_resources and broken.created_resources.instances
    steps: list[tuple[str, str, Callable[[], Any]]] = []
    for i in broken or []:
        steps.append(
            (
                "instance",
                i,
                lambda i=i: sdk.instances.delete(i, project_id=cloud.project_id),
            )
        )
    for i in made["volumes"]:
        steps.append(("volume", i, lambda i=i: sdk.volumes.delete(i, **cloud.here)))
    for i in made["ports"]:
        steps.append(
            ("port", i, lambda i=i: sdk.ports.delete(i, project_id=cloud.project_id))
        )
    for kind, i, request in steps:
        try:
            cloud.wait(request().tasks, f"Deleting {kind} {i}")
        except gcore.NotFoundError:
            pass
        except _ANY_FAILURE:
            left.append(f"{kind} {i}")
    return left


# delete


def delete(
    cloud: Cloud, instance: Any, everything: bool, delete_snapshots: bool
) -> Any:
    """Delete an instance with its boot volume and ports, or with everything."""
    if everything:
        scope = {"all_volumes": True, "all_ports": True, "all_floating_ips": True}
    else:
        scope = {"port_ids": [i.port_id for i in instance.interfaces]}
        if instance.boot_volume_id:
            scope["volume_ids"] = [instance.boot_volume_id]
    sdk = cloud.client.cloud.instances
    here = {"project_id": cloud.project_id}
    preview = sdk.delete(instance.id, **here, **scope, dry_run=True)
    snapshots = [r for r in preview.resources_to_delete if r.type == "volume_snapshots"]
    if snapshots and not delete_snapshots:
        names = ", ".join(s.name or s.id for s in snapshots)
        raise KernwerkError(
            f"this would also delete {len(snapshots)} snapshot(s) of the volumes: "
            f"{names}. Use --delete-snapshots if that is fine."
        )
    response = sdk.delete(instance.id, **here, **scope)
    cloud.wait(response.tasks, f"Deleting instance {instance.name!r}")
    return response


# reading instances


def ips(instance: Any, private: bool = False) -> list[str]:
    """Public (or private) addresses, IPv4 first."""
    found = []
    for interface in instance.interfaces:
        for a in interface.ip_assignments:
            is_public = ipaddress.ip_address(a.ip_address).is_global
            if is_public != private:
                found.append(a.ip_address)
            if a.floating_ip and not private:
                found.append(a.floating_ip.ip_address)
    return sorted(found, key=lambda ip: ":" in ip)


def login_user(cloud: Cloud, instance: Any) -> str:
    """The user that the image sets up, from what the boot volume knows."""
    metadata: dict[str, str] = {}
    if instance.boot_volume_id:
        volume = cloud.client.cloud.volumes.get(
            instance.boot_volume_id,
            project_id=cloud.project_id,
            region_id=instance.region_id,
        )
        metadata = volume.volume_image_metadata or {}
    return user_for(metadata.get("os_type"), metadata.get("os_distro"))


def user_for(os_type: str | None, distro: str | None) -> str:
    if os_type == "windows" or (distro or "").startswith("windows"):
        return windows.ADMIN
    if not distro:
        raise KernwerkError("cannot tell the login name from the image; use --user")
    return LOGINS.get(distro.lower(), distro.lower())
