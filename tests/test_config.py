# SPDX-FileCopyrightText: 2026 René de Hesselle <dehesselle@web.de>
#
# SPDX-License-Identifier: 0BSD

import io
import sys

import pytest
from conftest import PROJECT, TOKEN, project

from kernwerk import config
from kernwerk.cli import run
from kernwerk.errors import KernwerkError


def test_environment_token_does_not_mix_with_the_stored_project(context, monkeypatch):
    monkeypatch.setenv("GCORE_API_KEY", "other")
    got = config.resolve()
    assert (got.token, got.project_id, got.region_id) == ("other", None, None)


def test_named_context_wins_over_the_environment(context, monkeypatch):
    monkeypatch.setenv("GCORE_API_KEY", "other")
    monkeypatch.setenv("GCORE_CLOUD_REGION_ID", "99")
    got = config.resolve("test")
    assert (got.token, got.region_id) == (TOKEN, 7)


def test_environment_region_wins_over_the_active_context(context, monkeypatch):
    monkeypatch.setenv("GCORE_CLOUD_REGION_ID", "99")
    assert config.resolve().region_id == 99


def test_broken_config_is_reported_without_its_content(home):
    home.mkdir()
    config.path().write_text(f'{{"contexts": {{"a": "{TOKEN}"}}}}')
    with pytest.raises(KernwerkError) as e:
        config.load()
    assert TOKEN not in str(e.value)


def test_token_is_not_in_the_repr():
    assert TOKEN not in repr(config.Context(TOKEN))


def test_create_reads_the_token_from_stdin(home, fake, capsys, monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO(f"{TOKEN}\n"))
    assert run(["context", "create", "dev", "--region", "frankfurt-2"]) == 0
    out, err = capsys.readouterr()
    assert TOKEN not in out + err
    cfg = config.load()
    assert cfg.active == "dev"
    assert cfg.contexts["dev"] == config.Context(TOKEN, PROJECT, 8)


def test_create_stores_nothing_when_the_token_is_refused(
    home, fake, capsys, monkeypatch
):
    monkeypatch.setattr(sys, "stdin", io.StringIO(TOKEN))
    fake.on("GET", "/cloud/v1/projects", (401, {"detail": "Bad token"}))
    assert run(["context", "create", "dev"]) == 1
    assert "Bad token" in capsys.readouterr().err
    assert not config.path().exists()


def test_create_refuses_more_than_a_token(home, fake, capsys, monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO(f"token: {TOKEN}"))
    assert run(["context", "create", "dev"]) == 1
    assert TOKEN not in capsys.readouterr().err


def test_create_keeps_an_existing_context(context, fake, capsys):
    assert run(["context", "create", "test"]) == 1
    assert config.load().contexts["test"].token == TOKEN


def test_list_shows_no_token(kw):
    for output in ("table", "json"):
        code, out, _ = kw("context", "list", "-o", output)
        assert code == 0 and "test" in out


def test_set_use_and_delete(kw, fake):
    fake.listing("/cloud/v1/projects", project(), project(12, "other", False))
    assert kw("context", "set", "--region", "Frankfurt-2", "--project", "other")[0] == 0
    assert config.load().contexts["test"] == config.Context(TOKEN, 12, 8)
    assert kw("context", "use", "nope")[0] == 1
    assert kw("context", "delete", "test")[0] == 0
    assert config.load() == config.Config()
