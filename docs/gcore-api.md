# Gcore's API and prices

This document records how Gcore's cloud API and prices behave as far as kernwerk depends on
them. Observations were made on 2026-12-19 with SDK 0.66.0, in the region Frankfurt-2, with
a token of the role Administrators. Everything else comes from Gcore's documentation and is
marked as documented.

## Creating instances

- The current call, `POST /cloud/v1/projects/{project}/instances`, takes an existing boot
  volume and existing ports. It accepts a password or user data, not both (documented).
- The older call, `POST /cloud/v2/instances/{project}/{region}`, accepts both. For Windows,
  that gives the password to `Admin` and runs the script. It takes an existing volume, but
  refuses an ordinary port ("is not a reserved fixed IP"), so it has to create the
  interfaces itself. Gcore plans to retire this call (documented).
- A Linux instance was active within 20 seconds of the create command.

## Windows

- The images are `windows-server-2019`, `-2022` and `-2025`. They need 40 GiB and are
  marked `ssh_key: deny`.
- SSH with the setup script on Server 2025 worked about 3 minutes after the create
  command. The instance seems to restart once before the script has run: port 22
  first times out, then refuses, then times out again.
- Six more Server 2025 instances with 100 GiB `standard` volumes took 166, 168 and 229
  seconds until the SSH login worked on `g3aw-standard-8-16`, and 184, 199 and 200 on
  `g3aw-standard-16-32`. The create command itself returned after 17 to 22 seconds.
- After a stop and a start, SSH worked again within about 20 seconds.
- Two of about 25 SSH connections in the first minutes broke off with "Software caused
  connection abort" before the server saw them. This could not be reproduced and is
  unexplained.

## Login names

| `os_distro` | Login | Source |
| --- | --- | --- |
| `ubuntu` | `ubuntu` | observed |
| `debian` | `debian` | observed |
| `centos` | `cloud-user` | observed; one page of the documentation says `centos` |
| `opensuse` (the SLES images) | `sles` | observed |
| `windows` | `Admin` | observed |
| `rockylinux` | `rocky` | documented |
| `fedora` | `fedora` | documented |
| `fedora-coreos` | `core` | documented |

## Networking

- A new security group that is created without rules gets ten of Gcore's own. They let
  everyone reach SSH (22), RDP (3389) and ICMP. kernwerk always sends rules, so that a new
  group lets nothing in.
- `networks.list` returns only the project's own networks. The public network appears with
  `owned_by=any`.
- The default security group of a project has the same ten rules.

## Images

An image can be made only from a volume that is not attached. For the boot volume of an
instance, stopped or not, the answer is 400 ("in the status 'in-use'").

## Deleting

- Deleting an instance keeps volumes, ports and floating IPs unless the request names them
  (documented). A dry run lists what would be deleted and what stays, snapshots included.

## Names

Names are not unique. Even two public images share one (`centos9-stream-arm64`).

## Prices

- Billing is per minute until an instance is completely stopped. Volumes, snapshots, images
  and IP addresses are billed until they are deleted. Outgoing traffic is free
  (documented).
- The pricing calls return prices with tax. Their month has 720 hours; the price page
  counts 730 and leaves the tax out.
- The price of an existing instance is the same whether it runs or is stopped, so the
  flavor has to be subtracted for a stopped one.
- Public images have a price in the API as well. It is small and fits the image's size, so
  it is taken for the price of storing a private one, and kernwerk shows it only for those.

### What Windows costs extra

Windows needs flavors of its own, with a `w` after the generation: `g3aw-standard-4-8`.
Their price includes the license. The surcharge is nearly a fixed amount per vCPU and does
not depend on RAM, but it differs a lot between generations and regions. Frankfurt-2, EUR
per hour with 19 % tax:

| Size | Linux | Windows | Extra | Extra per vCPU |
| --- | --- | --- | --- | --- |
| G3A, 2 vCPU / 4 GB | 0.0339 | 0.0552 | 63 % | 0.0107 |
| G3A, 4 vCPU / 8 GB | 0.0677 | 0.1104 | 63 % | 0.0107 |
| G3A, 8 vCPU / 16 GB | 0.1354 | 0.2207 | 63 % | 0.0107 |
| G1, 4 vCPU / 8 GB | 0.0991 | 0.2313 | 133 % | 0.0331 |

So in Frankfurt-2, G3A is the cheaper choice for Windows by half. List prices without tax
elsewhere: G1 in Warsaw adds 0.0064 per vCPU and hour, G2 in Mumbai 0.0077.

Gcore's billing page lists "VM Windows license: Separately", while the price page says it is
included in the flavor. The metered amount fits the price page. Two Windows instances
(4 vCPU / 8 GB) ran about 8 and 3 minutes, next to a few small Linux instances:

| | EUR |
| --- | --- |
| Calculated from the logs, by the minute, with tax, no separate license | 0.0316 |
| Metered by Gcore an hour later | 0.0319 |
| The two Windows flavors alone, if started hours were billed | 0.2208 |

So Windows is billed by the minute like Linux, and no license was charged on top. The cost
report, which lists single resources, was still empty at that time.

## Balance

`GET /billing/v2/clients/me` returns the balance, and in `accounting_balances` what is
metered but not collected (`expense.uncreated`). The Gcore portal uses this call. It is not
documented, so it may change without notice.

The documented `GET /billing/org/v1/accounting/balances` answers 403 "You do not have
permission to perform this action", as do the documented calls for invoices and payment
methods, even for a token with the role Administrators.

## Quotas

`GET /cloud/v2/client_quotas` (`quotas.get_all` in the SDK) returns limits and usage of the
account and of every region. RAM is in MiB, volumes in GiB, images in bytes. A new account
had 6 instances, 64 vCPUs, 64 GiB of RAM, 8 public IPs and one network per region.

## Cost report

The report ends before the day in `time_to` begins, so today's costs need tomorrow's date.
`time_from` and `time_to` must not be the same day.
