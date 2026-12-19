# Development

This document covers setting up, testing, releasing and checking kernwerk against the live
service.

## Setup

```sh
uv sync                     # creates .venv, installs kernwerk editable plus pytest
uv run kernwerk --help
```

The version comes from git tags through hatch-vcs and is written to the generated
`src/kernwerk/version.py`. Tag releases as `vX.Y.Z`. After a new commit or tag, run
`uv sync --reinstall-package kernwerk` to refresh that file.

The project is REUSE compliant. A new file starts with the same SPDX header as the others.
A file that can't carry a comment goes in `REUSE.toml` instead.

## Tests

```sh
uv run pytest
uvx --from 'ruff~=0.16.0' ruff format --check .
uvx --from 'ruff~=0.16.0' ruff check .
uvx reuse lint
```

None of the tests touch the real service. `tests/conftest.py` has `FakeApi`, a route table
behind the SDK's HTTP client, so the SDK's own code runs too. `KERNWERK_HOME` points at a
temporary folder. The `kw` fixture runs a command and fails if the token shows up in its
output.

- `test_config.py`: contexts, and which token, project and region apply.
- `test_api.py`: lookup, waiting for tasks, error messages, balance and costs.
- `test_resources.py`, `test_networks.py`: the resources around instances.
- `test_instances.py`: creating and deleting instances, above all what happens when a step
  fails or its outcome is unknown.

## CI and releases

`.github/workflows/build.yml` runs on every push and pull request: format, lint and REUSE
checks, the tests on Linux, Windows and macOS, and a build whose wheel is installed and
started.

To release, push a `vX.Y.Z` tag. CI creates a draft GitHub release and publishes to PyPI
through trusted publishing (the `pypi` environment), which has to be set up there first.

## Against the live service

This costs a few cents. Check with `--dry-run` first.

```sh
kernwerk instance create kw-test --image <IMAGE> --flavor <FLAVOR> --ssh-key <KEY> \
  --user-data <FILE> --wait-ssh
kernwerk instance ssh kw-test -- uname -a
kernwerk instance stop kw-test && kernwerk instance price kw-test
kernwerk instance start kw-test
kernwerk instance delete kw-test
```

Afterwards, make sure that nothing billable is left:

```sh
kernwerk instance list
kernwerk volume list; kernwerk snapshot list
kernwerk port list --unattached; kernwerk floating-ip list
```

Record what the service actually did in [gcore-api.md](gcore-api.md).
