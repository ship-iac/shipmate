"""`actions/outcome-reply` answers a command whose run ended without its result, and the apply and
plan `outcome` jobs call it only then.

The reply step picks its text from inputs only: in a job that starts after a run cancel, a
step-level `cancelled()` is false, so the apply job passes the cancel in as `run-cancelled`. The
apply `outcome` reads `apply-run.yml`'s outputs, which all read empty when the run was cancelled
while it waited in the queue, so a call cancelled or skipped before `review` reported counts as
a cancel; a call that failed before it reported gets the ended text.
"""

import os
import re

import pytest
from _loader import (
    ACTIONS,
    API_VERSION_ARGS,
    ENGINE_ENVIRONMENT,
    action_steps,
    action_yaml,
    bash_only,
    evaluate,
    read_calls,
    run_step,
    step_by,
    strings,
    workflow_jobs,
    write_python3_shim,
)

ACTION = "outcome-reply"
REPLY = "Reply that the run posted no result"

URL = "https://example.invalid/acme/demo/actions/runs/999"
HINT = "Comment `shipmate help` for the available commands."
TOKEN = "minted-token"  # noqa: S105 - a stub token, never sent

#: (inputs, whole body) for each precedence case: refused, run cancelled, summary
#: cancelled, ended. The apply case with empty outputs is what `outcome` passes after a call
#: that ended before `review` reported: cancelled while queued, or skipped by a run cancel.
SELECTIONS = {
    "refused": (
        {
            "verb": "apply",
            "environment": "dev-eu",
            "review-result": "failure",
            "summary-result": "skipped",
            "run-cancelled": "false",
        },
        (
            "### shipmate apply dev-eu\n\n"
            f"🔴 refused: its review check stopped the apply run before any cell applied; "
            "the reason is in that run's log.\n\n"
            f"[apply run]({URL}). {HINT}"
        ),
    ),
    "refused over a cancelled run": (
        {
            "verb": "apply",
            "environment": "dev-eu",
            "review-result": "failure",
            "summary-result": "cancelled",
            "run-cancelled": "true",
        },
        (
            "### shipmate apply dev-eu\n\n"
            f"🔴 refused: its review check stopped the apply run before any cell applied; "
            "the reason is in that run's log.\n\n"
            f"[apply run]({URL}). {HINT}"
        ),
    ),
    "run cancelled over a cancelled summary": (
        {
            "verb": "apply",
            "environment": "dev-eu",
            "review-result": "success",
            "summary-result": "cancelled",
            "run-cancelled": "true",
        },
        (
            "### shipmate apply dev-eu\n\n"
            f"🔴 failed: the apply run was cancelled before it posted a result.\n\n"
            f"[apply run]({URL}). {HINT}"
        ),
    ),
    "apply summary cancelled": (
        {
            "verb": "apply",
            "environment": "dev-eu",
            "review-result": "success",
            "summary-result": "cancelled",
            "run-cancelled": "false",
        },
        (
            "### shipmate apply dev-eu\n\n"
            f"🔴 failed: the apply run posted no result: its summary was cancelled "
            "before it posted a result. Its cells' results are on their apply checks.\n\n"
            f"[apply run]({URL}). {HINT}"
        ),
    ),
    "apply call ended before review": (
        {
            "verb": "apply",
            "environment": "dev-eu",
            "review-result": "",
            "summary-result": "",
            "run-cancelled": "true",
        },
        (
            "### shipmate apply dev-eu\n\n"
            f"🔴 failed: the apply run was cancelled before it posted a result.\n\n"
            f"[apply run]({URL}). {HINT}"
        ),
    ),
    "plan summary cancelled": (
        {"verb": "plan", "summary-result": "cancelled", "run-cancelled": "false"},
        (
            "### shipmate plan\n\n"
            f"🔴 failed: the plan run posted no result: its summary was cancelled "
            "before it posted a result.\n\n"
            f"[plan run]({URL}). {HINT}"
        ),
    ),
    "plan retargeted": (
        {
            "verb": "plan",
            "summary-result": "success",
            "run-cancelled": "false",
            "upsert": "retargeted",
        },
        (
            "### shipmate plan\n\n"
            "🔴 failed: the plan run posted no result: the pull request now targets another "
            "base branch. A new plan appears when the base change's own run re-plans it; if "
            "none appears, comment `shipmate plan`.\n\n"
            f"[plan run]({URL}). {HINT}"
        ),
    ),
    "summary cancelled over retargeted": (
        {
            "verb": "plan",
            "summary-result": "cancelled",
            "run-cancelled": "false",
            "upsert": "retargeted",
        },
        (
            "### shipmate plan\n\n"
            f"🔴 failed: the plan run posted no result: its summary was cancelled "
            "before it posted a result.\n\n"
            f"[plan run]({URL}). {HINT}"
        ),
    ),
    "apply ended": (
        {
            "verb": "apply",
            "environment": "dev-eu",
            "review-result": "success",
            "summary-result": "failure",
            "run-cancelled": "false",
        },
        (
            "### shipmate apply dev-eu\n\n"
            f"🔴 failed: the apply run ended before it posted a result; the reason is in "
            "that run's log.\n\n"
            f"[apply run]({URL}). {HINT}"
        ),
    ),
    "plan ended": (
        {"verb": "plan", "summary-result": "success", "run-cancelled": "false"},
        (
            "### shipmate plan\n\n"
            f"🔴 failed: the plan run ended before it posted a result; the reason is in "
            "that run's log.\n\n"
            f"[plan run]({URL}). {HINT}"
        ),
    ),
    # `review-result: failure` and `run-cancelled: true` pin the refusal branch above both;
    # post-merge.yml passes neither.
    "post-merge refused": (
        {
            "verb": "post-merge",
            "review-result": "failure",
            "summary-result": "",
            "run-cancelled": "true",
            "refusal": "post-merge refused: stacks/app has no apply",
        },
        (
            "### shipmate post-merge\n\n"
            "🔴 failed: the post-merge run stopped; its reason:\n\n"
            "```\npost-merge refused: stacks/app has no apply\n```\n\n"
            f"[post-merge run]({URL}). {HINT}"
        ),
    ),
    "post-merge failed": (
        {"verb": "post-merge", "summary-result": "", "run-cancelled": "false", "refusal": ""},
        (
            "### shipmate post-merge\n\n"
            "🔴 failed: the post-merge run failed; its reason is in the run's log.\n\n"
            f"[post-merge run]({URL}). {HINT}"
        ),
    ),
}

_GH = """\
#!/bin/bash
printf '%s\\n' "$@" -- >> "$CALLS"
cat > "$REPLY_BODY"
printf '%s' "$GH_TOKEN" > "$REPLY_BODY.token"
[ "${FAKE_RC:-0}" = 0 ] || echo "HTTP 500" >&2
exit "${FAKE_RC:-0}"
"""


def _render(value, inputs):
    """A step `env` value with `${{ inputs.<name> }}` and the mint's token substituted."""
    value = value.replace("${{ steps.token.outputs.token }}", TOKEN)
    value = re.sub(r"\$\{\{ inputs\.([a-z-]+) \}\}", lambda m: inputs.get(m[1], ""), value)
    assert "${{" not in value, value
    return value


def _run(tmp_path, inputs, *, rc=0):
    """Run the reply step with its env rendered for `inputs`; return (process, gh calls, the
    step's `GITHUB_OUTPUT` text)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_python3_shim(bin_dir)
    (bin_dir / "gh").write_text(_GH, encoding="utf-8", newline="\n")
    (bin_dir / "gh").chmod(0o755)
    step = step_by(ACTION, name=REPLY)
    output = tmp_path / "output"
    output.write_text("", encoding="utf-8")
    inputs = {"pr-number": "42", **inputs}
    env = {
        **os.environ,
        **{k: _render(v, inputs) for k, v in step["env"].items()},
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "CALLS": str(tmp_path / "calls"),
        "REPLY_BODY": str(tmp_path / "reply.md"),
        "GITHUB_OUTPUT": str(output),
        "FAKE_RC": str(rc),
        "GITHUB_ACTION_PATH": str(ACTIONS / ACTION),
        "GITHUB_REPOSITORY": "acme/demo",
        "GITHUB_SERVER_URL": "https://example.invalid",
        "GITHUB_RUN_ID": "999",
    }
    proc = run_step(tmp_path, step["run"], env)
    return proc, read_calls(tmp_path / "calls"), output.read_text(encoding="utf-8")


@bash_only
@pytest.mark.parametrize("case", list(SELECTIONS))
def test_each_case_posts_its_whole_body(tmp_path, case):
    """Mutations: swap the run-cancelled and summary-cancelled texts in the `elif` chain; swap the
    run-cancelled and summary-cancelled conditions; drop the run-cancelled branch (a cancelled run
    whose summary was cancelled reads as a summary cancel, and the call that ended before
    review reads as ended); drop the `verb` check from the
    summary-cancelled text; post with `github.token` in place of the minted token; drop
    `SHIPMATE_REPLY_LABEL` from the step (the footer reads `comment run`); read the label as a
    constant `comment run` in `reply-comment`; link the run in the verdict line as well as the
    footer; delete the retargeted `elif` (`plan retargeted` red); move it above the
    summary-cancelled branch (`summary cancelled over retargeted` red); drop `UPSERT_RESULT`
    from the step env (`plan retargeted` red); drop `SHIPMATE_REPLY_REASON` from the step env
    (`post-merge refused` red); move the refusal branch below the run-cancelled branch, or
    below the review-failure branch (`post-merge refused` red each); reply only when `refusal`
    is non-empty (`post-merge failed` red); delete the post-merge `elif` (`post-merge failed`
    red); drop that `elif`'s verb test (`apply ended` and `plan ended` red)."""
    inputs, body = SELECTIONS[case]
    proc, calls, _ = _run(tmp_path, inputs)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert calls == [
        [
            "api",
            "-X",
            "POST",
            "repos/acme/demo/issues/42/comments",
            "-F",
            "body=@-",
            *API_VERSION_ARGS,
        ]
    ]
    assert (tmp_path / "reply.md").read_text(encoding="utf-8") == body
    assert (tmp_path / "reply.md.token").read_text(encoding="utf-8") == TOKEN


@bash_only
def test_a_cut_refusal_says_it_was_cut(tmp_path):
    """Mutation: drop `SHIPMATE_REPLY_REASON_CUT` from the step env."""
    inputs, _ = SELECTIONS["post-merge refused"]
    proc, _, _ = _run(tmp_path, {**inputs, "refusal-cut": "true"})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (tmp_path / "reply.md").read_text(encoding="utf-8") == (
        "### shipmate post-merge\n\n"
        "🔴 failed: the post-merge run stopped; its reason:\n\n"
        "```\npost-merge refused: stacks/app has no apply\n```\n"
        "The reason was cut at 4,000 characters; the run's log holds the whole of it."
        f"\n\n[post-merge run]({URL}). {HINT}"
    )


def test_the_refusal_inputs_are_optional_and_empty_by_default():
    """`apply.yml` and `plan.yml` pass neither; the step harness fills an omitted input with `""`,
    so only this pins the manifest. Mutations: set `required: true` on `refusal`; set
    `default: "true"` on `refusal-cut`."""
    inputs = action_yaml(ACTION)["inputs"]
    assert (inputs["refusal"], inputs["refusal-cut"]) == (
        {
            "description": (
                "The failed step's refusal text, posted in a fence. Empty for a plan or apply run."
            ),
            "required": False,
            "default": "",
        },
        {
            "description": (
                "`true` when `refusal` was cut at 4,000 characters; the reply then says so."
            ),
            "required": False,
            "default": "",
        },
    )


def test_the_upsert_input_is_optional_and_empty_by_default():
    """`apply.yml` and `manifest-load.yml` pass no `upsert`; the step harness fills an omitted
    input with `""` and never reads the manifest default, so only this pins it. Mutations: set
    `default: retargeted`; set `required: true`."""
    assert action_yaml(ACTION)["inputs"]["upsert"] == {
        "description": (
            "The plan run's `summary` `upsert` output; `retargeted` (the pull request now "
            "targets another base branch) selects the retargeted reply. Empty for an apply run."
        ),
        "required": False,
        "default": "",
    }


def test_the_steps_run_in_order():
    """Mutations: give the reply step an `if:`; add a second reply step."""
    assert [s.get("name") for s in action_steps(ACTION)] == [
        "Verify the App key arrived",
        "Mint App installation token",
        REPLY,
    ]
    assert "if" not in step_by(ACTION, name=REPLY)


@bash_only
def test_a_failed_post_warns_once_and_exits_zero(tmp_path):
    """Mutations: drop the `else` warning (no warning); `exit 1` after it (the step fails)."""
    proc, _, _ = _run(tmp_path, SELECTIONS["apply ended"][0], rc=1)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.splitlines().count("::warning::could not post the no-result reply") == 1


@bash_only
def test_a_posted_reply_writes_posted_true(tmp_path):
    """Mutation: drop the `posted=true` write -- red."""
    proc, _, output = _run(tmp_path, SELECTIONS["apply ended"][0])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert output == "posted=true\n"


@bash_only
def test_a_failed_post_writes_no_output(tmp_path):
    """Mutations: write `posted=true` before the POST; write it in both branches -- each red."""
    proc, _, output = _run(tmp_path, SELECTIONS["apply ended"][0], rc=1)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert output == ""


def test_the_action_outputs_posted_from_the_reply_step():
    """`apply.yml`'s `outcome` finishes the apply run check only after a posted reply.
    Mutations: drop the reply step's `id: reply`; read another step's output -- each red."""
    assert action_yaml(ACTION)["outputs"] == {
        "posted": {
            "description": "`true` when the reply was posted; empty otherwise.",
            "value": "${{ steps.reply.outputs.posted }}",
        }
    }
    assert step_by(ACTION, name=REPLY)["id"] == "reply"


def test_the_composite_mints_only_a_pull_request_write_token():
    """Mutations: add `permission-issues: write` to the mint; give the mint or the verify step an
    `if:`; set the reply step's `GH_TOKEN: ${{ github.token }}`."""
    verify = step_by(ACTION, name="Verify the App key arrived")
    assert verify == {
        "name": "Verify the App key arrived",
        "uses": "$/actions/verify-app-key",
        "with": {"app-id": "${{ inputs.app-id }}", "private-key": "${{ inputs.private-key }}"},
    }
    mint = step_by(ACTION, name="Mint App installation token")
    assert "if" not in mint
    assert mint["id"] == "token"
    assert mint["uses"].startswith("actions/create-github-app-token@")
    assert mint["with"] == {
        "client-id": "${{ inputs.app-id }}",
        "private-key": "${{ inputs.private-key }}",
        "permission-pull-requests": "write",
    }
    assert step_by(ACTION, name=REPLY)["env"] == {
        "GH_TOKEN": "${{ steps.token.outputs.token }}",
        "PR_NUMBER": "${{ inputs.pr-number }}",
        "SHIPMATE_REPLY_VERB": "${{ inputs.verb }}",
        "SHIPMATE_REPLY_ENV": "${{ inputs.environment }}",
        "SHIPMATE_REPLY_LABEL": "${{ inputs.verb }} run",
        "REVIEW_RESULT": "${{ inputs.review-result }}",
        "RUN_CANCELLED": "${{ inputs.run-cancelled }}",
        "SUMMARY_RESULT": "${{ inputs.summary-result }}",
        "UPSERT_RESULT": "${{ inputs.upsert }}",
        "SHIPMATE_REPLY_REASON": "${{ inputs.refusal }}",
        "SHIPMATE_REPLY_REASON_CUT": "${{ inputs.refusal-cut }}",
    }
    assert not [s for s in strings(action_yaml(ACTION)) if "github.token" in s]


def test_the_apply_outcome_job_is_wired_exactly():
    """`always()`: it must run after a run cancel. Every fact about the inner run arrives through
    `run`'s outputs, which read empty when they did not arrive.

    A failed `review` replies unless it found no open pull request, and never in an `auto` run.

    The ownership clause: only a run whose `review` wrote `admitted` replies, a cancelled one
    included, because `always()` stays. A refused dispatch, a `taken` run (another run of the
    comment owns it), a failed claim, which replied itself, a run cancelled before its claim and
    a run whose `review` runner was lost do not. `admitted` and `review_result` both come from
    `review`, so once `admitted` is required `review_result` is never empty: `run-cancelled` is
    `run_cancelled` alone.

    Mutations: drop the `admitted` clause; drop `&& !inputs.auto`; drop
    `|| needs.run.outputs.summary_result != 'success'`; flip the `unbound` clause's `!=` to `==`;
    `permissions: { pull-requests: write }`; replace `always()` with `!cancelled()`; pass
    `'true'` as `run-cancelled`. The constant pins each: the expression is never evaluated
    here."""
    assert workflow_jobs("apply.yml")["outcome"] == {
        "needs": ["run"],
        "if": (
            "${{ always() && (needs.run.outputs.posted != 'true' || "
            "needs.run.outputs.summary_result != 'success') && "
            "(needs.run.outputs.review_result != 'failure' || "
            "(needs.run.outputs.unbound != 'true' && !inputs.auto)) && "
            "needs.run.outputs.admitted == 'true' }}"
        ),
        "runs-on": "ubuntu-slim",
        "environment": ENGINE_ENVIRONMENT,
        "permissions": {},
        "steps": [
            {
                "id": "reply",
                "if": "${{ needs.run.outputs.posted != 'true' }}",
                "uses": "$/actions/outcome-reply",
                "with": {
                    "verb": "apply",
                    "environment": "${{ inputs.environment }}",
                    "pr-number": "${{ inputs.pr_number }}",
                    "review-result": "${{ needs.run.outputs.review_result }}",
                    "summary-result": "${{ needs.run.outputs.summary_result }}",
                    "run-cancelled": "${{ needs.run.outputs.run_cancelled == 'true' }}",
                    "app-id": "${{ vars.SHIPMATE_APP_ID }}",
                    "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
                },
            },
            {
                "name": "End the running apply check",
                "if": (
                    "${{ always() && (steps.reply.outputs.posted == 'true' || "
                    "needs.run.outputs.posted == 'true') }}"
                ),
                "uses": "$/actions/apply-run-check",
                "continue-on-error": True,
                "timeout-minutes": 1,
                "with": {
                    "mode": "finish",
                    "head-sha": "${{ inputs.ref }}",
                    "app-id": "${{ vars.SHIPMATE_APP_ID }}",
                    "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
                },
            },
        ],
    }


def _outcome(posted, summary_result):
    """(`outcome` runs, its reply runs, its finish runs), evaluated for an admitted run whose
    `review` succeeded and whose reply posts whenever it runs. The evaluator knows no
    `always()`, so it is dropped from the job and finish conditions."""
    job = workflow_jobs("apply.yml")["outcome"]
    reply, finish = job["steps"]
    ctx = {
        "needs.run.outputs.posted": posted,
        "needs.run.outputs.summary_result": summary_result,
        "needs.run.outputs.review_result": "success",
        "needs.run.outputs.unbound": "",
        "needs.run.outputs.admitted": "true",
        "inputs.auto": False,
    }

    def run(expr, ctx):
        lead = "${{ always() && "
        return bool(evaluate(expr.replace(lead, "${{ ", 1), ctx))

    replies = run(reply["if"], ctx)
    ctx["steps.reply.outputs.posted"] = "true" if replies else ""
    return run(job["if"], ctx), replies, run(finish["if"], ctx)


@pytest.mark.parametrize(
    ("posted", "summary_result", "expected"),
    [
        # `save` posted, then `summary` never ended the run check: only `outcome` can.
        ("true", "cancelled", (True, False, True)),
        # `summary` ended the check itself.
        ("true", "success", (False, False, False)),
        # No result comment: reply, then end the check.
        ("", "cancelled", (True, True, True)),
    ],
)
def test_the_apply_outcome_ends_a_check_summary_left_open(posted, summary_result, expected):
    """Mutations: drop `|| needs.run.outputs.summary_result != 'success'` from the job's `if:`
    (first case); drop the job's `posted` clause (second); drop the reply step's `if:` (first);
    flip its `!=` to `==` (first and third); drop `|| needs.run.outputs.posted == 'true'` from
    the finish `if:` (first) -- each red."""
    outcome = _outcome(posted, summary_result)
    if expected[0]:
        assert outcome == expected
    else:
        assert outcome[0] is False


def test_the_plan_outcome_job_is_wired_exactly():
    """`!cancelled()`: a push's autoplan cancels a dispatched plan and answers it.

    Mutations: drop the `superseded` clause; drop the `moved` clause; drop the `closed` clause (a
    closed pull request would get an ended reply); replace `!cancelled()` with
    `always()`; drop the fork clause's `head-repo == github.repository`; drop `summary-result`
    from `with:`; drop `upsert` from `with:`; pass `run-cancelled: 'true'`; add `plan` to
    `needs`; drop the claim clause (a `taken` run of a comment would answer for the run that
    owns it); drop `claim` from `needs`; bypass on `needs.claim.result == 'skipped'` instead
    of the empty `comment_id`.

    A failed `facts` still replies when the run owns its comment, on the dispatch's
    `pr_number`. Mutations: drop the `needs.facts.result == 'failure'` branch (no reply when
    `facts` fails); `needs.claim.outputs.state == 'owned'` -> `needs.claim.result == 'skipped'`
    in it (the comment-less replan's unvalidated number would be replied on); drop the
    `|| github.event.inputs.pr_number` fallback."""
    assert workflow_jobs("plan.yml")["outcome"] == {
        "needs": ["claim", "facts", "summary"],
        "if": (
            "${{ !cancelled() && ((needs.facts.outputs.on-demand == 'true' && "
            "needs.facts.outputs.head-repo != '' && "
            "needs.facts.outputs.head-repo == github.repository && "
            "needs.summary.outputs.superseded != 'true' && "
            "needs.summary.outputs.upsert != 'created' && "
            "needs.summary.outputs.upsert != 'moved' && "
            "needs.summary.outputs.upsert != 'closed') || "
            "(needs.facts.result == 'failure' && needs.claim.outputs.state == 'owned')) && "
            "(needs.claim.outputs.state == 'owned' || github.event.inputs.comment_id == '') }}"
        ),
        "runs-on": "ubuntu-slim",
        "environment": ENGINE_ENVIRONMENT,
        "permissions": {},
        "steps": [
            {
                "uses": "$/actions/outcome-reply",
                "with": {
                    "verb": "plan",
                    "pr-number": (
                        "${{ needs.facts.outputs.pr-number || github.event.inputs.pr_number }}"
                    ),
                    "summary-result": "${{ needs.summary.result }}",
                    "upsert": "${{ needs.summary.outputs.upsert }}",
                    "run-cancelled": "false",
                    "app-id": "${{ vars.SHIPMATE_APP_ID }}",
                    "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
                },
            }
        ],
    }
