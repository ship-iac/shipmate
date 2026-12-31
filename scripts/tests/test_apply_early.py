"""`scripts/apply-early` and `actions/apply-early`: whether an apply's cells may start beside their
stage's `entry` job. Every doubt writes no output, prints one notice and exits 0."""

import json
import os
import subprocess
import threading

import pytest
from _loader import ACTIONS, API_VERSION_ARGS, _run_with_gh, action_yaml, bash_only, load_script

ae = load_script("apply-early")

LISTING = "repos/acme/demo/environments?per_page=100"
NO_RULES = {"total_count": 0, "custom_deployment_protection_rules": []}
#: How the reason starts when Python, not the script, stopped the check.
UNREADABLE = "an input or answer could not be read: "
ONE_RULE = {
    "total_count": 1,
    "custom_deployment_protection_rules": [{"id": 3, "enabled": True, "app": {"slug": "x"}}],
}
CUSTOM = {"protected_branches": False, "custom_branch_policies": True}
BRANCH_RULE = {"id": 1, "type": "branch_policy"}


def _rules_path(quoted):
    return f"repos/acme/demo/environments/{quoted}/deployment_protection_rules"


def _env(name, **changes):
    """One row of the environments listing; a change to `None` drops the key."""
    row = {
        "name": name,
        "deployment_branch_policy": CUSTOM,
        "protection_rules": [BRANCH_RULE],
        **changes,
    }
    return {key: value for key, value in row.items() if value is not None}


def _listed(*rows):
    return {"total_count": len(rows), "environments": list(rows)}


ENVS = [_env("dev-plan"), _env("dev-apply"), _env("prod"), _env("shipmate-engine")]


def _lane(*counts):
    """An element of detect's `lanes`, cut to the key the script reads."""
    return {"counts": list(counts)}


def _level(*bindings):
    """One element of detect's `projections`: the JSON string of one level's stage map."""
    return json.dumps({f"L0-W{n}": [{"env_binding": b}] for n, b in enumerate(bindings)})


class Gh:
    """Answers `gh api` by path. A dict is the JSON answer, bytes the raw one, a string gh's
    stderr of a failed call, None a call that hangs until it is killed."""

    def __init__(self):
        self.now = 100.0
        self.answers = {
            LISTING: _listed(*ENVS),
            _rules_path("dev-apply"): NO_RULES,
            _rules_path("prod"): NO_RULES,
            _rules_path("shipmate-engine"): NO_RULES,
        }
        self.listing_takes = 0
        self.asked = {}
        self.beside = None

    def run(self, args, *, timeout, **_):
        assert args[:2] == ["gh", "api"]
        path = args[2]
        assert path not in self.asked, "a read was retried"
        self.asked[path] = timeout
        if path == LISTING:
            self.now += self.listing_takes
        elif self.beside:
            self.beside.wait(timeout=5)
        answer = self.answers[path]
        if answer is None:
            raise subprocess.TimeoutExpired(args, timeout)
        if isinstance(answer, str):
            return subprocess.CompletedProcess(args, 1, b"", answer.encode())
        raw = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
        return subprocess.CompletedProcess(args, 0, raw, b"")


@pytest.fixture
def gh(monkeypatch):
    fake = Gh()
    monkeypatch.setattr("subprocess.run", fake.run)
    monkeypatch.setattr("_shipmate._clock", lambda: fake.now)
    return fake


@pytest.fixture
def early(gh, monkeypatch, tmp_path, capsys):
    """Runs the script; returns None when it wrote `early=true`, else the notice's reason."""
    monkeypatch.setenv("GITHUB_REPOSITORY", "acme/demo")
    output = tmp_path / "github_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))

    def call(lanes=None, projections=None):
        lanes = [_lane(1, 1)] if lanes is None else lanes
        projections = [_level("dev-apply"), _level("prod")] if projections is None else projections
        monkeypatch.setenv("SHIPMATE_LANES", json.dumps(lanes))
        monkeypatch.setenv("SHIPMATE_PROJECTIONS", json.dumps(projections))
        ae.run_annotated(ae.main)
        out, err = capsys.readouterr()
        assert err == ""
        if output.exists():
            assert (output.read_text(encoding="utf-8"), out) == ("early=true\n", "")
            return None
        prefix = "::notice::the cells start after their stage's `entry` job: "
        assert out.startswith(prefix) and out.count("\n") == 1, out
        reason = out.removeprefix(prefix).removesuffix("\n")
        return UNREADABLE if reason.startswith(UNREADABLE) else reason

    return call


def test_a_run_that_meets_every_condition_is_early(gh, early):
    """`dev-plan` is no binding of the run, so its rules are not read. Mutations: drop
    `shipmate-engine` from the environments; read the first level alone."""
    gh.answers[LISTING]["environments"][0]["protection_rules"] = [{"type": "wait_timer"}]
    assert early() is None
    assert list(gh.asked)[0] == LISTING
    assert set(gh.asked) == {
        LISTING,
        _rules_path("dev-apply"),
        _rules_path("prod"),
        _rules_path("shipmate-engine"),
    }


@pytest.mark.parametrize(
    ("lanes", "runners"),
    [
        ([_lane(19)], 20),
        ([_lane(20)], 21),
        ([_lane(2, 19, 1)], 20),
        ([_lane(2, 20, 1)], 21),
        ([_lane(9, 3), _lane(9)], 20),
        ([_lane(3, 9), _lane(10)], 21),
    ],
)
def test_the_widest_moment_needs_at_most_20_runners(gh, early, lanes, runners):
    """Each lane's largest stage and its `entry`, added up; too many needs no request. Mutations:
    drop the check; `>=` for `>`; the largest lane alone; a lane's first stage; no `entry`; the
    check after the listing."""
    if runners == 20:
        assert early(lanes) is None
    else:
        assert early(lanes) == "the run can need 21 runners at once, and more than 20 can queue"
        assert gh.asked == {}


@pytest.mark.parametrize(
    ("lanes", "cells"),
    [
        ([_lane(*[10] * 10)], 100),
        ([_lane(*[10] * 10, 1)], 101),
        ([_lane(*[5] * 10), _lane(*[5] * 10)], 100),
        ([_lane(*[5] * 10), _lane(1, *[5] * 10)], 101),
    ],
)
def test_a_run_of_more_than_100_cells_is_not_early(gh, early, lanes, cells):
    """Every stage of every lane counts, and at most 12 runners are needed at once. Mutations: drop
    the check; `>=` for `>`; the largest lane alone; each lane's largest stage; the check after
    the listing."""
    if cells == 100:
        assert early(lanes) is None
    else:
        assert early(lanes) == (
            "the run has 101 cells, and more than 100 waiting cells can use up the job token's "
            "API calls"
        )
        assert gh.asked == {}


NOT_LISTED = "GitHub Environment `shipmate-engine` is not listed"
UNREAD = "GitHub Environment `prod` shows no list of protection rules"


@pytest.mark.parametrize(
    ("listing", "reason"),
    [
        (_listed(*ENVS[:3]), NOT_LISTED),
        (_listed(*ENVS[:2], _env("prod", protection_rules=None), ENVS[3]), UNREAD),
        (_listed(*ENVS[:2], _env("prod", protection_rules={}), ENVS[3]), UNREAD),
        (
            _listed(*ENVS[:2], _env("prod", protection_rules=["x"]), ENVS[3]),
            UNREADABLE,
        ),
        (
            _listed(
                *ENVS[:2],
                _env("prod", protection_rules=[{"type": "wait_timer"}, {}, BRANCH_RULE]),
                ENVS[3],
            ),
            "GitHub Environment `prod` has protection rules: ?, wait_timer",
        ),
        (
            _listed(*ENVS[:3], _env("shipmate-engine", protection_rules=[{"type": "x"}])),
            "GitHub Environment `shipmate-engine` has protection rules: x",
        ),
        ([], UNREADABLE),
        ({"environments": ENVS}, UNREADABLE),
    ],
    ids=[
        "no-engine",
        "missing",
        "mapping",
        "odd-rule",
        "rules",
        "engine-rule",
        "list",
        "uncounted",
    ],
)
def test_an_environment_with_a_rule_or_an_unread_one_is_not_early(gh, early, listing, reason):
    """Mutations: drop the listed check; read a missing list as empty; drop `approval_rules`; drop
    `shipmate-engine`. No custom rule is read after such an answer."""
    gh.answers[LISTING] = listing
    assert early() == reason
    assert list(gh.asked) == [LISTING]


@pytest.mark.parametrize(
    ("listing", "start"),
    [
        (
            _listed(ENVS[1], ENVS[3]),
            "this run would bind GitHub Environment(s) that do not exist: ",
        ),
        (
            _listed(ENVS[1], _env("prod", deployment_branch_policy=None), ENVS[3]),
            "GitHub Environment(s) `prod` have no deployment branch policy, ",
        ),
        (
            _listed(ENVS[1], _env("prod", deployment_branch_policy={}), ENVS[3]),
            "GitHub Environment(s) `prod` have a deployment branch policy that is not a custom ",
        ),
        ({**_listed(*ENVS), "total_count": 5}, "the environments listing is truncated "),
    ],
    ids=["missing", "no-policy", "not-custom", "truncated"],
)
def test_a_binding_verify_environments_refuses_is_not_early(gh, early, listing, start):
    """`prod` is bound by the second level alone. Mutations: drop `verify`; read element 0 of
    `projections`."""
    gh.answers[LISTING] = listing
    assert early().startswith(start)
    assert list(gh.asked) == [LISTING]


@pytest.mark.parametrize(
    ("lanes", "projections"),
    [([_lane(1)], []), ([], None), ({}, None)],
    ids=["no-level", "no-lane", "lane-mapping"],
)
def test_a_run_without_a_cell_is_not_early(gh, early, lanes, projections):
    """No lane beside levels would count 0 runners. Mutations: drop the check of the bindings; of
    the lanes."""
    assert early(lanes, projections) == "the run has no cell"
    assert gh.asked == {}


@pytest.mark.parametrize(
    "answer",
    [
        ONE_RULE,
        {"total_count": 1, "custom_deployment_protection_rules": []},
        {**ONE_RULE, "total_count": 0},
        {"total_count": 0},
        {**NO_RULES, "total_count": False},
        {**NO_RULES, "total_count": 0.0},
        {},
        [],
    ],
    ids=["rule", "count", "list", "no-list", "false", "float", "empty", "no-mapping"],
)
@pytest.mark.parametrize("name", ["prod", "shipmate-engine"])
def test_a_custom_rule_or_an_unknown_shape_is_not_early(gh, early, name, answer):
    """Mutations: drop the compare; compare the count alone; the list alone; drop the
    type check of the count."""
    gh.answers[_rules_path(name)] = answer
    assert early() == f"GitHub Environment `{name}` has, or can have, custom protection rules"


def test_a_404_on_the_rules_passes(gh, early):
    """The listing has just named the environment. Mutation: re-raise every failure."""
    gh.answers[_rules_path("prod")] = "gh: Not Found (HTTP 404)"
    assert early() is None


_READ_FAILED = f"command failed (1): gh api {_rules_path('prod')} | "


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        ("gh: Forbidden (HTTP 403)", _READ_FAILED + "gh: Forbidden (HTTP 403)"),
        ("gh: Bad Gateway (HTTP 502)", _READ_FAILED + "gh: Bad Gateway (HTTP 502)"),
        ("gh: 50%\n::error::x", _READ_FAILED + "gh: 50%25 | ::error::x"),
        (b"<html>", UNREADABLE),
    ],
    ids=["403", "502", "two-lines", "not-json"],
)
def test_a_failed_rule_read_is_not_early(gh, early, answer, reason):
    """`Gh` refuses a second call of one path. Mutations: accept every failure; retry; drop
    `one_line`; drop `command_data`; catch `SystemExit` alone."""
    gh.answers[_rules_path("prod")] = answer
    assert early() == reason


@pytest.mark.parametrize("answer", ["gh: Bad Gateway (HTTP 502)", "gh: Not Found (HTTP 404)"])
def test_a_failed_listing_is_not_early(gh, early, answer):
    """Mutation: retry the listing."""
    gh.answers[LISTING] = answer
    assert early() == f"command failed (1): gh api {LISTING} | {answer}"


@pytest.mark.parametrize("path", [LISTING, _rules_path("prod")])
def test_a_read_that_hangs_is_not_early(gh, early, path):
    """Mutations: accept every failed rule read; retry either."""
    gh.answers[path] = None
    assert early().startswith("gh did not answer within ")


def test_every_read_ends_within_15_seconds_of_the_first(gh, early):
    """Mutations: drop `gh_deadline`; the listing outside it; another limit."""
    gh.listing_takes = 4
    assert early() is None
    assert gh.asked == {
        LISTING: 15,
        _rules_path("dev-apply"): 11,
        _rules_path("prod"): 11,
        _rules_path("shipmate-engine"): 11,
    }


def test_the_rule_reads_run_side_by_side(gh, early):
    """Mutation: `map` for `pool.map`; the first read then waits for the others in vain."""
    gh.beside = threading.Barrier(3)
    assert early() is None


def test_an_environment_name_is_quoted_in_the_path(gh, early):
    """Mutations: drop `quote`; keep `/`."""
    gh.answers = {
        LISTING: _listed(_env("eu/dev apply"), ENVS[3]),
        _rules_path("eu%2Fdev%20apply"): NO_RULES,
        _rules_path("shipmate-engine"): NO_RULES,
    }
    assert early(projections=[_level("eu/dev apply")]) is None


@pytest.mark.parametrize(
    ("lanes", "projections"),
    [([{}], None), ([_lane()], None), (None, ["{"])],
    ids=["no-counts", "no-stage", "no-json"],
)
def test_an_unreadable_input_is_not_early(gh, early, lanes, projections):
    """Mutations: catch `SystemExit` alone; drop the phrase."""
    assert early(lanes, projections) == UNREADABLE
    assert gh.asked == {}


def test_the_action_is_exactly_this_step():
    """All levels in one environment string can pass what Linux takes, and the step then fails
    before the script runs. Mutations: drop `continue-on-error`; swap the inputs; default `early`
    to `false`; drop the token."""
    action = action_yaml("apply-early")
    for declared in (*action["inputs"].values(), *action["outputs"].values()):
        declared.pop("description")
    assert action["inputs"] == {"lanes": {"required": True}, "projections": {"required": True}}
    assert action["outputs"] == {"early": {"value": "${{ steps.early.outputs.early }}"}}
    assert action["runs"] == {
        "using": "composite",
        "steps": [
            {
                "name": "Decide whether the cells may start early",
                "id": "early",
                "continue-on-error": True,
                "shell": "bash",
                "env": {
                    "GH_TOKEN": "${{ github.token }}",
                    "SHIPMATE_LANES": "${{ inputs.lanes }}",
                    "SHIPMATE_PROJECTIONS": "${{ inputs.projections }}",
                },
                "run": 'python3 "$GITHUB_ACTION_PATH/../../scripts/apply-early"',
            }
        ],
    }


@bash_only
def test_the_step_writes_early(tmp_path):
    """Mutation: name another script."""
    output = tmp_path / "github_output"
    env = {
        **os.environ,
        "GH_TOKEN": "x",
        "GITHUB_REPOSITORY": "acme/demo",
        "GITHUB_ACTION_PATH": str(ACTIONS / "apply-early"),
        "GITHUB_OUTPUT": str(output),
        "SHIPMATE_LANES": json.dumps([_lane(1)]),
        "SHIPMATE_PROJECTIONS": json.dumps([_level("shipmate-engine")]),
    }
    gh = """\
printf '%s\\n' "$@" -- >> "$CALLS"
case "$2" in *per_page*) printf '%s' "$FAKE_LISTING" ;; *) printf '%s' "$FAKE_RULES" ;; esac
"""
    fake = {"FAKE_LISTING": json.dumps(_listed(*ENVS)), "FAKE_RULES": json.dumps(NO_RULES)}
    (step,) = action_yaml("apply-early")["runs"]["steps"]
    proc, calls = _run_with_gh(tmp_path, step["run"], env, gh, fake)
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", "")
    assert output.read_text(encoding="utf-8") == "early=true\n"
    assert calls == [
        ["api", LISTING, *API_VERSION_ARGS],
        ["api", _rules_path("shipmate-engine"), *API_VERSION_ARGS],
    ]
