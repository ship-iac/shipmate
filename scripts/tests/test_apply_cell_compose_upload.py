"""Compose cell summary and Upload apply summary must not be able to fail an otherwise-successful
apply.

Both are `if: always()` steps after `Apply the stored plan`. A failed step fails the `apply` job,
even one gated by `if: always()`, and the cell's `save` job completes the apply check only when
`apply` succeeded. A purely cosmetic failure here -- a transient artifact-service hiccup, a
disk-full write -- would return the check of an applied cell to `queued` as `Failed`, while the
state has already advanced past the reviewed `.otplan`, which only a re-plan recovers.
`continue-on-error: true` on both steps covers that; a failed apply step still fails the job.

`cell.json` and `apply.txt` are written under `$RUNNER_TEMP`, never into the repo tree, which is
the consumer's checkout and which the sibling fail-safe steps also avoid. The files a run must
materialize in the tree -- `stack.otplan`, `fingerprint.txt`, `.terraform/` -- are covered by
CONTRACT.md's gitignore requirement instead.
"""

from _loader import SCRIPTS, step_by


def test_compose_cell_summary_has_continue_on_error():
    assert step_by("apply-cell", name="Compose cell summary").get("continue-on-error") is True


def test_upload_apply_summary_has_continue_on_error():
    assert step_by("apply-cell", name="Upload apply summary").get("continue-on-error") is True


def test_upload_apply_summary_has_overwrite():
    with_ = step_by("apply-cell", name="Upload apply summary").get("with") or {}
    assert with_.get("overwrite") is True


def test_upload_apply_summary_paths_are_under_runner_temp_not_repo_tree():
    with_ = step_by("apply-cell", name="Upload apply summary").get("with") or {}
    lines = [ln for ln in (with_.get("path") or "").splitlines() if ln.strip()]
    assert lines == ["${{ runner.temp }}/cell.json", "${{ runner.temp }}/apply.txt"]


def test_compose_cell_summary_writes_cell_json_under_runner_temp_not_repo_tree():
    src = (SCRIPTS / "apply-cell-summary").read_text(encoding="utf-8")
    assert 'os.path.join(os.environ["RUNNER_TEMP"], "cell.json")' in src
    # The old repo-tree writes must be gone, not merely joined by a new one.
    assert 'open("cell.json"' not in src
    assert 'open("apply.txt"' not in src
    assert 'shutil.copyfile(apply_log, "apply.txt")' not in src


def test_both_new_steps_still_run_always():
    # continue-on-error must not be paired with dropping if: always(): a blocked or failed cell
    # still needs its cell.json composed and uploaded.
    for name in ("Compose cell summary", "Upload apply summary"):
        step = step_by("apply-cell", name=name)
        raw = str(step.get("if", "")).strip()
        assert raw in ("always()", "${{ always() }}"), f"{name} if: changed to {raw!r}"
