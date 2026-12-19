# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

"""Tables for people, JSON for programs."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime
from typing import Any


def text(value: Any) -> str:
    if value is None or value == "":
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, datetime):
        return value.astimezone().strftime("%Y-%m-%d %H:%M")
    if isinstance(value, Mapping):
        return ", ".join(f"{k}={v}" for k, v in value.items()) or "-"
    if isinstance(value, list | tuple | set):
        return ", ".join(text(v) for v in value) or "-"
    return str(value)


def plain(item: Any) -> Any:
    """SDK models as the JSON the API sent."""
    if hasattr(item, "to_dict"):
        return item.to_dict(mode="json")
    if isinstance(item, Mapping):
        return {k: plain(v) for k, v in item.items()}
    if isinstance(item, list | tuple):
        return [plain(v) for v in item]
    return item


class Output:
    def __init__(self, format: str = "table"):
        self.json = format == "json"

    def data(self, value: Any) -> None:
        print(json.dumps(plain(value), indent=2, default=str))

    def list(
        self, items: Iterable[Any], columns: Mapping[str, Callable[[Any], Any]]
    ) -> None:
        items = list(items)
        if self.json:
            return self.data(items)
        rows = [list(columns)]
        rows += [[text(value(item)) for value in columns.values()] for item in items]
        widths = [max(len(row[i]) for row in rows) for i in range(len(columns))]
        for row in rows:
            print("  ".join(c.ljust(w) for c, w in zip(row, widths)).rstrip())

    def show(self, item: Any, fields: Mapping[str, Any]) -> None:
        """One resource: the fields as lines, or the whole item as JSON."""
        if self.json:
            return self.data(item)
        width = max(len(name) for name in fields) + 1
        for name, value in fields.items():
            print(f"{name + ':':<{width}}  {text(value)}")

    def done(self, message: str, item: Any = None) -> None:
        """The result of a command that changed something."""
        if self.json:
            self.data({} if item is None else item)
        else:
            print(message)
