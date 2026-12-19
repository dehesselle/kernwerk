# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

"""Access to Gcore: the SDK client, name lookup, waiting for tasks, errors.

Importing this module loads the SDK, which takes a moment. The CLI imports it
only once a command needs it.
"""

from __future__ import annotations

import sys
import time
from collections.abc import Callable, Iterable
from functools import cached_property
from typing import Any

import gcore
from gcore import Gcore

from .config import Context
from .errors import KernwerkError, OutcomeUnknown, TaskFailed, WaitTimeout

TASK_TIMEOUT = 600.0
REPORT_INTERVAL = 30.0
POLL_INTERVAL = 2.0


def find[T](
    items: Iterable[T],
    ref: str | int,
    kind: str,
    names: Callable[[T], Iterable[str]] = lambda item: [item.name],
) -> T:
    """The item with this ID, else the only one with exactly this name."""
    items = list(items)
    for item in items:
        if str(item.id) == str(ref):
            return item
    matches = [item for item in items if ref in names(item)]
    if not matches:
        raise KernwerkError(f"no {kind} {ref!r}")
    if len(matches) > 1:
        ids = ", ".join(str(item.id) for item in matches)
        raise KernwerkError(f"more than one {kind} is named {ref!r}, use an ID: {ids}")
    return matches[0]


def make_client(token: str) -> Gcore:
    return Gcore(api_key=token)


class Cloud:
    """One account, project and region."""

    def __init__(
        self,
        context: Context,
        project: str | None = None,
        region: str | None = None,
        client: Gcore | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.client = client or make_client(context.token)
        self._context = context
        self._project = project
        self._region = region
        self._sleep = sleep

    @cached_property
    def once(self) -> Gcore:
        """The client for requests that create something billable.

        The SDK repeats a request whose answer got lost. For a create, that
        could make a second resource that nobody knows about.
        """
        return self.client.with_options(max_retries=0)

    # project and region

    @cached_property
    def projects(self) -> list[Any]:
        return list(self.client.cloud.projects.list())

    @cached_property
    def regions(self) -> list[Any]:
        return list(self.client.cloud.regions.list())

    def find_region(self, ref: str) -> Any:
        return find(
            self.regions,
            ref.lower(),
            "region",
            lambda r: {n.lower() for n in (r.display_name, r.slug, r.keystone_name)},
        )

    def region_name(self, region_id: int | None) -> str:
        for r in self.regions:
            if r.id == region_id:
                return r.display_name
        return str(region_id)

    @cached_property
    def project_id(self) -> int:
        if self._project:
            return find(self.projects, self._project, "project").id
        if self._context.project_id:
            return self._context.project_id
        if len(self.projects) == 1:
            return self.projects[0].id
        for p in self.projects:
            if p.is_default:
                return p.id
        raise KernwerkError("no project chosen: use --project")

    @cached_property
    def region_id(self) -> int:
        if self._region:
            return self.find_region(self._region).id
        if self._context.region_id:
            return self._context.region_id
        raise KernwerkError(
            "no region chosen: use --region, or `kernwerk context set --region` "
            "to store one. `kernwerk region list` shows them."
        )

    @property
    def region_given(self) -> bool:
        return bool(self._region)

    @property
    def here(self) -> dict[str, int]:
        """The arguments of SDK calls that work in one project and region."""
        return {"project_id": self.project_id, "region_id": self.region_id}

    # resources by ID or name

    def instances(self, **filters: Any) -> list[Any]:
        """The project's instances: in every region unless --region is given."""
        if self.region_given:
            filters["region_ids"] = [self.region_id]
        return list(
            self.client.cloud.instances.list(project_id=self.project_id, **filters)
        )

    def instance(self, ref: str) -> Any:
        return find(self.instances(), ref, "instance")

    def images(self, **filters: Any) -> list[Any]:
        return list(self.client.cloud.instances.images.list(**self.here, **filters))

    def image(self, ref: str) -> Any:
        return find(self.images(), ref, "image")

    def ssh_keys(self) -> list[Any]:
        return list(self.client.cloud.ssh_keys.list(project_id=self.project_id))

    def ssh_key(self, ref: str) -> Any:
        return find(self.ssh_keys(), ref, "SSH key")

    def volumes(self) -> list[Any]:
        return list(self.client.cloud.volumes.list(**self.here))

    def volume(self, ref: str) -> Any:
        return find(self.volumes(), ref, "volume")

    def snapshots(self) -> list[Any]:
        return list(self.client.cloud.volume_snapshots.list(**self.here))

    def snapshot(self, ref: str) -> Any:
        return find(self.snapshots(), ref, "snapshot")

    def security_groups(self) -> list[Any]:
        return list(self.client.cloud.security_groups.list(**self.here))

    def security_group(self, ref: str) -> Any:
        return find(self.security_groups(), ref, "security group")

    def networks(self, **filters: Any) -> list[Any]:
        """The project's own networks; owned_by="any" adds shared and public ones."""
        return list(self.client.cloud.networks.list(**self.here, **filters))

    def network(self, ref: str) -> Any:
        return find(self.networks(), ref, "network")

    def subnets(self) -> list[Any]:
        return list(self.client.cloud.networks.subnets.list(**self.here))

    def subnet(self, ref: str) -> Any:
        return find(self.subnets(), ref, "subnet")

    def ports(self) -> list[Any]:
        return list(
            self.client.cloud.ports.list(
                project_id=self.project_id, region_ids=[self.region_id]
            )
        )

    def port(self, ref: str) -> Any:
        return find(self.ports(), ref, "port", addresses)

    def floating_ips(self) -> list[Any]:
        return list(self.client.cloud.floating_ips.list(**self.here))

    def floating_ip(self, ref: str) -> Any:
        return find(
            self.floating_ips(),
            ref,
            "floating IP",
            lambda ip: [ip.floating_ip_address],
        )

    # tasks

    def wait(
        self, task_ids: Iterable[str], what: str, timeout: float = TASK_TIMEOUT
    ) -> list[Any]:
        """Wait until every task is finished.

        The SDK's own *_and_poll helpers wait only for the first task and
        raise a bare ValueError, so they are not used.
        """
        start = last_report = time.monotonic()
        done = []
        for task_id in task_ids:
            while True:
                try:
                    task = self.client.cloud.tasks.get(task_id)
                except (gcore.APIConnectionError, gcore.InternalServerError):
                    task = None  # the task goes on without us
                if task and task.state == "ERROR":
                    raise TaskFailed(what, task)
                if task and task.state == "FINISHED":
                    done.append(task)
                    break
                now = time.monotonic()
                if now - start > timeout:
                    raise WaitTimeout(
                        f"{what} is still running after {timeout:.0f} s; "
                        f"see `kernwerk task show {task_id}`"
                    )
                if now - last_report >= REPORT_INTERVAL:
                    state = task.state if task else "no answer from Gcore"
                    note(f"  {now - start:.0f} s: {what}: {state}")
                    last_report = now
                self._sleep(POLL_INTERVAL)
        return done

    def created(
        self,
        task_ids: Iterable[str],
        kind: str,
        what: str,
        timeout: float = TASK_TIMEOUT,
    ) -> str:
        """Wait, then return the ID of the one resource that was created."""
        for task in self.wait(task_ids, what, timeout):
            ids = getattr(task.created_resources, kind, None)
            if ids:
                return ids[0]
        raise OutcomeUnknown(f"{what} finished, but Gcore did not say what it created")


def addresses(port: Any) -> list[str]:
    """The fixed IP addresses of a port or of an instance's interface."""
    return [a.ip_address for a in port.ip_assignments]


def outcome_unknown(error: BaseException) -> bool:
    """Whether a failed request may have had an effect all the same."""
    return isinstance(
        error,
        gcore.APIConnectionError
        | gcore.InternalServerError
        | gcore.APIResponseValidationError
        | OutcomeUnknown
        | KeyboardInterrupt,
    )


def describe(error: gcore.APIError) -> str:
    """One readable message from an SDK error."""
    if isinstance(error, gcore.APIConnectionError):
        message = f"no answer from Gcore: {error.__cause__ or error.message}"
        if error.request.method != "GET":
            message += (
                "\n  The request may have worked all the same. "
                "Look before you repeat it."
            )
        return message
    body = error.body if isinstance(error.body, dict) else {}
    if isinstance(body.get("error"), dict):
        body = body["error"]
    lines = [
        str(
            body.get("detail")
            or body.get("message")
            or body.get("title")
            or error.message
        )
    ]
    for item in body.get("errors") or []:
        if isinstance(item, dict):
            where = ".".join(str(part) for part in item.get("loc") or [])
            lines.append(f"  {where}: {item.get('detail') or item.get('message')}")
    if body.get("hint"):
        lines.append(f"  {body['hint']}")
    if isinstance(error, gcore.AuthenticationError):
        lines.append("  Check the token: `kernwerk context create` stores a new one.")
    if isinstance(error, gcore.APIStatusError):
        request_id = body.get("request_id")
        lines[0] += (
            f" (HTTP {error.status_code}{f', {request_id}' if request_id else ''})"
        )
    return "\n".join(lines)


def note(message: str) -> None:
    """Progress goes to stderr, so that stdout holds only the result."""
    print(message, file=sys.stderr, flush=True)
