# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

"""First-boot setup of Windows instances.

Gcore puts SSH keys only on Linux instances. For Windows, kernwerk sends a
script as user data that turns on OpenSSH Server and installs the key.
"""

from __future__ import annotations

import secrets
import string
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from importlib import resources

from .errors import KernwerkError

ADMIN = "Admin"  # the login of Gcore's Windows images

# Gcore's portal asks for 8 to 16 characters with one of each kind. These
# special characters need no quoting in common shells.
_KINDS = (string.ascii_lowercase, string.ascii_uppercase, string.digits, "-_.+=@")


def generate_password() -> str:
    while True:
        password = "".join(secrets.choice("".join(_KINDS)) for _ in range(16))
        if not problem(password) and password[0].isalnum():
            return password


def problem(password: str) -> str | None:
    """What Gcore would not like about a password, if anything."""
    if not 8 <= len(password) <= 16:
        return "it must have 8 to 16 characters"
    if "admin" in password.lower():
        return "it must not contain 'admin'"
    others = any(not c.isalnum() for c in password)
    if not (others and all(any(c in k for c in password) for k in _KINDS[:3])):
        return (
            "it needs a lowercase letter, an uppercase letter, a digit and a "
            "special character"
        )
    return None


def setup_script(public_key: str) -> str:
    # The key ends up in a single-quoted PowerShell string.
    if "'" in public_key or "\n" in public_key:
        raise KernwerkError("the SSH key has a quote or line break in its comment")
    template = resources.files(__package__).joinpath("windows-setup.ps1")
    return template.read_text(encoding="utf-8").replace("__PUBLIC_KEY__", public_key)


def user_data(
    public_key: str | None, own: str | None = None, own_name: str = "user-data"
) -> str | None:
    """The setup script, the user's own user data, or both in one document."""
    if not public_key:
        return own
    script = setup_script(public_key)
    if own is None:
        return script
    parts = MIMEMultipart()
    # cloudbase-init picks the interpreter by the file extension.
    for content, name in ((script, "kernwerk-setup.ps1"), (own, own_name)):
        kind = (
            "cloud-config" if content.startswith("#cloud-config") else "x-shellscript"
        )
        part = MIMEText(content, kind, "utf-8" if not content.isascii() else "us-ascii")
        part.add_header("Content-Disposition", "attachment", filename=name)
        parts.attach(part)
    return parts.as_string()
