# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

"""kernwerk instance"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from .. import ssh, windows
from ..errors import KernwerkError
from .app import App, Resource, positive, tag
from .volumes import TYPES


def register(subparsers) -> None:
    r = Resource(subparsers, "instance", "virtual machines")
    r.verb("list", list_, "list instances, in all regions unless --region is given")

    def verb(name, run, help, **kwargs):
        p = r.verb(name, run, help, **kwargs)
        p.add_argument("instance", help="ID or name")
        return p

    verb("show", show, "show an instance")

    p = r.verb("create", create, "create an instance and wait until it runs")
    p.add_argument("name")
    p.add_argument("--image", required=True, help="ID or name")
    p.add_argument(
        "--flavor", required=True, help="size; Windows has its own (g3aw-...)"
    )
    p.add_argument(
        "--ssh-key",
        metavar="KEY",
        help="registered key for the login; on Windows, kernwerk sets up OpenSSH with it",
    )
    p.add_argument(
        "--password",
        help="password for the login (default on Windows: a generated one)",
    )
    p.add_argument(
        "--user-data",
        type=Path,
        metavar="FILE",
        help="cloud-init file, or a script for Windows starting with #ps1_sysnative",
    )
    p.add_argument(
        "--volume-size",
        type=positive,
        metavar="GIB",
        help="boot volume (default: 20, on Windows 60, or what the image needs)",
    )
    p.add_argument(
        "--volume-type", choices=TYPES, default="standard", help="default: standard"
    )
    p.add_argument(
        "--volume",
        action="append",
        default=[],
        help="existing volume to attach; may be repeated",
    )
    p.add_argument(
        "--network",
        action="append",
        default=[],
        help="private network to join; may be repeated",
    )
    p.add_argument("--no-public-ip", action="store_true")
    p.add_argument(
        "--security-group",
        action="append",
        default=[],
        help="may be repeated (default: the project's default group, which lets "
        "everyone reach SSH and RDP)",
    )
    p.add_argument("--tag", type=tag, action="append", default=[], metavar="KEY=VALUE")
    p.add_argument(
        "--dry-run", action="store_true", help="show the price and create nothing"
    )
    p.add_argument(
        "--wait-ssh", action="store_true", help="also wait until the SSH login works"
    )
    _identity(p)

    p = verb("delete", delete, "delete an instance, its boot volume and its ports")
    p.add_argument(
        "--all",
        action="store_true",
        help="also delete attached data volumes and floating IPs",
    )
    p.add_argument(
        "--delete-snapshots",
        action="store_true",
        help="allow it when volumes to delete have snapshots, which go with them",
    )

    verb("start", start, "start a stopped instance")
    verb("stop", stop, "stop an instance; its volumes and IPs still cost money")
    p = verb("reboot", reboot, "reboot an instance")
    p.add_argument("--hard", action="store_true", help="like pulling the plug")

    p = verb("resize", resize, "change the flavor; restarts the instance")
    p.add_argument("--flavor", required=True)
    p = verb("rename", rename, "rename an instance")
    p.add_argument("name")

    p = verb(
        "rebuild",
        rebuild,
        "reinstall Linux and lose everything on the boot volume",
    )
    p.add_argument("--image", help="default: the same again")
    p.add_argument("--ssh-key", metavar="KEY", help="default: the same again")
    p.add_argument("--user-data", type=Path, metavar="FILE")

    p = verb("ip", ip, "print the public IP address")
    p.add_argument("--private", action="store_true", help="the private one instead")

    p = verb(
        "ssh",
        ssh_,
        "log in with ssh, or run a command",
        usage="%(prog)s [options] instance [-- COMMAND [ARG ...]]",
    )
    p.add_argument("--user", help="default: the user that the image sets up")
    _identity(p)
    p.add_argument("--private", action="store_true", help="use the private address")
    p.add_argument(
        "--ssh-option",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="passed to ssh as -o, e.g. StrictHostKeyChecking=accept-new; may be "
        "repeated",
    )
    p.set_defaults(takes_command=True)

    verb("console", console, "print the address of the browser console")
    verb("price", price, "show what an instance costs now")


def _identity(parser) -> None:
    parser.add_argument(
        "-i",
        "--identity",
        type=Path,
        metavar="FILE",
        help="private key for ssh (default: what ssh finds itself)",
    )


def list_(app: App, args) -> None:
    from ..provision import ips

    app.out.list(
        app.cloud.instances(),
        {
            "ID": lambda i: i.id,
            "NAME": lambda i: i.name,
            "STATUS": lambda i: i.status,
            "FLAVOR": lambda i: i.flavor_name,
            "PUBLIC IP": ips,
            "PRIVATE IP": lambda i: ips(i, private=True),
            "REGION": lambda i: app.cloud.region_name(i.region_id),
        },
    )


def show(app: App, args) -> None:
    from ..provision import ips

    i = app.cloud.instance(args.instance)
    app.out.show(
        i,
        {
            "ID": i.id,
            "Name": i.name,
            "Status": i.status,
            "Flavor": i.flavor_name,
            "Region": app.cloud.region_name(i.region_id),
            "Public IP": ips(i),
            "Private IP": ips(i, private=True),
            "Boot volume": i.boot_volume_id,
            "Data volumes": i.data_volume_ids,
            "Ports": [p.port_id for p in i.interfaces],
            "Tags": i.tags,
            "Created": i.created_at,
        },
    )


def _read(path: Path | None) -> str | None:
    if path is None:
        return None
    try:
        return path.expanduser().read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise KernwerkError(f"cannot read {path}: {e}") from None


def _price_lines(p) -> dict[str, str]:
    def line(part) -> str:
        return f"{part.hourly:.4f}/h, {part.monthly:.2f}/month"

    lines = {f"Flavor {p.flavor.name}": line(p.flavor)}
    if p.boot_volume:
        v = p.boot_volume
        lines[f"Boot volume, {v.size} GiB {v.type}"] = line(v)
    for v in p.data_volumes:
        lines[f"Data volume, {v.size} GiB {v.type}"] = line(v)
    if p.external_ips.count:
        lines[f"Public IPs, {p.external_ips.count}"] = line(p.external_ips)
    if p.floating_ips.count:
        lines[f"Floating IPs, {p.floating_ips.count}"] = line(p.floating_ips)
    lines[f"Total in {p.currency}, {p.tax_percent:g} % tax included"] = line(p)
    return lines


def create(app: App, args) -> None:
    from .. import provision
    from ..api import note

    cloud = app.cloud
    if any(i.name == args.name for i in cloud.instances()):
        raise KernwerkError(f"an instance named {args.name!r} exists already")
    image = cloud.image(args.image)
    is_windows = image.os_type == "windows"
    key = cloud.ssh_key(args.ssh_key) if args.ssh_key else None
    own = _read(args.user_data)
    if args.wait_ssh and not key:
        raise KernwerkError("--wait-ssh needs --ssh-key")
    if args.identity and not args.identity.is_file():
        raise KernwerkError(f"there is no key file {args.identity}")

    # Settled now, because nothing may fail between creating the instance and
    # showing its password.
    try:
        user = provision.user_for(image.os_type, image.os_distro)
    except KernwerkError:
        user = None  # an image of one's own that does not name its distribution
        if args.wait_ssh:
            raise KernwerkError(
                f"image {image.name!r} does not say which user it sets up, so "
                "--wait-ssh cannot log in"
            ) from None

    password, user_data = args.password, own
    if is_windows:
        password = password or windows.generate_password()
        if reason := windows.problem(password):
            raise KernwerkError(f"Windows would refuse this password: {reason}")
        name = args.user_data.name if args.user_data else ""
        user_data = windows.user_data(key and key.public_key, own, name)

    spec = provision.Spec(
        name=args.name,
        image=image,
        flavor=provision.flavor(cloud, args.flavor),
        volume_size=args.volume_size or max(image.min_disk, 60 if is_windows else 20),
        volume_type=args.volume_type,
        public=not args.no_public_ip,
        network_ids=[cloud.network(n).id for n in args.network],
        security_group_ids=[cloud.security_group(g).id for g in args.security_group],
        data_volume_ids=[cloud.volume(v).id for v in args.volume],
        ssh_key=key,
        password=password,
        user_data=user_data,
        tags=dict(args.tag),
    )
    spec.check()
    price = provision.price(cloud, spec)
    if args.dry_run:
        return app.out.show(price, _price_lines(price))
    note(
        f"This costs {price.hourly:.4f} {price.currency} per hour, "
        f"{price.monthly:.2f} per month, {price.tax_percent:g} % tax included."
    )
    if not (key or password or own):
        note("Without --ssh-key, --password or --user-data, nobody can log in.")

    instance_id = provision.create(cloud, spec)
    instance = cloud.client.cloud.instances.get(
        instance_id, project_id=cloud.project_id
    )
    addresses = provision.ips(instance) or provision.ips(instance, private=True)
    # Shown before waiting for SSH: it is the only time Gcore or kernwerk tells.
    if app.out.json:
        login = {"user": user, "password": password}
        app.out.data({"instance": instance, "login": login, "price": price})
    else:
        fields = {
            "Instance": f"{instance.name} ({instance.id})",
            "Address": addresses,
            "User": user,
        }
        if password and not args.password:
            fields["Password"] = f"{password}  (for RDP; it is not shown again)"
        app.out.show(instance, fields)
    sys.stdout.flush()

    if args.wait_ssh:
        note("Waiting for the SSH login ...")
        # Windows starts more than once and installs things before SSH works.
        ssh.wait_for_login(
            addresses[0], user, args.identity, 900 if is_windows else 180, note
        )
        note("The SSH login works.")


def delete(app: App, args) -> None:
    from ..provision import delete as delete_instance

    instance = app.cloud.instance(args.instance)
    result = delete_instance(app.cloud, instance, args.all, args.delete_snapshots)
    lines = [f"Instance {instance.name!r} is deleted."]
    if kept := result.resources_to_preserve:
        lines.append("These stay and go on costing money:")
        lines += [f"  {r.type} {r.id} {r.name or ''}".rstrip() for r in kept]
    app.out.done("\n".join(lines), result)


def _action(app: App, args, action: str, what: str, done: str) -> None:
    instance = app.cloud.instance(args.instance)
    response = app.cloud.client.cloud.instances.action(
        instance.id, project_id=app.cloud.project_id, action=action
    )
    app.cloud.wait(response.tasks, f"{what} instance {instance.name!r}")
    app.out.done(f"Instance {instance.name!r} {done}")


def start(app: App, args) -> None:
    _action(app, args, "start", "Starting", "is started.")


def stop(app: App, args) -> None:
    _action(
        app,
        args,
        "stop",
        "Stopping",
        "is stopped. Its volumes and IPs still cost money.",
    )


def reboot(app: App, args) -> None:
    action = "reboot_hard" if args.hard else "reboot"
    _action(app, args, action, "Rebooting", "is rebooted.")


def _update(app: App, instance, what: str, **changes) -> None:
    response = app.cloud.client.cloud.instances.update(
        instance.id, project_id=app.cloud.project_id, **changes
    )
    app.cloud.wait(response.tasks, f"{what} instance {instance.name!r}")


def resize(app: App, args) -> None:
    instance = app.cloud.instance(args.instance)
    _update(app, instance, "Resizing", flavor_name=args.flavor)
    app.out.done(f"Instance {instance.name!r} has the flavor {args.flavor} now.")


def rename(app: App, args) -> None:
    instance = app.cloud.instance(args.instance)
    _update(app, instance, "Renaming", name=args.name)
    app.out.done(f"Instance {instance.name!r} is named {args.name!r} now.")


def rebuild(app: App, args) -> None:
    import base64

    from ..provision import login_user

    cloud = app.cloud
    instance = cloud.instance(args.instance)
    here = {"project_id": cloud.project_id, "region_id": instance.region_id}
    body = {}
    if args.image:
        from ..api import find

        images = cloud.client.cloud.instances.images.list(**here)
        image = find(images, args.image, "image")
        is_windows = image.os_type == "windows"
        body["image_id"] = image.id
    else:
        is_windows = login_user(cloud, instance) == windows.ADMIN
    if is_windows:
        raise KernwerkError(
            "a rebuild cannot set the password that Windows needs; "
            "delete the instance and create a new one"
        )
    if args.ssh_key:
        body["ssh_key_name"] = cloud.ssh_key(args.ssh_key).name
    if user_data := _read(args.user_data):
        body["user_data"] = base64.b64encode(user_data.encode()).decode()
    response = cloud.client.cloud.instances.rebuild(instance.id, **here, **body)
    cloud.wait(response.tasks, f"Rebuilding instance {instance.name!r}")
    app.out.done(f"Instance {instance.name!r} is rebuilt.")


def _address(instance, private: bool) -> str:
    from ..provision import ips

    found = ips(instance, private)
    if not found:
        kind = "private" if private else "public"
        raise KernwerkError(f"instance {instance.name!r} has no {kind} address")
    return found[0]


def ip(app: App, args) -> None:
    print(_address(app.cloud.instance(args.instance), args.private))


def ssh_(app: App, args) -> int:
    from ..provision import login_user

    instance = app.cloud.instance(args.instance)
    host = _address(instance, args.private)
    user = args.user or login_user(app.cloud, instance)
    options = [part for option in args.ssh_option for part in ("-o", option)]
    argv = ssh.command(host, user, args.identity, options)
    return subprocess.call([*argv, *args.command])


def console(app: App, args) -> None:
    instance = app.cloud.instance(args.instance)
    result = app.cloud.client.cloud.instances.console.get(
        instance.id, project_id=app.cloud.project_id
    )
    app.out.done(result.remote_console.url, result)


def price(app: App, args) -> None:
    instance = app.cloud.instance(args.instance)
    result = app.cloud.client.cloud.pricing.instances.get(
        instance.id, project_id=app.cloud.project_id
    )
    if instance.status == "stopped":
        # Gcore gives the same price as for a running instance.
        print(
            "The instance is stopped, so its flavor costs nothing right now.",
            file=sys.stderr,
        )
    app.out.show(result, _price_lines(result))
