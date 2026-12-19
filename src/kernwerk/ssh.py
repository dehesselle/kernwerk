# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

"""Running the user's own ssh and ssh-keygen."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from .errors import KernwerkError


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
