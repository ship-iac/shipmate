"""`scripts/drift-pulls`: what a sweep does with an environment's drift pull request.

Threat model: accidental regression. A wrong decision hides real drift, or plans or pushes a pull
request again on every sweep.
"""

import pytest
from _loader import load_script

dp = load_script("drift-pulls")


def _cell(stack, *, drifted=True, plan_ok=True, add=0, change=1, destroy=0):
    """One `cell.json` row of a sweep."""
    counts = {"add": add, "change": change, "destroy": destroy}
    return {"stack": stack, "environment": "dev", "plan_ok": plan_ok, "drifted": drifted, **counts}


def _listed(*stacks, change=1):
    return [{"stack": s, "add": 0, "change": change, "destroy": 0} for s in stacks]


def _head(**changes):
    """A fresh pending plan of `app`, on which `decide` answers `none`."""
    return {
        "unfinished": {"app"},
        "behind": set(),
        "gate": "pending",
        "on_tip": True,
        "live_plan": False,
        "plan_age_days": 1.0,
        **changes,
    }


_CLEAN = _cell("app", drifted=False, change=0)

#: What a sweep saw: name -> (record, target, observed, failed, head, result).
_DECISIONS = {
    "nothing listed or drifted": (None, [], [], set(), None, "none"),
    "drift and no pull request": (None, _listed("app"), [], set(), None, "open"),
    "a new cell": (_listed("app"), _listed("app", "dns"), [], set(), _head(), "rebuild"),
    "other counts": (_listed("app"), _listed("app", change=2), [], set(), _head(), "rebuild"),
    "a cell behind": (
        _listed("app"),
        _listed("app"),
        [],
        set(),
        _head(behind={"app"}),
        "rebuild",
    ),
    "an unlisted cell behind": (
        _listed("app"),
        _listed("app"),
        [],
        set(),
        _head(behind={"dns"}),
        "none",
    ),
    "a new cell under a running plan": (
        _listed("app"),
        _listed("app", "dns"),
        [],
        set(),
        _head(live_plan=True),
        "rebuild",
    ),
    "a new cell after a failed gate": (
        _listed("app"),
        _listed("app", "dns"),
        [_cell("app")],
        set(),
        _head(gate="failure"),
        "rebuild",
    ),
    "a new cell after a green gate": (
        _listed("app"),
        _listed("app", "dns"),
        [],
        set(),
        _head(gate="success"),
        "rebuild",
    ),
    **{
        f"a running plan, {why}": (
            _listed("app"),
            _listed("app"),
            [_cell("app")],
            set(),
            _head(live_plan=True, **changes),
            "none",
        )
        for why, changes in {
            "a failed gate off the tip": {"gate": "failure", "on_tip": False},
            "a failed gate on the tip": {"gate": "failure"},
            "no gate": {"gate": "missing"},
            "no open check": {"unfinished": set()},
            "an applied cell that drifted": {"unfinished": {"dns"}},
            "an old plan": {"plan_age_days": 6.0},
        }.items()
    },
    "a failed gate off the tip": (
        _listed("app"),
        _listed("app"),
        [_cell("app")],
        set(),
        _head(gate="failure", on_tip=False),
        "rebuild",
    ),
    "a failed gate off the tip and a failing cell": (
        _listed("app"),
        _listed("app"),
        [],
        {"app"},
        _head(gate="failure", on_tip=False),
        "rebuild",
    ),
    "a failed gate on the tip": (
        _listed("app"),
        _listed("app"),
        [_cell("app")],
        set(),
        _head(gate="failure"),
        "replan",
    ),
    "a failed gate over an empty list": ([], [], [], set(), _head(gate="failure"), "replan"),
    "a failed gate and a failing cell": (
        _listed("app", "dns"),
        _listed("app", "dns"),
        [_cell("app")],
        {"dns"},
        _head(gate="failure", unfinished=set(), plan_age_days=None),
        "none",
    ),
    "a failed gate this sweep says nothing about": (
        _listed("app"),
        _listed("app"),
        [],
        set(),
        _head(gate="failure", unfinished=set(), plan_age_days=None),
        "none",
    ),
    "no gate": (_listed("app"), _listed("app"), [], set(), _head(gate="missing"), "replan"),
    "a publish hold": (_listed("app"), _listed("app"), [], set(), _head(gate="hold"), "replan"),
    "a green gate": (_listed("app"), _listed("app"), [], set(), _head(gate="success"), "replan"),
    "a green gate over an empty list": ([], [], [], set(), _head(gate="success"), "replan"),
    "no open check": (_listed("app"), _listed("app"), [], set(), _head(unfinished=set()), "replan"),
    "an applied cell that drifted again": (
        _listed("app", "dns"),
        _listed("app", "dns"),
        [_cell("dns")],
        set(),
        _head(),
        "replan",
    ),
    "a clean cell with an open check": (
        _listed("app"),
        _listed("app"),
        [_CLEAN],
        set(),
        _head(),
        "replan",
    ),
    "an old plan": (_listed("app"), _listed("app"), [], set(), _head(plan_age_days=5.1), "replan"),
    "a plan of unknown age": (
        _listed("app"),
        _listed("app"),
        [],
        set(),
        _head(plan_age_days=None),
        "replan",
    ),
    "nothing changed": (
        _listed("app"),
        _listed("app"),
        [_cell("app")],
        set(),
        _head(plan_age_days=5.0),
        "none",
    ),
    "an applied cell that stays clean": (
        _listed("app", "dns"),
        _listed("app", "dns"),
        [_cell("dns", drifted=False)],
        set(),
        _head(),
        "none",
    ),
}


@pytest.mark.parametrize("name", _DECISIONS)
def test_decide(name):
    """One case per rule, and one per pair of rules that can both match and disagree. Mutations,
    each red: answer `open` for an empty target, or `none` for drift; compare no list, no counts
    or no `behind`, or every `behind` stack; test `live_plan`, a failed gate or a green one before
    the list; drop `live_plan`, or test any later rule before it; drop `on_tip`, or test `failed`
    before it; answer `none`, or `replan`, for every failed gate on the tip; drop `not record`,
    `observed` or `not failed`; answer `none` for a `missing`, `hold` or `success` gate; drop the
    empty `unfinished`, the drifted or the clean half of the comparison, the age or its None;
    `>=` for `>`."""
    *args, result = _DECISIONS[name]
    assert dp.decide(*args) == result


def test_a_target_adds_new_drift_and_refreshes_counts():
    """Rows arrive unsorted and carry the other `cell.json` keys. Mutations: return the record
    alone; keep the record's counts; leave the rows unsorted; copy the whole row."""
    cells = [_cell("dns", add=3), _cell("app", change=9)]
    assert dp.target(_listed("app"), cells, {"app", "dns"}, set()) == [
        {"stack": "app", "add": 0, "change": 9, "destroy": 0},
        {"stack": "dns", "add": 3, "change": 1, "destroy": 0},
    ]


@pytest.mark.parametrize(
    "cell",
    [
        _CLEAN,
        _cell("app", plan_ok=False, drifted=False, change=0),
        _cell("app", plan_ok=False, change=7),
    ],
    ids=["clean", "failed", "failed and read as drifted"],
)
def test_a_clean_or_failed_cell_changes_nothing(cell):
    """Mutations: drop clean cells from the list; take the counts of a failed or a clean plan."""
    assert dp.target(_listed("app"), [cell], {"app"}, set()) == _listed("app")
    assert dp.target(None, [cell], {"app"}, set()) == []


@pytest.mark.parametrize(
    ("tree", "stacks"), [({"app"}, ("app",)), (set(), ()), (None, ("app", "old"))]
)
def test_a_listed_cell_leaves_only_when_a_known_tree_lacks_it(tree, stacks):
    """Mutations: ignore `tree` (red on both known trees); read None as an empty tree."""
    assert dp.target(_listed("app", "old"), [], tree, set()) == _listed(*stacks)


def test_a_cell_another_pull_request_locks_is_not_reported_and_keeps_its_counts():
    """`app` is listed and locked since, `dns` was locked before the sweep. Mutations: ignore
    `foreign`; drop a listed foreign cell."""
    cells = [_cell("app", change=9), _cell("dns")]
    assert dp.target(_listed("app"), cells, {"app", "dns"}, {"app", "dns"}) == _listed("app")


def test_the_listed_cells_come_first_past_the_limit():
    """Mutations: cut the sorted list (`z` leaves); do not cut; return the kept order unsorted."""
    new = [f"s{i:03}" for i in range(256)]
    got = dp.target(_listed("z"), [_cell(s) for s in new], {"z", *new}, set())
    assert got == _listed(*new[:255], "z")


def test_a_full_list_with_more_drift_waiting_is_left_alone():
    """Mutation: hand `decide` the waiting cell as observed -- `replan`."""
    full = [f"s{i:03}" for i in range(256)]
    cells = [_cell(s) for s in [*full, "waiting"]]
    record = _listed(*full)
    goal = dp.target(record, cells, {*full, "waiting"}, set())
    observed, failed = dp.compared(record, goal, cells, set())
    assert (goal, failed) == (record, set())
    assert dp.decide(record, goal, observed, failed, _head(unfinished=set(full))) == "none"


def _swept(record, cells, foreign=(), **head):
    goal = dp.target(record, cells, {"app", "dns", "web"}, set(foreign))
    return dp.decide(record, goal, *dp.compared(record, goal, cells, set(foreign)), _head(**head))


@pytest.mark.parametrize("cell", [_cell("dns", change=9), _cell("dns", drifted=False)])
def test_a_listed_cell_another_pull_request_locks_is_not_compared(cell):
    """Drifted with new counts and its check done, then clean with its check open. Mutation: ignore
    `foreign` in `compared` -- both `replan`."""
    unfinished = {"app"} if cell["drifted"] else {"app", "dns"}
    assert _swept(_listed("app", "dns"), [cell], {"dns"}, unfinished=unfinished) == "none"


def test_a_locked_cell_that_fails_does_not_stop_a_replan():
    """Mutation: count a foreign stack in `failed` -- `none`."""
    cells = [_cell("app"), _cell("dns", plan_ok=False, drifted=False)]
    assert _swept(_listed("app", "dns"), cells, {"dns"}, gate="failure") == "replan"


def test_a_cell_that_keeps_failing_is_not_planned_again():
    """An unlisted failing cell says nothing about the pull request's plan. Mutations: leave
    `failed` empty (first line); count unlisted stacks in it (second)."""
    cells = [_cell("app"), _cell("dns", plan_ok=False, drifted=False)]
    assert _swept(_listed("app", "dns"), cells, gate="failure") == "none"
    assert _swept(_listed("app"), cells, gate="failure") == "replan"


def test_a_second_sweep_of_other_stacks_adds_and_reads_none_of_the_first_as_clean():
    """The sweep's own cell is listed and still drifted, `app` was not swept. Mutation: read a
    listed cell missing from the sweep as clean -- `replan`."""
    assert dp.target(_listed("app"), [_cell("dns")], {"app", "dns"}, set()) == _listed("app", "dns")
    assert _swept(_listed("app", "dns"), [_cell("dns")], unfinished={"app", "dns"}) == "none"
