# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from kernwerk import ssh
from kernwerk.errors import KernwerkError


@pytest.mark.skipif(not shutil.which("ssh"), reason="needs ssh")
def test_the_installed_ssh_accepts_the_probe_options(tmp_path):
    folder = tmp_path / "with space"
    folder.mkdir()
    argv = ssh.command("host", "user", Path("key").resolve(), ("-G", *ssh.PROBE))
    result = subprocess.run(
        argv, cwd=folder, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr


@pytest.fixture
def answers(monkeypatch):
    """Let ssh fail with these messages in turn; None is a login that works."""

    def set_answers(*messages):
        queue = list(messages)

        def run(argv, **kwargs):
            message = queue.pop(0)
            return SimpleNamespace(returncode=255 if message else 0, stderr=message)

        monkeypatch.setattr("subprocess.run", run)
        monkeypatch.setattr(ssh, "program", lambda name: name)

    return set_answers


def wait(timeout=60):
    reports = []
    ssh.wait_for_login("h", "u", None, timeout, reports.append, lambda s: None)
    return reports


def test_a_new_reason_is_reported_once(answers):
    answers("refused", "refused", "denied", None)
    assert [r.split(": ")[1] for r in wait()] == ["refused", "denied"]


def test_bad_options_end_the_wait_at_once(answers):
    answers("command-line line 0: invalid quotes")
    with pytest.raises(KernwerkError, match="invalid quotes"):
        wait()


def test_giving_up_names_the_reason(answers):
    answers("refused")
    with pytest.raises(KernwerkError, match="refused"):
        wait(timeout=-1)
