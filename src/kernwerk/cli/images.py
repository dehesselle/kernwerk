# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

"""kernwerk image and flavor"""

from __future__ import annotations

from ..errors import KernwerkError
from .app import App, Resource, positive


def register(subparsers) -> None:
    r = Resource(subparsers, "image", "operating system images")
    p = r.verb("list", list_, "list images that instances can boot from")
    p.add_argument("--os", choices=("linux", "windows"))
    p.add_argument(
        "--visibility",
        choices=("public", "private", "shared"),
        help="your own images are usually shared, with yourself",
    )
    p = r.verb("show", show, "show an image")
    p.add_argument("image", help="ID or name")
    p = r.verb("create", create, "make an image from a volume")
    p.add_argument("name")
    p.add_argument("--volume", required=True, help="ID or name of a bootable volume")
    p.add_argument(
        "--os", choices=("linux", "windows"), default="linux", help="default: linux"
    )
    p = r.verb("upload", upload, "have Gcore download an image from a URL")
    p.add_argument("name")
    p.add_argument("--url", required=True)
    p.add_argument(
        "--os", choices=("linux", "windows"), default="linux", help="default: linux"
    )
    p.add_argument("--arch", choices=("x86_64", "aarch64"), default="x86_64")
    p.add_argument("--firmware", choices=("bios", "uefi"))
    p = r.verb("delete", delete, "delete one of your own images")
    p.add_argument("image", help="ID or name")

    r = Resource(subparsers, "flavor", "instance sizes")
    p = r.verb("list", flavors, "list instance sizes with their prices")
    p.add_argument(
        "--os",
        choices=("linux", "windows"),
        help="Windows needs its own flavors, which include the license",
    )
    p.add_argument("--vcpus", type=positive, help="only this many vCPUs")
    p.add_argument(
        "--all", action="store_true", help="also those that are not available now"
    )


def list_(app: App, args) -> None:
    filters = {"visibility": args.visibility} if args.visibility else {}
    images = [
        i
        for i in app.cloud.images(**filters)
        if not i.is_baremetal and args.os in (None, i.os_type)
    ]
    app.out.list(
        sorted(images, key=lambda i: (i.os_type, i.name)),
        {
            "ID": lambda i: i.id,
            "NAME": lambda i: i.name,
            "OS": lambda i: i.os_type,
            "ARCH": lambda i: i.architecture,
            "MIN_DISK": lambda i: f"{i.min_disk} GiB",
            "VISIBILITY": lambda i: i.visibility,
        },
    )


def show(app: App, args) -> None:
    image = app.cloud.image(args.image)
    image = app.cloud.client.cloud.instances.images.get(
        image.id, **app.cloud.here, include_prices=True
    )
    # Gcore prices public images too, but only storing one's own costs money.
    price = None
    if image.visibility != "public" and image.price_per_month is not None:
        price = f"{image.price_per_month:.2f} {image.currency_code}/month"
    app.out.show(
        image,
        {
            "ID": image.id,
            "Name": image.name,
            "OS": f"{image.os_type}, {image.os_distro} {image.os_version}",
            "Architecture": image.architecture,
            "Firmware": image.hw_firmware_type,
            "Minimum disk": f"{image.min_disk} GiB",
            "Minimum RAM": f"{image.min_ram} MiB",
            "SSH key": image.ssh_key,
            "Visibility": image.visibility,
            "Status": image.status,
            "Price": price,
            "Created": image.created_at,
        },
    )


def _created(app: App, name: str, response) -> None:
    # Copying or downloading a whole disk can take long.
    image_id = app.cloud.created(
        response.tasks, "images", f"Creating image {name!r}", timeout=7200
    )
    image = app.cloud.client.cloud.instances.images.get(image_id, **app.cloud.here)
    app.out.done(
        f"Image {image.name!r} ({image.id}) is created. It costs money until you "
        "delete it.",
        image,
    )


def create(app: App, args) -> None:
    volume = app.cloud.volume(args.volume)
    if volume.status == "in-use":
        raise KernwerkError(
            f"volume {volume.name!r} is attached, and Gcore makes images only from "
            "volumes that are not, even if the instance is stopped. Copy it first:\n"
            f"  kernwerk snapshot create SNAPSHOT --volume {volume.id}\n"
            "  kernwerk volume create COPY --snapshot SNAPSHOT\n"
            f"  kernwerk image create {args.name} --volume COPY"
        )
    response = app.cloud.once.cloud.instances.images.create_from_volume(
        **app.cloud.here, name=args.name, volume_id=volume.id, os_type=args.os
    )
    _created(app, args.name, response)


def upload(app: App, args) -> None:
    extra = {"hw_firmware_type": args.firmware} if args.firmware else {}
    response = app.cloud.once.cloud.instances.images.upload(
        **app.cloud.here,
        name=args.name,
        url=args.url,
        os_type=args.os,
        architecture=args.arch,
        **extra,
    )
    _created(app, args.name, response)


def delete(app: App, args) -> None:
    image = app.cloud.image(args.image)
    response = app.cloud.client.cloud.instances.images.delete(
        image.id, **app.cloud.here
    )
    app.cloud.wait(response.tasks, f"Deleting image {image.name!r}")
    app.out.done(f"Image {image.name!r} is deleted.")


def flavors(app: App, args) -> None:
    cloud = app.cloud
    where = {"project_id": cloud.project_id, "region_ids": [cloud.region_id]}
    filters = {} if args.all else {"available": True}
    if args.os:
        filters["os_types"] = [args.os]
    prices = {
        p.flavor_name: p
        for p in cloud.client.cloud.pricing.instances.flavors.list(**where)
    }
    rows = [
        {"flavor": f, "price": prices.get(f.name)}
        for f in cloud.client.cloud.instances.flavors.list(**where, **filters)
        if args.vcpus in (None, f.vcpus)
    ]
    rows.sort(key=lambda r: (r["price"].monthly if r["price"] else 0, r["flavor"].name))
    columns = {
        "NAME": lambda r: r["flavor"].name,
        "OS": lambda r: r["flavor"].os_type,
        "ARCH": lambda r: r["flavor"].architecture,
        "VCPUS": lambda r: r["flavor"].vcpus,
        "RAM": lambda r: f"{r['flavor'].ram_mib / 1024:g} GiB",
        "HOUR": lambda r: r["price"] and f"{r['price'].hourly:.4f}",
        "MONTH": lambda r: r["price"] and f"{r['price'].monthly:.2f}",
        "CURRENCY": lambda r: r["price"] and r["price"].currency,
    }
    if args.all:
        columns["AVAILABLE"] = lambda r: r["flavor"].available
    app.out.list(rows, columns)
