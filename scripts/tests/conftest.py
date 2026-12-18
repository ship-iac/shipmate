"""Suite-wide hooks: the `bash_only` marker, whose bash probe runs only when a marked test does,
a `_shipmate._sleep` that fails any test reaching a retry without patching it, a fresh
rate-limit wait budget and deferred-run cache per test, a per-test path for `apply-detect`'s
report, a `sleeps` fixture recording the delays of a patched `_shipmate._sleep`, and the
`stop_mark` and `whole_block` fixtures pinning the stop-commands token."""

import _shipmate
import pytest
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
    writes, under `stop_mark`. At teardown the token was drawn once per block built."""
    built = []

    def block(*texts):
        built.append(texts)
        return (
            f"::stop-commands::{STOP_MARK}\n"
            + "".join(f"whole refusal: {text}\n" for text in texts)
            + f"::{STOP_MARK}::\n"
        )

    yield block
    assert len(stop_mark) == len(built)


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "bash_only: executes a shipped shell body; skipped with no working bash"
    )


def pytest_runtest_setup(item):
    if item.get_closest_marker("bash_only") and usable_bash() is None:
        pytest.skip("no working bash on this host")
