"""Tests for scripts/cell-lock: the per-cell lock refs, their holders and their conditional writes.

The double answers each hand-written argv with the next queued response, so a changed call
shape fails the test rather than reaching a default. A test ends with every queued response
consumed, so a write a test expects cannot silently go missing.
"""

import json
import pathlib
import urllib.parse

import _shipmate
import pytest
from _detect_fixtures import (
    BASE_REFUSALS,
    autoplans_read,
    deferred_jobs,
    dispatched_plan,
    listed_autoplan,
    plan_jobs,
)
from _loader import github_outputs, jsonl, load_script

cl = load_script("cell-lock")
ag = load_script("apply-gate")

REPO = "acme/infra"
PR = 7
ACQ = "900.1"
ZERO = "0" * 40
TREE = "e" * 40
NEW = "a" * 40
OLD = "b" * 40
OTHER = "c" * 40
REPO_ID = "R_kgDOtest"
EARLY = "2026-10-24T10:00:00Z"
LATE = "2026-10-24T12:00:00Z"

#: `cell_key("stacks/auth")`, computed once by `hashlib.sha256(b"stacks/auth").hexdigest()`.
AUTH_KEY = "61d1da342935a43412763af6dfb6fb2b6545eba65f2fd3be1ca875a8a96c355d"
AUTH = {"stack": "stacks/auth", "environment": "dev"}
AUTH_REF = f"refs/shipmate/locks/dev/{AUTH_KEY}"
DNS = {"stack": "stacks/dns", "environment": "dev"}
DNS_REF = cl.ref_name("dev", "stacks/dns")

UPDATE_REFS = (
    "mutation($repo: ID!, $updates: [RefUpdate!]!) { updateRefs(input: {repositoryId: $repo, "
    "refUpdates: $updates}) { clientMutationId } }"
)
GRAPHQL_INPUT = ["gh", "api", "graphql", "-H", "Content-Type: application/json", "--input", "-"]
#: gh's stdout for an applied `updateRefs`, captured raw.
APPLIED = '{"data":{"updateRefs":{"clientMutationId":null}}}'
PR_STATE = (
    "query=query($owner: String!, $name: String!, $pr: Int!) { repository(owner: $owner, "
    "name: $name) { pullRequest(number: $pr) { state headRefOid timelineItems(itemTypes: "
    "[CLOSED_EVENT], last: 1) { nodes { ... on ClosedEvent { createdAt } } } } } }"
)
FAIL = SystemExit("::error::command failed (1): gh api")
WHY_FAIL = "updateRefs failed after 1 send(s): command failed (1): gh api"
REMEDY = (
    "pull request #7 holds each cell lock left: its next apply re-enters it while the pull "
    "request is open; CONTRACT.md §Cell locks states when its merge or close releases it"
)


@pytest.fixture
def one_send(monkeypatch):
    """A clock fixed at 0, the write deadline at 1 s, cleanup's 0.5 s past it, a 0.5 s
    read-back reserve, a 0.1 s `MIN_SEND` and a 0.7 s `DELETE_RESERVE` (above both, below the
    fence's 1.5 s): each chunk is sent once, and one whose refs read back at their source is
    refused before its first wait (2 s)."""
    monkeypatch.setattr(_shipmate, "_clock", lambda: 0)
    monkeypatch.setattr(cl, "WRITE_DEADLINE", 1)
    monkeypatch.setattr(cl, "CLEANUP_DEADLINE", 0.5)
    monkeypatch.setattr(cl, "READBACK", 0.5)
    monkeypatch.setattr(cl, "MIN_SEND", 0.1)
    monkeypatch.setattr(cl, "DELETE_RESERVE", 0.7)


@pytest.fixture
def chunk_of_one(monkeypatch):
    monkeypatch.setattr(cl, "CHUNK", 1)


@pytest.fixture
def ticks(monkeypatch):
    """A clock at 0 that each patched `_shipmate._sleep` advances; returns the sleeps."""
    slept = []
    monkeypatch.setattr(_shipmate, "_clock", lambda: sum(slept))
    monkeypatch.setattr(_shipmate, "_sleep", slept.append)
    return slept


class Gh:
    """`run` double: `calls[key]` is the queue of responses, a str or an exception. The key is
    the argv tuple, ending `stdin=<body>` (the decoded body, keys sorted) for a call that sends
    one, so a body is matched whole. `log` records each key, `stdins` each raw body or None."""

    def __init__(self):
        self.calls = {}
        self.log = []
        self.stdins = []

    def on(self, argv, *responses):
        self.calls.setdefault(tuple(argv), []).extend(responses)
        return self

    def __call__(self, argv, stdin=None, *, text=True, timeout=None):
        key = list(argv) if stdin is None else [*argv, _stdin(json.loads(stdin))]
        self.log.append(key)
        self.stdins.append(stdin)
        queue = self.calls.get(tuple(key))
        assert queue, f"unexpected call: {argv}"
        answer = queue.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def drained(self):
        return {k: v for k, v in self.calls.items() if v} == {}


def record(pr, cells, acquisition=ACQ):
    """A lock commit message listing `cells`, `(env, stack)` pairs, in the order given."""
    listed = [{"env": env, "stack": stack} for env, stack in cells]
    return json.dumps({"pr": pr, "acquisition": acquisition, "cells": listed})


def message(pr, env, stack, acquisition=ACQ):
    return record(pr, [(env, stack)], acquisition)


def listing(path):
    return ["gh", "api", f"repos/{REPO}/git/matching-refs/{path}"]


def refs(*pairs):
    return json.dumps([{"ref": r, "object": {"sha": s, "type": "commit"}} for r, s in pairs])


def commit_read(sha):
    return ["gh", "api", f"repos/{REPO}/git/commits/{sha}"]


def commit(sha, msg, date=EARLY):
    return json.dumps({"sha": sha, "message": msg, "committer": {"date": date}})


def ref_read(ref):
    return listing(ref.removeprefix("refs/"))


def _stdin(body):
    return "stdin=" + json.dumps(body, sort_keys=True)


def batch(*updates):
    """The key of one `updateRefs` call over `updates`, `(ref, before, after, force)` each."""
    listed = [{"name": r, "beforeOid": b, "afterOid": a, "force": f} for r, b, a, f in updates]
    body = {"query": UPDATE_REFS, "variables": {"repo": REPO_ID, "updates": listed}}
    return [*GRAPHQL_INPUT, _stdin(body)]


def dels(*pairs):
    """The key of one `updateRefs` call deleting each `(ref, sha)` of `pairs`."""
    return batch(*[(ref, sha, ZERO, False) for ref, sha in pairs])


REPO_ID_READ = ["gh", "api", f"repos/{REPO}", "--jq", ".node_id"]
TREE_WRITE = [
    "gh",
    "api",
    "-X",
    "POST",
    f"repos/{REPO}/git/trees",
    "-f",
    "tree[][path]=lock",
    "-f",
    "tree[][mode]=100644",
    "-f",
    "tree[][type]=blob",
    "-f",
    f"tree[][content]={ACQ}",
]


COMMIT_POST = [
    "gh",
    "api",
    "-X",
    "POST",
    f"repos/{REPO}/git/commits",
    "-H",
    "Content-Type: application/json",
    "--input",
    "-",
]


def cell(stack, env="dev"):
    return {"stack": stack, "environment": env}


def ref_of(c):
    return cl.ref_name(c["environment"], c["stack"])


def commit_write(*cells):
    """The key of the holder commit write over `cells`, its message listing them sorted."""
    pairs = sorted((c["environment"], c["stack"]) for c in cells)
    return [*COMMIT_POST, _stdin({"message": record(PR, pairs), "tree": TREE})]


def create(ref):
    return (ref, ZERO, NEW, False)


def reenter(ref, old):
    return (ref, old, NEW, True)


def lock(ref, sha, pr=PR, env="dev", stack="stacks/auth", date=EARLY):
    return cl.Lock(ref, sha, date, pr, env, stack, None if pr is None else ACQ)


def unknown(ref, sha, date=EARLY):
    return cl.Lock(ref, sha, date, None, None, None, None)


def acquire_gh(*cells, held=()):
    """A double that reads `held`, `(cell, sha, pr)` triples (`pr` None: an unknown holder;
    each sha distinct), as the locks of each environment of `cells`. Unless another holder is
    held, it then reads the repository id and writes the tree and NEW, the commit over `cells`."""
    gh = Gh()
    for env in sorted({c["environment"] for c in cells}):
        here = [(c, sha, pr) for c, sha, pr in held if c["environment"] == env]
        gh.on(listing(f"shipmate/locks/{env}/"), refs(*[(ref_of(c), sha) for c, sha, _ in here]))
        for c, sha, pr in here:
            msg = "garbage" if pr is None else message(pr, env, c["stack"], "800.1")
            gh.on(commit_read(sha), commit(sha, msg))
    if all(pr == PR for _, _, pr in held):
        gh.on(REPO_ID_READ, REPO_ID).on(TREE_WRITE, json.dumps({"sha": TREE}))
        pairs = sorted((c["environment"], c["stack"]) for c in cells)
        gh.on(commit_write(*cells), commit(NEW, record(PR, pairs), LATE))
    return gh


# --- names -------------------------------------------------------------------------------------


def test_cell_key_is_the_full_sha256_of_the_utf8_path():
    """Mutations: hash `stack` without `.encode("utf-8")` (TypeError); cut the digest to 16
    characters."""
    assert cl.cell_key("stacks/auth") == AUTH_KEY


def test_ref_name_is_one_segment_per_part_after_refs():
    """Mutation: use the raw stack path in place of `cell_key` (six segments)."""
    name = cl.ref_name("dev-eu", "stacks/a/b")
    assert name.removeprefix("refs/").split("/") == [
        "shipmate",
        "locks",
        "dev-eu",
        cl.cell_key("stacks/a/b"),
    ]


# --- reading a lock ------------------------------------------------------------------------------


_AUTH_CELL = {"env": "dev", "stack": "stacks/auth"}
_DNS_CELL = {"env": "dev", "stack": "stacks/dns"}


def _raw(**fields):
    """A record of `fields` over PR, ACQ and the auth and dns cells, written as given."""
    return json.dumps({"pr": PR, "acquisition": ACQ, "cells": [_AUTH_CELL, _DNS_CELL], **fields})


@pytest.mark.parametrize(
    "msg",
    [
        pytest.param(_raw(x=1), id="extra-key"),
        pytest.param(json.dumps({"pr": PR, "cells": [_AUTH_CELL]}), id="missing-acquisition"),
        pytest.param(_raw(pr=str(PR)), id="string-pr"),
        pytest.param(_raw(pr=True), id="bool-pr"),
        pytest.param(_raw(acquisition=900), id="int-acquisition"),
        pytest.param(_raw(cells=1), id="cells-not-list"),
        pytest.param(_raw(cells=[_AUTH_CELL, 1]), id="cell-not-object"),
        pytest.param(_raw(cells=[_AUTH_CELL, {**_DNS_CELL, "x": "y"}]), id="cell-extra-key"),
        pytest.param(_raw(cells=[_AUTH_CELL, {**_DNS_CELL, "env": 1}]), id="int-env"),
        pytest.param(_raw(cells=[_AUTH_CELL, {**_DNS_CELL, "stack": 1}]), id="int-stack"),
        pytest.param(_raw(cells=[_AUTH_CELL, _DNS_CELL, _DNS_CELL]), id="cell-twice"),
        pytest.param(
            _raw(cells=[_AUTH_CELL, {"stack": "stacks/auth", "env": "dev"}]), id="ref-twice"
        ),
        pytest.param("not json", id="invalid-json"),
        pytest.param(_raw(cells=[_DNS_CELL]), id="other-ref"),
        pytest.param(
            json.dumps({"pr": PR, "env": "dev", "stack": "stacks/auth", "acquisition": ACQ}),
            id="one-cell-format",
        ),
    ],
)
def test_a_message_that_is_not_a_record_of_its_own_ref_reads_as_unknown_holder(msg):
    """Mutations: relax `r.keys() == _KEYS` to `>=` (extra-key) or `<=` (missing-acquisition,
    KeyError); drop the `int` check (string-pr) or the `bool` exclusion (bool-pr); drop the
    `acquisition` `str` check (int-acquisition); drop the `cells` `list` check (cells-not-list,
    TypeError), the cell `dict` check (cell-not-object, AttributeError), the cell key-set check
    (cell-extra-key) or the cell value `str` check (int-env; int-stack, AttributeError); drop the
    duplicate check (cell-twice, ref-twice); let `json.loads` raise (invalid-json); drop
    `ref not in names` (other-ref, ValueError); accept the old top-level `env`/`stack` keys
    (one-cell-format)."""
    gh = Gh().on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD)))
    gh.on(commit_read(OLD), commit(OLD, msg))
    assert cl.read_locks(REPO, ["dev"], run=gh) == {AUTH_REF: unknown(AUTH_REF, OLD)}
    assert gh.drained()


def test_each_ref_of_a_three_cell_record_reads_its_own_cell():
    """Mutation: take the record's first cell for every ref (`r["cells"][0]`)."""
    prod = cl.ref_name("prod", "stacks/app")
    gh = Gh().on(listing("shipmate/locks/dev/"), refs((AUTH_REF, NEW), (DNS_REF, NEW)))
    gh.on(listing("shipmate/locks/prod/"), refs((prod, NEW)))
    cells = [("dev", "stacks/auth"), ("dev", "stacks/dns"), ("prod", "stacks/app")]
    gh.on(commit_read(NEW), commit(NEW, record(PR, cells)), commit(NEW, record(PR, cells)))
    assert cl.read_locks(REPO, ["dev", "prod"], run=gh) == {
        AUTH_REF: lock(AUTH_REF, NEW),
        DNS_REF: lock(DNS_REF, NEW, stack="stacks/dns"),
        prod: lock(prod, NEW, env="prod", stack="stacks/app"),
    }
    assert gh.drained()


def test_a_scan_reads_a_commit_its_refs_share_once():
    """Three refs on one commit: one commit read. Mutation: drop the `commits` cache in `_lock`
    (the double answers one read; the second is an unexpected call)."""
    later = cl.ref_name("dev", "stacks/later")
    gh = Gh().on(
        listing("shipmate/locks/dev/"), refs((AUTH_REF, NEW), (DNS_REF, NEW), (later, NEW))
    )
    cells = [("dev", "stacks/auth"), ("dev", "stacks/dns"), ("dev", "stacks/later")]
    gh.on(commit_read(NEW), commit(NEW, record(PR, cells)))
    assert cl.read_locks(REPO, ["dev"], run=gh) == {
        AUTH_REF: lock(AUTH_REF, NEW),
        DNS_REF: lock(DNS_REF, NEW, stack="stacks/dns"),
        later: lock(later, NEW, stack="stacks/later"),
    }
    assert gh.log.count(commit_read(NEW)) == 1
    assert gh.drained()


def test_a_record_round_trips_through_its_message():
    """Mutation: swap `env` and `stack` in the parsed Lock."""
    gh = Gh().on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD)))
    gh.on(commit_read(OLD), commit(OLD, message(PR, "dev", "stacks/auth") + "\n"))
    assert cl.read_locks(REPO, ["dev"], run=gh) == {AUTH_REF: lock(AUTH_REF, OLD)}
    assert gh.drained()


def test_a_ref_that_targets_no_commit_refuses_naming_the_manual_remedy():
    """Mutation: drop the `object.type` check (the blob's sha is read as a commit)."""
    listed = [{"ref": AUTH_REF, "object": {"sha": OLD, "type": "blob"}}]
    gh = Gh().on(listing("shipmate/locks/dev/"), json.dumps(listed))
    with pytest.raises(SystemExit) as exc:
        cl.read_locks(REPO, ["dev"], run=gh)
    assert exc.value.code == (
        f"::error::the cell lock ref {AUTH_REF} targets a blob, not a commit; someone with write "
        f"access must delete it: git push origin :{AUTH_REF}"
    )
    assert gh.drained()


# --- acquire -------------------------------------------------------------------------------------


EDGE = cell("stacks/edge")
EDGE_REF = ref_of(EDGE)
APP = cell("stacks/app")
APP_REF = ref_of(APP)
#: In ref-name order: EDGE_REF, APP_REF, AUTH_REF, DNS_REF.
HELD = "d" * 40
WHY_502 = (
    "updateRefs failed after 1 send(s): command failed (1): gh api x | gh: Bad Gateway (HTTP 502)"
)
UNREAD = "::error::could not read the cell lock refs back: command failed (1): gh api"


def locked(*cells):
    return [lock(ref_of(c), NEW, stack=c["stack"], env=c["environment"], date=LATE) for c in cells]


def test_twelve_free_cells_take_one_commit_and_one_call():
    """One tree, one commit whose body lists all twelve sorted, one call of twelve creates.
    Mutation: write one commit per cell in `_prepare` -- twelve one-cell commit writes, each an
    unexpected call."""
    cells = [cell(f"stacks/s{n:02}") for n in range(12)]
    order = sorted(cells, key=ref_of)
    gh = acquire_gh(*cells).on(batch(*[create(ref_of(c)) for c in order]), APPLIED)
    gh.on(PR_STATE_READ, OPEN)
    assert cl.acquire(REPO, cells, PR, ACQ, run=gh) == locked(*order)
    assert gh.drained()


def test_a_cell_this_pull_request_holds_is_reentered_with_force():
    """Mutations: send `force` false; send zeros as its `beforeOid`."""
    gh = acquire_gh(AUTH, DNS, held=[(AUTH, OLD, PR)])
    gh.on(batch(reenter(AUTH_REF, OLD), create(DNS_REF)), APPLIED).on(PR_STATE_READ, OPEN)
    assert cl.acquire(REPO, [AUTH, DNS], PR, ACQ, run=gh) == locked(AUTH, DNS)
    assert gh.drained()


def test_cells_another_holder_locks_refuse_by_rule_before_any_write():
    """Each such cell named, the unknown holder by its ref. Mutations: drop `_prepare`'s
    refusal (the tree write is an unexpected call); raise a plain `SystemExit`."""
    gh = acquire_gh(DNS, AUTH, EDGE, held=[(DNS, OTHER, 12), (AUTH, OLD, None)])
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [DNS, AUTH, EDGE], PR, ACQ, run=gh)
    assert type(exc.value) is _shipmate.Refused
    assert exc.value.code == (
        f"{DNS_REFUSAL}\n::error::`dev` / `stacks/auth` is locked by an unknown holder "
        f"({AUTH_REF}); comment `shipmate unlock dev --evict` to release it"
    )
    assert gh.drained()


def test_a_throttle_on_the_second_chunk_is_read_back_then_waited_out_once(ticks, chunk_of_one):
    """Mutation: wait `SEND_DELAYS` after a secondary-limit failure -- the sleep is 2."""
    gh = acquire_gh(AUTH, DNS).on(batch(create(AUTH_REF)), APPLIED)
    gh.on(batch(create(DNS_REF)), THROTTLED, APPLIED)
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, NEW))).on(PR_STATE_READ, OPEN)
    assert cl.acquire(REPO, [AUTH, DNS], PR, ACQ, run=gh) == locked(AUTH, DNS)
    assert (ticks, gh.drained()) == ([60], True)


def test_a_failed_chunk_whose_refs_read_back_on_the_new_commit_is_done(sleeps, chunk_of_one):
    """Mutation: classify refs at their target as `retry` -- the resend is an unexpected call."""
    gh = acquire_gh(AUTH, DNS).on(batch(create(AUTH_REF)), APPLIED)
    gh.on(batch(create(DNS_REF)), BAD_GATEWAY)
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, NEW), (DNS_REF, NEW)))
    gh.on(PR_STATE_READ, OPEN)
    assert cl.acquire(REPO, [AUTH, DNS], PR, ACQ, run=gh) == locked(AUTH, DNS)
    assert (sleeps, gh.drained()) == ([], True)


def test_a_chunk_another_holder_took_cleans_every_attempted_create_and_keeps_reentries(
    ticks, monkeypatch
):
    """Chunks of two: EDGE created and APP re-entered, then AUTH created and DNS re-entered,
    refused because DNS is now #12's. EDGE's create is deleted first; AUTH's, which the failed
    call might land, gets its own delete after it, which fails and reads absent. That call ended
    on #12's ref and applies all refs or none, so AUTH never landed: nothing is named and the
    collision stays `Refused`. The re-entries stay: the pull request is open. Mutations: clean
    the re-entries too (the cleanup body changes, an unexpected call); send the unsure creates
    with the confirmed ones (one call over EDGE and AUTH, an unexpected call); pass
    `collided=False` from `acquire` -- AUTH is named and the verdict is `failed`."""
    monkeypatch.setattr(cl, "CHUNK", 2)
    gh = acquire_gh(EDGE, APP, AUTH, DNS, held=[(APP, OLD, PR), (DNS, OTHER, PR)])
    gh.on(batch(create(EDGE_REF), reenter(APP_REF, OLD)), APPLIED)
    gh.on(batch(create(AUTH_REF), reenter(DNS_REF, OTHER)), FAIL)
    after = refs((EDGE_REF, NEW), (APP_REF, NEW), (DNS_REF, HELD))
    gh.on(listing("shipmate/locks/dev/"), after, refs((APP_REF, NEW), (DNS_REF, HELD)))
    gh.on(commit_read(HELD), commit(HELD, message(12, "dev", "stacks/dns")))
    gh.on(dels((EDGE_REF, NEW)), APPLIED).on(dels((AUTH_REF, NEW)), FAIL)
    gh.on(PR_STATE_READ, _pr_state("OPEN", "2026-10-24T09:00:00Z"))
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [DNS, APP, EDGE, AUTH], PR, ACQ, run=gh)
    assert type(exc.value) is _shipmate.Refused
    assert exc.value.code == DNS_REFUSAL
    assert not hasattr(exc.value, "refusal")
    assert (ticks, gh.drained()) == ([], True)


def test_a_chunk_whose_read_back_fails_is_still_cleaned_and_refuses_with_both_errors():
    """Mutation: extend `sent` only after `_send` returns -- AUTH's delete is never sent."""
    gh = acquire_gh(AUTH).on(batch(create(AUTH_REF)), BAD_GATEWAY)
    gh.on(listing("shipmate/locks/dev/"), FAIL).on(dels((AUTH_REF, NEW)), APPLIED)
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH], PR, ACQ, run=gh)
    assert type(exc.value) is SystemExit
    assert exc.value.code == (
        f"::error::could not lock 1 cell(s) of pull request #7: {WHY_502}\n{UNREAD}"
    )
    assert gh.drained()


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param("[]", id="absent"),
        pytest.param(refs((AUTH_REF, HELD)), id="our-other-commit"),
    ],
)
def test_a_reentry_gone_or_on_our_other_commit_fails_plainly(answer):
    """Mutation: refuse by rule when the holder read is this pull request (`rule` stays True)."""
    gh = acquire_gh(AUTH, held=[(AUTH, OLD, PR)]).on(batch(reenter(AUTH_REF, OLD)), FAIL)
    gh.on(listing("shipmate/locks/dev/"), answer).on(PR_STATE_READ, OPEN)
    if answer != "[]":
        gh.on(commit_read(HELD), commit(HELD, message(PR, "dev", "stacks/auth", "901.1")))
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH], PR, ACQ, run=gh)
    assert type(exc.value) is SystemExit
    assert exc.value.code == (
        f"::error::could not lock `dev` / `stacks/auth`: {AUTH_REF} moved while this run "
        "acquired it"
    )
    assert gh.drained()


def test_a_chunk_read_back_part_applied_twice_raises_naming_both_parts(sleeps):
    """The second read, after the first delay, still shows the mix; the refusal leads with gh's
    write error, and the cleanup deletes both creates, neither confirmed. Mutations: drop the
    part-applied check in `_placed` -- the chunk reads done; raise on the first read (drop the
    `reread`) -- the second listing is never read; drop `why` from the refusal."""
    gh = acquire_gh(AUTH, DNS).on(batch(create(AUTH_REF), create(DNS_REF)), FAIL)
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, NEW)), refs((AUTH_REF, NEW)))
    gh.on(dels((AUTH_REF, NEW), (DNS_REF, NEW)), APPLIED)
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH, DNS], PR, ACQ, run=gh)
    assert exc.value.code == (
        f"::error::could not lock 2 cell(s) of pull request #7: {WHY_FAIL}\n"
        f"::error::one updateRefs call applied in part: {AUTH_REF} read at the new commit and "
        f"{DNS_REF} at their source"
    )
    assert (sleeps, gh.drained()) == ([2], True)


def test_a_part_applied_read_followed_by_an_all_applied_read_is_done(sleeps):
    """Mutation: raise on the first part-applied read (drop the `reread`)."""
    gh = acquire_gh(AUTH, DNS).on(batch(create(AUTH_REF), create(DNS_REF)), FAIL)
    gh.on(
        listing("shipmate/locks/dev/"), refs((AUTH_REF, NEW)), refs((AUTH_REF, NEW), (DNS_REF, NEW))
    )
    gh.on(PR_STATE_READ, OPEN)
    assert cl.acquire(REPO, [AUTH, DNS], PR, ACQ, run=gh) == locked(AUTH, DNS)
    assert (sleeps, gh.drained()) == ([2], True)


def test_120_cells_lock_in_three_calls_in_ref_name_order():
    """Given in reverse. Mutation: build the updates in input order (`for ref in todo`) -- the
    calls' bodies change, each an unexpected call."""
    cells = [cell(f"stacks/s{n:03}") for n in reversed(range(120))]
    names = sorted(map(ref_of, cells))
    calls = [batch(*map(create, names[i : i + 50])) for i in (0, 50, 100)]
    gh = acquire_gh(*cells)
    for key in calls:
        gh.on(key, APPLIED)
    gh.on(PR_STATE_READ, OPEN)
    assert [lock.ref for lock in cl.acquire(REPO, cells, PR, ACQ, run=gh)] == names
    assert [key for key in gh.log if key[:7] == GRAPHQL_INPUT] == calls
    assert gh.drained()


def _collision_left_behind():
    """Chunks of one: AUTH created, then DNS refused as #12's; AUTH's delete stays at its
    source past the cleanup deadline."""
    gh = acquire_gh(AUTH, DNS).on(batch(create(AUTH_REF)), APPLIED)
    gh.on(batch(create(DNS_REF)), FAIL)
    after = refs((AUTH_REF, NEW), (DNS_REF, HELD))
    gh.on(listing("shipmate/locks/dev/"), after, after, after)
    gh.on(commit_read(HELD), commit(HELD, message(12, "dev", "stacks/dns")))
    return gh.on(dels((AUTH_REF, NEW)), FAIL).on(dels((DNS_REF, NEW)), FAIL)


def test_a_failed_cleanup_names_each_lock_left_its_holder_and_remedy(one_send, chunk_of_one):
    """A plain failure. Mutation: drop the remedy (`left`) from `_abandon`."""
    gh = _collision_left_behind()
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH, DNS], PR, ACQ, run=gh)
    assert type(exc.value) is SystemExit
    assert exc.value.code == (
        f"{DNS_REFUSAL}\n::error::could not release 1 cell lock(s): {WHY_FAIL}\n"
        f"::error::{AUTH_REF} of `dev` / `stacks/auth` at {NEW} was not released\n"
        f"::error::{REMEDY}"
    )
    assert gh.drained()


def test_acquire_cli_writes_no_refused_by_rule_for_a_collision_whose_cleanup_failed(
    monkeypatch, tmp_path, one_send, chunk_of_one
):
    """The `refusal` output carries the cause, the lock left and its remedy. Mutations: re-raise
    `Refused` whatever the cleanup appended -- `refused_by_rule` is written; ignore `refusal` in
    `run_annotated` -- the first error alone is written; drop the remedy from `_left_refusal`."""
    gh = _collision_left_behind()
    with pytest.raises(SystemExit):
        _shipmate.run_annotated(
            lambda: _main(monkeypatch, tmp_path, "acquire", gh, _cells(AUTH, DNS)),
            refusal_output=True,
        )
    assert github_outputs(tmp_path / "out") == {
        "refusal": f"{DNS_REFUSAL.removeprefix('::error::')}; 1 cell lock(s) left: {AUTH_REF} of "
        f"`dev` / `stacks/auth`; {REMEDY}"
    }
    assert gh.drained()


def test_a_collided_calls_create_whose_delete_is_refused_on_this_runs_commit_is_named(
    monkeypatch, tmp_path, one_send
):
    """One call creates AUTH and DNS; DNS reads as #12's, so the call collided. AUTH's cleanup
    delete is refused with AUTH on this run's commit: it landed, so it is named held and the
    verdict is not `refused`. Mutation: drop a collided call's refused creates (wave 2's
    `refused = [... if lock in sure]` under `collided`) -- `refused_by_rule` is written and no
    lock is named; flag every refused unsure create may still be held -- the entry gains
    `(may still be held)`."""
    pair = sorted((AUTH_REF, DNS_REF))
    gh = acquire_gh(AUTH, DNS).on(batch(*[create(r) for r in pair]), FAIL)
    gh.on(
        listing("shipmate/locks/dev/"),
        refs((DNS_REF, HELD)),
        refs(*sorted([(AUTH_REF, NEW), (DNS_REF, HELD)])),
    )
    gh.on(commit_read(HELD), commit(HELD, message(12, "dev", "stacks/dns")))
    gh.on(dels(*[(r, NEW) for r in pair]), FAIL)
    with pytest.raises(SystemExit):
        _shipmate.run_annotated(
            lambda: _main(monkeypatch, tmp_path, "acquire", gh, _cells(AUTH, DNS)),
            refusal_output=True,
        )
    assert github_outputs(tmp_path / "out") == {
        "refusal": f"{DNS_REFUSAL.removeprefix('::error::')}; 1 cell lock(s) left: {AUTH_REF} of "
        f"`dev` / `stacks/auth`; {REMEDY}"
    }
    assert gh.drained()


def test_an_unsure_create_read_on_this_runs_commit_after_its_refused_delete_is_held(
    monkeypatch, tmp_path, one_send
):
    """The create's call failed and its ref read absent, so it was unsure; the cleanup delete is
    refused with the ref now on this run's commit: it landed, so it is named held, with no
    `(may still be held)`. Mutation: flag every refused unsure create may still be held (drop
    the outcome clause from `_maybe_held`) -- the entry gains `(may still be held)`."""
    gh = acquire_gh(AUTH).on(batch(create(AUTH_REF)), BAD_GATEWAY)
    gh.on(listing("shipmate/locks/dev/"), "[]", refs((AUTH_REF, NEW)))
    gh.on(dels((AUTH_REF, NEW)), FAIL)
    with pytest.raises(SystemExit):
        _shipmate.run_annotated(
            lambda: _main(monkeypatch, tmp_path, "acquire", gh, _cells(AUTH)), refusal_output=True
        )
    assert github_outputs(tmp_path / "out") == {
        "refusal": f"could not lock 1 cell(s) of pull request #7: {WHY_502}; 1 cell lock(s) left: "
        f"{AUTH_REF} of `dev` / `stacks/auth`; {REMEDY}"
    }
    assert gh.drained()


def test_acquire_cli_refuses_with_ghs_text_once_the_chunk_stays_at_its_source(
    monkeypatch, tmp_path, one_send
):
    """The create read absent, but a 502 may still land it, so the cleanup sends its
    conditional delete, which fails and reads absent too: no call confirmed the release, so the
    create may still be held. Mutations: treat every failure as a throttle in `_send_all` -- the
    delete is never sent; leave the unconfirmed creates out of `_rollback` (`maybe = []`) --
    `refusal` is the first error alone."""
    gh = acquire_gh(AUTH).on(batch(create(AUTH_REF)), BAD_GATEWAY)
    gh.on(listing("shipmate/locks/dev/"), "[]", "[]").on(dels((AUTH_REF, NEW)), FAIL)
    with pytest.raises(SystemExit):
        _shipmate.run_annotated(
            lambda: _main(monkeypatch, tmp_path, "acquire", gh, _cells(AUTH)), refusal_output=True
        )
    assert github_outputs(tmp_path / "out") == {
        "refusal": f"could not lock 1 cell(s) of pull request #7: {WHY_502}; 1 cell lock(s) left: "
        f"{AUTH_REF} of `dev` / `stacks/auth` (may still be held); {REMEDY}"
    }
    assert gh.drained()


def test_cleanup_runs_past_the_write_deadline_that_stopped_acquisition(
    ticks, chunk_of_one, monkeypatch
):
    """AUTH applies, then DNS stays at its source until the send deadline (2 s, `READBACK` before
    the write deadline) stops it; the cleanup starts at that deadline and still deletes AUTH;
    DNS's delete fails and reads absent, so DNS may still be held. Mutation: give `_abandon`
    the write deadline itself -- no cleanup call is sent and AUTH is named as left. `MIN_SEND`
    is 0, so the deadline alone decides."""
    monkeypatch.setattr(cl, "WRITE_DEADLINE", 62)
    monkeypatch.setattr(cl, "MIN_SEND", 0)
    gh = acquire_gh(AUTH, DNS).on(batch(create(AUTH_REF)), APPLIED)
    gh.on(batch(create(DNS_REF)), FAIL)
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, NEW)), "[]")
    gh.on(dels((AUTH_REF, NEW)), APPLIED).on(dels((DNS_REF, NEW)), FAIL)
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH, DNS], PR, ACQ, run=gh)
    assert exc.value.code == (
        f"::error::could not lock 2 cell(s) of pull request #7: {WHY_FAIL}\n::error::{DNS_REF} may "
        f"still be held: no delete call confirmed its release\n::error::{REMEDY}"
    )
    assert (ticks, gh.drained()) == ([2], True)


AUTH_REFUSAL_12 = (
    "::error::`dev` / `stacks/auth` is locked by #12; wait for #12 to merge or close, then "
    "re-plan. If #12 has already merged or closed, comment `shipmate unlock dev --evict` once "
    "#12's apply, auto and deploy runs have ended"
)


def test_an_unreadable_state_after_a_failed_cleanup_claims_no_create_released(
    one_send, chunk_of_one
):
    """EDGE created, then AUTH's re-entry refused as #12's; EDGE's delete stays at its source
    and the state read fails. Mutation: always add the created-released clause in
    `_fence_reentered`."""
    gh = acquire_gh(EDGE, AUTH, held=[(AUTH, OLD, PR)]).on(batch(create(EDGE_REF)), APPLIED)
    gh.on(batch(reenter(AUTH_REF, OLD)), FAIL)
    after = refs((EDGE_REF, NEW), (AUTH_REF, HELD))
    gh.on(listing("shipmate/locks/dev/"), after, after)
    gh.on(commit_read(HELD), commit(HELD, message(12, "dev", "stacks/auth")))
    gh.on(dels((EDGE_REF, NEW)), FAIL).on(PR_STATE_READ, FAIL)
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [EDGE, AUTH], PR, ACQ, run=gh)
    assert exc.value.code == (
        f"{AUTH_REFUSAL_12}\n::error::could not release 1 cell lock(s): {WHY_FAIL}\n"
        f"::error::{EDGE_REF} of `dev` / `stacks/edge` at {NEW} was not released\n"
        f"::error::{REMEDY}\n"
        "::error::the state of pull request #7 could not be read (::error::command failed (1): gh "
        "api); the cell locks it re-entered are kept"
    )
    assert gh.drained()


def test_a_failed_holder_read_of_a_moved_ref_refuses_with_the_writes_error_first():
    """Mutation: let `_moved`'s read failure raise out of `_placed` -- the refusal loses the
    updateRefs error."""
    gh = acquire_gh(AUTH).on(batch(create(AUTH_REF)), FAIL)
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, HELD)), refs((AUTH_REF, HELD)))
    gh.on(commit_read(HELD), FAIL).on(dels((AUTH_REF, NEW)), FAIL)
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH], PR, ACQ, run=gh)
    assert type(exc.value) is SystemExit
    assert exc.value.code == (
        f"::error::could not lock 1 cell(s) of pull request #7: {WHY_FAIL}\n"
        "::error::could not read the holder of a moved cell lock: command failed (1): gh api"
    )
    assert gh.drained()


WHY_THROTTLED = (
    "command failed (1): gh api x | gh: You have exceeded a secondary rate limit. (HTTP 403)"
)


def test_a_throttled_write_whose_read_back_after_the_wait_shows_it_applied_is_done(ticks):
    """Mutation: read back before the wait (classify ahead of `rate_limit_wait`) -- the chunk
    reads done and nothing waits."""
    gh = acquire_gh(AUTH).on(batch(create(AUTH_REF)), THROTTLED)
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, NEW))).on(PR_STATE_READ, OPEN)
    assert cl.acquire(REPO, [AUTH], PR, ACQ, run=gh) == locked(AUTH)
    assert (ticks, gh.drained()) == ([60], True)


def test_cleanup_has_a_throttle_wait_of_its_own_after_the_budget_is_spent(ticks, chunk_of_one):
    """AUTH applies; DNS is throttled until the process's three waits are spent; the cleanup's
    delete of AUTH is throttled once more, waits on its own, and succeeds. DNS's last failure
    was a throttle, which applied nothing, so it gets no delete. Mutations: pass no spare wait
    from `_rollback` (`None`) -- AUTH is named as left; ignore the throttle in `_send_all` --
    DNS's delete is an unexpected call."""
    gh = acquire_gh(AUTH, DNS).on(batch(create(AUTH_REF)), APPLIED)
    gh.on(batch(create(DNS_REF)), *[THROTTLED] * 4)
    gh.on(listing("shipmate/locks/dev/"), *[refs((AUTH_REF, NEW))] * 5)
    gh.on(dels((AUTH_REF, NEW)), THROTTLED, APPLIED)
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH, DNS], PR, ACQ, run=gh)
    assert exc.value.code == (
        "::error::could not lock 2 cell(s) of pull request #7: updateRefs failed after 4 "
        f"send(s): {WHY_THROTTLED}"
    )
    assert (ticks, gh.drained()) == ([60, 60, 60, 60], True)


def test_a_refusal_that_created_nothing_claims_no_create_released_on_an_unreadable_state():
    """Mutation: `released = cleaned == reason` (true with nothing created) -- the refusal
    claims created locks were released."""
    gh = acquire_gh(AUTH, held=[(AUTH, OLD, PR)]).on(batch(reenter(AUTH_REF, OLD)), FAIL)
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, HELD)))
    gh.on(commit_read(HELD), commit(HELD, message(12, "dev", "stacks/auth")))
    gh.on(PR_STATE_READ, FAIL)
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH], PR, ACQ, run=gh)
    assert type(exc.value) is SystemExit
    assert exc.value.code == (
        f"{AUTH_REFUSAL_12}\n::error::the state of pull request #7 could not be read (::error::"
        "command failed (1): gh api); the cell locks it re-entered are kept"
    )
    assert gh.drained()


def test_one_cleanup_wait_is_shared_by_the_create_and_reentry_deletes(ticks, monkeypatch):
    """Budget spent. One call creates DNS and re-enters AUTH behind a 502 whose read-back fails;
    the pull request is closed. DNS's delete is throttled and spends the cleanup's one wait;
    AUTH's fence delete is throttled with none left and stays, so the fence names it unreleased
    and not released. Mutations: give the fence its own spare (`[1]` in `_abandon`'s fence
    call) -- AUTH's delete waits and succeeds; name the fence's refs released before the deletes
    (`on_new` for `gone`) -- the message claims AUTH released; drop the out-list from
    `_fence_reentered`'s delete -- no `refusal` attribute; drop `left` from that delete -- the
    log ends without the remedy."""
    monkeypatch.setitem(_shipmate.rate_limit_spent, "waits", _shipmate.RATE_LIMIT_WAITS)
    gh = acquire_gh(AUTH, DNS, held=[(AUTH, OLD, PR)])
    gh.on(batch(reenter(AUTH_REF, OLD), create(DNS_REF)), BAD_GATEWAY)
    after = refs((AUTH_REF, NEW), (DNS_REF, NEW))
    gh.on(listing("shipmate/locks/dev/"), FAIL, after, after, after)
    gh.on(dels((DNS_REF, NEW)), THROTTLED, APPLIED).on(PR_STATE_READ, CLOSED_11)
    gh.on(dels((AUTH_REF, NEW)), THROTTLED)
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH, DNS], PR, ACQ, run=gh)
    assert exc.value.code == (
        f"::error::could not lock 2 cell(s) of pull request #7: {WHY_502}\n{UNREAD}\n"
        f"{CLOSED_TEXT}\n::error::could not release 1 cell lock(s): updateRefs failed after 1 "
        f"send(s): {WHY_THROTTLED}\n::error::{AUTH_REF} of `dev` / `stacks/auth` at {NEW} was "
        f"not released\n::error::{REMEDY}"
    )
    assert exc.value.refusal == (
        f"could not lock 2 cell(s) of pull request #7: {WHY_502}; 1 cell lock(s) left: {AUTH_REF} "
        f"of `dev` / `stacks/auth`; {REMEDY}"
    )
    assert (ticks, gh.drained()) == ([60], True)


def test_a_chunk_whose_first_send_never_started_is_not_cleaned(ticks, chunk_of_one, monkeypatch):
    """EDGE's throttled call waits out the 60 s send deadline and reads back applied, so APP's
    re-entry is never sent and gets no fence. A never-sent create would be left out anyway: no
    call of it failed, so `only_throttled` holds. Mutation: count a never-started chunk as sent
    (ignore `NOT_SENT` in `_send_all`) -- the fence's state read is an unexpected call."""
    monkeypatch.setattr(cl, "WRITE_DEADLINE", 120)
    gh = acquire_gh(EDGE, APP, held=[(APP, OLD, PR)]).on(batch(create(EDGE_REF)), THROTTLED)
    gh.on(listing("shipmate/locks/dev/"), refs((EDGE_REF, NEW)))
    gh.on(dels((EDGE_REF, NEW)), APPLIED)
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [EDGE, APP], PR, ACQ, run=gh)
    assert exc.value.code == (
        "::error::could not lock 2 cell(s) of pull request #7: not sent: the write deadline passed"
    )
    assert (ticks, gh.drained()) == ([60], True)


def test_an_unreadable_state_whose_create_cleanup_fails_names_the_remedy(one_send):
    """Mutations: drop `left` from `fence_open`'s unreadable-state cleanup; set the lock-left
    refusal only after `_abandon` -- no `refusal` attribute."""
    gh = acquire_gh(AUTH, DNS, held=[(AUTH, OLD, PR)])
    gh.on(batch(reenter(AUTH_REF, OLD), create(DNS_REF)), APPLIED).on(PR_STATE_READ, FAIL)
    gh.on(dels((DNS_REF, NEW)), FAIL).on(listing("shipmate/locks/dev/"), refs((DNS_REF, NEW)))
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH, DNS], PR, ACQ, run=gh)
    assert exc.value.code == (
        "::error::the state of pull request #7 could not be read (::error::command failed (1): gh "
        f"api); the cell locks it re-entered are kept\n::error::could not release 1 cell lock(s): "
        f"{WHY_FAIL}\n::error::{DNS_REF} of `dev` / `stacks/dns` at {NEW} was not released\n"
        f"::error::{REMEDY}"
    )
    assert exc.value.refusal == (
        "the state of pull request #7 could not be read (::error::command failed (1): gh api); the "
        f"cell locks it re-entered are kept; 1 cell lock(s) left: {DNS_REF} of `dev` / "
        f"`stacks/dns`; {REMEDY}"
    )
    assert gh.drained()


def test_a_502_chunk_read_back_absent_still_gets_its_delete_after_the_confirmed_ones(
    one_send, chunk_of_one
):
    """AUTH applies; DNS's call answers 502 and reads back absent, yet lands later. AUTH's
    delete goes first, then DNS's in a call of its own; the repository id is read once, by the
    acquisition. Mutations: treat every failure as a throttle in `_send_all` -- DNS's delete is
    never sent; send the unsure deletes first; drop `_repo_id`'s `functools.cache` -- a second
    read."""
    gh = acquire_gh(AUTH, DNS).on(batch(create(AUTH_REF)), APPLIED)
    gh.on(batch(create(DNS_REF)), BAD_GATEWAY).on(
        listing("shipmate/locks/dev/"), refs((AUTH_REF, NEW))
    )
    gh.on(dels((AUTH_REF, NEW)), APPLIED).on(dels((DNS_REF, NEW)), APPLIED)
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH, DNS], PR, ACQ, run=gh)
    assert exc.value.code == f"::error::could not lock 2 cell(s) of pull request #7: {WHY_502}"
    assert [key for key in gh.log if key[:7] == GRAPHQL_INPUT][2:] == [
        dels((AUTH_REF, NEW)),
        dels((DNS_REF, NEW)),
    ]
    assert (gh.log.count(REPO_ID_READ), gh.drained()) == (1, True)


def test_an_unsure_create_whose_delete_the_deadline_kept_from_being_sent_may_still_be_held(
    one_send, monkeypatch
):
    """The cleanup deadline has passed before the delete: the 502's create may still land.
    Mutation: flag a refused delete held whatever its group (`False` for `lock not in sure`) --
    the refusal drops `(may still be held)`."""
    monkeypatch.setattr(cl, "CLEANUP_DEADLINE", -1)
    gh = (
        acquire_gh(AUTH)
        .on(batch(create(AUTH_REF)), BAD_GATEWAY)
        .on(listing("shipmate/locks/dev/"), "[]")
    )
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH], PR, ACQ, run=gh)
    assert exc.value.code == (
        f"::error::could not lock 1 cell(s) of pull request #7: {WHY_502}\n::error::could not "
        f"release 1 cell lock(s): not sent: the write deadline passed\n::error::{AUTH_REF} of "
        f"`dev` / `stacks/auth` at {NEW} may still be held\n::error::{REMEDY}"
    )
    assert exc.value.refusal == (
        f"could not lock 1 cell(s) of pull request #7: {WHY_502}; 1 cell lock(s) left: {AUTH_REF} "
        f"of `dev` / `stacks/auth` (may still be held); {REMEDY}"
    )
    assert gh.drained()


def test_an_applied_create_read_absent_after_a_failed_delete_is_not_named(one_send, chunk_of_one):
    """AUTH's call applied, so its ref read absent after the failed delete is released; DNS's
    delete succeeds. Mutation: name every create read absent (drop `sure` from `maybe`'s
    exclusion) -- AUTH is named."""
    gh = acquire_gh(AUTH, DNS).on(batch(create(AUTH_REF)), APPLIED).on(batch(create(DNS_REF)), FAIL)
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, NEW)), "[]")
    gh.on(dels((AUTH_REF, NEW)), FAIL).on(dels((DNS_REF, NEW)), APPLIED)
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH, DNS], PR, ACQ, run=gh)
    assert exc.value.code == f"::error::could not lock 2 cell(s) of pull request #7: {WHY_FAIL}"
    assert not hasattr(exc.value, "refusal")
    assert gh.drained()


def test_a_502_then_a_throttle_without_a_wait_still_cleans_the_create(ticks, monkeypatch):
    """Budget spent. Send 1 answers 502 and reads back absent; send 2 is throttled with no wait
    left. The 502 may still land, so the create gets its conditional delete. Mutation: judge by
    the last failed call alone (`only[0] = throttled`) -- the delete is never sent."""
    monkeypatch.setitem(_shipmate.rate_limit_spent, "waits", _shipmate.RATE_LIMIT_WAITS)
    gh = acquire_gh(AUTH).on(batch(create(AUTH_REF)), BAD_GATEWAY, THROTTLED)
    gh.on(listing("shipmate/locks/dev/"), "[]", "[]").on(dels((AUTH_REF, NEW)), APPLIED)
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH], PR, ACQ, run=gh)
    assert exc.value.code == (
        "::error::could not lock 1 cell(s) of pull request #7: updateRefs failed after 2 "
        f"send(s): {WHY_THROTTLED}"
    )
    assert (ticks, gh.drained()) == ([2], True)


def test_a_502_then_a_throttle_refused_by_another_holder_still_cleans_the_create(
    ticks, monkeypatch
):
    """As above, but send 2's read-back finds #12 holding AUTH. Mutation: judge by the last
    failed call alone (`only[0] = throttled`) -- the conditional delete is never sent."""
    monkeypatch.setitem(_shipmate.rate_limit_spent, "waits", _shipmate.RATE_LIMIT_WAITS)
    gh = acquire_gh(AUTH).on(batch(create(AUTH_REF)), BAD_GATEWAY, THROTTLED)
    held = refs((AUTH_REF, HELD))
    gh.on(listing("shipmate/locks/dev/"), "[]", held, held)
    gh.on(commit_read(HELD), commit(HELD, message(12, "dev", "stacks/auth")))
    gh.on(dels((AUTH_REF, NEW)), FAIL)
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH], PR, ACQ, run=gh)
    assert type(exc.value) is _shipmate.Refused
    assert exc.value.code == AUTH_REFUSAL_12
    assert (ticks, gh.drained()) == ([2], True)


def test_an_unreadable_state_names_a_create_whose_delete_read_absent_as_maybe_held(one_send):
    """AUTH re-entered and DNS created in one call left at its source; DNS's conditional delete
    fails and reads absent, which confirms no release. Mutation: count a delete read absent as
    confirmed (`read + deleted` into `confirmed`) -- the refusal claims created locks
    released."""
    gh = acquire_gh(AUTH, DNS, held=[(AUTH, OLD, PR)])
    gh.on(batch(reenter(AUTH_REF, OLD), create(DNS_REF)), FAIL)
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD)), refs((AUTH_REF, OLD)))
    gh.on(dels((DNS_REF, NEW)), FAIL).on(PR_STATE_READ, FAIL)
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH, DNS], PR, ACQ, run=gh)
    assert exc.value.code == (
        f"::error::could not lock 2 cell(s) of pull request #7: {WHY_FAIL}\n::error::{DNS_REF} may "
        f"still be held: no delete call confirmed its release\n::error::{REMEDY}\n::error::the "
        "state of pull request #7 could not be read (::error::command failed (1): gh api); the "
        "cell locks it re-entered are kept"
    )
    assert exc.value.refusal == (
        f"could not lock 2 cell(s) of pull request #7: {WHY_FAIL}; 1 cell lock(s) left: {DNS_REF} "
        f"of `dev` / `stacks/dns` (may still be held); {REMEDY}"
    )
    assert gh.drained()


def test_a_malformed_response_refuses_before_any_ref_write():
    """Mutation: catch only `SystemExit` in `acquire` -- the KeyError escapes."""
    gh = acquire_gh(AUTH)
    gh.calls[tuple(commit_write(AUTH))] = ["{}"]
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH], PR, ACQ, run=gh)
    assert type(exc.value) is SystemExit
    assert exc.value.code == (
        "::error::could not lock the cells: an API response was malformed (KeyError('sha'))"
    )
    assert gh.drained()


# --- phase deadlines ----------------------------------------------------------------------------


class Clock:
    """A clock at 0 that each sleep advances; `sleeps` records them."""

    def __init__(self):
        self.now, self.sleeps = 0, []

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(_shipmate, "_clock", lambda: c.now)
    monkeypatch.setattr(_shipmate, "_sleep", c.sleep)
    return c


def timed(gh, clock, spend=None):
    """`(run, limits)`: a `run` double over `gh` that records `_shipmate.gh_timeout(argv)` at
    each call in `limits`, refuses a call with none left as `run` does, and moves `clock` on by
    `spend[i]` seconds during the 0-based call `i`."""
    limits, spend = [], spend or {}

    def run(argv, stdin=None):
        limit = _shipmate.gh_timeout(argv)
        limits.append(limit)
        if limit <= 0:
            raise SystemExit(f"not sent: no time left before the deadline: {' '.join(argv)}")
        clock.now += spend.get(len(limits) - 1, 0)
        return gh(argv, stdin)

    return run, limits


PROD = cell("stacks/auth", "prod")
PROD_REF = ref_of(PROD)
NO_TIME = "not sent: no time left before the deadline: gh api repos/acme/infra/git"


def test_a_send_keeps_the_read_back_reserve_and_starts_only_before_it(clock):
    """With 100 s left the send gets 40; with 50 s left none starts. Mutations: drop the reserve
    (`send_by = deadline`) -- the send gets 100; drop the cap around `_batch` -- the send gets
    100."""
    gh = Gh().on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), APPLIED)
    run, limits = timed(gh, clock)
    assert cl._delete(REPO, [lock(AUTH_REF, OLD)], run, 100) == ([lock(AUTH_REF, OLD)], [])
    assert limits == [100, 40]
    run, limits = timed(Gh().on(REPO_ID_READ, REPO_ID), clock)
    assert cl._delete(REPO, [lock(AUTH_REF, OLD)], run, 50) == (
        [],
        [(lock(AUTH_REF, OLD), "not sent: the write deadline passed", cl.Outcome.NOT_SENT)],
    )
    assert clock.sleeps == []


def test_a_ten_prefix_chunk_at_the_start_of_the_phase_is_sent(clock):
    """One read-back reserve for the whole chunk, whatever its prefixes. Mutation: reserve
    `READBACK` per prefix -- no send starts."""
    locks = [lock(cl.ref_name(f"e{n}", "stacks/a"), OLD, env=f"e{n}") for n in range(10)]
    gh = Gh().on(REPO_ID_READ, REPO_ID).on(dels(*[(x.ref, OLD) for x in locks]), APPLIED)
    assert cl._delete(REPO, locks, timed(gh, clock)[0], 300) == (locks, [])
    assert gh.drained()


def test_each_read_of_a_failed_writes_read_back_gets_at_most_the_read_back_window(clock):
    """The write fails at the start of a 300 s phase. Mutation: run `_seen` under the phase
    deadline only -- the read gets 120."""
    gh = Gh().on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), FAIL)
    gh.on(listing("shipmate/locks/dev/"), "[]")
    run, limits = timed(gh, clock)
    assert cl._delete(REPO, [lock(AUTH_REF, OLD)], run, 300) == ([lock(AUTH_REF, OLD)], [])
    assert (limits, gh.drained()) == ([120, 120, 60], True)


def test_a_read_back_whose_first_read_spends_its_window_refuses_the_chunk_unread(clock):
    """One call creates AUTH and PROD behind a 502; the read of dev/ takes the read-back's 60 s,
    so prod/ is not read: the chunk refuses unread, and both creates, whose cleanup delete is
    refused unread too, are named may still be held. Mutation: give each prefix its own 60 s
    (`gh_deadline(READBACK)` around each read) -- the second read is an unexpected call."""
    gh = acquire_gh(AUTH, PROD).on(batch(create(AUTH_REF), create(PROD_REF)), BAD_GATEWAY)
    gh.on(listing("shipmate/locks/dev/"), "[]", FAIL)
    gh.on(dels((AUTH_REF, NEW), (PROD_REF, NEW)), FAIL)
    run, limits = timed(gh, clock, {6: 60})
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH, PROD], PR, ACQ, run=run)
    unread = f"{NO_TIME}/matching-refs/shipmate/locks/prod/"
    assert exc.value.code == (
        f"::error::could not lock 2 cell(s) of pull request #7: {WHY_502}\n::error::could not "
        f"read the cell lock refs back: {unread}\n::error::could not release 2 cell lock(s): "
        f"{WHY_FAIL}\n{UNREAD}\n::error::{AUTH_REF} of `dev` / `stacks/auth` at {NEW} may still be "
        f"held\n::error::{PROD_REF} of `prod` / `stacks/auth` at {NEW} may still be held\n"
        f"::error::{REMEDY}"
    )
    assert exc.value.refusal == (
        f"could not lock 2 cell(s) of pull request #7: {WHY_502}; 2 cell lock(s) left: {AUTH_REF} "
        f"of `dev` / `stacks/auth` (may still be held), {PROD_REF} of `prod` / `stacks/auth` (may "
        f"still be held); {REMEDY}"
    )
    assert (limits[5:8], gh.drained()) == ([120, 60, 0], True)


def test_a_write_failing_at_the_end_of_the_send_phase_still_gets_its_read_back(monkeypatch, clock):
    """The 502 returns at the send deadline (120 s of 180): each read of the read-back still
    gets 60 s; the chunk stays at its source and refuses, and the creates, whose cleanup delete
    reads them absent, are named may still be held. Mutation: run `_seen` under the send deadline
    (`send_by`) -- the reads have no time and the chunk refuses unread."""
    gh = acquire_gh(AUTH, PROD).on(batch(create(AUTH_REF), create(PROD_REF)), BAD_GATEWAY)
    gh.on(listing("shipmate/locks/dev/"), "[]", "[]").on(
        listing("shipmate/locks/prod/"), "[]", "[]"
    )
    gh.on(dels((AUTH_REF, NEW), (PROD_REF, NEW)), FAIL)
    monkeypatch.setattr(cl, "WRITE_DEADLINE", 180)
    run, limits = timed(gh, clock, {5: 120})
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH, PROD], PR, ACQ, run=run)
    assert exc.value.code == (
        f"::error::could not lock 2 cell(s) of pull request #7: {WHY_502}\n::error::{AUTH_REF}, "
        f"{PROD_REF} may still be held: no delete call confirmed its release\n::error::{REMEDY}"
    )
    assert exc.value.refusal == (
        f"could not lock 2 cell(s) of pull request #7: {WHY_502}; 2 cell lock(s) left: {AUTH_REF} "
        f"of `dev` / `stacks/auth` (may still be held), {PROD_REF} of `prod` / `stacks/auth` (may "
        f"still be held); {REMEDY}"
    )
    assert (limits[5:8], clock.sleeps, gh.drained()) == ([120, 60, 60], [], True)


def test_a_throttle_whose_wait_would_end_past_the_send_deadline_is_read_back_and_refused(clock):
    """40 s left to the send deadline, less than a 60 s wait: no wait, the read-back runs and
    the chunk refuses. Mutation: compare the wait with `deadline` instead of `send_by` -- it
    waits 60 s."""
    gh = Gh().on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), THROTTLED)
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD)))
    why = f"updateRefs failed after 1 send(s): {WHY_THROTTLED}"
    assert cl._delete(REPO, [lock(AUTH_REF, OLD)], timed(gh, clock)[0], 100) == (
        [],
        [(lock(AUTH_REF, OLD), why, cl.Outcome.REFUSED_READ_ON_THIS_RUN)],
    )
    assert (clock.sleeps, gh.drained()) == ([], True)


def test_a_part_applied_read_without_its_wait_and_read_back_left_refuses_at_once(
    monkeypatch, clock
):
    """The call fails at the send deadline (120 s of 180) and reads part applied; a 2 s wait and
    a 60 s read-back pass the deadline, so it refuses with no sleep. Mutation: drop `READBACK`
    from the reread check -- it sleeps, and the second read is an unexpected call."""
    gh = acquire_gh(AUTH, DNS).on(batch(create(AUTH_REF), create(DNS_REF)), FAIL)
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, NEW)))
    gh.on(dels((AUTH_REF, NEW), (DNS_REF, NEW)), APPLIED)
    monkeypatch.setattr(cl, "WRITE_DEADLINE", 180)
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH, DNS], PR, ACQ, run=timed(gh, clock, {5: 120})[0])
    assert exc.value.code == f"::error::could not lock 2 cell(s) of pull request #7: {WHY_FAIL}"
    assert (clock.sleeps, gh.drained()) == ([], True)


def test_a_moved_refs_holder_read_ends_by_the_send_phase_and_cleanup_keeps_its_window(
    monkeypatch, clock
):
    """The read-back ends at the 180 s deadline with AUTH on another commit: its holder read has
    no time left, so the chunk refuses, and the cleanup still deletes the create. Mutation: run
    `_moved` outside the send phase's deadline -- the holder read is an unexpected call."""
    gh = acquire_gh(AUTH).on(batch(create(AUTH_REF)), FAIL)
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, HELD))).on(dels((AUTH_REF, NEW)), APPLIED)
    monkeypatch.setattr(cl, "WRITE_DEADLINE", 180)
    run, limits = timed(gh, clock, {4: 120, 5: 60})
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH], PR, ACQ, run=run)
    assert type(exc.value) is SystemExit
    assert exc.value.code == (
        f"::error::could not lock 1 cell(s) of pull request #7: {WHY_FAIL}\n::error::could not "
        f"read the holder of a moved cell lock: {NO_TIME}/commits/{HELD}"
    )
    assert (limits[4:], gh.drained()) == ([120, 60, 0, 60], True)


def test_a_timed_out_write_is_read_back_and_cleaned(sleeps):
    """A `GhTimeout` on `updateRefs` is read back like a 502 and the create cleaned; no
    `GhTimeout` leaves `acquire`. Mutation: re-raise a `GhTimeout` in `_send_calls` -- the
    read-back is never sent."""
    timeout = _shipmate.GhTimeout("gh did not answer within 120 s: gh api graphql")
    gh = acquire_gh(AUTH).on(batch(create(AUTH_REF)), timeout)
    gh.on(listing("shipmate/locks/dev/"), FAIL).on(dels((AUTH_REF, NEW)), APPLIED)
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH], PR, ACQ, run=gh)
    assert type(exc.value) is SystemExit
    assert exc.value.code == (
        "::error::could not lock 1 cell(s) of pull request #7: updateRefs failed after 1 send(s): "
        f"gh did not answer within 120 s: gh api graphql\n{UNREAD}"
    )
    assert gh.drained()


def test_a_cleanup_with_no_time_left_names_every_unsure_create(
    monkeypatch, tmp_path, clock, capsys
):
    """One call creates AUTH and PROD behind a 502 that returns at the send deadline (120 s of
    180); with no cleanup window past it neither delete starts, and both creates are named may
    still be held in the log and in `refusal`. Mutation: give a never-sent delete the outcome of
    one read on this run (`REFUSED_READ_ON_THIS_RUN` at the start check) -- neither is named
    may still be held."""
    monkeypatch.setattr(cl, "WRITE_DEADLINE", 180)
    monkeypatch.setattr(cl, "CLEANUP_DEADLINE", 0)
    gh = acquire_gh(AUTH, PROD).on(batch(create(AUTH_REF), create(PROD_REF)), BAD_GATEWAY)
    gh.on(listing("shipmate/locks/dev/"), "[]").on(listing("shipmate/locks/prod/"), "[]")
    run, _ = timed(gh, clock, {5: 120})
    with pytest.raises(SystemExit) as exc:
        _shipmate.run_annotated(
            lambda: _main(monkeypatch, tmp_path, "acquire", run, _cells(AUTH, PROD)),
            refusal_output=True,
        )
    assert exc.value.code == 1
    assert capsys.readouterr().err == (
        f"::error::could not lock 2 cell(s) of pull request #7: {WHY_502}\n::error::could not "
        "release 2 cell lock(s): not sent: the write deadline passed\n"
        f"::error::{AUTH_REF} of `dev` / `stacks/auth` at {NEW} may still be held\n"
        f"::error::{PROD_REF} of `prod` / `stacks/auth` at {NEW} may still be held\n"
        f"::error::{REMEDY}\n"
    )
    assert github_outputs(tmp_path / "out") == {
        "refusal": f"could not lock 2 cell(s) of pull request #7: {WHY_502}; 2 cell lock(s) left: "
        f"{AUTH_REF} of `dev` / `stacks/auth` (may still be held), {PROD_REF} of `prod` / "
        f"`stacks/auth` (may still be held); {REMEDY}"
    }
    assert (clock.sleeps, gh.drained()) == ([], True)


#: A refused delete's gh text quoting the read-back failure's words.
QUOTING = SystemExit(
    "::error::command failed (1): gh api x | could not read the cell lock refs back"
)
WHY_QUOTING = (
    "updateRefs failed after 1 send(s): command failed (1): gh api x | could not read the cell "
    "lock refs back"
)


@pytest.mark.parametrize(
    ("read_back", "why", "maybe"),
    [
        pytest.param(refs((AUTH_REF, NEW)), WHY_QUOTING, False, id="read-at-source"),
        pytest.param(FAIL, f"{WHY_QUOTING}\n{UNREAD}", True, id="read-failed"),
    ],
)
def test_a_rollback_names_a_refused_unsure_create_by_its_outcome_not_its_text(
    clock, read_back, why, maybe, monkeypatch
):
    """One gh text, two outcomes: read at its source until the deadline, the create is held;
    unread, it may still be held. Mutations: decide by the text (`could not read the cell lock
    refs back` in `why`) -- read-at-source is named may still be held; rebuild the `_Unsent` in
    `_classified` with `REFUSED_READ_ON_THIS_RUN` -- read-failed is not."""
    monkeypatch.setattr(cl, "MIN_SEND", 0)
    gh = Gh().on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, NEW)), QUOTING)
    gh.on(listing("shipmate/locks/dev/"), read_back)
    unfreed = []
    got = cl._rollback(REPO, [], "::error::why", gh, 61, unsure=[AUTH_NEW], unfreed=unfreed)
    state = "may still be held" if maybe else "was not released"
    assert got == (
        f"::error::why\n::error::could not release 1 cell lock(s): {why}\n::error::{AUTH_REF} of "
        f"`dev` / `stacks/auth` at {NEW} {state}"
    )
    assert (unfreed, clock.sleeps, gh.drained()) == ([(AUTH_NEW, maybe)], [], True)


def test_acquires_preparation_reads_and_writes_end_by_the_prepare_deadline(clock):
    """The lock listing takes 100 s, so each later preparation call gets the 80 s left. Mutation:
    leave `_prepare` outside `gh_deadline(PREPARE_DEADLINE)` -- each gets 120."""
    gh = acquire_gh(AUTH).on(batch(create(AUTH_REF)), APPLIED).on(PR_STATE_READ, OPEN)
    run, limits = timed(gh, clock, {0: 100})
    assert cl.acquire(REPO, [AUTH], PR, ACQ, run=run) == locked(AUTH)
    assert (limits, gh.drained()) == ([120, 80, 80, 80, 120, 120], True)


# --- fence_open ----------------------------------------------------------------------------------


MERGED_HEAD = "e" * 40


def _pr_state(state, closed_at=None, head=MERGED_HEAD):
    nodes = [{"createdAt": closed_at}] if closed_at else []
    return json.dumps({"state": state, "headRefOid": head, "timelineItems": {"nodes": nodes}})


PR_STATE_READ = [
    "gh",
    "api",
    "graphql",
    "-f",
    PR_STATE,
    "-f",
    "owner=acme",
    "-f",
    "name=infra",
    "-F",
    f"pr={PR}",
    "--jq",
    ".data.repository.pullRequest",
]
OPEN = _pr_state("OPEN")
BAD_GATEWAY = SystemExit("::error::command failed (1): gh api x\ngh: Bad Gateway (HTTP 502)")


def test_repo_id_retries_a_transient_failure(sleeps):
    """The double serves both answers from one argv. Mutation: call `run([...])` without
    `retried` -- the 502 raises."""
    gh = Gh().on(REPO_ID_READ, BAD_GATEWAY, REPO_ID + "\n")
    assert (cl._repo_id(REPO, gh), gh.drained(), sleeps) == (REPO_ID, True, [2])


def test_repo_id_reads_again_after_a_failure(sleeps):
    """A failure is not cached; the success is. Mutations, each run: catch the `SystemExit`
    inside `_repo_id` and return it -- the first call returns it; drop `@functools.cache` -- the
    third call is an unexpected read."""
    gh = Gh().on(REPO_ID_READ, BAD_GATEWAY, BAD_GATEWAY, BAD_GATEWAY, REPO_ID)
    with pytest.raises(SystemExit):
        cl._repo_id(REPO, gh)
    assert (cl._repo_id(REPO, gh), cl._repo_id(REPO, gh), gh.drained()) == (REPO_ID, REPO_ID, True)


TWO_LOCKS = [lock(AUTH_REF, OLD), lock(DNS_REF, OTHER, stack="stacks/dns")]


def test_rollback_reads_the_repository_id_once_for_every_lock(sleeps, chunk_of_one):
    """The read's failure joins `reason`, no delete is sent, and the log names each lock with the
    remedy: the creates whose call applied as not released and held, the unsure create as may
    still be held. Mutations: drop `_delete`'s pre-loop `_repo_id` read -- the first send reads
    it inside `_send`, whose read-back is an unexpected call; leave the unsent locks out of the
    out-list; flag every unsent lock may still be held; drop the unsent lines from the log."""
    gh = Gh().on(REPO_ID_READ, BAD_GATEWAY, BAD_GATEWAY, BAD_GATEWAY)
    edge, unfreed = lock(EDGE_REF, NEW, stack="stacks/edge"), []
    cleaned = cl._rollback(
        REPO,
        TWO_LOCKS,
        "::error::why",
        gh,
        FAR,
        f"\n::error::{REMEDY}",
        unsure=[edge],
        unfreed=unfreed,
    )
    log = (
        f"::error::why\n{BAD_GATEWAY.code}\n::error::{AUTH_REF} of `dev` / `stacks/auth` at {OLD} "
        f"was not released\n::error::{DNS_REF} of `dev` / `stacks/dns` at {OTHER} was not "
        f"released\n::error::{EDGE_REF} of `dev` / `stacks/edge` at {NEW} may still be held\n"
        f"::error::{REMEDY}"
    )
    assert (cleaned, sleeps, gh.drained(), unfreed) == (
        log,
        [2, 5],
        True,
        [(TWO_LOCKS[0], False), (TWO_LOCKS[1], False), (edge, True)],
    )


def test_deleted_names_each_installed_lock_unsent_on_a_failed_repository_id_read(sleeps):
    """Each lock passed is known installed: named not released, held, with the remedy.
    Mutations: flag them may still be held (`True`) -- the out-list differs; drop the unsent
    lines from the log."""
    gh = Gh().on(REPO_ID_READ, BAD_GATEWAY, BAD_GATEWAY, BAD_GATEWAY)
    unfreed = []
    got = cl._deleted(
        REPO, TWO_LOCKS, "::error::head", gh, FAR, left=f"\n::error::{REMEDY}", unfreed=unfreed
    )
    log = (
        f"::error::head\n{BAD_GATEWAY.code}\n::error::{AUTH_REF} of `dev` / `stacks/auth` at {OLD} "
        f"was not released\n::error::{DNS_REF} of `dev` / `stacks/dns` at {OTHER} was not "
        f"released\n::error::{REMEDY}"
    )
    assert (got, gh.drained(), unfreed) == (
        log,
        True,
        [(TWO_LOCKS[0], False), (TWO_LOCKS[1], False)],
    )


def test_a_lock_left_refusal_whose_one_lock_fits_after_the_cut_has_no_tail():
    """A 4000-character cause and one lock: the cause is cut to fit it with no room reserved for
    a tail, and no `and 0 more` tail follows. Mutations: append the tail whatever the count --
    `and 0 more` appears; reserve the tail for the last entry too -- 3650 characters are kept."""
    got = cl._left_refusal("::error::" + "c" * 4000, PR, [(lock(AUTH_REF, NEW), False)])
    assert got == (
        f"{'c' * 3690}...; 1 cell lock(s) left: {AUTH_REF} of `dev` / `stacks/auth`; {REMEDY}"
    )


def test_a_lock_left_refusal_lists_the_ref_alone_when_its_whole_entry_does_not_fit():
    """A first label past the cap: that lock is its ref alone, still marked may still be held,
    and the second lock still fits. Mutations: keep the whole first entry -- the cause is cut to
    `...` and both locks are counted; drop the mark from the ref-alone entry."""
    stack = "stacks/" + "a" * 4000
    big = lock(cl.ref_name("dev", stack), NEW, stack=stack)
    got = cl._left_refusal("::error::why", PR, [(big, True), (lock(AUTH_REF, NEW), False)])
    assert got == (
        f"why; 2 cell lock(s) left: {big.ref} (may still be held), {AUTH_REF} of `dev` / "
        f"`stacks/auth`; {REMEDY}"
    )


def test_a_lock_left_refusal_keeps_a_last_whole_entry_that_fits_only_without_the_tail():
    """One lock whose entry fits beside a 7-character cut cause only with no tail reserved: the
    entry stays whole. Mutation: reserve the tail for the last entry too -- the ref alone."""
    stack = "stacks/" + "a" * 3687
    big = lock(cl.ref_name("dev", stack), NEW, stack=stack)
    got = cl._left_refusal("::error::" + "c" * 4000, PR, [(big, False)])
    assert got == f"ccccccc...; 1 cell lock(s) left: {big.ref} of `dev` / `{stack}`; {REMEDY}"


def test_a_lock_left_refusal_lists_every_lock_when_all_fit_without_the_tail():
    """The cause is cut to fit AUTH beside the tail; the two short locks after it fit only with no
    tail reserved, so all three are listed. Mutation: remove the all-fit pre-check -- `and 2
    more` replaces the short locks."""
    short = [lock(r, NEW, stack="s") for r in ("r1", "r2")]
    unfreed = [(lock(AUTH_REF, NEW), False)] + [(x, False) for x in short]
    got = cl._left_refusal("::error::" + "c" * 4000, PR, unfreed)
    assert got == (
        f"{'c' * 3650}...; 3 cell lock(s) left: {AUTH_REF} of `dev` / `stacks/auth`, r1 of `dev` / "
        f"`s`, r2 of `dev` / `s`; {REMEDY}"
    )


def test_a_lock_left_refusal_takes_a_reason_without_the_error_prefix_whole():
    """Mutation: read the first error whatever the prefix (`split_errors(reason)[0]`) --
    IndexError."""
    got = cl._left_refusal("plain\n  text", PR, [(lock(AUTH_REF, NEW), False)])
    assert got == f"plain text; 1 cell lock(s) left: {AUTH_REF} of `dev` / `stacks/auth`; {REMEDY}"


def test_rollback_keeps_the_first_groups_refused_locks_when_the_second_raises(monkeypatch):
    """Mutation: drop the refused locks from `_rollback`'s `except` -- the first group's
    lock is missing from the out-list."""
    first, edge, unfreed = TWO_LOCKS[0], lock(EDGE_REF, NEW, stack="stacks/edge"), []
    answers = [([], [(first, "why")]), SystemExit("::error::boom")]

    def delete(repo, locks, run, deadline, spare=None, confirmed=None):
        answer = answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    monkeypatch.setattr(cl, "_delete", delete)
    cleaned = cl._rollback(REPO, [first], "::error::why", Gh(), FAR, unsure=[edge], unfreed=unfreed)
    log = f"::error::why\n::error::boom\n::error::{EDGE_REF} of `dev` / `stacks/edge` at {NEW} may "
    assert (cleaned, unfreed) == (log + "still be held", [(first, False), (edge, True)])


def test_pr_state_retries_a_transient_failure(sleeps):
    """Mutation: call `run([...])` without `retried` -- the read refuses."""
    gh = Gh().on(PR_STATE_READ, BAD_GATEWAY, OPEN)
    assert (cl._pr_state(REPO, PR, gh), gh.drained(), sleeps) == (
        ("OPEN", [], MERGED_HEAD),
        True,
        [2],
    )


@pytest.mark.parametrize(
    ("state", "closed"),
    [
        pytest.param("CLOSED", "2026-10-24T11:00:00", id="closed"),
        pytest.param("OPEN", "2026-10-24T11:00:00", id="reopened-after-commit"),
        pytest.param("OPEN", "2026-10-24T10:00:00", id="closed-same-second"),
    ],
)
def test_the_fence_refuses_and_deletes_every_installed_lock(state, closed):
    """Mutations: check `state` only (reopened-after-commit passes); compare the close `<=` the
    commit (closed-same-second passes); raise without the rollback (no delete is sent); apply the
    merge's pending-check filter whatever the state (the check read is an unexpected call)."""
    installed = [lock(AUTH_REF, NEW), lock(DNS_REF, OTHER, stack="stacks/dns")]
    gh = Gh().on(PR_STATE_READ, _pr_state(state, closed + "Z")).on(REPO_ID_READ, REPO_ID)
    gh.on(dels((AUTH_REF, NEW), (DNS_REF, OTHER)), APPLIED)
    with pytest.raises(SystemExit) as exc:
        cl.fence_open(REPO, PR, installed, [], run=gh, deadline=FAR)
    assert exc.value.code == (
        "::error::pull request #7 was closed while this run acquired its cell locks (state "
        f"{state}, last closed {closed}+00:00); {AUTH_REF}, {DNS_REF} released"
    )
    assert gh.drained()


@pytest.mark.parametrize(
    "state",
    [
        pytest.param(_pr_state("OPEN"), id="never-closed"),
        pytest.param(_pr_state("OPEN", "2026-10-24T09:59:59Z"), id="closed-earlier"),
    ],
)
def test_the_fence_passes_an_open_pull_request_with_no_later_close(state):
    """Mutation: compare the close `>` the commit (closed-earlier refuses)."""
    gh = Gh().on(PR_STATE_READ, state)
    cl.fence_open(REPO, PR, [lock(AUTH_REF, NEW)], [], run=gh, deadline=FAR)
    assert gh.drained()


def test_a_confirmed_close_whose_delete_fails_names_the_lock_left_in_the_refusal(one_send):
    """The log carries the remedy too. Mutations: drop the out-list from `fence_open`'s
    confirmed-close delete -- no `refusal` attribute; drop `left` from that delete -- the log
    ends without the remedy."""
    gh = acquire_gh(AUTH).on(batch(create(AUTH_REF)), APPLIED).on(PR_STATE_READ, CLOSED_11)
    gh.on(dels((AUTH_REF, NEW)), FAIL).on(listing("shipmate/locks/dev/"), refs((AUTH_REF, NEW)))
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH], PR, ACQ, run=gh)
    assert exc.value.code == (
        f"{CLOSED_TEXT}\n::error::could not release 1 cell lock(s): {WHY_FAIL}\n"
        f"::error::{AUTH_REF} of `dev` / `stacks/auth` at {NEW} was not released\n::error::{REMEDY}"
    )
    assert exc.value.refusal == (
        f"{CLOSED_TEXT.removeprefix('::error::')}; 1 cell lock(s) left: {AUTH_REF} of `dev` / "
        f"`stacks/auth`; {REMEDY}"
    )
    assert gh.drained()


def test_a_lock_left_refusal_past_the_cap_names_whole_locks_then_counts_the_rest():
    """The cause is the first error, its lines joined. Mutation: join everything and cut at
    `REASON_CAP` -- the last name is cut and the tail and remedy are lost."""
    stacks = [f"stacks/s{n:02}" for n in range(40)]
    locks = [lock(cl.ref_name("dev", s), NEW, stack=s) for s in stacks]
    names = [f"{cl.ref_name('dev', s)} of `dev` / `{s}`" for s in stacks]
    got = cl._left_refusal("::error::why\n  more\n::error::second", PR, [(x, False) for x in locks])
    assert got == (
        f"why more; 40 cell lock(s) left: {', '.join(names[:32])} and 8 more; the run log names "
        f"every one; {REMEDY}"
    )


def test_a_lock_left_refusal_cuts_a_long_cause_and_writes_one_line_at_the_cap(
    monkeypatch, tmp_path
):
    """A 4000-character cause, a first label of 3110 characters holding a lone CR, and a second
    lock: the cause is cut to fit the first label, the CR reads as a space, and the line is
    exactly `REASON_CAP` long. Mutations: budget only the list (leave the cause uncut) -- the
    cap cuts the tail and remedy; write the override without the strip-and-join in
    `run_annotated` -- the CR splits the line."""
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    stack = "stacks/" + "a" * 1500 + "\r" + "b" * 1500
    big = lock(cl.ref_name("dev", stack), NEW, stack=stack)

    def fail():
        unfreed = [(big, False), (lock(AUTH_REF, NEW), False)]
        raise cl._with_left(SystemExit("::error::" + "c" * 4000), PR, unfreed)

    with pytest.raises(SystemExit):
        _shipmate.run_annotated(fail, refusal_output=True)
    shown = stack.replace("\r", " ")
    line = (
        f"{'c' * 653}...; 2 cell lock(s) left: {big.ref} of `dev` / `{shown}` and 1 more; the "
        f"run log names every one; {REMEDY}"
    )
    assert (out.read_bytes().decode(), len(line)) == (f"refusal={line}\n", 4000)


def test_run_annotated_writes_a_refusal_override_beside_refused_by_rule(monkeypatch, tmp_path):
    """Mutations: ignore the `refusal` attribute in `run_annotated` -- the first error is
    written; drop the marks -- no `refused_by_rule`."""
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))

    def refuse():
        exc = _shipmate.Refused("::error::first\n::error::second")
        exc.refusal = "over\n ride"
        raise exc

    with pytest.raises(SystemExit):
        _shipmate.run_annotated(refuse, refusal_output=True)
    assert github_outputs(out) == {"refusal": "over ride", "refused_by_rule": "true"}


DNS_REFUSAL = (
    "::error::`dev` / `stacks/dns` is locked by #12; wait for #12 to merge or close, then "
    "re-plan. If #12 has already merged or closed, comment `shipmate unlock dev --evict` once "
    "#12's apply, auto and deploy runs have ended"
)
CLOSED_11 = _pr_state("CLOSED", "2026-10-24T11:00:00Z")
CLOSED_TEXT = (
    "::error::pull request #7 was closed while this run acquired its cell locks (state CLOSED, "
    "last closed 2026-10-24T11:00:00+00:00)"
)


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        pytest.param(FAIL, "::error::command failed (1): gh api", id="read-fails"),
        pytest.param('{"state": "OPEN"}', "'timelineItems'", id="malformed"),
        pytest.param(_pr_state(None), "state None", id="no-state"),
    ],
)
def test_an_unreadable_state_after_success_keeps_reentered_locks_and_releases_created_ones(
    answer, why
):
    """AUTH re-entered and DNS created, then the state read fails: only DNS is deleted.

    Mutations: treat an unreadable state as closed in `fence_open` (the two-lock delete is an
    unexpected call); read any `state` but `OPEN` as closed in `_pr_state` (no-state deletes
    AUTH_REF); skip the rollback of `created` (DNS_REF's delete is never sent)."""
    gh = acquire_gh(AUTH, DNS, held=[(AUTH, OLD, PR)])
    gh.on(batch(reenter(AUTH_REF, OLD), create(DNS_REF)), APPLIED).on(PR_STATE_READ, answer)
    gh.on(dels((DNS_REF, NEW)), APPLIED)
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH, DNS], PR, ACQ, run=gh)
    assert exc.value.code == (
        f"::error::the state of pull request #7 could not be read ({why}); the cell locks it "
        f"re-entered are kept; {DNS_REF} released"
    )
    assert gh.drained()


@pytest.mark.parametrize(
    ("write", "reads", "sleeps"),
    [
        pytest.param(120, [120, 78], [2], id="write-at-its-cap"),
        pytest.param(0, [120, 120, 73], [2, 5], id="write-at-once"),
    ],
)
def test_a_slow_close_state_read_leaves_the_deletes_their_reserve(clock, write, reads, sleeps):
    """AUTH re-entered and DNS created, then every state read times out: the reads end at 320,
    `DELETE_RESERVE` before the cleanup deadline (420), whenever they start, and DNS's delete
    still gets its 40 s. Mutations: drop the reserve (one shared deadline) -- the delete is not
    sent and DNS is not released; give the read a fixed 320 s window from its start -- the
    write-at-its-cap reads run to 420 and DNS is not released; change a term of `DELETE_RESERVE`
    (`+ 30` to `+ 29`) -- the reads end at 321."""
    gh = acquire_gh(AUTH, DNS, held=[(AUTH, OLD, PR)])
    gh.on(batch(reenter(AUTH_REF, OLD), create(DNS_REF)), APPLIED)
    gh.on(dels((DNS_REF, NEW)), APPLIED)
    timed_run, limits = timed(gh, clock, {5: write})

    def run(argv, stdin=None):
        if argv != PR_STATE_READ:
            return timed_run(argv, stdin)
        limit = _shipmate.gh_timeout(argv)
        limits.append(limit)
        clock.now += limit
        raise _shipmate.GhTimeout(f"gh did not answer within {limit} s: gh api graphql")

    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH, DNS], PR, ACQ, run=run)
    assert (limits[6:], clock.sleeps, clock.now) == ([*reads, 40], sleeps, 320)
    assert exc.value.code == (
        f"::error::the state of pull request #7 could not be read (gh did not answer within "
        f"{reads[-1]} s: gh api graphql); the cell locks it re-entered are kept; {DNS_REF} released"
    )
    assert (gh.drained(), cl.DELETE_RESERVE) == (True, 100)


def _reenter_then_refuse(state):
    """One call re-entering AUTH (OLD) and creating DNS, refused: DNS reads as #12's, AUTH at
    its source. DNS's cleanup delete reads #12's lock and is dropped."""
    gh = acquire_gh(AUTH, DNS, held=[(AUTH, OLD, PR)])
    gh.on(batch(reenter(AUTH_REF, OLD), create(DNS_REF)), FAIL)
    after = refs((AUTH_REF, OLD), (DNS_REF, HELD))
    gh.on(listing("shipmate/locks/dev/"), after, after)
    gh.on(commit_read(HELD), commit(HELD, message(12, "dev", "stacks/dns")))
    return gh.on(dels((DNS_REF, NEW)), FAIL).on(PR_STATE_READ, state)


KEPT_AUTH = (
    f"{CLOSED_TEXT}; {AUTH_REF} still hold(s) the pull request's earlier lock, left to its release"
)


def test_a_refusal_leaves_a_reentry_on_its_earlier_commit_on_a_confirmed_close():
    """AUTH never moved, so the fence deletes nothing and names it for the pull request's
    release. Mutations: delete a re-entry on its earlier commit too (`in (lock.sha, earlier)`;
    AUTH_REF's delete is an unexpected call); drop the fence from `_abandon` (the refusal names no
    close); re-raise `Refused` when only the fence appended an error."""
    gh = _reenter_then_refuse(CLOSED_11).on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD)))
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH, DNS], PR, ACQ, run=gh)
    assert type(exc.value) is SystemExit
    assert exc.value.code == f"{DNS_REFUSAL}\n{KEPT_AUTH}"
    assert gh.drained()


def test_a_refusal_with_an_unreadable_state_keeps_the_reentered_lock():
    """DNS's create reads back as #12's: a create is conditional on an absent ref, so it cannot
    land and is not named; no lock is left. Mutations: treat an unreadable state as closed in
    `_fence_reentered` (the fresh read is an unexpected call); re-raise `Refused` when only the
    fence appended an error; name every create no delete call confirmed (`[*sure, *unsure]` for
    `gone` in `_rollback`'s `maybe`) -- DNS is named."""
    gh = _reenter_then_refuse(FAIL)
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH, DNS], PR, ACQ, run=gh)
    assert type(exc.value) is SystemExit
    assert exc.value.code == (
        f"{DNS_REFUSAL}\n::error::the state of pull request #7 could not be read (::error::"
        "command failed (1): gh api); the cell locks it re-entered are kept"
    )
    assert not hasattr(exc.value, "refusal")
    assert gh.drained()


def test_a_refusal_keeps_a_reentered_lock_of_an_open_pull_request():
    """Refused by rule: the fence passed. Mutation: drop `_fence_reentered`'s open check (the
    fresh read is an unexpected call)."""
    gh = _reenter_then_refuse(_pr_state("OPEN", "2026-10-24T09:00:00Z"))
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH, DNS], PR, ACQ, run=gh)
    assert type(exc.value) is _shipmate.Refused
    assert exc.value.code == DNS_REFUSAL
    assert gh.drained()


@pytest.mark.parametrize(
    ("at", "deleted", "fenced"),
    [
        pytest.param(NEW, True, f"{CLOSED_TEXT}; {AUTH_REF} released", id="applied"),
        pytest.param(OLD, False, KEPT_AUTH, id="not-applied"),
    ],
)
def test_a_chunk_of_unknown_outcome_is_cleaned_and_fenced_on_this_runs_commit_only(
    at, deleted, fenced
):
    """The call's read-back fails, so AUTH may sit on either commit; only this run's commit is
    deleted. Mutations: extend `sent` only after `_send` returns (no cleanup or fence is sent);
    delete a re-entry on its earlier commit too (not-applied's delete is an unexpected call);
    apply the merge's pending-check filter whatever the state (applied's check read is
    unexpected)."""
    gh = acquire_gh(AUTH, DNS, held=[(AUTH, OLD, PR)])
    gh.on(batch(reenter(AUTH_REF, OLD), create(DNS_REF)), BAD_GATEWAY)
    gh.on(listing("shipmate/locks/dev/"), FAIL, refs((AUTH_REF, at), (DNS_REF, NEW)))
    gh.on(dels((DNS_REF, NEW)), APPLIED).on(PR_STATE_READ, CLOSED_11)
    if deleted:
        gh.on(dels((AUTH_REF, at)), APPLIED)
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH, DNS], PR, ACQ, run=gh)
    assert exc.value.code == (
        f"::error::could not lock 2 cell(s) of pull request #7: {WHY_502}\n{UNREAD}\n{fenced}"
    )
    assert gh.drained()


def test_a_confirmed_close_whose_fresh_read_fails_keeps_the_reentries():
    """Mutation: let the read's failure raise out of `_fence_reentered` (the refusal loses the
    lock refusal)."""
    gh = _reenter_then_refuse(CLOSED_11).on(listing("shipmate/locks/dev/"), FAIL)
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH, DNS], PR, ACQ, run=gh)
    assert exc.value.code == (
        f"{DNS_REFUSAL}\n{CLOSED_TEXT}; the locks it re-entered are kept\n{UNREAD}"
    )
    assert gh.drained()


MERGED_11 = _pr_state("MERGED", "2026-10-24T11:00:00Z")
MERGED_TEXT = CLOSED_TEXT.replace("state CLOSED", "state MERGED")
MERGED_CHECKS = [
    "gh",
    "api",
    f"repos/{REPO}/commits/{MERGED_HEAD}/check-runs?filter=all&app_id=99&per_page=100&page=1",
]
PENDING_KEPT = "kept: their apply check is pending on the merged head"
CHECKS_UNREAD = "the merged head's apply checks could not be read; the locks it re-entered are kept"


def _checks(*runs, total=None):
    """One page of the merged head's check-run listing holding `runs`."""
    # Distinct ids in listed order: a counted listing refuses a repeated id.
    rows = [
        {**r, "id": r["id"] * 1000 + i} if type(r.get("id")) is int else r
        for i, r in enumerate(runs, 1)
    ]
    return json.dumps({"total_count": len(runs) if total is None else total, "check_runs": rows})


def _apply(stack, status, conclusion, run_id=1, app=99):
    name = f"shipmate / apply / dev / {stack}"
    run = {"name": name, "status": status, "conclusion": conclusion, "id": run_id}
    return {**run, "app": {"id": app}}


@pytest.fixture
def merged_env(monkeypatch):
    """The App id set and `SHIPMATE_HEAD_SHA` naming HEAD, a commit other than the merged one."""
    monkeypatch.setenv("SHIPMATE_APP_ID", "99")
    monkeypatch.setenv("SHIPMATE_HEAD_SHA", HEAD)


EDGE_NEW = lock(EDGE_REF, NEW, stack="stacks/edge")
AUTH_NEW = lock(AUTH_REF, NEW)
DNS_NEW = lock(DNS_REF, NEW, stack="stacks/dns")


def test_a_merged_close_keeps_a_pending_reentry_and_deletes_the_rest(merged_env):
    """AUTH and DNS re-entered, EDGE created; AUTH and EDGE pending on the merged head, DNS done.
    `SHIPMATE_HEAD_SHA`'s checks are never served. A row with no id or of another App cannot
    reach this reader: `app_check_runs` refuses it. Mutations, each red: delete every acquired
    lock on any close; keep a pending create too (EDGE's delete is missing); read the checks of
    `SHIPMATE_HEAD_SHA` (an unexpected call); list without `app_id` (an unexpected call)."""
    gh = Gh().on(PR_STATE_READ, MERGED_11)
    gh.on(
        MERGED_CHECKS,
        _checks(
            _apply("stacks/auth", "queued", None),
            _apply("stacks/dns", "completed", "success"),
            _apply("stacks/edge", "queued", None),
        ),
    )
    gh.on(REPO_ID_READ, REPO_ID).on(dels((EDGE_REF, NEW)), APPLIED).on(
        dels((DNS_REF, NEW)), APPLIED
    )
    with pytest.raises(SystemExit) as exc:
        cl.fence_open(REPO, PR, [EDGE_NEW, AUTH_NEW, DNS_NEW], [EDGE_NEW], run=gh, deadline=FAR)
    assert exc.value.code == (
        f"{MERGED_TEXT}; {AUTH_REF} {PENDING_KEPT}; {EDGE_REF}, {DNS_REF} released"
    )
    assert gh.drained()


def test_a_merged_close_whose_reentries_are_all_pending_deletes_nothing(merged_env):
    """Mutation: invert the filter (keep the done re-entries) -- AUTH's delete is an unexpected
    call."""
    gh = Gh().on(PR_STATE_READ, MERGED_11)
    gh.on(MERGED_CHECKS, _checks(_apply("stacks/auth", "in_progress", None)))
    with pytest.raises(SystemExit) as exc:
        cl.fence_open(REPO, PR, [AUTH_NEW], [], run=gh, deadline=FAR)
    assert exc.value.code == f"{MERGED_TEXT}; {AUTH_REF} {PENDING_KEPT}"
    assert gh.drained()


def test_a_merged_close_deletes_the_creates_before_a_check_read_that_spends_the_deadline(
    monkeypatch, merged_env
):
    """The check read ends at the deadline: EDGE's create is already deleted and DNS's done
    re-entry is left unsent. Mutation: read the checks before the creates' deletes (one
    `_deleted` over every doomed lock after `_merge_kept`) -- EDGE is left unsent too."""
    now = [0]
    monkeypatch.setattr(_shipmate, "_clock", lambda: now[0])
    monkeypatch.setattr(cl, "MIN_SEND", 0)
    monkeypatch.setattr(cl, "DELETE_RESERVE", 61)
    gh = Gh().on(PR_STATE_READ, MERGED_11).on(REPO_ID_READ, REPO_ID)
    gh.on(dels((EDGE_REF, NEW)), APPLIED)
    gh.on(MERGED_CHECKS, _checks(_apply("stacks/dns", "completed", "success")))

    def run(argv, stdin=None):
        if list(argv) == MERGED_CHECKS:
            now[0] = 70
        return gh(argv, stdin)

    with pytest.raises(SystemExit) as exc:
        cl.fence_open(REPO, PR, [EDGE_NEW, DNS_NEW], [EDGE_NEW], run=run, deadline=70)
    assert exc.value.code == (
        f"{MERGED_TEXT}; {EDGE_REF} released\n::error::could not release 1 cell lock(s): not "
        f"sent: the write deadline passed\n::error::{DNS_REF} of `dev` / `stacks/dns` at {NEW} "
        f"was not released\n::error::{REMEDY}"
    )
    assert gh.drained()


def test_a_closed_close_deletes_its_creates_and_reentries_in_one_call():
    """Mutation: split the delete on every close (creates, then re-entries) -- the one call over
    EDGE and AUTH is never sent."""
    gh = Gh().on(PR_STATE_READ, CLOSED_11).on(REPO_ID_READ, REPO_ID)
    gh.on(dels((EDGE_REF, NEW), (AUTH_REF, NEW)), APPLIED)
    with pytest.raises(SystemExit) as exc:
        cl.fence_open(REPO, PR, [EDGE_NEW, AUTH_NEW], [EDGE_NEW], run=gh, deadline=FAR)
    assert exc.value.code == f"{CLOSED_TEXT}; {EDGE_REF}, {AUTH_REF} released"
    assert gh.drained()


def test_a_fence_after_a_rollback_that_named_the_remedy_does_not_repeat_it(one_send):
    """The rollback's log already ends with the remedy; the fence's refused delete adds none.
    Mutation: always pass `left` to the fence's delete -- the remedy appears twice."""
    gh = Gh().on(PR_STATE_READ, CLOSED_11).on(listing("shipmate/locks/dev/"), refs((AUTH_REF, NEW)))
    gh.on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, NEW)), FAIL)
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, NEW)))
    reason, unfreed = f"::error::why\n::error::{REMEDY}", []
    got = cl._fence_reentered(REPO, PR, [(AUTH_NEW, OLD)], reason, gh, (1, [1]), False, unfreed)
    log = (
        f"{reason}\n{CLOSED_TEXT}\n::error::could not release 1 cell lock(s): {WHY_FAIL}\n"
        f"::error::{AUTH_REF} of `dev` / `stacks/auth` at {NEW} was not released"
    )
    assert (got, unfreed, gh.drained()) == (log, [(AUTH_NEW, False)], True)


def test_a_merged_close_with_creates_only_reads_no_check(monkeypatch):
    """No App id is needed. Mutation: read the checks whatever the re-entries (an unexpected
    call)."""
    monkeypatch.delenv("SHIPMATE_APP_ID", raising=False)
    gh = Gh().on(PR_STATE_READ, MERGED_11).on(REPO_ID_READ, REPO_ID)
    gh.on(dels((EDGE_REF, NEW)), APPLIED)
    with pytest.raises(SystemExit) as exc:
        cl.fence_open(REPO, PR, [EDGE_NEW], [EDGE_NEW], run=gh, deadline=FAR)
    assert exc.value.code == f"{MERGED_TEXT}; {EDGE_REF} released"
    assert gh.drained()


def test_a_merged_close_with_nothing_pending_deletes_every_lock(merged_env):
    """Mutation: keep every re-entry on a merge -- no delete is sent."""
    gh = Gh().on(PR_STATE_READ, MERGED_11)
    gh.on(
        MERGED_CHECKS,
        _checks(
            _apply("stacks/auth", "completed", "success"),
            _apply("stacks/dns", "completed", "neutral"),
        ),
    )
    gh.on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, NEW), (DNS_REF, NEW)), APPLIED)
    with pytest.raises(SystemExit) as exc:
        cl.fence_open(REPO, PR, [AUTH_NEW, DNS_NEW], [], run=gh, deadline=FAR)
    assert exc.value.code == f"{MERGED_TEXT}; {AUTH_REF}, {DNS_REF} released"
    assert gh.drained()


_UNREADABLE_CHECKS = [
    pytest.param("99", FAIL, id="read-fails"),
    pytest.param("99", _checks(_apply("stacks/auth", "queued", None), total=2), id="short"),
    pytest.param(
        "99",
        _checks({"name": "shipmate / apply / dev / stacks/auth", "id": 1, "app": {"id": 99}}),
        id="row",
    ),
    pytest.param("", None, id="no-app-id"),
    pytest.param(
        "99",
        _checks(
            {"name": "shipmate / apply / dev / stacks/auth", "status": "queued", "app": {"id": 99}},
            _apply("stacks/auth", "completed", "success"),
        ),
        id="queued-row-without-id",
    ),
    pytest.param(
        "99",
        _checks(
            _apply("stacks/auth", "completed", "success"),
            _apply("stacks/auth", "queued", None, run_id=5, app=15368),
        ),
        id="other-app-row",
    ),
]


@pytest.mark.parametrize(("app_id", "listing"), _UNREADABLE_CHECKS)
def test_a_merged_close_with_unreadable_checks_keeps_every_reentry(monkeypatch, app_id, listing):
    """AUTH re-entered and EDGE created: EDGE is still deleted. Mutations: read an unreadable
    listing as no pending check -- AUTH's delete is an unexpected call; drop the App id check in
    `app_check_runs` -- other-app-row reads AUTH done and deletes it, an unexpected call."""
    monkeypatch.setenv("SHIPMATE_APP_ID", app_id)
    gh = Gh().on(PR_STATE_READ, MERGED_11).on(MERGED_CHECKS, *[listing] if listing else [])
    gh.on(REPO_ID_READ, REPO_ID).on(dels((EDGE_REF, NEW)), APPLIED)
    with pytest.raises(SystemExit) as exc:
        cl.fence_open(REPO, PR, [EDGE_NEW, AUTH_NEW], [EDGE_NEW], run=gh, deadline=FAR)
    assert exc.value.code == f"{MERGED_TEXT}; {CHECKS_UNREAD}; {EDGE_REF} released"
    assert gh.drained()


def test_a_merged_close_whose_done_reentry_delete_fails_names_it_left(one_send, merged_env):
    """Mutation: drop the out-list from `fence_open`'s merged delete -- no `refusal` attribute."""
    gh = acquire_gh(AUTH, held=[(AUTH, OLD, PR)]).on(batch(reenter(AUTH_REF, OLD)), APPLIED)
    gh.on(PR_STATE_READ, MERGED_11)
    gh.on(MERGED_CHECKS, _checks(_apply("stacks/auth", "completed", "success")))
    gh.on(dels((AUTH_REF, NEW)), FAIL).on(listing("shipmate/locks/dev/"), refs((AUTH_REF, NEW)))
    with pytest.raises(SystemExit) as exc:
        cl.acquire(REPO, [AUTH], PR, ACQ, run=gh)
    assert exc.value.refusal == (
        f"{MERGED_TEXT.removeprefix('::error::')}; 1 cell lock(s) left: {AUTH_REF} of `dev` / "
        f"`stacks/auth`; {REMEDY}"
    )
    assert gh.drained()


def _fence_merged(gh):
    """`_fence_reentered` over AUTH and DNS re-entered from OLD, both read back on NEW."""
    gh.on(PR_STATE_READ, MERGED_11)
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, NEW), (DNS_REF, NEW)))
    reentered = [(AUTH_NEW, OLD), (DNS_NEW, OLD)]
    return cl._fence_reentered(REPO, PR, reentered, "::error::why", gh, (FAR, [1]), None, [])


def test_a_merged_fence_deletes_only_the_reentries_whose_check_is_done(merged_env):
    """Mutation: skip the merge filter in `_fence_reentered` -- AUTH is deleted too."""
    gh = Gh().on(
        MERGED_CHECKS,
        _checks(
            _apply("stacks/auth", "queued", None),
            _apply("stacks/dns", "completed", "success"),
        ),
    )
    gh.on(REPO_ID_READ, REPO_ID).on(dels((DNS_REF, NEW)), APPLIED)
    assert _fence_merged(gh) == (
        f"::error::why\n{MERGED_TEXT}; {AUTH_REF} {PENDING_KEPT}; {DNS_REF} released"
    )
    assert gh.drained()


def test_a_merged_fence_with_nothing_pending_deletes_every_reentry(merged_env):
    """Mutation: keep every re-entry on a merge -- no delete is sent."""
    gh = Gh().on(MERGED_CHECKS, _checks())
    gh.on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, NEW), (DNS_REF, NEW)), APPLIED)
    assert _fence_merged(gh) == f"::error::why\n{MERGED_TEXT}; {AUTH_REF}, {DNS_REF} released"
    assert gh.drained()


@pytest.mark.parametrize(("app_id", "listing"), _UNREADABLE_CHECKS)
def test_a_merged_fence_with_unreadable_checks_keeps_every_reentry(monkeypatch, app_id, listing):
    """Mutations: read an unreadable listing as no pending check -- the delete is an unexpected
    call; drop the App id check in `app_check_runs` -- other-app-row deletes AUTH."""
    monkeypatch.setenv("SHIPMATE_APP_ID", app_id)
    gh = Gh().on(MERGED_CHECKS, *[listing] if listing else [])
    assert _fence_merged(gh) == f"::error::why\n{MERGED_TEXT}; {CHECKS_UNREAD}"
    assert gh.drained()


def test_app_check_runs_refuses_an_empty_app_id_before_any_call(monkeypatch):
    """An empty `app_id` query lists every App's check runs, and the double serves it.
    Mutation: drop the id check in `app_check_runs` -- the listing is read, red."""
    monkeypatch.setenv("SHIPMATE_APP_ID", "")
    every_app = MERGED_CHECKS[2].replace("app_id=99", "app_id=")
    gh = Gh().on(["gh", "api", every_app], _checks(_apply("stacks/auth", "queued", None)))
    with pytest.raises(SystemExit) as exc:
        _shipmate.app_check_runs(REPO, MERGED_HEAD, run=gh)
    refusal = (
        "::error::SHIPMATE_APP_ID must be the shipmate App's decimal id (got: ''); "
        "see docs/github-app.md"
    )
    assert (exc.value.code, gh.log) == (refusal, [])


_AUTH_CHECK = "shipmate / apply / dev / stacks/auth"


def _one_row_listing(row, name=None):
    """`app_check_runs` over MERGED_HEAD (only checks named `name`, when given) answered by
    one counted page holding `row` as is; returns its refusal."""
    path = MERGED_CHECKS[2]
    if name is not None:
        query = urllib.parse.quote(name, safe="")
        path = path.replace("&per_page", f"&check_name={query}&per_page")
    gh = Gh().on(["gh", "api", path], json.dumps({"total_count": 1, "check_runs": [row]}))
    with pytest.raises(SystemExit) as exc:
        _shipmate.app_check_runs(REPO, MERGED_HEAD, run=gh, name=name)
    return exc.value.code


@pytest.mark.parametrize("row_id", [0, -1])
def test_app_check_runs_refuses_a_row_id_that_is_not_positive(monkeypatch, row_id):
    """GitHub ids are positive, and `latest_by_name` reads 0 as a missing id. Mutation: drop
    `row["id"] > 0` -- both rows are returned, red."""
    monkeypatch.setenv("SHIPMATE_APP_ID", "99")
    assert _one_row_listing({**_apply("stacks/auth", "queued", None), "id": row_id}) == (
        _unattributed(MERGED_HEAD)
    )


@pytest.mark.parametrize(
    "listed",
    ["shipmate / apply / dev / stacks/dns", f"{_AUTH_CHECK} "],
    ids=["other", "trailing-space"],
)
def test_app_check_runs_refuses_a_row_of_another_name_in_a_named_listing(monkeypatch, listed):
    """Mutation: drop the `row_name == name` check -- both rows are returned, red."""
    monkeypatch.setenv("SHIPMATE_APP_ID", "99")
    row = {**_apply("stacks/auth", "queued", None), "name": listed}
    assert _one_row_listing(row, name=_AUTH_CHECK) == _unattributed(MERGED_HEAD)


@pytest.mark.parametrize("conclusion", ["missing", 1])
def test_app_check_runs_refuses_a_row_without_a_str_or_null_conclusion(monkeypatch, conclusion):
    """A row with no `conclusion` key is not GitHub's shape. Mutations: read it with
    `row.get("conclusion")` (drop the key check) -- missing is returned, red; drop the type
    check -- the int is returned, red."""
    monkeypatch.setenv("SHIPMATE_APP_ID", "99")
    row = _apply("stacks/auth", "completed", "success")
    row = {k: v for k, v in row.items() if k != "conclusion"}
    if conclusion != "missing":
        row["conclusion"] = conclusion
    assert _one_row_listing(row) == _unattributed(MERGED_HEAD)


# --- foreign, evict and release over an unknown holder -------------------------------------------


def test_foreign_excludes_our_own_locks_and_includes_an_unknown_holder():
    """Mutations: report our own lock; skip a lock whose `pr` is None."""
    other = {"stack": "stacks/other", "environment": "dev"}
    free = {"stack": "stacks/free", "environment": "dev"}
    locks = {
        AUTH_REF: lock(AUTH_REF, OLD),
        DNS_REF: unknown(DNS_REF, OLD),
        cl.ref_name("dev", "stacks/other"): lock(
            cl.ref_name("dev", "stacks/other"), OLD, pr=12, stack="stacks/other"
        ),
    }
    assert cl.foreign(locks, [AUTH, DNS, other, free], PR) == [
        {"stack": "stacks/dns", "environment": "dev", "holder": None},
        {"stack": "stacks/other", "environment": "dev", "holder": 12},
    ]


def test_evict_removes_another_holder_and_an_unknown_one_in_stacks_only():
    """Mutations: evict the commenter's own lock; skip an unknown holder; ignore `stacks`."""
    own_ref = cl.ref_name("dev", "stacks/own")
    out_ref = cl.ref_name("dev", "stacks/out")
    gh = Gh().on(
        listing("shipmate/locks/dev/"),
        refs((AUTH_REF, OLD), (DNS_REF, OTHER), (own_ref, NEW), (out_ref, TREE)),
    )
    gh.on(commit_read(OLD), commit(OLD, message(12, "dev", "stacks/auth")))
    gh.on(commit_read(OTHER), commit(OTHER, "garbage"))
    gh.on(commit_read(NEW), commit(NEW, message(PR, "dev", "stacks/own")))
    gh.on(commit_read(TREE), commit(TREE, message(12, "dev", "stacks/out")))
    quiet(gh.on(pull_read(12), pull("main")), 12).on(REPO_ID_READ, REPO_ID)
    gh.on(dels((AUTH_REF, OLD), (DNS_REF, OTHER)), APPLIED)
    stacks = {"stacks/auth", "stacks/dns", "stacks/own"}
    assert cl.evict(REPO, "dev", PR, stacks, "feat-a", "main", run=gh) == (
        [lock(AUTH_REF, OLD, pr=12), unknown(DNS_REF, OTHER)],
        [],
    )
    assert gh.drained()


def _two_foreign_locks_first_refused():
    """Two locks of #12; the first delete fails and the ref still holds the sha read."""
    gh = Gh().on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD), (DNS_REF, OTHER)))
    gh.on(commit_read(OLD), commit(OLD, message(12, "dev", "stacks/auth")))
    gh.on(commit_read(OTHER), commit(OTHER, message(12, "dev", "stacks/dns")))
    quiet(gh.on(pull_read(12), pull("main")), 12)
    gh.on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), FAIL)
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD), (DNS_REF, OTHER)))
    gh.on(dels((DNS_REF, OTHER)), APPLIED)
    return gh


_AUTH_REFUSAL = (
    f"::error::could not release 1 cell lock(s): {WHY_FAIL}\n"
    f"::error::{AUTH_REF} of `dev` / `stacks/auth` at {OLD} was not released"
)


def test_evict_continues_past_a_refused_delete(one_send, chunk_of_one):
    """A lock deleted after a refusal is still reported, so its holder is still told.

    Mutation: re-raise the refusal in `evict` (the second lock is never deleted)."""
    gh = _two_foreign_locks_first_refused()
    assert cl.evict(REPO, "dev", PR, {"stacks/auth", "stacks/dns"}, "feat-a", "main", run=gh) == (
        [lock(DNS_REF, OTHER, pr=12, stack="stacks/dns")],
        [(lock(AUTH_REF, OLD, pr=12), WHY_FAIL, cl.Outcome.REFUSED_READ_ON_THIS_RUN)],
    )
    assert gh.drained()


def test_evict_cli_reports_locks_a_failed_call_deleted_as_evicted(monkeypatch, tmp_path, sleeps):
    """Both deletes land behind a 502; the read-back finds them absent. Mutation: report no
    absent ref gone (`gone = []` in `_at_source`) -- `evicted` is empty."""
    gh = Gh().on(
        CHECK_RUNS_READ,
        _checks(
            _check("shipmate / apply / dev / stacks/auth", "queued", None),
            _check("shipmate / apply / dev / stacks/dns", "queued", None, run_id=2),
        ),
    )
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD), (DNS_REF, OTHER)), "[]")
    gh.on(commit_read(OLD), commit(OLD, message(12, "dev", "stacks/auth")))
    gh.on(commit_read(OTHER), commit(OTHER, message(12, "dev", "stacks/dns")))
    quiet(gh.on(pull_read(12), pull("main")), 12)
    gh.on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD), (DNS_REF, OTHER)), BAD_GATEWAY)
    outputs = _main(monkeypatch, tmp_path, "evict", gh, EVICT_ENV)
    assert outputs == {
        "evicted": json.dumps(
            [
                {"stack": "stacks/auth", "environment": "dev", "holder": 12},
                {"stack": "stacks/dns", "environment": "dev", "holder": 12},
            ]
        ),
        "refused": "[]",
    }
    assert gh.drained()


def test_evict_cli_writes_both_sets_then_refuses(monkeypatch, tmp_path, one_send, chunk_of_one):
    """Mutations: write `evicted` only after the refusal check (no output survives); drop the
    final refusal (the step reads green)."""
    gh = Gh().on(
        CHECK_RUNS_READ,
        _checks(
            _check("shipmate / apply / dev / stacks/auth", "queued", None),
            _check("shipmate / apply / dev / stacks/dns", "queued", None, run_id=2),
        ),
    )
    for argv, answers in _two_foreign_locks_first_refused().calls.items():
        gh.on(list(argv), *answers)
    out = tmp_path / "out"
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, tmp_path, "evict", gh, EVICT_ENV)
    assert exc.value.code == _AUTH_REFUSAL
    assert github_outputs(out) == {
        "evicted": json.dumps([{"stack": "stacks/dns", "environment": "dev", "holder": 12}]),
        "refused": json.dumps([{"stack": "stacks/auth", "environment": "dev", "holder": 12}]),
    }
    assert gh.drained()


def test_evict_stacks_reads_only_its_envs_names_in_the_check_grammar():
    """A stack-first name, another env's name and a plan check name evict nothing. Mutations:
    `parse_check_name` reads the stack-first order as a fallback (`stacks/c` appears); drop
    the env filter (`stacks/b` appears); index a None parse instead of skipping it (raises)."""
    names = {
        "shipmate / apply / dev / stacks/a",
        "shipmate / apply / dev / stacks/a / dev / x",
        "shipmate / apply / dev-eu / stacks/b",
        "shipmate / apply / stacks/c / dev",
        "shipmate / plan / dev / stacks/d",
    }
    assert cl.evict_stacks(names, "dev") == {"stacks/a", "stacks/a / dev / x"}


def _all_locks(*entries):
    """A double listing every environment's locks: `entries` of (ref, sha, message, date)."""
    gh = Gh().on(listing("shipmate/locks/"), refs(*[(r, s) for r, s, _, _ in entries]))
    for _, sha, msg, date in entries:
        gh.on(commit_read(sha), commit(sha, msg, date))
    return gh


def test_release_merged_keeps_only_our_pending_locks():
    """Mutations: keep a lock whose name is absent from `pending` (the dropped cell); release
    another pull request's lock; release a pending one."""
    pending_ref = cl.ref_name("prod", "stacks/app")
    dropped_ref = cl.ref_name("dev", "stacks/dropped")
    gh = _all_locks(
        (AUTH_REF, OLD, message(PR, "dev", "stacks/auth"), EARLY),
        (pending_ref, NEW, message(PR, "prod", "stacks/app"), EARLY),
        (dropped_ref, OTHER, message(PR, "dev", "stacks/dropped"), EARLY),
        (DNS_REF, TREE, message(12, "dev", "stacks/dns"), EARLY),
        (cl.ref_name("dev", "stacks/x"), ZERO[:-1] + "1", "garbage", EARLY),
    )
    gh.on(REPO_ID_READ, REPO_ID)
    gh.on(dels((AUTH_REF, OLD), (dropped_ref, OTHER)), APPLIED)
    gone, refused = cl.release(REPO, PR, pending={"shipmate / apply / prod / stacks/app"}, run=gh)
    assert ([g.ref for g in gone], refused) == ([AUTH_REF, dropped_ref], [])
    assert gh.drained()


LATER_REF = cl.ref_name("dev", "stacks/later")


def _unmerged(state, *deleted):
    """Three of our locks, committed before, at and after the 11:00 close, an unknown holder,
    then `state` answering the state read and one call deleting each `(ref, sha)` of
    `deleted`."""
    gh = _all_locks(
        (AUTH_REF, OLD, message(PR, "dev", "stacks/auth"), EARLY),
        (DNS_REF, NEW, message(PR, "dev", "stacks/dns"), "2026-10-24T11:00:00Z"),
        (LATER_REF, OTHER, message(PR, "dev", "stacks/later"), LATE),
        (cl.ref_name("dev", "stacks/x"), TREE, "garbage", EARLY),
    )
    gh.on(PR_STATE_READ, state).on(REPO_ID_READ, REPO_ID)
    return gh.on(dels(*deleted), APPLIED)


def test_release_unmerged_of_a_reopened_pull_request_deletes_only_locks_by_the_close():
    """Mutations: drop the date comparison (the later lock is deleted); compare `<` (the
    same-second lock is kept); release an unknown holder."""
    gh = _unmerged(_pr_state("OPEN", "2026-10-24T11:00:00Z"), (AUTH_REF, OLD), (DNS_REF, NEW))
    gone, refused = cl.release(REPO, PR, closed_at="2026-10-24T11:00:00Z", run=gh)
    assert ([g.ref for g in gone], refused) == ([AUTH_REF, DNS_REF], [])
    assert gh.drained()


def test_release_unmerged_of_a_closed_pull_request_deletes_every_lock():
    """A lock the server dated after the close still goes: git's clock and the API's can
    disagree. Mutation: apply the date fence whatever the state (the later lock is kept)."""
    closed = _pr_state("CLOSED", "2026-10-24T11:00:00Z")
    gh = _unmerged(closed, (AUTH_REF, OLD), (DNS_REF, NEW), (LATER_REF, OTHER))
    gone, refused = cl.release(REPO, PR, closed_at="2026-10-24T11:00:00Z", run=gh)
    assert ([g.ref for g in gone], refused) == ([AUTH_REF, DNS_REF, LATER_REF], [])
    assert gh.drained()


def test_release_unmerged_of_a_since_merged_pull_request_keeps_its_pending_locks(monkeypatch):
    """Closed at HEAD, reopened, pushed MERGED_HEAD and merged: the early lock's apply check
    is pending on MERGED_HEAD, so the merge rule keeps it. Mutations: treat MERGED as CLOSED
    (the pending lock is deleted); treat MERGED as OPEN (the pending lock is deleted and the
    later one kept); read the checks of `SHIPMATE_HEAD_SHA` (HEAD's checks are never served)."""
    monkeypatch.setenv("SHIPMATE_HEAD_SHA", HEAD)
    monkeypatch.setenv("SHIPMATE_APP_ID", "99")
    gh = _all_locks(
        (AUTH_REF, OLD, message(PR, "dev", "stacks/auth"), EARLY),
        (DNS_REF, NEW, message(PR, "dev", "stacks/dns"), EARLY),
        (LATER_REF, OTHER, message(PR, "dev", "stacks/later"), LATE),
    )
    gh.on(PR_STATE_READ, _pr_state("MERGED", "2026-10-24T11:00:00Z")).on(REPO_ID_READ, REPO_ID)
    gh.on(
        MERGED_CHECKS,
        _checks(
            _check("shipmate / apply / dev / stacks/auth", "queued", None),
            _check("shipmate / apply / dev / stacks/dns", "completed", "success", run_id=2),
        ),
    )
    gh.on(dels((DNS_REF, NEW), (LATER_REF, OTHER)), APPLIED)
    gone, refused = cl.release(REPO, PR, closed_at="2026-10-24T11:00:00Z", run=gh)
    assert ([g.ref for g in gone], refused) == ([DNS_REF, LATER_REF], [])
    assert gh.drained()


def _merged_since(monkeypatch, head=MERGED_HEAD):
    """A double for `release` by close time: AUTH's lock, then the pull request merged at
    `head`; `SHIPMATE_HEAD_SHA` names HEAD."""
    monkeypatch.setenv("SHIPMATE_HEAD_SHA", HEAD)
    monkeypatch.setenv("SHIPMATE_APP_ID", "99")
    gh = _all_locks((AUTH_REF, OLD, message(PR, "dev", "stacks/auth"), EARLY))
    gh.on(PR_STATE_READ, _pr_state("MERGED", "2026-10-24T11:00:00Z", head=head))
    return gh.on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), APPLIED)


_MERGED_SINCE_READS = [listing("shipmate/locks/"), commit_read(OLD), PR_STATE_READ]


def test_release_unmerged_of_a_since_merged_pull_request_keeps_every_lock_over_a_short_listing(
    monkeypatch,
):
    """The counted listing advertises two rows and returns AUTH's done one; the double also
    serves that row uncounted. Mutation: list the merged head through the uncounted
    `check_runs` in `release` -- AUTH's lock is deleted, red."""
    gh = _merged_since(monkeypatch).on(MERGED_CHECKS, _checks(AUTH_DONE, total=2))
    gh.on([a.replace(HEAD, MERGED_HEAD) for a in UNCOUNTED_READ], jsonl(AUTH_DONE))
    with pytest.raises(SystemExit) as exc:
        cl.release(REPO, PR, closed_at="2026-10-24T11:00:00Z", run=gh)
    assert (exc.value.code, gh.log) == (_short(MERGED_HEAD), [*_MERGED_SINCE_READS, MERGED_CHECKS])


@pytest.mark.parametrize("head", [None, ""], ids=["null", "empty"])
def test_release_unmerged_refuses_a_merged_pull_request_whose_head_is_no_sha(monkeypatch, head):
    """HEAD's listing and AUTH's delete are served. Mutations: return `SHIPMATE_HEAD_SHA` from
    `_pr_state` for a merged head that is no SHA -- HEAD is listed and AUTH's lock deleted, red;
    drop the merged-head check in `_pr_state` -- `check_runs` refuses with its head-SHA text,
    red."""
    gh = _merged_since(monkeypatch, head=head).on(CHECK_RUNS_READ, _checks(AUTH_DONE))
    with pytest.raises(SystemExit) as exc:
        cl.release(REPO, PR, closed_at="2026-10-24T11:00:00Z", run=gh)
    assert (exc.value.code, gh.log) == (
        f"::error::the state of pull request #{PR} could not be read (merged head {head!r})",
        _MERGED_SINCE_READS,
    )


def test_release_unmerged_with_an_unreadable_state_refuses_before_any_delete():
    """Mutation: read an unreadable state as closed (every lock is deleted)."""
    gh = _all_locks((AUTH_REF, OLD, message(PR, "dev", "stacks/auth"), EARLY))
    gh.on(PR_STATE_READ, FAIL)
    with pytest.raises(SystemExit) as exc:
        cl.release(REPO, PR, closed_at="2026-10-24T11:00:00Z", run=gh)
    assert exc.value.code == (
        "::error::the state of pull request #7 could not be read (::error::command failed "
        "(1): gh api)"
    )
    assert gh.drained()


def test_release_continues_past_a_refused_chunk(one_send, chunk_of_one):
    """Mutation: stop `_delete` after a refused chunk (the second lock is never deleted)."""
    gh = _all_locks(
        (AUTH_REF, OLD, message(PR, "dev", "stacks/auth"), EARLY),
        (DNS_REF, OTHER, message(PR, "dev", "stacks/dns"), EARLY),
    )
    gh.on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), FAIL)
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD), (DNS_REF, OTHER)))
    gh.on(dels((DNS_REF, OTHER)), APPLIED)
    assert cl.release(REPO, PR, pending=set(), run=gh) == (
        [lock(DNS_REF, OTHER, stack="stacks/dns")],
        [(lock(AUTH_REF, OLD), WHY_FAIL, cl.Outcome.REFUSED_READ_ON_THIS_RUN)],
    )
    assert gh.drained()


def test_release_drops_a_moved_lock_and_resends_the_rest_with_their_shas(ticks):
    """One call over both fails; AUTH moved to HELD (not ours), DNS still at OTHER: the resend
    carries DNS alone at its original `beforeOid`. Mutation: keep the moved ref in the resend
    (`_at_source` keeps every update) -- that call is unexpected."""
    gh = _all_locks(
        (AUTH_REF, OLD, message(PR, "dev", "stacks/auth"), EARLY),
        (DNS_REF, OTHER, message(PR, "dev", "stacks/dns"), EARLY),
    )
    gh.on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD), (DNS_REF, OTHER)), WENT_WRONG)
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, HELD), (DNS_REF, OTHER)))
    gh.on(dels((DNS_REF, OTHER)), APPLIED)
    got = cl.release(REPO, PR, pending=set(), run=gh)
    assert (got, ticks, gh.drained()) == (
        ([lock(DNS_REF, OTHER, stack="stacks/dns")], []),
        [2],
        True,
    )


def test_release_takes_exactly_one_mode():
    """Mutation: accept both modes at once."""
    with pytest.raises(ValueError):
        cl.release(REPO, PR, pending=set(), closed_at=EARLY, run=Gh())
    with pytest.raises(ValueError):
        cl.release(REPO, PR, merged_head=HEAD, closed_at=EARLY, run=Gh())
    with pytest.raises(ValueError):
        cl.release(REPO, PR, pending=set(), merged_head=HEAD, run=Gh())
    with pytest.raises(ValueError):
        cl.release(REPO, PR, run=Gh())


# --- batched deletes ----------------------------------------------------------------------------

#: gh's stderr for a refused `updateRefs`, captured raw (a create over an existing ref).
WENT_WRONG = SystemExit(
    "::error::command failed (1): gh api graphql -H Content-Type: application/json --input -\n"
    "gh: Something went wrong while executing your query on 2026-12-02T20:28:01Z. Please "
    "include `400C:1A103B:CD01C0:13494E0:6B107F51` when reporting this issue."
)
THROTTLED = SystemExit(
    "::error::command failed (1): gh api x\ngh: You have exceeded a secondary rate limit. "
    "(HTTP 403)"
)
FAR = float("inf")


def _locks(n):
    return [
        lock(cl.ref_name("dev", f"stacks/s{i:03}"), NEW, stack=f"stacks/s{i:03}") for i in range(n)
    ]


def test_120_locks_delete_in_calls_of_50_50_and_20():
    """Mutation: `CHUNK = 1000` (one call over all 120) -- an unexpected call."""
    locks = _locks(120)
    pairs = [(lk.ref, lk.sha) for lk in locks]
    gh = Gh().on(REPO_ID_READ, REPO_ID)
    calls = [dels(*pairs[:50]), dels(*pairs[50:100]), dels(*pairs[100:])]
    for call in calls:
        gh.on(call, APPLIED)
    assert cl._delete(REPO, locks, gh, FAR) == (locks, [])
    assert (gh.log, gh.drained()) == ([REPO_ID_READ, *calls], True)


def test_one_call_sends_its_body_on_stdin_as_json():
    """The argv and the decoded body, whole. Mutation: drop `-H Content-Type: application/json`
    from the argv -- an unexpected call."""
    gh = Gh().on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), APPLIED)
    assert cl._delete(REPO, [lock(AUTH_REF, OLD)], gh, FAR) == ([lock(AUTH_REF, OLD)], [])
    sent = {
        "query": "mutation($repo: ID!, $updates: [RefUpdate!]!) { updateRefs(input: "
        "{repositoryId: $repo, refUpdates: $updates}) { clientMutationId } }",
        "variables": {
            "repo": REPO_ID,
            "updates": [{"name": AUTH_REF, "beforeOid": OLD, "afterOid": ZERO, "force": False}],
        },
    }
    assert gh.log[1][:-1] == [
        "gh",
        "api",
        "graphql",
        "-H",
        "Content-Type: application/json",
        "--input",
        "-",
    ]
    assert (gh.stdins[0], json.loads(gh.stdins[1])) == (None, sent)


def test_a_failed_call_whose_refs_read_back_absent_reports_them_gone(sleeps):
    """A 502 that landed the deletes, or another releaser's: the locks are gone either way, so
    they are reported. Mutations: resend when absent (`_at_source` keeps absent refs) -- an
    unexpected call; report no absent ref gone (`gone = []`)."""
    third = lock(EDGE_REF, NEW, stack="stacks/edge")
    gh = Gh().on(REPO_ID_READ, REPO_ID)
    gh.on(dels((AUTH_REF, OLD), (DNS_REF, OTHER), (EDGE_REF, NEW)), BAD_GATEWAY)
    gh.on(listing("shipmate/locks/dev/"), "[]")
    assert cl._delete(REPO, [*TWO_LOCKS, third], gh, FAR) == ([*TWO_LOCKS, third], [])
    assert (sleeps, gh.drained()) == ([], True)


def test_a_zero_exit_without_the_success_body_is_read_back(sleeps):
    """Mutation: treat any zero exit as applied -- the read-back is never sent."""
    gh = Gh().on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), '{"data": {}}')
    gh.on(listing("shipmate/locks/dev/"), "[]")
    assert cl._delete(REPO, [lock(AUTH_REF, OLD)], gh, FAR) == ([lock(AUTH_REF, OLD)], [])
    assert gh.drained()


def test_the_first_chunk_refused_at_the_deadline_leaves_the_next_to_run(
    ticks, chunk_of_one, monkeypatch
):
    """Chunk 1 still at its source when the next wait would pass the deadline: refused; chunk
    2 still sent. Mutation: stop `_delete` after a refused chunk -- DNS is never deleted."""
    monkeypatch.setattr(cl, "READBACK", 0)
    monkeypatch.setattr(cl, "MIN_SEND", 0)
    gh = Gh().on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), BAD_GATEWAY)
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD), (DNS_REF, OTHER)))
    gh.on(dels((DNS_REF, OTHER)), APPLIED)
    why = (
        "updateRefs failed after 1 send(s): command failed (1): gh api x | gh: Bad Gateway "
        "(HTTP 502)"
    )
    assert cl._delete(REPO, TWO_LOCKS, gh, 1) == (
        [TWO_LOCKS[1]],
        [(TWO_LOCKS[0], why, cl.Outcome.REFUSED_READ_ON_THIS_RUN)],
    )
    assert (ticks, gh.drained()) == ([], True)


def test_no_send_starts_at_or_after_the_deadline(ticks, chunk_of_one, monkeypatch):
    """Chunk 1's first wait ends at the deadline: its resend and chunk 2's first send are not
    started. Mutation: drop the per-send deadline check -- chunk 1's resend is an unexpected
    call."""
    monkeypatch.setattr(cl, "READBACK", 0)
    monkeypatch.setattr(cl, "MIN_SEND", 0)
    gh = Gh().on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), BAD_GATEWAY)
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD), (DNS_REF, OTHER)))
    why = (
        "updateRefs failed after 1 send(s): command failed (1): gh api x | gh: Bad Gateway "
        "(HTTP 502)"
    )
    assert cl._delete(REPO, TWO_LOCKS, gh, 2) == (
        [],
        [
            (TWO_LOCKS[0], why, cl.Outcome.REFUSED_READ_ON_THIS_RUN),
            (TWO_LOCKS[1], "not sent: the write deadline passed", cl.Outcome.NOT_SENT),
        ],
    )
    assert (ticks, gh.drained()) == ([2], True)


def test_no_send_starts_with_less_than_min_send_left(ticks):
    """The read-back reserve starts 9 s away, less than `MIN_SEND`: a send started then could
    be killed in flight with its outcome unsure, so none is. Mutation: drop `MIN_SEND` from the
    check before each send -- the delete is sent, an unexpected call."""
    gh = Gh().on(REPO_ID_READ, REPO_ID)
    assert cl._delete(REPO, [lock(AUTH_REF, OLD)], gh, cl.READBACK + 9) == (
        [],
        [(lock(AUTH_REF, OLD), "not sent: the write deadline passed", cl.Outcome.NOT_SENT)],
    )
    assert (ticks, gh.log) == ([], [REPO_ID_READ])


def test_no_resend_delay_is_taken_that_leaves_less_than_min_send(ticks):
    """A 502 at 0 with the reserve 11 s away: the 2 s delay would leave 9 s, so the chunk is
    refused before it. Mutation: drop `MIN_SEND` from the resend check -- the delay is slept
    (ticks [2]) and the send refused after it."""
    gh = Gh().on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), BAD_GATEWAY)
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD)))
    why = (
        "updateRefs failed after 1 send(s): command failed (1): gh api x | gh: Bad Gateway "
        "(HTTP 502)"
    )
    assert cl._delete(REPO, [lock(AUTH_REF, OLD)], gh, cl.READBACK + 11) == (
        [],
        [(lock(AUTH_REF, OLD), why, cl.Outcome.REFUSED_READ_ON_THIS_RUN)],
    )
    assert (ticks, gh.drained()) == ([], True)


def test_refs_at_their_source_are_resent_on_the_send_delays_until_success(ticks):
    """Five refusals, then success. Mutation: a cap of three sends (`if sends == 3` raises
    `_Unsent`) -- AUTH is refused."""
    gh = Gh().on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), *[WENT_WRONG] * 5, APPLIED)
    gh.on(listing("shipmate/locks/dev/"), *[refs((AUTH_REF, OLD))] * 5)
    assert cl._delete(REPO, [lock(AUTH_REF, OLD)], gh, 300) == ([lock(AUTH_REF, OLD)], [])
    assert (ticks, gh.drained()) == ([2, 5, 10, 20, 30], True)


@pytest.mark.parametrize(
    ("answer", "read"),
    [
        pytest.param("{}", "matching-refs answered {}, not a list", id="not-a-list"),
        pytest.param(FAIL, "command failed (1): gh api", id="read-fails"),
    ],
)
def test_a_failed_read_back_refuses_the_chunk_with_the_writes_error_first(answer, read):
    """Mutations: iterate a non-list answer (`{}` reads every ref absent: nothing refused);
    keep only the read's error."""
    gh = Gh().on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD), (DNS_REF, OTHER)), WENT_WRONG)
    gh.on(listing("shipmate/locks/dev/"), answer)
    write = (
        "updateRefs failed after 1 send(s): command failed (1): gh api graphql -H Content-Type: "
        "application/json --input - | gh: Something went wrong while executing your query on "
        "2026-12-02T20:28:01Z. Please include `400C:1A103B:CD01C0:13494E0:6B107F51` when "
        "reporting this issue."
    )
    why = f"{write}\n::error::could not read the cell lock refs back: {read}"
    assert cl._delete(REPO, TWO_LOCKS, gh, FAR) == (
        [],
        [(lk, why, cl.Outcome.REFUSED_UNREAD) for lk in TWO_LOCKS],
    )
    assert gh.drained()


def test_a_secondary_limit_is_read_back_then_waited_out_once(ticks, capsys):
    """Mutations: resend without the read-back -- the listing is never read; wait on
    `SEND_DELAYS` instead of `rate_limit_wait` -- the sleep is 2."""
    gh = Gh().on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), THROTTLED, APPLIED)
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD)))
    assert cl._delete(REPO, [lock(AUTH_REF, OLD)], gh, 300) == ([lock(AUTH_REF, OLD)], [])
    assert (ticks, gh.drained()) == ([60], True)
    assert capsys.readouterr().err == (
        "::notice::waiting 60 s for GitHub's secondary rate limit, then retrying: command "
        "failed (1): gh api x\n"
    )


def test_a_secondary_limit_with_the_process_budget_spent_refuses_with_ghs_text(ticks, monkeypatch):
    """The budget is the one `create_retried` draws on. Mutation: count waits in `_send` alone
    (its own counter) -- it waits and resends, an unexpected call."""
    monkeypatch.setitem(_shipmate.rate_limit_spent, "waits", _shipmate.RATE_LIMIT_WAITS)
    gh = Gh().on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), THROTTLED)
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD)))
    why = (
        "updateRefs failed after 1 send(s): command failed (1): gh api x | gh: You have exceeded "
        "a secondary rate limit. (HTTP 403)"
    )
    assert cl._delete(REPO, [lock(AUTH_REF, OLD)], gh, 300) == (
        [],
        [(lock(AUTH_REF, OLD), why, cl.Outcome.REFUSED_READ_ON_THIS_RUN)],
    )
    assert (ticks, gh.drained()) == ([], True)


def test_a_throttled_write_waits_then_reads_back_then_resends(ticks, monkeypatch):
    """One list holds the calls and the wait in order. Mutation: read back before the wait
    (classify ahead of `rate_limit_wait`) -- the listing precedes the sleep."""
    gh = Gh().on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), THROTTLED, APPLIED)
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD)))

    def sleep(delay):
        ticks.append(delay)
        gh.log.append(["sleep", delay])

    monkeypatch.setattr(_shipmate, "_sleep", sleep)
    assert cl._delete(REPO, [lock(AUTH_REF, OLD)], gh, 300) == ([lock(AUTH_REF, OLD)], [])
    assert gh.log == [
        REPO_ID_READ,
        dels((AUTH_REF, OLD)),
        ["sleep", 60],
        listing("shipmate/locks/dev/"),
        dels((AUTH_REF, OLD)),
    ]
    assert gh.drained()


def test_a_read_back_listing_a_null_sha_refuses_with_the_writes_error_first(sleeps):
    """Mutation: drop `_refs`' entry check -- the null sha reads as moved and the lock as
    released by another."""
    entry = {"ref": AUTH_REF, "object": {"sha": None, "type": "commit"}}
    gh = Gh().on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), FAIL)
    gh.on(listing("shipmate/locks/dev/"), json.dumps([entry]))
    why = (
        f"{WHY_FAIL}\n::error::could not read the cell lock refs back: matching-refs listed "
        f"{json.dumps(entry)}, not a ref name and a commit sha"
    )
    assert cl._delete(REPO, [lock(AUTH_REF, OLD)], gh, FAR) == (
        [],
        [(lock(AUTH_REF, OLD), why, cl.Outcome.REFUSED_UNREAD)],
    )
    assert gh.drained()


def test_delete_reads_the_repository_id_once_for_every_lock(sleeps, chunk_of_one):
    """A persistent 502 costs one retried read, not one per chunk. Mutation: drop the pre-loop
    `_repo_id` call -- the first send reads it inside `_send`, whose read-back is an unexpected
    call."""
    gh = Gh().on(REPO_ID_READ, BAD_GATEWAY, BAD_GATEWAY, BAD_GATEWAY)
    with pytest.raises(SystemExit) as exc:
        cl._delete(REPO, TWO_LOCKS, gh, FAR)
    assert (exc.value.code, sleeps, gh.drained()) == (BAD_GATEWAY.code, [2, 5], True)


# --- CLI -----------------------------------------------------------------------------------------


def _check(name, status, conclusion, run_id=1, app=99):
    return {
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "id": run_id,
        "app": {"id": app},
    }


def test_pending_names_are_app_apply_checks_not_done():
    """Mutations: drop the `from_app` filter (the foreign check counts); count every name as
    pending."""
    lines = jsonl(
        _check("shipmate / apply / dev / stacks/a", "completed", "success"),
        _check("shipmate / apply / dev / stacks/b", "queued", None),
        _check("shipmate / apply / dev / stacks/c", "completed", "failure"),
        _check("shipmate / apply / dev / stacks/d", "queued", None, app=15368),
    ).splitlines()
    assert cl.pending_names(lines, "99") == {
        "shipmate / apply / dev / stacks/b",
        "shipmate / apply / dev / stacks/c",
    }


def test_marks_writes_each_foreign_holder_per_cell(monkeypatch, tmp_path):
    """Mutation: key the output by the ref in place of `<stack> / <env>`."""
    out = tmp_path / "out"
    gh = Gh().on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD), (DNS_REF, OTHER)))
    gh.on(commit_read(OLD), commit(OLD, message(12, "dev", "stacks/auth")))
    gh.on(commit_read(OTHER), commit(OTHER, message(PR, "dev", "stacks/dns")))
    for key, value in {
        "GITHUB_OUTPUT": str(out),
        "GITHUB_REPOSITORY": REPO,
        "SHIPMATE_PR_NUMBER": str(PR),
        "SHIPMATE_CELLS": json.dumps([AUTH, DNS]),
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(cl, "_run", gh)
    monkeypatch.setattr(cl.sys, "argv", ["cell-lock", "marks"])
    cl.main()
    assert github_outputs(out) == {
        "locks": json.dumps({"stacks/auth / dev": 12}),
        "stacked": "{}",
        "stacked_unknown": "{}",
        "blocking": "[]",
    }
    assert gh.drained()


APP = {"stack": "stacks/app", "environment": "dev"}
APP_REF = cl.ref_name("dev", "stacks/app")


def pull_read(number):
    return ["gh", "api", f"repos/{REPO}/pulls/{number}"]


def pull(base_ref, state="open"):
    return json.dumps({"state": state, "base": {"ref": base_ref, "sha": "feat-a"}})


def merge_read(number):
    """`pull_merges`' argv for `number` alone, hand-written."""
    return [
        "gh",
        "api",
        "graphql",
        "-f",
        (
            "query=query($owner: String!, $name: String!) { repository(owner: $owner, name: "
            f"$name) {{ p{number}: pullRequest(number: {number}) {{ number merged headRefOid "
            "mergeCommit { oid } } } }"
        ),
        "-f",
        f"owner={REPO.split('/')[0]}",
        "-f",
        f"name={REPO.split('/')[1]}",
    ]


def merge_answer(number, merged=False, oid=None):
    """`pull_merges`' answer for `number`: merged or not, `oid` its merge commit or None."""
    commit = None if oid is None else {"oid": oid}
    node = {"number": number, "merged": merged, "headRefOid": "8" * 40, "mergeCommit": commit}
    return json.dumps({"data": {"repository": {f"p{number}": node}}})


#: `_shipmate.LIVE_RUN_STATUSES`, hand-written.
STATUSES = ("requested", "pending", "queued", "waiting", "in_progress")
RUNS = f"repos/{REPO}/actions/workflows/shipmate.yml/runs"
NO_RUNS = json.dumps({"workflow_runs": []})
MERGE = "9" * 40
#: gh 2.93.0's failure on a partial merge-state read of #12, its stderr the raw capture.
PARTIAL_READ = SystemExit(
    f"::error::command failed (1): {' '.join(merge_read(12))}\n"
    + (pathlib.Path(__file__).parent / "fixtures" / "merge-identity" / "gql.partial.err")
    .read_bytes()
    .decode("utf-8")
    .strip()
)


def dispatch_listing(status):
    return ["gh", "api", f"{RUNS}?event=workflow_dispatch&status={status}&per_page=100&page=1"]


def push_listing(sha):
    return ["gh", "api", f"{RUNS}?event=push&head_sha={sha}&per_page=100&page=1"]


def quiet(gh, *holders):
    """Queue empty live-run listings and an unmerged merge-state read of each of `holders`."""
    for status in STATUSES:
        gh.on(dispatch_listing(status), NO_RUNS)
    for holder in holders:
        gh.on(merge_read(holder), merge_answer(holder))
    return gh


def list_read(branch, page=1):
    """The walk's listing of the pull requests whose head is `branch`, hand-written."""
    return [
        "gh",
        "api",
        f"repos/{REPO}/pulls?state=all&head=acme%3A{branch}&per_page=100&page={page}",
    ]


def entry(number, head, base, state="open", merged_at=None, repo=REPO):
    """A pull request as the list endpoint answers it: no `merged` field."""
    head_repo = None if repo is None else {"full_name": repo}
    return {
        "number": number,
        "state": state,
        "merged_at": merged_at,
        "head": {"ref": head, "repo": head_repo},
        "base": {"ref": base},
    }


def entries(*items):
    return json.dumps(list(items))


def _marks(monkeypatch, tmp_path, gh, cells, head_ref="feat-a", default_branch="main"):
    out = tmp_path / "out"
    for key, value in {
        "GITHUB_OUTPUT": str(out),
        "GITHUB_REPOSITORY": REPO,
        "SHIPMATE_PR_NUMBER": str(PR),
        "SHIPMATE_CELLS": json.dumps(cells),
        "SHIPMATE_HEAD_REF": head_ref,
        "SHIPMATE_DEFAULT_BRANCH": default_branch,
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(cl, "_run", gh)
    monkeypatch.setattr(cl.sys, "argv", ["cell-lock", "marks"])
    cl.main()
    return github_outputs(out)


def _three_holders():
    """Locks of #12 on auth, #9 on dns and #5 on app."""
    gh = Gh().on(
        listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD), (DNS_REF, OTHER), (APP_REF, NEW))
    )
    gh.on(commit_read(OLD), commit(OLD, message(12, "dev", "stacks/auth")))
    gh.on(commit_read(OTHER), commit(OTHER, message(9, "dev", "stacks/dns")))
    return gh.on(commit_read(NEW), commit(NEW, message(5, "dev", "stacks/app")))


def test_marks_writes_the_stacked_holders_and_the_unknown_ones(monkeypatch, tmp_path, capsys):
    """#12 is based on this head, #9 on `b`, whose #11 is based on this head, and #5's walk
    fails. The base `sha` holds the head branch's name too, so comparing it in place of `ref`
    is observable. Mutations: compare `base.sha` to the head ref -- #9 reads direct, red; write
    the holders as a list -- red; drop `stacked_unknown` or `blocking` -- red."""
    gh = _three_holders()
    gh.on(pull_read(12), pull("feat-a")).on(pull_read(9), pull("b")).on(pull_read(5), pull("c"))
    gh.on(list_read("b"), entries(entry(11, "b", "c"), entry(10, "b", "feat-a")))
    gh.on(list_read("c"), SystemExit("::error::command failed (1): gh api\nHTTP 502"))
    assert _marks(monkeypatch, tmp_path, gh, [AUTH, DNS, APP]) == {
        "locks": json.dumps(
            {"stacks/auth / dev": 12, "stacks/dns / dev": 9, "stacks/app / dev": 5}
        ),
        "stacked": '{"9": [10], "12": []}',
        "stacked_unknown": '{"5": "command failed (1): gh api | HTTP 502"}',
        "blocking": "[9, 12]",
    }
    assert gh.drained()
    assert capsys.readouterr().out == (
        "::warning::could not tell whether #5 is stacked on this pull request (command failed "
        "(1): gh api | HTTP 502); the plan comment says so\n"
    )


def test_marks_stops_at_the_default_branch_it_is_given(monkeypatch, tmp_path):
    """#12 is based on `trunk`, the default branch here: no listing (the double refuses one).
    Mutation: read the default branch from another variable -- unexpected call."""
    gh = Gh().on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD)))
    gh.on(commit_read(OLD), commit(OLD, message(12, "dev", "stacks/auth")))
    gh.on(pull_read(12), pull("trunk"))
    assert _marks(monkeypatch, tmp_path, gh, [AUTH], default_branch="trunk") == {
        "locks": json.dumps({"stacks/auth / dev": 12}),
        "stacked": "{}",
        "stacked_unknown": "{}",
        "blocking": "[]",
    }
    assert gh.drained()


@pytest.mark.parametrize(
    ("head_ref", "default_branch"), [("", "main"), ("feat-a", "")], ids=["head", "default"]
)
def test_an_empty_branch_reads_no_holder(monkeypatch, tmp_path, head_ref, default_branch):
    """No pull read (the double refuses one). Mutation: drop either half of the empty-branch
    early return -- unexpected call."""
    gh = Gh().on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD)))
    gh.on(commit_read(OLD), commit(OLD, message(12, "dev", "stacks/auth")))
    assert _marks(monkeypatch, tmp_path, gh, [AUTH], head_ref, default_branch) == {
        "locks": json.dumps({"stacks/auth / dev": 12}),
        "stacked": "{}",
        "stacked_unknown": "{}",
        "blocking": "[]",
    }
    assert gh.drained()


def test_marks_reads_each_holder_once(monkeypatch, tmp_path):
    """Two cells held by #12 queue one pull read; the double refuses a second. Mutation: read
    the holder per cell -- unexpected call."""
    gh = Gh().on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD), (APP_REF, OTHER)))
    gh.on(commit_read(OLD), commit(OLD, message(12, "dev", "stacks/auth")))
    gh.on(commit_read(OTHER), commit(OTHER, message(12, "dev", "stacks/app")))
    gh.on(pull_read(12), pull("feat-a"))
    assert _marks(monkeypatch, tmp_path, gh, [AUTH, APP]) == {
        "locks": json.dumps({"stacks/auth / dev": 12, "stacks/app / dev": 12}),
        "stacked": '{"12": []}',
        "stacked_unknown": "{}",
        "blocking": "[12]",
    }
    assert gh.drained()


def test_marks_output_reads_back_through_stacked_marks(monkeypatch, tmp_path, capsys):
    """`summary-comment` reads `marks`' real output, not a hand-built value: JSON object keys
    are strings. Mutation: drop the `int(...)` key conversion in `_holder_map` -- string keys,
    red."""
    sc = load_script("summary-comment")
    gh = _three_holders()
    gh.on(pull_read(12), pull("feat-a")).on(pull_read(9), pull("b")).on(pull_read(5), pull("c"))
    gh.on(list_read("b"), entries(entry(11, "b", "feat-a")))
    gh.on(list_read("c"), entries(entry(4, "c", "b", "closed", "2026-11-12T10:00:00Z")))
    out = _marks(monkeypatch, tmp_path, gh, [AUTH, DNS, APP])
    assert sc.stacked_marks(out["stacked"]) == {12: (), 9: (11,), 5: (11, 4)}
    assert sc.unknown_marks(out["stacked_unknown"]) == {}
    assert capsys.readouterr().out == ""


#: One holder per environment of `stacks/app`: #12 stacked on this head in `dev`, #9 in `stg`
#: whose walk runs out of pages, #5 in `prd` whose read fails.
_ONE_PER_ENV = (("dev", 12, NEW), ("stg", 9, OLD), ("prd", 5, OTHER))


def _per_env_double(envs):
    """A double reading the locks of `envs` (of `_ONE_PER_ENV`) and their holders."""
    gh = Gh()
    for env, holder, sha in _ONE_PER_ENV:
        if env in envs:
            gh.on(listing(f"shipmate/locks/{env}/"), refs((cl.ref_name(env, "stacks/app"), sha)))
            gh.on(commit_read(sha), commit(sha, message(holder, env, "stacks/app")))
    gh.on(pull_read(12), pull("feat-a")).on(pull_read(9), pull("x")).on(pull_read(5), FAIL)
    return _pages(gh, "x", 20, entries())


def test_the_comment_offers_no_eviction_that_evict_refuses(monkeypatch, tmp_path):
    """`marks`' output read by `summary-comment` drops the evict line in exactly the
    environments where `evict` refuses as `Blocked`: `dev` and `stg`, not `prd`, whose failed
    read may pass on evict's own read. Mutations: write `blocking` from `stacked` alone --
    the comment offers `stg`, red; in `evict`, block only on `stacked` -- `stg` is not
    `Blocked`, red."""
    sc = load_script("summary-comment")
    envs = [env for env, _, _ in _ONE_PER_ENV]
    out = _marks(
        monkeypatch, tmp_path, _per_env_double(envs), [{**APP, "environment": e} for e in envs]
    )
    counts = {"add": 1, "change": 0, "destroy": 0, "import": 0, "forget": 0}
    cells = [({**APP, "environment": e, "changed": True, **counts}, None) for e in envs]
    monkeypatch.setenv("GITHUB_RUN_NUMBER", "1")
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://gh")
    body = sc.build_comment(
        cells,
        {},
        "https://gh/run/1",
        "0" * 40,
        hints=True,
        locks=sc.lock_marks(out["locks"]),
        stacked=sc.stacked_marks(out["stacked"]),
        default_branch="main",
        unknown=sc.unknown_marks(out["stacked_unknown"]),
        blocking=sc.blocking_marks(out["blocking"], sc.stacked_marks(out["stacked"])),
    )[0]
    offered = {e for e in envs if f"`shipmate unlock {e} --evict`" in body}
    blocked = set()
    for env in envs:
        gh = _per_env_double({env}).on(
            CHECK_RUNS_READ,
            _checks(_check(f"shipmate / apply / {env} / stacks/app", "queued", None)),
        )
        try:
            _main(monkeypatch, tmp_path, "evict", gh, {**EVICT_ENV, "SHIPMATE_ENV": env})
        except cl.Blocked:
            blocked.add(env)
        except SystemExit:
            # Only the blocked envs are compared, so any other exit leaves an env out.
            pass
    assert (set(envs) - offered, blocked) == ({"dev", "stg"}, {"dev", "stg"})


def test_stacked_reads_a_holder_once_on_a_transient_failure(sleeps, capsys):
    """Reviewer-facing, so a transient failure reads unknown at once. Mutation: drop
    `retry=False` from `_stacked`'s read -- the double refuses the second call."""
    gh = Gh().on(pull_read(12), BAD_GATEWAY)
    stacked, unknown = cl._stacked(REPO, {12}, "feat-a", "main", gh)
    why = "command failed (1): gh api x | gh: Bad Gateway (HTTP 502)"
    assert (stacked, unknown, gh.drained(), sleeps) == (
        {},
        {12: cl.Unknown(why, exhausted=False)},
        True,
        [],
    )
    assert capsys.readouterr().out == (
        f"::warning::could not tell whether #12 is stacked on this pull request ({why}); the "
        "plan comment says so\n"
    )


def test_stacked_reads_each_listing_page_once(sleeps):
    """Reviewer-facing, so a transient listing failure reads unknown at once. Mutation: read
    the listing pages with `retry=True` inside `_stacked` -- the double refuses the retry."""
    gh = Gh().on(pull_read(12), pull("b")).on(list_read("b"), BAD_GATEWAY)
    assert cl._stacked(REPO, {12}, "feat-a", "main", gh)[1] == {
        12: cl.Unknown("command failed (1): gh api x | gh: Bad Gateway (HTTP 502)", False)
    }
    assert (gh.drained(), sleeps) == (True, [])


def chain(gh, base, state="open", memo=None, default="main"):
    """`_chain` of an open holder based on `base`, against this pull request's head `feat-a`."""
    holder = {"state": state, "base": {"ref": base}}
    memo = {} if memo is None else memo
    return cl._chain(REPO, holder, "feat-a", default, gh, memo, retry=False)


@pytest.mark.parametrize(
    ("state", "base"),
    [("closed", "feat-a"), ("closed", "b"), ("open", "main")],
    ids=["closed-direct", "closed-chained", "default-branch"],
)
def test_a_holder_not_open_or_on_the_default_branch_reads_nothing(state, base):
    """A merged or closed holder will not merge after this pull request; a holder on the
    default branch stops there. No listing (the empty double refuses one). Mutations: drop the
    `state != "open"` check -- closed-direct is `OnChain`, red; drop the `default_branch`
    stop -- default-branch lists `main`, unexpected call."""
    assert chain(Gh(), base, state) is None


def test_a_holder_answer_with_a_null_field_is_unknown():
    """Mutation: check keys only (drop the `isinstance` check) -- not stacked (None)."""
    assert chain(Gh(), "feat-a", None) == cl.Unknown(
        "ValueError(\"base.ref 'feat-a', state None\")", exhausted=False
    )


def test_stacked_at_depth_one_two_and_three():
    """Depth 1 reads no listing; the chain runs from this pull request outward. Mutations:
    drop `reversed` -- depth 3 reads `(12, 11)`, red."""
    assert chain(Gh(), "feat-a") == cl.OnChain(())
    gh = Gh().on(list_read("b"), entries(entry(11, "b", "feat-a")))
    assert (chain(gh, "b"), gh.drained()) == (cl.OnChain((11,)), True)
    gh = Gh().on(list_read("c"), entries(entry(12, "c", "b")))
    gh.on(list_read("b"), entries(entry(11, "b", "feat-a")))
    assert (chain(gh, "c"), gh.drained()) == (cl.OnChain((11, 12)), True)


def test_a_shared_head_is_stacked_when_any_of_its_pull_requests_leads_here():
    """`b` heads #10 into `main` and #11 into this head; #10 is walked first. Mutation: follow
    only the first entry -- not stacked (None)."""
    gh = Gh().on(list_read("b"), entries(entry(10, "b", "main"), entry(11, "b", "feat-a")))
    assert (chain(gh, "b"), gh.drained()) == (cl.OnChain((11,)), True)


def test_a_base_cycle_ends_not_stacked():
    """`x` and `y` are based on each other: each listed once. Mutation: drop `_walk`'s
    breadth-first `seen` check (`if onto not in seen:`) -- the walk circles through the memo
    until it runs out of pages, an exhausted `Unknown`, red."""
    gh = Gh().on(list_read("x"), entries(entry(20, "x", "y")))
    gh.on(list_read("y"), entries(entry(21, "y", "x")))
    assert (chain(gh, "x"), gh.drained()) == (None, True)


def _full_page(head, first):
    """A full page: 100 closed, unmerged pull requests of `head` into this head, none followed."""
    return entries(*(entry(n, head, "feat-a", "closed") for n in range(first, first + 100)))


def test_a_match_on_page_two_is_stacked():
    """Mutation: read page 1 only -- not stacked (None)."""
    gh = Gh().on(list_read("b"), _full_page("b", 1000))
    gh.on(list_read("b", 2), entries(entry(11, "b", "feat-a")))
    assert (chain(gh, "b"), gh.drained()) == (cl.OnChain((11,)), True)


def test_a_merged_link_mid_chain_is_followed_and_a_closed_one_is_not():
    """#11 merged into this head (`state: closed`, `merged_at` set, no `merged` field), its
    branch kept: stacked. #12, closed unmerged, is not followed. Mutations: follow only `open`
    -- not stacked (None) for `b`, red; read a `merged` field -- `KeyError`, red; follow any closed
    -- `c` reads `OnChain`, red."""
    gh = Gh().on(
        list_read("b"), entries(entry(11, "b", "feat-a", "closed", "2026-11-12T10:00:00Z"))
    )
    assert (chain(gh, "b"), gh.drained()) == (cl.OnChain((11,)), True)
    gh = Gh().on(list_read("c"), entries(entry(12, "c", "feat-a", "closed")))
    assert (chain(gh, "c"), gh.drained()) == (None, True)


@pytest.mark.parametrize(
    "listed",
    [
        entry(11, "other", "feat-a"),
        entry(11, "b", "feat-a", repo="fork/infra"),
        entry(11, "b", "feat-a", repo=None),
    ],
    ids=["other-branch", "fork", "deleted-fork"],
)
def test_a_listed_pull_request_of_another_head_is_not_followed(listed):
    """A malformed filter lists every pull request (probed). Mutations: drop the `head.ref`
    check -- other-branch reads `OnChain`; drop the repository check -- fork reads `OnChain`;
    read a null head repository as a mapping -- deleted-fork reads `Unknown`."""
    gh = Gh().on(list_read("b"), entries(listed))
    assert (chain(gh, "b"), gh.drained()) == (None, True)


def test_the_head_repository_compares_without_case():
    """GitHub names are case-insensitive. Mutation: compare `full_name` exactly -- red."""
    gh = Gh().on(list_read("b"), entries(entry(11, "b", "feat-a", repo="Acme/Infra")))
    assert chain(gh, "b") == cl.OnChain((11,))


@pytest.mark.parametrize(
    ("branch", "path"),
    [
        ("a+b", "acme%3Aa%2Bb"),
        ("a&b", "acme%3Aa%26b"),
        ("a#b", "acme%3Aa%23b"),
    ],
    ids=["plus", "ampersand", "hash"],
)
def test_a_branch_name_is_encoded_in_the_listing_query(branch, path):
    """Unencoded, `+` reads as a space, `&` starts a new query value and `#` a fragment.
    Mutation: drop `quote` -- each listing is an unexpected call."""
    read = ["gh", "api", f"repos/{REPO}/pulls?state=all&head={path}&per_page=100&page=1"]
    gh = Gh().on(read, entries(entry(11, branch, "feat-a")))
    assert (chain(gh, branch), gh.drained()) == (cl.OnChain((11,)), True)


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        (FAIL, "command failed (1): gh api"),
        ('{"message": "x"}', "ValueError('page 1 of a pull request listing is not a list')"),
        (
            entries({**entry(11, "b", "feat-a"), "number": "11"}),
            "ValueError('a pull request listing entry is malformed')",
        ),
        (entries({"number": 11}), "KeyError('head')"),
        ("not json", "JSONDecodeError('Expecting value: line 1 column 1 (char 0)')"),
    ],
    ids=["failed", "not-a-list", "number", "missing", "not-json"],
)
def test_a_failed_or_malformed_listing_is_unknown(answer, why):
    """Mutations: skip a malformed entry -- None; let a failure read None --
    red; mark these `exhausted` -- red."""
    gh = Gh().on(list_read("b"), answer)
    assert chain(gh, "b") == cl.Unknown(why, exhausted=False)


def _pages(gh, branch, full, last):
    """Queue `full` full pages of `branch`, then the short page `last`."""
    for n in range(1, full + 1):
        gh.on(list_read(branch, n), _full_page(branch, 1000 * n))
    return gh.on(list_read(branch, full + 1), last)


EXHAUSTED = cl.Unknown(
    "its chain of base branches needs more than 20 pages of pull requests", exhausted=True
)


def test_a_walk_of_twenty_pages_ends_and_a_twenty_first_is_unknown():
    """Twenty pages end with the match on the last; twenty-one never read the last (the double
    queues it, so `drained` is False). Mutations: `spent > WALK_PAGES` -- the 21st page is read
    and the walk reads `OnChain`, red; `WALK_PAGES = 19` -- the first walk is `Unknown`, red."""
    gh = _pages(Gh(), "b", 19, entries(entry(11, "b", "feat-a")))
    assert (chain(gh, "b"), gh.drained()) == (cl.OnChain((11,)), True)
    gh = _pages(Gh(), "b", 20, entries(entry(11, "b", "feat-a")))
    assert (chain(gh, "b"), gh.drained()) == (EXHAUSTED, False)


def test_a_memo_hit_is_charged_to_the_holder():
    """#5 is based on `b`, which takes 20 pages (none followed); #6 on `c`, whose one page
    leads to `b`. #6 needs 21 pages whether or not #5 was walked first. Mutation: charge only
    a read the memo did not hold -- #6 reads not stacked (None) after #5, red."""
    gh = _pages(Gh(), "b", 19, entries())
    gh.on(list_read("c"), entries(entry(12, "c", "b")))
    memo = {}
    assert chain(gh, "b", memo=memo) is None
    assert chain(gh, "c", memo=memo) == EXHAUSTED
    assert gh.drained()
    alone = _pages(Gh(), "b", 19, entries()).on(list_read("c"), entries(entry(12, "c", "b")))
    assert chain(alone, "c") == EXHAUSTED


def test_a_memoised_cycle_is_listed_once_across_holders():
    """`x` and `y` are based on each other and `y` also heads #22 into this head. #5 is based
    on `x`, #6 on `y`; each listing is read once. Mutation: read every page past the memo --
    `y`'s second listing is an unexpected call, red."""
    gh = Gh().on(list_read("x"), entries(entry(20, "x", "y")))
    gh.on(list_read("y"), entries(entry(21, "y", "x"), entry(22, "y", "feat-a")))
    gh.on(pull_read(5), pull("x")).on(pull_read(6), pull("y"))
    assert cl._read_stacked(REPO, {5, 6}, "feat-a", "main", gh, retry=False) == (
        {5: (22, 20), 6: (22,)},
        {},
    )
    assert gh.drained()


def test_a_holder_walks_a_branch_another_holder_queued():
    """#5 is based on `a`, whose #30 leads to `b`, whose #31 leads here; #6 is based on `c`,
    whose #40 also leads to `b`. Each listing is read once. Mutation: keep one `seen` set
    across holders (in `memo`) -- `b` is already seen for #6, which reads not stacked, red."""
    gh = Gh().on(list_read("a"), entries(entry(30, "a", "b")))
    gh.on(list_read("b"), entries(entry(31, "b", "feat-a")))
    gh.on(list_read("c"), entries(entry(40, "c", "b")))
    gh.on(pull_read(5), pull("a")).on(pull_read(6), pull("c"))
    assert cl._read_stacked(REPO, {5, 6}, "feat-a", "main", gh, retry=False) == (
        {5: (31, 30), 6: (31, 40)},
        {},
    )
    assert gh.drained()


def test_a_near_link_wins_before_a_wide_subgraph_spends_the_budget():
    """`b` heads #5 into `x`, whose listing takes 19 pages, and #6 into this head. Breadth
    first, #6 is found on `b`'s own page and `x` is never listed (the double queues none).
    Mutation: test `head_ref` when a branch is dequeued, not when its link is found -- `x` is
    listed first, an unexpected call, red."""
    gh = Gh().on(list_read("b"), entries(entry(5, "b", "x"), entry(6, "b", "feat-a")))
    assert (chain(gh, "b"), gh.drained()) == (cl.OnChain((6,)), True)


def test_the_named_chain_is_a_shortest_one():
    """`c` heads #3 into `d`, whose #4 leads here, and #7 into `e`, whose #9 leads to `f`,
    whose #10 leads here. Mutation: `queue.pop()` (depth first) -- `(10, 9, 7)`, red."""
    gh = Gh().on(list_read("c"), entries(entry(3, "c", "d"), entry(7, "c", "e")))
    gh.on(list_read("d"), entries(entry(4, "d", "feat-a")))
    gh.on(list_read("e"), entries(entry(9, "e", "f")))
    gh.on(list_read("f"), entries(entry(10, "f", "feat-a")))
    assert chain(gh, "c") == cl.OnChain((4, 3))


def test_nothing_is_stacked_on_the_default_branch():
    """This pull request's head is the default branch: no holder is stacked on it and none is
    read, so #12's failing read stays queued. Mutation: drop `_read_stacked`'s `head_ref ==
    default_branch` return -- #12 reads unknown, red."""
    gh = Gh().on(pull_read(12), FAIL)
    assert cl._read_stacked(REPO, {12}, "main", "main", gh, retry=False) == ({}, {})
    assert gh.calls == {tuple(pull_read(12)): [FAIL]}


def test_marks_on_the_default_branch_reads_no_holder(monkeypatch, tmp_path, capsys):
    """A failing holder read would warn and name #12 unknown. Mutation: drop `_read_stacked`'s
    `head_ref == default_branch` return -- red."""
    gh = Gh().on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD)))
    gh.on(commit_read(OLD), commit(OLD, message(12, "dev", "stacks/auth")))
    gh.on(pull_read(12), FAIL)
    assert _marks(monkeypatch, tmp_path, gh, [AUTH], head_ref="main") == {
        "locks": json.dumps({"stacks/auth / dev": 12}),
        "stacked": "{}",
        "stacked_unknown": "{}",
        "blocking": "[]",
    }
    assert gh.calls[tuple(pull_read(12))] == [FAIL]
    assert capsys.readouterr().out == ""


HEAD = "d" * 40
CHECK_RUNS_READ = [
    "gh",
    "api",
    f"repos/{REPO}/commits/{HEAD}/check-runs?filter=all&app_id=99&per_page=100&page=1",
]
#: The uncounted listing of every App's checks on HEAD: a double serving it beside
#: `CHECK_RUNS_READ` lets a regression to `check_runs` reach the delete it would send.
UNCOUNTED_READ = [
    "gh",
    "api",
    "--paginate",
    f"repos/{REPO}/commits/{HEAD}/check-runs?filter=all&per_page=100",
    "--jq",
    ".check_runs[]",
]


EVICT_ENV = {
    "SHIPMATE_ENV": "dev",
    "SHIPMATE_HEAD_REF": "feat-a",
    "SHIPMATE_DEFAULT_BRANCH": "main",
}


def _main(monkeypatch, tmp_path, command, gh, env):
    """Run `cell-lock <command>` with `env` over a base environment (None unsets a variable);
    returns the step outputs it wrote."""
    out = tmp_path / "out"
    out.write_text("", encoding="utf-8")
    base = {
        "GITHUB_OUTPUT": str(out),
        "GITHUB_REPOSITORY": REPO,
        "SHIPMATE_PR_NUMBER": str(PR),
        "SHIPMATE_HEAD_SHA": HEAD,
        "SHIPMATE_APP_ID": "99",
        "GITHUB_RUN_ID": "900",
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_SERVER_URL": "https://github.com",
    }
    for key, value in {**base, **env}.items():
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)
    monkeypatch.setattr(cl, "_run", gh)
    monkeypatch.setattr(cl.sys, "argv", ["cell-lock", command])
    cl.main()
    return github_outputs(out)


def _cells(*cells):
    return {"SHIPMATE_CELLS": json.dumps(list(cells))}


def test_acquire_locks_every_wave_cell_then_fences(monkeypatch, tmp_path):
    """Mutation: skip `fence_open` (the state read is never sent)."""
    gh = acquire_gh(AUTH).on(batch(create(AUTH_REF)), APPLIED).on(PR_STATE_READ, OPEN)
    _main(monkeypatch, tmp_path, "acquire", gh, _cells(AUTH))
    assert gh.drained()


def test_acquire_locks_every_cell_of_the_run(monkeypatch, tmp_path):
    """Mutation: lock only `_run_cells()[:1]` (the commit and the call change)."""
    cells = [
        AUTH,
        cell("stacks/app", "stage"),
        cell("stacks/dns", "prod"),
        cell("stacks/edge", "qa"),
    ]
    gh = acquire_gh(*cells).on(batch(*sorted(create(ref_of(c)) for c in cells)), APPLIED)
    gh.on(PR_STATE_READ, OPEN)
    _main(monkeypatch, tmp_path, "acquire", gh, _cells(*cells))
    assert gh.drained()


@pytest.mark.parametrize(
    ("env", "refusal"),
    [
        pytest.param(
            {"SHIPMATE_CELLS": None},
            "SHIPMATE_CELLS must be a JSON list of {stack, environment} objects",
            id="missing",
        ),
        pytest.param(
            {"SHIPMATE_CELLS": ""},
            "SHIPMATE_CELLS must be a JSON list of {stack, environment} objects",
            id="empty",
        ),
        pytest.param(
            {"SHIPMATE_CELLS": "nope"},
            "SHIPMATE_CELLS must be a JSON list of {stack, environment} objects",
            id="not-json",
        ),
        pytest.param(
            {"SHIPMATE_CELLS": json.dumps({"L0-W0": [AUTH]})},
            "SHIPMATE_CELLS must be a JSON list of {stack, environment} objects",
            id="not-a-list",
        ),
        pytest.param(
            {"SHIPMATE_CELLS": json.dumps([{"stack": 1}])},
            "SHIPMATE_CELLS must be a JSON list of {stack, environment} objects",
            id="bad-cell",
        ),
        pytest.param(
            {"GITHUB_RUN_ID": None},
            "GITHUB_RUN_ID and GITHUB_RUN_ATTEMPT must be decimal (got: ['', '1'])",
            id="no-run-id",
        ),
        pytest.param(
            {"GITHUB_RUN_ATTEMPT": "1x"},
            "GITHUB_RUN_ID and GITHUB_RUN_ATTEMPT must be decimal (got: ['900', '1x'])",
            id="bad-attempt",
        ),
    ],
)
def test_acquire_refuses_bad_input_before_any_call(monkeypatch, tmp_path, env, refusal):
    """Mutations: drop `_run_cells`' `cells is None` refusal (missing, empty, not-json,
    not-a-list, bad-cell); drop the run id check (no-run-id and bad-attempt reach the API)."""
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, tmp_path, "acquire", Gh(), {**_cells(AUTH), **env})
    assert exc.value.code == "::error::" + refusal


@pytest.mark.parametrize(
    ("env", "released"),
    [
        pytest.param(
            {"SHIPMATE_MERGED": "true", "SHIPMATE_RELEASE_PENDING": None}, DNS_REF, id="merged"
        ),
        pytest.param(
            {"SHIPMATE_MERGED": "true", "SHIPMATE_RELEASE_PENDING": "false"},
            DNS_REF,
            id="merged-release-pending-false",
        ),
        pytest.param(
            {"SHIPMATE_MERGED": "false", "SHIPMATE_CLOSED_AT": "2026-10-24T11:00:00Z"},
            AUTH_REF,
            id="unmerged",
        ),
    ],
)
def test_release_cli_releases_by_mode(monkeypatch, tmp_path, env, released):
    """Mutations: release nothing in the unmerged branch (`gone = []`: no delete is sent); list
    without `app_id` (the listing is an unexpected call); read release-pending `false` as
    `true` (`if release_pending`: merged-release-pending-false deletes the pending stacks/auth
    lock)."""
    gh = _all_locks(
        (AUTH_REF, OLD, message(PR, "dev", "stacks/auth"), EARLY),
        (DNS_REF, NEW, message(PR, "dev", "stacks/dns"), LATE),
    )
    if env["SHIPMATE_MERGED"] == "true":
        gh.on(
            CHECK_RUNS_READ,
            _checks(
                _check("shipmate / apply / dev / stacks/auth", "queued", None),
                _check("shipmate / apply / dev / stacks/dns", "completed", "success", run_id=2),
            ),
        )
    else:
        gh.on(PR_STATE_READ, _pr_state("OPEN", "2026-10-24T11:00:00Z"))
    sha = OLD if released == AUTH_REF else NEW
    gh.on(REPO_ID_READ, REPO_ID).on(dels((released, sha)), APPLIED)
    _main(monkeypatch, tmp_path, "release", gh, env)
    assert gh.drained()


def test_release_cli_release_pending_deletes_every_lock_without_reading_checks(
    monkeypatch, tmp_path
):
    """A refused deploy deletes every lock its merged pull request holds, and reads no apply
    check to do it. Mutation: keep the merge rule's `pending` set under release-pending -- the
    head's checks are read, an unexpected call to the double, red."""
    gh = _all_locks(
        (AUTH_REF, OLD, message(PR, "dev", "stacks/auth"), EARLY),
        (DNS_REF, NEW, message(PR, "dev", "stacks/dns"), EARLY),
    )
    gh.on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD), (DNS_REF, NEW)), APPLIED)
    env = {"SHIPMATE_MERGED": "true", "SHIPMATE_RELEASE_PENDING": "true"}
    _main(monkeypatch, tmp_path, "release", gh, env)
    assert gh.drained()


def test_release_cli_release_pending_with_no_lock_left_exits_clean(monkeypatch, tmp_path, capsys):
    """A re-run after every lock is gone deletes nothing and succeeds. Mutation: refuse when
    release-pending deletes no lock (`if not gone: raise SystemExit`)."""
    gh = Gh().on(listing("shipmate/locks/"), "[]")
    env = {"SHIPMATE_MERGED": "true", "SHIPMATE_RELEASE_PENDING": "true"}
    _main(monkeypatch, tmp_path, "release", gh, env)
    assert capsys.readouterr().out == "::notice::released 0 cell lock(s) of pull request #7\n"
    assert gh.drained()


def test_release_cli_names_each_refused_delete_after_releasing_the_rest(
    monkeypatch, tmp_path, capsys, one_send, chunk_of_one
):
    """Mutation: drop the final refusal in `_release_cmd` (the step reads green)."""
    gh = _all_locks(
        (AUTH_REF, OLD, message(PR, "dev", "stacks/auth"), EARLY),
        (DNS_REF, OTHER, message(PR, "dev", "stacks/dns"), EARLY),
    )
    gh.on(PR_STATE_READ, _pr_state("CLOSED", LATE))
    gh.on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), FAIL)
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD), (DNS_REF, OTHER)))
    gh.on(dels((DNS_REF, OTHER)), APPLIED)
    env = {"SHIPMATE_MERGED": "false", "SHIPMATE_CLOSED_AT": LATE}
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, tmp_path, "release", gh, env)
    assert exc.value.code == _AUTH_REFUSAL
    assert "::notice::released 1 cell lock(s) of pull request #7" in capsys.readouterr().out
    assert gh.drained()


def test_release_cli_resends_until_the_write_deadline_then_names_ghs_text(
    monkeypatch, tmp_path, ticks
):
    """Both locks stay at their source: 11 sends over 217 s, then the next wait would pass the
    send deadline, `READBACK` before `WRITE_DEADLINE`. Mutations: drop the resend delay's
    deadline check -- an 11th sleep, to 247 s;
    drop gh's text from the reason -- the headline loses `HTTP 502`."""
    gh = _all_locks(
        (AUTH_REF, OLD, message(PR, "dev", "stacks/auth"), EARLY),
        (DNS_REF, OTHER, message(PR, "dev", "stacks/dns"), EARLY),
    )
    gh.on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD), (DNS_REF, OTHER)), *[BAD_GATEWAY] * 11)
    gh.on(listing("shipmate/locks/dev/"), *[refs((AUTH_REF, OLD), (DNS_REF, OTHER))] * 11)
    env = {"SHIPMATE_MERGED": "true", "SHIPMATE_RELEASE_PENDING": "true"}
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, tmp_path, "release", gh, env)
    assert exc.value.code == (
        "::error::could not release 2 cell lock(s): updateRefs failed after 11 send(s): command "
        "failed (1): gh api x | gh: Bad Gateway (HTTP 502)\n"
        f"::error::{AUTH_REF} of `dev` / `stacks/auth` at {OLD} was not released\n"
        f"::error::{DNS_REF} of `dev` / `stacks/dns` at {OTHER} was not released"
    )
    assert (ticks, gh.drained()) == ([2, 5, 10, 20, 30, 30, 30, 30, 30, 30], True)


@pytest.mark.parametrize(
    ("env", "refusal"),
    [
        pytest.param(
            {"SHIPMATE_MERGED": "yes", "SHIPMATE_CLOSED_AT": LATE},
            "SHIPMATE_MERGED must be true or false (got: 'yes')",
            id="merged-yes",
        ),
        pytest.param(
            {"SHIPMATE_MERGED": None, "SHIPMATE_CLOSED_AT": LATE},
            "SHIPMATE_MERGED must be true or false (got: '')",
            id="merged-unset",
        ),
        pytest.param(
            {"SHIPMATE_MERGED": "false", "SHIPMATE_CLOSED_AT": "2026-10-24T11:00:00"},
            "SHIPMATE_CLOSED_AT must be an ISO-8601 time (got: '2026-10-24T11:00:00')",
            id="closed-at-no-offset",
        ),
        pytest.param(
            {
                "SHIPMATE_MERGED": "false",
                "SHIPMATE_CLOSED_AT": LATE,
                "SHIPMATE_RELEASE_PENDING": "true",
            },
            "SHIPMATE_RELEASE_PENDING must be true or false, and true only with SHIPMATE_MERGED "
            "true (got: SHIPMATE_RELEASE_PENDING='true', SHIPMATE_MERGED='false')",
            id="release-pending-unmerged",
        ),
        pytest.param(
            {"SHIPMATE_MERGED": "true", "SHIPMATE_RELEASE_PENDING": "yes"},
            "SHIPMATE_RELEASE_PENDING must be true or false, and true only with SHIPMATE_MERGED "
            "true (got: SHIPMATE_RELEASE_PENDING='yes', SHIPMATE_MERGED='true')",
            id="release-pending-yes",
        ),
    ],
)
def test_release_cli_refuses_a_bad_mode_before_any_call(monkeypatch, tmp_path, env, refusal):
    """Mutations: treat any `SHIPMATE_MERGED` but `true` as unmerged (merged-yes and
    merged-unset release by `SHIPMATE_CLOSED_AT`); drop the `_when` check (closed-at-no-offset
    reaches the API); accept release-pending `true` whatever `SHIPMATE_MERGED` says
    (release-pending-unmerged releases by `SHIPMATE_CLOSED_AT`); accept any release-pending
    value (release-pending-yes reads the head's checks)."""
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, tmp_path, "release", Gh(), env)
    assert exc.value.code == "::error::" + refusal


def _short(sha):
    return f"::error::the check-run listing on {sha} is incomplete"


def _unattributed(sha):
    return (
        f"::error::the check-run listing on {sha} holds a row that is not the shipmate App's or "
        "has no valid id, name, status or conclusion"
    )


AUTH_DONE = _check("shipmate / apply / dev / stacks/auth", "completed", "success")
AUTH_QUEUED = _check("shipmate / apply / dev / stacks/auth", "queued", None)
#: Rows newer than AUTH_DONE that the reader must refuse: `from_app` drops the first two and
#: `latest_by_name` skips the blank names, so each leaves AUTH's done row deciding.
_REFUSED_NEWEST = [
    pytest.param({k: v for k, v in {**AUTH_QUEUED, "id": 2}.items() if k != "app"}, id="no-app"),
    pytest.param({**AUTH_QUEUED, "id": 2, "app": {"id": 15368}}, id="other-app"),
    pytest.param({**AUTH_QUEUED, "id": 2, "name": ""}, id="empty-name"),
    pytest.param({**AUTH_QUEUED, "id": 2, "name": " \t"}, id="blank-name"),
]


#: A merged release of AUTH's lock reads the locks and the lock commit before the head's checks.
LOCKS_THEN_CHECKS = [listing("shipmate/locks/"), commit_read(OLD), CHECK_RUNS_READ]


def test_release_cli_merged_with_no_lock_reads_no_check(monkeypatch, tmp_path, capsys):
    """A merged pull request holding no lock releases nothing and succeeds, whatever its head's
    listing would answer: the double serves a short one. Mutation: read the head's checks before
    listing the locks in `release` -- the refusal fails the step, red."""
    gh = Gh().on(listing("shipmate/locks/"), "[]")
    gh.on(CHECK_RUNS_READ, _checks(AUTH_DONE, total=2)).on(UNCOUNTED_READ, jsonl(AUTH_DONE))
    env = {"SHIPMATE_MERGED": "true", "SHIPMATE_RELEASE_PENDING": None}
    _main(monkeypatch, tmp_path, "release", gh, env)
    assert capsys.readouterr().out == "::notice::released 0 cell lock(s) of pull request #7\n"
    assert gh.log == [listing("shipmate/locks/")]


def test_release_cli_merged_keeps_every_lock_over_a_short_check_listing(monkeypatch, tmp_path):
    """The counted listing advertises two rows and returns AUTH's done one; the double also
    serves that row uncounted, and AUTH's delete. Mutation: list the head through the uncounted
    `check_runs` in `_release_cmd` -- AUTH's lock is deleted, red."""
    gh = _all_locks((AUTH_REF, OLD, message(PR, "dev", "stacks/auth"), EARLY))
    gh.on(CHECK_RUNS_READ, _checks(AUTH_DONE, total=2)).on(UNCOUNTED_READ, jsonl(AUTH_DONE))
    gh.on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), APPLIED)
    env = {"SHIPMATE_MERGED": "true", "SHIPMATE_RELEASE_PENDING": None}
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, tmp_path, "release", gh, env)
    assert (exc.value.code, gh.log) == (_short(HEAD), LOCKS_THEN_CHECKS)


@pytest.mark.parametrize("newest", _REFUSED_NEWEST)
def test_release_cli_merged_keeps_every_lock_over_a_row_it_cannot_attribute(
    monkeypatch, tmp_path, newest
):
    """Mutations: drop the App id check in `app_check_runs` (no-app and other-app delete AUTH's
    lock); accept any str name there (empty-name and blank-name delete it)."""
    gh = _all_locks((AUTH_REF, OLD, message(PR, "dev", "stacks/auth"), EARLY))
    gh.on(CHECK_RUNS_READ, _checks(AUTH_DONE, newest))
    gh.on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), APPLIED)
    env = {"SHIPMATE_MERGED": "true", "SHIPMATE_RELEASE_PENDING": None}
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, tmp_path, "release", gh, env)
    assert (exc.value.code, gh.log) == (_unattributed(HEAD), LOCKS_THEN_CHECKS)


def test_evict_cli_refuses_a_short_check_listing_before_any_lock_read(monkeypatch, tmp_path):
    """The counted listing advertises two rows and returns AUTH's queued one; the double also
    serves it uncounted, #12's lock and its delete. Mutation: list the head through the
    uncounted `check_runs` in `_evict_cmd` -- the lock is read and deleted, red."""
    gh = _evict_auth(listed=_checks(AUTH_QUEUED, total=2)).on(UNCOUNTED_READ, jsonl(AUTH_QUEUED))
    quiet(gh, 12).on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), APPLIED)
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, tmp_path, "evict", gh, EVICT_ENV)
    assert (exc.value.code, gh.log) == (_short(HEAD), [CHECK_RUNS_READ])


def test_evict_cli_refuses_another_apps_row_before_any_lock_read(monkeypatch, tmp_path):
    """AUTH's App check is queued and a newer one of another App is done. Mutation: drop the
    App id check in `app_check_runs` -- `from_app` drops the foreign row and #12's lock is
    deleted, red."""
    foreign = {**AUTH_DONE, "id": 2, "app": {"id": 15368}}
    gh = _evict_auth(listed=_checks(AUTH_QUEUED, foreign))
    quiet(gh, 12).on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), APPLIED)
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, tmp_path, "evict", gh, EVICT_ENV)
    assert (exc.value.code, gh.log) == (_unattributed(HEAD), [CHECK_RUNS_READ])


def test_evict_cli_evicts_only_cells_with_an_app_check(monkeypatch, tmp_path):
    """stacks/dns's App check is done, so its lock is no target. Mutation: list without
    `app_id` (the listing is an unexpected call)."""
    gh = Gh().on(
        CHECK_RUNS_READ,
        _checks(
            _check("shipmate / apply / dev / stacks/auth", "queued", None),
            _check("shipmate / apply / dev / stacks/dns", "completed", "success", run_id=2),
        ),
    )
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD), (DNS_REF, OTHER)))
    gh.on(commit_read(OLD), commit(OLD, message(12, "dev", "stacks/auth")))
    gh.on(commit_read(OTHER), commit(OTHER, message(12, "dev", "stacks/dns")))
    quiet(gh.on(pull_read(12), pull("main")), 12)
    gh.on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), APPLIED)
    out = _main(monkeypatch, tmp_path, "evict", gh, EVICT_ENV)
    assert out == {
        "evicted": json.dumps([{"stack": "stacks/auth", "environment": "dev", "holder": 12}]),
        "refused": "[]",
    }
    assert gh.drained()


def _stacked_line(holder, count):
    return (
        f"#{holder} is stacked on this pull request and holds {count} of its cell(s) in dev; "
        "applying this pull request after evicting it would overwrite what it applied. Retarget "
        f"#{holder} to main and merge it first, or close it, which releases its locks."
    )


def _evict_three(*checks):
    """A double reading `checks` and the locks of #12 on auth and app and of #9 on dns."""
    gh = Gh().on(CHECK_RUNS_READ, _checks(*checks))
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD), (DNS_REF, OTHER), (APP_REF, NEW)))
    gh.on(commit_read(OLD), commit(OLD, message(12, "dev", "stacks/auth")))
    gh.on(commit_read(OTHER), commit(OTHER, message(9, "dev", "stacks/dns")))
    return gh.on(commit_read(NEW), commit(NEW, message(12, "dev", "stacks/app")))


_THREE_PENDING = (
    _check("shipmate / apply / dev / stacks/auth", "queued", None),
    _check("shipmate / apply / dev / stacks/dns", "queued", None, run_id=2),
    _check("shipmate / apply / dev / stacks/app", "queued", None, run_id=3),
)


def test_evict_cli_refuses_stacked_holders_in_one_error_and_deletes_nothing(monkeypatch, tmp_path):
    """The double queues no delete or runs listing, so either is an unexpected call. Mutations:
    skip the stacked check; run it after `_delete`; run `_refuse_live_runs` before it (each:
    unexpected call); raise one `::error::` per holder; write `evicted=[]` beside `blocked` --
    each red."""
    gh = _evict_three(*_THREE_PENDING)
    gh.on(pull_read(12), pull("feat-a")).on(pull_read(9), pull("feat-a"))
    out = tmp_path / "out"
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, tmp_path, "evict", gh, EVICT_ENV)
    assert exc.value.code == f"::error::{_stacked_line(9, 1)}\n{_stacked_line(12, 2)}"
    assert github_outputs(out) == {"blocked": "true"}
    assert gh.drained()


_EXHAUSTED_LINE = (
    "could not tell whether #9 is stacked on this pull request: its chain of base branches "
    "needs more than 20 pages of pull requests. Commenting again refuses the same way: retarget "
    "#9 to main, or wait until it merges or closes, after which the eviction is not blocked by it."
)


def test_evict_cli_names_a_stacked_holders_chain(monkeypatch, tmp_path):
    """#12 is based on `c`, #14 heads `c` into `b`, #13 heads `b` into this head; #9 is based
    on `main`. Mutation: drop `stacked_through` from the refusal -- red."""
    gh = _evict_three(*_THREE_PENDING)
    gh.on(pull_read(12), pull("c")).on(pull_read(9), pull("main"))
    gh.on(list_read("c"), entries(entry(14, "c", "b")))
    gh.on(list_read("b"), entries(entry(13, "b", "feat-a")))
    out = tmp_path / "out"
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, tmp_path, "evict", gh, EVICT_ENV)
    assert exc.value.code == (
        "::error::#12 is stacked on this pull request through #13, #14 and holds 2 of its cell(s) "
        "in dev; applying this pull request after evicting it would overwrite what it applied. "
        "Retarget #12 to main and merge it first, or close it, which releases its locks."
    )
    assert github_outputs(out) == {"blocked": "true"}
    assert gh.drained()


def test_evict_cli_blocks_on_a_walk_out_of_pages_before_a_failed_read(monkeypatch, tmp_path):
    """#9's walk runs out of pages and #12's read fails: commenting again cannot pass #9, so
    the refusal is `blocked`, and it names both, each with its reason. Mutations: drop the
    exhausted half of `blocking` -- no `blocked`, red; check failed reads before `blocked` --
    red; leave the unread holders out of `Blocked` -- red."""
    gh = _evict_three(*_THREE_PENDING)
    gh.on(pull_read(12), FAIL).on(pull_read(9), pull("x"))
    _pages(gh, "x", 20, entries())
    out = tmp_path / "out"
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, tmp_path, "evict", gh, EVICT_ENV)
    assert exc.value.code == (
        f"::error::{_EXHAUSTED_LINE}\ncould not tell whether #12 is stacked on this pull "
        "request: command failed (1): gh api"
    )
    assert github_outputs(out) == {"blocked": "true"}
    assert gh.calls[tuple(list_read("x", 21))] == [entries()]
    del gh.calls[tuple(list_read("x", 21))]
    assert gh.drained()


def test_evict_cli_refuses_a_holder_it_cannot_judge_without_blocked(monkeypatch, tmp_path):
    """#12's read fails and #9's answer has no `base`: each gets its `could not tell` line,
    cause on one line, and nothing is deleted or written. Mutations: treat a failed read as not
    stacked (`except: continue`) -- unexpected delete call; drop `_why` -- the cause splits."""
    gh = _evict_three(*_THREE_PENDING)
    gh.on(
        pull_read(12), SystemExit("::error::command failed (1): gh api\ngh: Not Found (HTTP 404)")
    )
    gh.on(pull_read(9), json.dumps({"state": "open"}))
    out = tmp_path / "out"
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, tmp_path, "evict", gh, EVICT_ENV)
    assert exc.value.code == (
        "::error::could not tell whether #9 is stacked on this pull request: KeyError('base')\n"
        "could not tell whether #12 is stacked on this pull request: command failed (1): gh api "
        "| gh: Not Found (HTTP 404)"
    )
    assert github_outputs(out) == {}
    assert gh.drained()


@pytest.mark.parametrize(
    ("answer", "cause"),
    [
        pytest.param(
            {"state": None, "base": {"ref": "feat-a"}}, "base.ref 'feat-a', state None", id="state"
        ),
        pytest.param(
            {"state": "open", "base": {"ref": None}}, "base.ref None, state 'open'", id="base"
        ),
    ],
)
def test_evict_cli_refuses_a_holder_answer_with_a_null_field(monkeypatch, tmp_path, answer, cause):
    """A null field is malformed, not "not stacked". Mutation: check keys only (drop the
    `isinstance` check) -- #9 reads as not stacked and its delete is an unexpected call."""
    gh = _evict_three(*_THREE_PENDING)
    gh.on(pull_read(12), pull("main")).on(pull_read(9), json.dumps(answer))
    out = tmp_path / "out"
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, tmp_path, "evict", gh, EVICT_ENV)
    assert exc.value.code == (
        f"::error::could not tell whether #9 is stacked on this pull request: ValueError({cause!r})"
    )
    assert github_outputs(out) == {}
    assert gh.drained()


@pytest.mark.parametrize(
    "key", ["SHIPMATE_HEAD_REF", "SHIPMATE_DEFAULT_BRANCH"], ids=["head-ref", "default"]
)
def test_evict_cli_refuses_an_empty_branch_before_any_read(monkeypatch, tmp_path, key):
    """The empty double refuses every call. Mutation: default each to empty and skip the
    check -- the check-run read is an unexpected call."""
    env = {**EVICT_ENV, key: ""}
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, tmp_path, "evict", Gh(), env)
    assert exc.value.code == (
        "::error::SHIPMATE_HEAD_REF and SHIPMATE_DEFAULT_BRANCH must name branches (got: "
        f"{env['SHIPMATE_HEAD_REF']!r}, {env['SHIPMATE_DEFAULT_BRANCH']!r})"
    )


def test_evict_cli_targets_only_pending_cells_failed_included(monkeypatch, tmp_path):
    """auth's check failed and #12 is not stacked: evicted. app's check succeeded, so stacked
    #9's lock there is not a target and #9 is never read (the double refuses the read).
    Mutations: evict over every apply check (`latest_by_name`) -- #9's read is unexpected;
    target only checks with `status != completed` -- auth's lock stays."""
    gh = Gh().on(
        CHECK_RUNS_READ,
        _checks(
            _check("shipmate / apply / dev / stacks/auth", "completed", "failure"),
            _check("shipmate / apply / dev / stacks/app", "completed", "success", run_id=2),
        ),
    )
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD), (APP_REF, NEW)))
    gh.on(commit_read(OLD), commit(OLD, message(12, "dev", "stacks/auth")))
    gh.on(commit_read(NEW), commit(NEW, message(9, "dev", "stacks/app")))
    quiet(gh.on(pull_read(12), pull("main")), 12)
    gh.on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), APPLIED)
    assert _main(monkeypatch, tmp_path, "evict", gh, EVICT_ENV) == {
        "evicted": json.dumps([{"stack": "stacks/auth", "environment": "dev", "holder": 12}]),
        "refused": "[]",
    }
    assert gh.drained()


def test_evict_refusal_past_the_cap_keeps_whole_sentences_and_logs_every_holder(
    monkeypatch, tmp_path, capsys
):
    """Twenty stacked holders, #996..#1015, one cell each: sixteen sentences and the tail fit
    `REASON_CAP`, seventeen and the tail pass it by two characters. Mutations: size the kept
    sentences without the tail -- seventeen kept and the output cut mid-tail, red; drop the
    second error -- the log loses #1012..#1015, red."""
    holders = range(996, 1016)
    stacks = [f"stacks/s{i:02}" for i in range(20)]
    shas = [f"{i + 1:040d}" for i in range(20)]
    gh = Gh().on(
        CHECK_RUNS_READ,
        _checks(
            *(
                _check(f"shipmate / apply / dev / {s}", "queued", None, run_id=i)
                for i, s in enumerate(stacks)
            )
        ),
    )
    gh.on(
        listing("shipmate/locks/dev/"),
        refs(*((cl.ref_name("dev", s), sha) for s, sha in zip(stacks, shas, strict=True))),
    )
    for h, s, sha in zip(holders, stacks, shas, strict=True):
        gh.on(commit_read(sha), commit(sha, message(h, "dev", s)))
        gh.on(pull_read(h), pull("feat-a"))
    lines = [_stacked_line(h, 1) for h in holders]
    tail = "and 4 more holder(s); the run log names every one"
    with pytest.raises(SystemExit):
        _shipmate.run_annotated(
            lambda: _main(monkeypatch, tmp_path, "evict", gh, EVICT_ENV), refusal_output=True
        )
    assert github_outputs(tmp_path / "out") == {
        "blocked": "true",
        "refusal": " ".join([*lines[:16], tail]),
    }
    assert capsys.readouterr().err == (
        f"::error::{_shipmate.command_data(chr(10).join([*lines[:16], tail]))}\n"
        f"::error::{_shipmate.command_data(chr(10).join(lines[16:]))}\n"
    )
    assert gh.drained()


def test_evict_refusal_cuts_a_lone_sentence_past_the_cap(monkeypatch, tmp_path, capsys):
    """#12's read fails with a 5,000-character cause: the reply keeps the sentence cut to
    3,970 characters, `...` and the tail, 4,000 in all, and the log has it whole. Mutation:
    drop the cut and return the tail alone when no sentence fits -- the reply names no holder,
    red."""
    cause = "x" * 5000
    gh = Gh().on(
        CHECK_RUNS_READ, _checks(_check("shipmate / apply / dev / stacks/auth", "queued", None))
    )
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD)))
    gh.on(commit_read(OLD), commit(OLD, message(12, "dev", "stacks/auth")))
    gh.on(pull_read(12), SystemExit(f"::error::{cause}"))
    sentence = f"could not tell whether #12 is stacked on this pull request: {cause}"
    with pytest.raises(SystemExit):
        _shipmate.run_annotated(
            lambda: _main(monkeypatch, tmp_path, "evict", gh, EVICT_ENV), refusal_output=True
        )
    refusal = github_outputs(tmp_path / "out")["refusal"]
    assert refusal == (
        "could not tell whether #12 is stacked on this pull request: "
        + "x" * 3910
        + "... the run log has it in full"
    )
    assert len(refusal) == 4000
    assert capsys.readouterr().err == (
        f"::error::{_shipmate.command_data(chr(10).join([refusal[:3973], refusal[3974:]]))}\n"
        f"::error::{sentence}\n"
    )


def test_evict_on_the_default_branch_reads_no_holder(monkeypatch, tmp_path):
    """Nothing is stacked on the default branch, so #12 is read only by the live-run check (the
    double queues one read) and the eviction proceeds. Mutation: drop `_read_stacked`'s
    `head_ref == default_branch` return -- #12, based on `main`, reads stacked and the evict
    refuses, red."""
    gh = Gh().on(
        CHECK_RUNS_READ, _checks(_check("shipmate / apply / dev / stacks/auth", "queued", None))
    )
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD)))
    gh.on(commit_read(OLD), commit(OLD, message(12, "dev", "stacks/auth")))
    quiet(gh, 12).on(REPO_ID_READ, REPO_ID)
    gh.on(dels((AUTH_REF, OLD)), APPLIED)
    env = {**EVICT_ENV, "SHIPMATE_HEAD_REF": "main"}
    assert _main(monkeypatch, tmp_path, "evict", gh, env) == {
        "evicted": json.dumps([{"stack": "stacks/auth", "environment": "dev", "holder": 12}]),
        "refused": "[]",
    }
    assert gh.drained()


def test_evict_releases_an_unknown_holder_and_a_closed_one_based_on_this_branch():
    """An unknown holder is never read; a closed holder will not merge after this one.
    Mutation: drop `_chain`'s `state != "open"` return -- #12 refuses as stacked."""
    gh = Gh().on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD), (DNS_REF, OTHER)))
    gh.on(commit_read(OLD), commit(OLD, message(12, "dev", "stacks/auth")))
    gh.on(commit_read(OTHER), commit(OTHER, "garbage"))
    quiet(gh.on(pull_read(12), pull("feat-a", "closed")), 12).on(REPO_ID_READ, REPO_ID)
    gh.on(dels((AUTH_REF, OLD), (DNS_REF, OTHER)), APPLIED)
    stacks = {"stacks/auth", "stacks/dns"}
    assert cl.evict(REPO, "dev", PR, stacks, "feat-a", "main", run=gh) == (
        [lock(AUTH_REF, OLD, pr=12), unknown(DNS_REF, OTHER)],
        [],
    )
    assert gh.drained()


def test_evict_retries_a_transient_holder_read(sleeps):
    """The evict check fails closed, so a transient failure is retried before it refuses.
    Mutation: read with `retry=False` -- a `could not tell` refusal."""
    gh = Gh().on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD)))
    gh.on(commit_read(OLD), commit(OLD, message(12, "dev", "stacks/auth")))
    quiet(gh.on(pull_read(12), BAD_GATEWAY, pull("main")), 12).on(REPO_ID_READ, REPO_ID)
    gh.on(dels((AUTH_REF, OLD)), APPLIED)
    assert cl.evict(REPO, "dev", PR, {"stacks/auth"}, "feat-a", "main", run=gh) == (
        [lock(AUTH_REF, OLD, pr=12)],
        [],
    )
    assert (gh.drained(), sleeps) == (True, [2])


def _evict_auth(holder=12, listed=None):
    """A double reading auth's pending check, or `listed`, and `holder`'s lock on it, not
    stacked."""
    gh = Gh().on(CHECK_RUNS_READ, listed or _checks(AUTH_QUEUED))
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD)))
    gh.on(commit_read(OLD), commit(OLD, message(holder, "dev", "stacks/auth")))
    return gh.on(pull_read(holder), pull("main"))


def _dispatched(id_, title, status="in_progress", login="kp"):
    return {
        "id": id_,
        "display_title": title,
        "event": "workflow_dispatch",
        "status": status,
        "actor": {"login": login},
    }


def _refused(monkeypatch, tmp_path, gh):
    """Run `cell-lock evict`, expecting a refusal that writes no output; returns its code."""
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, tmp_path, "evict", gh, EVICT_ENV)
    assert github_outputs(tmp_path / "out") == {}
    assert gh.drained()
    return exc.value.code


_LIVE = (
    "::error::no cell lock in dev was released: a holder's run may still apply, or the check "
    "could not tell. Wait for each run below to end, then comment again."
)
_URL = f"https://github.com/{REPO}/actions/runs"


def test_evict_refuses_a_holders_live_apply_run_and_an_unparseable_dispatch_run(
    monkeypatch, tmp_path
):
    """A human's `apply` titled for #12 and a dispatch run whose title does not parse each
    refuse, retryable (no `blocked`), naming the run; nothing is deleted (the double queues no
    delete). The title's `12` is a string compared as an int.

    Mutations: drop the `if lines` refusal -- the delete is an unexpected call; drop the
    unparseable-title line -- the refusal differs."""
    gh = _evict_auth()
    for status in STATUSES:
        if status != "waiting":
            gh.on(dispatch_listing(status), NO_RUNS)
    rows = [
        _dispatched(31, f"shipmate · apply pr=12 ref={OLD} comment=5", "waiting"),
        _dispatched(32, "nightly"),
    ]
    gh.on(dispatch_listing("waiting"), json.dumps({"workflow_runs": rows}))
    gh.on(merge_read(12), merge_answer(12))
    assert _refused(monkeypatch, tmp_path, gh) == (
        f"{_LIVE}\n#12 has a live `apply` run: {_URL}/31\n"
        f"a live run whose title is not a shipmate title may be a holder's: {_URL}/32"
    )


def test_a_live_run_refusal_past_the_cap_keeps_the_header_and_the_lines_that_fit(
    monkeypatch, tmp_path, capsys
):
    """Sixty unparseable live dispatch runs, #1001..#1060: the reply keeps the header and 33
    lines, then `and 27 more line(s); ...`, within `REASON_CAP`, and the log names all sixty.
    Mutation: join the header and lines with no `_refusal` -- the output is cut mid-line at
    `REASON_CAP`, red."""
    gh = _evict_auth()
    for status in STATUSES:
        if status != "queued":
            gh.on(dispatch_listing(status), NO_RUNS)
    rows = [_dispatched(i, "nightly", "queued") for i in range(1001, 1061)]
    gh.on(dispatch_listing("queued"), json.dumps({"workflow_runs": rows}))
    gh.on(merge_read(12), merge_answer(12))
    header = _LIVE.removeprefix("::error::")
    lines = [
        f"a live run whose title is not a shipmate title may be a holder's: {_URL}/{i}"
        for i in range(1001, 1061)
    ]
    tail = "and 27 more line(s); the run log names every one"
    with pytest.raises(SystemExit):
        _shipmate.run_annotated(
            lambda: _main(monkeypatch, tmp_path, "evict", gh, EVICT_ENV), refusal_output=True
        )
    assert github_outputs(tmp_path / "out") == {"refusal": " ".join([header, *lines[:33], tail])}
    assert capsys.readouterr().err == (
        f"::error::{_shipmate.command_data(chr(10).join([header, *lines[:33], tail]))}\n"
        f"::error::{_shipmate.command_data(chr(10).join(lines[33:]))}\n"
    )
    assert gh.drained()


def jobs_listing(run_id):
    return [
        "gh",
        "api",
        f"repos/{REPO}/actions/runs/{run_id}/jobs?filter=latest&per_page=100&page=1",
    ]


def deploy_jobs(caller="shipmate / deploy", attempt=1, total=None, **statuses):
    """A deploy run's jobs listing on `attempt`, `{job name after "<caller> / ": status}`,
    advertising `total` jobs (default: as many as it holds)."""
    jobs = [
        {
            "id": 500 + i,
            "name": f"{caller} / {name}",
            "status": s,
            "conclusion": "success" if s == "completed" else None,
            "run_attempt": attempt,
        }
        for i, (name, s) in enumerate(statuses.items())
    ]
    return json.dumps({"total_count": len(jobs) if total is None else total, "jobs": jobs})


#: A deploy run whose env-levels and `summary` have ended while two `warm` legs run.
WARMING = {
    "detect": "completed",
    "warm / stacks/app": "in_progress",
    "warm / tools": "queued",
    "waves / L0-W0 / dev / stacks/app / apply": "completed",
    "waves / L0-W0 / dev / stacks/app / save": "completed",
    "summary": "completed",
}


def _merged_holder_with_one_deploy_run():
    gh = _evict_auth()
    for status in STATUSES:
        gh.on(dispatch_listing(status), NO_RUNS)
    gh.on(merge_read(12), merge_answer(12, True, MERGE))
    rows = [{"id": 42, "status": "queued", "run_attempt": 1}]
    return gh.on(push_listing(MERGE), json.dumps({"workflow_runs": rows}))


def test_evict_refuses_a_merged_holders_live_deploy_run(monkeypatch, tmp_path):
    """Mutations: skip a merged holder (`if not merged` for `if True`) -- the push listing is
    never read and the delete is an unexpected call; keep a run listed `completed` (in
    `live_push_runs`) -- the refusal names run 41 too."""
    gh = _evict_auth()
    for status in STATUSES:
        gh.on(dispatch_listing(status), NO_RUNS)
    gh.on(merge_read(12), merge_answer(12, True, MERGE))
    rows = [{"id": 41, "status": "completed"}, {"id": 42, "status": "queued", "run_attempt": 1}]
    gh.on(push_listing(MERGE), json.dumps({"workflow_runs": rows}))
    gh.on(jobs_listing(42), deploy_jobs(detect="in_progress"))
    assert _refused(monkeypatch, tmp_path, gh) == f"{_LIVE}\n#12's deploy run is live: {_URL}/42"


def test_evict_proceeds_past_a_deploy_run_only_warming(monkeypatch, tmp_path):
    """`warm` applies nothing, so a deploy run whose other jobs have all completed does not hold
    the eviction. Mutation: count a `warm` leg as live (drop `if not _warm(...)`) -- refused."""
    jobs = deploy_jobs(**WARMING)
    gh = _merged_holder_with_one_deploy_run().on(jobs_listing(42), jobs)
    gh.on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), APPLIED)
    assert _main(monkeypatch, tmp_path, "evict", gh, EVICT_ENV) == {
        "evicted": json.dumps([{"stack": "stacks/auth", "environment": "dev", "holder": 12}]),
        "refused": "[]",
    }
    assert gh.drained()


@pytest.mark.parametrize(
    ("job", "status"),
    [
        pytest.param("detect", "in_progress", id="detect"),
        pytest.param("waves / L0-W0 / dev / stacks/app / apply", "waiting", id="cell"),
        pytest.param("summary", "queued", id="summary"),
        pytest.param("summary", None, id="summary-not-listed"),
    ],
)
def test_evict_refuses_a_deploy_run_with_a_job_besides_warm_unfinished(
    monkeypatch, tmp_path, job, status
):
    """A run with only warm legs left but this one job is live. `summary` not yet listed is
    live too: a job blocked on `needs` may not be listed. Mutations: count every job as warm
    (`_warm` returns True) -- detect and cell pass; drop the `summary` listed-completed clause
    -- summary-not-listed passes."""
    statuses = {**WARMING, job: status}
    if status is None:
        del statuses[job]
    gh = _merged_holder_with_one_deploy_run().on(jobs_listing(42), deploy_jobs(**statuses))
    assert _refused(monkeypatch, tmp_path, gh) == f"{_LIVE}\n#12's deploy run is live: {_URL}/42"


@pytest.mark.parametrize(
    "name",
    ["shipmate / deploy-eu / waves / L0-W0 / dev / stacks/app / apply", "shipmate / extra / warm"],
    ids=["second-caller", "foreign-warm"],
)
def test_evict_refuses_a_deploy_run_with_an_unfinished_job_outside_the_deploy_call(
    monkeypatch, tmp_path, name
):
    """The standard `summary` has ended and only `warm` legs of the `deploy` call run, but
    another job of the run, such as a second caller of `deploy.yml`, has not ended and may still
    apply. Only the `deploy` call's `warm` legs are exempt.

    Mutations: read the unfinished clause over the `deploy` call's jobs only -- both cases
    proceed; exempt any job whose last segment is `warm` -- foreign-warm proceeds."""
    jobs = json.loads(deploy_jobs(**WARMING))
    jobs["jobs"].append(
        {"id": 1, "name": name, "status": "in_progress", "conclusion": None, "run_attempt": 1}
    )
    jobs["total_count"] += 1
    gh = _merged_holder_with_one_deploy_run().on(jobs_listing(42), json.dumps(jobs))
    assert _refused(monkeypatch, tmp_path, gh) == f"{_LIVE}\n#12's deploy run is live: {_URL}/42"


@pytest.mark.parametrize("caller", ["deploy", "other / deploy"], ids=["pre-entry", "other"])
def test_evict_refuses_a_deploy_run_of_another_job_shape_with_every_job_ended(
    monkeypatch, tmp_path, caller
):
    """Every job has ended, its `summary` included, but none is the entry job's `deploy` call, so
    no ended `shipmate / deploy / summary` is read and the run stays live. Mutation: match any
    job named `... / summary` in the summary clause -- both cases proceed."""
    jobs = deploy_jobs(caller, **{name: "completed" for name in WARMING})
    gh = _merged_holder_with_one_deploy_run().on(jobs_listing(42), jobs)
    assert _refused(monkeypatch, tmp_path, gh) == f"{_LIVE}\n#12's deploy run is live: {_URL}/42"


@pytest.mark.parametrize("job", ["waves / L0-W0 / dev / stacks/app / apply", "summary"])
def test_evict_proceeds_past_a_deploy_job_cancelled_before_a_runner(monkeypatch, tmp_path, job):
    """A job cancelled before a runner picked it up stays listed `queued` `cancelled` with
    runner 0 (sample run 46268829353) and has ended. Mutations: read the non-`warm` clause of
    `_deploying` by `j["status"] != "completed"` -- both rows are refused; read the `summary`
    clause by `j["status"] == "completed"` -- the summary row is refused."""
    jobs = json.loads(deploy_jobs(**WARMING))
    for j in jobs["jobs"]:
        if j["name"] == f"shipmate / deploy / {job}":
            j.update(status="queued", conclusion="cancelled", runner_id=0)
    gh = _merged_holder_with_one_deploy_run().on(jobs_listing(42), json.dumps(jobs))
    gh.on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), APPLIED)
    assert _main(monkeypatch, tmp_path, "evict", gh, EVICT_ENV) == {
        "evicted": json.dumps([{"stack": "stacks/auth", "environment": "dev", "holder": 12}]),
        "refused": "[]",
    }
    assert gh.drained()


def test_evict_proceeds_past_a_deploy_run_whose_jobs_completed_with_no_conclusion(
    monkeypatch, tmp_path
):
    """`completed` alone ends a job. Mutation: read `ag.concluded(j) is None` in
    `_deploying`'s non-`warm` clause -- refused, red."""
    jobs = json.loads(deploy_jobs(**WARMING))
    for j in jobs["jobs"]:
        if j["status"] == "completed":
            j["conclusion"] = None
    gh = _merged_holder_with_one_deploy_run().on(jobs_listing(42), json.dumps(jobs))
    gh.on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), APPLIED)
    assert _main(monkeypatch, tmp_path, "evict", gh, EVICT_ENV) == {
        "evicted": json.dumps([{"stack": "stacks/auth", "environment": "dev", "holder": 12}]),
        "refused": "[]",
    }
    assert gh.drained()


@pytest.mark.parametrize(
    "caller", ["deploy", "shipmate / Deploy", "other / deploy"], ids=["pre-entry", "case", "other"]
)
def test_evict_refuses_a_deploy_run_of_another_job_shape(monkeypatch, tmp_path, caller):
    """A deploy run created before the entry point names its jobs `deploy / ...`: no row is the
    entry job's `deploy` call, so no ended `summary` is read and the run stays live while
    `live_push_runs` lists it, which drops completed runs (pinned by
    `test_evict_refuses_a_merged_holders_live_deploy_run`). Mutation: revert `_deploying` to
    `partition(" / ")[2]` -- pre-entry proceeds, red."""
    jobs = deploy_jobs(caller, **WARMING)
    gh = _merged_holder_with_one_deploy_run().on(jobs_listing(42), jobs)
    assert _refused(monkeypatch, tmp_path, gh) == f"{_LIVE}\n#12's deploy run is live: {_URL}/42"


def test_evict_proceeds_past_a_completed_deploy_run_without_reading_its_jobs(monkeypatch, tmp_path):
    """A completed run, of whatever job shape, is not listed live, so its jobs are not read.
    Mutation: keep a run listed `completed` in `live_push_runs` -- its jobs read is an
    unexpected call, red."""
    gh = _evict_auth()
    for status in STATUSES:
        gh.on(dispatch_listing(status), NO_RUNS)
    gh.on(merge_read(12), merge_answer(12, True, MERGE))
    gh.on(push_listing(MERGE), json.dumps({"workflow_runs": [{"id": 41, "status": "completed"}]}))
    gh.on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), APPLIED)
    assert _main(monkeypatch, tmp_path, "evict", gh, EVICT_ENV) == {
        "evicted": json.dumps([{"stack": "stacks/auth", "environment": "dev", "holder": 12}]),
        "refused": "[]",
    }
    assert gh.drained()


def test_evict_refuses_a_deploy_run_with_a_job_of_another_attempt(monkeypatch, tmp_path):
    """The run is on attempt 2, and its listing still holds an attempt-1 job, so a re-run's
    jobs may not all be listed. Mutation: drop the `run_attempt` clause -- the delete is an
    unexpected call."""
    gh = _evict_auth()
    for status in STATUSES:
        gh.on(dispatch_listing(status), NO_RUNS)
    gh.on(merge_read(12), merge_answer(12, True, MERGE))
    rows = [{"id": 42, "status": "in_progress", "run_attempt": 2}]
    gh.on(push_listing(MERGE), json.dumps({"workflow_runs": rows}))
    jobs = json.loads(deploy_jobs(attempt=2, **WARMING))["jobs"]
    jobs[0]["run_attempt"] = 1
    gh.on(jobs_listing(42), json.dumps({"total_count": len(jobs), "jobs": jobs}))
    assert _refused(monkeypatch, tmp_path, gh) == f"{_LIVE}\n#12's deploy run is live: {_URL}/42"


def test_evict_refuses_a_deploy_run_that_lists_no_job_yet(monkeypatch, tmp_path):
    """Mutation: read an empty jobs listing as idle (drop the `if not jobs` return) -- the
    refusal names the run live instead."""
    gh = _merged_holder_with_one_deploy_run().on(
        jobs_listing(42), json.dumps({"total_count": 0, "jobs": []})
    )
    assert _refused(monkeypatch, tmp_path, gh) == (
        f"{_LIVE}\n#12's deploy run {_URL}/42 has not started"
    )


def test_evict_refuses_a_deploy_run_whose_jobs_listing_is_short(monkeypatch, tmp_path):
    """Every listed job has ended, its `summary` included, but the listing counts one more,
    which may be a job still applying: the run reads live. Mutation: list the deploy run's jobs
    without `counted` in `_deploy_line` -- the eviction proceeds."""
    done = {name: "completed" for name in WARMING}
    jobs = deploy_jobs(total=len(done) + 1, **done)
    gh = _merged_holder_with_one_deploy_run().on(jobs_listing(42), jobs)
    assert _refused(monkeypatch, tmp_path, gh) == (
        f"{_LIVE}\ncould not list the jobs of #12's deploy run {_URL}/42"
    )


def test_evict_refuses_a_deploy_run_whose_jobs_it_cannot_list(monkeypatch, tmp_path):
    """Mutation: read a failed jobs listing as empty (`listed_jobs` returns `[]`) -- the
    refusal says the run has not started."""
    gh = _merged_holder_with_one_deploy_run().on(jobs_listing(42), FAIL)
    assert _refused(monkeypatch, tmp_path, gh) == (
        f"{_LIVE}\ncould not list the jobs of #12's deploy run {_URL}/42"
    )


def test_evict_reads_locks_then_dispatch_runs_then_the_holder_then_its_push_runs(
    monkeypatch, tmp_path
):
    """The whole read order, then the delete: a run dispatched after the lock read re-enters
    the lock under a new sha, and a holder read after the dispatch listings sees a merge they
    missed. Mutations: read the holders before the dispatch listings -- red; delete before the
    live-run check -- red."""
    gh = _evict_auth()
    for status in STATUSES:
        gh.on(dispatch_listing(status), NO_RUNS)
    gh.on(merge_read(12), merge_answer(12, True, MERGE)).on(push_listing(MERGE), NO_RUNS)
    gh.on(REPO_ID_READ, REPO_ID).on(dels((AUTH_REF, OLD)), APPLIED)
    _main(monkeypatch, tmp_path, "evict", gh, EVICT_ENV)
    assert gh.log == [
        CHECK_RUNS_READ,
        listing("shipmate/locks/dev/"),
        commit_read(OLD),
        pull_read(12),
        *[dispatch_listing(status) for status in STATUSES],
        [
            "gh",
            "api",
            "graphql",
            "-f",
            (
                "query=query($owner: String!, $name: String!) { repository(owner: $owner, "
                "name: $name) { p12: pullRequest(number: 12) { number merged headRefOid "
                "mergeCommit { oid } } } }"
            ),
            "-f",
            "owner=acme",
            "-f",
            "name=infra",
        ],
        push_listing(MERGE),
        REPO_ID_READ,
        dels((AUTH_REF, OLD)),
    ]
    assert gh.drained()


@pytest.mark.parametrize(
    ("setup", "refusal"),
    [
        pytest.param(
            lambda gh: gh.on(dispatch_listing("pending"), FAIL).on(
                merge_read(12), merge_answer(12)
            ),
            f"{_LIVE}\ncould not list the live runs of shipmate.yml",
            id="dispatch-listing",
        ),
        pytest.param(
            lambda gh: gh.on(dispatch_listing("pending"), NO_RUNS).on(merge_read(12), PARTIAL_READ),
            f"{_LIVE}\ncould not tell whether #12 has merged: could not read the merge state of "
            f"pull request(s) #12 (command failed (1): {' '.join(merge_read(12))} | gh: Could not "
            "resolve to a PullRequest with the number of 999999.)",
            id="holder-read",
        ),
        pytest.param(
            lambda gh: gh.on(dispatch_listing("pending"), NO_RUNS).on(
                merge_read(12), '{"data": {"repository": {}}}'
            ),
            f"{_LIVE}\ncould not tell whether #12 has merged: could not read the merge state of "
            "pull request(s) #12 (no answer for #12)",
            id="holder-no-alias",
        ),
        pytest.param(
            lambda gh: gh.on(dispatch_listing("pending"), NO_RUNS).on(
                merge_read(12), merge_answer(12, True)
            ),
            f"{_LIVE}\n#12 merged, but its merge commit reads None, so its deploy run is unknown",
            id="null-merge-sha",
        ),
        pytest.param(
            lambda gh: (
                gh.on(dispatch_listing("pending"), NO_RUNS)
                .on(merge_read(12), merge_answer(12, True, MERGE))
                .on(push_listing(MERGE), FAIL)
            ),
            f"{_LIVE}\ncould not list the deploy runs of #12's merge commit {MERGE}",
            id="push-listing",
        ),
    ],
)
def test_evict_refuses_what_it_cannot_read(monkeypatch, tmp_path, setup, refusal):
    """Each unknown refuses, retryable, and nothing is deleted. holder-read is gh 2.93.0's raw
    exit-1 stderr on a partial read; holder-no-alias the same refusal on a zero exit, synthetic.
    Mutations: ignore the dispatch listings' `complete` -- red (dispatch-listing); read `merged`
    as `mergeCommit is not None` -- null-merge-sha reads unmerged and the delete is an unexpected
    call; drop the `is_head_sha` check -- the push listing of `None` is an unexpected call
    (null-merge-sha); ignore the push listing's `complete` -- red (push-listing)."""
    gh = _evict_auth()
    for status in STATUSES:
        if status != "pending":
            gh.on(dispatch_listing(status), NO_RUNS)
    setup(gh)
    assert _refused(monkeypatch, tmp_path, gh) == refusal


def test_evict_of_an_unknown_holder_only_lists_no_runs():
    """An unknown holder keeps the rule without a live-run check: the double queues no listing.
    Mutation: run `_refuse_live_runs` whenever a lock is evicted (`if locks`) -- the listing is
    an unexpected call."""
    gh = Gh().on(listing("shipmate/locks/dev/"), refs((DNS_REF, OTHER)))
    gh.on(commit_read(OTHER), commit(OTHER, "garbage")).on(REPO_ID_READ, REPO_ID)
    gh.on(dels((DNS_REF, OTHER)), APPLIED)
    got = cl.evict(REPO, "dev", PR, {"stacks/dns"}, "feat-a", "main", run=gh)
    assert got == ([unknown(DNS_REF, OTHER)], [])
    assert gh.drained()


def test_evict_lists_shipmate_yml_whatever_workflow_the_comment_ran_in(monkeypatch, tmp_path):
    """Dispatches and merge deploys run in `shipmate.yml`, not in the comment's workflow.
    Mutation: list the file `GITHUB_WORKFLOW_REF` names in `holder_dispatch_runs` -- the
    `comment.yml` listing is an unexpected call."""
    gh = quiet(_evict_auth(), 12).on(REPO_ID_READ, REPO_ID)
    gh.on(dels((AUTH_REF, OLD)), APPLIED)
    env = {**EVICT_ENV, "GITHUB_WORKFLOW_REF": f"{REPO}/.github/workflows/comment.yml@main"}
    assert _main(monkeypatch, tmp_path, "evict", gh, env) == {
        "evicted": json.dumps([{"stack": "stacks/auth", "environment": "dev", "holder": 12}]),
        "refused": "[]",
    }
    assert gh.drained()


def test_evict_names_every_refusal_line_across_holders(monkeypatch, tmp_path):
    """#12's live apply run and #9's failed read are both named. Mutation: `lines =` for
    `lines +=` in `_refuse_live_runs`' holder loop -- #12's line is lost."""
    gh = _evict_three(*_THREE_PENDING)
    gh.on(pull_read(12), pull("main")).on(pull_read(9), pull("main"))
    for status in STATUSES:
        if status != "queued":
            gh.on(dispatch_listing(status), NO_RUNS)
    rows = [_dispatched(31, f"shipmate · auto pr=12 ref={OLD} comment=")]
    gh.on(dispatch_listing("queued"), json.dumps({"workflow_runs": rows}))
    gh.on(
        merge_read(9), SystemExit("::error::command failed (1): gh api\ngh: Not Found (HTTP 404)")
    )
    gh.on(merge_read(12), merge_answer(12))
    assert _refused(monkeypatch, tmp_path, gh) == (
        f"{_LIVE}\n#12 has a live `auto` run: {_URL}/31\n"
        "could not tell whether #9 has merged: could not read the merge state of pull request(s) "
        "#9 (command failed (1): gh api | gh: Not Found (HTTP 404))"
    )


# --- verify --------------------------------------------------------------------------------------

BASE = "f" * 40
RUN = "4242"
PULL_READ = ["gh", "api", f"repos/{REPO}/pulls/{PR}"]
AUTOPLANS_READ = autoplans_read(REPO, HEAD)
DIGEST = "e" * 64
#: The record's `base` for base branch `main`: the first 8 hex of sha256(b"main"), computed once
#: off the tree.
BASE_DIGEST = "0d6e4079"
#: The wave row's plan run and digest, and the base tip detect read: a commanded wave's inputs.
COMMANDED = {"SHIPMATE_BASE_SHA": BASE, "SHIPMATE_PLAN_RUN_ID": RUN, "SHIPMATE_PLAN_SHA256": DIGEST}
AUTO = {**COMMANDED, "SHIPMATE_AUTO": "true", "SHIPMATE_PROVENANCE_RUN": RUN}
COMMENT = "comment `shipmate apply` on the pull request"
RETRY = f"push, or {COMMENT}"
WHERE = "apply aborted for `dev` / `stacks/auth`:"


TIP_READ = ["gh", "api", f"repos/{REPO}/git/ref/heads/main"]
_AUTH_NAME_QUERY = "&check_name=shipmate%20%2F%20apply%20%2F%20dev%20%2F%20stacks%2Fauth"
RECORD_READ = [
    "gh",
    "api",
    f"repos/{REPO}/commits/{HEAD}/check-runs?filter=all&app_id=99{_AUTH_NAME_QUERY}&per_page=100&page=1",
]
UNCOUNTED_RECORD_READ = [
    "gh",
    "api",
    "--paginate",
    f"repos/{REPO}/commits/{HEAD}/check-runs?filter=all&per_page=100{_AUTH_NAME_QUERY}",
    "--jq",
    ".check_runs[]",
]


def _pull(state="open", head=HEAD, draft=False):
    """A pull request whose `base.sha` is stale: probed on a sample pull request, it kept the
    old tip for 20 s and more after a push to the base, so the check reads the branch ref."""
    return json.dumps(
        {
            "state": state,
            "draft": draft,
            "head": {"sha": head},
            "base": {"sha": "9" * 40, "ref": "main"},
        }
    )


def _autoplans(*ids, **keys):
    """The listing's lines: one autoplan of `HEAD` by `k3np` per id, with `keys` over each."""
    return "\n".join(json.dumps(listed_autoplan(int(i), HEAD, **keys)) for i in ids)


#: The jobs read `apply-gate._routed` makes of listed autoplan `RUN`, answered as a run that
#: planned: every candidate's jobs are read once for its route.
RUN_JOBS = (jobs_listing(RUN), plan_jobs(int(RUN)))


PERMISSION_READ = ["gh", "api", f"repos/{REPO}/collaborators/k3np/permission"]
PLANS_READ = [
    "gh",
    "api",
    f"{RUNS}?event=workflow_dispatch&created=%3E%3D2026-11-15T22%3A47%3A48Z&per_page=100&page=1",
]


def _plans(*runs):
    """The `shipmate plan` listing's page holding `runs`."""
    return json.dumps({"total_count": len(runs), "workflow_runs": list(runs)})


def _tip(sha=BASE):
    return json.dumps({"ref": "refs/heads/main", "object": {"sha": sha, "type": "commit"}})


def _record(
    plan_run,
    run_id=1,
    action="synchronize",
    plan_sha256=DIGEST,
    behind=False,
    draft=False,
    base=BASE_DIGEST,
):
    """The newest apply check of `dev` / `stacks/auth`, recording a plan on base branch `main`
    unless `base` says otherwise; `base=None` records none."""
    record = {"plan_run": plan_run} | ({} if action is None else {"action": action})
    record |= {} if base is None else {"base": base}
    record |= {} if plan_sha256 is None else {"plan_sha256": plan_sha256}
    record |= {"behind": True} if behind else {}
    record |= {"draft": True} if draft else {}
    return {
        **_check("shipmate / apply / dev / stacks/auth", "queued", None, run_id=run_id),
        "external_id": json.dumps(record),
    }


def _records(*plan_runs, action="synchronize", draft=False):
    return _checks(*(_record(r, i, action, draft=draft) for i, r in enumerate(plan_runs, 1)))


def _held():
    """A double answering the lock read with our pull request's lock."""
    gh = Gh().on(ref_read(AUTH_REF), refs((AUTH_REF, OLD)))
    return gh.on(commit_read(OLD), commit(OLD, message(PR, "dev", "stacks/auth")))


def _verify(monkeypatch, tmp_path, gh, env=None):
    base = {"SHIPMATE_ENV": "dev", "STACK": "stacks/auth", "SHIPMATE_AUTO": "false", **COMMANDED}
    return _main(monkeypatch, tmp_path, "verify", gh, {**base, **(env or {})})


def _verify_refusal(monkeypatch, tmp_path, gh, env=None):
    with pytest.raises(SystemExit) as exc:
        _verify(monkeypatch, tmp_path, gh, env)
    assert gh.drained()
    return exc.value.code


def test_verify_passes_a_cell_our_pull_request_holds_at_the_head(monkeypatch, tmp_path):
    """Outside the auto form the base tip and the cell's record are read, and nothing else (the
    strict double refuses an extra read). Mutation: refuse when the holder is our pull request
    (`held.pr != pr` for `==`). Mutation: return before the pull request read (its queued answer
    is left unconsumed)."""
    gh = _held().on(PULL_READ, _pull()).on(TIP_READ, _tip()).on(RECORD_READ, _records(RUN))
    assert _verify(monkeypatch, tmp_path, gh) == {}
    assert gh.drained()


@pytest.mark.parametrize(
    ("listed", "msg", "holder"),
    [
        pytest.param("[]", None, "the cell is not locked", id="absent"),
        pytest.param(
            refs((AUTH_REF, OLD)),
            message(12, "dev", "stacks/auth"),
            "it is locked by #12",
            id="other",
        ),
        pytest.param(
            refs((AUTH_REF, OLD)), "garbage", "it is locked by an unknown holder", id="unknown"
        ),
    ],
)
def test_verify_refuses_a_cell_our_pull_request_does_not_hold(
    monkeypatch, tmp_path, listed, msg, holder
):
    """Mutations: pass when the ref is absent (`held is None or held.pr == pr`: absent passes);
    pass any lock with a holder (`held.pr is not None`: other passes); pass an unknown holder
    (`held.pr in (pr, None)`: unknown passes)."""
    gh = Gh().on(ref_read(AUTH_REF), listed)
    if msg is not None:
        gh.on(commit_read(OLD), commit(OLD, msg))
    assert _verify_refusal(monkeypatch, tmp_path, gh) == (
        f"::error::{WHERE} pull request #7 no longer holds its "
        f"cell lock ({holder}); comment `shipmate apply` again to lock it or name its holder"
    )


@pytest.mark.parametrize(
    ("commit_answer", "why"),
    [
        pytest.param(FAIL, "command failed (1): gh api", id="read-fails"),
        *[
            pytest.param(SystemExit(code), "read failed", id=f"read-exits-{code}")
            for code in (None, 1)
        ],
        pytest.param("{}", "KeyError('committer')", id="malformed"),
    ],
)
def test_verify_refuses_a_lock_it_cannot_read(monkeypatch, tmp_path, commit_answer, why):
    """Mutations: re-raise the read's `SystemExit` unchanged in `_confirm` (read-fails loses the
    cell); pass the deploy retry everywhere (`_confirm`'s default, every case ends without
    `RETRY`); `str(exc.code)` for the `why` (read-fails keeps `::error::`, read-exits-* print
    `(None)` and `(1)`); drop `LookupError` from `_confirm`'s second `except` (malformed escapes
    as a `KeyError`)."""
    gh = Gh().on(ref_read(AUTH_REF), refs((AUTH_REF, OLD))).on(commit_read(OLD), commit_answer)
    assert _verify_refusal(monkeypatch, tmp_path, gh) == (
        f"::error::{WHERE} could not confirm pull request #7 holds its cell lock ({why}); {RETRY}"
    )


@pytest.mark.parametrize(
    ("pull", "refusal"),
    [
        pytest.param(
            _pull(head=OTHER),
            f"pull request #7 is at {OTHER}, not at {HEAD}, the head this apply was requested "
            f"for; {RETRY}",
            id="head-moved",
        ),
        pytest.param(
            _pull(state="closed"), "pull request #7 is closed; nothing applies", id="closed"
        ),
    ],
)
def test_verify_refuses_a_pull_request_not_open_at_the_head(monkeypatch, tmp_path, pull, refusal):
    """Mutation: drop the head comparison (head-moved passes). Mutation: drop the state
    comparison (closed passes)."""
    gh = _held().on(PULL_READ, pull)
    assert _verify_refusal(monkeypatch, tmp_path, gh) == f"::error::{WHERE} {refusal}"


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        pytest.param(FAIL, "command failed (1): gh api", id="read-fails"),
        pytest.param(json.dumps({"state": "open"}), "KeyError('head')", id="malformed"),
    ],
)
def test_verify_refuses_a_pull_request_it_cannot_read(monkeypatch, tmp_path, answer, why):
    """Mutation: answer a failed pull request read as open at the head (`except SystemExit:
    return pull, "open", head` around `gh_json` in `_verify_pull`; read-fails passes).
    Mutation: read the fields with `.get`, defaulting the head to `head` (malformed passes)."""
    gh = _held().on(PULL_READ, answer)
    assert _verify_refusal(monkeypatch, tmp_path, gh) == (
        f"::error::{WHERE} could not confirm pull request #7 is open at {HEAD} ({why}); {RETRY}"
    )


@pytest.mark.parametrize("action", ["opened", "ready_for_review"])
def test_verify_auto_passes_a_plan_the_ready_click_or_opening_started(
    monkeypatch, tmp_path, action
):
    """Mutation: drop `ready_for_review` from `AUTO_ACTIONS` (the ready row refuses). Mutation:
    drop `opened` (the opened row refuses)."""
    gh = (
        _held()
        .on(PULL_READ, _pull())
        .on(TIP_READ, _tip())
        .on(AUTOPLANS_READ, _autoplans(RUN))
        .on(*RUN_JOBS)
    )
    gh.on(RECORD_READ, _records(RUN, action=action)).on(PLANS_READ, _plans())
    gh.on(PERMISSION_READ, json.dumps({"permission": "write"}))
    assert _verify(monkeypatch, tmp_path, gh, AUTO) == {}
    assert gh.drained()


def test_verify_auto_passes_the_newest_autoplan_at_the_detected_base(monkeypatch, tmp_path):
    """The record check reads the newest record per name: an older check run recording another
    plan run is outvoted. Mutation: route `SHIPMATE_AUTO` `true` like `false` (the listing and
    check-run reads are left unconsumed). Mutation: read the record with no `name` (an
    unexpected call)."""
    gh = (
        _held()
        .on(PULL_READ, _pull())
        .on(TIP_READ, _tip())
        .on(AUTOPLANS_READ, _autoplans(RUN))
        .on(*RUN_JOBS)
    )
    gh.on(RECORD_READ, _records("1", RUN)).on(PLANS_READ, _plans())
    gh.on(PERMISSION_READ, json.dumps({"permission": "write"}))
    assert _verify(monkeypatch, tmp_path, gh, AUTO) == {}
    assert gh.drained()


def _capture(name):
    """`fixtures/jobs-<name>.json`, a raw jobs listing (provenance in `test_apply_gate._ROUTES`)."""
    return (pathlib.Path(__file__).parent / "fixtures" / f"jobs-{name}.json").read_text(
        encoding="utf-8"
    )


def test_verify_auto_passes_under_an_edit_run_whose_route_settles_on_the_second_read(
    monkeypatch, tmp_path, sleeps
):
    """A title edit while the wave waits lists live run 4243 over push run `RUN`: its first jobs
    read holds no `shipmate / plan` row, its second reads it `skipped`, so `RUN` stays the
    plan. Mutation: `ROUTE_READS = 1` (4243 stays undetermined, is the newest autoplan, and
    refuses as newer)."""
    edit = listed_autoplan(4243, HEAD, status="in_progress", conclusion=None, run_attempt=1)
    ended = {"status": "completed", "conclusion": "success", "run_attempt": 1}
    autoplans = _autoplans(RUN, **ended) + "\n" + json.dumps(edit)
    gh = _held().on(PULL_READ, _pull()).on(TIP_READ, _tip()).on(AUTOPLANS_READ, autoplans)
    gh.on(
        jobs_listing(4243),
        _capture("router-edit-first-read-48511574029"),
        _capture("router-edit-48511574029"),
    )
    gh.on(*RUN_JOBS).on(RECORD_READ, _records(RUN)).on(PLANS_READ, _plans())
    gh.on(PERMISSION_READ, json.dumps({"permission": "write"}))
    assert _verify(monkeypatch, tmp_path, gh, AUTO) == {}
    assert gh.drained()
    assert sleeps == [5]


@pytest.mark.parametrize("action", ["reopened", "", None])
def test_verify_auto_refuses_a_plan_no_push_started(monkeypatch, tmp_path, action):
    """A reopen autoplan of the head can become the newest autoplan after detect.

    Mutation: drop the action check from `provenance_reason` (the permission read runs,
    unexpected). Mutation: add `reopened` to `AUTO_ACTIONS` (the reopened row reads the
    permission, unexpected). Mutation: end `_refuse`'s action refusal with `_RETRY` (red)."""
    gh = (
        _held()
        .on(PULL_READ, _pull())
        .on(TIP_READ, _tip())
        .on(AUTOPLANS_READ, _autoplans(RUN))
        .on(*RUN_JOBS)
    )
    gh.on(RECORD_READ, _records(RUN, action=action))
    assert _verify_refusal(monkeypatch, tmp_path, gh, AUTO) == (
        f"::error::{WHERE} the plan records of shipmate / apply / dev / stacks/auth ({action!r}) "
        "name no event action that starts an auto apply (opened, synchronize or ready_for_review); "
        f"{COMMENT}"
    )


@pytest.mark.parametrize("auto", [pytest.param(AUTO, id="auto"), pytest.param({}, id="comment")])
@pytest.mark.parametrize("attempt", ["2", "", "1x", None])
def test_verify_refuses_a_later_run_attempt_before_any_read(monkeypatch, tmp_path, attempt, auto):
    """ "Re-run failed jobs" keeps the first attempt's passed detect, so its actor check never
    runs again, and a re-run's release and completion jobs write no apply check. Mutation: drop
    the attempt refusal (each row reaches the lock read, unexpected). Mutation: refuse only an
    auto apply (`auto and attempt != "1"`; the comment rows reach the lock read). Mutation:
    compare `int(attempt) > 1` (the `""`, `1x` and unset rows raise `ValueError`)."""
    env = {**auto, "GITHUB_RUN_ATTEMPT": attempt}
    assert _verify_refusal(monkeypatch, tmp_path, Gh(), env) == (
        f"::error::{WHERE} an apply is never re-run (run attempt "
        f"{(attempt or '')!r}): comment `shipmate apply`"
    )


def test_verify_passes_the_first_run_attempt(monkeypatch, tmp_path):
    """Mutation: refuse attempt 1 too (`attempt != "0"`; refuses)."""
    gh = _held().on(PULL_READ, _pull()).on(TIP_READ, _tip()).on(RECORD_READ, _records(RUN))
    assert _verify(monkeypatch, tmp_path, gh, {"GITHUB_RUN_ATTEMPT": "1"}) == {}


def test_verify_auto_refuses_a_draft(monkeypatch, tmp_path):
    """A pull request converted to draft while a wave waits is no longer ready to apply.

    Mutation: drop the draft refusal (the base tip read runs, unexpected)."""
    gh = _held().on(PULL_READ, _pull(draft=True))
    assert _verify_refusal(monkeypatch, tmp_path, gh, AUTO) == (
        f"::error::{WHERE} pull request #7 is a draft; mark it ready for review, then comment "
        "`shipmate apply`"
    )


@pytest.mark.parametrize("draft", [None, "false"])
def test_verify_auto_refuses_a_draft_state_that_is_not_a_boolean(monkeypatch, tmp_path, draft):
    """Mutation: `if not isinstance(draft, bool)` dropped from `_draft` (both rows pass on to the
    base tip read, unexpected)."""
    gh = _held().on(PULL_READ, _pull(draft=draft))
    assert _verify_refusal(monkeypatch, tmp_path, gh, AUTO) == (
        f"::error::{WHERE} could not confirm pull request #7 is ready for review "
        f"(ValueError({f'draft is {draft!r}'!r})); {RETRY}"
    )


def test_verify_outside_auto_reads_no_draft_state(monkeypatch, tmp_path):
    """Mutation: return only for a non-draft (`auto == "false" and not pull["draft"]`; the
    draft refuses)."""
    gh = _held().on(PULL_READ, _pull(draft=True)).on(TIP_READ, _tip())
    gh.on(RECORD_READ, _records(RUN))
    assert _verify(monkeypatch, tmp_path, gh) == {}


def _pusher_gh(autoplans, permission=None):
    gh = _held().on(PULL_READ, _pull()).on(TIP_READ, _tip()).on(AUTOPLANS_READ, autoplans)
    gh.on(*RUN_JOBS).on(RECORD_READ, _records(RUN)).on(PLANS_READ, _plans())
    if permission is not None:
        gh.on(PERMISSION_READ, permission)
    return gh


@pytest.mark.parametrize(
    ("autoplans", "permission", "reason"),
    [
        pytest.param(
            _autoplans(RUN),
            json.dumps({"permission": "read"}),
            "not authorized: `shipmate apply` needs write access to this repository, and the "
            "autoplan's actor @k3np's permission is `read`.",
            id="read",
        ),
        pytest.param(
            _autoplans(RUN),
            FAIL,
            "not authorized: could not read the autoplan's actor @k3np's permission on this "
            "repository, so `shipmate apply` was not run. This run's log has the API response; "
            "push again, or a writer comments `shipmate apply`.",
            id="unreadable",
        ),
        pytest.param(
            _autoplans(RUN, triggering_actor={"login": "octocat"}),
            None,
            "not authorized: the autoplan ran as @k3np but was triggered by @octocat, so it was "
            "re-run, and auto authorizes only the push or ready click itself; a writer comments "
            "`shipmate apply`.",
            id="re-run",
        ),
    ],
)
def test_verify_auto_rereads_the_pushers_permission(
    monkeypatch, tmp_path, autoplans, permission, reason
):
    """The wave decides the pusher of the listed autoplan with detect's function and wording.

    Mutation: drop the pusher check from `_verify_auto` (every row passes)."""
    gh = _pusher_gh(autoplans, permission)
    assert _verify_refusal(monkeypatch, tmp_path, gh, AUTO) == f"::error::{WHERE} {reason}"


#: The base-moved refusal, every form's, hand-written.
MOVED = (
    f"::error::{WHERE} the base branch moved from {BASE} to {OTHER} since this apply was "
    "detected; this cell and every later wave and environment level of this run are not "
    "applied. Update the branch from the base and push, then apply again"
)


def test_verify_auto_refuses_a_moved_base(monkeypatch, tmp_path):
    """The tip is the branch ref's; `base.sha` would read stale (`_pull`). Mutation: drop the
    base comparison (the cell passes). Mutation: return `pull["base"]["sha"]` from `base_tip`
    (the stale sha refuses as the moved tip). Mutation: end with `_RETRY`, whose `shipmate
    apply` would refuse at detect over the same base -- red."""
    gh = _held().on(PULL_READ, _pull()).on(TIP_READ, _tip(OTHER))
    assert _verify_refusal(monkeypatch, tmp_path, gh, AUTO) == MOVED


@pytest.mark.parametrize(
    ("autoplans", "newest"),
    [
        pytest.param(
            _autoplans(RUN, "4243"),
            f"plan run {RUN} is not the newest autoplan of the head (run 4243 is)",
            id="newer",
        ),
        pytest.param(
            _autoplans(RUN, "4243", status="completed", conclusion="success", run_attempt=1),
            f"plan run {RUN} is not the newest autoplan of the head (run 4243 is)",
            id="newer-ended",
        ),
        pytest.param(
            _autoplans(),
            f"plan run {RUN} is not listed, and no autoplan run of the head is listed",
            id="none",
        ),
    ],
)
def test_verify_auto_refuses_a_newer_autoplan(monkeypatch, tmp_path, autoplans, newest):
    """Mutation: sort `auto_source`'s listing ascending (newer and newer-ended pass the provenance
    check, and the record read runs, unexpected). Mutation: skip the comparison when nothing is
    listed (`newest is not None and ...`: none passes). Mutation: `deferred` returns True
    (newer-ended's planned jobs read run 4243 past, and the record read runs, unexpected).
    Mutation: swap `plan_run` and `head` in `_refuse`'s `provenance_text` call (newer red)."""
    gh = _held().on(PULL_READ, _pull()).on(TIP_READ, _tip()).on(AUTOPLANS_READ, autoplans)
    if autoplans:
        gh.on(jobs_listing(4243), plan_jobs(4243))
    code = _verify_refusal(monkeypatch, tmp_path, gh, AUTO)
    assert code == f"::error::{WHERE} {newest}; {RETRY}"


#: Ready-for-review run 4243 by its clicker octocat, ended `success`.
_CLICKED = {"login": "octocat"}
_READY = listed_autoplan(
    4243,
    HEAD,
    status="completed",
    conclusion="success",
    run_attempt=1,
    actor=_CLICKED,
    triggering_actor=_CLICKED,
)
CLICKER_READ = ["gh", "api", f"repos/{REPO}/collaborators/octocat/permission"]


def _deferred_gh(records):
    """The reads of a wave whose listing holds push run `RUN`, ended `success`, under ready run
    4243, whose jobs show it deferred, with the cell's check runs `records`."""
    ended = {"status": "completed", "conclusion": "success", "run_attempt": 1}
    autoplans = _autoplans(RUN, **ended) + "\n" + json.dumps(_READY)
    gh = _held().on(PULL_READ, _pull()).on(TIP_READ, _tip()).on(AUTOPLANS_READ, autoplans)
    return gh.on(jobs_listing(4243), deferred_jobs()).on(*RUN_JOBS).on(RECORD_READ, records)


@pytest.mark.parametrize("draft", [False, True], ids=["pushed-ready", "pushed-draft"])
def test_verify_auto_passes_the_push_runs_plan_under_a_ready_run_that_deferred_as_its_clicker(
    monkeypatch, tmp_path, draft
):
    """Ready run 4243 ended `success` and its jobs show it deferred, so push run `RUN`'s plan
    applies, authorized as 4243's clicker: octocat's permission is read, also when the plan's
    record says its push landed on a draft. Mutation: return `(top, top)` from `auto_source`
    (run 4243 refuses as newer). Mutation: keep `newest` in `_verify_auto`'s `pusher_reason`
    call (k3np's permission is read, unexpected). Mutation: pass `newest` as the authorizer to
    `_verify_plan_record` (pushed-draft refuses as draft)."""
    gh = _deferred_gh(_records(RUN, draft=draft)).on(PLANS_READ, _plans())
    gh.on(CLICKER_READ, json.dumps({"permission": "write"}))
    assert _verify(monkeypatch, tmp_path, gh, AUTO) == {}
    assert gh.drained()


def test_verify_auto_refuses_a_draft_origin_plan_no_listed_ready_run_authorizes(
    monkeypatch, tmp_path
):
    """Detect saw the deferring ready run, but the wave's listing holds only push run `RUN`,
    whose record says its push landed on a draft: `auto_source` answers `(RUN, RUN)`, and
    the refusal comes before any newer-plan or permission read (the strict double holds
    neither). Mutation: skip `draft` in `_plan_record` (always `False`; the plans read runs,
    unexpected). Mutation: drop the `draft` cause from `provenance_reason` (the same).
    Mutation: end `_refuse`'s draft refusal with `_RETRY` (red)."""
    gh = (
        _held()
        .on(PULL_READ, _pull())
        .on(TIP_READ, _tip())
        .on(AUTOPLANS_READ, _autoplans(RUN))
        .on(*RUN_JOBS)
    )
    gh.on(RECORD_READ, _records(RUN, draft=True))
    assert _verify_refusal(monkeypatch, tmp_path, gh, AUTO) == (
        f"::error::{WHERE} the plan records of shipmate / apply / dev / stacks/auth say their "
        "plan's push landed on a draft, and no ready-for-review run of the head that deferred to "
        f"plan run {RUN} is listed, so nothing authorizes it; {COMMENT}"
    )


@pytest.mark.parametrize(
    ("keys", "refusal"),
    [
        pytest.param(
            {"event": "workflow_dispatch"},
            f"plan run {RUN} is a `workflow_dispatch` run, not an autoplan",
            id="event",
        ),
        pytest.param(
            {"head_sha": OTHER},
            f"plan run {RUN} planned {OTHER}, not the head {HEAD}",
            id="head",
        ),
        pytest.param(
            {"head_sha": None},
            f"plan run {RUN} planned missing, not the head {HEAD}",
            id="null-head",
        ),
    ],
)
def test_verify_auto_refuses_a_listed_run_the_listing_filter_should_drop(
    monkeypatch, tmp_path, keys, refusal
):
    """The listing's `event=` and `head_sha=` filters are GitHub's, so the listed object is
    checked again, before the record read. Mutation: drop the event check from
    `provenance_reason` (event reads the record, unexpected). Mutation: drop the head check
    (head reads the record, unexpected). Mutation: word `head` as `event` (head red).
    Mutation: render the head sha as given (null-head reads `None`). Mutation: pass another
    sha as `head` to `_verify_auto`'s `_refuse` call (head and null-head red)."""
    gh = _held().on(PULL_READ, _pull()).on(TIP_READ, _tip())
    gh.on(AUTOPLANS_READ, _autoplans(RUN, **keys)).on(*RUN_JOBS)
    code = _verify_refusal(monkeypatch, tmp_path, gh, AUTO)
    assert code == f"::error::{WHERE} {refusal}; {RETRY}"


@pytest.mark.parametrize(
    "records",
    [pytest.param((RUN, "4243"), id="newer-record"), pytest.param((), id="no-record")],
)
def test_verify_auto_refuses_a_cell_planned_by_another_run(monkeypatch, tmp_path, records):
    """Mutation: drop the record comparison (both pass). Mutation: swap `plan_run` and `head`
    in `_refuse`'s `provenance_text` call (both red)."""
    gh = (
        _held()
        .on(PULL_READ, _pull())
        .on(TIP_READ, _tip())
        .on(AUTOPLANS_READ, _autoplans(RUN))
        .on(*RUN_JOBS)
    )
    gh.on(RECORD_READ, _records(*records))
    assert _verify_refusal(monkeypatch, tmp_path, gh, AUTO) == (
        f"::error::{WHERE} the plan records of shipmate / apply / dev / stacks/auth name other "
        f"plan runs than {RUN}; {RETRY}"
    )


@pytest.mark.parametrize(
    ("failing", "what", "why"),
    [
        pytest.param(
            "list",
            f"plan run {RUN} is the newest autoplan of {HEAD}",
            "command failed (1): gh api",
            id="list",
        ),
        pytest.param(
            "check-runs",
            f"the cell's newest plan record names plan run {RUN}",
            f"the check-run listing on {HEAD} is incomplete",
            id="check-runs",
        ),
    ],
)
def test_verify_auto_refuses_a_provenance_it_cannot_read(monkeypatch, tmp_path, failing, what, why):
    """Mutation: answer a failed read with None in `_confirm` (`return None` for the raise;
    list then reads "not listed", check-runs "no plan run")."""
    gh = _held().on(PULL_READ, _pull()).on(TIP_READ, _tip())
    gh.on(AUTOPLANS_READ, FAIL if failing == "list" else _autoplans(RUN))
    if failing == "check-runs":
        gh.on(*RUN_JOBS).on(RECORD_READ, FAIL)
    assert _verify_refusal(monkeypatch, tmp_path, gh, AUTO) == (
        f"::error::{WHERE} could not confirm {what} ({why}); {RETRY}"
    )


def test_verify_refuses_a_short_plan_record_listing(monkeypatch, tmp_path):
    """The counted listing advertises two rows and returns the one recording RUN; the double
    also serves it uncounted. Mutation: list through the uncounted `check_runs` in
    `_plan_record` -- it reads the whole record, the verify passes and raises nothing, red."""
    gh = _held().on(PULL_READ, _pull()).on(TIP_READ, _tip())
    gh.on(RECORD_READ, _checks(_record(RUN), total=2))
    gh.on(UNCOUNTED_RECORD_READ, jsonl(_record(RUN)))
    with pytest.raises(SystemExit) as exc:
        _verify(monkeypatch, tmp_path, gh)
    assert exc.value.code == (
        f"::error::{WHERE} could not confirm the cell's newest plan record names plan run {RUN} "
        f"(the check-run listing on {HEAD} is incomplete); {RETRY}"
    )


def test_verify_refuses_a_newest_record_with_no_app(monkeypatch, tmp_path):
    """The newest row records another plan run and carries no `app`; the older one records
    RUN. Mutation: drop the App id check in `app_check_runs` -- `from_app` drops the newest
    row and the verify passes, red."""
    newest = {k: v for k, v in _record("4243", run_id=2).items() if k != "app"}
    gh = _held().on(PULL_READ, _pull()).on(TIP_READ, _tip())
    gh.on(RECORD_READ, _checks(_record(RUN), newest))
    assert _verify_refusal(monkeypatch, tmp_path, gh) == (
        f"::error::{WHERE} could not confirm the cell's newest plan record names plan run {RUN} "
        f"(the check-run listing on {HEAD} holds a row that is not the shipmate App's or has no "
        f"valid id, name, status or conclusion); {RETRY}"
    )


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        pytest.param(FAIL, "command failed (1): gh api", id="read-fails"),
        pytest.param(
            json.dumps({"ref": "refs/heads/mainline", "object": {"sha": BASE, "type": "commit"}}),
            "refs/heads/mainline is not the commit ref of branch 'main'",
            id="other-ref",
        ),
    ],
)
def test_verify_auto_refuses_a_base_tip_it_cannot_read(monkeypatch, tmp_path, answer, why):
    """Mutation: drop the ref-name check in `base_tip` (other-ref passes)."""
    gh = _held().on(PULL_READ, _pull()).on(TIP_READ, answer)
    assert _verify_refusal(monkeypatch, tmp_path, gh, AUTO) == (
        f"::error::{WHERE} could not confirm the base tip of pull request #7 ({why}); {RETRY}"
    )


@pytest.mark.parametrize(
    "env",
    [
        pytest.param({"SHIPMATE_PROVENANCE_RUN": ""}, id="no-run"),
        pytest.param({"SHIPMATE_BASE_SHA": ""}, id="no-base"),
    ],
)
def test_verify_auto_refuses_without_its_plan_run_or_base_before_any_read(
    monkeypatch, tmp_path, env
):
    """Mutation: drop the `is_run_id(provenance)` check (no-run reaches the lock read).
    Mutation: drop the `is_head_sha(base)` check (no-base reaches the lock read)."""
    got = {**AUTO, **env}
    assert _verify_refusal(monkeypatch, tmp_path, Gh(), got) == (
        f"::error::{WHERE} an auto apply reached the wave without its plan run and base tip "
        f"(got: {got['SHIPMATE_PROVENANCE_RUN']!r}, {got['SHIPMATE_BASE_SHA']!r}); {RETRY}"
    )


@pytest.mark.parametrize(
    ("form", "env"),
    [
        pytest.param({}, {"SHIPMATE_BASE_SHA": ""}, id="commanded-no-base"),
        pytest.param({}, {"SHIPMATE_PLAN_RUN_ID": ""}, id="commanded-no-plan-run"),
        pytest.param({}, {"SHIPMATE_PLAN_SHA256": ""}, id="commanded-no-digest"),
        pytest.param({}, {"SHIPMATE_PLAN_SHA256": "E" * 64}, id="commanded-bad-digest"),
        pytest.param(AUTO, {"SHIPMATE_PLAN_RUN_ID": ""}, id="auto-no-plan-run"),
        pytest.param(AUTO, {"SHIPMATE_PLAN_SHA256": ""}, id="auto-no-digest"),
    ],
)
def test_verify_refuses_without_its_base_plan_run_or_digest_before_any_read(
    monkeypatch, tmp_path, form, env
):
    """Every pre-merge form needs detect's base tip and the wave row's plan run and digest; the
    auto form's own check refuses its empty base first.

    Mutation: skip the check when a value is empty (`if all((base, plan_run, digest)) and not
    ...`) -- the empty rows reach the lock read, red."""
    got = {**COMMANDED, **form, **env}
    assert _verify_refusal(monkeypatch, tmp_path, Gh(), got) == (
        f"::error::{WHERE} the apply reached the wave without its base tip, plan run and "
        f"plan-text digest (got: {got['SHIPMATE_BASE_SHA']!r}, "
        f"{got['SHIPMATE_PLAN_RUN_ID']!r}, {got['SHIPMATE_PLAN_SHA256']!r}); {RETRY}"
    )


def test_verify_refuses_a_commanded_cell_whose_base_moved(monkeypatch, tmp_path):
    """A bare or targeted wave waited on its approval while a base merge, whatever it changed,
    landed: the cell refuses. Also the shape of a lock this run acquired after another pull
    request's deploy released it: that deploy's merge moved the base.

    Mutation: keep the tip comparison `auto`-only -- the cell passes, red."""
    gh = _held().on(PULL_READ, _pull()).on(TIP_READ, _tip(OTHER))
    assert _verify_refusal(monkeypatch, tmp_path, gh) == MOVED


def test_verify_passes_a_commanded_cell_with_one_pull_request_read(monkeypatch, tmp_path):
    """An unmoved tip and an unchanged record pass: one pull request read, then the base tip
    and the record (the strict double counts each answer once).

    Mutation: read the pull request again for the base tip -- an unexpected call, red."""
    gh = _held().on(PULL_READ, _pull()).on(TIP_READ, _tip()).on(RECORD_READ, _records(RUN))
    assert _verify(monkeypatch, tmp_path, gh) == {}
    assert gh.drained()


REPLAN = "comment `shipmate plan`, review, then apply"


@pytest.mark.parametrize(
    ("record", "records", "remedy"),
    [
        pytest.param(
            _record("4243"),
            "plan run 4243",
            "review the plan of run 4243, then comment the same `shipmate apply` command",
            id="other-run",
        ),
        pytest.param(
            _record(RUN, plan_sha256="f" * 64),
            f"plan run {RUN} with another plan-text digest",
            "review its plan, then comment the same `shipmate apply` command",
            id="other-digest",
        ),
        pytest.param(
            _record(RUN, plan_sha256=None),
            f"plan run {RUN} with another plan-text digest",
            REPLAN,
            id="no-digest",
        ),
        pytest.param(
            _record("4243", plan_sha256=None), "plan run 4243", REPLAN, id="other-run-no-digest"
        ),
        pytest.param(_record(None), "no plan run", REPLAN, id="no-run"),
    ],
)
def test_verify_refuses_a_commanded_cell_whose_record_changed(
    monkeypatch, tmp_path, record, records, remedy
):
    """A newer plan republished the cell's check while the wave waited. A record with a run and
    a digest binds the next `shipmate apply`, so its remedy is a review; without either the next
    apply's detect refuses, so it keeps `shipmate plan`.

    Mutation: compare the plan run only -- other-digest and no-digest pass, red.
    Mutation: skip the record check on the commanded forms -- every row passes, red.
    Mutation: swap the other-run and no-run remedies -- other-run and every
    `shipmate plan` row, red.
    Mutation: key the split on the run alone -- no-digest and other-run-no-digest, red.
    Mutation: give the same-run digest row the `shipmate plan` remedy -- other-digest, red.
    Mutation: key the split on the digest alone -- no-run gets a review remedy, red."""
    gh = _held().on(PULL_READ, _pull()).on(TIP_READ, _tip()).on(RECORD_READ, _checks(record))
    assert _verify_refusal(monkeypatch, tmp_path, gh) == (
        f"::error::{WHERE} the cell's newest apply check no longer records plan run {RUN} (it "
        f"records {records}); {remedy}"
    )


def test_verify_auto_refuses_a_cell_whose_digest_changed(monkeypatch, tmp_path):
    """The auto form reaches only the digest row: same run, another digest.

    Mutations: keep the `shipmate plan` remedy when `newest` is set -- red; name "the same
    `shipmate apply` command" when `newest` is set (an auto run had no command) -- red."""
    gh = (
        _held()
        .on(PULL_READ, _pull())
        .on(TIP_READ, _tip())
        .on(AUTOPLANS_READ, _autoplans(RUN))
        .on(*RUN_JOBS)
    )
    gh.on(RECORD_READ, _checks(_record(RUN, plan_sha256="f" * 64)))
    assert _verify_refusal(monkeypatch, tmp_path, gh, AUTO) == (
        f"::error::{WHERE} the cell's newest apply check no longer records plan run {RUN} (it "
        f"records plan run {RUN} with another plan-text digest); review its plan, then comment "
        "`shipmate apply`"
    )


def test_verify_auto_refuses_another_base_before_provenance(monkeypatch, tmp_path):
    """A record of another base branch whose action provenance also refuses names the base.
    Mutation: run the base check after the provenance block -- the action text, red."""
    gh = _held().on(PULL_READ, _pull()).on(TIP_READ, _tip())
    gh.on(AUTOPLANS_READ, _autoplans(RUN)).on(*RUN_JOBS)
    gh.on(RECORD_READ, _checks(_record(RUN, action="labeled", base="ffffffff")))
    assert _verify_refusal(monkeypatch, tmp_path, gh, AUTO) == (
        f"::error::{WHERE} planned against a base branch other than main; push a commit to re-plan"
    )


@pytest.mark.parametrize("form", [{}, AUTO], ids=["commanded", "auto"])
@pytest.mark.parametrize(("base", "refusal"), BASE_REFUSALS)
def test_verify_refuses_a_plan_made_against_another_base_branch(
    monkeypatch, tmp_path, form, base, refusal
):
    """The pull request's live base branch is `main` at the tip detect checked, so only the record
    tells this plan from one made before a retarget. Mutation: drop the base compare in
    `_verify_plan_record` -- every row passes the base and refuses nowhere, red. Mutation: read a
    missing base as a match -- the none rows, red. Mutation: pass `""` as `_verify_auto`'s
    `base_ref` -- auto-other names no branch, red."""
    gh = _held().on(PULL_READ, _pull()).on(TIP_READ, _tip())
    if form:
        gh.on(AUTOPLANS_READ, _autoplans(RUN)).on(*RUN_JOBS)
    gh.on(RECORD_READ, _checks(_record(RUN, base=base)))
    assert _verify_refusal(monkeypatch, tmp_path, gh, form) == f"::error::{WHERE} {refusal}"


@pytest.mark.parametrize("form", [{}, AUTO], ids=["commanded", "auto"])
def test_verify_refuses_a_cell_whose_newest_check_is_behind(monkeypatch, tmp_path, form):
    """A plan that found the cell behind the base republished its check while the wave waited:
    the remedy is the branch update, never a re-plan.

    The record also names another base branch, and the behind refusal speaks first. Mutation: read
    the behind record as another plan run -- the re-plan remedy, red. Mutation: refuse the base
    before the behind check -- the base text, red."""
    gh = _held().on(PULL_READ, _pull()).on(TIP_READ, _tip())
    if form:
        gh.on(AUTOPLANS_READ, _autoplans(RUN)).on(*RUN_JOBS)
    gh.on(RECORD_READ, _checks(_record("4243", plan_sha256=None, behind=True, base="ffffffff")))
    assert _verify_refusal(monkeypatch, tmp_path, gh, form) == (
        f"::error::{WHERE} the cell's newest apply check no longer records plan run {RUN} (it "
        "records a behind check); update the branch from the base and push"
    )


@pytest.mark.parametrize(
    "env",
    [
        pytest.param({"SHIPMATE_AUTO": ""}, id="auto-empty"),
        pytest.param({"SHIPMATE_AUTO": "True"}, id="auto-cased"),
        pytest.param({"SHIPMATE_HEAD_SHA": ""}, id="head-empty"),
    ],
)
def test_verify_refuses_a_malformed_head_or_mode_before_any_read(monkeypatch, tmp_path, env):
    """Mutation: drop the `auto not in` check (auto-empty and auto-cased run the non-auto
    check). Mutation: drop the `is_head_sha(head)` check (head-empty reaches the lock read)."""
    got = {"SHIPMATE_HEAD_SHA": HEAD, "SHIPMATE_AUTO": "false", **env}
    assert _verify_refusal(monkeypatch, tmp_path, Gh(), env) == (
        f"::error::{WHERE} SHIPMATE_HEAD_SHA must be a commit sha and SHIPMATE_AUTO true or "
        f"false (got: {got['SHIPMATE_HEAD_SHA']!r}, {got['SHIPMATE_AUTO']!r})"
    )


# --- verify, deploy mode -------------------------------------------------------------------------

MERGED = 4
DEPLOY = {"SHIPMATE_DEPLOY": "true", "SHIPMATE_PR_NUMBER": str(MERGED)}
HELD_BY_9 = (
    "::error::apply aborted for `dev` / `stacks/auth`: its cell lock is held by #9, not by "
    "this deploy's pull request. Open a pull request that changes this stack. Comment "
    "`shipmate unlock dev --evict` on it to release the locks #9 holds; applying it after that "
    "may overwrite what #9 applied to dev. The eviction releases only locks on the new pull "
    "request's pending cells in dev, any holder's, so wait for any holder still open to merge or "
    "close, and for the apply, auto and deploy runs of #9 to end, first. Then apply it"
)


def _locked_by(msg):
    """A double answering the lock read with a lock whose commit message is `msg`."""
    gh = Gh().on(ref_read(AUTH_REF), refs((AUTH_REF, OLD)))
    return gh.on(commit_read(OLD), commit(OLD, msg))


def test_verify_deploy_refuses_a_cell_another_pull_request_locks(monkeypatch, tmp_path):
    """Mutation: drop the holder compare (pass any lock): the lock by #9 passes. Mutation:
    drop the overwrite clause from `evict_release` -- red."""
    gh = _locked_by(message(9, "dev", "stacks/auth"))
    assert _verify_refusal(monkeypatch, tmp_path, gh, DEPLOY) == HELD_BY_9


@pytest.mark.parametrize(
    "locked", [pytest.param(True, id="merged-holds"), pytest.param(False, id="unlocked")]
)
def test_verify_deploy_passes_a_cell_the_merge_holds_or_nobody_locks(monkeypatch, tmp_path, locked):
    """The strict double queues no `pulls/` read, so any one is an unexpected call. Mutation:
    run `_verify_pull` after the deploy check (a `pulls/` read; the merged, closed pull request
    refuses). Mutation: refuse the merged pull request's own lock (`held.pr == pr` for `!=`):
    merged-holds refuses."""
    if locked:
        gh = _locked_by(message(MERGED, "dev", "stacks/auth"))
    else:
        gh = Gh().on(ref_read(AUTH_REF), "[]")
    assert _verify(monkeypatch, tmp_path, gh, DEPLOY) == {}
    assert gh.drained()


OWN_JOBS = ["gh", "api", f"repos/{REPO}/actions/runs/900/jobs?filter=all&per_page=100&page=1"]
_CELL = "deploy / waves / lane 0 of 1 / L0-W0 / dev / stacks/auth"
#: This attempt's own `apply` row, whose id the pre-apply step receives as `JOB_ID`.
OWN_ROW = {
    "id": 7,
    "run_attempt": 2,
    "name": f"{_CELL} / apply",
    "status": "in_progress",
    "started_at": "2026-11-17T20:00:00Z",
    "steps": [{"name": "Pre-apply check", "status": "in_progress", "conclusion": None}],
}
RERUN = {**DEPLOY, "GITHUB_RUN_ATTEMPT": "2", "JOB_ID": "7"}


def _own_jobs(save):
    """The run's `filter=all` listing: attempt 1 applied the cell and its `save` ended with
    conclusion `save`; attempt 2 is this job."""
    applied = [
        {"name": n, "status": "completed", "conclusion": "success"}
        for n in ("Pre-apply check", "Apply the cell")
    ]
    jobs = [
        {
            "id": 5,
            "run_attempt": 1,
            "name": f"{_CELL} / apply",
            "status": "completed",
            "conclusion": "success",
            "started_at": "2026-11-17T19:44:19Z",
            "steps": applied,
        },
        {
            "id": 6,
            "run_attempt": 1,
            "name": f"{_CELL} / save",
            "status": "completed",
            "conclusion": save,
            "started_at": "2026-11-17T19:44:46Z",
            "steps": [],
        },
        OWN_ROW,
    ]
    return json.dumps({"total_count": len(jobs), "jobs": jobs})


def test_verify_deploy_passes_a_later_run_attempt_whose_earlier_attempts_saved(
    monkeypatch, tmp_path
):
    """A merge deploy is recovered by re-running it. Mutation: check the attempt before the
    deploy branch returns (refuses). Mutation: drop `before=` from the `unsaved` call (this
    attempt's own unsaved row refuses)."""
    gh = Gh().on(ref_read(AUTH_REF), "[]").on(OWN_JOBS, _own_jobs("success"))
    assert _verify(monkeypatch, tmp_path, gh, RERUN) == {}
    assert gh.drained()


def test_verify_deploy_refuses_a_cell_an_earlier_attempt_applied_unsaved(monkeypatch, tmp_path):
    """Mutation: skip the earlier-attempt read (passes)."""
    gh = Gh().on(ref_read(AUTH_REF), "[]").on(OWN_JOBS, _own_jobs("failure"))
    assert _verify_refusal(monkeypatch, tmp_path, gh, RERUN) == (
        "::error::apply aborted for `dev` / `stacks/auth`: run attempt 1 of this deploy may "
        "have applied this cell without saving its state; follow docs/troubleshooting.md "
        "section The apply step ran and its state was not saved"
    )


def test_verify_deploy_refuses_a_cell_applied_unsaved_in_another_stage(monkeypatch, tmp_path):
    """A changed `needs` edge moved the cell from lane 1 of 2, `L0-W1` (attempt 1) to lane 0 of
    1, `L0-W2` (this attempt). Mutations: read the rows of this job's stage only (`cell_rows` at
    `level_of`) -- passes, red; keep the lane in `cell_rows_any_stage`'s prefix -- passes, red."""
    jobs = json.loads(_own_jobs("failure"))["jobs"]
    jobs = [
        {
            **j,
            "name": j["name"].replace(
                "lane 0 of 1 / L0-W0",
                "lane 1 of 2 / L0-W1" if j["run_attempt"] == 1 else "lane 0 of 1 / L0-W2",
            ),
        }
        for j in jobs
    ]
    listing = json.dumps({"total_count": len(jobs), "jobs": jobs})
    gh = Gh().on(ref_read(AUTH_REF), "[]").on(OWN_JOBS, listing)
    assert _verify_refusal(monkeypatch, tmp_path, gh, RERUN) == (
        "::error::apply aborted for `dev` / `stacks/auth`: run attempt 1 of this deploy may "
        "have applied this cell without saving its state; follow docs/troubleshooting.md "
        "section The apply step ran and its state was not saved"
    )


def test_verify_deploy_refuses_a_listing_that_names_no_lane(monkeypatch, tmp_path):
    """The rows carry no lane segment, so no earlier attempt can be read. Mutation:
    `cell_rows_any_stage` returns no rows for a prefix that ends in no lane -- passes, red."""
    jobs = json.loads(_own_jobs("failure"))["jobs"]
    jobs = [{**j, "name": j["name"].replace("lane 0 of 1 / ", "")} for j in jobs]
    listing = json.dumps({"total_count": len(jobs), "jobs": jobs})
    gh = Gh().on(ref_read(AUTH_REF), "[]").on(OWN_JOBS, listing)
    assert _verify_refusal(monkeypatch, tmp_path, gh, RERUN) == (
        "::error::apply aborted for `dev` / `stacks/auth`: could not confirm which earlier "
        "attempts of this deploy applied this cell (ValueError(\"the stage path 'deploy / waves' "
        'does not end in a lane")); re-run the failed deploy jobs'
    )


def test_verify_deploy_names_every_earlier_attempt_that_applied_unsaved(monkeypatch, tmp_path):
    """Mutation: write `run attempt` whatever the count -- red."""
    first = json.loads(_own_jobs("failure"))["jobs"][:2]
    second = [
        {
            **j,
            "id": j["id"] + 10,
            "run_attempt": 2,
            "started_at": j["started_at"].replace("19", "20"),
        }
        for j in first
    ]
    jobs = [*first, *second, {**OWN_ROW, "run_attempt": 3}]
    listing = json.dumps({"total_count": len(jobs), "jobs": jobs})
    gh = Gh().on(ref_read(AUTH_REF), "[]").on(OWN_JOBS, listing)
    assert _verify_refusal(monkeypatch, tmp_path, gh, {**RERUN, "GITHUB_RUN_ATTEMPT": "3"}) == (
        "::error::apply aborted for `dev` / `stacks/auth`: run attempts 1, 2 of this deploy may "
        "have applied this cell without saving its state; follow docs/troubleshooting.md "
        "section The apply step ran and its state was not saved"
    )


def test_verify_deploy_refuses_a_listing_whose_attempts_cannot_be_ordered(monkeypatch, tmp_path):
    """A cell row whose `run_attempt` is not a number beside one that is cannot be ordered;
    it refuses through the listing's remedy. Mutation: call `ag.unsaved` outside `_confirm`'s
    read -- a traceback, red."""
    jobs = json.loads(_own_jobs("failure"))["jobs"]
    jobs[1] = {**jobs[1], "run_attempt": "1"}
    listing = json.dumps({"total_count": len(jobs), "jobs": jobs})
    gh = Gh().on(ref_read(AUTH_REF), "[]").on(OWN_JOBS, listing)
    assert _verify_refusal(monkeypatch, tmp_path, gh, RERUN) == (
        "::error::apply aborted for `dev` / `stacks/auth`: could not confirm which earlier "
        "attempts of this deploy applied this cell (TypeError(\"'<' not supported between "
        "instances of 'str' and 'int'\")); re-run the failed deploy jobs"
    )


def test_verify_deploy_reads_no_jobs_on_the_first_attempt(monkeypatch, tmp_path):
    """Mutation: list the run's jobs on attempt 1 too (an unexpected call)."""
    gh = Gh().on(ref_read(AUTH_REF), "[]")
    assert _verify(monkeypatch, tmp_path, gh, {**DEPLOY, "JOB_ID": "7"}) == {}
    assert gh.log == [ref_read(AUTH_REF)]


@pytest.mark.parametrize(
    ("listing", "job_id"),
    [
        pytest.param(FAIL, "7", id="failed"),
        pytest.param(json.dumps({"total_count": 4, "jobs": [OWN_ROW]}), "7", id="short"),
        pytest.param(json.dumps({"total_count": 1, "jobs": [OWN_ROW]}), "8", id="not-listed"),
        pytest.param(json.dumps({"total_count": 1, "jobs": [OWN_ROW]}), "", id="no-job-id"),
    ],
)
def test_verify_deploy_refuses_a_rerun_whose_attempts_it_cannot_read(
    monkeypatch, tmp_path, listing, job_id
):
    """Mutation: drop the `if not prefix` refusal (an unreadable listing reads as no rows) --
    every case passes. Mutation: drop `counted=True` -- short passes."""
    gh = Gh().on(ref_read(AUTH_REF), "[]").on(OWN_JOBS, listing)
    assert _verify_refusal(monkeypatch, tmp_path, gh, {**RERUN, "JOB_ID": job_id}) == (
        "::error::apply aborted for `dev` / `stacks/auth`: could not confirm which earlier "
        "attempts of this deploy applied this cell (the run's job listing failed or does not "
        "list this job); re-run the failed deploy jobs"
    )


def test_verify_deploy_names_the_cells_environment(monkeypatch, tmp_path):
    """Mutation: hard-code `dev` in `_verify_deploy`'s refusal -- red."""
    ref = cl.ref_name("prod", "stacks/auth")
    gh = Gh().on(ref_read(ref), refs((ref, OLD)))
    gh.on(commit_read(OLD), commit(OLD, message(9, "prod", "stacks/auth")))
    assert _verify_refusal(monkeypatch, tmp_path, gh, {**DEPLOY, "SHIPMATE_ENV": "prod"}) == (
        "::error::apply aborted for `prod` / `stacks/auth`: its cell lock is held by #9, not by "
        "this deploy's pull request. Open a pull request that changes this stack. Comment "
        "`shipmate unlock prod --evict` on it to release the locks #9 holds; applying it after "
        "that may overwrite what #9 applied to prod. The eviction releases only locks on the new "
        "pull request's pending cells in prod, any holder's, so wait for any holder still open to "
        "merge or close, and for the apply, auto and deploy runs of #9 to end, first. Then apply it"
    )


def test_lock_wait_remedy_names_the_evict_for_a_merged_or_closed_holder():
    """Mutations: drop the merged-or-closed sentence -- red; drop the run wait -- red."""
    assert _shipmate.lock_wait_remedy("#12", "dev&lt;1") == (
        "wait for #12 to merge or close, then re-plan. If #12 has already merged or closed, "
        "comment `shipmate unlock dev&lt;1 --evict` once #12's apply, auto and deploy runs have "
        "ended"
    )


def test_verify_deploy_checks_a_push_with_pull_request_zero(monkeypatch, tmp_path):
    """A push that merged no pull request passes an empty number. Mutation: drop the empty to
    `0` rule in `_verify_cmd` (`env_pr_number` refuses the empty number before any read)."""
    gh = _locked_by(message(9, "dev", "stacks/auth"))
    env = {**DEPLOY, "SHIPMATE_PR_NUMBER": ""}
    assert _verify_refusal(monkeypatch, tmp_path, gh, env) == HELD_BY_9


def test_verify_deploy_passes_a_push_on_a_cell_nobody_locks(monkeypatch, tmp_path):
    """An unlocked push deploy passes on its first attempt after one lock read. Mutation: call
    `env_pr_number()` after `_verify_deploy` when the number is empty (the push refuses)."""
    gh = Gh().on(ref_read(AUTH_REF), "[]")
    env = {**DEPLOY, "SHIPMATE_PR_NUMBER": ""}
    assert _verify(monkeypatch, tmp_path, gh, env) == {}
    assert gh.drained()


def test_verify_deploy_refuses_an_unknown_holder(monkeypatch, tmp_path):
    """Mutation: pass an unknown holder (`held.pr in (pr, None)`)."""
    gh = _locked_by("garbage")
    assert _verify_refusal(monkeypatch, tmp_path, gh, DEPLOY) == (
        "::error::apply aborted for `dev` / `stacks/auth`: its cell lock is held by an unknown "
        "holder, not by this deploy's pull request. Open a pull request that changes this stack. "
        "Comment `shipmate unlock dev --evict` on it to release the locks an unknown holder "
        "holds; applying it after that may overwrite what an unknown holder applied to dev. The "
        "eviction releases only locks on the new pull request's pending cells in dev, any "
        "holder's, so wait for any holder still open to merge or close first. Then apply it"
    )


def test_verify_deploy_refuses_a_lock_it_cannot_read(monkeypatch, tmp_path):
    """No merged pull request can push or take a comment, so the remedy is a re-run; the
    pull-request path's `RETRY` is pinned by `test_verify_refuses_a_lock_it_cannot_read`.
    Mutation: treat a failed read as unlocked (return None from the read on `SystemExit`).
    Mutation: drop the deploy retry from `_verify_deploy` (ends with `RETRY`)."""
    gh = Gh().on(ref_read(AUTH_REF), FAIL)
    assert _verify_refusal(monkeypatch, tmp_path, gh, DEPLOY) == (
        "::error::apply aborted for `dev` / `stacks/auth`: could not confirm which pull request "
        "holds its cell lock (command failed (1): gh api); re-run the failed deploy jobs"
    )


def test_verify_deploy_refuses_a_lock_ref_listed_with_a_null_sha(monkeypatch, tmp_path):
    """Mutation: drop `_refs`' entry check -- `_lock` refuses the sha with other words."""
    entry = {"ref": AUTH_REF, "object": {"sha": None, "type": "commit"}}
    gh = Gh().on(ref_read(AUTH_REF), json.dumps([entry]))
    assert _verify_refusal(monkeypatch, tmp_path, gh, DEPLOY) == (
        "::error::apply aborted for `dev` / `stacks/auth`: could not confirm which pull request "
        f"holds its cell lock (matching-refs listed {json.dumps(entry)}, not a ref name and a "
        "commit sha); re-run the failed deploy jobs"
    )


def test_verify_deploy_names_a_failed_read_on_one_line(monkeypatch, tmp_path, sleeps):
    """A gh failure whose stderr runs to more lines stays one line in the refusal, a blank line
    dropped, which a 502 reaches after its retries unchanged. Mutations: return `why` unjoined
    from `_why` -- the refusal splits, red; join with `" | ".join(why.splitlines())` -- the blank
    line renders `gh api |  | HTTP 502`, red."""
    failure = SystemExit("::error::command failed (1): gh api\n\nHTTP 502")
    gh = Gh().on(ref_read(AUTH_REF), failure, failure, failure)
    assert _verify_refusal(monkeypatch, tmp_path, gh, DEPLOY) == (
        "::error::apply aborted for `dev` / `stacks/auth`: could not confirm which pull request "
        "holds its cell lock (command failed (1): gh api | HTTP 502); re-run the failed deploy "
        "jobs"
    )
    assert sleeps == [2, 5]


def test_verify_names_a_malformed_deploy_mode_before_an_empty_pull_request(monkeypatch, tmp_path):
    """The pull request number is resolved after the mode, so the mode's refusal names its own
    variable. Mutation: resolve the number in `main` again (`SHIPMATE_DEPLOY == "true"` reads
    `True` as false and `env_pr_number` refuses the empty number first), red."""
    env = {"SHIPMATE_DEPLOY": "True", "SHIPMATE_PR_NUMBER": ""}
    assert _verify_refusal(monkeypatch, tmp_path, Gh(), env) == (
        "::error::SHIPMATE_DEPLOY must be true or false (got: 'True')"
    )


def test_verify_refuses_an_empty_pull_request_outside_deploy_mode(monkeypatch, tmp_path):
    """Only a deploy reads an empty number as pull request 0. Mutation: drop `deploy and` from
    the `pr = 0 if ...` line (the empty number reaches the lock read, an unexpected call)."""
    env = {"SHIPMATE_DEPLOY": "false", "SHIPMATE_PR_NUMBER": ""}
    assert _verify_refusal(monkeypatch, tmp_path, Gh(), env) == (
        "::error::SHIPMATE_PR_NUMBER must be a pull request number (got: '')"
    )


@pytest.mark.parametrize("value", ["yes", "", "True"])
def test_verify_refuses_a_malformed_deploy_mode_before_any_read(monkeypatch, tmp_path, value):
    """Mutation: run the deploy check for any value but `false` (yes reaches the lock read).
    Mutation: treat an empty value as unset (empty runs today's check)."""
    assert _verify_refusal(monkeypatch, tmp_path, Gh(), {"SHIPMATE_DEPLOY": value}) == (
        f"::error::SHIPMATE_DEPLOY must be true or false (got: {value!r})"
    )


NEWER = 4250
NEWER_JOBS = [
    "gh",
    "api",
    f"repos/{REPO}/actions/runs/{NEWER}/jobs?filter=latest&per_page=100&page=1",
]


def _newer_gh(plans):
    """A double whose wave check passes up to the `shipmate plan` listing, answered `plans`, read
    from the provenance autoplan's `created_at`."""
    gh = (
        _held()
        .on(PULL_READ, _pull())
        .on(TIP_READ, _tip())
        .on(AUTOPLANS_READ, _autoplans(RUN))
        .on(*RUN_JOBS)
    )
    return gh.on(RECORD_READ, _records(RUN)).on(PLANS_READ, plans)


@pytest.mark.parametrize(
    ("plan", "status"),
    [
        pytest.param(dispatched_plan(NEWER, str(PR)), "in progress", id="app"),
        pytest.param(
            dispatched_plan(NEWER, str(PR), actor={"login": "octocat"}), "in progress", id="human"
        ),
        pytest.param(dispatched_plan(NEWER, str(PR), status="waiting"), "waiting", id="waiting"),
        pytest.param(
            dispatched_plan(NEWER, str(PR), display_title=f"shipmate · plan pr={PR} ref=x"),
            "in progress",
            id="unparsed-plan-title",
        ),
    ],
)
def test_verify_auto_refuses_a_live_newer_shipmate_plan_run(monkeypatch, tmp_path, plan, status):
    """Through `verify` with `SHIPMATE_PR_NUMBER` set, so `_verify_cmd`'s int pull request
    number reaches the read: a newer plan of it, listed since the autoplan was created, refuses
    after the record check, before the pusher read. Mutations: pass `pr` unconverted (the int is
    refused as could-not-confirm, not this text); ignore live runs (each passes to the pusher
    read, an unexpected call); filter by the App's actor (human passes); hard-code `in progress`
    (waiting differs); ignore prefix-matching unparsed titles (unparsed-plan-title passes)."""
    gh = _newer_gh(_plans(plan))
    assert _verify_refusal(monkeypatch, tmp_path, gh, AUTO) == (
        f"::error::{WHERE} shipmate plan run {NEWER} of this pull request is {status} and newer "
        f"than plan run {RUN}, which this auto apply applies; wait for it to finish, review its "
        "plan if it published one, then comment `shipmate apply`; if it published none, comment "
        "`shipmate plan`"
    )


def test_verify_auto_words_the_newer_plan_refusal_with_apply_gates_text(monkeypatch, tmp_path):
    """Mutation: word the clause inline in place of `ag.newer_plan_text` (the marker is
    missing and nothing is recorded)."""
    seen = []

    def text(newer, plan_run):
        seen.append((newer, plan_run))
        return "MARKER"

    monkeypatch.setattr(cl.ag, "newer_plan_text", text)
    plan = dispatched_plan(NEWER, str(PR))
    gh = _newer_gh(_plans(plan))
    assert _verify_refusal(monkeypatch, tmp_path, gh, AUTO) == f"::error::{WHERE} MARKER"
    assert seen == [(plan, RUN)]


@pytest.mark.parametrize("conclusion", ["success", "failure"])
def test_verify_auto_refuses_a_newer_plan_that_planned_since_detect(
    monkeypatch, tmp_path, conclusion
):
    """A plan dispatched after detect that planned and ended while the wave waited, publishing
    no record or failing, refuses the cell. Mutations: ignore completed runs per cell (passes to
    the pusher read); count only `success` runs (failure passes)."""
    plan = dispatched_plan(NEWER, str(PR), status="completed", conclusion=conclusion)
    gh = _newer_gh(_plans(plan)).on(NEWER_JOBS, plan_jobs(NEWER))
    assert _verify_refusal(monkeypatch, tmp_path, gh, AUTO) == (
        f"::error::{WHERE} shipmate plan run {NEWER} of this pull request planned after plan run "
        f"{RUN}, which this auto apply applies; review its plan if it published one, then comment "
        "`shipmate apply`; if it published none, comment `shipmate plan`"
    )


@pytest.mark.parametrize(
    ("plan", "jobs"),
    [
        pytest.param(
            dispatched_plan(NEWER, str(PR), status="completed", conclusion="cancelled"),
            plan_jobs(NEWER, names=[]),
            id="cancelled-queued",
        ),
        pytest.param(
            dispatched_plan(NEWER, str(PR), status="completed", conclusion="cancelled"),
            plan_jobs(NEWER, names=["shipmate / plan / claim"]),
            id="cancelled-before-detect",
        ),
        pytest.param(dispatched_plan(4200, str(PR)), None, id="older"),
        pytest.param(dispatched_plan(int(RUN), str(PR)), None, id="the-plan-run-itself"),
        pytest.param(dispatched_plan(NEWER, "70"), None, id="other-pull-request"),
        pytest.param(
            dispatched_plan(NEWER, str(PR), display_title=f"shipmate · apply pr={PR} ref=x"),
            None,
            id="unparsed-apply-title",
        ),
    ],
)
def test_verify_auto_passes_a_shipmate_plan_run_that_does_not_count(
    monkeypatch, tmp_path, plan, jobs
):
    """Mutations: count every completed run (cancelled rows refuse); read the jobs through
    `run_jobs` (cancelled-queued refuses as unlistable); drop the id filter (older refuses);
    `>=` against the plan run (the-plan-run-itself refuses); drop the pull request filter
    (other-pull-request refuses); count every unparsed title (unparsed-apply-title refuses)."""
    gh = _newer_gh(_plans(plan))
    if jobs is not None:
        gh.on(NEWER_JOBS, jobs)
    gh.on(PERMISSION_READ, json.dumps({"permission": "write"}))
    assert _verify(monkeypatch, tmp_path, gh, AUTO) == {}
    assert gh.drained()


@pytest.mark.parametrize(
    ("autoplans", "plans"),
    [
        pytest.param(_autoplans(RUN), FAIL, id="listing-fails"),
        pytest.param(
            _autoplans(RUN), json.dumps({"total_count": 1, "workflow_runs": []}), id="short"
        ),
        pytest.param(_autoplans(RUN, created_at="2026-11-15T22:47:48"), None, id="created-at-bad"),
        pytest.param(_autoplans(RUN, created_at=None), None, id="created-at-null"),
    ],
)
def test_verify_auto_refuses_a_newer_plan_it_cannot_rule_out(
    monkeypatch, tmp_path, autoplans, plans
):
    """A malformed `created_at` makes no listing read. Mutations: answer a failed listing as
    complete (listing-fails passes to the pusher read); drop the listing's count check (short
    passes); drop the timestamp check (created-at-bad reads an unqueued listing); word the
    refusal without the pull request (the text differs)."""
    gh = _held().on(PULL_READ, _pull()).on(TIP_READ, _tip()).on(AUTOPLANS_READ, autoplans)
    gh.on(*RUN_JOBS).on(RECORD_READ, _records(RUN))
    if plans is not None:
        gh.on(PLANS_READ, plans)
    assert _verify_refusal(monkeypatch, tmp_path, gh, AUTO) == (
        f"::error::{WHERE} could not confirm no newer shipmate plan run of pull request #{PR} "
        f"(the listing is incomplete); {RETRY}"
    )


#: Between the autoplan's creation and the apply run's: `detect` may not have listed it.
BETWEEN = "2026-11-15T23:00:00Z"


@pytest.mark.parametrize(
    ("plan", "jobs", "refusal"),
    [
        pytest.param(
            dispatched_plan(NEWER, str(PR), created_at=BETWEEN, run_attempt=2),
            None,
            f"shipmate plan run {NEWER} of this pull request is in progress and newer than plan "
            f"run {RUN}, which this auto apply applies; wait for it to finish, review its plan if "
            "it published one, then comment `shipmate apply`; if it published none, comment "
            "`shipmate plan`",
            id="re-run-live",
        ),
        pytest.param(
            dispatched_plan(NEWER, str(PR), status="completed", created_at=BETWEEN, run_attempt=2),
            plan_jobs(NEWER, attempt=2),
            f"shipmate plan run {NEWER} of this pull request planned after plan run {RUN}, which "
            "this auto apply applies; review its plan if it published one, then comment "
            "`shipmate apply`; if it published none, comment `shipmate plan`",
            id="re-run-planned",
        ),
    ],
)
def test_verify_auto_refuses_a_plan_created_before_the_apply_run_and_re_run_in_the_wait(
    monkeypatch, tmp_path, plan, jobs, refusal
):
    """A plan run created between the autoplan and the apply run, cancelled before its
    `detect`, then re-run while the wave waits keeps its `created_at`: a window from the apply
    run's creation misses it, live or after it planned with no record. Mutation: list since the
    apply run's `created_at`, read from `actions/runs/<GITHUB_RUN_ID>` (an unqueued read, and
    a listing from a later time than this one)."""
    gh = _newer_gh(_plans(plan))
    if jobs is not None:
        gh.on(NEWER_JOBS, jobs)
    assert _verify_refusal(monkeypatch, tmp_path, gh, AUTO) == f"::error::{WHERE} {refusal}"


def test_evict_cli_releases_no_lock_on_a_behind_cell(monkeypatch, tmp_path):
    """auth's newest check is a behind record over an older queued one: this pull request
    cannot apply it, so #12's lock there stays and only app's lock is evicted.

    Mutation: drop the behind exclusion -- auth's lock is deleted too (an unexpected update),
    red."""
    behind = {"plan_run": "5", "pr": "7", "cells": 2, "behind": True}
    gh = Gh().on(
        CHECK_RUNS_READ,
        _checks(
            _check("shipmate / apply / dev / stacks/auth", "queued", None),
            {
                **_check("shipmate / apply / dev / stacks/auth", "queued", None, run_id=4),
                "external_id": json.dumps(behind),
            },
            _check("shipmate / apply / dev / stacks/app", "queued", None, run_id=3),
        ),
    )
    gh.on(listing("shipmate/locks/dev/"), refs((AUTH_REF, OLD), (APP_REF, NEW)))
    gh.on(commit_read(OLD), commit(OLD, message(12, "dev", "stacks/auth")))
    gh.on(commit_read(NEW), commit(NEW, message(12, "dev", "stacks/app")))
    quiet(gh.on(pull_read(12), pull("main")), 12)
    gh.on(REPO_ID_READ, REPO_ID).on(dels((APP_REF, NEW)), APPLIED)
    assert _main(monkeypatch, tmp_path, "evict", gh, EVICT_ENV) == {
        "evicted": json.dumps([{"stack": "stacks/app", "environment": "dev", "holder": 12}]),
        "refused": "[]",
    }
    assert gh.drained()


def test_verify_auto_refuses_a_wave_row_of_another_plan_run_before_any_read(monkeypatch, tmp_path):
    """apply-cell downloads the plan of the wave row's run, so under `auto` it must be the
    provenance run every other check judges.

    Mutation: drop the row-run comparison -- the lock read runs, unexpected, red."""
    env = {**AUTO, "SHIPMATE_PLAN_RUN_ID": "4243"}
    assert _verify_refusal(monkeypatch, tmp_path, Gh(), env) == (
        f"::error::{WHERE} the wave row applies plan run 4243, not plan run {RUN}, which this "
        f"auto apply applies; {RETRY}"
    )
