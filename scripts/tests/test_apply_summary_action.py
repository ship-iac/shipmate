"""Guard the actions/apply-summary <-> scripts/apply-comment env-var coupling.

`actions/apply-summary/action.yml`'s render step feeds `scripts/apply-comment` entirely through
`env:`, never a `${{ }}`-interpolated shell body -- see test_actions_shellcheck.py's
injection-safety check. Nothing else ties the two sides together: a typo'd `env:` key in the
action, or a renamed `os.environ` read in the script, would silently render a wrong comment with
no local way to catch it, because Actions cannot be run outside GitHub. This test derives the
set of environment variables the script reads by parsing its source, rather than from a second
hardcoded list that could itself drift from either side, and asserts it is fed byte-for-byte by
the render step's `env:` block.

It also asserts the artifact-download `pattern` lines up with the `apply-summary.<env>.<slug>`
name `actions/apply-cell` uploads under.

GITHUB_SERVER_URL, GITHUB_REPOSITORY and GITHUB_RUN_ID are ambient: GHA sets them for every step
of every job, composite or plain, so there is nothing for a caller to thread and no `env:` key to
typo. The rest of the engine relies on the same availability -- actions/summary's gate-write step
reads all three without declaring them in `env:`. They are excluded from the "fed by render step"
assertion, but still required to come out of `_read_names()`, so a rename in the script
(GITHUB_RUN_ID to RUN_ID, say) surfaces as a clear diff instead of vanishing from this guard.
"""

import json
import os
import re

from _loader import (
    ACTIONS,
    API_VERSION_ARGS,
    ENGINE,
    action_yaml,
    bash_only,
    run_step,
    run_with_gate_gh,
    step_by,
    workflow_jobs,
    write_stub,
)

SCRIPT = ENGINE / "scripts" / "apply-comment"

# Ambient in every GHA step, so excluded from the "fed by render step" assertion below.
_AMBIENT_GHA_VARS = frozenset({"GITHUB_SERVER_URL", "GITHUB_REPOSITORY", "GITHUB_RUN_ID"})

_SUBSCRIPT_RE = re.compile(r'os\.environ\[\s*([\'"])([A-Za-z0-9_]+)\1\s*\]')
_GET_RE = re.compile(r'os\.environ\.get\(\s*([\'"])([A-Za-z0-9_]+)\1')


def _read_names():
    """Every environment variable name `scripts/apply-comment` reads, derived from its source."""
    text = SCRIPT.read_text(encoding="utf-8")
    return {m.group(2) for rx in (_SUBSCRIPT_RE, _GET_RE) for m in rx.finditer(text)}


def _render_step():
    return step_by("apply-summary", name="Render apply result comment")


def _find_step(steps, *, uses_contains=None, run_contains=None):
    for step in steps:
        if uses_contains and uses_contains in (step.get("uses") or ""):
            return step
        if run_contains and run_contains in (step.get("run") or ""):
            return step
    return None


def test_render_step_feeds_every_env_var_the_script_reads():
    read_names = _read_names()
    assert read_names, (
        "no os.environ reads found in scripts/apply-comment -- parser or script changed?"
    )

    render_step = _render_step()

    fed = set((render_step.get("env") or {}).keys())
    required = read_names - _AMBIENT_GHA_VARS

    missing = required - fed
    assert not missing, (
        f"render step does not feed {sorted(missing)} — scripts/apply-comment "
        "reads these via os.environ but the action's env: block omits them"
    )
    extra = fed - required
    assert not extra, (
        f"render step's env: block feeds {sorted(extra)} which "
        "scripts/apply-comment never reads — stale input or a typo'd name "
        "that was meant to match one of the required vars"
    )


# Hand-written, never derived from the action; asserted whole by
# test_render_step_env_block_matches_the_expected_mapping.
_RENDER_ENV = {
    "CELLS": "cells",
    "SHIPMATE_ENVIRONMENT": "${{ inputs.environment }}",
    "SHIPMATE_CELLS": "${{ inputs.cells }}",
    "SHIPMATE_RESULTS": "${{ inputs.results }}",
    "SHIPMATE_REPORT_PATH": "apply-report/report.json",
    "SHIPMATE_DETECT_RESULT": "${{ inputs.detect-result }}",
    "SHIPMATE_DETECT_REFUSAL": "${{ inputs.detect-refusal }}",
    "SHIPMATE_LOCK_REFUSAL": "${{ inputs.lock-refusal }}",
    "SHIPMATE_REFUSED_BY_RULE": "${{ inputs.refused-by-rule }}",
    "SHIPMATE_AUTO": "${{ inputs.auto }}",
    "SHIPMATE_CHECKS": "checks.jsonl",
    "SHIPMATE_APP_ID": "${{ inputs.app-id }}",
    "SHIPMATE_HEAD_SHA": "${{ inputs.head-sha }}",
}


def test_render_step_env_block_matches_the_expected_mapping():
    """One whole-value comparison of the render step's `env:` block against a hand-written
    mapping, never one derived from the file, per the repo's assert-the-whole rule. The read-set
    guard above compares env: keys only, so it cannot see two values swapped between two keys.
    A second selector for two of the keys would relocate the hole rather than close it.

    Mutation: drop `SHIPMATE_HEAD_SHA` from the render step, so every verdict reads `at an
    unknown commit` -- red.
    Mutation: drop `SHIPMATE_REPORT_PATH` from the render step, so every comment reads the
    report unread -- red.
    Mutation: restore `SHIPMATE_WAITING_CELLS: ${{ inputs.waiting-cells }}` beside it -- red.
    Mutation: drop `SHIPMATE_DETECT_REFUSAL` from the render step, so a refused apply's comment
    never names the refusal -- red.
    Mutation: drop `SHIPMATE_LOCK_REFUSAL` from the render step, so a refused lock job's comment
    never names the refusal -- red.
    Mutation: drop `SHIPMATE_REFUSED_BY_RULE` from the render step, so a refusal by rule reads
    failed -- red.
    Mutation: drop `SHIPMATE_AUTO` from the render step, so an auto run's comment never says
    so -- red."""
    assert (_render_step().get("env") or {}) == _RENDER_ENV


def test_render_step_never_interpolates_expr_directly():
    """A second guard alongside test_actions_shellcheck.py: every author-controlled value must
    reach the script through env:, never a ${{ }} interpolated into the shell body."""
    assert "${{" not in (_render_step().get("run") or "")


def _summary_job_step(name):
    """The one step of `apply-run.yml`'s `summary` job named `name`."""
    matches = [
        s for s in workflow_jobs("apply-run.yml")["summary"]["steps"] if s.get("name") == name
    ]
    assert len(matches) == 1, f"apply-run.yml summary: {len(matches)} steps named {name!r}"
    return matches[0]


#: The `summary` job's step names, in order, hand-written.
_SUMMARY_JOB_STEPS = [
    "Create the result comment's directory",
    "Download apply cell summaries",
    "Download the apply report",
    "Warn on apply cell summaries download failure",
    "Post apply result comment",
    "Complete gate if every apply check is done",
    "End the running apply check",
    "Close a drift pull request whose gate is green",
]


def test_the_downloads_precede_the_comment_that_reads_them():
    """The comment posts before the gate refresh, `finish` follows both: it can sleep.
    Mutations: move `Download apply cell summaries` after `Post apply result comment`; move
    the gate step back first -- each red."""
    steps = workflow_jobs("apply-run.yml")["summary"]["steps"]
    assert [s.get("name") for s in steps] == _SUMMARY_JOB_STEPS


#: The gate refresh step, hand-written.
_GATE_REFRESH = {
    "name": "Complete gate if every apply check is done",
    "if": "${{ !cancelled() }}",
    "uses": "$/actions/gate-refresh",
    "with": {
        "pr-number": "${{ inputs.pr_number }}",
        "head-sha": "${{ inputs.ref }}",
        "app-id": "${{ vars.SHIPMATE_APP_ID }}",
        "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
    },
}


def test_the_gate_refreshes_after_a_failed_comment():
    """`!cancelled()`: a failed comment step still refreshes the gate, where an implicit
    `success()` skips it, and `always()` would refresh it after a run cancel.
    Mutations: drop the `if:`; `always()` for `!cancelled()`; drop `pr-number`; pass
    `github.event.inputs.pr_number` as it -- each red."""
    assert _summary_job_step(_GATE_REFRESH["name"]) == _GATE_REFRESH


#: The directory of the `summary` job's comment files, one per run attempt, hand-written.
_REPLY = "${{ runner.temp }}/reply-${{ github.run_id }}-${{ github.run_attempt }}"

#: The cell summaries download step, hand-written.
_CELL_DOWNLOAD = {
    "name": "Download apply cell summaries",
    "id": "download",
    "if": "${{ !cancelled() && needs.waves.outputs.posted != 'true' }}",
    "continue-on-error": True,
    "timeout-minutes": 1,
    "uses": "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333",
    "with": {
        "pattern": "apply-summary.*",
        "path": f"{_REPLY}/cells",
        "github-token": "${{ github.token }}",
        "merge-multiple": False,
    },
}


def test_the_cell_summaries_download_is_bounded_and_never_blocks_the_comment():
    """`!cancelled()`, the comment step's own condition, not the implicit `success()`: a step
    later inserted before this one cannot silently skip the file the comment reads.
    `continue-on-error`: for comment-ops the comment is the feedback channel, so an artifact-API
    error must not skip it. `timeout-minutes` ends the 180 s a retried download holds the job.
    `pattern:` mode succeeds on zero matches, where `name:` throws.

    Skipped once a one-cell run's `save` posted the comment.
    Mutations: drop `!cancelled()`; drop `continue-on-error`; drop `timeout-minutes`; download
    by `name:`; drop the `waves` `posted` clause; `path: cells`."""
    assert _summary_job_step(_CELL_DOWNLOAD["name"]) == _CELL_DOWNLOAD


def test_download_pattern_matches_apply_cell_upload_prefix():
    pattern = _summary_job_step("Download apply cell summaries")["with"]["pattern"]
    upload_apply_cell_step = step_by("apply-cell", name="Upload apply summary")
    name = (upload_apply_cell_step.get("with") or {}).get("name", "")
    # From `apply-summary.${{ inputs.env }}.${{ steps.ids.outputs.slug }}`, take the literal
    # prefix before the first templated segment.
    prefix = name.split("${{", 1)[0]
    assert prefix, "could not extract a literal prefix from apply-cell's artifact name"
    assert pattern == f"{prefix}*", (
        f"the cell summaries download pattern {pattern!r} does not match "
        f"apply-cell's upload name prefix {prefix!r}"
    )


#: The warning on a cell summaries download that did not complete, hand-written.
_DOWNLOAD_WARNING = {
    "name": "Warn on apply cell summaries download failure",
    "if": (
        "${{ !cancelled() && needs.waves.outputs.posted != 'true' && "
        "steps.download.outcome == 'failure' }}"
    ),
    "run": (
        'echo "::warning::apply cell summaries download did not complete; the comment may '
        'render without per-cell detail"'
    ),
}


def test_a_download_that_did_not_complete_is_warned():
    """A timeout and a failed download both read `failure`, so the text names neither.
    Mutations: drop `!cancelled()`; read `steps.download.conclusion` (always `success` under
    `continue-on-error`)."""
    assert _summary_job_step(_DOWNLOAD_WARNING["name"]) == _DOWNLOAD_WARNING


def _steps():
    return action_yaml("apply-summary")["runs"]["steps"]


_SCAN = "Scan apply checks (degrade to no data on failure)"


def _scan_step():
    return step_by("apply-summary", name=_SCAN)


def test_head_sha_is_a_required_input():
    inputs = action_yaml("apply-summary")["inputs"]
    assert "head-sha" in inputs, "apply-summary needs the head SHA to read the apply checks"
    assert inputs["head-sha"]["required"] is True
    assert "${{" not in inputs["head-sha"]["description"]  # GHA evaluates descriptions.


def test_declared_inputs_are_exactly_these():
    """The render step's `env:` reads `inputs.<name>`, and an undeclared name evaluates to empty
    without error. Mutation: rename `detect-refusal` under `inputs:` alone -> the declared set
    differs. Mutation: restore a `report` input -> the declared set differs."""
    assert set(action_yaml("apply-summary")["inputs"]) == {
        "pr-number",
        "environment",
        "cells",
        "detect-result",
        "detect-refusal",
        "lock-refusal",
        "refused-by-rule",
        "auto",
        "results",
        "head-sha",
        "app-id",
        "private-key",
        "dir",
        "strict",
    }


def test_token_mint_also_grants_checks_read():
    mint = _find_step(_steps(), uses_contains="create-github-app-token")
    with_ = mint.get("with") or {}
    assert with_.get("permission-checks") == "read"
    # The comment POST still needs its own grant: one mint, both uses.
    assert with_.get("permission-pull-requests") == "write"


def test_token_mint_precedes_the_scan_render_and_post_steps():
    """Ordering is load-bearing: the scan step needs the token, the render step reads the file
    the scan step writes, and the POST step's GH_TOKEN below is the same mint. A reorder that
    pushed the mint below the POST would yield an empty token and a 401 rather than a workflow
    error."""
    steps = _steps()
    mint = _find_step(steps, uses_contains="create-github-app-token")
    scan = _scan_step()
    render = _render_step()
    post = _find_step(steps, run_contains="issues/$PR_NUMBER/comments")
    assert steps.index(mint) < steps.index(scan) < steps.index(render) < steps.index(post)
    assert (post.get("env") or {}).get("GH_TOKEN") == (
        "${{ steps." + mint["id"] + ".outputs.token }}"
    )


#: The scan step's check-runs projection, hand-written.
_SCAN_JQ = (
    ".check_runs[] | {name, status, conclusion, id, app: {id: .app.id}, "
    "output: {title: .output.title}}"
)
_SCAN_LISTING = (
    '{"name": "shipmate / apply / dev / a", "status": "completed", "conclusion": "success", '
    '"id": 1, "app": {"id": 7}}\n'
)
_HEAD = "c" * 40


def _run_scan(tmp_path, checks_rc=0):
    """Run the shipped scan step; return (process, gh calls, the file the render step reads).

    The file is the one the render step's `SHIPMATE_CHECKS` names, so a rename on either side
    of that coupling reads an absent file here."""
    checks_file = (_render_step().get("env") or {}).get("SHIPMATE_CHECKS")
    assert checks_file, "render step's env: block has no SHIPMATE_CHECKS key"
    env = {
        **os.environ,
        "GH_TOKEN": "x",
        "HEAD_SHA": _HEAD,
        "GITHUB_ACTION_PATH": str(ACTIONS / "apply-summary"),
        "GITHUB_REPOSITORY": "acme/demo",
    }
    proc, calls = run_with_gate_gh(
        tmp_path,
        _scan_step()["run"],
        env,
        sha=_HEAD,
        checks=_SCAN_LISTING,
        checks_rc=checks_rc,
        checks_jq=_SCAN_JQ,
    )
    path = tmp_path / checks_file
    return proc, calls, path.read_text(encoding="utf-8") if path.exists() else None


@bash_only
def test_scan_step_writes_the_listing_to_the_file_the_render_step_reads(tmp_path):
    """Mutations: redirect to `check.jsonl` -> the render step's file is absent; drop
    `app: {id: .app.id}` or `output: {title: .output.title}` from the projection -> the stub
    refuses the call and the argv differs."""
    proc, calls, checks = _run_scan(tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert calls == [
        [
            "api",
            "--paginate",
            f"repos/acme/demo/commits/{_HEAD}/check-runs?filter=all&per_page=100",
            "--jq",
            _SCAN_JQ,
            *API_VERSION_ARGS,
        ]
    ]
    assert checks == _SCAN_LISTING


@bash_only
def test_a_failed_scan_degrades_to_an_empty_file_with_a_warning(tmp_path):
    """For comment-ops the comment is the feedback channel, so a checks-API blip must cost the
    check-state axis only, never the comment. Mutations: delete the `::warning::` echo -> stdout
    loses the line; replace the `if ! ...; fi` with the bare listing -> `set -e` fails the
    step."""
    proc, _, checks = _run_scan(tmp_path, checks_rc=1)
    assert (proc.returncode, proc.stdout, checks) == (
        0,
        "::warning::apply-check scan failed; the comment falls back to artifact-only status\n",
        "",
    )


def test_scan_step_never_interpolates_expr_directly():
    scan = _scan_step()
    assert "${{" not in scan["run"]


def test_scan_step_uses_the_app_token_not_the_workflow_token():
    """App permissions come from the installation, so no consumer's calling job has to grant
    checks: read. A called workflow's job permissions cannot exceed its caller's, so the
    workflow-token route would be a breaking change for every consumer wrapper."""
    scan = _scan_step()
    mint = _find_step(_steps(), uses_contains="create-github-app-token")
    assert (scan.get("env") or {}).get("GH_TOKEN") == (
        "${{ steps." + mint["id"] + ".outputs.token }}"
    )


#: The whole `with:` of `apply-run.yml`'s apply-summary step, hand-written.
_APPLY_SUMMARY_WITH = {
    "dir": _REPLY,
    "pr-number": "${{ inputs.pr_number }}",
    "head-sha": "${{ inputs.ref }}",
    "environment": "${{ inputs.environment }}",
    "cells": "${{ needs.detect.outputs.cells }}",
    "detect-result": "${{ needs.detect.result }}",
    "detect-refusal": "${{ needs.detect.outputs.refusal }}",
    "lock-refusal": "${{ needs.lock.outputs.refusal || needs.waves.outputs.entry_refusal }}",
    "refused-by-rule": (
        "${{ needs.detect.outputs.refused_by_rule || needs.lock.outputs.refused_by_rule || "
        "needs.waves.outputs.entry_refused_by_rule }}"
    ),
    "auto": "${{ inputs.auto }}",
    "results": "${{ join(needs.*.result, ',') }}",
    "app-id": "${{ vars.SHIPMATE_APP_ID }}",
    "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
}


def test_apply_passes_apply_summary_exactly_this_with():
    """A dropped `environment` renders a targeted apply as the all-environments form. The detect
    outputs these read are pinned whole in `test_detect_wiring_guard.py`; the comment's fields
    come from the `apply-report` artifact, not from `with:`.

    Mutation: drop `environment:` from the step's `with:` -- red.
    Mutation: drop `dir:` from the step's `with:` -- red.
    Mutation: restore `held-cells: ${{ needs.detect.outputs.held_cells }}` -- red.
    Mutation: drop `detect-result:` from the step's `with:` -- red.
    Mutation: drop `detect-refusal:` from the step's `with:` -- red.
    Mutation: wire `needs.detect.outputs.refusal` into `lock-refusal` -- red.
    Mutation: drop `auto:` from the step's `with:` -- red.
    Mutation: wire only `needs.detect.outputs.refused_by_rule` into `refused-by-rule` -- red.
    Mutation: drop the `waves` fallback from `lock-refusal` -- red."""
    steps = workflow_jobs("apply-run.yml")["summary"]["steps"]
    step = _find_step(steps, uses_contains="actions/apply-summary")
    assert step["with"] == _APPLY_SUMMARY_WITH


def test_the_comment_step_is_bounded_before_the_gate_refresh():
    """`timeout-minutes` ends a hung comment as a failed step, so the `!cancelled()` gate refresh
    after it still runs, with the rest of the job's 15 minutes; the `with:` is
    pinned above. It skips once a one-cell run's `save` posted, or the pull request gets two
    comments. Mutations: drop `timeout-minutes` -- red; `timeout-minutes: 10` -- red; drop
    the `if:` -- red; drop its `waves` `posted` clause -- red."""
    step = _summary_job_step("Post apply result comment")
    assert {k: v for k, v in step.items() if k != "with"} == {
        "name": "Post apply result comment",
        "id": "result",
        "if": "${{ !cancelled() && needs.waves.outputs.posted != 'true' }}",
        "timeout-minutes": 5,
        "uses": "$/actions/apply-summary",
    }


#: The step that creates the directory the comment's files go in, hand-written.
_REPLY_DIR = {
    "name": "Create the result comment's directory",
    "if": "${{ !cancelled() && needs.waves.outputs.posted != 'true' }}",
    "run": 'mkdir -p "$RUNNER_TEMP/reply-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"',
}


def test_the_directory_step_runs_whenever_the_comment_does():
    """`!cancelled()` and the `waves` `posted` clause, the comment step's own condition.
    Mutation: drop the `if:` -- red."""
    assert _summary_job_step(_REPLY_DIR["name"]) == _REPLY_DIR


@bash_only
def test_another_runs_files_never_reach_the_comment(tmp_path):
    """On a reused self-hosted runner the workspace and `runner.temp` can hold another run's
    files. With both downloads unavailable, the comment step still gets a directory, and an empty
    one.

    Mutations: remove the step that creates it; drop `dir:` from the comment step; name the
    directory `reply` in both -- each red."""
    workspace, temp = tmp_path / "workspace", tmp_path / "temp"
    for root in (workspace, temp / "reply"):
        for stale in ("cells/apply-summary.dev.other/cell.json", "apply-report/report.json"):
            path = root / stale
            path.parent.mkdir(parents=True)
            path.write_text("{}", encoding="utf-8")
    contexts = {
        "${{ runner.temp }}": str(temp),
        "${{ github.run_id }}": "7",
        "${{ github.run_attempt }}": "2",
    }
    steps = workflow_jobs("apply-run.yml")["summary"]["steps"]
    comment = _summary_job_step("Post apply result comment")
    for step in steps[: steps.index(comment)]:
        if "run" in step:
            env = {
                **os.environ,
                "RUNNER_TEMP": str(temp),
                "GITHUB_RUN_ID": "7",
                "GITHUB_RUN_ATTEMPT": "2",
            }
            proc = run_step(tmp_path, step["run"], env, cwd=workspace)
            assert proc.returncode == 0, proc.stderr
    default = action_yaml("apply-summary")["inputs"]["dir"]["default"]
    reads = comment["with"].get("dir", default)
    for expression, value in contexts.items():
        reads = reads.replace(expression, value)
    reads = workspace / reads
    assert reads.is_dir(), f"the comment step's working directory does not exist: {reads}"
    assert list(reads.iterdir()) == []


#: The report download step, hand-written.
_REPORT_DOWNLOAD = {
    "name": "Download the apply report",
    "if": (
        "${{ !cancelled() && needs.waves.outputs.posted != 'true' && "
        "needs.detect.outputs.report_artifact != '' }}"
    ),
    "continue-on-error": True,
    "timeout-minutes": 1,
    "uses": "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333",
    "with": {
        "name": "${{ needs.detect.outputs.report_artifact }}",
        "path": f"{_REPLY}/apply-report",
    },
}


def test_the_report_is_downloaded_by_exact_name_where_the_render_reads_it():
    """By the exact name detect output, not a `pattern`, to the directory the render step's
    `SHIPMATE_REPORT_PATH` names (pinned in `_RENDER_ENV`), and never with an empty name, which
    downloads every artifact of the run. A failed or timed-out download degrades: the render reads
    the report as unread, renders the red line and never a green verdict. `!cancelled()`, not the
    implicit `success()`: the comment that reads it posts even when the job is red, so a failed
    earlier step must not skip the download.

    Mutations: name `${{ inputs.report-artifact }}`; drop the name clause from the `if:`; drop
    `!cancelled()`; download to another path; drop `continue-on-error`; drop
    `timeout-minutes`; download by `pattern`."""
    assert _summary_job_step(_REPORT_DOWNLOAD["name"]) == _REPORT_DOWNLOAD


def test_the_detect_refusal_input_is_optional_and_empty_by_default():
    """`cell.yml`'s one-cell reply passes no refusal, and an empty value renders the comment
    unchanged. Mutation: set the input `required: true` -- red."""
    assert action_yaml("apply-summary")["inputs"]["detect-refusal"] == {
        "description": (
            "detect's `refusal` output, apply-pr-read's, setup's or else apply-detect's: the first "
            "error of the "
            "`::error::` message that "
            "failed detect (whatever its cause, a failed tool or API call included) on one line, "
            "empty when detect raised none. Non-empty, the comment shows it in a "
            "code fence under the verdict line; empty leaves the comment unchanged."
        ),
        "required": False,
        "default": "",
    }


def test_the_lock_inputs_are_optional_with_empty_defaults():
    """`cell.yml`'s one-cell reply passes no lock input; an empty value renders no lock line and no
    fence.
    Mutation: set `lock-refusal` `required: true` -- red.
    Mutation: set `refused-by-rule` `required: true` -- red.
    Mutation: default `auto` to `"true"` -- red."""
    inputs = action_yaml("apply-summary")["inputs"]
    assert {
        name: {k: v for k, v in inputs[name].items() if k != "description"}
        for name in ("lock-refusal", "refused-by-rule", "auto")
    } == {
        "lock-refusal": {"required": False, "default": ""},
        "refused-by-rule": {"required": False, "default": ""},
        "auto": {"required": False, "default": "false"},
    }


_POST = "Post apply result comment"


def _run_post(tmp_path, gh_rc):
    """Run the shipped POST step with a PATH `gh` stub exiting `gh_rc`; return the process and
    the `GITHUB_OUTPUT` text."""
    write_stub(tmp_path, "gh", f"exit {gh_rc}")
    output = tmp_path / "github_output"
    output.write_text("", encoding="utf-8")
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ.get('PATH', '')}",
        "GH_TOKEN": "x",
        "PR_NUMBER": "42",
        "GITHUB_REPOSITORY": "acme/demo",
        "GITHUB_OUTPUT": str(output),
    }
    proc = run_step(tmp_path, step_by("apply-summary", name=_POST)["run"], env)
    return proc, output.read_text(encoding="utf-8")


@bash_only
def test_a_posted_result_writes_posted_true(tmp_path):
    """The apply `outcome` job replies only when `posted` is not `true`.
    Mutation: drop the `posted=true` write -> the output is empty."""
    proc, output = _run_post(tmp_path, gh_rc=0)
    assert (proc.returncode, output) == (0, "posted=true\n"), proc.stderr


@bash_only
def test_a_failed_post_writes_nothing(tmp_path):
    """A result comment that never arrived must leave `posted` unset, so the outcome job
    replies. Mutation: write `posted=true` before the POST -> the output holds it."""
    proc, output = _run_post(tmp_path, gh_rc=1)
    assert proc.returncode != 0, "a failed POST must fail the step"
    assert output == ""


def test_the_action_exposes_posted_from_the_post_step():
    """Mutation: map `posted` to `${{ steps.token.outputs.posted }}`; drop the POST step's
    `id: post`; append a step after the POST."""
    assert action_yaml("apply-summary")["outputs"] == {
        "posted": {
            "description": (
                "`true` once the result comment is posted. Empty when the POST failed or never ran."
            ),
            "value": "${{ steps.post.outputs.posted }}",
        }
    }
    assert step_by("apply-summary", id="post")["name"] == _POST
    assert [s.get("name") for s in _steps()][-1] == _POST


def test_the_apply_summary_job_passes_posted_on():
    """Mutations: map the job's `posted` to another step id; drop the step's `id: result`."""
    job = workflow_jobs("apply-run.yml")["summary"]
    assert job["outputs"] == {"posted": "${{ steps.result.outputs.posted }}"}
    step = _find_step(job["steps"], uses_contains="actions/apply-summary")
    assert step["id"] == "result"


def test_dir_and_strict_are_optional_and_off_by_default():
    """`apply-run.yml`'s `summary` passes no `strict`, so its comment posts on partial evidence.
    Mutations: default `strict` to `"true"`; default `dir` to `reply`; set either `required:
    true` -- each red."""
    inputs = action_yaml("apply-summary")["inputs"]
    assert {
        name: {k: v for k, v in inputs[name].items() if k != "description"}
        for name in ("dir", "strict")
    } == {
        "dir": {"required": False, "default": "."},
        "strict": {"required": False, "default": "false"},
    }


_STRICT = "Scan apply checks and require complete evidence (strict)"

#: Every step's name, `if:` and `working-directory`, in order, hand-written.
_STEP_FRAME = [
    ("Verify the App key arrived", None, None),
    ("Mint App installation token", None, None),
    (_SCAN, "${{ inputs.strict != 'true' }}", "${{ inputs.dir }}"),
    (_STRICT, "${{ inputs.strict == 'true' }}", "${{ inputs.dir }}"),
    ("List run jobs (log links; degrade to none on failure)", None, "${{ inputs.dir }}"),
    ("Render apply result comment", None, "${{ inputs.dir }}"),
    (_POST, None, "${{ inputs.dir }}"),
]


def test_each_step_runs_in_dir_and_strict_selects_one_scan():
    """Render and post carry no `if:`, so a failed strict step skips both: the strict gate.
    Mutations: `if: ${{ !cancelled() }}` on the render step; drop the `if:` of either scan;
    drop `working-directory` from the jobs listing -- each red."""
    assert [
        (s.get("name"), s.get("if"), s.get("working-directory")) for s in _steps()
    ] == _STEP_FRAME


#: The strict scan step without its `run`, which the tests below execute, hand-written.
_STRICT_FRAME = {
    "name": _STRICT,
    "if": "${{ inputs.strict == 'true' }}",
    "shell": "bash",
    "working-directory": "${{ inputs.dir }}",
    "env": {
        "GH_TOKEN": "${{ steps.token.outputs.token }}",
        "HEAD_SHA": "${{ inputs.head-sha }}",
        "CELLS": "cells",
        "SHIPMATE_CELLS": "${{ inputs.cells }}",
        "SHIPMATE_CHECKS": "checks.jsonl",
        "SHIPMATE_REPORT_PATH": "apply-report/report.json",
        "SHIPMATE_APP_ID": "${{ inputs.app-id }}",
    },
}


def test_the_strict_step_reads_what_the_render_reads():
    """Mutations: `SHIPMATE_CHECKS: check.jsonl`; drop `SHIPMATE_APP_ID` -- each red."""
    step = step_by("apply-summary", name=_STRICT)
    assert {k: v for k, v in step.items() if k != "run"} == _STRICT_FRAME
    assert "${{" not in step["run"]


def _literals(step):
    """The `env:` entries of `step` that hold no expression, as the runner passes them."""
    return {k: v for k, v in step["env"].items() if "${{" not in v}


def _run_strict(tmp_path, listing, checks_rc=0):
    """Run the shipped strict step over a ready one-cell fixture against `listing`; return the
    process, the gh calls and the `sleep` arguments.

    Only the counted listing answers: the stub refuses today's projection."""
    step = step_by("apply-summary", name=_STRICT)
    cell = tmp_path / "cells" / "apply-summary.dev.a"
    cell.mkdir(parents=True)
    (cell / "cell.json").write_text(
        json.dumps({"stack": "a", "environment": "dev", "result": "applied", "reason": ""}),
        encoding="utf-8",
    )
    report = tmp_path / step["env"]["SHIPMATE_REPORT_PATH"]
    report.parent.mkdir()
    report.write_text('{"complete": true}', encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_stub(bin_dir, "sleep", 'printf \'%s\\n\' "$*" >> "$SLEEPS"')
    sleeps = tmp_path / "sleeps"
    env = {
        **os.environ,
        "GH_TOKEN": "x",
        "HEAD_SHA": _HEAD,
        "GITHUB_ACTION_PATH": str(ACTIONS / "apply-summary"),
        "GITHUB_REPOSITORY": "acme/demo",
        "SHIPMATE_CELLS": '[{"stack": "a", "environment": "dev"}]',
        **_literals(step),
        "SHIPMATE_APP_ID": "7",
        "SLEEPS": str(sleeps),
    }
    proc, calls = run_with_gate_gh(
        tmp_path, step["run"], env, sha=_HEAD, checks=listing, checks_rc=checks_rc
    )
    return proc, calls, sleeps.read_text(encoding="utf-8").splitlines() if sleeps.exists() else []


_COUNTED = [
    "api",
    f"repos/acme/demo/commits/{_HEAD}/check-runs?filter=all&per_page=100&page=1",
    *API_VERSION_ARGS,
]
_CHECK = "shipmate / apply / dev / a"
_MISS = "::notice::summary posts the result comment: "


@bash_only
def test_strict_passes_on_one_counted_scan_of_complete_evidence(tmp_path):
    """Mutation: scan with today's projection, uncounted -- the stub refuses it, red."""
    proc, calls, sleeps = _run_strict(tmp_path, _SCAN_LISTING)
    assert (proc.returncode, proc.stdout, calls, sleeps) == (0, "", [_COUNTED], []), proc.stderr


@bash_only
def test_strict_ignores_the_runners_own_cells_variable(tmp_path, monkeypatch):
    """A self-hosted runner's own `CELLS` would point the check outside `dir`.
    Mutation: drop `CELLS` from the strict step's `env:` -- a miss, red."""
    monkeypatch.setenv("CELLS", str(tmp_path / "elsewhere"))
    proc, _, _ = _run_strict(tmp_path, _SCAN_LISTING)
    assert (proc.returncode, proc.stdout) == (0, ""), proc.stderr


@bash_only
def test_the_render_ignores_the_runners_own_cells_variable(tmp_path):
    """Mutation: drop `CELLS` from the render step's `env:` -- the comment names the other
    run's stack, red."""
    for root, stack in ((tmp_path / "cells", "mine"), (tmp_path / "elsewhere", "theirs")):
        cell = root / f"apply-summary.dev.{stack}"
        cell.mkdir(parents=True)
        (cell / "cell.json").write_text(
            json.dumps({"stack": stack, "environment": "dev", "result": "applied", "reason": ""}),
            encoding="utf-8",
        )
    for name in ("jobs.jsonl", "checks.jsonl"):
        (tmp_path / name).write_text("", encoding="utf-8")
    env = {
        **os.environ,
        "CELLS": str(tmp_path / "elsewhere"),
        "GITHUB_ACTION_PATH": str(ACTIONS / "apply-summary"),
        "GITHUB_SERVER_URL": "https://github.com",
        "GITHUB_REPOSITORY": "acme/demo",
        "GITHUB_RUN_ID": "7",
        "GITHUB_RUN_NUMBER": "1",
        **_literals(_render_step()),
    }
    proc = run_step(tmp_path, _render_step()["run"], env)
    assert proc.returncode == 0, proc.stderr
    body = (tmp_path / "comment.md").read_text(encoding="utf-8")
    assert ("dev: 1 cell" in body and "mine" in body, "theirs" in body) == (True, False), body


@bash_only
def test_strict_rereads_a_check_still_in_progress_once_then_fails(tmp_path):
    """Mutations: drop the `ready` call -- exit 0, red; drop the re-read -- one call, red."""
    listing = json.dumps(
        {"name": _CHECK, "status": "in_progress", "conclusion": None, "id": 1, "app": {"id": 7}}
    )
    proc, calls, sleeps = _run_strict(tmp_path, listing + "\n")
    assert (proc.returncode, proc.stdout, calls, sleeps) == (
        3,
        f"{_MISS}{_CHECK} is in_progress\n" * 2,
        [_COUNTED, _COUNTED],
        ["3"],
    ), proc.stderr


@bash_only
def test_strict_fails_any_other_miss_without_a_reread(tmp_path):
    """Mutation: re-read on any non-zero `ready` exit -- two calls and a sleep, red."""
    listing = json.dumps(
        {"name": _CHECK, "status": "completed", "conclusion": "failure", "id": 1, "app": {"id": 7}}
    )
    proc, calls, sleeps = _run_strict(tmp_path, listing + "\n")
    assert (proc.returncode, proc.stdout, calls, sleeps) == (
        1,
        f"{_MISS}{_CHECK} is completed failure\n",
        [_COUNTED],
        [],
    ), proc.stderr


@bash_only
def test_a_failed_strict_scan_fails_the_step(tmp_path):
    """No degrade: a failed listing proves nothing. Mutation: wrap the strict scan in the
    non-strict `if ! ...; then echo ::warning::...; fi` -- the warning and a notice reach
    stdout, red."""
    proc, calls, sleeps = _run_strict(tmp_path, _SCAN_LISTING, checks_rc=1)
    assert (proc.returncode, proc.stdout, calls, sleeps) == (1, "", [_COUNTED], [])
