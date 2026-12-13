"""Tests for raise_bash_timeout: the floor depends on the command, and only an
unset timeout is ever filled in. No network, no dependencies beyond pytest."""
import importlib.util
import pathlib

import pytest

_HERE = pathlib.Path(__file__).parent
_spec = importlib.util.spec_from_file_location(
    "raise_bash_timeout", _HERE / "raise_bash_timeout.py")
rbt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rbt)


@pytest.mark.parametrize("cmd", [
    "python3 -m pytest -q tests/",
    "pytest",
    "npm test",
    "npm run test -- --watch=false",
    "npx playwright test",
    "npx vitest run",
    "jest --ci",
])
def test_test_runners_get_the_long_floor(cmd):
    assert rbt._floor_for(cmd) == 600_000


@pytest.mark.parametrize("cmd", [
    "ls -la",
    "git status",
])
def test_other_commands_get_no_floor(cmd):
    assert rbt._floor_for(cmd) is None
