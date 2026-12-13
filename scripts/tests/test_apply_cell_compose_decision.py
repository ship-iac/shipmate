"""Executable coverage for the Compose cell summary step's result and reason decision in
actions/apply-cell/action.yml.

The step runs `scripts/apply-cell-summary`. The sibling YAML-shape guards (ids exist,
continue-on-error is set, files land under $RUNNER_TEMP) leave the branching logic itself
unexercised, so this file loads that script -- never a hand-copy, which could silently drift from
what ships -- and calls its `main()` under a controlled environment for every outcome combination
the decision branches on. One guard here pins that the step still invokes it, because a test over
a script nothing runs asserts nothing.

Why the step matches `== "failure"` rather than `!= "success"`: a composite step failure halts
every later step whose `if` defaults to `success()`, so a fail-safe that never ran reads
'skipped', not 'failure'. An unrelated earlier failure -- any step in that range carrying no id,
so no FAILSAFES row can name it -- must read as the generic "an earlier step failed" reason,
never as a specific fail-safe's message that in fact never ran.
"""

import json

import pytest
from _loader import load_script, run_lines, step_by


def test_the_compose_step_runs_the_script_this_file_exercises():
    # A whole run line, not a substring: a commented-out invocation writes no cell.json, and
    # apply-comment then renders an applied cell as never attempted.
    assert 'python3 "$GITHUB_ACTION_PATH/../../scripts/apply-cell-summary"' in run_lines(
        step_by("apply-cell", name="Compose cell summary")
    )


def _run_compose(
    monkeypatch,
    tmp_path,
    *,
    pre_apply="skipped",
    pre_apply_refusal="",
    download="skipped",
    download_refusal="",
    deploy="false",
    auto="false",
    planned_head="skipped",
    decrypt="skipped",
    fingerprint="skipped",
    digest_input="skipped",
    init="skipped",
    locate="skipped",
    restore="skipped",
    hosted="skipped",
    plan_digest="skipped",
    apply="skipped",
    stack="stacks/app",
    env="dev-eu",
):
    """Run the real script with os.environ patched to a given outcome combination and
    RUNNER_TEMP pointed at a tmp dir, then return the resulting cell.json as a dict."""
    monkeypatch.setenv("STACK", stack)
    monkeypatch.setenv("ENV", env)
    monkeypatch.setenv("PRE_APPLY_OUTCOME", pre_apply)
    monkeypatch.setenv("PRE_APPLY_REFUSAL", pre_apply_refusal)
    monkeypatch.setenv("DOWNLOAD_OUTCOME", download)
    monkeypatch.setenv("DOWNLOAD_REFUSAL", download_refusal)
    monkeypatch.setenv("DEPLOY", deploy)
    monkeypatch.setenv("AUTO", auto)
    monkeypatch.setenv("PLANNED_HEAD_OUTCOME", planned_head)
    monkeypatch.setenv("DECRYPT_OUTCOME", decrypt)
    monkeypatch.setenv("FINGERPRINT_OUTCOME", fingerprint)
    monkeypatch.setenv("DIGEST_INPUT_OUTCOME", digest_input)
    monkeypatch.setenv("INIT_OUTCOME", init)
    monkeypatch.setenv("LOCATE_OUTCOME", locate)
    monkeypatch.setenv("RESTORE_OUTCOME", restore)
    monkeypatch.setenv("PLAN_DIGEST_OUTCOME", plan_digest)
    monkeypatch.setenv("APPLY_OUTCOME", apply)
    monkeypatch.setenv("HOSTED_OUTCOME", hosted)
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))

    load_script("apply-cell-summary").main()

    cell_path = tmp_path / "cell.json"
    assert cell_path.exists(), "the script did not write cell.json under RUNNER_TEMP"
    return json.loads(cell_path.read_text(encoding="utf-8"))


#: Hand-written, never read from FAILSAFES.
_DECRYPT_REASON = (
    "plan artifact could not be decrypted (no encryption key; failed authentication: a rotated "
    "encryption key, different values on <env>-plan and <env>-apply, or a corrupt, truncated or "
    "altered artifact; or an openssl or disk failure on "
    "the runner, which a re-run of the job clears when transient); docs/troubleshooting.md gives "
    "each remedy"
)

#: Every outcome an all-green cell reads: each fail-safe and the apply succeeded. Hand-written, as
#: is the table below, never derived from FAILSAFES: a derived row passes whatever that list says.
_ALL_SUCCESS = {
    "pre_apply": "success",
    "download": "success",
    "planned_head": "success",
    "decrypt": "success",
    "fingerprint": "success",
    "restore": "success",
    "hosted": "success",
    "digest_input": "success",
    "init": "success",
    "locate": "success",
    "plan_digest": "success",
    "apply": "success",
}


@pytest.mark.parametrize(
    ("failed", "reason"),
    [
        pytest.param(
            "pre_apply",
            "could not confirm the pull request still allows this apply (see the job log)",
            id="pre_apply",
        ),
        pytest.param(
            "download",
            "the reviewed plan could not be downloaded; see the job log. The reviewed plan is "
            "kept: comment the same `shipmate apply` command",
            id="download",
        ),
        pytest.param(
            "planned_head",
            "reviewed plan records no commit or was produced from a different one; re-plan "
            "(comment shipmate plan or push), or after the merge open a new pull request touching "
            "the stack",
            id="planned_head",
        ),
        pytest.param(
            "decrypt",
            _DECRYPT_REASON,
            id="decrypt",
        ),
        pytest.param(
            "fingerprint",
            "environment does not match the reviewed plan's fingerprint; re-plan (comment "
            "shipmate plan or push), or after the merge open a new pull request touching the stack",
            id="fingerprint",
        ),
        pytest.param(
            "digest_input",
            "no plan-text digest reached this action. Re-pin every engine reference to one "
            "commit. Then re-plan (comment shipmate plan or push), or after the merge open a new "
            "pull request touching the stack.",
            id="digest_input",
        ),
        # A failed init once reported result="failed" with no reason, the bucket for a real apply
        # error that may have mutated infrastructure. Its own row keeps that gap from hiding.
        pytest.param("init", "tofu init failed; see the job log", id="init"),
        pytest.param(
            "locate",
            "shipmate cannot tell where this stack's local state lives; see the job log",
            id="locate_state",
        ),
        pytest.param("restore", "state restore failed", id="restore_state"),
        pytest.param(
            "hosted",
            "local-backend state needs a GitHub-hosted runner, which the save job runs on",
            id="hosted",
        ),
        pytest.param(
            "plan_digest",
            "the stored plan cannot be rendered, or does not render to the plan text that was "
            "reviewed; re-plan (comment shipmate plan or push), or after the merge open a new pull "
            "request touching the stack",
            id="plan_digest",
        ),
    ],
)
def test_a_failed_failsafe_blocks_with_its_own_reason(monkeypatch, tmp_path, failed, reason):
    """Mutation: drop a row from FAILSAFES, `LOCATE_OUTCOME` for instance, and that row reds."""
    cell = _run_compose(monkeypatch, tmp_path, **{failed: "failure"})
    assert (cell["result"], cell["reason"]) == ("blocked", reason)


def test_apply_success_is_applied_with_empty_reason(monkeypatch, tmp_path):
    cell = _run_compose(monkeypatch, tmp_path, **_ALL_SUCCESS)
    assert cell["result"] == "applied"
    assert cell["reason"] == ""


def test_remote_backend_skipped_restore_is_applied_with_empty_reason(monkeypatch, tmp_path):
    # The remote-backend happy path: with an empty located path both actions/state steps skip, so
    # restore reads 'skipped' while everything else succeeded. 'skipped' matches no fail-safe,
    # which match 'failure' exactly, and that is what makes a remote-backend cell unblockable on
    # artifact state.
    cell = _run_compose(monkeypatch, tmp_path, **{**_ALL_SUCCESS, "restore": "skipped"})
    assert cell["result"] == "applied"
    assert cell["reason"] == ""


def test_apply_failure_is_failed_with_empty_reason(monkeypatch, tmp_path):
    cell = _run_compose(monkeypatch, tmp_path, **{**_ALL_SUCCESS, "apply": "failure"})
    assert cell["result"] == "failed"
    assert cell["reason"] == ""


def test_apply_cancelled_is_failed_with_empty_reason(monkeypatch, tmp_path):
    cell = _run_compose(monkeypatch, tmp_path, **{**_ALL_SUCCESS, "apply": "cancelled"})
    assert cell["result"] == "failed"
    assert cell["reason"] == ""


def test_unrelated_step_failed_after_fingerprint_reads_as_generic_blocked(monkeypatch, tmp_path):
    """An un-id'd step failing after fingerprint: every fail-safe up to it reads 'success' and
    every later one and the apply never ran, reading 'skipped'. The decision must not
    misattribute that to a later fail-safe. Mutation: match a fail-safe on `!= "success"`
    instead of `== "failure"` in `apply-cell-summary`."""
    cell = _run_compose(
        monkeypatch,
        tmp_path,
        pre_apply="success",
        download="success",
        planned_head="success",
        decrypt="success",
        fingerprint="success",
        restore="skipped",
        apply="skipped",
    )
    assert cell["result"] == "blocked"
    assert cell["reason"] == "an earlier step failed before the apply ran; see the job log"


def test_everything_skipped_still_reads_as_generic_blocked_not_a_named_failsafe(
    monkeypatch, tmp_path
):
    # An even earlier failure, a token mint for instance, skips every step this decision
    # inspects. Still 'blocked', but the reason must stay generic: none of the fail-safes ran,
    # let alone failed.
    cell = _run_compose(monkeypatch, tmp_path)  # every outcome defaults to 'skipped'
    assert cell["result"] == "blocked"
    assert cell["reason"] == "an earlier step failed before the apply ran; see the job log"


def test_two_failsafes_failing_together_the_earlier_in_pipeline_order_wins(monkeypatch, tmp_path):
    # decrypt precedes restore-state in FAILSAFES, so both failing must surface decrypt's
    # reason, never restore-state's: precedence is pipeline order, not severity or alphabetical.
    cell = _run_compose(monkeypatch, tmp_path, decrypt="failure", restore="failure")
    assert cell["result"] == "blocked"
    assert cell["reason"] == _DECRYPT_REASON


@pytest.mark.parametrize(
    "kwargs",
    [
        {"download": "failure"},
        _ALL_SUCCESS,
        {**_ALL_SUCCESS, "apply": "failure"},
        {},
    ],
)
def test_cell_json_carries_exactly_the_contract_keys(monkeypatch, tmp_path, kwargs):
    """The renderer's contract: `scripts/apply-comment`'s CELL_KEYS is this same key set, four
    strings. Mutations: write `"path": os.environ["STACK"]` beside `stack` in
    apply-cell-summary; keep a `state_lost` key."""
    cell = _run_compose(monkeypatch, tmp_path, **kwargs)
    assert set(cell.keys()) == {"stack", "environment", "result", "reason"}
    for key in ("stack", "environment", "result", "reason"):
        assert isinstance(cell[key], str), f"{key} is not str: {cell[key]!r}"
    assert cell["result"] in ("applied", "failed", "blocked")


def test_the_decrypt_reason_renders_without_escaped_entities_in_a_code_span(monkeypatch, tmp_path):
    """The apply comment escapes `<`/`>` in a reason; outside a code span the entity renders as
    the character, inside one it shows as `&lt;`.

    Mutation: backtick `<env>-plan` in the DECRYPT reason.
    """
    cell = _run_compose(monkeypatch, tmp_path, **{**_ALL_SUCCESS, "decrypt": "failure"})
    row = {"status": "blocked", "reason": cell["reason"]}
    assert load_script("apply-comment")._state(row) == (
        "blocked: plan artifact could not be decrypted (no encryption key; failed authentication: "
        "a rotated encryption key, different values on &lt;env&gt;-plan and &lt;env&gt;-apply, or "
        "a corrupt, truncated or altered artifact; or "
        "an openssl or disk failure on the runner, which a re-run of the job clears when "
        "transient); docs/troubleshooting.md gives each remedy"
    )


def test_a_failed_pre_apply_check_names_its_own_refusal(monkeypatch, tmp_path):
    """Mutation: keep the FAILSAFES text when a refusal arrived (drop the refusal branch).
    Mutation: drop the `removeprefix` (the reason repeats the cell)."""
    cell = _run_compose(
        monkeypatch,
        tmp_path,
        pre_apply="failure",
        pre_apply_refusal=(
            "apply aborted for `dev-eu` / `stacks/app`: the base branch moved from b to c since "
            "this apply was detected; this cell and every later wave and environment level of "
            "this run are not applied. Update the branch from the base and push, then apply again"
        ),
    )
    assert (cell["result"], cell["reason"]) == (
        "blocked",
        (
            "the base branch moved from b to c since this apply was detected; this cell and "
            "every later wave and environment level of this run are not applied. Update the "
            "branch from the base and push, then apply again"
        ),
    )


def test_a_pre_apply_refusal_does_not_name_another_failsafe(monkeypatch, tmp_path):
    """A refusal output with a passing pre-apply check never reaches a later fail-safe's reason.
    Mutation: drop `env_key == "PRE_APPLY_OUTCOME"` from the refusal branch."""
    cell = _run_compose(
        monkeypatch,
        tmp_path,
        pre_apply="success",
        pre_apply_refusal="apply aborted for `dev-eu` / `stacks/app`: stale",
        download="failure",
    )
    assert cell["reason"] == (
        "the reviewed plan could not be downloaded; see the job log. The reviewed plan is kept: "
        "comment the same `shipmate apply` command"
    )


def test_a_failed_download_names_its_own_refusal(monkeypatch, tmp_path):
    """The refusal arrives without the cell prefix, so it is the reason unchanged.
    Mutation: ignore `DOWNLOAD_REFUSAL` (keep the fallback)."""
    refusal = (
        "the reviewed plan artifact 'plan.dev-eu.stacks-app' of plan run 123 could not be "
        "downloaded after 4 attempt(s): error downloading plan.dev-eu.stacks-app: HTTP 503. The "
        "reviewed plan is kept: re-run the deploy."
    )
    cell = _run_compose(
        monkeypatch, tmp_path, pre_apply="success", download="failure", download_refusal=refusal
    )
    assert (cell["result"], cell["reason"]) == ("blocked", refusal)


@pytest.mark.parametrize(
    ("deploy", "auto", "reason"),
    [
        (
            "false",
            "false",
            (
                "the reviewed plan could not be downloaded; see the job log. The reviewed plan is "
                "kept: comment the same `shipmate apply` command"
            ),
        ),
        (
            "false",
            "true",
            (
                "the reviewed plan could not be downloaded; see the job log. The reviewed plan is "
                "kept: comment `shipmate apply`"
            ),
        ),
        (
            "true",
            "false",
            (
                "the reviewed plan could not be downloaded; see the job log. The reviewed plan is "
                "kept: re-run the deploy"
            ),
        ),
    ],
    ids=["comment", "auto", "deploy"],
)
def test_a_download_failing_without_a_refusal_keeps_the_plan(
    monkeypatch, tmp_path, deploy, auto, reason
):
    """A killed or crashed download writes no refusal; the plan may still exist, so the reason
    must not say missing or re-plan. Mutations: restore the missing-or-expired text; ignore
    `DEPLOY`."""
    cell = _run_compose(
        monkeypatch, tmp_path, pre_apply="success", download="failure", deploy=deploy, auto=auto
    )
    assert (cell["result"], cell["reason"]) == ("blocked", reason)


def test_a_download_refusal_does_not_replace_an_earlier_failsafes_reason(monkeypatch, tmp_path):
    """Mutation: read `DOWNLOAD_REFUSAL` whichever entry won."""
    cell = _run_compose(
        monkeypatch, tmp_path, pre_apply="failure", download_refusal="the plan is gone"
    )
    assert (cell["result"], cell["reason"]) == (
        "blocked",
        "could not confirm the pull request still allows this apply (see the job log)",
    )
