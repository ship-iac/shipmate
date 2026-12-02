"""Tests for `scripts/plan-download`: the apply cell's reviewed-plan download, retried and
classified. The gh double replaces `subprocess.run` in the script's module and drives one fake
clock with `_shipmate._sleep`; its stderr is bytes, as the real call returns it."""

import os
import pathlib
import subprocess

import _shipmate
import pytest
from _loader import ENGINE, bash_only, load_script, run_with_gh_recorder

pd = load_script("plan-download")

ART = "plan.dev-eu.stacks-app"
STACK = "stacks/app"
PLAN = {"stacks/app/stack.otplan": "plan", "fingerprint.txt": "fp", "planned-head.txt": "head"}
E503 = (
    b"error downloading plan.dev-eu.stacks-app: HTTP 503: 503 Egress is over the account limit.\n"
)
E503_TEXT = (
    "error downloading plan.dev-eu.stacks-app: HTTP 503: 503 Egress is over the account limit."
)
REPLAN = (
    "Re-plan (comment shipmate plan or push), or after the merge open a new pull request "
    "touching the stack."
)
EMPTY_RUN_ID = (
    "the plan-run-id input reached this action empty. Each cell's plan run comes from its own "
    "apply check, and the detects refuse a cell whose check records none, so an empty value here "
    "is the matrix wiring dropping it rather than a missing plan, most likely an engine reference "
    "pinned at a different revision than the rest. Re-pin every engine reference to one commit."
)


def kept(n, gh, remedy="comment the same `shipmate apply` command"):
    return (
        f"the reviewed plan artifact '{ART}' of plan run 123 could not be downloaded after {n} "
        f"attempt(s): {gh}. The reviewed plan is kept: {remedy}."
    )


def absent(gh):
    return (
        f"the reviewed plan artifact '{ART}' of plan run 123 is missing or expired ({gh}). {REPLAN}"
    )


def ok(files=None, cost=1.0):
    return ("ok", PLAN if files is None else files, cost)


def fail(stderr, rc=1, cost=1.0, partial=None):
    return ("fail", rc, stderr, cost, partial or {})


class Cell:
    """One apply cell's download step: environment, working directory, fake clock and gh."""

    def __init__(self, monkeypatch, tmp_path, capsys):
        self.capsys = capsys
        self.now = 0.0
        self.overshoot = 0.0
        self.calls, self.slept, self.jitters, self.outcomes = [], [], [], []
        self.work = tmp_path / "work"
        self.runner = tmp_path / "runner"
        self.output = tmp_path / "github_output"
        self.work.mkdir()
        self.runner.mkdir()
        monkeypatch.chdir(self.work)
        env = {
            "RUN_ID": "123",
            "ART": ART,
            "ENV": "dev-eu",
            "STACK": STACK,
            "DEPLOY": "false",
            "AUTO": "false",
            "GITHUB_SERVER_URL": "https://ghe.example.com",
            "GITHUB_API_URL": "https://ghe.example.com/api/v3",
            "GITHUB_REPOSITORY": "acme/demo",
            "RUNNER_TEMP": str(self.runner),
            "GITHUB_OUTPUT": str(self.output),
            "GH_TOKEN": "token",
            "HTTPS_PROXY": "http://proxy.example:3128",
            "GH_REPO": "other/repo",
            "GH_HOST": "other.example.com",
            "GH_ENTERPRISE_TOKEN": "other-token",
            "GH_DEBUG": "api",
            "DEBUG": "1",
            "GH_FORCE_TTY": "1",
            "GH_SENTINEL": "x",
        }
        for key in [k for k in os.environ if k.startswith("GH_")]:
            monkeypatch.delenv(key)
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        monkeypatch.setattr(pd.subprocess, "run", self.run)
        monkeypatch.setattr(_shipmate, "_sleep", self.sleep)
        monkeypatch.setattr(pd.random, "uniform", self.uniform)
        monkeypatch.setattr(pd.time, "monotonic", self.monotonic)

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds + self.overshoot

    def uniform(self, a, b):
        self.jitters.append((a, b))
        return a + 0.2 * (b - a)

    def run(self, *popenargs, input=None, capture_output=False, timeout=None, check=False, **kw):
        args = popenargs[0]
        self.calls.append(
            {"args": list(args), "capture_output": capture_output, "timeout": timeout, **kw}
        )
        if len(self.calls) > 30:
            raise AssertionError("more than 30 gh calls: the retry loop does not stop")
        outcome = self.outcomes.pop(0) if self.outcomes else fail(E503)
        dest = pathlib.Path(args[-1])
        if outcome[0] == "ok":
            _, files, cost = outcome
            rc, stderr, partial = 0, b"", {}
        else:
            _, rc, stderr, cost, partial = outcome
            files = partial
        # gh leaves its temp file and partial extraction behind when it is killed.
        pathlib.Path(kw["env"]["TMPDIR"], "gh-tmp").write_text("tmp", encoding="utf-8")
        if cost >= timeout:
            self.now += timeout
            self.extract(dest, partial)
            raise subprocess.TimeoutExpired(args, timeout)
        self.now += cost
        return self.extract(dest, files) or subprocess.CompletedProcess(args, rc, b"", stderr)

    def extract(self, dest, files):
        for rel, content in files.items():
            path = dest / rel
            if path.exists():
                # gh extracts with O_EXCL.
                return subprocess.CompletedProcess(
                    [], 1, b"", f"open {path}: file exists\n".encode()
                )
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        return None

    def go(self):
        try:
            _shipmate.run_annotated(pd.main)
            code = 0
        except SystemExit as e:
            code = e.code
        out = self.capsys.readouterr()
        self.out, self.err = out.out, out.err
        return code

    def files(self):
        return {
            p.relative_to(self.work).as_posix(): p.read_text(encoding="utf-8")
            for p in self.work.rglob("*")
            if p.is_file()
        }

    def notices(self):
        return [ln for ln in self.err.splitlines() if ln.startswith("::notice::")]

    def assert_refused(self, text, annotation=None):
        errors = [ln for ln in self.err.splitlines() if ln.startswith("::error::")]
        assert errors == [annotation or f"::error::apply aborted for dev-eu/{STACK}: {text}"]
        assert self.output.read_text(encoding="utf-8") == f"refusal={text}\n"


@pytest.fixture
def cell(monkeypatch, tmp_path, capsys):
    return Cell(monkeypatch, tmp_path, capsys)


def test_two_503s_then_success_moves_the_plan_in(cell):
    """Mutations: `classify` returns `other` for `HTTP 5\\d\\d`; drop the `.decode` of gh's
    stderr (the double returns bytes, as the real call does) -- each red."""
    cell.outcomes = [fail(E503), fail(E503), ok()]
    assert cell.go() == 0
    assert cell.files() == PLAN
    assert cell.notices() == [
        f"::notice::attempt 1 to download '{ART}' failed, retrying in 10 s: {E503_TEXT}",
        f"::notice::attempt 2 to download '{ART}' failed, retrying in 21 s: {E503_TEXT}",
    ]
    assert cell.slept == [10.5, 21.0]
    assert cell.jitters == [(0.5, 1.5), (0.5, 1.5)]
    assert not cell.output.exists()
    assert list(cell.runner.iterdir()) == []


def test_a_partial_attempt_does_not_reach_the_next_one(cell):
    """Mutation: reuse one staging directory across attempts -- red (gh's O_EXCL `file exists`)."""
    cell.outcomes = [fail(E503, partial={"stacks/app/stack.otplan": "part"}), ok()]
    assert cell.go() == 0
    assert cell.files() == PLAN
    assert "file exists" not in cell.err


def test_503_until_the_deadline_keeps_the_plan(cell):
    """Each attempt costs 1 s; delays 10.5, 21, then 42 s. The twelfth failure's delay would end
    at 463.5 s, under `MIN_ATTEMPT` before `DEADLINE`. Mutation: delete the refusal of a delay
    that would end past `DEADLINE - MIN_ATTEMPT` -- red (a twelfth sleep runs, then the time-left
    check before the launch refuses)."""
    assert cell.go() == 1
    assert len(cell.calls) == 12
    assert cell.slept == [10.5, 21.0] + [42.0] * 9
    cell.assert_refused(kept(12, E503_TEXT))
    assert cell.files() == {}


def test_a_retry_ending_with_under_min_attempt_left_is_skipped(cell):
    """Attempts of 60 s: the fifth failure's 42 s delay would end at 457.5 s, 22.5 s before the
    deadline. Mutation: compare the delay's end with `DEADLINE` instead of `DEADLINE - MIN_ATTEMPT`
    -- red (a fifth sleep runs, then the time-left check before the launch refuses)."""
    cell.outcomes = [fail(E503, cost=60.0) for _ in range(6)]
    assert cell.go() == 1
    assert len(cell.calls) == 5
    assert cell.slept == [10.5, 21.0, 42.0, 42.0]
    cell.assert_refused(kept(5, E503_TEXT))


def test_an_attempt_gets_the_time_left_less_the_retry_reserve(cell):
    """Costs 299.5 + 99 s and delays 10.5 + 21 s start the second attempt at 310 s and the third
    at 430 s: the first keeps 120 s in reserve, the later ones have under 240 s left and get it
    all. Mutation: drop the reserve (`timeout = left`) -- red."""
    cell.outcomes = [fail(E503, cost=299.5), fail(E503, cost=99.0), ok()]
    assert cell.go() == 0
    assert [c["timeout"] for c in cell.calls] == [360, 170, 50]


def test_the_time_left_is_taken_as_gh_starts(cell, monkeypatch):
    """Making the attempt directory takes 50 s. Mutation: take the time left at the top of the
    loop, before the directory is made -- red (360 instead of 310)."""
    real = pd.tempfile.mkdtemp

    def slow_mkdtemp(**kw):
        cell.now += 50.0
        return real(**kw)

    monkeypatch.setattr(pd.tempfile, "mkdtemp", slow_mkdtemp)
    cell.outcomes = [ok()]
    assert cell.go() == 0
    assert [c["timeout"] for c in cell.calls] == [310]


def test_setup_past_the_deadline_launches_no_further_attempt(cell, monkeypatch):
    """The second attempt's directory takes 460 s to make, leaving 8.5 s. Mutation: delete the
    time-left check before the launch -- red (gh starts with 8.5 s)."""
    real = pd.tempfile.mkdtemp

    def mkdtemp(**kw):
        if cell.calls:
            cell.now += 460.0
        return real(**kw)

    monkeypatch.setattr(pd.tempfile, "mkdtemp", mkdtemp)
    assert cell.go() == 1
    assert len(cell.calls) == 1
    cell.assert_refused(kept(1, E503_TEXT))
    assert list(cell.runner.iterdir()) == []


def test_setup_past_the_deadline_before_any_attempt_refuses(cell, monkeypatch):
    """Mutation: delete the time-left check before the launch -- red (gh starts)."""
    real = pd.tempfile.mkdtemp

    def mkdtemp(**kw):
        cell.now += 460.0
        return real(**kw)

    monkeypatch.setattr(pd.tempfile, "mkdtemp", mkdtemp)
    assert cell.go() == 1
    assert cell.calls == []
    cell.assert_refused(kept(0, "the download deadline passed"))


def test_a_stalled_first_attempt_is_retried(cell):
    """The double raises `subprocess.TimeoutExpired` once the attempt's cost reaches its timeout,
    as the real call does. Mutations: drop the reserve (`timeout = left`); delete
    `or _TIMED_OUT.fullmatch(text)` from `classify` -- each red."""
    cell.outcomes = [fail(E503, cost=1000.0), ok(cost=50.0)]
    assert cell.go() == 0
    assert [c["timeout"] for c in cell.calls] == [360, 109.5]
    assert cell.notices() == [
        f"::notice::attempt 1 to download '{ART}' failed, retrying in 10 s: timed out after 360 s"
    ]
    assert cell.files() == PLAN


def test_attempts_stalled_until_the_deadline_keep_the_plan(cell):
    """Both attempts time out, the second at 480 s. Mutation: return None from `attempt` on a
    timeout -- red."""
    cell.outcomes = [fail(E503, cost=1000.0), fail(E503, cost=1000.0)]
    assert cell.go() == 1
    assert len(cell.calls) == 2
    cell.assert_refused(kept(2, "timed out after 110 s"))
    assert cell.files() == {}


def test_a_timed_out_attempt_leaves_nothing_under_runner_temp(cell):
    """The double writes gh's temp file and a partial extraction, then times out; the next
    attempt is absent. Mutations: delete `shutil.rmtree(work)`; make gh's `TMPDIR`
    `<work>-tmp`, beside the attempt directory rather than inside it -- each red."""
    cell.outcomes = [
        fail(E503, cost=1000.0, partial={"stacks/app/stack.otplan": "part"}),
        fail(b"no valid artifacts found to download\n"),
    ]
    assert cell.go() == 1
    assert len(cell.calls) == 2
    assert list(cell.runner.iterdir()) == []


def test_a_sleep_past_the_deadline_launches_no_further_attempt(cell):
    """The sleep overshoots its 10.5 s delay by 500 s. Mutation: drop the time-left check before
    each launch -- red (a second attempt runs)."""
    cell.overshoot = 500.0
    assert cell.go() == 1
    assert len(cell.calls) == 1
    cell.assert_refused(kept(1, E503_TEXT))


@pytest.mark.parametrize(
    ("server", "host", "gh_env"),
    [
        ("https://github.com", "github.com", {"GH_TOKEN": "token"}),
        ("https://acme.ghe.com", "acme.ghe.com", {"GH_TOKEN": "token"}),
        ("https://ACME.GHE.COM", "acme.ghe.com", {"GH_TOKEN": "token"}),
        (
            "https://GHE.Example.com:8443",
            "ghe.example.com:8443",
            {
                "GH_TOKEN": "token",
                "GH_ENTERPRISE_TOKEN": "token",
                "GH_HOST": "ghe.example.com:8443",
            },
        ),
        (
            "https://ghe.example.com",
            "ghe.example.com",
            {"GH_TOKEN": "token", "GH_ENTERPRISE_TOKEN": "token", "GH_HOST": "ghe.example.com"},
        ),
    ],
)
def test_gh_argv_and_environment_are_whole(cell, monkeypatch, server, host, gh_env):
    """Only `GH_TOKEN` of the seeded GH_* variables reaches gh, plus the enterprise pair on a
    host other than github.com and *.ghe.com, compared case-insensitively; `--repo` and `GH_HOST`
    carry the lowercased hostname and any port. Mutations: use the URL's authority (`netloc`) as
    the host; drop the port; drop the host from `--repo`; pass `os.environ` as the child
    environment; keep every GH_* but GH_REPO; drop `TMPDIR`; set the enterprise pair on every
    host; never set it -- each red."""
    monkeypatch.setenv("GITHUB_SERVER_URL", server)
    cell.outcomes = [ok()]
    assert cell.go() == 0
    [call] = cell.calls
    work = pathlib.Path(call["args"][-1]).parent
    assert work.parent == cell.runner
    rest = {k: v for k, v in os.environ.items() if not k.startswith("GH_") and k != "DEBUG"}
    assert call == {
        "args": [
            "gh",
            "run",
            "download",
            "123",
            "--repo",
            f"{host}/acme/demo",
            "-n",
            ART,
            "-D",
            str(work / "plan"),
        ],
        "capture_output": True,
        "timeout": 360,
        "env": {**rest, **gh_env, "TMPDIR": str(work / "tmp")},
    }
    assert {k: v for k, v in call["env"].items() if k.startswith("GH_")} == gh_env


def test_no_valid_artifacts_is_absent_after_one_attempt(cell):
    """Mutation: treat absent as transient -- red."""
    cell.outcomes = [fail(b"no valid artifacts found to download\n")]
    assert cell.go() == 1
    assert len(cell.calls) == 1
    cell.assert_refused(absent("no valid artifacts found to download"))


def test_no_artifact_matches_is_absent_after_one_attempt(cell):
    """Mutation: delete this phrase from `ABSENT` -- red."""
    cell.outcomes = [fail(b"no artifact matches any of the names or patterns provided\n")]
    assert cell.go() == 1
    assert len(cell.calls) == 1
    cell.assert_refused(absent("no artifact matches any of the names or patterns provided"))


def test_an_absent_phrase_under_a_503_line_is_retried(cell):
    """Mutation: check the absent lines before the HTTP status -- red."""
    cell.outcomes = [
        fail(E503 + b"no artifact matches any of the names or patterns provided\n"),
        ok(),
    ]
    assert cell.go() == 0
    assert len(cell.calls) == 2
    assert cell.files() == PLAN


def test_an_absent_phrase_under_a_warning_line_is_absent(cell):
    """Mutation: require the whole text to be one of `ABSENT` (`text.strip() in ABSENT`) -- red."""
    cell.outcomes = [fail(b"! warning: a gh line\nno valid artifacts found to download\n")]
    assert cell.go() == 1
    assert len(cell.calls) == 1
    cell.assert_refused(absent("! warning: a gh line; no valid artifacts found to download"))


def test_a_listing_404_keeps_the_plan(cell):
    """Mutation: classify the listing 404 absent -- red."""
    cell.outcomes = [
        fail(
            b"error fetching artifacts: HTTP 404: Not Found "
            b"(https://api.github.com/repos/acme/demo/actions/runs/123/artifacts?per_page=100)\n"
        )
    ]
    assert cell.go() == 1
    assert len(cell.calls) == 1
    cell.assert_refused(
        kept(
            1,
            "error fetching artifacts: HTTP 404: Not Found "
            "(https://api.github.com/repos/acme/demo/actions/runs/123/artifacts",
        )
    )


def test_an_unrecognised_403_keeps_the_plan_and_names_the_deploy_remedy(cell, monkeypatch):
    """Mutation: classify an unrecognised error as transient -- red."""
    monkeypatch.setenv("DEPLOY", "true")
    cell.outcomes = [
        fail(b"error downloading x: HTTP 403: Resource not accessible by integration\n")
    ]
    assert cell.go() == 1
    assert len(cell.calls) == 1
    cell.assert_refused(
        kept(
            1,
            "error downloading x: HTTP 403: Resource not accessible by integration",
            "re-run the deploy",
        )
    )


@pytest.mark.parametrize(
    "stderr",
    [
        b"HTTP 403: You have exceeded a secondary rate limit. Please wait a few minutes.\n",
        b"error downloading x: HTTP 429: Too Many Requests\n",
        b"HTTP 403: API rate limit already exceeded for installation ID 1.\n",
    ],
)
def test_a_throttled_attempt_waits_out_the_rate_limit(cell, stderr):
    """Mutation: use the transient delay for a throttled attempt -- red."""
    cell.outcomes = [fail(stderr), ok()]
    assert cell.go() == 0
    assert cell.slept == [66.0]
    assert cell.jitters == [(1.0, 1.5)]


def test_a_nonzero_exit_with_empty_stderr_keeps_the_plan(cell):
    """Mutation: treat a nonzero exit with empty stderr as success -- red."""
    cell.outcomes = [fail(b"")]
    assert cell.go() == 1
    cell.assert_refused(kept(1, "gh exited 1 with no message"))


def test_a_zero_exit_missing_a_plan_file_refuses_and_leaves_the_checkout(cell):
    """Mutations: skip the three-file check; use the kept-plan form -- each red."""
    (cell.work / "fingerprint.txt").write_text("old", encoding="utf-8")
    cell.outcomes = [ok({k: v for k, v in PLAN.items() if k != "fingerprint.txt"})]
    assert cell.go() == 1
    cell.assert_refused(
        f"the reviewed plan artifact '{ART}' of plan run 123 does not hold the files a plan "
        "uploads. Re-plan (comment shipmate plan or push), or after the merge open a new pull "
        "request touching the stack."
    )
    assert cell.files() == {"fingerprint.txt": "old"}


def test_an_artifact_file_the_checkout_already_has_refuses(cell):
    """Mutations: allow overwrite (drop the existing-destination check); drop the remedy -- each
    red."""
    (cell.work / "planned-head.txt").write_text("mine", encoding="utf-8")
    cell.outcomes = [ok()]
    assert cell.go() == 1
    cell.assert_refused(
        f"the reviewed plan artifact '{ART}' holds planned-head.txt, which this checkout "
        "already has. Remove planned-head.txt from the branch, then re-plan (comment shipmate "
        "plan or push), or after the merge open a new pull request that removes it and touches "
        "the stack."
    )
    assert cell.files() == {"planned-head.txt": "mine"}


def test_a_symlink_on_an_artifact_path_refuses(cell, monkeypatch):
    """`stacks` reads as a symlink through an `os.path.islink` double: Windows withholds the
    privilege to make one Python sees. Mutations: drop the symlink check on the destination's
    parents; name the destination rather than its symlinked parent -- each red."""
    real = os.path.islink
    (cell.work / "stacks").mkdir()
    monkeypatch.setattr(
        pd.os.path, "islink", lambda path: os.fspath(path) == "stacks" or real(path)
    )
    cell.outcomes = [ok()]
    assert cell.go() == 1
    cell.assert_refused(
        f"the reviewed plan artifact '{ART}' holds stacks, which this checkout already has. "
        "Remove stacks from the branch, then re-plan (comment shipmate plan or push), or after "
        "the merge open a new pull request that removes it and touches the stack."
    )
    assert cell.files() == {}


def test_a_file_on_an_artifact_parent_path_refuses_before_any_move(cell):
    """`stacks` is a file; `fingerprint.txt` and `planned-head.txt` are checked first. Mutation:
    drop the not-a-directory test from `_occupied` -- red (two files move, then the move under
    `stacks` fails)."""
    (cell.work / "stacks").write_text("file", encoding="utf-8")
    cell.outcomes = [ok()]
    assert cell.go() == 1
    cell.assert_refused(
        f"the reviewed plan artifact '{ART}' holds stacks, which this checkout already has. "
        "Remove stacks from the branch, then re-plan (comment shipmate plan or push), or after "
        "the merge open a new pull request that removes it and touches the stack."
    )
    assert cell.files() == {"stacks": "file"}


def test_a_root_stack_moves_its_plan_in(cell, monkeypatch):
    """The matrix names a repository-root stack `.`; gh extracts `stack.otplan`. Mutation: drop
    the `posixpath.normpath` -- red (the three-file check refuses)."""
    monkeypatch.setenv("STACK", ".")
    files = {"stack.otplan": "plan", "fingerprint.txt": "fp", "planned-head.txt": "head"}
    cell.outcomes = [ok(files)]
    assert cell.go() == 0, cell.err
    assert cell.files() == files


def test_a_4xx_saying_something_went_wrong_keeps_the_plan(cell):
    """Mutation: drop the HTTP status branch from `classify` -- red (`TRANSIENT` retries it)."""
    cell.outcomes = [fail(b"HTTP 403: Something went wrong\n")]
    assert cell.go() == 1
    assert len(cell.calls) == 1
    cell.assert_refused(kept(1, "HTTP 403: Something went wrong"))


def test_a_403_denying_a_rate_limit_keeps_the_plan(cell):
    """Mutation: match `rate limit` anywhere in a 403 -- red (throttled)."""
    cell.outcomes = [fail(b"HTTP 403: Access denied; no rate limit was exceeded\n")]
    assert cell.go() == 1
    assert len(cell.calls) == 1
    cell.assert_refused(kept(1, "HTTP 403: Access denied; no rate limit was exceeded"))


@pytest.mark.parametrize(
    "stderr",
    [
        b"HTTP 403: Access denied\nYou have exceeded a secondary rate limit.\n",
        b"HTTP 403: no secondary rate limit applies\n",
    ],
)
def test_a_403_whose_status_line_names_no_exceeded_limit_keeps_the_plan(cell, stderr):
    """Mutations: search the whole text for the rate-limit texts; match a bare
    `secondary rate limit` -- each red (throttled)."""
    cell.outcomes = [fail(stderr)]
    assert cell.go() == 1
    assert len(cell.calls) == 1
    cell.assert_refused(kept(1, "; ".join(stderr.decode().strip().splitlines())))


def test_a_status_token_is_three_digits(cell):
    """Mutations: drop the trailing `\\b` from `_STATUS`; drop it from `TRANSIENT`'s `HTTP
    5\\d\\d` -- each red (read as a 504 and retried)."""
    cell.outcomes = [fail(b"HTTP 5040: odd\n")]
    assert cell.go() == 1
    assert len(cell.calls) == 1
    cell.assert_refused(kept(1, "HTTP 5040: odd"))


@pytest.mark.parametrize("server", ["", "https://", "https://ghe.example.com:port"])
def test_a_server_url_with_no_host_refuses(cell, monkeypatch, server):
    """Mutation: delete the no-host refusal from `main` -- red (a traceback, or gh starts)."""
    monkeypatch.setenv("GITHUB_SERVER_URL", server)
    assert cell.go() == 1
    assert cell.calls == []
    cell.assert_refused(f"GITHUB_SERVER_URL must name a host (got: {server})")


def test_the_first_http_status_decides(cell):
    """Mutation: classify on the last `HTTP <status>` of the text -- red (transient, retried)."""
    cell.outcomes = [fail(b"HTTP 403: upstream returned HTTP 503\n")]
    assert cell.go() == 1
    assert len(cell.calls) == 1
    cell.assert_refused(kept(1, "HTTP 403: upstream returned HTTP 503"))


def test_a_primary_rate_limit_403_is_throttled(cell):
    """Mutation: match only `secondary rate limit` on a 403 -- red."""
    cell.outcomes = [fail(b"HTTP 403: API rate limit exceeded for installation ID 1.\n"), ok()]
    assert cell.go() == 0
    assert cell.slept == [66.0]


@pytest.mark.parametrize(
    "url",
    [
        "https://api.github.com/repos/acme/demo/actions/artifacts/1/zip",
        "https://API.github.com:443/repos/acme/demo/actions/artifacts/1/zip",
        "https://ghe.example.com/api/v3/repos/acme/demo/actions/artifacts/1/zip",
    ],
)
def test_an_artifact_archive_410_is_absent(cell, url):
    """`GITHUB_API_URL` is `https://ghe.example.com/api/v3`. Mutations: drop the 410 branch
    from `_classify_status`; drop api.github.com from the API hosts; drop the `GITHUB_API_URL`
    host; compare the URL's authority rather than its hostname; drop the `/api/v3` prefix -- each
    red (kept-plan form)."""
    cell.outcomes = [fail(f"error downloading x: HTTP 410: Gone ({url})\n".encode())]
    assert cell.go() == 1
    assert len(cell.calls) == 1
    cell.assert_refused(absent(f"error downloading x: HTTP 410: Gone ({url})"))


@pytest.mark.parametrize(
    ("message", "url"),
    [
        ("error downloading x: HTTP 410: Gone", "https://results.blob.core.windows.net/a?sig=S"),
        (
            (
                "error downloading x: HTTP 410: Gone, see "
                "https://api.github.com/repos/acme/demo/actions/artifacts/1/zip"
            ),
            "https://results.blob.core.windows.net/a?sig=S",
        ),
        (
            "error fetching artifacts: HTTP 410: Gone",
            "https://api.github.com/repos/acme/demo/actions/runs/123/artifacts?per_page=100",
        ),
    ],
)
def test_a_410_from_other_than_the_archive_endpoint_keeps_the_plan(cell, message, url):
    """Each URL carries a query, so the printed text loses it and gh's closing `)`. Mutations:
    read every 410 absent; take the first URL on the line rather than the one ending it; drop the
    archive path check -- each
    red."""
    cell.outcomes = [fail(f"{message} ({url})\n".encode())]
    assert cell.go() == 1
    assert len(cell.calls) == 1
    cell.assert_refused(kept(1, f"{message} ({url.partition('?')[0]}"))


def test_a_blob_404_keeps_the_plan(cell):
    """Mutation: classify every 4xx on the archive download absent (`400 <= code < 500 and
    "error downloading" in text`) -- red."""
    cell.outcomes = [fail(b"error downloading x: HTTP 404: Not Found\n")]
    assert cell.go() == 1
    assert len(cell.calls) == 1
    cell.assert_refused(kept(1, "error downloading x: HTTP 404: Not Found"))


def test_an_upper_case_scheme_loses_its_query(cell):
    """Mutation: drop `re.IGNORECASE` from `_QUERY` -- red."""
    cell.outcomes = [
        fail(b"error downloading x: HTTP 403: denied (HTTPS://blob.example/a?sig=S)\n")
    ]
    assert cell.go() == 1
    cell.assert_refused(kept(1, "error downloading x: HTTP 403: denied (HTTPS://blob.example/a"))


def test_remedy_by_path():
    """Mutation: swap the deploy and auto branches -- red."""
    assert pd.remedy(True, False) == "re-run the deploy"
    assert pd.remedy(False, True) == "comment `shipmate apply`"
    assert pd.remedy(False, False) == "comment the same `shipmate apply` command"
    assert pd.remedy(True, True) == "re-run the deploy"


def test_signed_url_queries_never_print(cell):
    """A 503 with a signed blob URL, Go's quoted `Get "<url>": EOF` (still retried), then a
    multi-line 403 whose query holds a literal `)`. Mutations: `strip_urls` returns its input;
    stop the query match at `)` -- each red."""
    cell.outcomes = [
        fail(E503.rstrip(b"\n") + b" (https://blob.example/results/a?sv=1&sig=SECRET)\n"),
        fail(b'Get "https://blob.example/results/a?sv=1&sig=SECRET": EOF\n'),
        fail(
            b"error downloading x: HTTP 403: denied\nsee (https://blob.example/a?sv=1&q=a)b&sig=SECRET)\n"
        ),
    ]
    assert cell.go() == 1
    assert len(cell.calls) == 3
    output = cell.output.read_text(encoding="utf-8")
    assert "SECRET" not in cell.out
    assert "SECRET" not in cell.err
    assert "SECRET" not in output
    cell.assert_refused(
        kept(3, "error downloading x: HTTP 403: denied; see (https://blob.example/a")
    )


def test_multi_line_gh_text_writes_one_refusal_line(cell):
    """Mutation: write gh's raw text into the refusal -- red."""
    cell.outcomes = [fail(b"error downloading x: HTTP 403: denied\nsecond line\n")]
    assert cell.go() == 1
    assert cell.output.read_text(encoding="utf-8").count("\n") == 1
    cell.assert_refused(kept(1, "error downloading x: HTTP 403: denied; second line"))


def test_gh_text_is_capped(cell):
    """Mutation: drop the `GH_TEXT_CAP` cut -- red."""
    cell.outcomes = [fail(b"HTTP 403: " + b"x" * 600 + b"\n")]
    assert cell.go() == 1
    cell.assert_refused(kept(1, ("HTTP 403: " + "x" * 600)[:500]))


def test_an_empty_run_id_refuses_with_todays_text(cell, monkeypatch):
    """Mutation: delete the empty check -- red."""
    monkeypatch.setenv("RUN_ID", "")
    assert cell.go() == 1
    assert cell.calls == []
    cell.assert_refused(EMPTY_RUN_ID)


@pytest.mark.parametrize("run_id", ["12a", "١٢"])
def test_a_non_numeric_run_id_refuses_with_todays_text(cell, monkeypatch, run_id):
    """The annotation carries the `apply aborted for` prefix as every other refusal does.
    Mutations: delete the numeric check; use `str.isdigit` (passes Arabic-Indic digits); drop the
    annotation's prefix -- each red."""
    monkeypatch.setenv("RUN_ID", run_id)
    assert cell.go() == 1
    assert cell.calls == []
    cell.assert_refused(f"plan-run-id must be numeric (got: {run_id})")


@bash_only
def test_the_entry_point_exits_1_and_writes_one_refusal(tmp_path):
    """The script run as `python3 scripts/plan-download` with a `gh` stub exiting 1 with an
    HTTP 403. Mutation: `return 1` from `main` instead of raising -- red."""
    runner = tmp_path / "runner"
    runner.mkdir()
    output = tmp_path / "github_output"
    env = {
        **os.environ,
        "RUN_ID": "123",
        "ART": ART,
        "ENV": "dev-eu",
        "STACK": STACK,
        "DEPLOY": "false",
        "AUTO": "true",
        "GITHUB_SERVER_URL": "https://github.com",
        "GITHUB_REPOSITORY": "acme/demo",
        "RUNNER_TEMP": str(runner),
        "GITHUB_OUTPUT": str(output),
    }
    script = (ENGINE / "scripts" / "plan-download").as_posix()
    proc, calls = run_with_gh_recorder(
        tmp_path,
        f'python3 "{script}"\n',
        env,
        write_rc=1,
        write_stderr="HTTP 403: Resource not accessible by integration",
    )
    assert proc.returncode == 1, proc.stderr
    assert [c[:8] for c in calls] == [
        ["run", "download", "123", "--repo", "github.com/acme/demo", "-n", ART, "-D"]
    ]
    assert output.read_text(encoding="utf-8") == (
        "refusal="
        + kept(1, "HTTP 403: Resource not accessible by integration", "comment `shipmate apply`")
        + "\n"
    )
