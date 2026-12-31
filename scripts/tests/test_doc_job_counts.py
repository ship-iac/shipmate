"""The prose counts and lists of engine jobs that run on `ubuntu-slim`, take `runs_on` or bind
`shipmate-engine` match the workflows.

Each count is derived from the reusable engine workflows in `.github/workflows/`, those whose
`on` holds `workflow_call`, so the repository's own CI does not count: a job runs on
`ubuntu-slim` when its `runs-on` is exactly that label, and binds `shipmate-engine` when its
`environment` names it, as a string or as a mapping's `name`. The lists of the jobs that hold the
App key on `runs_on` leave `cell.yml`'s `save` to its own paragraph. Each list's backticked job ids,
workflow file names dropped, must equal the derived job ids as a multiset; which workflow a job
sits under is not checked. Threat model: a job added, moved or relabelled without the prose
following it.

Mutations, each red: `seventeen` to `sixteen` at each of `CONTRACT.md`'s two sites,
`docs/aws.md`'s two sites and `docs/getting-started.md`'s; `twenty-four` to `twenty-three` in
`docs/troubleshooting.md`; drop `complete` from each list; drop `draft` from the
`CONTRACT.md` and `docs/aws.md` lists; drop `save` from
`docs/troubleshooting.md`'s list; drop `and `result`` from the `unlock.yml` entry of the
`CONTRACT.md` and `docs/aws.md` lists; drop `waiters` from the `apply-run.yml` entry of each
list; drop `publish` from the `CONTRACT.md` and `docs/hardening.md` lists, from either
`docs/github-app.md` list and from `docs/aws.md`'s `runs_on` list; count `waves`, which has no
`runs-on`, as slim; with `ci.yml`'s job moved to `ubuntu-slim`, drop the `workflow_call` filter.
"""

import collections
import re

import pytest
from _loader import ENGINE, WORKFLOWS, workflow_yaml

_ONES = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
_TEENS = ["thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = {2: "twenty", 3: "thirty", 4: "forty"}


def _words(n):
    if 13 <= n <= 19:
        return _TEENS[n - 13]
    tens, ones = divmod(n, 10)
    return _TENS[tens] + (f"-{_ONES[ones - 1]}" if ones else "")


def _jobs(selected, files="*.yml"):
    workflows = [workflow_yaml(path) for path in sorted(WORKFLOWS.glob(files))]
    return [
        job
        for workflow in workflows
        if "workflow_call" in workflow["on"]
        for job, spec in workflow["jobs"].items()
        if selected(spec)
    ]


def _binds_engine(spec):
    env = spec.get("environment")
    return (env.get("name") if isinstance(env, dict) else env) == "shipmate-engine"


SLIM = _jobs(lambda spec: spec.get("runs-on") == "ubuntu-slim")
ENGINE_BOUND = _jobs(_binds_engine)
PLAN_ENGINE_BOUND = _jobs(_binds_engine, "plan.yml")
PLAN_RUNS_ON = _jobs(lambda spec: spec.get("runs-on") == "${{ inputs.runs_on }}", "plan.yml")
ENGINE_BOUND_RUNS_ON = _jobs(
    lambda spec: _binds_engine(spec) and spec.get("runs-on") == "${{ inputs.runs_on }}"
)


def test_the_derived_counts_are_the_documented_ones():
    """The counts the prose states, hand-written. Mutation: count every workflow with
    `ci.yml`'s job on `ubuntu-slim` -- 19, red."""
    assert (len(SLIM), len(ENGINE_BOUND)) == (17, 24)


def _doc(name):
    return " ".join((ENGINE / name).read_text(encoding="utf-8").split())


def _listed(text):
    """The job ids `text` names in backticks, workflow file names dropped."""
    return collections.Counter(t for t in re.findall(r"`([^`]+)`", text) if not t.endswith(".yml"))


@pytest.mark.parametrize(
    ("doc", "phrase", "jobs"),
    [
        ("CONTRACT.md", "every engine job but {}, which run on", SLIM),
        ("CONTRACT.md", "cannot use `ubuntu-slim` leaves the {} `ubuntu-slim` jobs", SLIM),
        ("docs/aws.md", "every engine job but {}:", SLIM),
        ("docs/aws.md", "The input does not reach {} jobs", SLIM),
        ("docs/getting-started.md", "every engine job except {} that run", SLIM),
        ("docs/troubleshooting.md", "All {} jobs that bind `shipmate-engine`", ENGINE_BOUND),
    ],
)
def test_each_count_matches_the_workflows(doc, phrase, jobs):
    assert phrase.format(_words(len(jobs))) in _doc(doc)


@pytest.mark.parametrize(
    ("doc", "start", "end", "jobs"),
    [
        (
            "CONTRACT.md",
            "`ubuntu-slim` whatever `runs_on` the caller passes: `plan.yml`'s",
            " `docs/aws.md` §Runner choice",
            SLIM,
        ),
        ("docs/aws.md", "nor `terramate`: ", " `report` in `drift.yml`", SLIM),
        (
            "docs/troubleshooting.md",
            "fail before any step runs: ",
            " No `shipmate / gate`",
            ENGINE_BOUND,
        ),
        (
            "CONTRACT.md",
            "reusable workflows — `plan.yml`'s",
            " `comment-ops.yml`",
            PLAN_ENGINE_BOUND,
        ),
        ("docs/github-app.md", "is named only in the", " `plan.yml`", PLAN_ENGINE_BOUND),
        (
            "docs/github-app.md",
            "no job in engine `plan.yml` other than",
            " may reference",
            PLAN_ENGINE_BOUND,
        ),
        ("docs/aws.md", "every engine job but seventeen: - `plan.yml`:", " - ", PLAN_RUNS_ON),
        (
            "docs/hardening.md",
            "hold the App key on the `runs_on` runner:",
            " None runs pull-request code",
            [job for job in ENGINE_BOUND_RUNS_ON if job != "save"],
        ),
    ],
)
def test_each_list_names_the_workflows_jobs(doc, start, end, jobs):
    text = _doc(doc)
    begin = text.index(start) + len(start)
    assert _listed(text[begin : text.index(end, begin)]) == collections.Counter(jobs)
