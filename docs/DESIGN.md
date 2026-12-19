# Design

This document describes how kernwerk is built and the rules the code keeps.

## Architecture

kernwerk is only a CLI. Programs that want to talk to Gcore use its
[Python SDK](https://github.com/G-Core/gcore-python) directly.

- `cli/__init__.py` builds the argparse parser and turns errors into messages. Each module
  in `cli/` declares its resources and verbs in `register()` and holds their handlers.
  `cli/app.py` has the global options, `cli/output.py` the tables and JSON.
- `config` stores contexts and decides which token, project and region apply.
- `api.Cloud` is one account, project and region: the SDK client, the lookup of resources
  by ID or name, and waiting for tasks.
- `provision` creates and deletes instances with what belongs to them.
- `windows` builds the user data for Windows from `windows-setup.ps1`.
- `billing` has the balance and cost reports, `ssh` runs the local ssh and ssh-keygen.

The SDK takes a moment to load, so only handlers import `api` and what depends on it.
`kernwerk --help` does not load it.

## Core principles

1. **A billable create is sent once.** The SDK repeats requests whose answer got lost.
   For a create, that can make a second resource nobody knows about. Such requests go
   through `Cloud.once`, which has no retries.
2. **Nothing is deleted while an outcome is unknown.** After a timeout, a lost connection,
   a server error or Ctrl+C, the instance may be running. `provision.create` then only
   lists what to check. It cleans up only after a definite failure, and names whatever it
   could not delete.
3. **What costs money is said.** The price comes before the create, and commands that
   leave billed resources behind name them.
4. **Deleting an instance deletes its boot volume and ports.** Gcore keeps both by
   default. Data volumes and floating IPs stay unless `--all` is given, because they can
   outlive an instance on purpose. Snapshots go only with `--delete-snapshots`; a dry run
   at Gcore tells beforehand whether any would.
5. **The token is never shown.** It is read from a prompt or stdin, never from an option,
   which other users could see in the process list. It is left out of `context list`,
   of JSON output and of error messages.
6. **A token from the environment is not combined with a stored project or region.** It
   may belong to another account.
7. **A new security group lets nothing in.** Gcore would open SSH and RDP to everyone, and a
   rule added for one address would then change nothing.
8. **Results go to stdout, everything else to stderr**, so that output can be piped.
9. **Names are matched exactly, and an ambiguous name is an error.** Gcore allows the same
   name twice. Acting on the wrong one of two instances is worse than asking for an ID.

## Decisions

- **Waiting for tasks.** Gcore answers most changes with task IDs. `Cloud.wait` waits for
  all of them. The SDK's `*_and_poll` helpers wait only for the first one and report a
  failure as a bare `ValueError`, which does not allow principle 2.
- **Volume and port first.** Gcore's current create call takes an existing boot volume and
  existing ports. kernwerk starts both at the same time.
- **Windows and the older create call.** Windows needs a password, and kernwerk's SSH
  setup needs user data. The current call takes only one of them, so this one case uses
  `POST /cloud/v2/instances`, which the SDK does not cover and which makes its own ports. Everything else uses the
  current call, because Gcore plans to retire the old one.
- **The SDK is pinned to one minor release.** Gcore is moving its API to new routes, and
  the SDK renames methods along with them.
- **Keys are generated locally.** Gcore can generate key pairs too, but then the private
  key travels over the network.
- **Waiting says what it waits for.** Every 30 seconds, and whenever the reason changes. A
  silent wait cannot be told from a hang.
- **Login probes ignore the host key.** Gcore reuses addresses, so an old entry in
  `known_hosts` would make `--wait-ssh` wait forever. The probe runs only `exit 0` and
  stores nothing. `instance ssh` uses the user's normal ssh settings.
- **Rebuilding Windows is refused**, because the rebuild call takes no password.
