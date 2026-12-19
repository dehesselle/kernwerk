# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

"""kernwerk network, subnet, port, floating-ip and security-group"""

from __future__ import annotations

import argparse
import ipaddress

from ..errors import KernwerkError
from .app import App, Resource


def register(subparsers) -> None:
    r = Resource(subparsers, "network", "private networks")
    r.verb("list", list_, "list networks")
    p = r.verb("create", create, "create a private network")
    p.add_argument("name")
    p.add_argument(
        "--no-router",
        action="store_true",
        help="without a router, the network has no way out",
    )
    p = r.verb("delete", delete, "delete a network")
    p.add_argument("network", help="ID or name")

    r = Resource(subparsers, "subnet", "address ranges in private networks")
    r.verb("list", subnets, "list subnets")
    p = r.verb("create", create_subnet, "create a subnet")
    p.add_argument("name")
    p.add_argument("--network", required=True, help="ID or name")
    p.add_argument("--cidr", required=True, help="e.g. 10.0.0.0/24")
    p.add_argument("--no-gateway", action="store_true")
    p.add_argument("--no-dhcp", action="store_true")
    p.add_argument("--dns", action="append", metavar="IP", help="may be repeated")
    p = r.verb("delete", delete_subnet, "delete a subnet")
    p.add_argument("subnet", help="ID or name")

    r = Resource(subparsers, "port", "network ports; their public IPs cost money")
    p = r.verb("list", ports, "list ports")
    p.add_argument(
        "--unattached", action="store_true", help="only ports that nothing uses"
    )
    p = r.verb("delete", delete_port, "delete a port")
    p.add_argument("port", help="ID or IP address")

    r = Resource(subparsers, "floating-ip", "public IPs for private networks")
    r.verb("list", floating_ips, "list floating IPs")
    p = r.verb("create", create_floating_ip, "reserve a floating IP")
    _target(p, required=False)
    p = r.verb("assign", assign, "point a floating IP at an instance")
    p.add_argument("floating_ip", metavar="floating-ip", help="ID or address")
    _target(p, required=True)
    p = r.verb("unassign", unassign, "take a floating IP off; it stays reserved")
    p.add_argument("floating_ip", metavar="floating-ip", help="ID or address")
    p = r.verb("delete", delete_floating_ip, "give a floating IP back")
    p.add_argument("floating_ip", metavar="floating-ip", help="ID or address")

    r = Resource(subparsers, "security-group", "firewalls")
    r.verb("list", groups, "list security groups")
    p = r.verb("show", show_group, "show a security group's rules")
    p.add_argument("group", help="ID or name")
    p = r.verb(
        "create", create_group, "create a security group that lets nothing in yet"
    )
    p.add_argument("name")
    p.add_argument("--description")
    p.add_argument(
        "--default-rules",
        action="store_true",
        help="start with Gcore's rules, which let everyone reach SSH and RDP",
    )
    p = r.verb("delete", delete_group, "delete a security group")
    p.add_argument("group", help="ID or name")
    p = r.verb("add-rule", add_rule, "allow traffic")
    p.add_argument("group", help="ID or name")
    p.add_argument(
        "--direction",
        choices=("ingress", "egress"),
        default="ingress",
        help="default: ingress",
    )
    p.add_argument(
        "--protocol",
        choices=("tcp", "udp", "icmp", "any"),
        default="tcp",
        help="default: tcp",
    )
    p.add_argument(
        "--port", type=port_range, metavar="PORT[-PORT]", help="default: all"
    )
    p.add_argument(
        "--cidr",
        type=cidr,
        action="append",
        help="the other side, e.g. 203.0.113.7/32; may be repeated (default: everyone, "
        "IPv4 only)",
    )
    p.add_argument("--description")
    p = r.verb("delete-rule", delete_rule, "remove a rule")
    p.add_argument("group", help="ID or name")
    p.add_argument("rule", help="ID")


def port_range(value: str) -> tuple[int, int]:
    first, _, last = value.partition("-")
    low, high = int(first), int(last or first)
    if not 1 <= low <= high <= 65535:
        raise argparse.ArgumentTypeError(f"not a port or range: {value}")
    return low, high


def cidr(value: str) -> str:
    return str(ipaddress.ip_network(value))


def _target(parser, required: bool) -> None:
    group = parser.add_mutually_exclusive_group(required=required)
    group.add_argument("--instance", help="ID or name of the instance to point it at")
    group.add_argument("--port", help="ID or address of the port to point it at")


# networks and subnets


def list_(app: App, args) -> None:
    app.out.list(
        app.cloud.networks(),
        {
            "ID": lambda n: n.id,
            "NAME": lambda n: n.name,
            "TYPE": lambda n: n.type,
            "PUBLIC": lambda n: n.external,
            "SUBNETS": lambda n: len(n.subnets),
            "CREATED": lambda n: n.created_at,
        },
    )


def create(app: App, args) -> None:
    cloud = app.cloud
    response = cloud.once.cloud.networks.create(
        **cloud.here, name=args.name, create_router=not args.no_router
    )
    network_id = cloud.created(
        response.tasks, "networks", f"Creating network {args.name!r}"
    )
    network = cloud.client.cloud.networks.get(network_id, **cloud.here)
    app.out.done(
        f"Network {network.name!r} ({network.id}) is created. It needs a subnet "
        "before instances can use it.",
        network,
    )


def delete(app: App, args) -> None:
    network = app.cloud.network(args.network)
    response = app.cloud.client.cloud.networks.delete(network.id, **app.cloud.here)
    app.cloud.wait(response.tasks, f"Deleting network {network.name!r}")
    app.out.done(f"Network {network.name!r} is deleted.")


def subnets(app: App, args) -> None:
    names = {n.id: n.name for n in app.cloud.networks(owned_by="any")}
    app.out.list(
        app.cloud.subnets(),
        {
            "ID": lambda s: s.id,
            "NAME": lambda s: s.name,
            "CIDR": lambda s: s.cidr,
            "GATEWAY": lambda s: s.gateway_ip,
            "DHCP": lambda s: s.enable_dhcp,
            "NETWORK": lambda s: names.get(s.network_id, s.network_id),
        },
    )


def create_subnet(app: App, args) -> None:
    cloud = app.cloud
    network = cloud.network(args.network)
    extra = {"dns_nameservers": args.dns} if args.dns else {}
    if args.no_gateway:
        extra["enable_gateway"] = False
    response = cloud.once.cloud.networks.subnets.create(
        **cloud.here,
        name=args.name,
        network_id=network.id,
        cidr=args.cidr,
        enable_dhcp=not args.no_dhcp,
        **extra,
    )
    subnet_id = cloud.created(
        response.tasks, "subnets", f"Creating subnet {args.name!r}"
    )
    subnet = cloud.client.cloud.networks.subnets.get(subnet_id, **cloud.here)
    app.out.done(f"Subnet {subnet.name!r} ({subnet.id}) is created.", subnet)


def delete_subnet(app: App, args) -> None:
    subnet = app.cloud.subnet(args.subnet)
    response = app.cloud.client.cloud.networks.subnets.delete(
        subnet.id, **app.cloud.here
    )
    app.cloud.wait(response.tasks, f"Deleting subnet {subnet.name!r}")
    app.out.done(f"Subnet {subnet.name!r} is deleted.")


# ports


def ports(app: App, args) -> None:
    from ..api import addresses

    names = {n.id: n.name for n in app.cloud.networks(owned_by="any")}

    def user(port) -> str | None:
        owner = port.attached_to or port.managed_by
        if not owner:
            return None
        kind = getattr(owner, "resource_type", None) or getattr(owner, "type", None)
        return f"{kind or 'unknown'} {owner.resource_id or ''}".strip()

    app.out.list(
        [p for p in app.cloud.ports() if not (args.unattached and user(p))],
        {
            "ID": lambda p: p.id,
            "ADDRESSES": addresses,
            "NETWORK": lambda p: names.get(p.network_id, p.network_id),
            "USED BY": user,
        },
    )


def delete_port(app: App, args) -> None:
    port = app.cloud.port(args.port)
    response = app.cloud.client.cloud.ports.delete(
        port.id, project_id=app.cloud.project_id
    )
    app.cloud.wait(response.tasks, f"Deleting port {port.id}")
    app.out.done(f"Port {port.id} is deleted.")


# floating IPs


def floating_ips(app: App, args) -> None:
    app.out.list(
        app.cloud.floating_ips(),
        {
            "ID": lambda i: i.id,
            "ADDRESS": lambda i: i.floating_ip_address,
            "STATUS": lambda i: i.status,
            "PRIVATE": lambda i: i.fixed_ip_address,
            "INSTANCE": lambda i: i.instance and i.instance.name,
        },
    )


def _port_id(app: App, args) -> str:
    if args.port:
        return app.cloud.port(args.port).id
    instance = app.cloud.instance(args.instance)
    public = {n.id for n in app.cloud.networks(owned_by="any") if n.external}
    private = [i for i in instance.interfaces if i.network_id not in public]
    if len(private) != 1:
        raise KernwerkError(
            f"instance {instance.name!r} has {len(private)} private interfaces, "
            "so use --port"
        )
    return private[0].port_id


def create_floating_ip(app: App, args) -> None:
    cloud = app.cloud
    target = {"port_id": _port_id(app, args)} if args.port or args.instance else {}
    response = cloud.once.cloud.floating_ips.create(**cloud.here, **target)
    ip_id = cloud.created(response.tasks, "floatingips", "Creating a floating IP")
    ip = cloud.client.cloud.floating_ips.get(ip_id, **cloud.here)
    app.out.done(f"Floating IP {ip.floating_ip_address} ({ip.id}) is created.", ip)


def assign(app: App, args) -> None:
    ip = app.cloud.floating_ip(args.floating_ip)
    response = app.cloud.client.cloud.floating_ips.update(
        ip.id, **app.cloud.here, port_id=_port_id(app, args)
    )
    app.cloud.wait(response.tasks, f"Assigning {ip.floating_ip_address}")
    app.out.done(f"Floating IP {ip.floating_ip_address} is assigned.")


def unassign(app: App, args) -> None:
    ip = app.cloud.floating_ip(args.floating_ip)
    response = app.cloud.client.cloud.floating_ips.update(
        ip.id, **app.cloud.here, port_id=None
    )
    app.cloud.wait(response.tasks, f"Unassigning {ip.floating_ip_address}")
    app.out.done(
        f"Floating IP {ip.floating_ip_address} is free. It costs money until you "
        "delete it."
    )


def delete_floating_ip(app: App, args) -> None:
    ip = app.cloud.floating_ip(args.floating_ip)
    response = app.cloud.client.cloud.floating_ips.delete(ip.id, **app.cloud.here)
    app.cloud.wait(response.tasks, f"Deleting {ip.floating_ip_address}")
    app.out.done(f"Floating IP {ip.floating_ip_address} is deleted.")


# security groups


def groups(app: App, args) -> None:
    app.out.list(
        app.cloud.security_groups(),
        {
            "ID": lambda g: g.id,
            "NAME": lambda g: g.name,
            "RULES": lambda g: len(g.security_group_rules),
            "DESCRIPTION": lambda g: g.description,
        },
    )


def show_group(app: App, args) -> None:
    group = app.cloud.security_group(args.group)
    if app.out.json:
        return app.out.data(group)

    def port_text(rule) -> str:
        low, high = rule.port_range_min, rule.port_range_max
        if low is None:
            return "all"
        return str(low) if low == high else f"{low}-{high}"

    app.out.show(group, {"ID": group.id, "Name": group.name})
    print()
    app.out.list(
        sorted(
            group.security_group_rules,
            key=lambda r: (r.direction == "egress", r.port_range_min or 0),
        ),
        {
            "RULE": lambda r: r.id,
            "DIRECTION": lambda r: r.direction,
            "PROTOCOL": lambda r: r.protocol or "any",
            "PORTS": port_text,
            "CIDR": lambda r: r.remote_ip_prefix or r.remote_group_id or "everyone",
            "IP": lambda r: r.ethertype,
            "DESCRIPTION": lambda r: r.description,
        },
    )


def create_group(app: App, args) -> None:
    cloud = app.cloud
    extra: dict = {"description": args.description} if args.description else {}
    if not args.default_rules:
        # Without rules, Gcore adds its own, which open SSH and RDP to everyone.
        extra["rules"] = [
            {"direction": "egress", "ethertype": ip} for ip in ("IPv4", "IPv6")
        ]
    response = cloud.once.cloud.security_groups.create(
        **cloud.here, name=args.name, **extra
    )
    group_id = cloud.created(
        response.tasks, "security_groups", f"Creating security group {args.name!r}"
    )
    group = cloud.client.cloud.security_groups.get(group_id, **cloud.here)
    incoming = [r for r in group.security_group_rules if r.direction == "ingress"]
    app.out.done(
        f"Security group {group.name!r} ({group.id}) is created with "
        f"{len(incoming)} rule(s) for incoming traffic.",
        group,
    )


def delete_group(app: App, args) -> None:
    group = app.cloud.security_group(args.group)
    app.cloud.client.cloud.security_groups.delete(group.id, **app.cloud.here)
    app.out.done(f"Security group {group.name!r} is deleted.")


def add_rule(app: App, args) -> None:
    if args.port and args.protocol not in ("tcp", "udp"):
        raise KernwerkError("--port needs --protocol tcp or udp")
    group = app.cloud.security_group(args.group)
    rule: dict = {"direction": args.direction}
    if args.protocol != "any":
        rule["protocol"] = args.protocol
    if args.port:
        rule["port_range_min"], rule["port_range_max"] = args.port
    if args.description:
        rule["description"] = args.description
    for network in args.cidr or ["0.0.0.0/0"]:
        v6 = ":" in network
        if args.protocol == "icmp":
            rule["protocol"] = "ipv6-icmp" if v6 else "icmp"
        response = app.cloud.client.cloud.security_groups.rules.create(
            group.id,
            **app.cloud.here,
            **rule,
            ethertype="IPv6" if v6 else "IPv4",
            remote_ip_prefix=network,
        )
        app.cloud.wait(response.tasks, f"Adding a rule to {group.name!r}")
    app.out.done(f"Security group {group.name!r} is updated.")


def delete_rule(app: App, args) -> None:
    group = app.cloud.security_group(args.group)
    if args.rule not in [r.id for r in group.security_group_rules]:
        raise KernwerkError(f"security group {group.name!r} has no rule {args.rule!r}")
    response = app.cloud.client.cloud.security_groups.rules.delete(
        args.rule, **app.cloud.here, security_group_id=group.id
    )
    app.cloud.wait(response.tasks, f"Removing a rule from {group.name!r}")
    app.out.done(f"Security group {group.name!r} is updated.")
