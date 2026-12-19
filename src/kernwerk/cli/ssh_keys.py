# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

"""kernwerk ssh-key"""

from __future__ import annotations

from pathlib import Path

from .. import ssh
from .app import App, Resource


def register(subparsers) -> None:
    r = Resource(subparsers, "ssh-key", "SSH keys for new instances")
    r.verb("list", list_, "list the project's SSH keys")
    p = r.verb("create", create, "register a public key")
    p.add_argument("name")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--public-key-file", type=Path, metavar="FILE", help="public key to register"
    )
    source.add_argument(
        "--generate",
        type=Path,
        metavar="PATH",
        help="make a new Ed25519 key pair here (PATH and PATH.pub) and register it; "
        "the private key never leaves this computer",
    )
    p = r.verb("delete", delete, "delete a key at Gcore; instances keep it")
    p.add_argument("key", help="ID or name")


def list_(app: App, args) -> None:
    app.out.list(
        app.cloud.ssh_keys(),
        {
            "ID": lambda k: k.id,
            "NAME": lambda k: k.name,
            "FINGERPRINT": lambda k: k.fingerprint,
            "CREATED": lambda k: k.created_at,
        },
    )


def create(app: App, args) -> None:
    project_id = app.cloud.project_id  # a wrong context fails before a key is made
    if args.generate:
        public_key = ssh.generate_key(args.generate.expanduser(), args.name)
    else:
        public_key = ssh.read_public_key(args.public_key_file.expanduser())
    key = app.cloud.client.cloud.ssh_keys.create(
        project_id=project_id, name=args.name, public_key=public_key
    )
    where = f" The private key is {args.generate}." if args.generate else ""
    app.out.done(f"SSH key {key.name!r} ({key.id}) is registered.{where}", key)


def delete(app: App, args) -> None:
    key = app.cloud.ssh_key(args.key)
    app.cloud.client.cloud.ssh_keys.delete(key.id, project_id=app.cloud.project_id)
    app.out.done(f"SSH key {key.name!r} is deleted.")
