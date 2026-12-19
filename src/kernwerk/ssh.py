# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

"""Running the user's own ssh and ssh-keygen."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from .errors import KernwerkError

REPORT_INTERVAL = 30.0


def program(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise KernwerkError(f"{name} is not on the PATH; install OpenSSH")
    return found


def generate_key(path: Path, comment: str) -> str:
    """Make an Ed25519 key pair without a passphrase; returns the public key."""
    public = path.with_name(path.name + ".pub")
    for file in (path, public):
        if file.exists():
            raise KernwerkError(f"{file} exists and is not overwritten")
    path.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [
            *(program("ssh-keygen"), "-q", "-t", "ed25519"),
            *("-N", "", "-C", comment, "-f", str(path)),
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise KernwerkError(f"ssh-keygen failed: {result.stderr.strip()}")
    return public.read_text(encoding="utf-8").strip()


def read_public_key(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError) as e:
        raise KernwerkError(f"cannot read {path}: {e}") from None
    # A private key given by mistake must not be sent anywhere.
    if "PRIVATE KEY" in text or len(text.splitlines()) != 1:
        raise KernwerkError(f"{path} is not a public key (usually a .pub file)")
    return text


def command(
    host: str, user: str, identity: Path | None = None, options: Sequence[str] = ()
) -> list[str]:
    key = ["-i", str(identity), "-o", "IdentitiesOnly=yes"] if identity else []
    return [program("ssh"), *options, *key, f"{user}@{host}"]


# For login checks. The host key is neither checked nor kept: Gcore reuses
# addresses, so an old entry in known_hosts would make every attempt fail. The
# file name is relative to the folder ssh runs in, because quotes around a path
# with spaces do not reach every ssh on Windows intact.
PROBE = (
    *("-o", "BatchMode=yes"),
    *("-o", "ConnectTimeout=5"),
    *("-o", "StrictHostKeyChecking=no"),
    *("-o", "UserKnownHostsFile=known_hosts"),
    *("-o", "LogLevel=ERROR"),
)


def wait_for_login(
    host: str,
    user: str,
    identity: Path | None,
    timeout: float,
    report: Callable[[str], None],
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Wait until a login with the key works, reporting why it does not yet."""
    start = last_report = time.monotonic()
    last_reason = None
    argv = command(host, user, identity and identity.resolve(), PROBE)
    with tempfile.TemporaryDirectory() as folder:
        while True:
            reason = _try_login(argv, folder)
            if reason is None:
                return
            now = time.monotonic()
            if reason.startswith("command-line"):
                raise KernwerkError(f"ssh does not accept its options: {reason}")
            if now - start > timeout:
                raise KernwerkError(
                    f"no SSH login as {user}@{host} after {timeout:.0f} s: {reason}"
                )
            if reason != last_reason or now - last_report >= REPORT_INTERVAL:
                report(f"  {now - start:.0f} s: {reason}")
                last_report, last_reason = now, reason
            sleep(5)


def _try_login(argv: list[str], folder: str) -> str | None:
    """None if the login works, else ssh's last message."""
    try:
        result = subprocess.run(
            [*argv, "exit 0"],
            cwd=folder,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=20,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return "ssh got no answer"
    if result.returncode == 0:
        return None
    return (result.stderr.strip().splitlines() or ["no reason given"])[-1]
