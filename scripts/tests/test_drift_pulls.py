"""`scripts/drift-pulls`: what a sweep does with an environment's drift pull request.

Threat model: accidental regression. A wrong decision hides real drift, or plans or pushes a pull
request again on every sweep.
"""

import datetime
import hashlib
import json
import os
import re
import urllib.parse

import _shipmate
import pytest
from _loader import action_steps, action_yaml, bash_only, load_script, run_lines, run_step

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

#: What a sweep saw: name -> (record, target, observed, whole, head, result).
_DECISIONS = {
    "nothing listed or drifted": (None, [], [], False, None, "none"),
    "drift and no pull request": (None, _listed("app"), [], False, None, "open"),
    "a new cell": (_listed("app"), _listed("app", "dns"), [], False, _head(), "rebuild"),
    "other counts": (_listed("app"), _listed("app", change=2), [], False, _head(), "rebuild"),
    "a cell behind": (
        _listed("app"),
        _listed("app"),
        [],
        False,
        _head(behind={"app"}),
        "rebuild",
    ),
    "an unlisted cell behind": (
        _listed("app"),
        _listed("app"),
        [],
        False,
        _head(behind={"dns"}),
        "none",
    ),
    "a new cell under a running plan": (
        _listed("app"),
        _listed("app", "dns"),
        [],
        False,
        _head(live_plan=True),
        "rebuild",
    ),
    "a new cell after a failed gate": (
        _listed("app"),
        _listed("app", "dns"),
        [_cell("app")],
        True,
        _head(gate="failure"),
        "rebuild",
    ),
    "a new cell after a green gate": (
        _listed("app"),
        _listed("app", "dns"),
        [],
        False,
        _head(gate="success"),
        "rebuild",
    ),
    **{
        f"a running plan, {why}": (
            _listed("app"),
            _listed("app"),
            [_cell("app")],
            True,
            _head(live_plan=True, **changes),
            "none",
        )
        for why, changes in {
            "a failed gate off the tip": {"gate": "failure", "on_tip": False},
            "a failed gate on the tip": {"gate": "failure"},
            "no gate": {"gate": "missing"},
            "a green gate": {"gate": "success"},
            "no open check": {"unfinished": set()},
            "an applied cell that drifted": {"unfinished": {"dns"}},
            "an old plan": {"plan_age_days": 6.0},
        }.items()
    },
    "a failed gate off the tip": (
        _listed("app"),
        _listed("app"),
        [_cell("app")],
        True,
        _head(gate="failure", on_tip=False),
        "rebuild",
    ),
    "a failed gate off the tip and a cell not planned": (
        _listed("app"),
        _listed("app"),
        [],
        False,
        _head(gate="failure", on_tip=False),
        "none",
    ),
    "a failed gate off the tip over an empty list": (
        [],
        [],
        [],
        True,
        _head(gate="failure", on_tip=False),
        "rebuild",
    ),
    "a failed gate on the tip": (
        _listed("app"),
        _listed("app"),
        [_cell("app")],
        True,
        _head(gate="failure"),
        "replan",
    ),
    "a failed gate over an empty list": ([], [], [], True, _head(gate="failure"), "replan"),
    "a failed gate on the tip and a cell not planned": (
        _listed("app", "dns"),
        _listed("app", "dns"),
        [_cell("app")],
        False,
        _head(gate="failure", unfinished=set(), plan_age_days=None),
        "none",
    ),
    "no gate": (_listed("app"), _listed("app"), [], False, _head(gate="missing"), "replan"),
    "a publish hold": (_listed("app"), _listed("app"), [], False, _head(gate="hold"), "replan"),
    "a green gate": (_listed("app"), _listed("app"), [], False, _head(gate="success"), "replan"),
    "a green gate over an empty list": ([], [], [], False, _head(gate="success"), "replan"),
    "no open check": (_listed("app"), _listed("app"), [], False, _head(unfinished=set()), "replan"),
    "an applied cell that drifted again": (
        _listed("app", "dns"),
        _listed("app", "dns"),
        [_cell("dns")],
        False,
        _head(),
        "replan",
    ),
    "a clean cell with an open check": (
        _listed("app"),
        _listed("app"),
        [_CLEAN],
        False,
        _head(),
        "replan",
    ),
    "an old plan": (_listed("app"), _listed("app"), [], False, _head(plan_age_days=5.1), "replan"),
    "a plan of unknown age": (
        _listed("app"),
        _listed("app"),
        [],
        False,
        _head(plan_age_days=None),
        "replan",
    ),
    "nothing changed": (
        _listed("app"),
        _listed("app"),
        [_cell("app")],
        False,
        _head(plan_age_days=5.0),
        "none",
    ),
    "an applied cell that stays clean": (
        _listed("app", "dns"),
        _listed("app", "dns"),
        [_cell("dns", drifted=False)],
        False,
        _head(),
        "none",
    ),
}


@pytest.mark.parametrize("name", _DECISIONS)
def test_decide(name):
    """One case per rule, and one per pair of rules that can both match and disagree. Mutations,
    each red: answer `open` for an empty target, or `none` for drift; compare no list, no counts
    or no `behind`, or every `behind` stack; test `live_plan`, a failed gate or a green one before
    the list; drop `live_plan`, or test any later rule before it; drop `on_tip`, or test it before
    `whole`; drop `whole`; answer `none` for a
    `missing`, `hold` or `success` gate; drop the empty `unfinished`, the drifted or the clean
    half of the comparison, the age or its None; `>=` for `>`."""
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


def test_a_new_stack_is_sorted_among_the_listed():
    """Mutation: return the kept order unsorted -- `dns` first, red."""
    goal = dp.target(_listed("dns"), [_cell("app")], {"app", "dns"}, set())
    assert goal == _listed("app", "dns")


def test_a_full_list_with_more_drift_waiting_is_left_alone():
    """Mutation: hand `decide` the waiting cell as observed -- `replan`."""
    full = [f"s{i:03}" for i in range(256)]
    cells = [_cell(s) for s in [*full, "waiting"]]
    record = _listed(*full)
    goal = dp.target(record, cells, {*full, "waiting"}, set())
    observed, whole = dp.compared(goal, cells, set())
    assert (goal, whole) == (record, True)
    assert dp.decide(record, goal, observed, whole, _head(unfinished=set(full))) == "none"


def _swept(record, cells, foreign=(), **head):
    goal = dp.target(record, cells, {"app", "dns", "web"}, set(foreign))
    return dp.decide(record, goal, *dp.compared(goal, cells, set(foreign)), _head(**head))


@pytest.mark.parametrize("cell", [_cell("dns", change=9), _cell("dns", drifted=False)])
def test_a_listed_cell_another_pull_request_locks_is_not_compared(cell):
    """Drifted with new counts and its check done, then clean with its check open. Mutation: ignore
    `foreign` in `compared` -- both `replan`."""
    unfinished = {"app"} if cell["drifted"] else {"app", "dns"}
    assert _swept(_listed("app", "dns"), [cell], {"dns"}, unfinished=unfinished) == "none"


_FAILED = _cell("dns", plan_ok=False, drifted=False)


@pytest.mark.parametrize("foreign", [(), ("dns",)], ids=["free", "locked"])
@pytest.mark.parametrize(
    ("record", "cells", "acts"),
    [
        (("app", "dns"), [_cell("app"), _cell("dns")], True),
        (("app", "dns"), [_cell("app"), _FAILED], False),
        (("app", "dns"), [_cell("app")], False),
        (("app", "dns"), [], False),
        (("app",), [_cell("app"), _FAILED], True),
        ((), [_FAILED], True),
    ],
    ids=["whole", "failed", "not visited", "nothing planned", "unlisted failed", "empty list"],
)
def test_a_failed_gate_needs_every_listed_cell_planned(record, cells, acts, foreign):
    """A cell that keeps failing, in this sweep, in another drift file's or under another pull
    request's lock, fails the pull request's plan again. Mutations: leave locked cells out of
    `whole`; let a failed plan count; let one planned cell, or none, do; count unlisted stacks;
    refuse an empty list -- each red."""
    results = [
        _swept(_listed(*record), cells, foreign, gate="failure", on_tip=on_tip)
        for on_tip in (True, False)
    ]
    assert results == (["replan", "rebuild"] if acts else ["none", "none"])


def test_a_second_sweep_of_other_stacks_adds_and_reads_none_of_the_first_as_clean():
    """The sweep's own cell is listed and still drifted, `app` was not swept. Mutation: read a
    listed cell missing from the sweep as clean -- `replan`."""
    assert dp.target(_listed("app"), [_cell("dns")], {"app", "dns"}, set()) == _listed("app", "dns")
    assert _swept(_listed("app", "dns"), [_cell("dns")], unfinished={"app", "dns"}) == "none"


_REPO = "acme/demo"
_API = f"repos/{_REPO}"
_TIP, _TREE, _NEW, _HEAD, _SWEPT = ("a" * 40, "b" * 40, "c" * 40, "d" * 40, "e" * 40)
_BOT = {"login": "shipmate-test[bot]"}
_APP = 4242
_BRANCH = "shipmate/drift/dev/900-1"
_OPENED = "shipmate/drift/dev/1000-2"
_RUN_URL = "https://github.com/acme/demo/actions/runs/1000"
_LISTED_RUNS = rf"{_API}/actions/workflows/shipmate.yml/runs\?event="
_JSON = ["-H", "Content-Type: application/json", "--input", "-"]
_BODY = """\
Live infrastructure differs from the default branch in dev:

| Stack | Changes |
| --- | --- |
{rows}

{more}Comment `shipmate apply dev` to restore what git says. This pull request changes no file and \
closes itself once nothing is left to apply for it.

If the live value is right, change the code in a pull request of your own. Until then, each sweep \
that still finds the drift opens a pull request again.

Found by [drift sweep](https://github.com/acme/demo/actions/runs/1000)."""


def _body(*rows, more="", later=""):
    return _BODY.format(rows="\n".join(rows), more=more) + later


def _message(*stacks, env="dev", change=1):
    cells = ",".join(
        f'{{"stack":"{s}","add":0,"change":{change},"destroy":0}}' for s in sorted(stacks)
    )
    return f'drift: re-apply {env}\n\n{{"environment":"{env}","cells":[{cells}]}}\n'


def _pull(number=7, env="dev", stacks=("app",), **changes):
    rows = "\n".join(f"| {s} | +0 ~1 -0 |" for s in stacks)
    return {
        "number": number,
        "state": "open",
        "user": _BOT,
        "changed_files": 0,
        "title": f"Drift in {env}: {len(stacks)} stack(s)",
        "body": _BODY.format(rows=rows, more="").replace("dev", env).replace("1000", "900"),
        "head": {
            "sha": _HEAD,
            "ref": f"shipmate/drift/{env}/900-1",
            "repo": {"full_name": _REPO},
        },
        "base": {"ref": "main"},
        **changes,
    }


def _check(stack, id_, *, env="dev", done=False, run=500, **record):
    external = {"plan_run": str(run), "pr": "7", **record}
    return {
        "id": id_,
        "name": f"shipmate / apply / {env} / {stack}",
        "app": {"id": _APP},
        "status": "completed" if done else "queued",
        "conclusion": "success" if done else None,
        "external_id": json.dumps(external),
    }


def _gate(state="pending", description="1 apply check(s) not done", run=500):
    return {
        "context": "shipmate / gate",
        "state": state,
        "description": description,
        "target_url": f"https://github.com/{_REPO}/actions/runs/{run}",
        "id": 5,
        "creator": 306306466,
    }


def _run_of(verb, id_, pr=7):
    return {
        "id": id_,
        "display_title": f"shipmate \u00b7 {verb} pr={pr} "
        + (f"ref={_HEAD} comment=11" if verb == "apply" else "ref= comment="),
        "event": "workflow_dispatch",
        "actor": _BOT,
        "status": "in_progress",
    }


class _GitHub:
    """A `run` answering each `gh` call from its fields and recording it in `calls`: `(method,
    path)`, with the body of a write, `("REFS", updates)` or `("STATE", number)`.

    `pulls` are the pull requests by number, listed by their head and base; `commits` the commit
    messages of each, oldest first; `checks`, `gates`, `runs`, `autoplans` and `on_tip` describe
    every head alike; `locks` maps `(env, stack)` to its holder and `states` a holder to its
    state. `fail` maps a string to how often a call holding it fails, None for always; `answers`
    replaces the answer of one path. `updates` applies `updateRefs` to `refs`."""

    def __init__(self):
        self.pulls, self.commits, self.refs = {}, {}, {}
        self.checks, self.gates = [_check("app", 1)], [_gate()]
        self.runs, self.autoplans, self.short = [], [], ()
        self.on_tip, self.created = False, "2026-01-09T12:00:00Z"
        self.locks, self.states = {}, {}
        self.fail, self.answers, self.calls = {}, {}, []

    def add(self, pull, *messages):
        """An open pull request at its branch; without `messages`, its record lists `app`."""
        self.pulls[pull["number"]] = pull
        self.commits[pull["number"]] = messages or (_message("app"),)
        self.refs[f"refs/heads/{pull['head']['ref']}"] = pull["head"]["sha"]

    @property
    def writes(self):
        return [c for c in self.calls if c[0] not in ("GET", "STATE")]

    def _failing(self, text):
        for needle, left in self.fail.items():
            if needle in text and left != 0:
                self.fail[needle] = None if left is None else left - 1
                raise SystemExit(f"command failed (1): gh api\nHTTP 422: {needle}")

    def __call__(self, args, stdin="", **_):
        assert args[:2] == ["gh", "api"], args
        if args[2] == "graphql":
            return self._graphql(args, stdin)
        if args[2] == "-X":
            method, path, body = args[3], args[4], json.loads(stdin)
            assert args[5:] == _JSON
            self.calls.append((method, path, body))
            self._failing(f"{method} {path}")
            return json.dumps({"sha": _NEW, "number": 70})
        path = args[3] if args[2] == "--paginate" else args[2]
        if args[3:4] != ["--jq"]:
            self.calls.append(("GET", path))
        self._failing(f"GET {path}")
        if path in self.answers:
            return json.dumps(self.answers[path])
        return self._read(path)

    def _graphql(self, args, stdin):
        if "--input" not in args:
            number = int(next(a for a in args if a.startswith("pr=")).removeprefix("pr="))
            self.calls.append(("STATE", number))
            self._failing(f"STATE {number}")
            closes = {"nodes": []}
            state = {"state": self.states[number], "headRefOid": _HEAD, "timelineItems": closes}
            return json.dumps(state)
        updates = json.loads(stdin)["variables"]["updates"]
        self.calls.append(("REFS", updates))
        self._failing("REFS")
        (u,) = updates
        if self.refs.get(u["name"], "0" * 40) != u["beforeOid"]:
            raise SystemExit("command failed (1): gh api graphql\ngh: refused")
        self.refs[u["name"]] = u["afterOid"]
        if u["afterOid"] == "0" * 40:
            del self.refs[u["name"]]
        return '{"data":{"updateRefs":{"clientMutationId":null}}}'

    def _listed(self, path, field, rows):
        total = len(rows) + (field in self.short)
        end = 100 * int(path.rpartition("&page=")[2])
        return json.dumps({"total_count": total, field.split()[0]: rows[end - 100 : end]})

    def _read(self, path):
        for pattern, answer in {
            rf"{_API}": lambda: "R_1\n",
            r"users/shipmate-test%5Bbot%5D": lambda: '{"id": 306306466}',
            rf"{_API}/git/matching-refs/(.*)": self._matching,
            rf"{_API}/git/ref/heads/main": lambda: json.dumps(
                {"ref": "refs/heads/main", "object": {"type": "commit", "sha": _TIP}}
            ),
            rf"{_API}/git/commits/{_TIP}": lambda: json.dumps({"tree": {"sha": _TREE}}),
            rf"{_API}/git/commits/(\d+)": self._lock,
            rf"{_API}/pulls\?(.*)": self._open_pulls,
            rf"{_API}/pulls/(\d+)": lambda n: json.dumps(self.pulls[int(n)]),
            rf"{_API}/pulls/(\d+)/commits\?per_page=100&page=1": lambda n: json.dumps(
                [{"commit": {"message": m}} for m in self.commits[int(n)]]
            ),
            rf"{_API}/commits/{_HEAD}/check-runs\?.*": lambda: self._listed(
                path, "check_runs", self.checks
            ),
            rf"{_API}/commits/{_HEAD}/statuses\?per_page=100": lambda: "".join(
                json.dumps(g) + "\n" for g in self.gates
            ),
            rf"{_LISTED_RUNS}workflow_dispatch&status=(\w+)&.*": (
                lambda status: self._listed(
                    path,
                    "workflow_runs dispatched",
                    self.runs if status == "in_progress" else [],
                )
            ),
            rf"{_LISTED_RUNS}pull_request_target&head_sha={_HEAD}&.*": (
                lambda: self._listed(path, "workflow_runs auto", self.autoplans)
            ),
            rf"{_API}/actions/runs/500": lambda: json.dumps({"created_at": self.created}),
            rf"{_API}/compare/{_TIP}\.\.\.{_HEAD}\?per_page=1": lambda: json.dumps(
                {"merge_base_commit": {"sha": _TIP if self.on_tip else _TREE}}
            ),
        }.items():
            if match := re.fullmatch(pattern, path):
                return answer(*match.groups())
        raise AssertionError(path)

    def _matching(self, prefix):
        locks = {
            f"refs/shipmate/locks/{env}/{hashlib.sha256(stack.encode()).hexdigest()}": f"{i:040}"
            for i, (env, stack) in enumerate(self.locks, 1)
        }
        rows = {**self.refs, **locks}
        return json.dumps(
            [
                {"ref": r, "object": {"type": "commit", "sha": sha}}
                for r, sha in rows.items()
                if r.startswith(f"refs/{prefix}")
            ]
        )

    def _lock(self, sha):
        (env, stack), holder = list(self.locks.items())[int(sha) - 1]
        record = {"pr": holder, "acquisition": "1.1", "cells": [{"env": env, "stack": stack}]}
        message = "not a record" if holder is None else json.dumps(record)
        return json.dumps({"message": message, "committer": {"date": "2026-01-09T00:00:00Z"}})

    def _open_pulls(self, query):
        want = dict(urllib.parse.parse_qsl(query))
        assert (want["state"], want["base"], want["per_page"]) == ("open", "main", "100")
        return json.dumps(
            [
                {"number": n, "head": p["head"]}
                for n, p in self.pulls.items()
                if f"acme:{p['head']['ref']}" == want["head"]
            ]
        )


@pytest.fixture
def github(monkeypatch, tmp_path):
    for name, value in {
        "GITHUB_REPOSITORY": _REPO,
        "GITHUB_SERVER_URL": "https://github.com",
        "GITHUB_RUN_ID": "1000",
        "GITHUB_RUN_ATTEMPT": "2",
        "GITHUB_SHA": _TIP,
        "GITHUB_OUTPUT": str(tmp_path / "output"),
        "SHIPMATE_APP_SLUG": "shipmate-test",
        "SHIPMATE_APP_ID": str(_APP),
        "SHIPMATE_DEFAULT_BRANCH": "main",
        "SHIPMATE_CELLS_DIR": str(tmp_path / "drift"),
    }.items():
        monkeypatch.setenv(name, value)
    _tree(monkeypatch, "app", "dns", "web")
    gh = _GitHub()
    monkeypatch.setattr(_shipmate, "run", gh)
    monkeypatch.setattr(_shipmate, "_sleep", lambda _: None)
    return gh


def _tree(monkeypatch, *stacks, envs=("dev", "prod")):
    cells = [{"environment": e, "stack": s} for e in envs for s in stacks]
    monkeypatch.setenv("SHIPMATE_TREE_CELLS", json.dumps(cells))


def _sweep(tmp_path, *cells):
    """Run a fresh `drift-pulls` over `cells`; `(exit code or None, the replan output)`."""
    for i, cell in enumerate(cells):
        d = tmp_path / "drift" / f"drift-summary.{i:03}"
        d.mkdir(parents=True)
        (d / "cell.json").write_text(json.dumps(cell), encoding="utf-8")
    module = load_script("drift-pulls")
    module._now = lambda: datetime.datetime(2026, 1, 10, tzinfo=datetime.UTC)
    code = None
    try:
        module.main()
    except SystemExit as exc:
        code = exc.code
    out = tmp_path / "output"
    return code, out.read_text(encoding="utf-8") if out.exists() else None


def _refs(before, after, branch=_BRANCH, *, force=False):
    update = {"name": f"refs/heads/{branch}", "beforeOid": before, "afterOid": after}
    return ("REFS", [{**update, "force": force}])


def _commit(message, tree=_TREE):
    body = {"message": message, "tree": tree, "parents": [_TIP]}
    return ("POST", f"{_API}/git/commits", body)


def _listing(branch=_BRANCH):
    head = urllib.parse.quote(f"acme:{branch}", safe="")
    return ("GET", f"{_API}/pulls?state=open&head={head}&base=main&per_page=100")


_ZERO = "0" * 40
_BRANCHES = ("GET", f"{_API}/git/matching-refs/heads/shipmate/drift/")
_ROW = "| app | +0 ~1 -0 |"
_OPEN = (
    "POST",
    f"{_API}/pulls",
    {
        "title": "Drift in dev: 1 stack(s)",
        "head": _OPENED,
        "base": "main",
        "body": _body(_ROW),
    },
)


def test_nothing_drifted_and_no_pull_request_reads_the_branches_alone(github, tmp_path, capsys):
    """A failed cell counts as not swept. Mutations: list the branches twice; read the default
    branch or the locks without need; open on an empty target -- each red."""
    cells = (_CLEAN, _cell("dns", plan_ok=False, drifted=False))
    assert _sweep(tmp_path, *cells) == (None, "replan=\n")
    assert github.calls == [_BRANCHES]
    assert capsys.readouterr() == ("loaded 2 drift cell summaries\n", "")


def test_drift_opens_a_pull_request_on_the_live_head(github, tmp_path, monkeypatch):
    """Every call in order; the sweep planned an older commit than the live head. Mutations: use
    `GITHUB_SHA` as the parent; swap the ref and the pull request; open a draft; skip the lock
    read -- each red."""
    monkeypatch.setenv("GITHUB_SHA", _SWEPT)
    assert _sweep(tmp_path, _cell("app"), _cell("dns", drifted=False)) == (None, "replan=\n")
    assert github.calls == [
        _BRANCHES,
        ("GET", f"{_API}/git/matching-refs/shipmate/locks/dev/"),
        ("GET", f"{_API}/git/ref/heads/main"),
        ("GET", f"{_API}/git/commits/{_TIP}"),
        _commit(_message("app")),
        _refs(_ZERO, _NEW, _OPENED),
        _OPEN,
    ]


def test_a_new_cell_rebuilds_with_one_comment_before_the_move(github, tmp_path):
    """Mutations: move before the comment; drop `force`; name every listed stack in the comment --
    each red."""
    github.add(_pull())
    assert _sweep(tmp_path, _cell("app"), _cell("dns")) == (None, "replan=\n")
    row = "| dns | +0 ~1 -0 |"
    assert github.writes == [
        _commit(_message("app", "dns")),
        ("POST", f"{_API}/issues/7/comments", {"body": "New drift in dev: dns."}),
        _refs(_HEAD, _NEW, force=True),
        (
            "PATCH",
            f"{_API}/pulls/7",
            {"title": "Drift in dev: 2 stack(s)", "body": _body(_ROW, row)},
        ),
    ]


def test_new_counts_rebuild_without_a_comment(github, tmp_path):
    """Mutation: comment on every rebuild -- red."""
    github.add(_pull())
    assert _sweep(tmp_path, _cell("app", change=2)) == (None, "replan=\n")
    assert github.writes == [
        _commit(_message("app", change=2)),
        _refs(_HEAD, _NEW, force=True),
        (
            "PATCH",
            f"{_API}/pulls/7",
            {"title": "Drift in dev: 1 stack(s)", "body": _body("| app | +0 ~2 -0 |")},
        ),
    ]


def test_a_refused_move_fails_the_environment_and_patches_nothing(
    github, tmp_path, monkeypatch, capsys
):
    """Someone pushed after the pull request was read, and a second read shows the push. Mutations:
    read the head again before the move (the push is lost); swallow the failure (the body is
    patched) -- each red."""
    github.add(_pull())
    github.refs[f"refs/heads/{_BRANCH}"] = _SWEPT

    def pushed_after_the_read(args, stdin="", **_):
        out = github(args, stdin)
        if args[2] == f"{_API}/pulls/7":
            github.pulls[7] = _pull(head={**_pull()["head"], "sha": _SWEPT})
        return out

    monkeypatch.setattr(_shipmate, "run", pushed_after_the_read)
    code, replan = _sweep(tmp_path, _cell("app", change=2))
    assert (code, replan) == (
        "::error::drift reporting failed for: dev (#7)",
        "replan=\n",
    )
    assert github.writes == [_commit(_message("app", change=2)), _refs(_HEAD, _NEW, force=True)]
    assert capsys.readouterr().out == (
        "loaded 1 drift cell summaries\n"
        "::error::drift reporting failed for dev (#7): command failed (1): gh api graphql | "
        "gh: refused\n"
    )


def test_a_pull_request_closed_during_its_rebuild_fails_the_environment(
    github, tmp_path, monkeypatch, capsys
):
    """Its own run closed it before the move. Mutations: do not read it again; read it before the
    move -- the body is patched, each red."""
    github.add(_pull())
    real = github._graphql

    def closed_meanwhile(args, stdin):
        github.pulls[7] = _pull(state="closed")
        return real(args, stdin)

    monkeypatch.setattr(github, "_graphql", closed_meanwhile)
    assert _sweep(tmp_path, _cell("app", change=2)) == (
        "::error::drift reporting failed for: dev (#7)",
        "replan=\n",
    )
    assert github.writes == [_commit(_message("app", change=2)), _refs(_HEAD, _NEW, force=True)]
    assert capsys.readouterr().out.splitlines()[1:] == [
        (
            "::error::drift reporting failed for dev (#7): it closed during its rebuild; the next "
            "sweep that finds the drift opens a new one"
        )
    ]


def test_a_move_that_landed_under_a_failed_answer_is_done(github, tmp_path, monkeypatch):
    """Mutation: raise on any failed `updateRefs` in `_move` -- red."""
    github.add(_pull())
    real = github._graphql

    def answered_502(args, stdin):
        real(args, stdin)
        raise SystemExit("command failed (1): gh api graphql\nHTTP 502")

    monkeypatch.setattr(github, "_graphql", answered_502)
    assert _sweep(tmp_path, _cell("app", change=2)) == (None, "replan=\n")
    assert [c[0] for c in github.writes] == ["POST", "REFS", "PATCH"]


@pytest.mark.parametrize("why", ["HTTP 502", "HTTP 403: secondary rate limit"])
def test_a_move_that_did_not_land_is_sent_again(github, tmp_path, monkeypatch, why):
    """It is conditional on the head that was read, so it may repeat. Mutation: call `attempt`
    once in `_move` -- red."""
    github.add(_pull())
    real, answers = github._graphql, [why]

    def refused_once(args, stdin):
        if answers:
            raise SystemExit(f"command failed (1): gh api graphql\n{answers.pop()}")
        return real(args, stdin)

    monkeypatch.setattr(github, "_graphql", refused_once)
    assert _sweep(tmp_path, _cell("app", change=2)) == (None, "replan=\n")
    assert [c[0] for c in github.writes] == ["POST", "REFS", "PATCH"]


@pytest.mark.parametrize(
    ("holder", "state", "opened"),
    [(41, "OPEN", False), (41, "MERGED", True), (41, "CLOSED", True), (None, None, True)],
)
def test_only_an_open_holders_cell_is_left_out(github, tmp_path, capsys, holder, state, opened):
    """Mutations: read no lock (the open holder's cell is reported); treat every holder as open;
    treat an unknown holder as open; leave the notice out, or print it without a cell -- each
    red."""
    github.locks, github.states = {("dev", "app"): holder}, {41: state}
    assert _sweep(tmp_path, _cell("app")) == (None, "replan=\n")
    assert (_OPEN in github.writes, bool(github.writes)) == (opened, opened)
    notice = "::notice::drift in dev not reported, an open pull request holds the lock: app (#41)"
    assert capsys.readouterr().out.splitlines()[1:] == ([] if opened else [notice])


def test_an_unchanged_pull_request_gets_no_write(github, tmp_path, monkeypatch):
    """Only the run link of the body differs, and GitHub answers CRLF for a body edited in the
    browser. Mutations: compare the whole body; compare it raw; patch always -- each red."""
    pull = _pull()
    github.add({**pull, "body": pull["body"].replace("\n", "\r\n") + "\r\n"})
    assert _sweep(tmp_path, _cell("app")) == (None, "replan=\n")
    assert github.writes == []


@pytest.mark.parametrize(
    "changes", [{"title": "mine"}, {"body": None}, {"body": "gone\n\nlast line"}]
)
def test_an_edited_title_or_body_is_written_again(github, tmp_path, changes):
    """Mutations: compare the title, or the body, alone; patch only on a rebuild -- each red."""
    github.add(_pull(**changes))
    assert _sweep(tmp_path, _cell("app")) == (None, "replan=\n")
    text = {"title": "Drift in dev: 1 stack(s)", "body": _body(_ROW)}
    assert github.writes == [("PATCH", f"{_API}/pulls/7", text)]


#: What the head of an unchanged pull request shows -> whether it is planned again.
_REPLANS = {
    "a fresh pending plan": ({}, False),
    "no gate": ({"gates": []}, True),
    "a green gate": ({"gates": [_gate("success"), _gate()]}, True),
    "a publish hold": (
        {
            "gates": [
                _gate(
                    description="Plan run 500 holds this while it publishes; if that run has "
                    "ended, re-plan (comment shipmate plan or push)"
                )
            ]
        },
        True,
    ),
    "a failed gate on the tip": ({"gates": [_gate("failure")], "on_tip": True}, True),
    "every check done": ({"checks": [_check("app", 1, done=True)]}, True),
    "an old plan": ({"created": "2026-01-04T23:59:59Z"}, True),
    "a check with no record": ({"checks": [{**_check("app", 1), "external_id": ""}]}, True),
    "a live dispatched plan": ({"gates": [], "runs": [_run_of("plan", 501)]}, False),
    "a live plan of another": ({"gates": [], "runs": [_run_of("plan", 501, pr=8)]}, True),
    "a live autoplan": ({"gates": [], "autoplans": [{"id": 501, "status": "queued"}]}, False),
    "an ended autoplan": ({"gates": [], "autoplans": [{"id": 501, "status": "completed"}]}, True),
}


@pytest.mark.parametrize("name", _REPLANS)
def test_the_head_of_the_pull_request_decides_a_replan(github, tmp_path, capsys, name):
    """Mutations: read a missing gate or a hold as pending, or no head as on the tip; drop either
    plan listing;
    count an ended autoplan as live; read an unknown plan age as 0; drop the age -- each red."""
    fields, replan = _REPLANS[name]
    github.add(_pull())
    for field, value in fields.items():
        setattr(github, field, value)
    assert _sweep(tmp_path, _cell("app")) == (None, "replan=7\n" if replan else "replan=\n")
    assert github.writes == []
    assert capsys.readouterr() == ("loaded 1 drift cell summaries\n", "")


@pytest.mark.parametrize(
    ("status", "answer"),
    [
        ("HTTP 404", (None, "replan=7\n")),
        ("HTTP 403", ("::error::drift reporting failed for: dev (#7)", "replan=\n")),
    ],
)
def test_only_a_deleted_plan_run_is_planned_again(github, tmp_path, monkeypatch, status, answer):
    """Mutations: raise on a 404 too -- the environment fails on every sweep; read any failure as
    deleted -- each red."""
    github.add(_pull())
    path = f"{_API}/actions/runs/500"

    def refused(args, stdin="", **_):
        if args[2] == path:
            raise SystemExit(f"command failed (1): gh api {path}\ngh: refused ({status})")
        return github(args, stdin)

    monkeypatch.setattr(_shipmate, "run", refused)
    assert _sweep(tmp_path, _cell("app")) == answer
    assert github.writes == []


def test_the_oldest_plan_run_sets_the_age(github, tmp_path):
    """Run 500 is older than run 1000. Mutations: take the highest run; compare the ids as text --
    each red."""
    github.add(_pull(stacks=("app", "dns")), _message("app", "dns"))
    github.checks = [_check("app", 1), _check("dns", 2, run=1000)]
    github.created = "2026-01-04T23:59:59Z"
    github.answers = {f"{_API}/actions/runs/1000": {"created_at": "2026-01-09T12:00:00Z"}}
    assert _sweep(tmp_path, _cell("app"), _cell("dns")) == (None, "replan=7\n")


def test_a_replan_writes_an_edited_title_again(github, tmp_path):
    """Mutation: skip the `PATCH` on `replan` -- red."""
    github.add(_pull(title="mine"))
    github.gates = []
    assert _sweep(tmp_path, _cell("app")) == (None, "replan=7\n")
    text = {"title": "Drift in dev: 1 stack(s)", "body": _body(_ROW)}
    assert github.writes == [("PATCH", f"{_API}/pulls/7", text)]


def test_an_open_check_of_another_environment_is_not_this_ones(github, tmp_path):
    """Mutation: keep every environment's stacks in `unfinished` -- no re-plan, red."""
    github.add(_pull())
    github.checks = [_check("app", 1, done=True), _check("app", 2, env="prod")]
    assert _sweep(tmp_path, _cell("app")) == (None, "replan=7\n")


def test_a_failed_gate_behind_the_live_head_rebuilds(github, tmp_path):
    """Mutation: read `on_tip` as always true -- a re-plan, red."""
    github.add(_pull())
    github.gates = [_gate("failure")]
    assert _sweep(tmp_path, _cell("app")) == (None, "replan=\n")
    assert github.writes == [_commit(_message("app")), _refs(_HEAD, _NEW, force=True)]


def test_a_partly_applied_pull_request_that_drifted_again_is_planned_again(github, tmp_path):
    """`app` was applied by the pull request itself, whose lock is still there. Mutation: pass 0
    for the pull request's number to `cell-lock.foreign` -- its own lock hides the cell, red."""
    github.add(_pull(stacks=("app", "dns")), _message("app", "dns"))
    github.checks = [_check("app", 1, done=True), _check("dns", 2)]
    github.locks, github.states = {("dev", "app"): 7}, {7: "OPEN"}
    assert _sweep(tmp_path, _cell("app"), _cell("dns")) == (None, "replan=7\n")


def test_a_cell_another_open_pull_request_locks_since_is_not_compared(github, tmp_path):
    """`app` is locked by #41, drifted with other counts, its plan is behind and expired. Mutations:
    ignore `foreign` in `behind`; age the foreign cell's plan -- each red."""
    github.add(_pull(stacks=("app", "dns")), _message("app", "dns"))
    github.checks = [_check("app", 1, behind=True), _check("dns", 2, done=True)]
    github.created = "2025-12-01T00:00:00Z"
    github.locks, github.states = {("dev", "app"): 41}, {41: "OPEN"}
    assert _sweep(tmp_path, _cell("app", change=9)) == (None, "replan=\n")
    assert github.writes == []


def test_new_drift_another_open_pull_request_locks_is_not_added(github, tmp_path, capsys):
    """The notice names it, not the listed `app`, which #42 has locked. Mutations: read the locks
    of the listed cells alone (`dns` is added); name every locked cell; leave the notice out --
    each red."""
    github.add(_pull())
    github.locks = {("dev", "app"): 42, ("dev", "dns"): 41}
    github.states = {41: "OPEN", 42: "OPEN"}
    assert _sweep(tmp_path, _cell("app"), _cell("dns")) == (None, "replan=\n")
    assert github.writes == []
    assert capsys.readouterr().out.splitlines()[1:] == [
        "::notice::drift in dev not reported, an open pull request holds the lock: dns (#41)"
    ]


@pytest.mark.parametrize(
    ("cells", "check"),
    [((_CLEAN,), _check("app", 1)), ((), _check("app", 1, behind=True))],
    ids=["clean", "not visited"],
)
def test_a_listed_cell_another_open_pull_request_locks_causes_no_write(
    github, tmp_path, capsys, cells, check
):
    """It would be planned again, or rebuilt. Mutation: read the locks of this sweep's drifted
    cells alone -- both red."""
    github.add(_pull())
    github.checks = [check]
    github.locks, github.states = {("dev", "app"): 41}, {41: "OPEN"}
    assert _sweep(tmp_path, *cells) == (None, "replan=\n")
    assert github.writes == []
    assert len(capsys.readouterr().out.splitlines()) == 1


def test_a_listed_cell_behind_the_default_branch_rebuilds(github, tmp_path):
    """A sweep that did not visit it still does. A check of another environment says nothing here.
    Mutations: read no `behind` record; read every environment's -- red on the second sweep."""
    github.add(_pull())
    github.checks = [_check("app", 1), _check("app", 2, env="prod", behind=True)]
    assert _sweep(tmp_path) == (None, "replan=\n")
    assert github.writes == []
    github.checks = [_check("app", 1, behind=True)]
    assert _sweep(tmp_path) == (None, "replan=\n" * 2)
    assert github.writes == [_commit(_message("app")), _refs(_HEAD, _NEW, force=True)]


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        ({"runs": [_run_of("apply", 501)]}, "an apply of it is live"),
        ({"short": ("workflow_runs dispatched",)}, "its runs could not all be listed"),
        ({"short": ("workflow_runs auto",)}, "its runs could not all be listed"),
        ({"fail": {"status=queued": None}}, "its runs could not all be listed"),
        ({"fail": {"event=pull_request_target": None}}, "its runs could not all be listed"),
    ],
)
def test_a_live_apply_or_an_incomplete_listing_leaves_it_alone(
    github, tmp_path, capsys, fields, reason
):
    """It would be rebuilt, retitled and planned again. Mutations: drop the apply check; drop
    `counted=True` from each listing; ignore a None autoplan listing -- each red."""
    github.add(_pull(title="mine"))
    github.gates = []
    for field, value in fields.items():
        setattr(github, field, value)
    assert _sweep(tmp_path, _cell("app"), _cell("dns")) == (None, "replan=\n")
    assert github.writes == []
    assert capsys.readouterr().out.splitlines()[1:] == [
        f"::notice::drift pull request #7 is left alone: {reason}"
    ]


@pytest.mark.parametrize("nth", [1, 2], ids=["applies", "plans"])
def test_each_run_listing_is_counted(github, tmp_path, monkeypatch, capsys, nth):
    """The applies are listed first, then the plans, and only one of the two is short. Mutation:
    drop `counted=True` from that one -- a re-plan, red for its own case."""
    github.add(_pull())
    github.gates = []
    seen = []

    def short_once(args, stdin="", **_):
        github.short = ()
        if "status=in_progress" in args[-1]:
            seen.append(args)
            if len(seen) == nth:
                github.short = ("workflow_runs dispatched",)
        return github(args, stdin)

    monkeypatch.setattr(_shipmate, "run", short_once)
    assert _sweep(tmp_path, _cell("app")) == (None, "replan=\n")
    assert len(seen) == 2
    assert capsys.readouterr().out.splitlines()[1:] == [
        "::notice::drift pull request #7 is left alone: its runs could not all be listed"
    ]


def test_a_removed_cell_leaves_the_list_only_on_the_live_head(
    github, tmp_path, monkeypatch, capsys
):
    """A stale sweep, then a `null` tree, then the live one, all without a cell of `dev`. Only the
    stale one says so, once for both pull requests. Mutations: skip the head comparison; read
    `null` as an empty tree; visit only the swept environments; leave the notice out; print it for
    a `null` tree, for a live one or per environment -- each red."""
    github.add(_pull(8, env="prod"), _message("app", env="prod"))
    _tree(monkeypatch, "dns")
    github.add(_pull())
    github.checks += [_check("app", 2, env="prod")]
    loaded = "loaded 0 drift cell summaries"
    monkeypatch.setenv("GITHUB_SHA", _SWEPT)
    assert _sweep(tmp_path) == (None, "replan=\n")
    assert capsys.readouterr().out.splitlines() == [
        loaded,
        (
            f"::notice::this sweep planned {_SWEPT} but the default branch is at {_TIP}, so no "
            "listed cell was checked for removal"
        ),
    ]
    live = os.environ["SHIPMATE_TREE_CELLS"]
    monkeypatch.setenv("SHIPMATE_TREE_CELLS", "null")
    assert _sweep(tmp_path) == (None, "replan=\n" * 2)
    monkeypatch.setenv("GITHUB_SHA", _TIP)
    assert _sweep(tmp_path) == (None, "replan=\n" * 3)
    assert github.writes == []
    assert capsys.readouterr().out.splitlines() == [loaded] * 2
    monkeypatch.setenv("SHIPMATE_TREE_CELLS", live)
    assert _sweep(tmp_path) == (None, "replan=\n" * 4)
    assert github.writes[:2] == [_commit(_message()), _refs(_HEAD, _NEW, force=True)]
    assert capsys.readouterr().out.splitlines() == [loaded]


def test_the_last_cell_of_a_removed_environment_leaves_too(github, tmp_path, monkeypatch):
    """The pull request is left to close on its green gate. Mutations: read an environment the
    tree lacks as an unknown tree (no write); close on an empty target -- each red."""
    _tree(monkeypatch, "app", envs=("prod",))
    github.add(_pull())
    assert _sweep(tmp_path) == (None, "replan=\n")
    body = _body().replace("| --- | --- |\n\n\n", "| --- | --- |\n\n")
    assert github.writes == [
        _commit(_message()),
        _refs(_HEAD, _NEW, force=True),
        ("PATCH", f"{_API}/pulls/7", {"title": "Drift in dev: 0 stack(s)", "body": body}),
    ]


def test_an_unread_default_head_fails_the_run_and_drops_no_cell(github, tmp_path, monkeypatch):
    """Mutations: let the failure escape `main` (no `replan`); swallow it (exit 0) -- each red."""
    _tree(monkeypatch, "dns")
    github.add(_pull())
    github.gates = []
    github.fail = {"git/ref/heads/main": None}
    assert _sweep(tmp_path) == (
        "::error::drift reporting failed for: the default branch head",
        "replan=7\n",
    )
    assert github.writes == []


def test_an_unread_default_head_is_not_compared(github, tmp_path):
    """Mutations: compare without a head (that call fails the environment); read an unknown head
    as moved (a rebuild) -- each red."""
    github.add(_pull())
    github.gates, github.fail = [_gate("failure")], {"git/ref/heads/main": 1}
    assert _sweep(tmp_path, _cell("app")) == (
        "::error::drift reporting failed for: the default branch head",
        "replan=7\n",
    )
    assert not [c for c in github.calls if "/compare/" in c[1]]
    assert github.writes == []


def test_an_unread_default_head_is_read_again_for_a_commit(github, tmp_path):
    """Mutation: commit on the head that was not read -- red."""
    github.add(_pull())
    github.fail = {"git/ref/heads/main": 1}
    assert _sweep(tmp_path, _cell("app", change=2)) == (
        "::error::drift reporting failed for: the default branch head",
        "replan=\n",
    )
    assert github.writes[0] == _commit(_message("app", change=2))


@pytest.mark.parametrize(
    ("cells", "autoplans", "said"),
    [
        (("app",), [], True),
        (("app", "dns"), [], False),
        (("app",), [{"id": 501, "status": "queued"}], False),
    ],
    ids=["part of the list", "the whole list", "a live plan"],
)
def test_a_failed_gate_left_alone_is_named(github, tmp_path, capsys, cells, autoplans, said):
    """Mutations: drop the notice; drop `live_plan` from its condition -- each red."""
    github.add(_pull(stacks=("app", "dns")), _message("app", "dns"))
    github.checks = [_check("app", 1), _check("dns", 2)]
    github.gates, github.autoplans, github.on_tip = [_gate("failure")], autoplans, True
    _sweep(tmp_path, *(_cell(c) for c in cells))
    notice = (
        "::notice::drift pull request #7 has a failed gate and is not planned again: this sweep "
        "did not plan every stack it lists; comment shipmate plan on it\n"
    )
    assert (notice in capsys.readouterr().out) == said


def test_a_rebuild_uses_the_default_head_already_read(github, tmp_path):
    """Mutation: read the head again in `_commit` -- red."""
    github.add(_pull())
    assert _sweep(tmp_path, _cell("app", change=2)) == (None, "replan=\n")
    assert github.calls.count(("GET", f"{_API}/git/ref/heads/main")) == 1
    assert github.writes[0] == _commit(_message("app", change=2))


def test_a_failed_patch_keeps_the_replan(github, tmp_path):
    """Mutations: record the number after the `PATCH` (no `replan`); swallow the failure (exit 0)
    -- each red."""
    github.add(_pull(title="mine"))
    github.gates, github.fail = [], {f"PATCH {_API}/pulls/7": None}
    assert _sweep(tmp_path, _cell("app")) == (
        "::error::drift reporting failed for: dev (#7)",
        "replan=7\n",
    )


_MERGE = "Merge branch 'main' into shipmate/drift/dev/900-1"


def test_the_newest_record_of_the_environment_is_read(github, tmp_path):
    """After "Update branch" the newest commit holds none, and one of another environment does not
    count. Mutations: read the oldest record; read the newest commit alone; drop the environment
    comparison -- each red."""
    older, other = _message("app", "dns", "web"), _message("dns", env="prod")
    github.add(_pull(), older, _message("app"), other, _MERGE)
    github.gates = []
    assert _sweep(tmp_path, _cell("app")) == (None, "replan=7\n")
    assert github.writes == []


def test_the_commits_are_read_past_the_first_page(github, tmp_path):
    """Mutation: read one page -- the older record, red."""
    path = f"{_API}/pulls/7/commits?per_page=100&page="
    github.add(_pull())
    github.answers = {
        f"{path}1": [{"commit": {"message": _message("web")}}] * 100,
        f"{path}2": [{"commit": {"message": _message("app")}}],
    }
    assert _sweep(tmp_path, _cell("app")) == (None, "replan=\n")
    assert github.writes == []


def test_a_pull_request_without_a_record_is_left_alone(github, tmp_path, capsys):
    """Its own plan refuses it with the remedy. Mutations: read no record as an empty one; open a
    second pull request -- each red."""
    github.add(_pull(), _MERGE)
    assert _sweep(tmp_path, _cell("app")) == (None, "replan=\n")
    assert github.writes == []
    assert capsys.readouterr().err == (
        "::warning::drift pull request #7 holds no readable drift record for dev, so it is left "
        "alone; its plan names the remedy\n"
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"user": {"login": "octocat"}},
        {"changed_files": 1},
        {"base": {"ref": "feature"}},
        {"state": "closed"},
    ],
)
def test_any_other_pull_request_on_a_drift_branch_gets_no_write(github, tmp_path, changes):
    """The environment gets a pull request of its own beside it. Mutations: drop `is_ours`; drop
    `is_drift_pull`; drop the state -- each red."""
    github.add(_pull(**changes))
    assert _sweep(tmp_path, _cell("app")) == (None, "replan=\n")
    assert github.writes == [_commit(_message("app")), _refs(_ZERO, _NEW, _OPENED), _OPEN]


def test_a_listing_of_another_branch_is_not_this_branchs(github, tmp_path):
    """GitHub ignores a malformed `head` filter and lists every open pull request. Mutation: drop
    the `head.ref` comparison -- #8 reads as the drift pull request, red."""
    github.refs[f"refs/heads/{_BRANCH}"] = _HEAD
    other = _pull(8)
    other["head"] = {**other["head"], "ref": "shipmate/drift/prod/3-1"}
    github.pulls[8], github.commits[8] = other, (_message("app"),)
    github.answers = {_listing()[1]: [{"number": 8, "head": other["head"]}]}
    assert _sweep(tmp_path, _cell("app")) == (None, "replan=\n")
    assert github.writes == [_commit(_message("app")), _refs(_ZERO, _NEW, _OPENED), _OPEN]


def test_the_lowest_of_two_pull_requests_is_kept(github, tmp_path, capsys):
    """Listed newest first. Mutations: keep the first listed; keep the highest -- each red."""
    second = _pull(9, title="mine")
    second["head"] = {**second["head"], "ref": "shipmate/drift/dev/100-1"}
    github.add(second)
    github.add(_pull())
    github.gates = []
    assert _sweep(tmp_path, _cell("app")) == (None, "replan=7\n")
    assert github.writes == []
    assert capsys.readouterr().err == (
        "::warning::dev has two open drift pull requests; only #7 is kept up to date, close #9\n"
    )


_LISTED = {"number": 7, "head": {"ref": _BRANCH}}
_NOT_SHORT = f"ValueError('the pull requests from {_BRANCH} are not a short list')"


@pytest.mark.parametrize(
    ("fail", "answers", "why"),
    [
        ("matching-refs/heads", {}, None),
        ("GET repos/acme/demo/pulls?", {}, None),
        (f"GET {_API}/pulls/7", {}, None),
        (
            "",
            {_BRANCHES[1]: {"message": "moved"}},
            'matching-refs answered {"message": "moved"}, not a list',
        ),
        ("", {_listing()[1]: {"message": "moved"}}, _NOT_SHORT),
        ("", {_listing()[1]: {}}, _NOT_SHORT),
        ("", {_listing()[1]: [_LISTED] * 100}, _NOT_SHORT),
        (
            "",
            {f"{_API}/pulls/7": {**_pull(), "changed_files": None}},
            "ValueError('pull request #7 has no changed file count')",
        ),
    ],
)
def test_an_unreadable_listing_opens_nothing_and_fails_the_run(
    github, tmp_path, fail, answers, why
):
    """Drift in `prod` would open one. Mutations: read a failed listing as empty; drop the list
    check; drop the full-page check; drop the changed file check; leave the cause out -- each
    red."""
    github.add(_pull())
    github.fail, github.answers = {fail: None} if fail else {}, answers
    code, replan = _sweep(tmp_path, _cell("app"), {**_cell("app"), "environment": "prod"})
    assert code == (
        "::error::the open drift pull requests could not be read, so no drift was reported: "
        + (why or f"command failed (1): gh api | HTTP 422: {fail}")
    )
    assert (replan, github.writes) == (None, [])


def _in(env, *cells):
    return [{**c, "environment": env} for c in cells]


@pytest.mark.parametrize(
    ("fail", "failed"),
    [
        ({"matching-refs/shipmate/locks/dev/": None}, "dev"),
        ({"STATE 41": None}, "dev"),
        ({f"POST {_API}/git/commits": 1}, "dev"),
    ],
)
def test_one_environments_failure_does_not_stop_the_next(github, tmp_path, fail, failed):
    """`prod` has a pull request to plan again. Mutation: raise at once -- no `replan`, red."""
    github.locks, github.states = {("dev", "dns"): 41}, {41: "OPEN"}
    github.add(_pull(8, env="prod"), _message("app", env="prod"))
    github.checks, github.gates, github.fail = [_check("app", 1, env="prod")], [], fail
    cells = _in("dev", _cell("app"), _cell("dns")) + _in("prod", _cell("app"))
    assert _sweep(tmp_path, *cells) == (
        f"::error::drift reporting failed for: {failed}",
        "replan=8\n",
    )


@pytest.mark.parametrize("path", ["issues/7/comments", "pulls"])
@pytest.mark.parametrize(("why", "sent"), [("HTTP 502", 1), ("HTTP 403: secondary rate limit", 2)])
def test_a_create_is_sent_again_only_after_a_rate_limit(
    github, tmp_path, monkeypatch, path, why, sent
):
    """A 502 may hide a comment or pull request that was created. Mutations: send either through
    `write_retried`, or with no retry -- each red."""
    if path != "pulls":
        github.add(_pull())
    posts = []

    def refused_once(args, stdin="", **_):
        if args[2:5] == ["-X", "POST", f"{_API}/{path}"]:
            posts.append(args)
            if len(posts) == 1:
                raise SystemExit(f"command failed (1): gh api\n{why}")
        return github(args, stdin)

    monkeypatch.setattr(_shipmate, "run", refused_once)
    monkeypatch.setitem(_shipmate.rate_limit_spent, "waits", 0)
    code, _ = _sweep(tmp_path, _cell("app"), _cell("dns"))
    assert (code is None, len(posts)) == (sent == 2, sent)


def _after_a_failed_create(github, tmp_path):
    code, _ = _sweep(tmp_path, _cell("app"))
    assert github.writes[:3] == [_commit(_message("app")), _refs(_ZERO, _NEW, _OPENED), _OPEN]
    at = github.calls.index(_OPEN)
    return code, github.calls[at + 1 :]


def test_a_failed_create_deletes_its_branch_after_a_read_shows_no_pull_request(github, tmp_path):
    """Mutations: delete without the read; never delete -- each red."""
    github.fail = {f"POST {_API}/pulls": None}
    code, after = _after_a_failed_create(github, tmp_path)
    assert code == "::error::drift reporting failed for: dev"
    assert after == [_listing(_OPENED), _refs(_NEW, _ZERO, _OPENED)]


def test_a_branch_delete_that_landed_under_a_failed_answer_is_done(
    github, tmp_path, monkeypatch, capsys
):
    """Mutation: answer None, not `ZERO`, for an absent ref in `cell-lock.update_ref` -- the error
    says the branch is left, red."""
    github.fail = {f"POST {_API}/pulls": None}
    real = github._graphql

    def delete_answered_502(args, stdin):
        out = real(args, stdin)
        if f"refs/heads/{_OPENED}" not in github.refs:
            raise SystemExit("command failed (1): gh api graphql\nHTTP 502")
        return out

    monkeypatch.setattr(github, "_graphql", delete_answered_502)
    _after_a_failed_create(github, tmp_path)
    assert capsys.readouterr().out.splitlines()[1:] == [
        (
            "::error::drift reporting failed for dev: command failed (1): gh api | HTTP 422: POST "
            f"{_API}/pulls"
        )
    ]


def test_a_failed_create_that_landed_keeps_the_pull_request(github, tmp_path):
    """Mutation: delete without the read -- the delete closes it, red."""
    github.fail = {f"POST {_API}/pulls": None}
    github.answers = {_listing(_OPENED)[1]: [{"number": 70, "head": {"ref": _OPENED}}]}
    assert _after_a_failed_create(github, tmp_path) == (None, [_listing(_OPENED)])


def test_a_failed_create_that_cannot_be_checked_leaves_and_names_the_branch(
    github, tmp_path, capsys
):
    """Mutation: read the failed listing as empty -- the branch goes, red."""
    github.fail = {f"POST {_API}/pulls": None, "GET repos/acme/demo/pulls?": None}
    code, after = _after_a_failed_create(github, tmp_path)
    assert (code, after) == ("::error::drift reporting failed for: dev", [_listing(_OPENED)])
    assert capsys.readouterr().out.splitlines()[1:] == [
        (
            f"::error::drift reporting failed for dev: command failed (1): gh api | HTTP 422: POST "
            f"{_API}/pulls; branch {_OPENED} is left: command failed (1): gh api | HTTP 422: GET "
            "repos/acme/demo/pulls?"
        )
    ]


def test_the_whole_body_of_an_awkward_stack(github, tmp_path):
    """A `|` ends a table cell, a backslash before it escapes the entity's `&`, and a mention
    notifies. Mutations: use `_md_name` alone; drop each of the three replacements -- each red."""
    cells = [
        _cell("a|b`c\\|d\ne@octocat", add=1, change=2, destroy=3),
        _cell("out", change=0),
    ]
    assert _sweep(tmp_path, *cells) == (None, "replan=\n")
    assert github.writes[-1][2]["body"] == _body(
        "| a&#124;b&#96;c&#92;&#124;d e@<!-- -->octocat | +1 ~2 -3 |",
        "| out | no add, change or destroy: see the plan |",
    )


def test_the_new_drift_comment_escapes_its_names(github, tmp_path):
    """Mutation: write the raw names -- red."""
    github.add(_pull())
    _sweep(tmp_path, _cell("x`@octocat"), _cell("dns"))
    assert github.writes[1][2] == {"body": "New drift in dev: dns, x&#96;@<!-- -->octocat."}


def test_drift_past_the_limit_is_counted(github, tmp_path):
    """Mutations: count every drifted stack; leave the sentence out -- each red."""
    stacks = [f"s{i:03}" for i in range(258)]
    _sweep(tmp_path, *[_cell(s) for s in stacks])
    assert github.writes[-1][2] == {
        **_OPEN[2],
        "title": "Drift in dev: 256 stack(s)",
        "body": _body(
            *[f"| {s} | +0 ~1 -0 |" for s in stacks[:256]],
            later=" 2 more drifted stack(s) wait for a later sweep.",
        ),
    }


def test_the_waiting_count_leaves_out_locked_cells_and_writes_nothing_alone(github, tmp_path):
    """A second drift file sees another count. Mutations: ignore `foreign` in `_waiting` (`3 more`
    on the open); put the count on a line of its own (the second sweep patches) -- each red."""
    stacks = [f"s{i:03}" for i in range(259)]
    github.locks, github.states = {("dev", stacks[258]): 41}, {41: "OPEN"}
    _sweep(tmp_path, *[_cell(s) for s in stacks])
    opened = github.writes[-1][2]
    assert opened["body"].splitlines()[-1] == (
        f"Found by [drift sweep]({_RUN_URL}). 2 more drifted stack(s) wait for a later sweep."
    )
    github.calls.clear()
    github.refs.clear()
    github.add(_pull(title=opened["title"], body=opened["body"]), _message(*stacks[:256]))
    github.checks = [_check(s, i) for i, s in enumerate(stacks[:256], 1)]
    (tmp_path / "drift" / "drift-summary.257" / "cell.json").unlink()
    assert _sweep(tmp_path) == (None, "replan=\n" * 2)
    assert github.writes == []


def test_a_body_and_a_comment_past_githubs_limit_drop_names_from_the_end():
    """Each `@` grows by 8 characters when escaped. Mutations: drop the limit; count
    one dropped row too few -- each red."""
    stacks = [f"{i:03}{'@' * 60}" for i in range(256)]
    cells = _listed(*stacks)
    body = dp._body("dev", cells, 0, _RUN_URL)
    kept = body.count("\n| ") - 2
    name = "@<!-- -->" * 60
    rows = [f"| {i:03}{name} | +0 ~1 -0 |" for i in range(kept + 1)]
    assert body == _body(*rows[:kept], more=f"and {256 - kept} more\n\n")
    assert len(body) <= 65_536 < len(_body(*rows, more=f"and {255 - kept} more\n\n"))
    comment = dp._new_drift("dev", stacks)
    shown = comment.count(name)

    def cut(n):
        names = ", ".join(f"{i:03}{name}" for i in range(n))
        return f"New drift in dev: {names}, and {256 - n} more."

    assert comment == cut(shown)
    assert len(comment) <= 65_536 < len(cut(shown + 1))


@pytest.mark.parametrize("value", [None, "", "[]", "{", '[{"stack": "app"}]'])
def test_an_unusable_tree_refuses_before_any_call(github, tmp_path, monkeypatch, value):
    """Every listed cell would read as no longer managed. Mutations: accept an empty list; read
    a parse failure as `null` -- each red."""
    if value is None:
        monkeypatch.delenv("SHIPMATE_TREE_CELLS")
    else:
        monkeypatch.setenv("SHIPMATE_TREE_CELLS", value)
    assert _sweep(tmp_path, _cell("app")) == (
        (
            "::error::drift-pulls needs every cell of the scanned tree as a non-empty JSON list in "
            f"SHIPMATE_TREE_CELLS, got {value or ''!r}"
        ),
        None,
    )
    assert github.calls == []


@pytest.mark.parametrize(
    ("name", "message"),
    [
        (
            "SHIPMATE_APP_SLUG",
            (
                "::error::SHIPMATE_APP_SLUG is empty; gate-status reads only the gate statuses the "
                "shipmate App created and cannot tell which those are"
            ),
        ),
        (
            "SHIPMATE_APP_ID",
            (
                "::error::SHIPMATE_APP_ID must be the shipmate App's decimal id (got: ''); see "
                "docs/github-app.md"
            ),
        ),
    ],
)
def test_an_empty_app_identity_refuses_before_any_call(
    github, tmp_path, monkeypatch, name, message
):
    """With an empty slug every pull request reads as someone else's, and each sweep would open
    another. Mutations: drop either check -- red."""
    monkeypatch.setenv(name, "")
    assert _sweep(tmp_path, _cell("app")) == (message, None)
    assert github.calls == []


@pytest.mark.parametrize(
    ("cell", "problem"),
    [
        ({**_cell("app"), "plan_ok": "false"}, "key 'plan_ok' must be bool, got str"),
        ({**_cell("app"), "drifted": "false"}, "key 'drifted' must be bool, got str"),
        (
            {},
            (
                "missing keys ['stack', 'environment', 'plan_ok', 'drifted', 'add', 'change', "
                "'destroy']"
            ),
        ),
    ],
)
def test_a_malformed_cell_refuses_before_any_call(github, tmp_path, cell, problem):
    """A truthy `"false"` reads as drift. Mutations: map either flag to `str` in `CELL_KEYS`; drop
    `stack` from it -- each red."""
    path = tmp_path / "drift" / "drift-summary.000" / "cell.json"
    assert _sweep(tmp_path, cell) == (
        (
            f"::error::cell summary {path} {problem} -- drift-cell and this script must be "
            "pinned at the same engine SHA"
        ),
        None,
    )
    assert github.calls == []


_DUE = "${{ !cancelled() && steps.report.outputs.replan != '' }}"


_FAILED_DISPATCH = (
    "::error::the plan dispatch for drift pull request #7 failed; the next sweep checks it again, "
    "or comment shipmate plan on it"
)
_UNSURE_DISPATCH = (
    "::warning::the plan dispatch for drift pull request #7 answered with an error, so a plan may "
    "have started; check the Actions tab before commenting shipmate plan on it. The next sweep "
    "checks it again."
)


def test_the_action_reports_then_mints_and_dispatches_when_a_plan_is_due():
    """Both conditional steps run after a report that failed for one environment. The mints are
    pinned in `test_app_token_mint_inputs.py`. Mutations: `success()` for `!cancelled()` on either
    step; pass the report token to the dispatch; drop the slug, the App id or `DISPATCH_REF`; add
    `continue-on-error` to the report; make `cells` optional -- each red."""
    _, _, report, mint, dispatch = action_steps("drift-pulls")
    assert report == {
        "name": "Open and update the drift pull requests",
        "id": "report",
        "shell": "bash",
        "env": {
            "GH_TOKEN": "${{ steps.token.outputs.token }}",
            "SHIPMATE_APP_SLUG": "${{ steps.token.outputs.app-slug }}",
            "SHIPMATE_APP_ID": "${{ inputs.app-id }}",
            "SHIPMATE_TREE_CELLS": "${{ inputs.cells }}",
            "SHIPMATE_DEFAULT_BRANCH": "${{ inputs.default-branch }}",
        },
        "run": 'exec python3 "$GITHUB_ACTION_PATH/../../scripts/drift-pulls"',
    }
    assert (mint["if"], mint["id"], "continue-on-error" in mint) == (_DUE, "plantoken", False)
    assert {k: v for k, v in dispatch.items() if k != "run"} == {
        "name": "Dispatch a plan of each pull request that needs one",
        "if": _DUE,
        "shell": "bash",
        "env": {
            "GH_TOKEN": "${{ steps.plantoken.outputs.token }}",
            "SHIPMATE_REPLAN": "${{ steps.report.outputs.replan }}",
            "VERB": "plan",
            "DISPATCH_REF": "${{ inputs.default-branch }}",
            "SHIPMATE_APP_SLUG": "${{ steps.plantoken.outputs.app-slug }}",
        },
    }
    inputs = action_yaml("drift-pulls")["inputs"]
    assert {name: spec["required"] for name, spec in inputs.items()} == dict.fromkeys(
        ("app-id", "private-key", "cells", "default-branch"), True
    )


@bash_only
@pytest.mark.parametrize(
    ("failing", "status", "line"),
    [(1, 1, _FAILED_DISPATCH), (3, 0, _UNSURE_DISPATCH), (4, 0, _UNSURE_DISPATCH)],
)
def test_a_failed_dispatch_does_not_stop_the_next(tmp_path, failing, status, line):
    """Exits 3 and 4 may have started a run. Mutations: exit at the first failure; exit 0 at the
    end; treat 3 or 4 as a failure or as a success -- each red."""
    shim = tmp_path / "bin" / "python3"
    shim.parent.mkdir()
    shim.write_text(
        '#!/bin/bash\necho "$PR_NUMBER ${1##*/}" >> sent\n'
        f'[ "$PR_NUMBER" != 7 ] || exit {failing}\n',
        encoding="utf-8",
        newline="\n",
    )
    shim.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{shim.parent}{os.pathsep}{os.environ['PATH']}",
        "GITHUB_ACTION_PATH": "/engine/actions/drift-pulls",
        "SHIPMATE_REPLAN": "7 8",
    }
    proc = run_step(tmp_path, action_steps("drift-pulls")[-1]["run"], env)
    sent = (tmp_path / "sent").read_text(encoding="utf-8")
    assert (proc.returncode, sent) == (status, "7 dispatch-body\n8 dispatch-body\n")
    assert proc.stdout == (
        f"{line}\n::notice title=re-plan::dispatched shipmate plan for drift pull request #8\n"
    )


def test_both_cells_classify_a_plan_the_same_way():
    """A sweep compares its counts with the ones the pull request's plan lists. Mutation: add a
    flag to one of the two calls -- red."""
    calls = {
        action: [
            line
            for step in action_steps(action)
            for line in run_lines(step)
            if "scripts/plan-classify" in line
        ]
        for action in ("drift-cell", "plan-cell")
    }
    whole = 'python3 "$GITHUB_ACTION_PATH/../../scripts/plan-classify"'
    assert calls == {"drift-cell": [whole], "plan-cell": [whole]}
