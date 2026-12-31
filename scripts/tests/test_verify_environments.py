"""`scripts/verify-environments` and the action step that runs it.

The check is fail-closed by design. The refusals that would otherwise land fail-open each have
their own test:

- a binding no environment satisfies fails the run, naming every missing one;
- a listing the script could not read fails the run, naming the cause and the command that starts
  a new run;
- a listing whose `total_count` exceeds what was read fails the run;
- a binding whose environment has no deployment branch policy fails the run, naming every one;
- a binding whose policy is not a custom policy fails the run, naming every one.

The bash tests execute the real, unmodified action step with a recording `gh` stub and a `python3`
shim first on PATH, so the whole chain -- listing, refusal text, exit status -- is what ships.
"""

import json
import os
import subprocess

import pytest
from _loader import (
    ACTIONS,
    API_VERSION_ARGS,
    _run_with_gh,
    action_steps,
    action_yaml,
    bash_only,
    load_script,
    step_by,
)

vf = load_script("verify-environments")


WAVES = {
    "L0-W0": [{"stack": "app", "environment": "dev-eu", "env_binding": "dev-eu-apply"}],
    "L0-W1": [],
}


#: The policy `scripts/onboard` sets on every apply and shared environment.
CUSTOM = {"protected_branches": False, "custom_branch_policies": True}
PROTECTED = {"protected_branches": True, "custom_branch_policies": False}


def _listing(names, total=None, policies=None):
    """Each environment carries `CUSTOM` unless `policies` names another (None: no policy)."""
    policies = policies or {}
    return {
        "total_count": len(names) if total is None else total,
        "environments": [
            {"name": n, "deployment_branch_policy": policies.get(n, CUSTOM)} for n in names
        ],
    }


def test_bindings_are_the_distinct_env_bindings_detect_resolved():
    """`prod` is a shared environment, so its binding is the bare name; the script must take
    that from the cell, not recompute `<env>-apply`."""
    waves = {
        "L0-W0": [
            {"stack": "a", "environment": "dev-eu", "env_binding": "dev-eu-apply"},
            {"stack": "b", "environment": "dev-eu", "env_binding": "dev-eu-apply"},
        ],
        "L0-W1": [{"stack": "a", "environment": "prod", "env_binding": "prod"}],
        "L0-W2": None,
    }
    assert vf.required_bindings(waves) == ["dev-eu-apply", "prod"]


def test_a_payload_with_no_cell_is_refused_rather_than_passed():
    """Mutation: say `this workflow is only called when there is work to apply` -- red."""
    with pytest.raises(SystemExit) as exc:
        vf.required_bindings({"L0-W0": [], "L0-W1": None})
    assert str(exc.value) == (
        "::error::the wave matrices carry no cell, so no environment could be checked; this check "
        "is only called when there is a cell to run, so this is a malformed hand-off rather than "
        "an empty run."
    )


def test_a_listing_without_a_total_count_is_not_taken_as_complete():
    # Absence-means-complete would be fail-open. The KeyError propagates and fails the step,
    # which is the direction this guard exists to hold.
    with pytest.raises(KeyError):
        vf.existing_names({"environments": [{"name": "dev-eu-apply"}]})


def test_a_complete_listing_yields_each_name_with_its_policy():
    """An environment the listing shows with no policy key reads as having no policy.

    Mutation: read `e["deployment_branch_policy"]` (KeyError on `prod`)."""
    listing = _listing(["dev-eu-plan", "dev-eu-apply", "prod"], policies={"dev-eu-plan": None})
    del listing["environments"][2]["deployment_branch_policy"]
    assert vf.existing_names(listing) == {
        "dev-eu-plan": None,
        "dev-eu-apply": {"protected_branches": False, "custom_branch_policies": True},
        "prod": None,
    }


#: Prints `$FAKE_LISTING`, or with `$FAKE_GH_STDERR` set prints that to stderr and exits 1. It
#: records each call's argv as `_loader.read_calls` reads it.
_GH = """\
printf '%s\\n' "$@" -- >> "$CALLS"
if [ -n "$FAKE_GH_STDERR" ]; then
  printf '%s\\n' "$FAKE_GH_STDERR" >&2
  exit 1
fi
printf '%s' "$FAKE_LISTING"
"""

#: The one `gh` call the step makes, hand-written.
_LIST_CALL = ["api", "repos/acme/demo/environments?per_page=100", *API_VERSION_ARGS]


def _step_calls(tmp_path, listing, waves_json, gh_stderr="", key="", bindings="", stage=""):
    """Run the action's step; return (process, the argv after `gh` of each call)."""
    env = {
        **os.environ,
        "GH_TOKEN": "x",
        "GITHUB_REPOSITORY": "acme/demo",
        "GITHUB_ACTION_PATH": str(ACTIONS / "verify-environments"),
        "GITHUB_OUTPUT": str(tmp_path / "github_output"),
        "SHIPMATE_WAVES_JSON": waves_json,
        "SHIPMATE_STAGE_KEY": key,
        "SHIPMATE_STAGE": stage,
        "SHIPMATE_BINDINGS": bindings,
    }
    fake = {"FAKE_LISTING": json.dumps(listing), "FAKE_GH_STDERR": gh_stderr}
    run = step_by("verify-environments", id="verify")["run"]
    return _run_with_gh(tmp_path, run, env, _GH, fake)


def _run_step(tmp_path, listing, waves_json, **kwargs):
    """`_step_calls`'s process alone."""
    return _step_calls(tmp_path, listing, waves_json, **kwargs)[0]


def _written(tmp_path):
    """The step's `GITHUB_OUTPUT`, empty when it wrote none."""
    path = tmp_path / "github_output"
    return path.read_text(encoding="utf-8") if path.exists() else ""


def test_the_action_runs_the_script_as_its_one_unconditional_step():
    """`_step_calls` builds its own environment, so only this compare sees a skipped step or a
    lost variable. Mutations: add `if: false`; drop `GH_TOKEN`; drop `SHIPMATE_STAGE` -- each
    red."""
    assert action_steps("verify-environments") == [
        {
            "name": "Verify the environments exist and carry a custom branch policy",
            "id": "verify",
            "shell": "bash",
            "env": {
                "GH_TOKEN": "${{ github.token }}",
                "SHIPMATE_WAVES_JSON": "${{ inputs.waves-json }}",
                "SHIPMATE_STAGE_KEY": "${{ inputs.key }}",
                "SHIPMATE_STAGE": "${{ inputs.stage }}",
                "SHIPMATE_BINDINGS": "${{ inputs.bindings }}",
            },
            "run": 'python3 "$GITHUB_ACTION_PATH/../../scripts/verify-environments"',
        }
    ]


@bash_only
def test_an_existing_apply_environment_passes_on_one_listing_call(tmp_path):
    """Mutations: drop `?per_page=100` from the path; call the listing twice -- each red."""
    listing = _listing(["dev-eu-plan", "dev-eu-apply"])
    proc, calls = _step_calls(tmp_path, listing, json.dumps(WAVES))
    assert (proc.returncode, proc.stdout, proc.stderr, _written(tmp_path)) == (
        0,
        "::notice::environments verified: dev-eu-apply\n",
        "",
        "",
    )
    assert calls == [_LIST_CALL]


def _missing(names):
    """The refusal for missing environments `names`, hand-written."""
    return (
        f"this run would bind GitHub Environment(s) that do not exist: {names}. GitHub "
        "creates a missing environment on demand with no reviewers, no wait timer and no "
        "deployment branch policy, so the run would proceed outside every control that "
        "environment is meant to carry. Two ways to fix it: create each environment named "
        "above, or correct the environment's entry in `.github/shipmate-config.yml` so the "
        "run binds the environments you did create (`split: false` binds the bare <env>, "
        "anything else binds <env>-apply). Either way, the bound environment needs a custom "
        "deployment branch policy."
    )


@bash_only
def test_a_missing_environment_fails_the_run_naming_every_one_and_both_fixes(tmp_path):
    """The text is also the step's `refusal` output, which `lock` folds into its own. Mutation:
    drop `refusal_output=True` from the script's `run_annotated` -> no output written."""
    waves = {
        "L0-W0": [
            {"stack": "a", "environment": "dev-eu", "env_binding": "dev-eu-apply"},
            {"stack": "b", "environment": "prod", "env_binding": "prod-apply"},
        ]
    }
    proc = _run_step(tmp_path, _listing(["dev-eu-plan"]), json.dumps(waves))
    assert proc.returncode != 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert proc.stderr == f"::error::{_missing('dev-eu-apply, prod-apply')}\n"
    assert _written(tmp_path) == f"refusal={_missing('dev-eu-apply, prod-apply')}\n"


#: `_shipmate.run`'s failure text ahead of `gh`'s stderr, on one line.
_GH_FAILED = "command failed (1): gh api repos/acme/demo/environments?per_page=100 | "


def _unlisted(cause):
    """The refusal for a listing that could not be read because of `cause`, hand-written."""
    return (
        "could not list this repository's GitHub Environments, so the environment check did not "
        f"run; refusing to continue: {cause}. When a transient failure (a 5xx, a rate limit) has "
        "passed, comment the same command again; after an automatic apply, comment `shipmate "
        "apply`, which can also apply other environments' pending cells. A re-run of an apply "
        "applies nothing. A persistent 403 that is no rate limit means the token cannot read "
        "environments."
    )


@bash_only
def test_a_failed_listing_fails_the_run_naming_githubs_error(tmp_path):
    """A 4xx is not retried. Mutations: drop the cause from the refusal; drop
    `refusal_output=True` -- each red."""
    stderr = "gh: Resource not accessible by integration (HTTP 403)"
    proc, calls = _step_calls(tmp_path, _listing([]), json.dumps(WAVES), gh_stderr=stderr)
    _assert_refused(proc, tmp_path, _unlisted(_GH_FAILED + stderr))
    assert (proc.stdout, calls) == ("", [_LIST_CALL])


@bash_only
def test_a_failed_listings_cause_starts_no_workflow_command(tmp_path):
    """Mutation: drop `one_line` -- the second line prints as its own annotation, red."""
    proc = _run_step(tmp_path, _listing([]), json.dumps(WAVES), gh_stderr="gh: a\n::error::x")
    _assert_refused(proc, tmp_path, _unlisted(f"{_GH_FAILED}gh: a | ::error::x"))


_BAD_GATEWAY = (
    "::error::command failed (1): gh api repos/acme/demo/environments?per_page=100\n"
    "gh: Bad Gateway (HTTP 502)"
)


def _main_env(monkeypatch):
    """Set `main`'s environment over `WAVES`."""
    monkeypatch.setenv("GITHUB_REPOSITORY", "acme/demo")
    monkeypatch.setenv("SHIPMATE_WAVES_JSON", json.dumps(WAVES))
    for name in ("SHIPMATE_BINDINGS", "SHIPMATE_STAGE_KEY", "SHIPMATE_STAGE"):
        monkeypatch.setenv(name, "")


def _main_with_listings(monkeypatch, *answers):
    """Set `main`'s environment and answer its `gh` calls with `answers` in turn, raising an
    `::error::` text; return the calls."""
    _main_env(monkeypatch)
    calls, left = [], list(answers)

    def run(args, stdin=None):
        calls.append(args)
        answer = left.pop(0)
        if answer.startswith("::error::"):
            raise SystemExit(answer)
        return answer

    monkeypatch.setattr("_shipmate._run", run)
    return calls


def test_a_transient_listing_failure_is_retried_twice(monkeypatch, sleeps, capsys):
    """Mutation: pass `retry=False` to `gh_json` -- the first 502 refuses, red."""
    listing = json.dumps(_listing(["dev-eu-apply"]))
    calls = _main_with_listings(monkeypatch, _BAD_GATEWAY, _BAD_GATEWAY, listing)
    vf.main()
    assert capsys.readouterr().out == "::notice::environments verified: dev-eu-apply\n"
    assert (calls, sleeps) == (
        [["gh", "api", "repos/acme/demo/environments?per_page=100"]] * 3,
        [2, 5],
    )


def test_a_listing_that_keeps_failing_refuses_after_two_retries(monkeypatch, sleeps):
    """Mutation: pass `retry=False` to `gh_json` -- one call, red."""
    calls = _main_with_listings(monkeypatch, *[_BAD_GATEWAY] * 3)
    with pytest.raises(SystemExit) as exc:
        vf.main()
    assert str(exc.value) == f"::error::{_unlisted(_GH_FAILED + 'gh: Bad Gateway (HTTP 502)')}"
    assert (len(calls), sleeps) == (3, [2, 5])


@pytest.mark.parametrize(
    ("stdout", "cause"),
    [
        (None, "[Errno 2] No such file or directory: 'gh'"),
        (b"<html>", "Expecting value: line 1 column 1 (char 0)"),
    ],
    ids=["gh-cannot-start", "not-json"],
)
def test_a_listing_with_no_readable_answer_refuses(monkeypatch, tmp_path, capsys, stdout, cause):
    """`stdout` is what `gh` prints, None when it cannot start. Mutation: narrow the `except` to
    `SystemExit` -- the exception escapes, both red."""

    def run(args, **_):
        if stdout is None:
            raise FileNotFoundError(2, "No such file or directory", "gh")
        return subprocess.CompletedProcess(args, 0, stdout, b"")

    _main_env(monkeypatch)
    monkeypatch.setattr("subprocess.run", run)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "github_output"))
    with pytest.raises(SystemExit) as exc:
        vf.run_annotated(vf.main, refusal_output=True)
    assert (exc.value.code, capsys.readouterr(), _written(tmp_path)) == (
        1,
        ("", f"::error::{_unlisted(cause)}\n"),
        f"refusal={_unlisted(cause)}\n",
    )


@bash_only
def test_a_truncated_listing_fails_the_run_through_the_step(tmp_path):
    """Mutation: say `the apply-path pre-flight cannot tell` -- red."""
    proc = _run_step(tmp_path, _listing(["dev-eu-apply"], total=200), json.dumps(WAVES))
    _assert_refused(
        proc,
        tmp_path,
        "the environments listing is truncated (200 environments, 1 read), so the check cannot "
        "tell a missing environment from an unread one; refusing to continue.",
    )


@bash_only
def test_unparseable_waves_json_fails_the_run(tmp_path):
    proc = _run_step(tmp_path, _listing(["dev-eu-apply"]), "not json")
    _assert_refused(
        proc,
        tmp_path,
        "the wave matrices did not parse as JSON (Expecting value: line 1 column 1 (char 0)), so "
        "no environment could be checked; refusing to continue.",
    )


@bash_only
def test_a_binding_list_that_is_not_json_refuses_before_the_listing(tmp_path):
    """Mutations: ask for the listing before reading the bindings -- one call, red; say
    `refusing to apply` -- red."""
    proc, calls = _step_calls(tmp_path, _listing(["dev-eu-apply"]), "", bindings="{")
    _assert_refused(
        proc,
        tmp_path,
        "the binding list did not parse as JSON (Expecting property name enclosed in double "
        "quotes: line 1 column 2 (char 1)), so no environment could be checked; refusing to "
        "continue.",
    )
    assert calls == []


@bash_only
def test_a_shared_env_is_satisfied_by_the_bare_environment(tmp_path):
    # The other half of the branch: with dev-eu shared, `dev-eu-apply` need not exist and
    # `dev-eu` must.
    waves = {"L0-W0": [{"stack": "app", "environment": "dev-eu", "env_binding": "dev-eu"}]}
    proc = _run_step(tmp_path, _listing(["dev-eu"]), json.dumps(waves))
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"


def _no_policy(names):
    """The refusal for bindings `names` (rendered) with no deployment branch policy,
    hand-written."""
    return (
        f"GitHub Environment(s) {names} have no deployment branch policy, so a workflow on any "
        "branch can bind them and reach their secrets and OIDC role. Run `scripts/onboard` "
        "(docs/getting-started.md), which scopes each apply environment to the default branch, "
        "or set the policy in the environment's settings."
    )


NO_POLICY_REASON = f"::error::{_no_policy('`dev-eu-apply`, `prod`')}\n"


def _non_custom(names):
    """The refusal for bindings `names` (rendered) whose policy is not a custom policy,
    hand-written."""
    return (
        f"GitHub Environment(s) {names} have a deployment branch policy that is not a custom "
        "policy. On a repository that protects its default branch with a ruleset only, a "
        "protected-branches policy admits a branch no rule covers, so a workflow on any branch "
        "could bind them and reach their secrets and OIDC role. Run `scripts/onboard` "
        "(docs/getting-started.md), which replaces the policy with a custom one naming the "
        "default branch, or switch the environment to selected branches naming the default "
        "branch in its settings."
    )


def _assert_refused(proc, tmp_path, refusal):
    """The step failed with `refusal` alone on stderr and as its `refusal` output."""
    assert (proc.returncode, proc.stderr, _written(tmp_path)) == (
        1,
        f"::error::{refusal}\n",
        f"refusal={refusal}\n",
    ), proc.stdout


POLICY_WAVES = {
    "L0-W0": [
        {"stack": "a", "environment": "dev-eu", "env_binding": "dev-eu-apply"},
        {"stack": "b", "environment": "prod", "env_binding": "prod"},
        {"stack": "c", "environment": "stg", "env_binding": "stg-apply"},
    ]
}


@bash_only
def test_a_binding_with_no_branch_policy_fails_the_run_naming_every_one(tmp_path):
    """A plan environment with no policy is not a binding here, so it is not named.

    Mutation: delete the `is None` refusal in `verify` -- the non-custom refusal names them
    instead, red."""
    listing = _listing(
        ["dev-eu-plan", "dev-eu-apply", "prod", "stg-apply"],
        policies={"dev-eu-plan": None, "dev-eu-apply": None, "prod": None},
    )
    proc = _run_step(tmp_path, listing, json.dumps(POLICY_WAVES))
    assert proc.returncode != 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert proc.stderr == NO_POLICY_REASON


@bash_only
def test_a_custom_policy_passes(tmp_path):
    """Mutation: refuse a custom policy (`if custom_branch_policy(...)` in `verify`) -- red."""
    listing = _listing(["dev-eu-apply", "prod", "stg-apply"])
    proc = _run_step(tmp_path, listing, json.dumps(POLICY_WAVES))
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert proc.stdout == ("::notice::environments verified: dev-eu-apply, prod, stg-apply\n")


@bash_only
def test_a_protected_branches_policy_fails_the_run_naming_every_one(tmp_path):
    """Cells and listing are both out of name order. Mutations: refuse only an `is None` policy
    -- the run passes, red; `required_bindings` keeps cell order -- the names are unsorted,
    red."""
    listing = _listing(
        ["stg-apply", "prod", "dev-eu-apply"],
        policies={name: PROTECTED for name in ("dev-eu-apply", "prod", "stg-apply")},
    )
    waves = {"L0-W0": POLICY_WAVES["L0-W0"][::-1]}
    proc = _run_step(tmp_path, listing, json.dumps(waves))
    _assert_refused(proc, tmp_path, _non_custom("`dev-eu-apply`, `prod`, `stg-apply`"))


@bash_only
@pytest.mark.parametrize(
    "policy",
    [{}, {"protected_branches": True}, {"custom_branch_policies": "true"}, "custom"],
    ids=["empty", "no-custom-key", "string-true", "non-mapping"],
)
def test_a_malformed_policy_fails_the_run_as_not_custom(tmp_path, policy):
    """Mutation: refuse unless `policy.get("custom_branch_policies")` is truthy, in place of the
    predicate -- `string-true` passes, red."""
    listing = _listing(["dev-eu-apply"], policies={"dev-eu-apply": policy})
    proc = _run_step(tmp_path, listing, json.dumps(WAVES))
    _assert_refused(proc, tmp_path, _non_custom("`dev-eu-apply`"))


@bash_only
def test_an_unscoped_binding_is_refused_before_a_non_custom_one(tmp_path):
    """One cause per run: `refusal` carries only the first `::error::` line. Mutation: check
    non-custom before null -- the non-custom refusal names both, red."""
    listing = _listing(["dev-eu-apply", "prod"], policies={"dev-eu-apply": None, "prod": PROTECTED})
    waves = {"L0-W0": POLICY_WAVES["L0-W0"][:2]}
    proc = _run_step(tmp_path, listing, json.dumps(waves))
    _assert_refused(proc, tmp_path, _no_policy("`dev-eu-apply`"))


#: One level: `L0-W0` and `L0-W2` bind custom environments; `L0-W1` binds the shared `prod`,
#: protected-branches.
PROTECTED_STAGES = {
    "L0-W0": [{"stack": "a", "environment": "dev-eu", "env_binding": "dev-eu-apply"}],
    "L0-W1": [{"stack": "b", "environment": "prod", "env_binding": "prod"}],
    "L0-W2": [{"stack": "c", "environment": "stg", "env_binding": "stg-apply"}],
}
PROTECTED_PROD = _listing(["dev-eu-apply", "prod", "stg-apply"], policies={"prod": PROTECTED})


@bash_only
def test_a_levels_first_stage_refuses_a_later_stages_protected_binding(tmp_path):
    """`stage.yml`'s first stage: empty `key`, `stage` the level's first key. Mutation: narrow
    the empty-key path to `SHIPMATE_STAGE` -- the run passes, red."""
    proc = _run_step(tmp_path, PROTECTED_PROD, json.dumps(PROTECTED_STAGES), stage="L0-W0")
    _assert_refused(proc, tmp_path, _non_custom("`prod`"))


@bash_only
def test_a_later_stage_passes_when_the_protected_binding_is_in_another_stage(tmp_path):
    """`stage.yml`'s later stage: `key` and `stage` both its own. Mutation: ignore
    `SHIPMATE_STAGE_KEY` and verify the whole map -- `prod` refuses, red."""
    proc = _run_step(
        tmp_path, PROTECTED_PROD, json.dumps(PROTECTED_STAGES), key="L0-W2", stage="L0-W2"
    )
    assert (proc.returncode, proc.stdout) == (
        0,
        "::notice::environments verified: stg-apply\n",
    ), proc.stderr


@bash_only
def test_a_shared_bare_binding_with_a_protected_policy_refuses(tmp_path):
    """`prod` is shared, so its bare name is the binding; `stage.yml`'s later-stage shape.
    Mutation: check the policy only on `-apply` bindings -- the run passes, red."""
    proc = _run_step(
        tmp_path, PROTECTED_PROD, json.dumps(PROTECTED_STAGES), key="L0-W1", stage="L0-W1"
    )
    _assert_refused(proc, tmp_path, _non_custom("`prod`"))


@bash_only
def test_the_lock_binding_list_refuses_a_protected_binding(tmp_path):
    """`apply-run.yml`'s `lock`: `bindings` alone. Mutation: skip the policy check when
    `SHIPMATE_BINDINGS` is set -- the run passes, red."""
    proc = _run_step(tmp_path, PROTECTED_PROD, "", bindings='["prod", "dev-eu-apply"]')
    _assert_refused(proc, tmp_path, _non_custom("`prod`"))


@bash_only
def test_an_unlock_into_a_protected_binding_refuses_as_an_apply_does(tmp_path):
    """`unlock.yml`'s shape: `{"wave0": <queue>}`, neither stage input. Mutation: skip the policy
    check on the `waves-json` path -- the run passes, red."""
    queue = [{"stack": "a", "environment": "dev-eu", "env_binding": "dev-eu-apply"}]
    listing = _listing(["dev-eu-apply"], policies={"dev-eu-apply": PROTECTED})
    proc = _run_step(tmp_path, listing, json.dumps({"wave0": queue}))
    _assert_refused(proc, tmp_path, _non_custom("`dev-eu-apply`"))


@bash_only
def test_a_missing_environment_is_refused_before_an_unscoped_one(tmp_path):
    """Mutation: move the policy refusal above the missing-environment refusal (`prod` raises
    KeyError, so stderr carries a traceback)."""
    listing = _listing(["dev-eu-apply", "stg-apply"], policies={"dev-eu-apply": None})
    proc = _run_step(tmp_path, listing, json.dumps(POLICY_WAVES))
    assert proc.returncode != 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert proc.stderr == f"::error::{_missing('prod')}\n"


def test_the_action_declares_exactly_the_refusal_output():
    """`lock` reads it to tell a pre-flight refusal from a lost runner. Mutation: read `value`
    from `steps.v` -> red."""
    assert action_yaml("verify-environments")["outputs"] == {
        "refusal": {
            "description": (
                "The first error of the `::error::` message that failed the step, without the "
                "prefix, its lines joined into one; empty when the step raised none. Set although "
                "the step fails. Branch-controlled text (it can name an environment), so a reader "
                "passes it through `env:`."
            ),
            "value": "${{ steps.verify.outputs.refusal }}",
        }
    }


#: `L0-W0` binds an existing environment; `L0-W1` binds `prod-apply`, which does not exist.
STAGES = {
    "L0-W0": [{"stack": "a", "environment": "dev-eu", "env_binding": "dev-eu-apply"}],
    "L0-W1": [{"stack": "b", "environment": "prod", "env_binding": "prod-apply"}],
}


@bash_only
def test_a_stage_key_verifies_only_that_stage(tmp_path):
    """Mutation: ignore `SHIPMATE_STAGE_KEY` and verify the whole map -- `prod-apply` refuses,
    red."""
    proc = _run_step(tmp_path, _listing(["dev-eu-apply"]), json.dumps(STAGES), key="L0-W0")
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert proc.stdout == "::notice::environments verified: dev-eu-apply\n"


@bash_only
def test_a_stage_key_refuses_its_own_missing_environment(tmp_path):
    """Mutation: select the first stage whatever the key -- passes, red."""
    proc = _run_step(tmp_path, _listing(["dev-eu-apply"]), json.dumps(STAGES), key="L0-W1")
    assert proc.returncode == 1, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert proc.stderr == f"::error::{_missing('prod-apply')}\n"


@bash_only
def test_a_stage_key_the_map_lacks_refuses(tmp_path):
    """Every binding exists, so only the key refusal fails the step. Mutation: fall back to the
    whole map for a key it lacks -- passes, red."""
    listing = _listing(["dev-eu-apply", "prod-apply"])
    proc = _run_step(tmp_path, listing, json.dumps(STAGES), key="L0-W9")
    assert proc.returncode == 1, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert proc.stderr == (
        "::error::stage `L0-W9` is none of the 2 stages in the wave matrices, so it cannot be "
        "checked alone; refusing to continue.\n"
    )


def test_the_waves_json_input_names_the_projection():
    """Mutation: restore `levels` in the description -- red."""
    assert action_yaml("verify-environments")["inputs"]["waves-json"] == {
        "description": (
            "JSON object mapping each stage key to its cell rows, such as one element of "
            "detect's `projections`. Exactly one of `waves-json` and `bindings` is set, else "
            "the step refuses."
        ),
        "required": False,
        "default": "",
    }


def test_the_key_input_is_declared_exactly():
    """Mutation: default `key` to `L0-W0` -- red."""
    assert action_yaml("verify-environments")["inputs"]["key"] == {
        "description": (
            "One stage key of `waves-json` to verify alone; empty verifies every stage. A key "
            "the map lacks refuses."
        ),
        "required": False,
        "default": "",
    }


@bash_only
def test_a_binding_list_refuses_its_missing_environment(tmp_path):
    """Mutation: `given_bindings` returns `sorted(set(names))[:1]` -- `prod-apply` goes unchecked
    and the run passes, red."""
    proc = _run_step(
        tmp_path, _listing(["dev-eu-apply"]), "", bindings='["prod-apply", "dev-eu-apply"]'
    )
    assert proc.returncode == 1, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert proc.stderr == f"::error::{_missing('prod-apply')}\n"


@bash_only
def test_a_binding_list_of_existing_environments_passes(tmp_path):
    proc = _run_step(
        tmp_path, _listing(["dev-eu-apply", "prod"]), "", bindings='["prod", "dev-eu-apply"]'
    )
    assert (proc.returncode, proc.stdout) == (
        0,
        "::notice::environments verified: dev-eu-apply, prod\n",
    ), proc.stderr


@bash_only
@pytest.mark.parametrize(
    ("waves_json", "bindings", "got"),
    [(json.dumps(WAVES), '["dev-eu-apply"]', "both"), ("", "", "neither")],
    ids=["both", "neither"],
)
def test_exactly_one_of_waves_json_and_bindings_is_set(tmp_path, waves_json, bindings, got):
    """Mutation: delete the exactly-one refusal in `selected_bindings` -- both passes on the
    binding list, neither refuses with the JSON parse error: red."""
    listing = _listing(["dev-eu-apply"])
    proc = _run_step(tmp_path, listing, waves_json, bindings=bindings)
    assert proc.returncode == 1, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert proc.stderr == (
        "::error::the pre-flight takes exactly one of the wave matrices and the binding list, "
        f"and got {got}; this is a malformed hand-off; refusing to continue.\n"
    )


@bash_only
@pytest.mark.parametrize(
    "bindings", ["[]", '"dev-eu-apply"', '[""]'], ids=["empty", "string", "blank"]
)
def test_a_binding_list_that_names_no_environment_refuses(tmp_path, bindings):
    """Mutations: drop `and names` from `given_bindings` -- `[]` verifies nothing and passes,
    red; drop `isinstance(names, list)` -- the string is read as its characters and refuses as
    missing environments, red; drop `and n` -- `""` refuses as a missing environment, red."""
    proc = _run_step(tmp_path, _listing(["dev-eu-apply", "", "d", "e", "v"]), "", bindings=bindings)
    assert proc.returncode == 1, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert proc.stderr == (
        "::error::the binding list is not a non-empty JSON list of environment names, so no "
        "environment could be checked; this is a malformed hand-off rather than an empty run; "
        "refusing to continue.\n"
    )


def test_the_bindings_input_is_optional_and_empty_by_default():
    """Mutation: default `bindings` to `[]` -- red."""
    inputs = action_yaml("verify-environments")["inputs"]
    assert (inputs["bindings"]["required"], inputs["bindings"]["default"]) == (False, "")


def _selected(monkeypatch, raw, stage=""):
    """`selected_bindings` over the stage map `raw`, called by `stage`."""
    monkeypatch.setenv("SHIPMATE_WAVES_JSON", raw)
    monkeypatch.setenv("SHIPMATE_BINDINGS", "")
    monkeypatch.setenv("SHIPMATE_STAGE_KEY", "")
    monkeypatch.setenv("SHIPMATE_STAGE", stage)
    return vf.selected_bindings()


#: `L0-W0` holds no cell; `L0-W1` binds `prod-apply`.
_LEVEL = {
    "L0-W0": [],
    "L0-W1": [{"stack": "b", "environment": "prod", "env_binding": "prod-apply"}],
}
_NO_STAGE_MAP = (
    "::error::the wave matrices hold no stage, so no environment could be checked; this is a "
    "malformed hand-off rather than an empty run; refusing to continue."
)


@pytest.mark.parametrize(
    ("raw", "stage", "refusal"),
    [
        (
            "",
            "L0-W0",
            (
                "::error::the pre-flight takes exactly one of the wave matrices and the binding "
                "list, and got neither; this is a malformed hand-off; refusing to continue."
            ),
        ),
        ("{}", "", _NO_STAGE_MAP),
        (
            "{",
            "",
            (
                "::error::the wave matrices did not parse as JSON (Expecting property name "
                "enclosed in double quotes: line 1 column 2 (char 1)), so no environment could be "
                "checked; refusing to continue."
            ),
        ),
        (
            json.dumps(_LEVEL),
            "L0-W9",
            (
                "::error::stage `L0-W9` holds no cell in the wave matrices, so it cannot be "
                "checked; this is a malformed hand-off rather than an empty run; refusing to "
                "continue."
            ),
        ),
        (
            json.dumps(_LEVEL),
            "L0-W0",
            (
                "::error::stage `L0-W0` holds no cell in the wave matrices, so it cannot be "
                "checked; this is a malformed hand-off rather than an empty run; refusing to "
                "continue."
            ),
        ),
    ],
    ids=["empty", "no-stage", "bad-json", "absent-stage", "empty-stage"],
)
def test_a_stage_map_without_the_calling_stage_refuses(monkeypatch, raw, stage, refusal):
    """`empty` is a control: the exactly-one refusal fires before `selected_stage`. Mutations:
    drop `selected_stage`'s `{}` refusal -- `no-stage` refuses as a run with no cell, red; test
    `stage in waves` alone -- `empty-stage` passes, red; read no `SHIPMATE_STAGE` -- both stage
    cases pass, red; drop `subject="environment"` at the `selected_stage` call -- `no-stage` and
    `bad-json` say no cell, red."""
    with pytest.raises(SystemExit) as exc:
        _selected(monkeypatch, raw, stage)
    assert str(exc.value) == refusal


def test_a_projected_row_without_its_binding_refuses(monkeypatch):
    """The row carries `environment`, so a fallback that recomputes `<env>-apply` from it has
    something to compute from. Mutations: `required_bindings` skips a row without `env_binding`
    -- `prod-apply` alone returns, red; read `cell.get("env_binding",
    f"{cell['environment']}-apply")` -- no refusal, red."""
    level = {"L0-W1": [*_LEVEL["L0-W1"], {"stack": "c", "environment": "dev"}]}
    with pytest.raises(SystemExit) as exc:
        _selected(monkeypatch, json.dumps(level), "L0-W1")
    assert str(exc.value) == (
        "::error::a wave matrix cell carries no 'env_binding' key, so the environment it would "
        "bind could not be checked; this is a malformed hand-off rather than an empty run; "
        "refusing to continue."
    )


def test_the_projection_detect_writes_carries_the_binding(monkeypatch):
    """Fed from `waves.stage_outputs`, not a literal row. Mutation: drop `env_binding` from
    `waves.PROJECTED` -- the row refuses, red."""
    wv = load_script("waves")
    cell = {
        "stack": "stacks/dns",
        "environment": "dev",
        "env_binding": "dev-apply",
        "plan_run_id": "7",
        "plan_sha256": "e" * 64,
    }
    tags = {"stacks/dns": ["env/dev"]}
    out = wv.stage_outputs({}, {"stacks/dns": set()}, [cell], tags, wv.cell_levels({}, tags))
    projection = json.loads(out["projections"])[0]
    assert _selected(monkeypatch, projection, "L0-W0") == ["dev-apply"]


def test_the_stage_input_is_declared_exactly():
    """Mutation: default `stage` to `L0-W0` -- red."""
    assert action_yaml("verify-environments")["inputs"]["stage"] == {
        "description": (
            "The calling stage's key; refuses unless `waves-json` holds it with at least one "
            "cell. Empty where no single stage calls (the `lock` job, unlock's pre-flight)."
        ),
        "required": False,
        "default": "",
    }
