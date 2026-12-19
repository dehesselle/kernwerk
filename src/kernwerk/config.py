# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

"""Contexts (token, project and region) and where they are stored.

Everything is kept in one file in the platform's user config folder. Set
KERNWERK_HOME to use another folder.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

import platformdirs

from .errors import KernwerkError


def home() -> Path:
    """KERNWERK_HOME, else ~/.config/kernwerk (Linux), ~/Library/Application
    Support/kernwerk (macOS) or %LOCALAPPDATA%\\kernwerk (Windows)."""
    return Path(
        os.environ.get("KERNWERK_HOME")
        or platformdirs.user_config_dir("kernwerk", appauthor=False)
    )


def path() -> Path:
    return home() / "config.json"


@dataclass
class Context:
    # repr=False keeps the token out of tracebacks and test output.
    token: str = field(repr=False)
    project_id: int | None = None
    region_id: int | None = None


@dataclass
class Config:
    active: str | None = None
    contexts: dict[str, Context] = field(default_factory=dict)

    def get(self, name: str) -> Context:
        try:
            return self.contexts[name]
        except KeyError:
            raise KernwerkError(
                f"no context named {name!r}; see `kernwerk context list`"
            ) from None


def load() -> Config:
    try:
        data = json.loads(path().read_text(encoding="utf-8"))
        return Config(
            data.get("active"),
            {name: Context(**c) for name, c in data["contexts"].items()},
        )
    except FileNotFoundError:
        return Config()
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        # The message must not quote the file, because it holds tokens.
        raise KernwerkError(f"cannot read {path()}: {type(e).__name__}") from None


def save(config: Config) -> Path:
    write_private(path(), json.dumps(asdict(config), indent=2) + "\n")
    return path()


def write_private(path: Path, text: str) -> None:
    """Write a file readable only by the owner, replacing it atomically."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def _env_id(name: str) -> int | None:
    value = os.environ.get(name)
    if not value:
        return None
    try:
        return int(value)
    except ValueError:
        raise KernwerkError(f"{name} must be a number, not {value!r}") from None


def resolve(context: str | None = None) -> Context:
    """The context a command works with.

    A context named on the command line is used as it is. Otherwise the
    environment wins over the active context. A token from the environment may
    belong to another account, so the active context's project and region are
    not used with it.
    """
    config = load()
    if context:
        return config.get(context)
    project_id = _env_id("GCORE_CLOUD_PROJECT_ID")
    region_id = _env_id("GCORE_CLOUD_REGION_ID")
    if token := os.environ.get("GCORE_API_KEY"):
        return Context(token, project_id, region_id)
    if not config.active:
        raise KernwerkError(
            "no context: run `kernwerk context create NAME` or set GCORE_API_KEY"
        )
    stored = config.get(config.active)
    return Context(
        stored.token, project_id or stored.project_id, region_id or stored.region_id
    )
