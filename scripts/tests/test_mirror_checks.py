"""`scripts/mirror-checks` and the summary step that runs it.

Three of these carry the weight. The suite listing: a run whose own check suite could not be
identified or listed must mirror nothing, and the commit's listing would copy other runs' checks
onto the pull request head. The two row filters: `completed` excludes this job's own
still-running check, and the `shipmate / plan / ` prefix excludes the entry workflow's sibling jobs,
which complete as `skipped` in this same suite. And the fixed
output text: the plan output is author-controlled, so no cell summary or plan text may reach the
mirrored check.

The step-order guard compares the action's whole step-name list against a hand-written constant.
The mirror running before `Build comment + gate state` is the only thing making the plan
comment's per-cell links resolve under a dispatch, and nothing else in the suite would notice it
moving.
"""

import itertools
import json
import os

import _shipmate
import pytest
from _loader import (
    action_steps,
    action_yaml,
    bash_only,
    load_script,
    run_step,
    step_by,
)

mc = load_script("mirror-checks")

HEAD = "a" * 40
RUN_COMMIT = "b" * 40
SUITE = 4242

#: Hand-written, never read back from the module: the whole `output` mapping every mirrored body
#: must carry, whatever the source check said.
EXPECTED_OUTPUT = {
    "title": "planned on demand",
    "summary": (
        "Mirrored onto this commit from this plan run's own check, which is attached to the "
        "ref the run was dispatched on. Follow the link for the plan output."
    ),
}


_IDS = itertools.count(1)


def _check(name, **over):
    check = {
        "id": next(_IDS),
        "name": name,
        "status": "completed",
        "conclusion": "success",
        "head_sha": RUN_COMMIT,
        "html_url": f"https://github.test/runs/{name.rsplit(' / ', 1)[-1]}",
        "output": {"title": "5 to add", "summary": "plan text a pull request author wrote"},
    }
    check.update(over)
    return check


def test_only_completed_checks_are_mirrored():
    """Mutation: drop the `completed` filter -- the running and the queued check are mirrored."""
    checks = [
        _check("shipmate / plan / facts"),
        _check("shipmate / plan / dev-eu / dns"),
        _check("shipmate / plan / summary", status="in_progress", conclusion=None),
        _check("shipmate / plan / queued cell", status="queued", conclusion=None),
    ]
    got = [b["name"] for b in mc.bodies(checks, HEAD)]
    assert got == ["shipmate / plan / facts", "shipmate / plan / dev-eu / dns"]


@pytest.mark.parametrize("step", [1, -1], ids=["oldest-first", "newest-first"])
def test_a_re_run_cell_is_mirrored_once_from_its_newest_check(step):
    """Mutations: drop the `newest` filter -- two bodies; keep the first or the last listed --
    one order red."""
    name = "shipmate / plan / dev-eu / dns"
    checks = [_check(name, conclusion="failure"), _check(name)]
    assert [b["conclusion"] for b in mc.bodies(checks[::step], HEAD)] == ["success"]


def test_the_progress_job_is_not_mirrored():
    """`progress` may fail under `continue-on-error`, and a mirrored copy would show a red plan
    check on the head. Exact name only. Mutations: mirror it -- red; match a prefix --
    `shipmate / plan / progress-report` is dropped."""
    checks = [
        _check("shipmate / plan / progress", conclusion="failure"),
        _check("shipmate / plan / progress-report"),
    ]
    assert [b["name"] for b in mc.bodies(checks, HEAD)] == ["shipmate / plan / progress-report"]


def test_only_the_engine_cell_checks_are_mirrored():
    """A dispatched plan's suite holds the callee's cell checks AND the skipped route jobs of
    `entry.yml`. Only the first belong on the pull-request head: a grey `apply` there says an
    apply was skipped for this commit, and a grey `post-merge` names a run that happens only on
    the default branch; neither is what the reviewer is asked to read.

    Mutation: drop the prefix filter from `bodies`, and the five skipped router rows below are
    mirrored too.
    """
    checks = [
        _check("shipmate / plan / dev-eu / stacks/network"),
        _check("shipmate / comment", conclusion="skipped"),
        _check("shipmate / post-merge", conclusion="skipped"),
        _check("shipmate / apply", conclusion="skipped"),
        _check("shipmate / unlock", conclusion="skipped"),
        _check("shipmate / release", conclusion="skipped"),
    ]
    got = [b["name"] for b in mc.bodies(checks, HEAD)]
    assert got == ["shipmate / plan / dev-eu / stacks/network"], (
        f"only the engine's own cell checks belong on the head: {got}"
    )


@pytest.mark.parametrize("suite_id", ["", None, "abc", "12a", " 12", "1.0", "-1", "42\n"])
def test_an_unidentified_suite_refuses_before_the_listing(monkeypatch, suite_id):
    """Mutation: drop the `_DECIMAL` check -- the listing is read."""
    monkeypatch.setattr(mc, "_pages", lambda *a, **k: pytest.fail("listed"))
    # `match`, so a refusal raised later for an unrelated reason cannot stand in for this one.
    with pytest.raises(SystemExit, match="check suite could not be identified"):
        mc.suite_checks("acme/consumer", suite_id)


def test_every_body_targets_the_head_not_the_runs_own_commit():
    bodies = mc.bodies(
        [_check("shipmate / plan / dev-eu / dns"), _check("shipmate / plan / dev-eu / app")], HEAD
    )
    assert [b["head_sha"] for b in bodies] == [HEAD, HEAD]


def test_a_conclusion_the_create_endpoint_rejects_becomes_neutral():
    """`stale` is answered by the listing and refused on create. An accepted conclusion must
    still come through unchanged, or every mirrored row reads neutral."""
    bodies = mc.bodies(
        [
            _check("shipmate / plan / stale one", conclusion="stale"),
            _check("shipmate / plan / none at all", conclusion=None),
            _check("shipmate / plan / failed one", conclusion="failure"),
        ],
        HEAD,
    )
    assert [b["conclusion"] for b in bodies] == ["neutral", "neutral", "failure"]
    assert [b["status"] for b in bodies] == ["completed", "completed", "completed"]


def test_the_output_text_is_fixed_and_carries_no_plan_text():
    """The whole mapping against a hand-written constant: the source check's own title and
    summary are author-controlled, and the mirrored check must not become a second rendering
    surface for them."""
    bodies = mc.bodies([_check("shipmate / plan / dev-eu / dns")], HEAD)
    assert [b["output"] for b in bodies] == [EXPECTED_OUTPUT]


def test_details_url_is_the_source_check_and_absent_when_it_has_none():
    """Absent, not empty: `POST /check-runs` takes `details_url` as a URL, and an empty string is
    not one."""
    bodies = mc.bodies(
        [
            _check("shipmate / plan / linked"),
            _check("shipmate / plan / unlinked", html_url=None),
            _check("shipmate / plan / blank", html_url=""),
        ],
        HEAD,
    )
    assert [b.get("details_url") for b in bodies] == ["https://github.test/runs/linked", None, None]
    assert "details_url" not in bodies[1] and "details_url" not in bodies[2]


def _run_main(monkeypatch, capsys, checks):
    monkeypatch.setenv("GITHUB_REPOSITORY", "acme/consumer")
    monkeypatch.setenv("GITHUB_RUN_ID", "77")
    monkeypatch.setenv("SHIPMATE_HEAD_SHA", HEAD)
    answers = {
        "repos/acme/consumer/actions/runs/77": {"check_suite_id": SUITE},
        "repos/acme/consumer/check-suites/4242/check-runs?filter=all&per_page=100&page=1": {
            "check_runs": checks
        },
    }
    monkeypatch.setattr(mc, "gh_json", lambda path: answers[path])
    monkeypatch.setattr(_shipmate, "gh_json", lambda path, run: answers[path])
    mc.main()
    return capsys.readouterr()


def test_a_mirror_that_copied_nothing_says_so(monkeypatch, capsys):
    """Silence here means the reviewer sees no per-cell checks and nothing anywhere says why."""
    out = _run_main(monkeypatch, capsys, [])
    assert out.out == ""
    assert out.err.startswith("::warning::no `shipmate / plan / ` check completed")


def test_main_emits_one_json_body_per_check_of_the_runs_own_suite(monkeypatch, capsys):
    """The fake answers only the run and its suite's listing. Mutations: list
    `commits/<sha>/check-runs` -- KeyError; drop `filter=all` -- KeyError."""
    out = _run_main(monkeypatch, capsys, [_check("shipmate / plan / dev-eu / dns")])
    assert [json.loads(line)["name"] for line in out.out.splitlines()] == [
        "shipmate / plan / dev-eu / dns"
    ]
    assert out.err == ""


def test_a_suite_of_many_attempts_is_listed_whole(monkeypatch):
    """Re-runs of a 256-cell plan pass 1,000 check runs. Mutation: drop `max_pages` -- the
    listing stops at 10 pages and exits."""
    rows = [_check(f"shipmate / plan / dev-eu / s{i}") for i in range(1001)]

    def page(path, run):
        n = int(path.rsplit("=", 1)[1])
        return {"check_runs": rows[(n - 1) * 100 : n * 100]}

    monkeypatch.setattr(_shipmate, "gh_json", page)
    assert mc.suite_checks("acme/consumer", SUITE) == rows


def test_a_failed_listing_mirrors_nothing(monkeypatch, capsys):
    """Exit 1 lets the step's warning name what the reviewer misses, under `_pages`' cause.
    Mutation: return `checks or []` -- no exit, and the run reads as one with no plan check."""
    with pytest.raises(SystemExit) as exc:
        _run_main(monkeypatch, capsys, None)
    out = capsys.readouterr()
    assert (exc.value.code, out.out) == (1, "")
    assert out.err == (
        "::warning::page 1 of repos/acme/consumer/check-suites/4242/check-runs?filter=all is "
        "malformed\n"
    )


#: Hand-written, in order. `Create apply checks` follows the comment, so a failed comment write
#: publishes no apply check. Mutation: move `Create apply checks` back above the mirror.
EXPECTED_STEP_NAMES = [
    "Verify the App key arrived",
    "Mint App installation token",
    "Hold the gate while apply checks publish",
    "Mirror this run's per-cell plan checks onto the head",
    "$/actions/plan-doctor",
    "Mark cells another pull request holds",
    "Build comment + gate state",
    "Decide gate state and comment mode",
    "Wait for the cell jobs to end",
    "Say that the run stopped before it published",
    "Write the plan comment",
    "Create apply checks (pending / no-changes)",
    "Create/refresh gate",
    "Decide whether to re-run the superseded autoplan",
    "Mint the autoplan re-run token",
    "Re-run the superseded autoplan's failed jobs",
    "Check whether the live head needs a plan",
    "Mint the plan dispatch token",
    "Dispatch a plan of the live head",
    "Decide whether to dispatch an auto apply",
    "Dispatch an auto apply",
    "Decide the plan run check's conclusion",
]


def test_the_mirror_step_runs_before_the_comment_is_built():
    assert [s.get("name") or s["uses"] for s in action_steps("summary")] == EXPECTED_STEP_NAMES


_MIRROR = "Mirror this run's per-cell plan checks onto the head"


def test_the_mirror_runs_only_for_an_on_demand_plan():
    """Unconditional would put a second producer behind every plan check name on a pull-request
    run, where those checks are already on the head. A superseded run mirrors nothing,
    and one started early writes only the publish hold before the cells end. Mutations: drop
    `inputs.on-demand == 'true' &&` or `inputs.early != 'true' &&` -> red."""
    assert step_by("summary", name=_MIRROR)["if"] == (
        "${{ inputs.on-demand == 'true' && inputs.early != 'true' && "
        "steps.hold.outputs.superseded != 'true' }}"
    )


def test_the_action_declares_the_on_demand_input_it_decides_on():
    """An undeclared action input is merely ignored with a warning, so the step's `if:` would
    read empty on every run and the mirror would never fire."""
    declared = action_yaml("summary")["inputs"]["on-demand"]
    assert (declared["required"], declared["default"]) == (False, "")


#: Answers each POST `gh` call, recording every body it was handed and refusing the first, with
#: a CRLF-ended `HTTP 422` line and a CR-ended `$FAKE_POST_STDERR` on stderr when that is set.
#: The bare CR is what `$(<file)` leaves of a final CRLF on Linux; Git for Windows' bash drops both.
#: `python3` stands in for mirror-checks and returns `$FAKE_RC`. Bash resolves a function before
#: searching PATH, so this needs no fake executables.
_GH_STUB = """
gh() {
  case "$*" in
    *"/check-runs"*) body=$(cat)
      printf '%s\\n' "$body" >> "$POSTED"
      case "$body" in *'first cell'*|*'50%0A cell'*)
        if [ -n "${FAKE_POST_STDERR:-}" ]; then
          printf 'HTTP 422: Validation Failed\\r\\n%s\\r' "$FAKE_POST_STDERR" >&2
        fi
        return 1 ;;
      esac ;;
    *) printf 'unexpected gh call: %s\\n' "$*" >&2 ; return 1 ;;
  esac
}
python3() {
  if [ "$*" != "$GITHUB_ACTION_PATH/../../scripts/mirror-checks" ]; then
    printf 'unexpected python3 call: %s\\n' "$*" >&2 ; return 1
  fi
  printf '%s\\n' "$FAKE_BODIES"
  return "${FAKE_RC:-0}"
}
"""


def _run_mirror(tmp_path, names, **extra):
    """Run the Mirror step under `_GH_STUB` with one fake body per check name in `names` and
    `extra` added to its env; return (process, posted file)."""
    posted = tmp_path / "posted"
    proc = run_step(
        tmp_path,
        _GH_STUB + step_by("summary", name=_MIRROR)["run"],
        {
            **os.environ,
            "GH_TOKEN": "x",
            "GITHUB_REPOSITORY": "acme/demo",
            "GITHUB_ACTION_PATH": str(tmp_path),
            "SHIPMATE_HEAD_SHA": HEAD,
            "FAKE_BODIES": "\n".join(json.dumps({"name": n, "head_sha": HEAD}) for n in names),
            "POSTED": str(posted),
            **extra,
        },
    )
    return proc, posted


@bash_only
def test_a_failed_post_still_attempts_the_rest_and_names_what_it_lost(tmp_path):
    """The listing is unordered, so abandoning the remaining bodies drops an arbitrary suffix of
    them, which can be exactly the failed cell the mirror exists to put on the pull request. The
    step still exits 0, and an empty gh stderr adds no cause to the warning. Mutation: append
    `: $(esc "$err")` unconditionally -> the warning ends with `: `."""
    proc, posted = _run_mirror(tmp_path, ("first cell", "second"))
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    attempted = [json.loads(line)["name"] for line in posted.read_text().splitlines()]
    assert attempted == ["first cell", "second"], f"stdout={proc.stdout!r}"
    assert (proc.stdout, proc.stderr) == (
        (
            '::warning::could not mirror the check "first cell" onto the pull request head; the '
            "pull request shows only some of this run's plan checks\n"
        ),
        "",
    )


@bash_only
def test_a_failed_post_names_gh_s_error_in_one_escaped_warning(tmp_path):
    """gh's stderr is captured, not logged, and joins the check name in one warning, both escaped
    as `command_data` escapes, so no line of either starts a workflow command and a literal
    `%0A` is not decoded. Mutations: drop `2>mirror.err` -> reading the missing file ends the
    step; drop the LF, CR or `%` substitution, or move the `%` one last -> red; skip `esc` on
    the name -> red; drop the trailing-CR strip -> the warning ends `%0D`; replace `continue`
    with `exit 0` -> the second body is not attempted."""
    proc, posted = _run_mirror(
        tmp_path,
        ("50%0A cell", "second"),
        FAKE_POST_STDERR="::warning::injected\nretry 100%0A later",
    )
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    attempted = [json.loads(line)["name"] for line in posted.read_text().splitlines()]
    assert attempted == ["50%0A cell", "second"], f"stdout={proc.stdout!r}"
    assert (proc.stdout, proc.stderr) == (
        (
            '::warning::could not mirror the check "50%250A cell" onto the pull request head; the '
            "pull request shows only some of this run's plan checks: HTTP 422: Validation Failed"
            "%0D%0A::warning::injected%0Aretry 100%250A later\n"
        ),
        "",
    )


@bash_only
def test_a_failed_mirror_checks_warns_and_mirrors_nothing(tmp_path):
    """Reviewer-facing only, so a failure degrades rather than failing the job before
    `Create/refresh gate`. Mutation: drop the `if !` around the call -> `set -e` ends the step
    with exit 1."""
    proc, posted = _run_mirror(tmp_path, ("first cell",), FAKE_RC="1")
    assert (proc.returncode, proc.stdout, proc.stderr, posted.exists()) == (
        0,
        (
            "::warning::could not build the mirrored per-cell checks; the pull request shows none "
            "for this run\n"
        ),
        "",
        False,
    )
