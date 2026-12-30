"""Suite-wide hooks: the `bash_only` marker, whose bash probe runs only when a marked test does,
a `_shipmate._sleep` that fails any test reaching a retry without patching it, a fresh
rate-limit wait budget and deferred-run cache per test, no read of this machine's own `gh`, a
fixed `_shipmate._wall_clock`, a per-test path for `apply-detect`'s report, a `sleeps` fixture
recording the delays of a patched `_shipmate._sleep`, the `git_env` and `git_repo` fixtures, and
the `stop_mark` and `whole_block` fixtures pinning the stop-commands token."""

import subprocess
import threading

import _shipmate
import pytest
from _detect_fixtures import WALL_CLOCK
from _loader import usable_bash


@pytest.fixture(autouse=True)
def _apply_report_path(monkeypatch, tmp_path):
    """`apply-detect` writes its report to `SHIPMATE_REPORT_PATH`, which its action sets."""
    monkeypatch.setenv("SHIPMATE_REPORT_PATH", str(tmp_path / "apply-report.json"))


@pytest.fixture(autouse=True)
def _no_unpatched_retry_sleep(monkeypatch):
    """A test that patches `_shipmate._sleep` itself overrides this. Child processes (`run_step`,
    shims) do not see it."""

    def sleep(delay):
        pytest.fail(f"_shipmate._sleep({delay}) ran unpatched: patch `_shipmate._sleep`")

    monkeypatch.setattr(_shipmate, "_sleep", sleep)
    # The budget is per process, and every in-process test shares one.
    monkeypatch.setitem(_shipmate.rate_limit_spent, "waits", 0)
    # `apply-gate` binds the dict at import, so it is emptied, not replaced.
    _shipmate.deferred_runs.clear()


@pytest.fixture(autouse=True)
def _fixed_wall_clock(monkeypatch):
    """The live-run listings carry a timestamp. Child processes do not see it."""
    monkeypatch.setattr(_shipmate, "_wall_clock", lambda: WALL_CLOCK)


@pytest.fixture(autouse=True)
def _gh_already_loading(monkeypatch):
    """A fake `subprocess.run` does not stop `_shipmate.run`'s first `gh` call from reading the
    `gh` on PATH, so each test starts after that call; `gh_load` in `test_shipmate.py` starts
    before it. Child processes do not see it."""
    taken = threading.Lock()
    taken.acquire()
    monkeypatch.setattr(_shipmate, "_gh_load", taken)


@pytest.fixture
def sleeps(monkeypatch):
    slept = []
    monkeypatch.setattr("_shipmate._sleep", slept.append)
    return slept


#: The stop-commands token `whole_block` pins, hand-written.
STOP_MARK = "5f0c9a1e2b7d4c3a8e6f1b2d9c0a7e4f"


@pytest.fixture
def stop_mark(monkeypatch):
    """Pins `_shipmate._stop_token` to `STOP_MARK`; returns the list of its draws."""
    drawn = []
    monkeypatch.setattr("_shipmate._stop_token", lambda: drawn.append(STOP_MARK) or STOP_MARK)
    return drawn


@pytest.fixture
def whole_block(stop_mark):
    """Returns `texts` as the stderr block of `whole refusal:` lines `_shipmate._log_whole`
    writes, under `stop_mark`."""
    return lambda *texts: (
        f"::stop-commands::{STOP_MARK}\n"
        + "".join(f"whole refusal: {text}\n" for text in texts)
        + f"::{STOP_MARK}::\n"
    )


@pytest.fixture
def git_env(tmp_path, monkeypatch):
    """This machine's git config out of the way, and an identity CI runners lack."""
    (tmp_path / "gitconfig").write_bytes(b"")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "shipmate tests")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "tests@example.invalid")


@pytest.fixture
def git_repo(tmp_path, monkeypatch, git_env):
    """An empty repository in `tmp_path` as the cwd, on branch `main`, under `git_env`."""
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.chdir(repo)
    subprocess.run(["git", "init", "-q", "-b", "main"], check=True)
    return repo


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "bash_only: executes a shipped shell body; skipped with no working bash"
    )


def pytest_runtest_setup(item):
    if item.get_closest_marker("bash_only") and usable_bash() is None:
        pytest.skip("no working bash on this host")
