import functools
import itertools
import json
import pathlib
import subprocess

import _shipmate
import pytest
from _detect_fixtures import (
    APP_ID,
    RUN_GRAPH_ARGV,
    _apply_check,
    answering_run_graph,
    behind_check,
    first_stage,
    forbid_shared_runner,
    partial_message,
    run_graph_capture,
    spy_env_config,
    stage_map,
    stub_read_table,
    wave_cells,
)
from _detect_fixtures import check_run as _check
from _loader import github_outputs, load_script, workflow_jobs

dd = load_script("deploy-detect")
ac = load_script("apply-complete")
snap = load_script("apply-snapshot")
pc = load_script("patch-checks")

HEAD = "a" * 40
#: The counted App listing's path, page `page` appended.
LISTING_PATH = (
    f"repos/acme/iac/commits/{HEAD}/check-runs?filter=all&app_id={APP_ID}&per_page=100&page="
)
CHECK_RUNS_URL = f"{LISTING_PATH}1"
LOCKS_URL = "repos/acme/iac/git/matching-refs/shipmate/locks/dev-eu/"
MERGE_SHA = "e" * 40
OWN_RUN = "900"
RUN_PAGE = "https://github.com/acme/iac/actions/runs/"
HOLDER = "77"
RUN_PATH = f"repos/acme/iac/actions/runs/{HOLDER}"
JOBS_PATH = f"{RUN_PATH}/jobs?filter=all&per_page=100&page=1"
WARNING = (
    f"::warning::could not map {MERGE_SHA} to the pull request that merged it (commits/"
    f"{MERGE_SHA}/pulls listed none, and none of the 100 most recently updated merged pull "
    f"requests into main has it as its merge commit); deploying it as a push to main"
)


#: The captures under fixtures/merge-identity/, copied byte for byte. Taken 2026-12-10 with gh
#: 2.93.0 and a user token, stdout and stderr redirected to files (not a TTY), on the sample
#: ship-iac/repo-example-workspaces right after merging #169 (squash), #170 (rebase) and #171
#: (merge), and with #172 open, then closed unmerged:
#: gh api graphql -f query="query(\$owner: String!, \$name: String!) { repository(owner:
#: \$owner, name: \$name) { p$N: pullRequest(number: $N) { number merged headRefOid mergeCommit
#: { oid } } } }" -f owner=ship-iac -f name=repo-example-workspaces > gql.<method>.json
#: (gql.open.json and gql.closed.json for #172); MERGED_PULLS with -f base=main >
#: gql.merged-pulls.json; and the #169 query plus an alias pX for #999999 > gql.partial.out
#: 2> gql.partial.err, its exit status > gql.partial.exit (1).
MERGE_CAPTURES = pathlib.Path(__file__).parent / "fixtures" / "merge-identity"
SAMPLE = "ship-iac/repo-example-workspaces"


def capture(name):
    """The raw text of capture `name` under `MERGE_CAPTURES`."""
    return (MERGE_CAPTURES / name).read_bytes().decode("utf-8")


def candidates_argv(numbers, repo="o/r"):
    """The `pull_merges` argv over `numbers`, in the order given, with hand-written fields."""
    owner, name = repo.split("/")
    aliases = " ".join(
        f"p{n}: pullRequest(number: {n}) {{ number merged headRefOid mergeCommit {{ oid }} }}"
        for n in numbers
    )
    return (
        "gh",
        "api",
        "graphql",
        "-f",
        "query=query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) { "
        + aliases
        + " } }",
        "-f",
        f"owner={owner}",
        "-f",
        f"name={name}",
    )


def listing_argv(branch="main", repo="o/r"):
    """The `_merged_pulls` argv into `branch`, hand-written."""
    owner, name = repo.split("/")
    return (
        "gh",
        "api",
        "graphql",
        "-f",
        (
            "query=query($owner: String!, $name: String!, $base: String!) { repository("
            "owner: $owner, name: $name) { pullRequests(baseRefName: $base, states: [MERGED], "
            "first: 100, orderBy: {field: UPDATED_AT, direction: DESC}) { nodes { number merged "
            "headRefOid mergeCommit { oid } } } } }"
        ),
        "-f",
        f"owner={owner}",
        "-f",
        f"name={name}",
        "-f",
        f"base={branch}",
    )


def node(number, merge=MERGE_SHA, merged=True, head=None):
    """One GraphQL pull request node; `head` defaults to `number` repeated as hex."""
    return {
        "number": number,
        "merged": merged,
        "headRefOid": head or f"{number:040x}",
        "mergeCommit": None if merge is None else {"oid": merge},
    }


def candidates(*nodes):
    """A `pull_merges` answer holding each of `nodes` under its alias."""
    return json.dumps({"data": {"repository": {f"p{n['number']}": n for n in nodes}}})


def listing(*nodes):
    """A `_merged_pulls` answer listing `nodes`."""
    return json.dumps({"data": {"repository": {"pullRequests": {"nodes": list(nodes)}}}})


def assoc(*numbers, repo="o/r"):
    """A `commits/<sha>/pulls` answer: the two fields `_merged_head` reads of each entry."""
    return json.dumps([{"number": n, "base": {"repo": {"full_name": repo}}} for n in numbers])


EMPTY = listing()


def assoc_argv(repo="o/r", sha=MERGE_SHA):
    return ("gh", "api", f"repos/{repo}/commits/{sha}/pulls")


ASSOC_ARGV = assoc_argv()


def reads(monkeypatch, answers):
    """Make `_shipmate._run` answer each argv from `answers` (`{argv tuple: [answer, ...]}`,
    each a text or an exception, popped in order), any other argv failing the test; no sleep is
    real. Returns the argv list, appended per call."""
    calls = []

    def run(args):
        calls.append(tuple(args))
        queue = answers.get(tuple(args))
        assert queue, f"unexpected call: {args}"
        answer = queue.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    monkeypatch.setattr(_shipmate, "_run", run)
    monkeypatch.setattr(_shipmate, "_sleep", lambda s: None)
    monkeypatch.setattr(dd.time, "sleep", lambda s: None)
    return calls


def failed(argv, stderr):
    """`_shipmate._run`'s refusal of `argv` exiting 1 with `stderr`, as `run` words it."""
    return SystemExit(f"::error::command failed (1): {' '.join(argv)}\n{stderr.strip()}")


def unreadable(cause, sha=MERGE_SHA):
    """`_merged_head`'s refusal of an unreadable merge state, `cause` its reason."""
    return (
        f"::error::could not read which pull request merged {sha}: {cause}; the deploy applies "
        "nothing. Re-run the deploy; a transient read succeeds"
    )


def two_merges(numbers, sha=MERGE_SHA):
    """`_merged_head`'s refusal of a merge commit `numbers` share, hand-written whole."""
    return (
        f"::error::{sha} is the merge commit of more than one pull request ({numbers}), so the "
        "deploy cannot tell whose reviewed plans to apply and applies nothing; a re-run reads "
        "the same. Open a pull request that changes the stacks whose apply checks are pending on "
        "their heads, comment shipmate unlock <env> --evict on it for each environment, then "
        "apply it"
    )


def push_warning(listed, sha=MERGE_SHA, branch="main"):
    return (
        f"::warning::could not map {sha} to the pull request that merged it (commits/{sha}/pulls "
        f"listed {listed}, and none of the 100 most recently updated merged pull requests into "
        f"{branch} has it as its merge commit); deploying it as a push to {branch}\n"
    )


@pytest.mark.parametrize(
    ("method", "number", "head", "merge"),
    [
        (
            "squash",
            169,
            "a7381a460af3397c2332ba9f046c8d5dd7e6447e",
            "2acf9c70065db03b7d0777d5e08d142efc8b7722",
        ),
        (
            "rebase",
            170,
            "222b52e5cb8ca752aa8a117f9c8c90ae101b15f4",
            "8c363bc498cd8d8117fe266b57e21b4ab88157b7",
        ),
        (
            "merge",
            171,
            "74d0b6ffe0df8a251d7d3e6fae2766bef1cf0e62",
            "e3e3b46fb40ea48316442dd1c520d6d0faa7eaac",
        ),
    ],
)
def test_merged_head_maps_each_merge_method_from_raw_captures(
    monkeypatch, capsys, method, number, head, merge
):
    """The association lists the pull request and its raw GraphQL capture confirms it. Mutation:
    compare `headRefOid` with the merge sha -- nothing confirms and the merged listing is an
    unexpected call."""
    reads(
        monkeypatch,
        {
            assoc_argv(SAMPLE, merge): [assoc(number, repo=SAMPLE)],
            candidates_argv([number], SAMPLE): [capture(f"gql.{method}.json")],
        },
    )
    assert dd._merged_head(SAMPLE, merge, "main") == (head, str(number))
    assert capsys.readouterr().err == ""


def test_merged_head_maps_an_unrelated_association_through_the_merged_listing(monkeypatch):
    """The association lists only open #172, raw, and the raw merged listing holds #171, whose
    merge commit this is. Mutation: return a push when no candidate confirms (the code before
    the GraphQL reads) -- `(merge, "")`."""
    merge = "e3e3b46fb40ea48316442dd1c520d6d0faa7eaac"
    reads(
        monkeypatch,
        {
            assoc_argv(SAMPLE, merge): [assoc(172, repo=SAMPLE)],
            candidates_argv([172], SAMPLE): [capture("gql.open.json")],
            listing_argv(repo=SAMPLE): [capture("gql.merged-pulls.json")],
        },
    )
    assert dd._merged_head(SAMPLE, merge, "main") == (
        "74d0b6ffe0df8a251d7d3e6fae2766bef1cf0e62",
        "171",
    )


def test_merged_head_exact_match_wins(monkeypatch):
    """Of two merged candidates, only #7 has this merge commit; candidates are read in ascending
    order whatever order the association lists them in. Mutation: confirm on `merged` alone --
    two matches refuse."""
    reads(
        monkeypatch,
        {
            ASSOC_ARGV: [assoc(7, 6)],
            candidates_argv([6, 7]): [candidates(node(6, merge="f" * 40), node(7))],
        },
    )
    assert dd._merged_head("o/r", MERGE_SHA, "main") == (f"{7:040x}", "7")


def test_merged_head_refuses_two_confirmed_candidates(monkeypatch):
    """Assembled; GitHub listed one: the raw #171 node and a copy numbered #173 with the same
    merge commit. Mutations: take the first match -- `(head, "171")`; drop the remedy sentence
    -- red."""
    merge = "e3e3b46fb40ea48316442dd1c520d6d0faa7eaac"
    raw = json.loads(capture("gql.merge.json"))["data"]["repository"]["p171"]
    reads(
        monkeypatch,
        {
            assoc_argv(SAMPLE, merge): [assoc(171, 173, repo=SAMPLE)],
            candidates_argv([171, 173], SAMPLE): [candidates(raw, {**raw, "number": 173})],
        },
    )
    with pytest.raises(SystemExit) as exc:
        dd._merged_head(SAMPLE, merge, "main")
    assert exc.value.code == two_merges("#171, #173", merge)


def test_merged_head_refuses_two_matches_in_the_merged_listing(monkeypatch):
    """Assembled; GitHub listed one: the raw merged listing plus a copy of #171's node numbered
    #174. Mutations: take the first match -- `(head, "171")`; drop the remedy sentence -- red."""
    merge = "e3e3b46fb40ea48316442dd1c520d6d0faa7eaac"
    nodes = json.loads(capture("gql.merged-pulls.json"))["data"]["repository"]["pullRequests"]
    copy = {**nodes["nodes"][0], "number": 174}
    reads(
        monkeypatch,
        {
            assoc_argv(SAMPLE, merge): ["[]"] * 3,
            listing_argv(repo=SAMPLE): [listing(*nodes["nodes"], copy)],
        },
    )
    with pytest.raises(SystemExit) as exc:
        dd._merged_head(SAMPLE, merge, "main")
    assert exc.value.code == two_merges("#171, #174", merge)


PARTIAL_ARGV = candidates_argv([169], SAMPLE)
PARTIAL_SHA = "2acf9c70065db03b7d0777d5e08d142efc8b7722"


@pytest.mark.parametrize(
    ("answer", "cause"),
    [
        pytest.param(
            failed(PARTIAL_ARGV, capture("gql.partial.err")),
            "command failed (1): "
            + " ".join(PARTIAL_ARGV)
            + " | gh: Could not resolve to a PullRequest with the number of 999999.",
            id="exit-1",
        ),
        pytest.param(
            capture("gql.partial.out"),
            "errors: Could not resolve to a PullRequest with the number of 999999.",
            id="zero-exit",
        ),
        pytest.param(
            json.dumps({"data": {"repository": {"p169": None}}}),
            "no answer for #169",
            id="null-alias",
        ),
    ],
)
def test_merged_head_refuses_a_partial_candidate_read(monkeypatch, capsys, answer, cause):
    """gh 2.93.0 exits 1 on the raw partial read (exit-1, its raw stderr), so zero-exit, its raw
    stdout on exit 0, is synthetic. Each refuses whole after one candidate read: never maps,
    never pushes, never retries ("Not Found" is not transient). Mutations: skip null aliases --
    null-alias reads the merged listing, an unexpected call; let `pull_merges`' text through
    unwrapped -- red."""
    calls = reads(
        monkeypatch,
        {assoc_argv(SAMPLE, PARTIAL_SHA): [assoc(169, repo=SAMPLE)], PARTIAL_ARGV: [answer]},
    )
    with pytest.raises(SystemExit) as exc:
        dd._merged_head(SAMPLE, PARTIAL_SHA, "main")
    assert exc.value.code == unreadable(
        f"could not read the merge state of pull request(s) #169 ({cause})", PARTIAL_SHA
    )
    assert (calls.count(PARTIAL_ARGV), capsys.readouterr().err) == (1, "")


@pytest.mark.parametrize(
    ("answer", "cause"),
    [
        pytest.param(
            json.dumps(
                {
                    "data": {"repository": {"pullRequests": {"nodes": []}}},
                    "errors": [{"message": "Something went\nwrong"}],
                }
            ),
            "errors: Something went | wrong",
            id="errors",
        ),
        pytest.param(
            listing(node(7), {**node(8), "merged": "yes"}),
            "unreadable merge state: " + json.dumps({**node(8), "merged": "yes"}),
            id="malformed-node",
        ),
    ],
)
def test_merged_head_refuses_an_unreadable_merged_listing(monkeypatch, answer, cause):
    """Mutations: skip nodes `merge_of` rejects -- malformed-node maps #7; read `errors` only
    when `data` is missing -- errors reads as an empty listing, a push; let
    `_merged_pulls`' text through unwrapped -- red."""
    reads(monkeypatch, {ASSOC_ARGV: ["[]"] * 3, listing_argv(): [answer]})
    with pytest.raises(SystemExit) as exc:
        dd._merged_head("o/r", MERGE_SHA, "main")
    assert exc.value.code == unreadable(
        f"could not read the merged pull requests into main ({cause})"
    )


def test_merged_head_drops_another_repositorys_candidate(monkeypatch, capsys):
    """The association lists a pull request of another repository beside the real one: the
    candidate read names only the real number. Mutation: drop the `base.repo.full_name` filter
    -- the read names #5 too, an unexpected call."""
    reads(
        monkeypatch,
        {
            ASSOC_ARGV: [
                json.dumps(
                    [
                        {"number": 5, "base": {"repo": {"full_name": "fork/r"}}},
                        {"number": 7, "base": {"repo": {"full_name": "o/r"}}},
                    ]
                )
            ],
            candidates_argv([7]): [candidates(node(7))],
        },
    )
    assert dd._merged_head("o/r", MERGE_SHA, "main") == (f"{7:040x}", "7")


NO_BASE_TAIL = (
    " with no base repository; the deploy applies nothing. A re-run reads the same listing "
    f"unless GitHub changes it: apply the stacks {MERGE_SHA} changed by hand"
)


@pytest.mark.parametrize(
    ("pulls", "refusal"),
    [
        pytest.param(
            [{"number": 7}],
            f"::error::could not read which pull request merged {MERGE_SHA}: commits/"
            f"{MERGE_SHA}/pulls lists #7" + NO_BASE_TAIL,
            id="no-base",
        ),
        pytest.param(
            [{"number": 7, "base": {"repo": None}}],
            f"::error::could not read which pull request merged {MERGE_SHA}: commits/"
            f"{MERGE_SHA}/pulls lists #7" + NO_BASE_TAIL,
            id="null-repo",
        ),
        pytest.param(
            [{"number": 7, "base": {"repo": {"full_name": 1}}}],
            f"::error::could not read which pull request merged {MERGE_SHA}: commits/"
            f"{MERGE_SHA}/pulls lists #7" + NO_BASE_TAIL,
            id="not-a-string",
        ),
        pytest.param(
            [{"number": "7"}],
            f"::error::could not read which pull request merged {MERGE_SHA}: commits/"
            f"{MERGE_SHA}/pulls lists entry 1" + NO_BASE_TAIL,
            id="string-number",
        ),
        pytest.param(
            [{"number": True}],
            f"::error::could not read which pull request merged {MERGE_SHA}: commits/"
            f"{MERGE_SHA}/pulls lists entry 1" + NO_BASE_TAIL,
            id="bool-number",
        ),
        pytest.param(
            [{"number": 5, "base": {"repo": {"full_name": "o/r"}}}, {"number": "7"}],
            f"::error::could not read which pull request merged {MERGE_SHA}: commits/"
            f"{MERGE_SHA}/pulls lists entry 2" + NO_BASE_TAIL,
            id="second-entry",
        ),
    ],
)
def test_merged_head_refuses_an_entry_with_no_base_repository(monkeypatch, pulls, refusal):
    """An object entry whose base repository cannot be read refuses with a by-hand remedy, never
    drops, naming it `#<n>` or, with no integer number, `entry <i>` (1-based), before any read
    after the association. Mutations: skip entries that lack the field -- the merged listing
    is an unexpected call; call `_unreadable` without the remedy -- every case red;
    `enumerate(pulls)` from 0 -- second-entry red; `number is not None` for
    `type(number) is int` -- string-number red; `isinstance(number, int)` for
    `type(number) is int` -- bool-number red."""
    reads(monkeypatch, {ASSOC_ARGV: [json.dumps(pulls)]})
    with pytest.raises(SystemExit) as exc:
        dd._merged_head("o/r", MERGE_SHA, "main")
    assert exc.value.code == refusal


@pytest.mark.parametrize(
    ("answer", "cause"),
    [
        pytest.param(
            {"message": "x"},
            f"commits/{MERGE_SHA}/pulls did not answer a list",
            id="not-a-list",
        ),
        pytest.param(
            [{"number": 5, "base": {"repo": {"full_name": "o/r"}}}, "x"],
            f"commits/{MERGE_SHA}/pulls lists entry 2, which is not an object",
            id="not-an-object",
        ),
    ],
)
def test_merged_head_refuses_a_malformed_association_answer(monkeypatch, answer, cause):
    """A malformed association answer refuses with the transient remedy, before any read after
    the association. Mutations: route an entry that is not an object to the by-hand remedy --
    not-an-object red; drop the not-a-list check -- not-a-list red."""
    reads(monkeypatch, {ASSOC_ARGV: [json.dumps(answer)]})
    with pytest.raises(SystemExit) as exc:
        dd._merged_head("o/r", MERGE_SHA, "main")
    assert exc.value.code == (
        f"::error::could not read which pull request merged {MERGE_SHA}: {cause}; the deploy "
        "applies nothing. Re-run the deploy; a transient read succeeds"
    )


def test_merged_head_never_confirms_an_unmerged_candidate(monkeypatch, capsys):
    """An unmerged pull request whose `mergeCommit.oid` is this commit is no merge. Mutation:
    drop the `merged` test -- `(head, "6")`."""
    reads(
        monkeypatch,
        {
            ASSOC_ARGV: [assoc(6)],
            candidates_argv([6]): [candidates(node(6, merged=False))],
            listing_argv(): [EMPTY],
        },
    )
    assert dd._merged_head("o/r", MERGE_SHA, "main") == (MERGE_SHA, "")
    assert capsys.readouterr().err == push_warning("#6")


@pytest.mark.parametrize(
    ("listed", "answer", "warned"),
    [
        pytest.param([6], [node(6, merge=None, merged=False)], "#6", id="open"),
        pytest.param([8], [node(8, merge="f" * 40)], "#8", id="merged-elsewhere"),
        pytest.param(
            [8, 6], [node(6, merge=None, merged=False), node(8, merge="f" * 40)], "#8, #6", id="mix"
        ),
    ],
)
def test_merged_head_falls_through_to_the_merged_listing(
    monkeypatch, capsys, listed, answer, warned
):
    """No listed pull request has this merge commit (a direct push of a commit they contain), so
    the merged listing is read; empty, the deploy is a push and the warning names every listed
    number in listed order. Mutations: confirm a merged candidate on `merged` alone --
    merged-elsewhere maps #8; skip the merged listing -- its queued answer is never read."""
    calls = reads(
        monkeypatch,
        {
            ASSOC_ARGV: [assoc(*listed)],
            candidates_argv(sorted(listed)): [candidates(*answer)],
            listing_argv(): [EMPTY],
        },
    )
    assert dd._merged_head("o/r", MERGE_SHA, "main") == (MERGE_SHA, "")
    assert calls[-1] == listing_argv()
    assert capsys.readouterr().err == push_warning(warned)


def test_merged_head_warns_of_another_repositorys_entry_it_dropped(monkeypatch, capsys):
    """A dropped entry reads no candidate, and the warning still names it, by its repository's
    full name; a kept one stays `#<n>`. Mutations: name only the kept entries -- `listed #7`;
    print every entry as `#<n>` -- `#7, #5`."""
    entries = [
        {"number": 7, "base": {"repo": {"full_name": "o/r"}}},
        {"number": 5, "base": {"repo": {"full_name": "fork/r"}}},
    ]
    reads(
        monkeypatch,
        {
            ASSOC_ARGV: [json.dumps(entries)],
            candidates_argv([7]): [candidates(node(7, merge=None, merged=False))],
            listing_argv(): [EMPTY],
        },
    )
    assert dd._merged_head("o/r", MERGE_SHA, "main") == (MERGE_SHA, "")
    assert capsys.readouterr().err == push_warning("#7, fork/r#5")


def test_merged_head_falls_back_to_the_merged_pull_that_merged_it(monkeypatch):
    """Every association read is empty; the merged listing holds the pull request whose merge
    commit this is, beside a later one. Mutation: drop the fallback call -- `(MERGE_SHA, "")`."""
    reads(
        monkeypatch,
        {ASSOC_ARGV: ["[]"] * 3, listing_argv(): [listing(node(9, merge="f" * 40), node(7))]},
    )
    assert dd._merged_head("o/r", MERGE_SHA, "main") == (f"{7:040x}", "7")


def test_merged_head_warns_once_when_no_pull_request_records_the_merge(monkeypatch, capsys):
    """A direct push: three empty polls 2 s apart, then an empty merged listing. One warning,
    compared whole, on stderr before the return. Mutation: any word of the warning -- red."""
    slept = []
    calls = reads(monkeypatch, {ASSOC_ARGV: ["[]"] * 3, listing_argv(): [EMPTY]})
    monkeypatch.setattr(dd.time, "sleep", slept.append)
    assert dd._merged_head("o/r", MERGE_SHA, "main") == (MERGE_SHA, "")
    assert (calls, slept) == ([ASSOC_ARGV] * 3 + [listing_argv()], [2, 2])
    assert capsys.readouterr().err == WARNING + "\n"


def test_merged_head_lists_the_merged_pulls_of_a_quoted_branch(monkeypatch, capsys):
    """GraphQL takes the branch as a variable, so `base=` carries it whole and unquoted; the
    warning names it as workflow-command data, so its `%` reads `%25`. Mutations: URL-quote
    the branch -- `base=release%2F50%25`, an unexpected call; drop `command_data` from the
    warning -- `release/50%`."""
    reads(monkeypatch, {ASSOC_ARGV: ["[]"], listing_argv("release/50%"): [EMPTY]})
    assert dd._merged_head("o/r", MERGE_SHA, "release/50%", _attempts=1) == (MERGE_SHA, "")
    assert capsys.readouterr().err == push_warning("none", branch="release/50%25")


def test_merged_head_retries_a_transient_failure_of_the_merged_listing(monkeypatch):
    """One 502 on the merged listing is retried, not raised. Mutation: read it without
    `retried` -- the 502 refuses."""
    reads(
        monkeypatch,
        {
            ASSOC_ARGV: ["[]"],
            listing_argv(): [failed(listing_argv(), "HTTP 502: Bad Gateway"), listing(node(7))],
        },
    )
    assert dd._merged_head("o/r", MERGE_SHA, "main", _attempts=1) == (f"{7:040x}", "7")


def test_a_persistent_5xx_on_the_merged_listing_costs_three_reads(monkeypatch, capsys):
    """The listing retries inside `graphql_read` only, its refusal on one line, so no caller can
    read it as transient again. Mutation: call without `retried` in `graphql_read` -- one
    listing call, no sleep."""
    error = failed(listing_argv(), "HTTP 502")
    calls = reads(monkeypatch, {ASSOC_ARGV: ["[]"], listing_argv(): [error] * 9})
    sleeps = []
    monkeypatch.setattr(_shipmate, "_sleep", sleeps.append)
    with pytest.raises(SystemExit) as exc:
        dd._merged_head("o/r", MERGE_SHA, "main", _attempts=1)
    command = f"command failed (1): {' '.join(listing_argv())}"
    assert (exc.value.code, calls, sleeps, capsys.readouterr().err) == (
        unreadable(f"could not read the merged pull requests into main ({command} | HTTP 502)"),
        [ASSOC_ARGV] + [listing_argv()] * 3,
        [2, 5],
        f"::notice::{command}%0AHTTP 502\n" * 2,
    )


def test_merged_head_retries_until_pulls_populated(monkeypatch):
    """`commits/{sha}/pulls` can return [] for a few seconds after the push (association
    lag), so it polls rather than give up on the first empty answer. Mutation: read once --
    the merged listing is an unexpected call."""
    slept = []
    calls = reads(
        monkeypatch,
        {ASSOC_ARGV: ["[]", "[]", assoc(7)], candidates_argv([7]): [candidates(node(7))]},
    )
    monkeypatch.setattr(dd.time, "sleep", slept.append)
    assert dd._merged_head("o/r", MERGE_SHA, "main", _attempts=5) == (f"{7:040x}", "7")
    assert (calls, slept) == ([ASSOC_ARGV] * 3 + [candidates_argv([7])], [2, 2])


def _cell(stack, env="dev-eu"):
    # The whole row `full_tree` emits, `workload` included: a double that omits a key the
    # real builder always adds cannot fail on a guard that pins the row shape, and the table
    # path keys its workload tier on that key.
    return {"stack": stack, "environment": env, "workload": ""}


def _listing_answer(checks, total, head):
    """`_run_main`'s answer to a page of `head`'s counted App listing: `checks`, 100 to a page,
    each page's `total_count` `total` when given, else the number of `checks`; None for any
    other path."""
    prefix = LISTING_PATH.replace(HEAD, head)

    def answer(path):
        if not path.startswith(prefix):
            return None
        page = int(path.removeprefix(prefix))
        count = len(checks) if total is None else total
        return json.dumps(
            {"total_count": count, "check_runs": checks[(page - 1) * 100 : page * 100]}
        )

    return answer


def _lock_answer(locks):
    """`_run_main`'s answer to a lock-ref or lock-commit path under its `locks` keyword, None
    for any other path. The cells one holder locks share one commit, as one acquisition's do."""
    shas, commits = {}, {}
    for (stack, env), holder in locks.items() if isinstance(locks, dict) else ():
        sha = shas.setdefault((stack, env) if holder is None else holder, f"{len(shas) + 1:040x}")
        commits.setdefault(sha, (holder, []))[1].append((stack, env))

    def answer(path):
        if not path.startswith(
            ("repos/acme/iac/git/matching-refs/", "repos/acme/iac/git/commits/")
        ):
            return None
        if isinstance(locks, BaseException):
            raise locks
        if path.startswith("repos/acme/iac/git/commits/"):
            holder, cells = commits[path.rsplit("/", 1)[1]]
            listed = [{"env": e, "stack": s} for s, e in sorted(cells, key=lambda c: (c[1], c[0]))]
            record = {"pr": holder, "acquisition": "1.1", "cells": listed}
            message = json.dumps(record) if holder is not None else "not a lock record"
            return json.dumps({"committer": {"date": "2026-10-24T00:00:00Z"}, "message": message})
        env = path.removeprefix("repos/acme/iac/git/matching-refs/shipmate/locks/").rstrip("/")
        return json.dumps(
            [
                {"ref": dd.ad.cl.ref_name(e, s), "object": {"type": "commit", "sha": sha}}
                for sha, (_, cells) in commits.items()
                for s, e in cells
                if e == env
            ]
        )

    return answer


def _stub_merged_head(monkeypatch, pull_reads, answer, run):
    """`_run_main`'s `_merged_head`: a double returning `answer`, or with `pull_reads` the real
    one reading through `run` without sleeping, its GraphQL reads included. Apart from
    `_run_main` to keep it under C901."""
    if pull_reads is None:
        monkeypatch.setattr(dd, "_merged_head", lambda repo, merge_sha, branch: answer)
    else:
        monkeypatch.setattr(dd, "_gh_json", functools.partial(dd._gh_json, run=run))
        monkeypatch.setattr(dd, "pull_merges", functools.partial(dd.pull_merges, run=run))
        monkeypatch.setattr(dd, "_merged_pulls", functools.partial(dd._merged_pulls, run=run))
        monkeypatch.setattr(dd.time, "sleep", lambda s: None)


def _in_flight(stack, env="dev-eu", url=RUN_PAGE + HOLDER, **kw):
    """An App apply check a release flipped to `in_progress`, naming run page `url`."""
    return {**_apply_check(stack, env, **kw), "status": "in_progress", "details_url": url}


def _holder(status, jobs=None, total=None, attempt=1, again=None):
    """`_run_main`'s `runs`: run `HOLDER` read with `status` on `attempt`, and `jobs` as its
    one-page jobs listing advertising `total` jobs (default: as many as it holds). `again`, a run
    object or an exception, answers the second run read (default: the first answer again)."""
    first = json.dumps({"id": int(HOLDER), "status": status, "run_attempt": attempt})
    second = first if again is None else again
    if isinstance(second, dict):
        second = json.dumps({"id": int(HOLDER), **second})
    answers = {RUN_PATH: [first, second]}
    if jobs is not None:
        count = len(jobs) if total is None else total
        rows = [{"id": i, **j} for i, j in enumerate(jobs, 1)]
        answers[JOBS_PATH] = json.dumps({"total_count": count, "jobs": rows})
    return answers


def _answer(runs, path):
    """`_run_main`'s answer to `path` from `runs`: its text, or its exception raised. A list
    answers each read with its next item, popped from that list, and every later read with its
    last; `_run_main` passes its own copy of each list, so a parametrized case keeps its data."""
    held = (runs or {}).get(path)
    if isinstance(held, list):
        held = held.pop(0) if len(held) > 1 else held[0]
    if isinstance(held, BaseException):
        raise held
    return held


def _run_main(
    tmp_path,
    monkeypatch,
    *,
    cells,
    checks,
    urls=None,
    deps=None,
    order=None,
    table=None,
    reads=None,
    stacks=None,
    head=HEAD,
    pr_number="7",
    tag_reads=None,
    dot=None,
    locks=None,
    pull_reads=None,
    runs=None,
    attempt="1",
    checks_total=None,
    changed=frozenset(),
):
    """main() over the merged pull request's head, with every GitHub and Terramate call
    stubbed. Without `pull_reads`, `_merged_head` is stubbed rather than fed, so the only `gh api`
    paths collected into `urls` are the ones the work set itself asks for; `head` and `pr_number`
    are what the stub returns.

    `stacks`, a `{stack: [tags]}` map, runs the real `compute_cells` over that tree instead of
    the double, and leaves `cells` unused. Without it, `all_tags` tags each stack of `cells`
    with the env of each of its cells. Each `all_tags` call appends the map it answers to
    `tag_reads` when one is given.

    `order` is folded into the stubbed table rather than stubbed on `wv`: the ordering map is
    a field of the mapping this path loads, so a double on the reader would mask a caller
    that stopped passing the table. One entry is appended to `reads` per `read_table` call.

    `dot`, run-graph text, keeps `run_graph_deps` real and answers its Terramate call; `deps`
    otherwise replaces the run-graph.

    `locks`, a `{(stack, env): holder}` map, answers the lock refs the real `cell-lock` reads
    (none by default); a `None` holder's commit carries no lock record, as an unknown holder's
    does. An exception for `locks` is raised by every lock-ref read instead.

    `pull_reads`, a `{path: JSON text}` map, leaves `_merged_head` real on `GITHUB_SHA` =
    `head` and branch `main`, and answers its reads by path; those reads land in `urls` too, and
    `pr_number` is unused.

    `runs`, a `{path: JSON text or exception}` map, answers the holding-run reads by path; an
    exception is raised by every read of its path.

    `attempt` is this run's `GITHUB_RUN_ATTEMPT`, set here because CI runs this suite inside a
    workflow run whose own attempt is in the environment.

    `checks` must carry distinct ids, as GitHub's do; `_listing_answer` serves them unchanged,
    under `checks_total`.

    `changed`, a set of stacks or a double, answers `build-matrix.config_changed_stacks`, which
    would otherwise reach real git.

    Returns the parsed GITHUB_OUTPUT."""
    out = tmp_path / "out.txt"
    for k, v in {
        "GITHUB_REPOSITORY": "acme/iac",
        "GITHUB_SHA": "merge123" if pull_reads is None else head,
        "GITHUB_REF_NAME": "main",
        "GITHUB_OUTPUT": str(out),
        "SHIPMATE_APP_ID": APP_ID,
        "GITHUB_SERVER_URL": "https://github.com",
        "GITHUB_RUN_ID": OWN_RUN,
        "GITHUB_RUN_ATTEMPT": attempt,
    }.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("SHIPMATE_BASE_SHA", raising=False)
    stub_read_table(monkeypatch, (dd.bm.ec,), table, order, reads=reads)
    ids = [c.get("id") for c in checks]
    assert len(set(ids)) == len(ids), f"check ids must be distinct: {ids}"
    jsonl = "\n".join(json.dumps(c) for c in checks)
    # A copy per call, so `_answer` never consumes a parametrized case's own lists.
    runs = {k: list(v) if isinstance(v, list) else v for k, v in (runs or {}).items()}
    lock_answer = _lock_answer(locks)
    listing = _listing_answer(checks, checks_total, head)

    def _run(args):
        # Every terramate call must be stubbed, because CI installs uv alone: a real
        # invocation passes on a developer machine and fails there.
        assert args[0] == "gh", args
        # A GraphQL read names no `repos/` path; `pull_reads` keys the merged listing by its
        # `-f base=` field, and a candidate read, which has none, fails the test.
        path = next((a for a in args if a.startswith(("repos/", "base="))), None)
        assert path is not None, f"unkeyed read: {args}"
        if urls is not None:
            urls.append(path)
        return (
            _answer(runs, path)
            or (pull_reads or {}).get(path)
            or lock_answer(path)
            or listing(path)
            or jsonl
        )

    _stub_merged_head(monkeypatch, pull_reads, (head, pr_number), _run)
    compare = changed if callable(changed) else lambda head, merge, pr_number: set(changed)
    monkeypatch.setattr(dd.bm, "config_changed_stacks", compare)
    # `compute_cells` returns (env->workloads map, rows, tree names, unmanaged stacks, reported
    # unmanaged stacks); a double returning fewer unpacks into the wrong names and fails somewhere
    # unrelated.
    if stacks is None:
        monkeypatch.setattr(
            dd.bm,
            "compute_cells",
            lambda all_stacks=False, base="", tags="", tag_map=None: (
                {c["environment"]: frozenset({c["workload"]} - {""}) for c in cells},
                cells,
                [{"environment": c["environment"], "stack": c["stack"]} for c in cells],
                [],
                [],
            ),
        )
        tags = {}
        for c in cells:
            tags.setdefault(c["stack"], []).append(f"env/{c['environment']}")
    else:
        monkeypatch.setattr(dd.bm, "_list_stacks", lambda all_stacks, base: list(stacks))
        tags = stacks
    reads = [] if tag_reads is None else tag_reads

    def all_tags():
        reads.append(tags)
        return tags

    monkeypatch.setattr(dd.bm, "all_tags", all_tags)
    # The check-run listing is fetched through apply-detect's own `_run`, and the tree walk
    # through deploy-detect's build-matrix. Both are stubbed so a `gh api` call from either
    # module lands in `urls`.
    runner = _run
    if dot is None:
        stubbed = deps or {c["stack"]: set() for c in cells}
        monkeypatch.setattr(dd.bm, "run_graph_deps", lambda: stubbed)
    else:
        runner = answering_run_graph(_run, dot)
    monkeypatch.setattr(dd.ad, "_run", runner)
    monkeypatch.setattr(dd.bm, "_run", runner)
    forbid_shared_runner(monkeypatch)
    dd.main()
    return github_outputs(out)


def test_main_reads_the_head_listing_once_and_makes_no_plan_run_lookup(tmp_path, monkeypatch):
    """The post-merge path resolves no plan run from the plan workflow's runs, and it reads the
    head's check-run listing exactly once: two reads of one listing disagree when a re-plan
    lands between them, re-opening a name the first read saw completed while the cell still
    carries the first read's record. Whole-list comparison against a hand-written constant, so
    a reinstated `actions/workflows/plan.yml/runs` lookup and a second fetch of the listing
    each redden this one assertion."""
    urls = []
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        cells=[_cell("stacks/app")],
        checks=[_apply_check("stacks/app", cells=1)],
        urls=urls,
    )
    assert len(wave_cells(parsed)) == 1  # Not vacuous: a cell exists.
    assert urls == [CHECK_RUNS_URL, LOCKS_URL]


def test_main_writes_an_empty_pr_number_for_a_push_with_no_pull_request(tmp_path, monkeypatch):
    """An empty `pr_number` skips the summary's lock release. Mutation: write `pr_number` as
    `pr_number or head` -- the head SHA is written instead."""
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        cells=[_cell("stacks/app")],
        checks=[_apply_check("stacks/app", cells=1)],
        pr_number="",
    )
    assert (parsed["head_sha"], parsed["pr_number"]) == (HEAD, "")


def test_main_refuses_a_malformed_merged_head_before_any_api_read(tmp_path, monkeypatch):
    """The merged head is interpolated into the check-run listing's URL, so a malformed one
    is refused before any `gh api` path is requested.

    Mutation: delete the `validate_head_sha` call -- `check_runs` refuses instead, with its
    `head SHA` message. Mutation: move the call after `app_check_runs` -- the same."""
    urls = []
    with pytest.raises(SystemExit) as exc_info:
        _run_main(
            tmp_path,
            monkeypatch,
            cells=[_cell("stacks/app")],
            checks=[_apply_check("stacks/app", cells=1)],
            urls=urls,
            head="1/../../x",
        )
    assert str(exc_info.value) == (
        "::error::the deploy's head SHA (the merged pull request's head from "
        "commits/merge123/pulls or the merged pull requests into main, else GITHUB_SHA) must be "
        "a 40-char lowercase hex SHA (got: '1/../../x')"
    )
    assert urls == []


def test_main_gives_each_cell_the_plan_run_its_own_check_names(tmp_path, monkeypatch):
    # The recovery shape: dev-us was re-planned by a later run while dev-eu is still named by
    # the first. Each applies from the run that planned it, so one shared id -- all a
    # plan-workflow-runs lookup can give -- is not enough.
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        cells=[_cell("stacks/app", "dev-eu"), _cell("stacks/app", "dev-us")],
        checks=[
            _apply_check("stacks/app", "dev-eu", plan_run="111", cells=1, id=1),
            _apply_check("stacks/app", "dev-us", plan_run="222", cells=1, id=2),
        ],
    )
    assert sorted((c["environment"], c["plan_run_id"]) for c in wave_cells(parsed)) == [
        ("dev-eu", "111"),
        ("dev-us", "222"),
    ]


def test_main_refuses_a_cell_whose_check_records_no_plan_text_digest(tmp_path, monkeypatch):
    """Through this detect's own entry point, for the same reason as the missing-run refusal:
    nobody is watching a post-merge run, so a call site that stopped passing the digests would
    apply every cell unverified with nothing said. The cell HAS a usable plan run, so the
    missing-run refusal cannot absorb this one."""
    with pytest.raises(SystemExit) as exc_info:
        _run_main(
            tmp_path,
            monkeypatch,
            cells=[_cell("stacks/app", "dev-eu"), _cell("stacks/app", "dev-us")],
            checks=[
                _apply_check("stacks/app", "dev-eu", plan_run="42", cells=1, id=1),
                _apply_check(
                    "stacks/app", "dev-us", plan_run="43", plan_sha256=None, cells=1, id=2
                ),
            ],
        )
    assert str(exc_info.value) == (
        "::error::apply aborted: no plan-text digest recorded for shipmate / apply / dev-us / "
        "stacks/app: the reviewed plan text cannot be checked against the plan that would be "
        "applied, so this apply is refused rather than run unverified. Re-plan these stacks on "
        "their pull request, then apply again; if that pull request has already merged, a new pull "
        "request touching them plans and applies them afresh."
    )


def test_main_refuses_a_run_that_declares_more_cells_than_it_published(tmp_path, monkeypatch):
    """Each diff cell has its check, so the missing-run refusal stays silent; run 42 declares a
    third cell this deploy cannot see, and the remedy is a new pull request, never a re-run of
    the merged pull request's plan run. Mutations: delete the `refuse_incomplete` call in
    `with_plan_runs` -- both cells deploy, red; `merged=pr_number is not None` -- the re-run
    remedy, red."""
    with pytest.raises(SystemExit) as exc_info:
        _run_main(
            tmp_path,
            monkeypatch,
            cells=[_cell("stacks/app"), _cell("stacks/dns")],
            checks=[
                _apply_check("stacks/app", plan_run="42", cells=3),
                _apply_check("stacks/dns", plan_run="42", cells=3, id=2),
            ],
        )
    assert str(exc_info.value) == partial_message(
        "plan run 42 published 2 apply checks for 3 planned cells, holding back "
        "shipmate / apply / dev-eu / stacks/app, shipmate / apply / dev-eu / stacks/dns",
        rerun=True,
        merged=True,
    )


def test_main_refuses_a_cell_whose_check_records_no_plan_run(tmp_path, monkeypatch):
    # The loud refusal this path most needs: nobody is watching a post-merge run, so a default
    # would apply a cell from nowhere and a skip would leave the check pending with nothing
    # said. The message names the cell to re-plan.
    with pytest.raises(SystemExit) as exc_info:
        _run_main(
            tmp_path,
            monkeypatch,
            cells=[_cell("stacks/app", "dev-eu"), _cell("stacks/app", "dev-us")],
            checks=[
                _apply_check("stacks/app", "dev-eu", plan_run="42", cells=1, id=1),
                _check(
                    name="shipmate / apply / dev-us / stacks/app",
                    status="queued",
                    conclusion=None,
                    external_id="b" * 64,
                    id=2,
                ),
            ],
        )
    assert str(exc_info.value) == (
        "::error::apply aborted: no plan run recorded for shipmate / apply / dev-us / stacks/app: "
        "the apply check names no plan run to apply from (post-merge, the cell may have no apply "
        "check at all), so the apply is refused. Re-plan these stacks on their pull request, "
        "then apply again; if that pull request has already merged, a new pull request "
        "touching them plans and applies them afresh."
    )


def test_main_warns_of_an_unmapped_merge_before_refusing_its_record_less_cell(
    tmp_path, monkeypatch, capsys
):
    """No pull request maps the merge, so it deploys as a push: through `run_annotated`, the
    one stream the runner's log interleaves, stderr holds the warning and then the push path's
    refusal of its pending cell, whose check records no plan run, compared whole.
    Mutation: write the warning to stdout -- stderr holds the refusal alone.
    Mutation: print the warning from `main` after `with_plan_runs` -- the same.
    Mutation: make the lock read fail -- its failure is raised instead of the refusal."""
    main = dd.main
    monkeypatch.setattr(dd, "main", lambda: dd.run_annotated(main))
    with pytest.raises(SystemExit) as exc_info:
        _run_main(
            tmp_path,
            monkeypatch,
            cells=[_cell("stacks/app")],
            checks=[
                _check(
                    name="shipmate / apply / dev-eu / stacks/app",
                    status="queued",
                    conclusion=None,
                    external_id="b" * 64,
                )
            ],
            pull_reads={f"repos/acme/iac/commits/{HEAD}/pulls": "[]", "base=main": EMPTY},
        )
    assert exc_info.value.code == 1
    assert capsys.readouterr().err == push_warning("none", HEAD) + (
        "::error::apply aborted: no plan run recorded for shipmate / apply / dev-eu / stacks/app: "
        "the apply check names no plan run to apply from (post-merge, the cell may have no apply "
        "check at all), so the apply is refused. Re-plan these stacks on their pull request, "
        "then apply again; if that pull request has already merged, a new pull request "
        "touching them plans and applies them afresh.\n"
    )


def test_main_lets_a_record_less_completed_check_through(tmp_path, monkeypatch):
    """dev-us was applied pre-merge and its completed check carries a bare-hex record. The
    attachment runs after the pending filter, so an applied cell never refuses the deploy."""
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        cells=[_cell("stacks/app", "dev-eu"), _cell("stacks/app", "dev-us")],
        checks=[
            _apply_check("stacks/app", "dev-eu", plan_run="42", cells=1, id=1),
            _check(name="shipmate / apply / dev-us / stacks/app", external_id="b" * 64, id=2),
        ],
    )
    assert [c["environment"] for c in wave_cells(parsed)] == ["dev-eu"]


def test_main_refuses_a_cell_whose_only_check_is_named_stack_first(tmp_path, monkeypatch):
    """A completed `shipmate / apply / stacks/app / dev` with a valid record is not the cell's
    check, so the cell stays pending and refuses for want of a record. Mutation: `filter_pending`
    also treats `shipmate / apply / <stack> / <env>` as done -- the deploy applies nothing and does
    not refuse."""
    old = {
        **_apply_check("stacks/app", "dev", plan_run="42", cells=1),
        "name": "shipmate / apply / stacks/app / dev",
        "status": "completed",
        "conclusion": "success",
    }
    with pytest.raises(SystemExit) as exc_info:
        _run_main(tmp_path, monkeypatch, cells=[_cell("stacks/app", "dev")], checks=[old])
    assert str(exc_info.value) == (
        "::error::apply aborted: no plan run recorded for shipmate / apply / dev / stacks/app: the "
        "apply check names no plan run to apply from (post-merge, the cell may have no apply "
        "check at all), so the apply is refused. Re-plan these stacks on their pull request, "
        "then apply again; if that pull request has already merged, a new pull request "
        "touching them plans and applies them afresh."
    )


def test_a_transposed_one_segment_cell_reads_the_stack_first_check_as_its_own(
    tmp_path, monkeypatch
):
    """Pins a stated limit so that any change to it is seen: `shipmate / apply / dns / dev-us`,
    written stack first for stack `dns` in `dev-us`, is also the env-first name of stack `dev-us` in
    env `dns`, so that cell reads as applied and the deploy neither applies nor refuses it.
    Records carry no cell identity, so nothing tells the two apart. Mutations: `filter_pending`
    keeps the `dev-us` / `dns` cell pending -- the whole output changes; write `expected` and
    `expected_count` only when `pending` is non-empty -- red."""
    done = {
        **_apply_check("dev-us", "dns", plan_run="42", cells=1),
        "status": "completed",
        "conclusion": "success",
    }
    parsed = _run_main(tmp_path, monkeypatch, cells=[_cell("dev-us", "dns")], checks=[done])
    assert parsed == {
        "head_sha": HEAD,
        "pr_number": "7",
        "push": '{"stacks": ["dev-us"], "outside": true}',
        "lanes": "[]",
        "levels": "[]",
        "projections": "[]",
        "empty": "true",
        "expected": "[]",
        "expected_count": "0",
        "warm": '[{"stack": "", "tf_vars": {}}]',
        "max_parallel": "10",
    }


def test_main_queues_an_in_progress_check_as_pending(tmp_path, monkeypatch):
    """A pre-merge release flips a check to `in_progress`; a run that ended before applying its
    cell leaves it there, and the merge deploy owns it. Mutation: `ag.done_names` counts any
    non-`queued` status as done -> dev-us is dropped."""
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        cells=[_cell("stacks/app", "dev-eu"), _cell("stacks/app", "dev-us")],
        checks=[
            _apply_check("stacks/app", "dev-eu", plan_run="42", cells=2),
            _in_flight("stacks/app", "dev-us", plan_run="42", cells=2, id=2),
        ],
        runs=_holder(
            "completed",
            [
                _job(
                    name="deploy / waves / L0-W0 / dev-us / stacks/app / apply",
                    steps=[],
                    conclusion="cancelled",
                    runner_id=0,
                )
            ],
        ),
    )
    assert [c["environment"] for c in wave_cells(parsed)] == ["dev-eu", "dev-us"]


def test_main_notice_reports_the_no_op_evidence(tmp_path, monkeypatch, capsys):
    # A no-op post-merge deploy is indistinguishable from a broken work set without these
    # counts, and acceptance reads them off this one line. Whole line against a hand-written
    # constant, so a dropped field reddens here.
    _run_main(
        tmp_path,
        monkeypatch,
        cells=[_cell("stacks/app", "dev-eu"), _cell("stacks/dns", "dev-eu")],
        checks=[
            _apply_check("stacks/app", "dev-eu", plan_run="42", cells=1, id=1),
            _check(name="shipmate / apply / dev-eu / stacks/dns", id=2),
        ],
    )
    assert (
        f"::notice title=deploy-detect::base= head={HEAD} cells=2 completed=1 pending=1 "
        "lanes=1 counts=[[1]] empty=False" in capsys.readouterr().out.splitlines()
    )


#: What a deploy that refuses at its check-run listing has written.
HEAD_ONLY = {
    "head_sha": HEAD,
    "pr_number": "7",
    "push": '{"stacks": ["stacks/app"], "outside": true}',
}

#: `app_check_runs`' refusal of a row it cannot attribute or read, on `HEAD`.
UNREADABLE_ROW = (
    f"::error::the check-run listing on {HEAD} holds a row that is not the shipmate App's or "
    "has no valid id, name, status or conclusion"
)


def test_a_forged_completed_check_does_not_mark_a_cell_applied(tmp_path, monkeypatch):
    """A completed+success check of the same name from another identity (github-actions, app id
    15368), newer than the App's pending one, in the App-scoped listing refuses the deploy
    rather than counting the cell applied, and writes no wave. This is the behavioural pin on
    the threading test_detect_app_scoping only sees structurally.

    Mutation: drop the `app.id` checks in `app_check_runs` -- `from_app` drops the row and
    the cell queues."""
    with pytest.raises(SystemExit) as exc:
        _run_main(
            tmp_path,
            monkeypatch,
            cells=[_cell("stacks/app")],
            checks=[
                _apply_check("stacks/app", cells=1),
                _check(name="shipmate / apply / dev-eu / stacks/app", id=2, app={"id": 15368}),
            ],
        )
    assert str(exc.value) == UNREADABLE_ROW
    assert github_outputs(tmp_path / "out.txt") == HEAD_ONLY


def test_an_unattributed_newer_check_refuses_the_deploy(tmp_path, monkeypatch):
    """A newer pending row of the cell's name with no `app` behind an older `success` refuses
    the deploy and writes no wave: dropped, it would leave the older `success` the newest.

    Mutation: drop the `app.id` checks in `app_check_runs` -- the cell counts as applied and
    the deploy writes `empty=true`."""
    newer = _apply_check("stacks/app", cells=1, id=2)
    del newer["app"]
    with pytest.raises(SystemExit) as exc:
        _run_main(
            tmp_path,
            monkeypatch,
            cells=[_cell("stacks/app")],
            checks=[_check(name="shipmate / apply / dev-eu / stacks/app"), newer],
        )
    assert str(exc.value) == UNREADABLE_ROW
    assert github_outputs(tmp_path / "out.txt") == HEAD_ONLY


def test_a_short_listing_refuses_the_deploy(tmp_path, monkeypatch):
    """A listing that returns fewer rows than its `total_count` refuses and writes no wave:
    the omitted row can be the newer pending check behind an older `success`.

    Mutation: read `ad._check_run_lines` again -- the cell counts as applied and the deploy
    writes `empty=true`."""
    with pytest.raises(SystemExit) as exc:
        _run_main(
            tmp_path,
            monkeypatch,
            cells=[_cell("stacks/app")],
            checks=[_check(name="shipmate / apply / dev-eu / stacks/app")],
            checks_total=2,
        )
    assert str(exc.value) == f"::error::the check-run listing on {HEAD} is incomplete"
    assert github_outputs(tmp_path / "out.txt") == HEAD_ONLY


def test_main_emits_the_dag_shape_notice(tmp_path, monkeypatch, capsys):
    # The post-merge path is where a flat DAG applies the whole repository at once, so this is
    # the run that most needs the line. deploy-detect has its own main(), and importing
    # apply-detect emits nothing on its own.
    _run_main(
        tmp_path,
        monkeypatch,
        cells=[_cell("stacks/a")],
        checks=[_apply_check("stacks/a", cells=1)],
        deps={"stacks/a": set(), "stacks/b": {"stacks/a"}},
    )
    assert (
        "::notice::2 stacks, 1 after edges, 2 dependency levels; 1 stacks would apply concurrently"
        in capsys.readouterr().out.splitlines()
    )


def test_main_prints_the_dag_shape_notice_before_a_stage_count_refusal(
    tmp_path, monkeypatch, capsys
):
    """The notice is the line that explains a run of more stages than a matrix holds, so it
    prints before `stage_outputs` refuses.

    Mutation: print the DAG-shape notice after `stage_outputs` -- the notice is missing.
    """
    stacks = [f"stacks/s{i}" for i in range(257)]
    with pytest.raises(SystemExit, match="spans 257 stages"):
        _run_main(
            tmp_path,
            monkeypatch,
            cells=[_cell(s) for s in stacks],
            checks=[_apply_check(s, cells=257, id=i + 1) for i, s in enumerate(stacks)],
            deps={s: ({stacks[i - 1]} if i else set()) for i, s in enumerate(stacks)},
        )
    assert capsys.readouterr().out.splitlines() == [
        (
            "::notice::257 stacks, 256 after edges, 257 dependency levels; "
            "1 stacks would apply concurrently"
        )
    ]


#: A table whose `dev` cells each carry 234,000 characters of `tf_vars`, a full-row field: two
#: such cells' stage outputs total about 468,000 characters, under the 500,000 cap alone.
_LONG_TABLE = {"layout": "folder", "environments": {"dev": {"vars": {"TF_VAR_pad": "v" * 234_000}}}}

#: A `push` of 60,000 characters, inside `PUSH_CAP`, written before the stage outputs.
_LONG_PUSH = '{"stacks": ["' + "p" * 59_960 + '"], "outside": false}'


def _long_deploy(tmp_path, monkeypatch):
    stacks = ["stacks/a", "stacks/b"]
    return _run_main(
        tmp_path,
        monkeypatch,
        cells=[_cell(s, "dev") for s in stacks],
        checks=[_apply_check(s, "dev", cells=2, id=i + 1) for i, s in enumerate(stacks)],
        table=_LONG_TABLE,
    )


def test_main_writes_stage_outputs_under_the_output_cap(tmp_path, monkeypatch):
    """The no-refusal side of the over-cap test below. Mutation: `OUTPUT_CAP = 400_000` --
    refuses, red."""
    parsed = _long_deploy(tmp_path, monkeypatch)
    assert [lane["counts"] for lane in json.loads(parsed["lanes"])] == [[2]]


def test_main_refuses_when_the_earlier_push_carries_the_outputs_over_the_cap(tmp_path, monkeypatch):
    """The required stage outputs fit alone; with the `push` written earlier in the step they
    cross the cap, which counts no `warm`. The early writes stay, so a refused deploy's summary
    still has its head.

    Mutations: count only the current call's outputs in `write_outputs` -- no refusal, red;
    drop the cap check -- no refusal, red."""
    monkeypatch.setattr(dd, "push_stacks", lambda *_: _LONG_PUSH)
    with pytest.raises(SystemExit) as exc:
        _long_deploy(tmp_path, monkeypatch)
    assert str(exc.value) == (
        "::error::the outputs for 2 cells total 529449 characters (> 500000), past what a "
        "job's outputs carry; split the change."
    )
    assert github_outputs(tmp_path / "out.txt") == {
        "head_sha": HEAD,
        "pr_number": "7",
        "push": _LONG_PUSH,
    }


def test_main_writes_no_cells_output(tmp_path, monkeypatch):
    """deploy.yml reads no `cells`, `bindings`, `lock_in_entry` or `one_cell`, and they would
    count against the output cap; `expected` and `expected_count` are written with the rest.
    Mutations: write `stage_outputs`' `cells` again -- red; its `bindings` -- red; its
    `lock_in_entry` -- red; its `one_cell` -- red; add `stages["projections"]` to the `del` --
    red."""
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        cells=[_cell("stacks/app", "dev")],
        checks=[_apply_check("stacks/app", "dev", cells=1)],
    )
    assert sorted(parsed) == [
        "empty",
        "expected",
        "expected_count",
        "head_sha",
        "lanes",
        "levels",
        "max_parallel",
        "pr_number",
        "projections",
        "push",
        "warm",
    ]


#: Cell A's one queued check; cell B's queued check (3) behind a newer `failure` (9) of the same
#: record, which `with_plan_runs` reads; cell C's record match (8) and its older same-PR unfinished
#: duplicate (4). Listed out of id order.
_BOUND_CHECKS = [
    _apply_check("stacks/c", cells=3, id=8),
    {**_apply_check("stacks/b", cells=3, id=9), "status": "completed", "conclusion": "failure"},
    _apply_check("stacks/a", cells=3, id=5),
    _apply_check("stacks/c", plan_run="123400", cells=3, id=4),
    _apply_check("stacks/b", cells=3, id=3),
]


def _bound_deploy(tmp_path, monkeypatch):
    return _run_main(
        tmp_path,
        monkeypatch,
        cells=[_cell(s) for s in ("stacks/a", "stacks/b", "stacks/c")],
        checks=_BOUND_CHECKS,
    )


def _snapshot_ids(stage_maps):
    """The ascending ids `apply-snapshot` binds over `stage_maps`, JSON strings of stage maps,
    from `_BOUND_CHECKS`."""
    ids = []
    for text in stage_maps:
        waves = json.loads(text)
        bound = snap.by_wave(waves, snap.snapshot(waves, _BOUND_CHECKS, APP_ID))
        ids += [i for names in bound.values() for v in names.values() for i in v]
    return sorted(ids)


def test_expected_is_what_the_stage_snapshots_bind(tmp_path, monkeypatch):
    """`expected` holds the ids `apply-snapshot` binds over the `projections` the stages read,
    and over `levels`; `expected_count` counts them. Mutations: bind `latest_by_name`'s id per
    name -- B and C red; bind only the record match -- C red."""
    parsed = _bound_deploy(tmp_path, monkeypatch)
    ids = _snapshot_ids(json.loads(parsed["projections"]))
    assert ids == _snapshot_ids(json.loads(parsed["levels"]))
    assert json.loads(parsed["expected"]) == ids
    assert parsed["expected_count"] == str(len(ids))


def test_expected_is_the_compact_ascending_id_list(tmp_path, monkeypatch):
    """Mutations: drop `sorted` -- red; default `json.dumps` separators -- red; count the bound
    cells, not ids -- red on C's two."""
    parsed = _bound_deploy(tmp_path, monkeypatch)
    assert (parsed["expected"], parsed["expected_count"]) == ("[3,4,5,8]", "4")


def test_a_pending_cell_with_no_bindable_check_refuses_at_detect(tmp_path, monkeypatch):
    """A pending cell whose only check is `completed`/`failure` refuses with `snapshot`'s message
    and writes no `levels`, `expected` or `expected_count`. Mutation: skip a cell
    `snapshot` refuses -- writes the stage outputs, red."""
    failed = {**_apply_check("stacks/app", cells=1), "status": "completed", "conclusion": "failure"}
    with pytest.raises(SystemExit) as exc:
        _run_main(tmp_path, monkeypatch, cells=[_cell("stacks/app")], checks=[failed])
    assert str(exc.value) == (
        "::error::no App-authored apply check named 'shipmate / apply / dev-eu / stacks/app' that "
        "is not yet completed and records plan run 123456 with its plan-text digest on the head "
        "SHA before apply; this cell would apply with nothing to complete afterwards, stranding "
        "its check pending. Re-plan."
    )
    assert github_outputs(tmp_path / "out.txt") == HEAD_ONLY


def test_a_warm_matrix_past_the_cap_warms_only_the_tools_and_never_refuses(
    tmp_path, monkeypatch, capsys
):
    """The required outputs fit; a 600,000-character warm matrix would cross the cap, so `warm`
    falls back to the tools row with a warning. Mutation: write `warm` in the capped
    `write_outputs` call -- refused, red."""
    huge = [{"stack": "s" * 600_000, "tf_vars": {}}]
    monkeypatch.setattr(dd, "warm_rows", lambda *_: huge)
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        cells=[_cell("stacks/app", "dev")],
        checks=[_apply_check("stacks/app", "dev", cells=1)],
    )
    assert json.loads(parsed["warm"]) == [dd.TOOLS_ROW]
    assert [lane["counts"] for lane in json.loads(parsed["lanes"])] == [[1]]
    warm = json.dumps(huge)
    assert capsys.readouterr().err.splitlines()[-1] == (
        f"::warning::the provider cache warm-up matrix ({len(warm)} characters) would carry the "
        "outputs past 500000 characters, so it warms only the OpenTofu release"
    )


def _deploy_with_push(tmp_path, monkeypatch, push):
    """A one-cell deploy whose earlier `push` output is `push` and whose warm matrix is wider
    than the tools row; returns the outputs file's text and its parsed outputs."""
    tmp_path.mkdir()
    monkeypatch.setattr(dd, "push_stacks", lambda *_: push)
    monkeypatch.setattr(dd, "warm_rows", lambda *_: [{"stack": "w" * 100, "tf_vars": {}}])
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        cells=[_cell("stacks/app", "dev")],
        checks=[_apply_check("stacks/app", "dev", cells=1)],
    )
    return (tmp_path / "out.txt").read_text(encoding="utf-8"), parsed


def test_the_cap_reserves_the_tools_warm_line(tmp_path, monkeypatch):
    """Required outputs exactly at the cap less the tools-only `warm` line pass, and that line
    fills the cap exactly; one character more refuses. Mutation: drop `reserve` from the
    capped `write_outputs` call -- the one-more case passes over the cap, red."""
    line = f"warm={dd.TOOLS_WARM}\n"
    probe, _ = _deploy_with_push(tmp_path / "probe", monkeypatch, "")
    required = len(probe) - len(probe.splitlines(True)[-1])
    pad = 500_000 - len(line) - required
    text, parsed = _deploy_with_push(tmp_path / "fits", monkeypatch, "p" * pad)
    assert (len(text), parsed["warm"]) == (500_000, dd.TOOLS_WARM)
    with pytest.raises(SystemExit) as exc:
        _deploy_with_push(tmp_path / "over", monkeypatch, "p" * (pad + 1))
    assert str(exc.value) == (
        "::error::the outputs for 1 cells total 500001 characters (> 500000), past what a "
        "job's outputs carry; split the change."
    )


def test_main_takes_the_ordering_map_from_the_loaded_table(tmp_path, monkeypatch):
    """The merge path orders its env-levels from the mapping it already loaded, not from the
    checked-out tree. The assertion is on a populated split, because the broken shape returns
    an empty ordering rather than raising.

    Mutation: replace `main`'s `bm.ec.env_order(table)` with `table.get("env_order", {})`
    -- dev-us joins dev-eu in `L0-W0`.
    """
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        cells=[_cell("stacks/app", "dev-eu"), _cell("stacks/app", "dev-us")],
        checks=[
            _apply_check("stacks/app", "dev-eu", cells=2, id=1),
            _apply_check("stacks/app", "dev-us", cells=2, id=2),
        ],
        order={"dev-us": ["dev-eu"]},
    )
    assert {k: [c["environment"] for c in v] for k, v in stage_map(parsed).items()} == {
        "L0-W0": ["dev-eu"],
        "L1-W0": ["dev-us"],
    }


def test_main_loads_the_environment_table_exactly_once(tmp_path, monkeypatch):
    """One parse per operation: the cells' identity and the ordering map come off the same
    read of the default branch, so a branch moving mid-run cannot give them different answers.

    Mutation: add `bm.ec.read_table()` beside `main`'s `bm.ec.env_order` call -- the count
    becomes 2.
    """
    reads = []
    _run_main(
        tmp_path,
        monkeypatch,
        cells=[_cell("stacks/app", "dev-eu"), _cell("stacks/app", "dev-us")],
        checks=[
            _apply_check("stacks/app", "dev-eu", cells=2, id=1),
            _apply_check("stacks/app", "dev-us", cells=2, id=2),
        ],
        order={"dev-us": ["dev-eu"]},
        reads=reads,
    )
    assert len(reads) == 1


def test_main_unpacks_the_real_compute_cells_return(tmp_path, monkeypatch):
    """Every other test here doubles `compute_cells`; this one runs the real one, so a change to
    its return shape cannot pass behind a double that changed with it.

    Mutation: `compute_cells` returns `(tagged, cells)` -- main's unpack raises `ValueError`."""
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        cells=[],
        checks=[_apply_check("stacks/app", cells=1)],
        stacks={"stacks/app": ["env/dev-eu"]},
        deps={"stacks/app": set()},
    )
    assert [(c["environment"], c["stack"]) for c in wave_cells(parsed)] == [
        ("dev-eu", "stacks/app")
    ]


def test_a_deploy_reads_the_tag_metadata_once(tmp_path, monkeypatch):
    """The real `compute_cells` scans the merge, and the inversion check reads the same map.

    Mutation: call `compute_cells` in `main` without `tag_map` -- two reads."""
    reads = []
    _run_main(
        tmp_path,
        monkeypatch,
        cells=[],
        checks=[_apply_check("stacks/app", cells=1)],
        stacks={"stacks/app": ["env/dev-eu"]},
        deps={"stacks/app": set()},
        tag_reads=reads,
    )
    assert reads == [{"stacks/app": ["env/dev-eu"]}]


def test_deploy_passes_no_workload_map(tmp_path, monkeypatch):
    """The merge's changed stacks are no whole-tree scan. Mutation: keep `compute_cells`'
    workload map and pass it to `env_config` -- the spy records `{"dev-eu": frozenset()}`."""
    seen = spy_env_config(monkeypatch, dd.bm)
    _run_main(
        tmp_path,
        monkeypatch,
        cells=[_cell("stacks/app")],
        checks=[_apply_check("stacks/app", cells=1)],
    )
    assert seen == [None]


def test_main_refuses_a_cyclic_needs_before_sorting_env_levels(tmp_path, monkeypatch):
    """`env_levels` sorts with `levels` directly, so the only cycle refusal on this path is
    `validate`'s. Mutation: return the table unvalidated from `build-matrix`'s `env_config`
    -- `env_levels` raises a raw `CycleError`, not this `SystemExit`.
    """
    with pytest.raises(SystemExit) as exc:
        _run_main(
            tmp_path,
            monkeypatch,
            cells=[_cell("stacks/app", "a"), _cell("stacks/app", "b")],
            checks=[
                _apply_check("stacks/app", "a", cells=2, id=1),
                _apply_check("stacks/app", "b", cells=2, id=2),
            ],
            order={"a": ["b"], "b": ["a"]},
        )
    assert str(exc.value) == (
        "::error::needs is cyclic: a -> b -> a: each of those must fully apply before the "
        "next, so the ordering has no first environment and no apply path can sort it. Break "
        "the chain in .github/shipmate-config.yml."
    )


def test_the_earliest_refusal_still_writes_the_head_sha(tmp_path, monkeypatch):
    """The summary writes the gate's failure on the head, and releases the pull request's locks,
    only if detect named them. Mutation: move the `head_sha` write to just before
    `refuse_stranded_checks` -- the file holds only `push`. Mutation: drop `pr_number` from
    it."""
    with pytest.raises(SystemExit) as exc:
        _run_main(
            tmp_path,
            monkeypatch,
            cells=[_cell("stacks/app", "a"), _cell("stacks/app", "b")],
            checks=[
                _apply_check("stacks/app", "a", cells=2, id=1),
                _apply_check("stacks/app", "b", cells=2, id=2),
            ],
            order={"a": ["b"], "b": ["a"]},
        )
    assert str(exc.value).startswith("::error::needs is cyclic")
    assert github_outputs(tmp_path / "out.txt") == {
        "head_sha": HEAD,
        "pr_number": "7",
        "push": '{"stacks": ["stacks/app"], "outside": true}',
    }


#: The refusal's fixed remedy, hand-written.
_REMEDY = (
    "Open a new pull request that retags each stranded stack and changes every other listed "
    "stack (any edit that `terramate list --changed` marks, such as a comment line). It plans "
    "the current default branch for all of them, this merged change included, and its cells "
    "are applied before merge under a required gate (`shipmate apply`, and `shipmate apply "
    "<env>` for a `targeted` environment), or by its deploy otherwise. If an untag was "
    "deliberate, apply that stranded change by hand instead of "
    "retagging; the pull request still changes every listed stack, and with none listed no "
    "pull request is needed. Re-running this deploy checks out the same commit and refuses "
    "again. This deploy's apply checks are never read again and stay open on the merged pull "
    "request."
)


def test_main_refuses_a_pending_apply_check_on_an_unmanaged_stack(tmp_path, monkeypatch):
    """A pull request changed `stacks/gone`, which lost its `env/*` tags on the default branch
    before this merge: the scan builds it no cell, so its pending reviewed apply check would
    stay pending with nothing applied. The completed check on the same stack is not named, and
    the managed stack's pending check is not either.

    Mutation: drop the `refuse_stranded_checks` call from `main` -- the deploy writes waves.
    Mutation: drop the not-applied-either sentence -- the `stacks/app` cell goes unnamed."""
    with pytest.raises(SystemExit) as exc_info:
        _run_main(
            tmp_path,
            monkeypatch,
            cells=[],
            checks=[
                _apply_check("stacks/app", cells=3, id=1),
                _apply_check("stacks/gone", "dev-eu", cells=3, id=2),
                _apply_check("stacks/gone", "dev-us", cells=3, id=3),
                _check(name="shipmate / apply / prod / stacks/gone", id=4),
            ],
            stacks={"stacks/app": ["env/dev-eu"], "stacks/gone": []},
            deps={"stacks/app": set(), "stacks/gone": set()},
        )
    assert str(exc_info.value) == (
        "::error::deploy aborted: shipmate / apply / dev-eu / stacks/gone, shipmate / apply / "
        "dev-us / stacks/gone: the stack of each lost its env/* tag after this pull request was "
        "planned, so its reviewed change was not applied. This deploy applies nothing, so these "
        "other cells of this merge are not applied either: stacks/app / dev-eu. " + _REMEDY
    )


def test_the_refusal_names_a_pending_cell_that_has_no_apply_check(tmp_path, monkeypatch):
    """`stacks/new` is a pending cell of this merge with no apply check of its own. It is still
    named, so the remedy pull request changes its stack and its merged change applies.

    Mutation: keep only the `pending` cells whose check name is in `open_names` -- the
    sentence drops `stacks/new / dev-eu`."""
    with pytest.raises(SystemExit) as exc_info:
        _run_main(
            tmp_path,
            monkeypatch,
            cells=[],
            checks=[
                _apply_check("stacks/app", cells=2),
                _apply_check("stacks/gone", cells=2, id=2),
            ],
            stacks={"stacks/app": ["env/dev-eu"], "stacks/new": ["env/dev-eu"], "stacks/gone": []},
            deps={"stacks/app": set(), "stacks/new": set(), "stacks/gone": set()},
        )
    assert str(exc_info.value) == (
        "::error::deploy aborted: shipmate / apply / dev-eu / stacks/gone: the stack of each lost "
        "its env/* tag after this pull request was planned, so its reviewed change was not "
        "applied. This deploy applies nothing, so these other cells of this merge are not "
        "applied either: stacks/app / dev-eu, stacks/new / dev-eu. " + _REMEDY
    )


def test_a_refusal_with_no_other_cell_names_none(tmp_path, monkeypatch):
    """Mutation: render the not-applied-either sentence with an empty list -- the message
    gains `either: .`."""
    with pytest.raises(SystemExit) as exc_info:
        _run_main(
            tmp_path,
            monkeypatch,
            cells=[],
            checks=[_apply_check("stacks/gone", cells=1)],
            stacks={"stacks/gone": []},
            deps={"stacks/gone": set()},
        )
    assert str(exc_info.value) == (
        "::error::deploy aborted: shipmate / apply / dev-eu / stacks/gone: the stack of each lost "
        "its env/* tag after this pull request was planned, so its reviewed change was not "
        "applied. " + _REMEDY
    )


_PARTIAL_UNTAG_MESSAGE = (
    "::error::deploy aborted: shipmate / apply / prod / stacks/app: the stack of each lost its "
    "env/* tag after this pull request was planned, so its reviewed change was not applied. This "
    "deploy applies nothing, so these other cells of this merge are not applied either: "
    "stacks/app / dev-eu. " + _REMEDY
)


def test_main_refuses_a_pending_apply_check_on_a_stack_moved_to_local(tmp_path, monkeypatch):
    """A stack retagged from `env/dev-eu` to `shipmate/local` after planning strands its check
    like any untagged stack, and `push` written before the refusal names it. Mutations: pass
    `compute_cells`' fifth element, `reported_unmanaged`, to `refuse_stranded_checks` in `main`
    -- the deploy writes waves; drop `scanned` from `push` -- `stacks` is empty; write `push`
    after `refuse_behind_checks` -- it is missing."""
    with pytest.raises(SystemExit) as exc_info:
        _run_main(
            tmp_path,
            monkeypatch,
            cells=[],
            checks=[_apply_check("stacks/gone", cells=1)],
            stacks={"stacks/gone": ["shipmate/local"]},
            deps={"stacks/gone": set()},
        )
    assert str(exc_info.value) == (
        "::error::deploy aborted: shipmate / apply / dev-eu / stacks/gone: the stack of each lost "
        "its env/* tag after this pull request was planned, so its reviewed change was not "
        "applied. " + _REMEDY
    )
    assert github_outputs(tmp_path / "out.txt") == {
        "head_sha": HEAD,
        "pr_number": "7",
        "push": '{"stacks": ["stacks/gone"], "outside": true}',
    }


def test_main_refuses_an_open_check_for_an_env_the_stack_no_longer_tags(tmp_path, monkeypatch):
    """`stacks/app` keeps `env/dev-eu` and lost `env/prod`: the `prod` check is stranded even
    though the stack is still managed. Mutation: refuse only checks of `unmanaged` stacks (the
    round-one form) -- the deploy writes waves."""
    with pytest.raises(SystemExit) as exc_info:
        _run_main(
            tmp_path,
            monkeypatch,
            cells=[],
            checks=[
                _apply_check("stacks/app", cells=2, id=1),
                _apply_check("stacks/app", "prod", cells=2, id=2),
            ],
            stacks={"stacks/app": ["env/dev-eu"]},
            deps={"stacks/app": set()},
        )
    assert str(exc_info.value) == _PARTIAL_UNTAG_MESSAGE


def test_main_skips_an_open_check_on_a_stack_the_scan_does_not_cover(tmp_path, monkeypatch):
    """Another pull request landed `stacks/other`'s change first, so this merge's diff does
    not touch it: its open check is not this deploy's to refuse. Mutation: drop the in-scan
    condition, refusing every open check that names no scan cell -- the deploy refuses."""
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        cells=[],
        checks=[_apply_check("stacks/app", cells=2), _apply_check("stacks/other", cells=2, id=2)],
        stacks={"stacks/app": ["env/dev-eu"]},
        deps={"stacks/app": set()},
    )
    assert [c["stack"] for c in wave_cells(parsed)] == ["stacks/app"]


def test_a_stack_holding_the_separator_is_not_its_first_segment_s_check(tmp_path, monkeypatch):
    """`shipmate / apply / prod / stacks/app / x` is the check of a stack `stacks/app / x`, absent
    from the scan, not a `prod` check of `stacks/app`. Mutation: `parse_check_name` takes the
    stack as `rest.split(" / ")[1]` -- the deploy refuses it as `stacks/app`'s stranded check."""
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        cells=[],
        checks=[
            _apply_check("stacks/app", cells=2, id=1),
            _apply_check("stacks/app / x", "prod", cells=2, id=2),
        ],
        stacks={"stacks/app": ["env/dev-eu"]},
        deps={"stacks/app": set()},
    )
    assert [c["stack"] for c in wave_cells(parsed)] == ["stacks/app"]


_PLANS_AFRESH = (
    "(any edit that `terramate list --changed` marks, such as a comment line). It plans the "
    "current default branch for all of them, this merged change included, and its cells are "
    "applied before merge under a required gate (`shipmate apply`, and `shipmate apply <env>` "
    "for a `targeted` environment), or by its deploy otherwise. Re-running this deploy checks "
    "out the same commit and refuses again. This deploy's apply checks are never read again and "
    "stay open on the merged pull request."
)


def test_an_open_stack_first_name_refuses_naming_the_cells_left_unapplied():
    """An open `shipmate / apply / stacks/app / dev`, named stack first, is outside the grammar, so
    no cell can be read from it and the deploy refuses, naming it and the pending cells. Mutation:
    skip a name `parse_check_name` cannot read again -- the call returns None."""
    with pytest.raises(SystemExit) as exc_info:
        dd.refuse_stranded_checks(
            [],
            [],
            {"shipmate / apply / stacks/app / dev", "shipmate / apply / x"},
            [_cell("stacks/app", "dev-eu")],
        )
    assert str(exc_info.value) == (
        "::error::deploy aborted: shipmate / apply / stacks/app / dev, shipmate / apply / x: each "
        "is an apply check whose name is not `shipmate / apply / <env> / <stack>` with a valid "
        "environment name and a non-empty stack, so no cell can be read from it and its reviewed "
        "change was not applied. This deploy applies nothing, so these "
        "other cells of this merge are not applied either: stacks/app / dev-eu. Open a new pull "
        "request that changes each stack these checks were planned for that still exists and "
        "every other listed stack " + _PLANS_AFRESH
    )


def test_an_unreadable_name_refuses_before_a_stranded_one():
    """Mutation: compute the stranded names first -- the stranded refusal fires, naming
    `shipmate / apply / dev / stacks/app`."""
    names = {"shipmate / apply / dev / stacks/app", "shipmate / apply / stacks/app / dev"}
    with pytest.raises(SystemExit) as exc_info:
        dd.refuse_stranded_checks([], ["stacks/app"], names, [])
    assert str(exc_info.value) == (
        "::error::deploy aborted: shipmate / apply / stacks/app / dev: each is an apply check "
        "whose name is not `shipmate / apply / <env> / <stack>` with a valid environment name and "
        "a non-empty stack, so no cell can be read from it and its reviewed change was not "
        "applied. Open a new pull request that changes each stack these checks were planned for "
        "that still exists and every other listed stack " + _PLANS_AFRESH
    )


def test_main_deploys_past_an_unmanaged_stack_with_no_open_apply_check(tmp_path, monkeypatch):
    """An unmanaged stack the pull request changed, whose only apply check completed, does not
    refuse the deploy. Mutation: `stranded = sorted(unmanaged)` -- this run raises."""
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        cells=[],
        checks=[
            _apply_check("stacks/app", cells=1, id=1),
            _check(name="shipmate / apply / dev-eu / stacks/gone", id=2),
        ],
        stacks={"stacks/app": ["env/dev-eu"], "stacks/gone": []},
        deps={"stacks/app": set(), "stacks/gone": set()},
    )
    assert [c["stack"] for c in wave_cells(parsed)] == ["stacks/app"]


_PROBE_DEPS = {
    "dns": set(),
    "platform": {"dns"},
    "edge": {"platform"},
    "gr": {"edge", "dns"},
    "workers": set(),
}
_PROBE_CELLS = [
    _cell("dns", "dev-us"),
    _cell("platform", "dev-eu"),
    _cell("edge", "dev-us"),
    _cell("gr", "dev-eu"),
    _cell("workers", "dev-eu"),
]


def _run_probe(tmp_path, monkeypatch, order):
    return _run_main(
        tmp_path,
        monkeypatch,
        cells=_PROBE_CELLS,
        checks=[
            _apply_check(c["stack"], c["environment"], cells=5, id=i + 1)
            for i, c in enumerate(_PROBE_CELLS)
        ],
        deps=_PROBE_DEPS,
        order=order,
    )


def test_main_refuses_a_needs_order_that_contradicts_after(tmp_path, monkeypatch):
    """`dev-us` needs `dev-eu`, yet `platform` and `gr` (dev-eu) run after dev-us stacks.
    `workers / dev-eu` is in no pair and is named all the same: the deploy applies nothing.

    Mutation: list only the pairs' cells in the remedy -- `workers / dev-eu` drops out.
    Mutation: restore the remedy that sends a `needs` fix to a new pull request -- red.
    Mutation: restore the remedy that names only a retag for the new pull request -- red.
    Mutation: put the pair before the remedy on the first line -- red.
    Mutation: drop the `refuse_inversions` call from `main` -- the deploy writes waves."""
    with pytest.raises(SystemExit) as exc_info:
        _run_probe(tmp_path, monkeypatch, {"dev-us": ["dev-eu"]})
    assert str(exc_info.value) == (
        "::error::needs order inverted, fix default-branch needs or tags: gr / dev-eu before "
        "dns / dev-us, which it runs after\n"
        "- gr / dev-eu (env-level 0) after dns / dev-us (env-level 1); dev-us's level comes "
        "from dev-eu -> dev-us\n"
        "- gr / dev-eu (env-level 0) after edge / dev-us (env-level 1); dev-us's level comes "
        "from dev-eu -> dev-us\n"
        "- platform / dev-eu (env-level 0) after dns / dev-us (env-level 1); dev-us's level "
        "comes from dev-eu -> dev-us\n"
        "Env-levels apply in order, so `after` cannot be met. Drop or reverse a `needs` entry "
        "in that chain on the default branch, or retag the stacks so the edge stays inside "
        "environments that order it. This deploy applies nothing, so none of these cells of "
        "this merge is applied: dns / dev-us, edge / dev-us, gr / dev-eu, platform / dev-eu, "
        "workers / dev-eu. A fix by `needs`: merge it, then re-run this deploy, which reads "
        "`needs` from the default branch and applies these cells. A fix to tags or `after`: "
        "both live in this merged commit, so a re-run refuses again; open a new pull request "
        "that makes the fix and changes every listed stack (any edit `terramate list "
        "--changed` marks); its cells are applied before merge under a required gate "
        "(`shipmate apply`, and `shipmate apply <env>` for a `targeted` environment), or by "
        "its deploy otherwise."
    )


_AB_CELLS = [_cell("a", "dev-eu"), _cell("b", "dev-us")]


def test_main_refuses_a_cycle_before_an_inversion_naming_the_pending_cells(tmp_path, monkeypatch):
    """`a` and `b` are each `after` the other, and dev-us needs dev-eu, so `a / dev-eu` after
    `b / dev-us` also inverts. The deploy reads the run-graph through `bm.run_graph_deps`,
    whose sort refuses before `refuse_inversions`, and the plan's message comes first.
    `run_graph_capture("cycle-two")` is the raw capture; `_run` answers the run-graph argv, so
    `run_graph_deps` is real.

    Mutations: `deps = wv.parse_dot(bm._run([...run-graph argv...]))` for the read in `main`
    (the inversion message appears); `bm.run_graph_deps()` for `run_graph_deps(pending)` in
    `main` (no cells listed)."""
    with pytest.raises(SystemExit) as exc_info:
        _run_main(
            tmp_path,
            monkeypatch,
            cells=_AB_CELLS,
            checks=[
                _apply_check(c["stack"], c["environment"], cells=2, id=i + 1)
                for i, c in enumerate(_AB_CELLS)
            ],
            order={"dev-us": ["dev-eu"]},
            dot=run_graph_capture("cycle-two"),
        )
    assert str(exc_info.value) == (
        "::error::stack ordering cycle through a, b: a stack ordered after itself, directly or "
        "through other stacks, has no first wave. Remove one `after` or `before` entry on that "
        "loop in the stack configuration; pending on this merge: a / dev-eu, b / dev-us; see "
        "`stack ordering cycle through <stacks>` in docs/troubleshooting.md."
    )


def test_a_cycle_refusal_with_no_pending_cell_lists_none(tmp_path, monkeypatch):
    """Both cells were applied before the merge, so the deploy has no pending cell, and the
    loop still refuses it, pointing to the remedy. Capture as in the test above.

    Mutations: `if True` for `if cells` in deploy-detect's `run_graph_deps` (an empty list is
    appended); drop the troubleshooting pointer (red here and in the test above)."""
    with pytest.raises(SystemExit) as exc_info:
        _run_main(
            tmp_path,
            monkeypatch,
            cells=_AB_CELLS,
            checks=[
                _check(name=f"shipmate / apply / {c['environment']} / {c['stack']}", id=i + 1)
                for i, c in enumerate(_AB_CELLS)
            ],
            dot=run_graph_capture("cycle-two"),
        )
    assert str(exc_info.value) == (
        "::error::stack ordering cycle through a, b: a stack ordered after itself, directly or "
        "through other stacks, has no first wave. Remove one `after` or `before` entry on that "
        "loop in the stack configuration; see `stack ordering cycle through <stacks>` in "
        "docs/troubleshooting.md."
    )


def test_a_failed_run_graph_read_refuses_unchanged(monkeypatch):
    """Only the cycle refusal gains the cell list and pointer; a failed Terramate call keeps
    its own message.

    Mutation: `except SystemExit` for `except StackCycle` in deploy-detect's `run_graph_deps`
    (the cell list is appended)."""

    def fail(args):
        assert args == RUN_GRAPH_ARGV, args
        raise SystemExit("::error::terramate exited 1")

    monkeypatch.setattr(dd.bm, "_run", fail)
    with pytest.raises(SystemExit) as exc_info:
        dd.run_graph_deps([_cell("a")])
    assert exc_info.value.code == "::error::terramate exited 1"


def test_an_inversion_refusal_still_writes_the_head_sha(tmp_path, monkeypatch):
    """Mutation: write `head_sha` with the waves only -- the file holds only `push`."""
    with pytest.raises(SystemExit) as exc:
        _run_probe(tmp_path, monkeypatch, {"dev-us": ["dev-eu"]})
    assert str(exc.value).startswith("::error::needs order inverted")
    assert github_outputs(tmp_path / "out.txt") == {
        "head_sha": HEAD,
        "pr_number": "7",
        "push": '{"stacks": ["dns", "edge", "gr", "platform", "workers"], "outside": true}',
    }


def test_main_deploys_the_probe_with_no_needs(tmp_path, monkeypatch):
    """With no `needs` every env is level 0, so no `after` edge contradicts one.

    Mutation: `>=` for `>` in `inversions` -- level 0 = level 0 refuses."""
    parsed = _run_probe(tmp_path, monkeypatch, {})
    assert [(c["stack"], c["environment"]) for c in first_stage(parsed)] == [
        ("dns", "dev-us"),
        ("workers", "dev-eu"),
    ]


def _evict(who, hold, applied, known):
    runs = f", and for the apply, auto and deploy runs of {known} to end," if known else ""
    return (
        f"Comment `shipmate unlock dev-eu --evict` on it to release the locks {who} {hold}; "
        f"applying it after that may overwrite what {applied} applied to dev-eu. The eviction "
        "releases only locks on the new pull request's pending cells in dev-eu, any holder's, so "
        f"wait for any holder still open to merge or close{runs} first."
    )


_STEP_7 = _evict("#7", "holds", "#7", "#7")
LOCK_REMEDY = f"Open a pull request that changes these stacks. {_STEP_7} Then apply it."


#: `_locked_run`'s `push`: no previous tip in its env, so `outside` is true.
LOCKED_PUSH = '{"stacks": ["stacks/app", "stacks/dns"], "outside": true}'


def _locked_run(tmp_path, monkeypatch, locks, pr_number="12"):
    """`_run_main` over two pending dev-eu cells, stacks/app and stacks/dns, under `locks`."""
    return _run_main(
        tmp_path,
        monkeypatch,
        cells=[_cell("stacks/app"), _cell("stacks/dns")],
        checks=[_apply_check("stacks/app", cells=2), _apply_check("stacks/dns", cells=2, id=2)],
        pr_number=pr_number,
        locks=locks,
    )


def test_main_refuses_a_pending_cell_another_pull_request_locks(tmp_path, monkeypatch):
    """The whole refusal text, and `refused_locked` written beside the head facts and no wave.

    Mutation: drop the `refuse_locked` call -- the run writes waves and raises nothing.
    Mutation: write `refused_locked` after the raise -- absent from the outputs."""
    with pytest.raises(SystemExit) as exc:
        _locked_run(tmp_path, monkeypatch, {("stacks/dns", "dev-eu"): 7})
    assert str(exc.value) == (
        "::error::deploy refused: 1 pending cell(s) are locked by another pull request: "
        "stacks/dns / dev-eu (locked by #7). None of this deploy's 2 "
        "pending cell(s) were applied: stacks/app / dev-eu, stacks/dns / dev-eu. " + LOCK_REMEDY
    )
    assert github_outputs(tmp_path / "out.txt") == {
        "head_sha": HEAD,
        "pr_number": "12",
        "push": LOCKED_PUSH,
        "refused_locked": "true",
    }


def test_main_names_each_cell_of_one_lock_commit_another_pull_request_holds(tmp_path, monkeypatch):
    """Both refs target one commit listing both cells; each reads as its own cell through
    `apply-detect.locked_cells`. Mutation: match only the record's first cell
    (`names[0] != ref`) -- the stacks/dns ref reads as an unknown holder."""
    with pytest.raises(SystemExit) as exc:
        _locked_run(
            tmp_path, monkeypatch, {("stacks/app", "dev-eu"): 7, ("stacks/dns", "dev-eu"): 7}
        )
    assert str(exc.value) == (
        "::error::deploy refused: 2 pending cell(s) are locked by another pull request: "
        "stacks/app / dev-eu (locked by #7), stacks/dns / dev-eu (locked by #7). None of this "
        "deploy's 2 pending cell(s) were applied: stacks/app / dev-eu, stacks/dns / dev-eu. "
        + LOCK_REMEDY
    )


def test_main_deploys_a_cell_the_merged_pull_request_itself_locks(tmp_path, monkeypatch):
    """Mutation: pass `0` instead of the merged pull request's number -- #12's own lock refuses."""
    parsed = _locked_run(tmp_path, monkeypatch, {("stacks/dns", "dev-eu"): 12})
    assert sorted(c["stack"] for c in wave_cells(parsed)) == ["stacks/app", "stacks/dns"]
    assert "refused_locked" not in parsed


def test_a_push_that_merged_no_pull_request_refuses_any_held_cell(tmp_path, monkeypatch):
    """Mutation: drop `or 0` -- `int("")` raises `ValueError` instead of the refusal."""
    with pytest.raises(SystemExit) as exc:
        _locked_run(tmp_path, monkeypatch, {("stacks/app", "dev-eu"): 7}, pr_number="")
    assert str(exc.value) == (
        "::error::deploy refused: 1 pending cell(s) are locked by another pull request: "
        "stacks/app / dev-eu (locked by #7). None of this deploy's 2 "
        "pending cell(s) were applied: stacks/app / dev-eu, stacks/dns / dev-eu. " + LOCK_REMEDY
    )


def test_an_unknown_holder_on_a_pending_cell_refuses_and_names_it(tmp_path, monkeypatch):
    """Both cells held, one by an unknown holder: listed sorted, each with its holder.

    Mutation: render `#None` for an unknown holder -- the text changes.
    Mutation: change `lock_who`'s text in `_shipmate` -- the text changes."""
    with pytest.raises(SystemExit) as exc:
        _locked_run(
            tmp_path, monkeypatch, {("stacks/dns", "dev-eu"): 9, ("stacks/app", "dev-eu"): None}
        )
    assert str(exc.value) == (
        "::error::deploy refused: 2 pending cell(s) are locked by another pull request: "
        "stacks/app / dev-eu (locked by an unknown holder), stacks/dns / dev-eu (locked by #9). "
        "None of this deploy's 2 pending cell(s) were applied: "
        "stacks/app / dev-eu, stacks/dns / dev-eu. Open a pull request that changes these "
        f"stacks. {_evict('#9 and an unknown holder', 'hold', 'they', '#9')} Then apply it."
    )


@pytest.mark.parametrize(
    ("app", "dns", "step"),
    [
        pytest.param(7, 7, _evict("#7", "holds", "#7", "#7"), id="one-holder-two-cells"),
        pytest.param(9, 7, _evict("#7 and #9", "hold", "they", "#7 and #9"), id="two-holders"),
    ],
)
def test_the_lock_remedy_names_each_holder_once_in_order(tmp_path, monkeypatch, app, dns, step):
    """Mutation: drop `set(...)` in `evict_release` -- one-holder-two-cells names #7 twice.
    Mutation: `dict.fromkeys` for the `sorted(...)` in `evict_release` -- two-holders names #9
    first.
    Mutation: drop the overwrite clause from `evict_release` -- red."""
    with pytest.raises(SystemExit) as exc:
        _locked_run(
            tmp_path, monkeypatch, {("stacks/app", "dev-eu"): app, ("stacks/dns", "dev-eu"): dns}
        )
    assert str(exc.value).endswith(
        "were applied: stacks/app / dev-eu, stacks/dns / dev-eu. Open a pull request that "
        f"changes these stacks. {step} Then apply it."
    )


def test_the_lock_remedy_has_one_eviction_sentence_per_environment_in_order():
    """Mutation: iterate `by_env.items()` unsorted -- prod comes first. Mutation: drop the
    wait-for-open-holders sentence -- red. Mutation: name every environment's holders in each
    run wait -- red."""
    assert dd.deploy_lock_remedy([(9, "prod"), (7, "dev")], "these stacks") == (
        "Open a pull request that changes these stacks. Comment `shipmate unlock dev --evict` on "
        "it to release the locks #7 holds; applying it after that may overwrite what #7 applied "
        "to dev. The eviction releases only locks on the new pull request's pending cells in dev, "
        "any holder's, so wait for any holder still open to merge or close, and for the apply, "
        "auto and "
        "deploy runs of #7 to end, first. Comment `shipmate unlock prod --evict` on it to release "
        "the locks #9 holds; applying it after that may overwrite what #9 applied to prod. The "
        "eviction releases only locks on the new pull request's pending cells in prod, any "
        "holder's, so wait for any holder still open to merge or close, and for the apply, auto "
        "and "
        "deploy runs of #9 to end, first. Then apply it"
    )


def test_the_lock_remedy_waits_for_no_runs_of_an_unknown_holder():
    """Only a known holder's runs are checked before an eviction. Mutation: drop the
    `if known` branch in `deploy_lock_remedy`'s wait -- `runs of None` renders."""
    assert dd.deploy_lock_remedy([(None, "dev")], "this stack") == (
        "Open a pull request that changes this stack. Comment `shipmate unlock dev --evict` on "
        "it to release the locks an unknown holder holds; applying it after that may overwrite "
        "what an unknown holder applied to dev. The eviction releases only locks on the new pull "
        "request's pending cells in dev, any holder's, so wait for any holder still open to "
        "merge or close first. Then apply it"
    )


def test_a_merge_with_no_pending_cell_reads_no_lock(tmp_path, monkeypatch):
    """A lock on another dev-eu stack does not matter when nothing is pending.

    Mutation: read the locks of every cell's env instead of the pending ones' -- the lock
    listing is read."""
    urls = []
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        cells=[_cell("stacks/app")],
        checks=[_check(name="shipmate / apply / dev-eu / stacks/app")],
        urls=urls,
        locks={("stacks/dns", "dev-eu"): 9},
    )
    assert urls == [CHECK_RUNS_URL]
    assert "refused_locked" not in parsed


def test_a_failed_lock_read_refuses_and_writes_no_refused_locked(tmp_path, monkeypatch):
    """Mutation: catch the read failure and continue -- the run writes waves."""
    with pytest.raises(SystemExit) as exc:
        _locked_run(tmp_path, monkeypatch, SystemExit("::error::gh api exited 1: boom"))
    assert str(exc.value) == "::error::gh api exited 1: boom"
    assert github_outputs(tmp_path / "out.txt") == {
        "head_sha": HEAD,
        "pr_number": "12",
        "push": LOCKED_PUSH,
    }


#: A lock naming one provider; `_LOCK_B` another, so the two digest differently.
_LOCK_A = 'provider "registry.opentofu.org/hashicorp/null" {\n  version = "3.2.4"\n}\n'
_LOCK_B = 'provider "registry.opentofu.org/hashicorp/random" {\n  version = "3.9.1"\n}\n'
_TF_VARS_TABLE = {"layout": "tf_vars", "environments": {"dev": {"region": "eu-west-1"}}}


def _tree(tmp_path, monkeypatch, locks):
    """A merged tree under `tmp_path`, the cwd, holding `locks`: `{stack: lock text}`."""
    for stack, text in locks.items():
        (tmp_path / stack).mkdir(parents=True)
        (tmp_path / stack / ".terraform.lock.hcl").write_text(text, encoding="utf-8")
    monkeypatch.chdir(tmp_path)


def test_warm_takes_one_managed_stack_per_distinct_lock(tmp_path, monkeypatch):
    """Changed or not, every managed stack is a candidate; the first per digest in path order
    wins, with the tf_vars the table resolves for its first environment by name. Unmanaged,
    local and lock-less stacks are left out. Mutations: drop the `LOCAL_TAG` clause; drop the
    `not envs` clause; key `rows` on the stack instead of the digest; take `envs[-1]`."""
    _tree(
        tmp_path,
        monkeypatch,
        {
            "a": _LOCK_A,
            "b": _LOCK_A,
            "c": _LOCK_B,
            "d": "# no provider block\n",
            "local": _LOCK_B + "\n" + _LOCK_A,
            "unmanaged": 'provider "x/y/z" {\n  version = "1.0.0"\n}\n',
        },
    )
    tag_map = {
        "a": ["env/prd", "env/dev"],
        "b": ["env/dev"],
        "c": ["env/prd"],
        "d": ["env/dev"],
        "local": ["env/dev", "shipmate/local"],
        "unmanaged": ["workload/app"],
        "missing": ["env/dev"],
    }
    assert dd.warm_cells(tag_map, _TF_VARS_TABLE) == [
        {"stack": "a", "tf_vars": {"TF_VAR_env": "dev", "TF_VAR_region": "eu-west-1"}},
        {"stack": "c", "tf_vars": {"TF_VAR_env": "prd", "TF_VAR_region": ""}},
    ]


def test_warm_past_the_matrix_limit_keeps_256_and_warns(tmp_path, monkeypatch, capsys):
    """Mutation: drop the slice (257 rows); drop the warning."""
    _tree(
        tmp_path,
        monkeypatch,
        {f"s{i:03}": f'provider "x/y/p{i}" {{\n  version = "1.0.0"\n}}\n' for i in range(258)},
    )
    rows = dd.warm_cells({f"s{i:03}": ["env/dev"] for i in range(258)}, _TF_VARS_TABLE)
    assert [r["stack"] for r in rows] == [f"s{i:03}" for i in range(256)]
    assert capsys.readouterr().err == (
        "::warning::2 of 258 distinct provider locks are not warmed: the warm matrix holds at "
        "most 256.\n"
    )


def test_no_lock_naming_a_provider_leaves_one_tools_only_row(tmp_path, monkeypatch, capsys):
    """A deploy still saves the OpenTofu release entry. Mutation: return `rows` alone."""
    _tree(tmp_path, monkeypatch, {"a": "# no provider block\n"})
    assert dd.warm_rows({"a": ["env/dev"]}, _TF_VARS_TABLE) == [{"stack": "", "tf_vars": {}}]
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize(
    ("error", "said"),
    [
        (KeyError("environments"), "'environments'"),
        (SystemExit("::error::refused"), "::error::refused"),
    ],
    ids=["exception", "refusal"],
)
def test_a_failed_warm_list_warns_and_warms_nothing(monkeypatch, capsys, error, said):
    """A degrade: the deploy carries on with the tools-only row, after an exception and after a
    `SystemExit` refusal, which is no `Exception`. Mutations: re-raise in `warm_rows`; catch
    `Exception` alone (reds `refusal`)."""

    def broken(tag_map, table):
        raise error

    monkeypatch.setattr(dd, "warm_cells", broken)
    assert dd.warm_rows({}, {}) == [{"stack": "", "tf_vars": {}}]
    assert capsys.readouterr().err == f"::warning::no provider cache warm-up: {said}\n"


def test_main_writes_the_warm_list(tmp_path, monkeypatch):
    """The rows and the cap come from the table the deploy loaded. Mutations: drop `warm=` from
    the final `write_outputs`; pass `{}` for the table; drop `max_parallel=`."""
    _tree(tmp_path / "tree", monkeypatch, {"stacks/app": _LOCK_A})
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        cells=[_cell("stacks/app")],
        checks=[_apply_check("stacks/app", cells=1)],
        table={
            "layout": "tf_vars",
            "max_parallel": "4",
            "environments": {"dev-eu": {"region": "eu-west-1"}},
        },
    )
    assert (parsed["warm"], parsed["max_parallel"]) == (
        (
            '[{"stack": "stacks/app", '
            '"tf_vars": {"TF_VAR_env": "dev-eu", "TF_VAR_region": "eu-west-1"}}]'
        ),
        "4",
    )


#: The behind refusal's fixed remedy, hand-written.
_BEHIND_REMEDY = (
    "Open a new pull request that changes every listed stack (any edit that `terramate list "
    "--changed` marks, such as a comment line). It plans the current default branch for all of "
    "them, this merged change included, and its cells are applied before merge under a required "
    "gate (`shipmate apply`, and `shipmate apply <env>` for a `targeted` environment), or by its "
    "deploy otherwise. Re-running this deploy checks out the same commit and refuses again. This "
    "deploy's apply checks are never read again and stay open on the merged pull request."
)


def test_main_refuses_a_cell_planned_behind_the_base(tmp_path, monkeypatch):
    """`stacks/app`'s newest check is a behind record over an older run's queued check with a
    digest: the deploy refuses naming it and the other pending cell, never with the digest
    refusal, and writes no wave.

    Mutation: drop the `refuse_behind_checks` call -- the digest refusal, red.
    Mutation: call it after `with_plan_runs` -- the digest refusal, red."""
    with pytest.raises(SystemExit) as exc:
        _run_main(
            tmp_path,
            monkeypatch,
            cells=[_cell("stacks/app"), _cell("stacks/web")],
            checks=[
                _apply_check("stacks/app", plan_run="41", cells=2, id=1),
                _apply_check("stacks/web", plan_run="41", cells=2, id=2),
                behind_check("stacks/app", plan_run="42", cells=1, id=3),
            ],
        )
    assert str(exc.value) == (
        "::error::deploy aborted: stacks/app / dev-eu: each was planned behind the base, so no "
        "reviewed plan exists for it. This deploy applies nothing, so these other cells of this "
        "merge are not applied either: stacks/web / dev-eu. " + _BEHIND_REMEDY
    )
    assert github_outputs(tmp_path / "out.txt") == {
        "head_sha": HEAD,
        "pr_number": "7",
        "push": '{"stacks": ["stacks/app", "stacks/web"], "outside": true}',
    }


def test_a_stranded_check_refuses_before_a_behind_one(tmp_path, monkeypatch):
    """`stacks/gone` lost its tags and its check is a behind record; `stacks/app`'s is one too.
    The stranded refusal names it first.

    Mutation: call `refuse_behind_checks` before `refuse_stranded_checks` -- the behind text,
    red."""
    with pytest.raises(SystemExit) as exc:
        _run_main(
            tmp_path,
            monkeypatch,
            cells=[],
            checks=[
                behind_check("stacks/app", cells=2, id=1),
                behind_check("stacks/gone", cells=2, id=2),
            ],
            stacks={"stacks/app": ["env/dev-eu"], "stacks/gone": []},
            deps={"stacks/app": set(), "stacks/gone": set()},
        )
    assert str(exc.value) == (
        "::error::deploy aborted: shipmate / apply / dev-eu / stacks/gone: the stack of each lost "
        "its env/* tag after this pull request was planned, so its reviewed change was not "
        "applied. This deploy applies nothing, so these other cells of this merge are not "
        "applied either: stacks/app / dev-eu. " + _REMEDY
    )


@pytest.fixture
def git_repo(tmp_path, monkeypatch):
    """An empty repository in `tmp_path` as the cwd, with this machine's git config out of the
    way and an identity CI runners lack."""
    (tmp_path / "gitconfig").write_bytes(b"")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    for k in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(k, "shipmate tests")
    for k in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(k, "tests@example.invalid")
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.chdir(repo)
    _git("init", "-q", "-b", "main")
    return repo


def _git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def _commit(files):
    """Writes `files` (`{path: text}`) and commits them, returning the SHA."""
    for path, text in files.items():
        target = pathlib.Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode())
    _git("add", "-A")
    _git("commit", "-q", "-m", "c")
    return _git("rev-parse", "HEAD").strip()


#: The merged tree's stacks, as `all_tags` keys them.
PUSH_TAGS = {"stacks/app": ["env/dev-eu"], "stacks/dns": ["env/dev-eu"]}
PUSH_BASE = {
    "stacks/app/main.tf": "a",
    "stacks/dns/main.tf": "a",
    "modules/net/main.tf": "a",
    "README.md": "a",
}


@pytest.mark.parametrize(
    ("files", "changed", "want"),
    [
        pytest.param(
            {"stacks/app/main.tf": "b"},
            {"stacks/app"},
            '{"stacks": ["stacks/app"], "outside": false}',
            id="one-stack",
        ),
        pytest.param(
            {"modules/net/main.tf": "b"},
            {"stacks/dns", "stacks/app"},
            '{"stacks": ["stacks/app", "stacks/dns"], "outside": true}',
            id="module-only",
        ),
        pytest.param(
            {"README.md": "b", "stacks/app/sub/x.tf": "b"},
            {"stacks/app"},
            '{"stacks": ["stacks/app"], "outside": true}',
            id="non-stack-file",
        ),
    ],
)
def test_push_names_the_changed_stacks_and_a_path_outside_every_stack(
    git_repo, files, changed, want
):
    """Real git. A module change lists its dependents (`changed`, `compute_cells`') and is
    outside every stack. Mutations: `outside = False` after the diff -- the module and non-stack
    rows redden; `outside = bool(paths)` -- the one-stack row reddens."""
    before = _commit(PUSH_BASE)
    _commit(files)
    assert dd.push_stacks(before, changed, PUSH_TAGS) == want


@pytest.mark.parametrize("before", ["", "0" * 40])
def test_push_with_no_previous_tip_is_outside_and_runs_no_git(monkeypatch, before):
    """An empty or all-zero `before` (a new branch) leaves the change unknown: the widest
    answer, with no diff. Mutation: `if before:` for `if before.strip("0"):` -- the zero row
    diffs, and the stub raises."""

    def no_git(args):
        raise AssertionError(args)

    monkeypatch.setattr(dd.bm, "_run", no_git)
    assert dd.push_stacks(before, {"stacks/app"}, PUSH_TAGS) == (
        '{"stacks": ["stacks/app"], "outside": true}'
    )


def test_push_past_the_cap_names_no_stack():
    """700 stacks of 100 characters serialize past 64 KiB. Mutation: drop the cap -- the full
    list is returned."""
    changed = {f"stacks/{i:03d}/" + "x" * 89 for i in range(700)}
    assert dd.push_stacks("", changed, {}) == '{"stacks": null, "outside": true}'


def test_a_failed_diff_warns_and_writes_no_push(git_repo, capsys):
    """`push` only selects pull requests to re-plan, so a diff failure never refuses the deploy.
    Mutation: drop the `except SystemExit` -- the failure raises."""
    _commit(PUSH_BASE)
    assert dd.push_stacks("1" * 40, {"stacks/app"}, PUSH_TAGS) is None
    err = capsys.readouterr().err
    assert err.startswith(
        "::warning::the push's changed paths could not be read: command failed (128): git diff "
    )
    assert len(err.splitlines()) == 1


_TROUBLESHOOT_LOST = (
    "Follow docs/troubleshooting.md section The apply step ran and its state was not saved "
    "before applying them again."
)
_BY_HAND = "docs/troubleshooting.md section Return an in-progress apply check by hand"
_OTHERS = (
    " This deploy applies nothing, so these other cells of this merge are not applied either: "
    "stacks/web / dev-eu."
)
_LIVE = (
    "::error::deploy refused: stacks/app / dev-eu are held in progress by run 77, which is still "
    "running. Once it ends, re-run this deploy: a cell whose check that run left in progress "
    "deploys if the run never applied it and is refused otherwise." + _OTHERS
)


#: The cell's job names in a deploy, `<level> / <env> / <stack> / <part>`.
APP_APPLY = "deploy / waves / L0-W0 / dev-eu / stacks/app / apply"
APP_SAVE = "deploy / waves / L0-W0 / dev-eu / stacks/app / save"
WEB_APPLY = "deploy / waves / L0-W0 / dev-eu / stacks/web / apply"
_STARTS = itertools.count()
#: `(name, conclusion)` steps of an `apply` job whose apply step ran.
_RAN = [("Set up job", "success"), ("Apply the cell", "success")]


def _job(
    name=APP_APPLY, steps=None, status="completed", attempt=1, conclusion="", started=None, **extra
):
    """One listed job of run attempt `attempt`; `steps`, `(name, conclusion)` pairs, default
    to a started apply. `conclusion` defaults to `success` once `completed`, else none;
    `started`, the `started_at` a carried copy shares with its original, defaults to a fresh
    one; `extra` adds keys, `runner_id` 0 on a job no runner took."""
    if steps is None:
        steps = _RAN
    if conclusion == "":
        conclusion = "success" if status == "completed" else None
    return {
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "run_attempt": attempt,
        "started_at": started or f"2026-11-20T10:{next(_STARTS):05d}Z",
        "steps": [{"name": n, "status": "completed", "conclusion": c} for n, c in steps],
        **extra,
    }


def _save(conclusion="success", attempt=1, **kw):
    """The cell's listed `save` job."""
    return _job(APP_SAVE, steps=[], conclusion=conclusion, attempt=attempt, **kw)


def _newest(jobs):
    return max(j["run_attempt"] for j in jobs)


#: An `apply` job cancelled while pending: it never applied.
_CANCELLED = _job(steps=[], conclusion="cancelled", runner_id=0)


def _two_cells(tmp_path, monkeypatch, runs, check=None, urls=None, attempt="1"):
    """`stacks/app` in flight (`check`, default held by run `HOLDER`) beside a queued
    `stacks/web`, both pending."""
    return _run_main(
        tmp_path,
        monkeypatch,
        cells=[_cell("stacks/app"), _cell("stacks/web")],
        checks=[
            check or _in_flight("stacks/app", cells=2, id=1),
            _apply_check("stacks/web", cells=2, id=2),
        ],
        runs=runs,
        urls=urls,
        attempt=attempt,
    )


@pytest.mark.parametrize("status", ["in_progress", "queued", "waiting"])
def test_a_check_a_live_run_holds_refuses_the_deploy(tmp_path, monkeypatch, status):
    """Run 77 still runs, so its cell may be applying: the deploy refuses, naming the run, what a
    re-run after it ends does, and the other pending cell, and writes no lanes.

    Mutation: drop the `refuse_in_flight` call -- deploys, red.
    Mutation: call `refuse_in_flight` after `write_outputs` -- `lanes` written, red.
    Mutation: treat only `in_progress` as live -- `queued` and `waiting` read a jobs listing
    the stub does not hold and refuse as unreadable, red."""
    with pytest.raises(SystemExit) as exc:
        _two_cells(tmp_path, monkeypatch, _holder(status))
    assert str(exc.value) == _LIVE
    assert "lanes" not in github_outputs(tmp_path / "out.txt")


def test_a_newer_replan_check_does_not_hide_an_older_held_one(tmp_path, monkeypatch):
    """A same-head re-plan queued a newer `stacks/app` check while run 77, still running, holds
    the older one `in_progress`: the deploy refuses as it does with the held check alone.

    Mutation: read only each cell's newest App apply check -- deploys, red."""
    checks = [
        _in_flight("stacks/app", cells=2, id=1),
        _apply_check("stacks/web", cells=2, id=2),
        _apply_check("stacks/app", cells=2, id=3),
    ]
    with pytest.raises(SystemExit) as exc:
        _run_main(
            tmp_path,
            monkeypatch,
            cells=[_cell("stacks/app"), _cell("stacks/web")],
            checks=checks,
            runs=_holder("in_progress"),
        )
    assert str(exc.value) == _LIVE
    assert "lanes" not in github_outputs(tmp_path / "out.txt")


@pytest.mark.parametrize("name", [APP_APPLY, APP_SAVE], ids=["apply", "save"])
def test_a_completed_run_listing_a_live_job_of_the_cell_is_live(tmp_path, monkeypatch, name):
    """Run 77 reads `completed` on attempt 1, but its listing shows the cell's attempt-1 `apply`
    or `save` job not `completed`: the cell is held as live.

    Mutation: drop the cell jobs' status check -- the cell reads `ended` (the queued `apply`
    job is unknown, the queued `save` did not succeed), red."""
    jobs = [_job(), _save()] if name == APP_SAVE else []
    jobs = [j for j in jobs if j["name"] != name] + [_job(name, steps=[], status="queued")]
    with pytest.raises(SystemExit) as exc:
        _two_cells(tmp_path, monkeypatch, _holder("completed", jobs))
    assert str(exc.value) == _LIVE


@pytest.mark.parametrize(
    "again",
    [{"status": "completed", "run_attempt": 2}, {"status": "queued", "run_attempt": 1}],
    ids=["attempt advanced", "queued"],
)
def test_a_rerun_between_the_reads_holds_the_cell_live(tmp_path, monkeypatch, again):
    """Run 77 reads `completed` on attempt 1 and its cell job never applied, but read again after
    the listing it is a newer attempt, or queued again: a re-run whose jobs may not be listed yet
    may still apply the cell, so the cell is held as live.

    Mutation: skip the second read -- deploys, red.
    Mutation: compare the status only -- the advanced attempt deploys, red.
    Mutation: compare the attempt only -- the queued read deploys, red."""
    runs = _holder("completed", [_CANCELLED], again=again)
    with pytest.raises(SystemExit) as exc:
        _two_cells(tmp_path, monkeypatch, runs)
    assert str(exc.value) == _LIVE


def test_a_listed_job_of_a_later_attempt_holds_the_cell_live(tmp_path, monkeypatch):
    """Both run reads show attempt 1 `completed`, but the listing already shows an attempt-2
    `detect` queued: the re-run started and the run reads lag it. The cell's attempt-1 job never
    applied, but attempt 2 may still apply it, so the cell is held as live.

    Mutation: drop the job-attempt check -- deploys, red."""
    jobs = [_CANCELLED, _job(name="deploy / detect", steps=[], status="queued", attempt=2)]
    with pytest.raises(SystemExit) as exc:
        _two_cells(tmp_path, monkeypatch, _holder("completed", jobs))
    assert str(exc.value) == _LIVE


def test_a_listing_below_the_run_attempt_holds_the_cell_live(tmp_path, monkeypatch):
    """Both run reads show attempt 2 `completed`, but the listing holds only attempt-1 jobs, the
    cell's among them never applied: the listing is stale, so it cannot show what attempt 2 did,
    and the cell is held as live.

    Mutation: hold only on a later attempt (`>`) -- deploys, red."""
    jobs = [_job(steps=[("Set up job", "success"), ("Apply the cell", "skipped")])]
    with pytest.raises(SystemExit) as exc:
        _two_cells(tmp_path, monkeypatch, _holder("completed", jobs, attempt=2))
    assert str(exc.value) == _LIVE


def test_a_stuck_job_of_another_cell_does_not_hold_the_cell(tmp_path, monkeypatch, capsys):
    """Run 77 reads `completed` and lists a job of another cell still `in_progress`; the cell's
    own job never applied, so the cell deploys with the warning.

    Mutation: count every listed job's status -- held as live, red."""
    jobs = [_job(name=WEB_APPLY, steps=[], status="in_progress"), _CANCELLED]
    parsed = _two_cells(tmp_path, monkeypatch, _holder("completed", jobs, attempt=_newest(jobs)))
    assert [c["stack"] for c in wave_cells(parsed)] == ["stacks/app", "stacks/web"]
    assert "run 77 ended before applying this cell" in capsys.readouterr().err


_NOT_STARTED = {
    "skipped": [_job(steps=[("Set up job", "success"), ("Apply the cell", "skipped")])],
    "cancelled while pending": [_CANCELLED, _save("skipped")],
    "pre-apply failed, apply failed": [
        _job(steps=[("Pre-apply check", "failure"), ("Apply the cell", "failure")]),
        _save("failure"),
    ],
    "pre-apply failed, apply succeeded": [
        _job(steps=[("Pre-apply check", "failure"), ("Apply the cell", "success")])
    ],
    "never applied, carried": [
        _job(steps=[], conclusion="cancelled", started="2026-11-20T09:00:00Z", runner_id=0),
        _job(
            steps=[], conclusion="cancelled", started="2026-11-20T09:00:00Z", attempt=2, runner_id=0
        ),
    ],
}


@pytest.mark.parametrize("jobs", _NOT_STARTED.values(), ids=_NOT_STARTED.keys())
def test_an_ended_run_that_never_applied_the_cell_deploys_it_with_a_warning(
    tmp_path, monkeypatch, capsys, jobs
):
    """Run 77 ended and no attempt's `apply` job applied the cell: `Apply the cell` `skipped`,
    cancelled while pending with no steps (also as attempt 2's carried copy), or a failed
    `Pre-apply check`, after which `Apply the cell` runs only to refuse.
    Probe (runs 43968821022 and 43968821153): a leg that started `Apply the cell` never lists it
    `skipped`, and a pre-apply failure lists it `success`. Nothing writes the check again, so
    the deploy queues it and warns.

    Mutation: refuse on any ended run -- refuses, red.
    Mutation: drop the `Pre-apply check` clause -- the two pre-apply cases refuse, red."""
    parsed = _two_cells(tmp_path, monkeypatch, _holder("completed", jobs, attempt=_newest(jobs)))
    assert [c["stack"] for c in wave_cells(parsed)] == ["stacks/app", "stacks/web"]
    warnings = [line for line in capsys.readouterr().err.splitlines() if "run 77" in line]
    assert warnings == [
        (
            "::warning::stacks/app / dev-eu: run 77 ended before applying this cell and left "
            "its apply check in progress; this deploy queues it"
        )
    ]


_STARTED = {
    "success, no save": [_job()],
    "success, save failed": [_job(), _save("failure")],
    "failure": [_job(steps=[("Apply the cell", "failure")], conclusion="failure")],
    "cancelled": [_job(steps=[("Apply the cell", "cancelled")], conclusion="cancelled")],
    "no conclusion": [_job(steps=[("Apply the cell", None)])],
    "unnamed step": [_job(steps=[("Run ship-iac/shipmate/actions/apply-cell@main", "success")])],
    "one of two jobs": [_CANCELLED, _job(steps=[("Apply the cell", "failure")])],
    "pre-apply passed, apply failed": [
        _job(steps=[("Pre-apply check", "success"), ("Apply the cell", "failure")]),
        _save("failure"),
    ],
    "no job": [_job(name=WEB_APPLY)],
    "older job shape": [_job(name=APP_APPLY.removesuffix(" / apply"))],
    "attempt 1 unsaved, attempt 2 refused": [
        _job(),
        _save("failure"),
        _job(steps=[("Pre-apply check", "failure"), ("Apply the cell", "failure")], attempt=2),
        _save("failure", attempt=2),
    ],
}


@pytest.mark.parametrize("jobs", _STARTED.values(), ids=_STARTED.keys())
def test_an_ended_run_whose_apply_may_have_started_refuses(tmp_path, monkeypatch, jobs):
    """Run 77 ended and an attempt's `apply` job lists `Apply the cell` as started (any
    conclusion but `skipped`) after a `Pre-apply check` that did not fail, or lists steps
    without either, or one of two jobs did, and no `save` of that attempt or a
    later one succeeded; or the run lists no job of the cell under the job names this engine
    reads: the cell may have applied without saving its state, so the deploy refuses and names
    the procedure.

    Mutation: deploy every ended run -- deploys, red.
    Mutation: drop `not mine or` in `holder_state` -- the no-job cases deploy, red.
    Mutation: treat only `success` as started -- the other started cases deploy, red.
    Mutation: count any `Pre-apply check` conclusion as not started -- the pre-apply-passed case
    deploys, red.
    Mutation: classify a `save` `failure` after an applied attempt as saved -- the save-failed
    cases read `saved`, red."""
    with pytest.raises(SystemExit) as exc:
        _two_cells(tmp_path, monkeypatch, _holder("completed", jobs, attempt=_newest(jobs)))
    assert str(exc.value) == (
        "::error::deploy refused: stacks/app / dev-eu were left in progress by run 77, which "
        "ended after their apply may have started, so their state may not be saved. "
        + _TROUBLESHOOT_LOST
        + _OTHERS
    )


_SAVED = {
    "applied, saved": [_job(), _save()],
    "unknown, saved": [_job(steps=[]), _save()],
    "saved by a later attempt": [
        _job(),
        _save("failure"),
        _job(steps=[("Pre-apply check", "failure"), ("Apply the cell", "failure")], attempt=2),
        _save(attempt=2),
    ],
    "saved, carried": [
        _job(started="2026-11-20T09:00:00Z"),
        _save(started="2026-11-20T09:00:01Z"),
        _job(started="2026-11-20T09:00:00Z", attempt=2, steps=[]),
        _save(started="2026-11-20T09:00:01Z", attempt=2),
    ],
}


@pytest.mark.parametrize("jobs", _SAVED.values(), ids=_SAVED.keys())
def test_an_ended_run_that_saved_any_state_of_the_cell_refuses_naming_the_by_hand_return(
    tmp_path, monkeypatch, jobs
):
    """Run 77 ended after an attempt applied the cell, or may have, and that attempt's `save` or
    a later one succeeded: the state is saved but the check stays in progress, so the deploy
    refuses and points at the by-hand return.

    Mutation: read an unknown `apply` verdict as not applied -- the unknown case deploys, red.
    Mutation: read every ended run that applied as `ended` -- the state-loss text, red."""
    with pytest.raises(SystemExit) as exc:
        _two_cells(tmp_path, monkeypatch, _holder("completed", jobs, attempt=_newest(jobs)))
    assert str(exc.value) == (
        "::error::deploy refused: stacks/app / dev-eu were left in progress by run 77, which "
        "may have applied them and saved any state their apply left. Follow "
        f"{_BY_HAND}, then re-run this deploy." + _OTHERS
    )


def test_the_held_check_apply_complete_writes_refuses_as_a_state_loss(tmp_path, monkeypatch):
    """Run 77's `complete` job holds the cell from one jobs listing (apply `success`, save
    `failure`) and writes the held check; the deploy reads that check and the same listing and
    refuses with the state-loss text, not as an unknown holder.

    Mutation: `apply-complete` links the `save` job (`<run page>/job/<id>`) -- `unknown`,
    red."""
    for k, v in {
        "GITHUB_SERVER_URL": "https://github.com",
        "GITHUB_REPOSITORY": "acme/iac",
        "GITHUB_RUN_ID": HOLDER,
    }.items():
        monkeypatch.setenv(k, v)
    listing = [
        {**_job("deploy / waves / L0-W0 / complete"), "id": 5},
        {**_job(), "id": 6},
        {**_save("failure"), "id": 7},
    ]
    rows, unresolved = ac.classify(
        {"L0-W0": {"shipmate / apply / dev-eu / stacks/app": [1]}},
        {"L0-W0": "success"},
        listing,
        ac.ag.level_of(listing, "5"),
        ac._own(listing, "5").get("run_attempt"),
    )
    assert (rows, unresolved) == (
        [
            {
                "check": "shipmate / apply / dev-eu / stacks/app",
                "ids": [1],
                "conclusion": None,
                "job_id": None,
                "url": None,
                "held": True,
            }
        ],
        [],
    )
    [entry] = ac.writes(rows[0], "acme/iac")
    base = _apply_check("stacks/app", cells=2, id=entry["id"])
    check = {**base, **pc.with_output(entry, base)}
    assert check["status"] == "in_progress"
    cause = dd.ad.holder_state("acme/iac", _cell("stacks/app"), check, {HOLDER: ("ended", listing)})
    assert cause == ("ended", HOLDER)
    with pytest.raises(SystemExit) as exc:
        _two_cells(tmp_path, monkeypatch, _holder("completed", listing), check=check)
    assert str(exc.value) == (
        "::error::deploy refused: stacks/app / dev-eu were left in progress by run 77, which "
        "ended after their apply may have started, so their state may not be saved. "
        + _TROUBLESHOOT_LOST
        + _OTHERS
    )


@pytest.mark.parametrize(
    "stage", ["deploy / waves / L0-W0", "deploy / waves / lane 1 of 2 / L0-W0"], ids=["m36", "lane"]
)
@pytest.mark.parametrize(
    ("save", "cause", "unsaved"), [("success", "saved", []), ("failure", "ended", [1])]
)
def test_holder_state_and_unsaved_read_rows_with_and_without_a_lane(
    monkeypatch, stage, save, cause, unsaved
):
    """A row names its stage with or without a lane before it; `cell_part` reads either shape.
    Mutation: `cell_part`'s pattern requires `LANE` before the stage -- the `m36` cases
    read no row: `ended` and `[]`, red."""
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GITHUB_REPOSITORY", "acme/iac")
    applied = [{"name": n, "conclusion": "success"} for n in ("Pre-apply check", "Apply the cell")]
    listing = [
        {
            "id": 6,
            "run_attempt": 1,
            "name": f"{stage} / dev-eu / stacks/app / apply",
            "status": "completed",
            "conclusion": "success",
            "started_at": "2026-11-17T19:44:19Z",
            "steps": applied,
        },
        {
            "id": 7,
            "run_attempt": 1,
            "name": f"{stage} / dev-eu / stacks/app / save",
            "status": "completed",
            "conclusion": save,
            "started_at": "2026-11-17T19:44:46Z",
            "steps": [],
        },
    ]
    check = {"id": 1, "details_url": f"https://github.com/acme/iac/actions/runs/{HOLDER}"}
    runs = {HOLDER: ("ended", listing)}
    assert dd.ad.holder_state("acme/iac", _cell("stacks/app"), check, runs) == (cause, HOLDER)
    assert dd.ad.ag.unsaved(listing, "stacks/app", "dev-eu") == unsaved


def test_holder_state_reads_a_bool_runner_as_a_runner(monkeypatch):
    """`runner_id` `False` is no proof that no runner took the job, so a `queued` `cancelled`
    job with it has not ended and is live. Mutation: `_has_runner` reads
    `job.get("runner_id") not in (0, None)` -- `False == 0`, `ended`, red."""
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GITHUB_REPOSITORY", "acme/iac")
    job = _job(steps=[], status="queued", conclusion="cancelled", runner_id=False)
    check = {"id": 1, "details_url": f"https://github.com/acme/iac/actions/runs/{HOLDER}"}
    runs = {HOLDER: ("ended", [job])}
    assert dd.ad.holder_state("acme/iac", _cell("stacks/app"), check, runs) == ("live", HOLDER)


def test_holder_state_reads_a_job_completed_with_no_conclusion_as_ended(monkeypatch):
    """`completed` alone ends a job, so its run no longer holds the cell live. Mutation: read
    `ag.concluded(j) is None` in place of `not ag.ended(j)` in `holder_state` -- `live`, red."""
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GITHUB_REPOSITORY", "acme/iac")
    job = {**_job(), "conclusion": None}
    check = {"id": 1, "details_url": f"https://github.com/acme/iac/actions/runs/{HOLDER}"}
    runs = {HOLDER: ("ended", [job])}
    assert dd.ad.holder_state("acme/iac", _cell("stacks/app"), check, runs) == ("ended", HOLDER)


_GH_500 = SystemExit("::error::gh api repos/acme/iac/actions/runs/77 failed\nHTTP 500: boom")


_NEVER_APPLIED = [_CANCELLED]
_BAD_ATTEMPTS = [None, True, "2"]


@pytest.mark.parametrize(
    ("runs", "reads"),
    [
        ({RUN_PATH: _GH_500}, (3, 0)),
        ({**_holder("completed"), JOBS_PATH: _GH_500}, (1, 3)),
        (_holder("completed", []), (1, 1)),
        (
            _holder(
                "completed",
                [_job(name="apply / run / waves / L0-W0 / dev-eu / stacks/web / apply")],
                total=2,
            ),
            (1, 1),
        ),
        ({RUN_PATH: json.dumps({"id": 77, "run_attempt": 1})}, (1, 0)),
        ({RUN_PATH: json.dumps({"id": 77, "status": "completed"})}, (1, 0)),
        *[(_holder("completed", _NEVER_APPLIED, attempt=bad), (1, 0)) for bad in _BAD_ATTEMPTS],
        *[
            (
                _holder(
                    "completed", _NEVER_APPLIED, again={"status": "completed", "run_attempt": bad}
                ),
                (2, 1),
            )
            for bad in _BAD_ATTEMPTS
        ],
        (_holder("completed", _NEVER_APPLIED, again=_GH_500), (4, 1)),
        *[(_holder("completed", [_job(steps=[], attempt=bad)]), (1, 1)) for bad in _BAD_ATTEMPTS],
    ],
    ids=[
        "run read",
        "jobs listing",
        "empty listing",
        "short listing",
        "no status",
        "run with no attempt",
        *[f"first attempt {bad!r}" for bad in _BAD_ATTEMPTS],
        *[f"second attempt {bad!r}" for bad in _BAD_ATTEMPTS],
        "second read",
        *[f"job attempt {bad!r}" for bad in _BAD_ATTEMPTS],
    ],
)
def test_a_holding_run_that_cannot_be_read_completely_refuses(tmp_path, monkeypatch, runs, reads):
    """A run read (first or second) or jobs listing that fails after its retries, an empty
    listing, a listing short of its `total_count`, and a run read with no string status or no
    int `run_attempt` (null, true or "2", on either read) or a listed job with one each refuse
    naming the run, with no traceback: the cell may be applying. A repeat points at the by-hand
    section. `reads` counts the run reads and the jobs listing reads. Under `filter=all`,
    `total_count` counts every attempt's jobs: a probe of run 43649538511 listed 51 of 51 under
    `all` and 38 of 38 under `latest`.

    Mutation: deploy on a failed read -- deploys, red.
    Mutation: deploy on a failed listing -- deploys, red.
    Mutation: list without the count check -- the short listing deploys, red.
    Mutation: read a missing status as `completed` -- the listing is read, red.
    Mutation: `isinstance` in place of `type(...) is int` -- a `true` attempt on both reads
    deploys, red.
    Mutation: accept a job with a non-int attempt -- a traceback or a deploy, red."""
    monkeypatch.setattr(_shipmate, "_sleep", lambda s: None)
    urls = []
    with pytest.raises(SystemExit) as exc:
        _two_cells(tmp_path, monkeypatch, runs, urls=urls)
    assert str(exc.value) == (
        "::error::deploy refused: stacks/app / dev-eu: run 77 could not be read completely; "
        f"re-run this deploy. If it fails the same way, follow {_BY_HAND}." + _OTHERS
    )
    assert (urls.count(RUN_PATH), urls.count(JOBS_PATH)) == reads


OWN_JOBS_PATH = f"repos/acme/iac/actions/runs/{OWN_RUN}/jobs?filter=all&per_page=100&page=1"
#: Attempt 2's own `detect`, running.
_OWN_DETECT = _job(name="deploy / detect", steps=[], status="in_progress", attempt=2)


def _own(jobs):
    """`_run_main`'s `runs` answering this run's own jobs listing with `jobs`."""
    rows = [{"id": i, **j} for i, j in enumerate(jobs, 1)]
    return {OWN_JOBS_PATH: json.dumps({"total_count": len(jobs), "jobs": rows})}


def test_a_deploy_rerun_passes_its_own_in_progress_checks(tmp_path, monkeypatch):
    """Attempt 2 of this deploy meets the checks its attempt 1 flipped, naming this run's page
    (which carries no attempt), and attempt 1 applied and saved the cell: it deploys, reads no
    run, and lists its own jobs once.

    Mutation: drop the own-run exclusion -- run 900 is read, red.
    Mutation: compare with a URL carrying the attempt -- run 900 is read, red."""
    urls = []
    parsed = _two_cells(
        tmp_path,
        monkeypatch,
        runs=_own([_job(), _save(), _OWN_DETECT]),
        check=_in_flight("stacks/app", url=RUN_PAGE + OWN_RUN, cells=2, id=1),
        urls=urls,
        attempt="2",
    )
    assert [c["stack"] for c in wave_cells(parsed)] == ["stacks/app", "stacks/web"]
    assert [u for u in urls if "/actions/runs/" in u] == [OWN_JOBS_PATH]


@pytest.mark.parametrize(
    "check",
    [
        _in_flight("stacks/app", url=RUN_PAGE + OWN_RUN, cells=2, id=1),
        _apply_check("stacks/app", cells=2, id=1),
    ],
    ids=["own flip", "queued"],
)
def test_a_deploy_rerun_refuses_a_cell_its_earlier_attempt_left_unsaved(
    tmp_path, monkeypatch, check
):
    """Attempt 2 of this deploy lists its own run: attempt 1 applied `stacks/app` and its `save`
    failed. Whatever the check reads, the deploy refuses naming this run's earlier attempt.

    Mutation: skip the own-run read on attempt 2 -- deploys, red.
    Mutation: key the cell `ended` in `_own_unsaved` -- the ended-run text, red."""
    with pytest.raises(SystemExit) as exc:
        _two_cells(
            tmp_path,
            monkeypatch,
            runs=_own([_job(), _save("failure"), _OWN_DETECT]),
            check=check,
            attempt="2",
        )
    assert str(exc.value) == (
        "::error::deploy refused: stacks/app / dev-eu may have been applied by an earlier attempt "
        "of this deploy, run 900, without saving their state. " + _TROUBLESHOOT_LOST + _OTHERS
    )


@pytest.mark.parametrize(
    "runs",
    [
        {OWN_JOBS_PATH: _GH_500},
        _own([]),
        _own([{**_OWN_DETECT, "run_attempt": None}]),
    ],
    ids=["failed", "empty", "job attempt null"],
)
def test_a_deploy_rerun_that_cannot_list_its_own_jobs_refuses(tmp_path, monkeypatch, runs):
    """A failed, empty or malformed listing of this run's own jobs on attempt 2 refuses every
    pending cell naming this deploy's own jobs: this run always lists its own `detect`, and the
    by-hand return alone cannot clear the refusal.

    Mutation: read a listing that is not None as readable (no `newest_attempt` check) -- the
    empty and null-attempt cases deploy, red.
    Mutation: key the cells `unreadable` in `_own_unsaved` -- the other-run text, red."""
    monkeypatch.setattr(_shipmate, "_sleep", lambda s: None)
    with pytest.raises(SystemExit) as exc:
        _two_cells(
            tmp_path,
            monkeypatch,
            runs=runs,
            check=_apply_check("stacks/app", cells=2, id=1),
            attempt="2",
        )
    assert str(exc.value) == (
        "::error::deploy refused: stacks/app / dev-eu, stacks/web / dev-eu: this deploy, run 900, "
        "could not read its own jobs completely. Re-run this deploy; if it keeps failing, read its "
        "earlier attempts' cell apply and save job logs, follow docs/troubleshooting.md section "
        "The apply step ran and its state was not saved for a cell whose apply ran without saving "
        "its state, complete by hand the apply checks of cells whose change is applied and state "
        f"saved, as in {_BY_HAND}, and apply the rest through a new pull request touching their "
        "stacks."
    )


@pytest.mark.parametrize(
    "url",
    [
        f"{RUN_PAGE}{OWN_RUN}/attempts/2",
        f"{RUN_PAGE}{HOLDER}?x",
        f"https://github.com/acme/other/actions/runs/{HOLDER}",
        "",
        None,
    ],
)
def test_a_check_naming_no_run_of_this_repository_refuses(tmp_path, monkeypatch, url):
    """A `details_url` that is not exactly a run page of this repository names no holder the
    deploy can read: it refuses naming the check id and the by-hand procedure, never telling
    the reader to wait, and reads no run.

    Mutation: match the run URL by prefix -- the `/attempts/2` and `?x` cases pass or read a
    run, red.
    Mutation: reuse the live sentence for an unknown holder -- red."""
    urls = []
    with pytest.raises(SystemExit) as exc:
        _two_cells(
            tmp_path,
            monkeypatch,
            runs={},
            check=_in_flight("stacks/app", url=url, cells=2, id=41),
            urls=urls,
        )
    assert str(exc.value) == (
        "::error::deploy refused: stacks/app / dev-eu: apply check 41 is in progress with no run "
        f"named; follow {_BY_HAND}, then re-run this deploy." + _OTHERS
    )
    assert [u for u in urls if "/actions/runs/" in u] == []


def test_a_reopened_check_its_live_run_holds_refuses(tmp_path, monkeypatch):
    """A check reopened to `in_progress` keeps its old `success` conclusion; the status decides.

    Mutation: test `conclusion` instead of `status` -- deploys, red."""
    check = {**_in_flight("stacks/app", cells=2, id=1), "conclusion": "success"}
    with pytest.raises(SystemExit, match="held in progress by run 77"):
        _two_cells(tmp_path, monkeypatch, _holder("in_progress"), check=check)


def test_a_queued_check_reads_no_run(tmp_path, monkeypatch):
    """A `queued` check is pending work as before, whatever its `details_url`.

    Mutation: refuse every not-done check -- refuses, red."""
    urls = []
    check = {**_apply_check("stacks/app", cells=2, id=1), "details_url": RUN_PAGE + HOLDER}
    parsed = _two_cells(tmp_path, monkeypatch, runs={}, check=check, urls=urls)
    assert [c["stack"] for c in wave_cells(parsed)] == ["stacks/app", "stacks/web"]
    assert [u for u in urls if "/actions/runs/" in u] == []


def test_a_stranded_check_refuses_before_an_in_flight_one(tmp_path, monkeypatch):
    """`stacks/gone` lost its tags and its check is in flight; `stacks/app`'s is too. The
    stranded refusal names it first.

    Mutation: call `refuse_in_flight` before `refuse_stranded_checks` -- the in-flight text,
    red."""
    with pytest.raises(SystemExit) as exc:
        _run_main(
            tmp_path,
            monkeypatch,
            cells=[],
            checks=[
                _in_flight("stacks/app", cells=2, id=1),
                _in_flight("stacks/gone", cells=2, id=2),
            ],
            stacks={"stacks/app": ["env/dev-eu"], "stacks/gone": []},
            deps={"stacks/app": set(), "stacks/gone": set()},
            runs=_holder("in_progress"),
        )
    assert str(exc.value).startswith(
        "::error::deploy aborted: shipmate / apply / dev-eu / stacks/gone: "
    )


def test_an_in_flight_check_refuses_before_its_missing_digest(tmp_path, monkeypatch):
    """`stacks/app`'s in-flight check records no plan-text digest: the in-flight refusal speaks,
    not the digest refusal, whose remedy is a re-plan.

    Mutation: call `refuse_in_flight` after `with_plan_runs` -- the digest text, red."""
    check = _in_flight("stacks/app", plan_sha256=None, cells=2, id=1)
    with pytest.raises(SystemExit, match="held in progress by run 77"):
        _two_cells(tmp_path, monkeypatch, _holder("in_progress"), check=check)


def test_the_cell_names_the_steps_the_deploy_reads():
    """The deploy finds whether a cell applied in a jobs listing by these step names.

    Mutation: rename `cell.yml`'s `Apply the cell` step -- red.
    Mutation: rename `cell.yml`'s `Pre-apply check` step -- red.
    Mutation: rename `apply-gate.APPLY_STEP` or `PRE_APPLY_STEP` -- red."""
    assert (dd.ad.ag.PRE_APPLY_STEP, dd.ad.ag.APPLY_STEP) == ("Pre-apply check", "Apply the cell")
    names = [
        (s.get("name"), s["uses"].rsplit("/", 1)[1])
        for s in workflow_jobs("cell.yml")["apply"]["steps"]
        if s.get("uses", "").endswith(("/pre-apply", "/apply-cell"))
    ]
    assert names == [("Pre-apply check", "pre-apply"), ("Apply the cell", "apply-cell")]


def test_main_keeps_a_chain_in_one_lane(tmp_path, monkeypatch):
    """`b` runs after `a`, both in dev: one lane of two stages. Mutation: pass `{}` for the tags to
    `stage_outputs` in `main` -- no walk reaches `a`, two lanes: red."""
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        cells=[_cell("stacks/a", "dev"), _cell("stacks/b", "dev")],
        checks=[
            _apply_check(s, "dev", cells=2, id=i + 1)
            for i, s in enumerate(("stacks/a", "stacks/b"))
        ],
        deps={"stacks/a": set(), "stacks/b": {"stacks/a"}},
    )
    assert [lane["keys"] for lane in json.loads(parsed["lanes"])] == [["L0-W0", "L0-W1"]]


#: `refuse_merged_config`'s refusal of `stacks/app` and `stacks/web`, hand-written.
_MERGED_REFUSAL = (
    "::error::deploy aborted: stacks/app / dev-eu, stacks/web / dev-eu: the merged "
    f"configuration differs from the reviewed head {HEAD} (the base changed these stacks). This "
    "deploy applies nothing, so these other cells of this merge are not applied either: "
    "stacks/db / dev-eu. " + _BEHIND_REMEDY
)


def test_main_skips_the_compare_with_no_cell(tmp_path, monkeypatch):
    """A deploy with no cell runs no compare: no fetch, worktree or listing, and no refusal.

    Mutation: drop the no-cell skip -- the compare runs, red."""

    def compare(head, merge, pr_number):
        raise AssertionError("compare ran")

    parsed = _run_main(tmp_path, monkeypatch, cells=[], checks=[], changed=compare)
    assert parsed["empty"] == "true"


def _completed(check, **kw):
    return {**check, "status": "completed", "conclusion": "success", **kw}


def test_main_compares_the_merged_tree_before_the_check_listing(tmp_path, monkeypatch):
    """The compare gets the head, the merge and the pull request number, and runs before the
    check-run listing that `pending` is read from.

    Mutation: call `config_changed_stacks` after `filter_pending` -- the listing already read,
    red."""
    urls, calls = [], []

    def compare(head, merge, pr_number):
        calls.append((head, merge, pr_number, list(urls)))
        return set()

    _run_main(
        tmp_path,
        monkeypatch,
        cells=[_cell("stacks/app")],
        checks=[_apply_check("stacks/app", cells=1)],
        urls=urls,
        changed=compare,
    )
    assert calls == [(HEAD, "merge123", "7", [])]


def test_main_refuses_completed_and_pending_cells_whose_merged_config_differs(
    tmp_path, monkeypatch
):
    """`stacks/app`'s check completed `success` before merge and `stacks/web`'s is pending,
    both planned on the old base; the base also changed both stacks. The deploy refuses naming
    both and the other pending cell, and writes no wave.

    Mutation: drop the `refuse_merged_config` call -- no refusal, red.
    Mutation: refuse over `pending` instead of `cells` -- `stacks/app` not named, red.
    Mutation: always say "this stack" -- red."""
    with pytest.raises(SystemExit) as exc:
        _run_main(
            tmp_path,
            monkeypatch,
            cells=[_cell("stacks/app"), _cell("stacks/web"), _cell("stacks/db")],
            checks=[
                _completed(_apply_check("stacks/app", cells=3, id=1)),
                _apply_check("stacks/web", cells=3, id=2),
                _apply_check("stacks/db", cells=3, id=3),
            ],
            changed={"stacks/app", "stacks/web"},
        )
    assert str(exc.value) == _MERGED_REFUSAL
    assert github_outputs(tmp_path / "out.txt") == {
        "head_sha": HEAD,
        "pr_number": "7",
        "push": '{"stacks": ["stacks/app", "stacks/db", "stacks/web"], "outside": true}',
    }


def test_main_refuses_a_legacy_completed_check_with_no_record(tmp_path, monkeypatch):
    """A completed check carrying no plan-run record still refuses when its stack's merged
    configuration differs.

    Mutation: refuse over `pending` instead of `cells` -- no refusal, red."""
    with pytest.raises(SystemExit) as exc:
        _run_main(
            tmp_path,
            monkeypatch,
            cells=[_cell("stacks/app")],
            checks=[_completed(_apply_check("stacks/app", cells=1), external_id="")],
            changed={"stacks/app"},
        )
    assert str(exc.value) == (
        "::error::deploy aborted: stacks/app / dev-eu: the merged configuration differs from "
        f"the reviewed head {HEAD} (the base changed this stack). " + _BEHIND_REMEDY
    )
