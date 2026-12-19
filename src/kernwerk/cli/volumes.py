# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

"""kernwerk volume and snapshot"""

from __future__ import annotations

from ..errors import KernwerkError
from .app import App, Resource, positive

TYPES = ("standard", "ssd_hiiops", "ssd_lowlatency", "cold", "ultra")


def register(subparsers) -> None:
    r = Resource(subparsers, "volume", "disks, billed until they are deleted")
    r.verb("list", list_, "list volumes")
    p = r.verb("show", show, "show a volume")
    p.add_argument("volume", help="ID or name")
    p = r.verb("create", create, "create a volume")
    p.add_argument("name")
    p.add_argument("--size", type=positive, metavar="GIB")
    p.add_argument(
        "--type",
        choices=TYPES,
        help="default: standard, or the type of the --snapshot",
    )
    source = p.add_mutually_exclusive_group()
    source.add_argument("--image", help="make it bootable from this image")
    source.add_argument("--snapshot", help="copy this snapshot")
    p.add_argument("--instance", help="attach it to this instance")
    p = r.verb("attach", attach, "attach a volume to an instance")
    p.add_argument("volume", help="ID or name")
    p.add_argument("--instance", required=True, help="ID or name")
    p = r.verb("detach", detach, "detach a volume from its instance")
    p.add_argument("volume", help="ID or name")
    p = r.verb("resize", resize, "make a volume larger; it cannot shrink")
    p.add_argument("volume", help="ID or name")
    p.add_argument("--size", type=positive, required=True, metavar="GIB")
    p = r.verb("delete", delete, "delete a volume")
    p.add_argument("volume", help="ID or name")
    p.add_argument(
        "--delete-snapshots", action="store_true", help="also delete its snapshots"
    )

    r = Resource(subparsers, "snapshot", "volume snapshots, billed until deleted")
    r.verb("list", snapshots, "list snapshots")
    p = r.verb("create", create_snapshot, "take a snapshot of a volume")
    p.add_argument("name")
    p.add_argument("--volume", required=True, help="ID or name")
    p = r.verb("delete", delete_snapshot, "delete a snapshot")
    p.add_argument("snapshot", help="ID or name")


def _attached_to(volume) -> list[str]:
    return [a.instance_name or a.server_id for a in volume.attachments if a.server_id]


def list_(app: App, args) -> None:
    app.out.list(
        app.cloud.volumes(),
        {
            "ID": lambda v: v.id,
            "NAME": lambda v: v.name,
            "SIZE": lambda v: f"{v.size} GiB",
            "TYPE": lambda v: v.volume_type,
            "BOOT": lambda v: v.bootable,
            "STATUS": lambda v: v.status,
            "INSTANCE": _attached_to,
        },
    )


def show(app: App, args) -> None:
    v = app.cloud.volume(args.volume)
    v = app.cloud.client.cloud.volumes.get(v.id, **app.cloud.here)
    app.out.show(
        v,
        {
            "ID": v.id,
            "Name": v.name,
            "Size": f"{v.size} GiB",
            "Type": v.volume_type,
            "Bootable": v.bootable,
            "Status": v.status,
            "Instance": _attached_to(v),
            "Snapshots": v.snapshot_ids,
            "Region": v.region,
            "Created": v.created_at,
        },
    )


def create(app: App, args) -> None:
    cloud = app.cloud
    body: dict = {"name": args.name}
    if args.type:
        body["type_name"] = args.type
    if args.image:
        image = cloud.image(args.image)
        body |= {"source": "image", "image_id": image.id}
        body["size"] = args.size or image.min_disk
    elif args.snapshot:
        body |= {"source": "snapshot"}
        body["snapshot_id"] = cloud.snapshot(args.snapshot).id
        if args.size:
            body["size"] = args.size
    elif args.size:
        body |= {"source": "new-volume", "size": args.size}
    else:
        raise KernwerkError("give --size, or --image or --snapshot to copy from")
    if args.instance:
        body["instance_id_to_attach_to"] = cloud.instance(args.instance).id
    response = cloud.once.cloud.volumes.create(**cloud.here, **body)
    volume_id = cloud.created(
        response.tasks, "volumes", f"Creating volume {args.name!r}"
    )
    volume = cloud.client.cloud.volumes.get(volume_id, **cloud.here)
    app.out.done(
        f"Volume {volume.name!r} ({volume.id}) is created, {volume.size} GiB.", volume
    )


def attach(app: App, args) -> None:
    volume = app.cloud.volume(args.volume)
    instance = app.cloud.instance(args.instance)
    response = app.cloud.client.cloud.volumes.attach_to_instance(
        volume.id, **app.cloud.here, instance_id=instance.id
    )
    app.cloud.wait(response.tasks, f"Attaching volume {volume.name!r}")
    app.out.done(f"Volume {volume.name!r} is attached to {instance.name!r}.")


def detach(app: App, args) -> None:
    volume = app.cloud.volume(args.volume)
    attached = [a.server_id for a in volume.attachments if a.server_id]
    if not attached:
        raise KernwerkError(f"volume {volume.name!r} is not attached")
    for instance_id in attached:
        response = app.cloud.client.cloud.volumes.detach_from_instance(
            volume.id, **app.cloud.here, instance_id=instance_id
        )
        app.cloud.wait(response.tasks, f"Detaching volume {volume.name!r}")
    app.out.done(f"Volume {volume.name!r} is detached.")


def resize(app: App, args) -> None:
    volume = app.cloud.volume(args.volume)
    if args.size <= volume.size:
        raise KernwerkError(f"volume {volume.name!r} already has {volume.size} GiB")
    response = app.cloud.client.cloud.volumes.resize(
        volume.id, **app.cloud.here, size=args.size
    )
    app.cloud.wait(response.tasks, f"Resizing volume {volume.name!r}")
    app.out.done(
        f"Volume {volume.name!r} has {args.size} GiB now. The file system in it may "
        "need to be extended too."
    )


def delete(app: App, args) -> None:
    volume = app.cloud.volume(args.volume)
    # The list may come without snapshots, so they are looked up.
    ids = [s.id for s in app.cloud.snapshots() if s.volume_id == volume.id]
    if ids and not args.delete_snapshots:
        raise KernwerkError(
            f"volume {volume.name!r} has {len(ids)} snapshot(s). "
            "Use --delete-snapshots to delete them with it."
        )
    extra = {"snapshots": ",".join(ids)} if ids else {}
    response = app.cloud.client.cloud.volumes.delete(
        volume.id, **app.cloud.here, **extra
    )
    app.cloud.wait(response.tasks, f"Deleting volume {volume.name!r}")
    app.out.done(f"Volume {volume.name!r} is deleted.")


def snapshots(app: App, args) -> None:
    app.out.list(
        app.cloud.snapshots(),
        {
            "ID": lambda s: s.id,
            "NAME": lambda s: s.name,
            "SIZE": lambda s: f"{s.size} GiB",
            "STATUS": lambda s: s.status,
            "VOLUME": lambda s: s.volume_id,
            "CREATED": lambda s: s.created_at,
        },
    )


def create_snapshot(app: App, args) -> None:
    cloud = app.cloud
    volume = cloud.volume(args.volume)
    response = cloud.once.cloud.volume_snapshots.create(
        **cloud.here, name=args.name, volume_id=volume.id
    )
    snapshot_id = cloud.created(
        response.tasks, "snapshots", f"Creating snapshot {args.name!r}"
    )
    snapshot = cloud.client.cloud.volume_snapshots.get(snapshot_id, **cloud.here)
    app.out.done(f"Snapshot {snapshot.name!r} ({snapshot.id}) is created.", snapshot)


def delete_snapshot(app: App, args) -> None:
    snapshot = app.cloud.snapshot(args.snapshot)
    response = app.cloud.client.cloud.volume_snapshots.delete(
        snapshot.id, **app.cloud.here
    )
    app.cloud.wait(response.tasks, f"Deleting snapshot {snapshot.name!r}")
    app.out.done(f"Snapshot {snapshot.name!r} is deleted.")
