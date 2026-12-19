# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

"""Errors that end a command with a message instead of a traceback."""

from __future__ import annotations

from typing import Any


class KernwerkError(Exception):
    """Base class for every error kernwerk raises itself."""


class TaskFailed(KernwerkError):
    """Gcore accepted a request, but the task behind it ended in an error."""

    def __init__(self, what: str, task: Any):
        super().__init__(f"{what} failed: {task.error or 'no reason given'}")
        self.task = task


class OutcomeUnknown(KernwerkError):
    """Something may or may not have happened, so nothing may be cleaned up."""


class WaitTimeout(OutcomeUnknown):
    """A task was still running when the time to wait was over."""


class PartlyDone(KernwerkError):
    """A command stopped halfway, and resources that cost money may be left."""
