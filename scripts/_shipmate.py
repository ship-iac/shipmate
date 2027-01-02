"""Load extension-less sibling scripts as fresh modules.

``spec_from_file_location`` infers the loader from the suffix and returns None for a
suffix-less file, so the ``SourceFileLoader`` is passed explicitly. Nothing is cached in
``sys.modules``: every call returns a fresh module, so a test that monkeypatches one sibling's
``bm._run`` cannot leak the patch into every other holder of ``build-matrix``.
"""

import contextlib
import functools
import glob
import importlib.util
import io
import json
import math
import os
import pathlib
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
from importlib.machinery import SourceFileLoader

_D = pathlib.Path(__file__).resolve().parent

REDACTED = "***"
#: GitHub keeps at most 10 annotations per level per step.
ANNOTATION_CAP = 10
#: How many base commits `build-matrix` names per behind cell, its `more` counting the rest;
#: `gate-state` refuses a behind report listing more.
BEHIND_SHAS = 3

#: A repository slug is interpolated into API paths, URLs and `gh --repo` arguments. Both halves
#: start alphanumeric, as GitHub logins and repository names do: that forecloses '.' and '..',
#: and a value beginning with '-' reads to a CLI as a flag.
REPO_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9][A-Za-z0-9._-]*")
ENGINE_ENV = "shipmate-engine"
#: The commit-status context of the merge gate. `scripts/gate-status` is its one writer.
GATE_CONTEXT = "shipmate / gate"
#: The App check that shows an apply run is running. `scripts/apply-run-check` is its one writer.
RUN_CHECK = "shipmate / apply run"
#: The App check that shows a dispatched plan run is running; the same writer.
PLAN_RUN_CHECK = "shipmate / plan run"
#: Both run checks: display only, each stays in progress for a whole run.
RUN_CHECKS = (RUN_CHECK, PLAN_RUN_CHECK)
#: The same command, since a bare apply can select more environments than a targeted one did.
REAPPLY = (
    "comment the same apply command again (after an automatic apply, `shipmate apply`, which can "
    "also apply other environments' pending cells)"
)
# Named `APP_KEY_NAME`, not `..._SECRET`: ruff's S105 hardcoded-password rule fires on a
# "SECRET" token in the binding name, and this is a secret's *name*.
APP_KEY_NAME = "SHIPMATE_APP_PRIVATE_KEY"
#: The repository variable onboard and register-app write the App id to. Workflows hand it to
#: the run-time scripts under the same literal name (`test_detect_app_scoping.py`).
APP_ID_VAR = "SHIPMATE_APP_ID"
_PR_NUMBER = re.compile(r"[1-9][0-9]{0,9}")
_HEAD_SHA = re.compile(r"[0-9a-f]{40}")
_RUN_ID = re.compile(r"[0-9]{1,20}")


def _foreign_pin(check, app_id):
    return check.get("integration_id") not in (None, app_id)


def gate_check(rules, gate, app_id):
    """(the `gate` entry, its rule's parameters) from a `rules/branches` response, or
    (None, None) when no `required_status_checks` rule requires `gate`.

    GitHub aggregates every matching rule and applies the most restrictive version, so with
    several the parameters are a strict rule's where one exists, and the entry is one pinned to
    another App, whose requirement `app_id`'s status cannot meet, else one pinned to `app_id`.
    The two may come from two rules."""
    found = [
        (chk, params)
        for rule in rules
        if rule.get("type") == "required_status_checks"
        for params in [rule.get("parameters") or {}]
        for chk in params.get("required_status_checks") or []
        if chk.get("context") == gate
    ]
    if not found:
        return None, None
    checks, parameters = zip(*found, strict=True)
    return (
        max(checks, key=lambda c: (_foreign_pin(c, app_id), c.get("integration_id") == app_id)),
        max(parameters, key=lambda p: bool(p.get("strict_required_status_checks_policy"))),
    )


#: GitHub's error body for a rulesets or branch-protection call on a plan without rulesets
#: (a private repository on GitHub Free): its `message` and `status`, whole.
NO_RULESETS_MESSAGE = "Upgrade to GitHub Pro or make this repository public to enable this feature."
NO_RULESETS_STATUS = "403"


def no_rulesets_on_plan(exc):
    """True exactly when `exc` carries a `body` (`kept_error_body`) that is a JSON object whose
    `status` is `NO_RULESETS_STATUS` and whose `message` is `NO_RULESETS_MESSAGE`, each whole.

    The body is GitHub's own answer, read from gh's stdout, so it is authoritative where gh's
    stderr rendering is not. The values are a raw capture of gh 2.107.0. Any other body, none,
    or one the parser refuses answers False and never raises, so the caller keeps its original
    failure; a changed GitHub message falls back to the caller's default path."""
    body = json_or_none(getattr(exc, "body", ""))
    return (
        isinstance(body, dict)
        and body.get("status") == NO_RULESETS_STATUS
        and body.get("message") == NO_RULESETS_MESSAGE
    )


def review_count(rules):
    """The highest `required_approving_review_count` over the `pull_request` rules, 0 if none."""
    pull = [r.get("parameters") or {} for r in rules if r.get("type") == "pull_request"]
    return max((p.get("required_approving_review_count") or 0 for p in pull), default=0)


def code_owner_review(rules):
    """True when any `pull_request` rule in a `rules/branches` response requires code-owner
    review."""
    return any(
        (r.get("parameters") or {}).get("require_code_owner_review")
        for r in rules
        if r.get("type") == "pull_request"
    )


#: GitHub's own lookup order for the file: the first one present is the one it reads.
CODEOWNERS_PATHS = (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS")


#: Where a `CODEOWNERS` comment starts: a `#` not escaped by `\`.
_CODEOWNERS_COMMENT = re.compile(r"(?<!\\)#")


def codeowners_rules(text):
    """True when `CODEOWNERS` text holds a rule line: a pattern and at least one owner once
    any `#` comment is cut off. A pattern with no owner un-owns its paths (GitHub), so it owns
    nothing. Which paths a rule matches is GitHub's matching, not read here."""
    return any(len(_CODEOWNERS_COMMENT.split(ln, 1)[0].split()) > 1 for ln in text.splitlines())


def first_codeowners(read):
    """`(path, owns)` for the first of `CODEOWNERS_PATHS` that `read(path)` returns text for,
    `owns` being `codeowners_rules` of it; `(None, False)` when `read` returns None for all.
    `read` raises for a failure that is not absence."""
    for path in CODEOWNERS_PATHS:
        text = read(path)
        if text is not None:
            return path, codeowners_rules(text)
    return None, False


def approval_rules(env):
    """The sorted, distinct protection-rule types in an environment payload that stop a job
    from starting. GitHub synthesizes a `branch_policy` rule for any deployment branch policy;
    that is the policy itself, not a review, and it stalls nothing. A rule with no type is
    listed as `?`: it still stalls a job, but it confirms no reviewer or wait timer, so a
    caller asking whether an environment is reviewed must ignore it."""
    types = {r.get("type") or "?" for r in env.get("protection_rules") or []}
    return sorted(types - {"branch_policy"})


def scrub(text, secrets):
    for secret in secrets:
        if secret:
            text = text.replace(secret, REDACTED)
    return text


#: Seconds a `gh` call may take before `run` kills it.
GH_TIMEOUT = 120
#: Seconds a `--paginate` call adds per page, up to `PAGINATE_PAGES`.
PAGE_TIMEOUT = 10
#: Seconds an artifact download may take: covers the one observed blob-egress recovery, about
#: 310 s, with margin. `plan-download` spends it across its retries.
ARTIFACT_TIMEOUT = 480
#: Seconds an early `plan-download` attempt leaves unspent for a retry after it times out.
RETRY_RESERVE = 120
_clock = time.monotonic
#: The ambient deadline `gh_deadline` sets, a `clock` reading; None sets none.
_deadline = None


def clock():
    """`_clock()`, looked up at each call so a patched `_shipmate._clock` drives every deadline."""
    return _clock()


@contextlib.contextmanager
def gh_deadline(seconds):
    """While the block runs, no `gh` call or retry wait ends more than `seconds` from now, nor
    after an enclosing deadline. The outer deadline is restored on exit, an exception included.
    Ambient rather than a keyword, because `functools.cache`d reads key on their arguments."""
    global _deadline
    outer = _deadline
    end = clock() + seconds
    _deadline = end if outer is None else min(outer, end)
    try:
        yield
    finally:
        _deadline = outer


#: The most stdout bytes `kept_error_body` keeps on a failure.
ERROR_BODY_CAP = 4096
#: Whether a failed `run` keeps its stdout; `kept_error_body` sets it.
_keep_body = False


@contextlib.contextmanager
def kept_error_body():
    """While the block runs, a failed `run` sets the exception's `body` to the child's stdout
    (GitHub's error body for `gh api`) when it is at most `ERROR_BODY_CAP` bytes of valid UTF-8,
    decoded and scrubbed of `secrets` as stderr is; a larger or undecodable stdout sets no
    `body`. `run` never prints the body and its message is unchanged. The previous state is
    restored on exit, an exception included."""
    global _keep_body
    outer, _keep_body = _keep_body, True
    try:
        yield
    finally:
        _keep_body = outer


def _past_deadline(wait):
    """Whether a wait of `wait` seconds from now would end after the ambient deadline."""
    return _deadline is not None and clock() + wait > _deadline


#: The REST API version every `gh api` REST call pins; GraphQL ignores it.
API_VERSION = "2026-03-10"


def api_argv(args):
    """A new argv: `args` with `-H X-GitHub-Api-Version: API_VERSION` appended when it is a
    `gh api` REST call, else a copy unchanged. Refuses an argv that already sets the version,
    since `run` adds it."""
    if list(args[:2]) != ["gh", "api"]:
        return list(args)
    if any(a.lower().startswith("x-github-api-version") for a in args):
        raise SystemExit(
            f"gh api argv already sets X-GitHub-Api-Version, which run adds: {' '.join(args)}"
        )
    if list(args[2:3]) == ["graphql"]:
        return list(args)
    return [*args, "-H", f"X-GitHub-Api-Version: {API_VERSION}"]


def gh_timeout(args, timeout=None):
    """The seconds `run` gives `args`: None unless it is a `gh` call. Otherwise `timeout`
    when given, else `GH_TIMEOUT`, plus `PAGE_TIMEOUT` per page up to `PAGINATE_PAGES` for a
    `--paginate` call; cut to the time left before the ambient deadline, so at or below 0 when
    none is left."""
    if args[0] != "gh":
        return None
    if timeout is None:
        timeout = GH_TIMEOUT + (PAGE_TIMEOUT * PAGINATE_PAGES if "--paginate" in args else 0)
    if _deadline is not None:
        timeout = min(timeout, _deadline - clock())
    return timeout


class GhTimeout(SystemExit):
    """A `gh` call killed at its timeout, so whether it took effect is unknown. `is_transient`
    reads it as transient by type: a read can be asked again, a create cannot."""


def _unquoted_paths(env):
    """`env` with `core.quotePath=false` added for every git the child starts. Terramate reads
    git's changed paths as printed, so it finds no stack for a quoted one, and by default git
    quotes every path with a non-ASCII byte."""
    n = int(env.get("GIT_CONFIG_COUNT") or 0)
    return {
        **env,
        "GIT_CONFIG_COUNT": str(n + 1),
        f"GIT_CONFIG_KEY_{n}": "core.quotePath",
        f"GIT_CONFIG_VALUE_{n}": "false",
    }


#: Taken by the first `gh` call of the process and never released.
_gh_load = threading.Lock()


def _read_gh(path):
    """Read the `gh` program found on `path` from start to end and keep nothing. The `gh` process
    started beside it then finds the file in the page cache instead of reading it piece by piece
    from a cold disk. A missing or unreadable program is left for that process to report."""
    gh = shutil.which("gh", path=path)
    if gh:
        with contextlib.suppress(OSError), open(gh, "rb", buffering=0) as f:
            while f.read(1024 * 1024):
                pass


def run(args, secrets=(), stdin=None, *, env=None, timeout=None):
    r"""Run a `gh`, `git` or `terramate` invocation, returning decoded stdout; raise on a
    nonzero exit.

    A `gh api` REST call is sent with the `API_VERSION` header (`api_argv`); failures name
    `args` as given.

    A `gh` call is killed at `gh_timeout(args, timeout)` seconds and raises `GhTimeout`; with
    no time left before the ambient deadline it is not started and raises a plain `SystemExit`.
    git and terramate get no timeout. The first `gh` call of a process also starts a thread that
    reads the program from disk (`_read_gh`); neither the call nor the script's end waits for it.

    `stdin` is sent as UTF-8 bytes rather than through `text=True`, which wraps
    the child's stdin in a `TextIOWrapper` and rewrites every \n to
    `os.linesep`. The App private key goes through here on its way to
    `gh secret set`, and a CRLF-mangled PEM is not the key that was read.

    `secrets` are the live credential values this call carries, scrubbed from
    the argv and the child's stderr in the failure message: the private key
    fails exactly when it has been minted but not yet stored, and gh can quote
    what it was handed. The stderr goes in the message
    so that `onboard`'s `_gh_json_or_none` can swallow a 404 without printing it.
    Nothing else prints, so a caller that discards the exception discards the
    noise too.

    `env`, when given, is the child's whole environment; None inherits this process's. A
    `terramate` call adds `core.quotePath=false` to either (`_unquoted_paths`).
    """
    if args[0] == "terramate":
        env = _unquoted_paths(os.environ if env is None else env)
    limit = gh_timeout(args, timeout)
    command = scrub(" ".join(args), secrets)
    if limit is not None and limit <= 0:
        raise SystemExit(f"not sent: no time left before the deadline: {command}")
    if args[0] == "gh" and _gh_load.acquire(blocking=False):
        path = os.pathsep.join(os.get_exec_path(env))
        # A thread that cannot start leaves the call as it was.
        with contextlib.suppress(RuntimeError):
            threading.Thread(target=_read_gh, args=(path,), daemon=True).start()
    try:
        # args is a code-controlled gh/git/terramate argv run with shell=False, so no value in
        # it is shell-parsed. Values bound into a path are validated where they enter the script.
        p = subprocess.run(  # noqa: S603
            api_argv(args),
            capture_output=True,
            input=None if stdin is None else stdin.encode("utf-8"),
            env=env,
            timeout=limit,
        )
    except subprocess.TimeoutExpired:
        # subprocess.run has killed the child before raising.
        raise GhTimeout(f"gh did not answer within {math.ceil(limit)} s: {command}") from None
    if p.returncode != 0:
        # gh's stderr is the only diagnosis a hand-run script gets.
        stderr = p.stderr.decode("utf-8", "replace").strip()
        failure = SystemExit(
            f"command failed ({p.returncode}): {command}"
            + (f"\n{scrub(stderr, secrets)}" if stderr else "")
        )
        # `body` is an ad hoc attribute readers probe with getattr; SystemExit declares none.
        # Strict: a replaced byte could turn a body that differs from GitHub's into one that
        # `no_rulesets_on_plan` accepts.
        if _keep_body and len(p.stdout) <= ERROR_BODY_CAP:
            with contextlib.suppress(UnicodeDecodeError):
                failure.body = scrub(  # ty: ignore[missing-attribute]
                    p.stdout.decode("utf-8"), secrets
                )
        raise failure
    return p.stdout.decode("utf-8", "replace")


class Refused(SystemExit):
    """A refusal by rule (a behind cell, a missing review, a plan run still live after the wait or
    one that replanned during it, another holder's cell lock), told apart from a failed setup,
    tool or API call. Its code is the `::error::` string."""


def _run(args, stdin=None):
    """stdout of `args` through `run`, `stdin` passed on, its failure re-raised as an ::error::
    annotation of the same type for a `GhTimeout`, carrying the original's `body` when it has one.
    `run` stays unprefixed for the hand-run scripts that share it.

    Homed here because every CI script already imports this module, so reaching it takes no
    `_load` chain.
    """
    try:
        return run(args, stdin=stdin)
    except SystemExit as e:
        failure = (GhTimeout if isinstance(e, GhTimeout) else SystemExit)(f"::error::{e}")
        if hasattr(e, "body"):
            failure.body = e.body  # ty: ignore[missing-attribute]
        raise failure from None


def run_stdout(args):
    """`_run(args)`, looked up at each call so a patched `_shipmate._run` reaches a module that
    imported this name."""
    return _run(args)


#: gh's text for a failure a later attempt can outlast; never a 4xx, whose answer a retry keeps,
#: save one: GitHub can answer a commit on the tree it just created `Tree SHA does not exist`.
#: Captured raw from gh: that text and `connection refused`. Quoted by a consumer:
#: `Something went wrong`, `TLS handshake timeout`, `unexpected end of JSON input`. The rest: 5xx
#: and Go transport errors.
TRANSIENT = re.compile(
    r"HTTP 5\d\d\b|Something went wrong|connection refused|connection reset|i/o timeout"
    r"|TLS handshake timeout|unexpected EOF|unexpected end of JSON input"
    # Go's net/http transport errors as gh prints them: `Get "<url>": EOF` and the rest.
    r"|: EOF$|Client\.Timeout exceeded|context deadline exceeded|GOAWAY|Tree SHA does not exist",
    re.MULTILINE,
)
#: The sleeps before the second and third attempts.
RETRY_DELAYS = (2, 5)
#: Seconds a retry must have left before the ambient deadline: a call started with less fails
#: `not sent` or times out at once, and that text would hide the failure being retried.
MIN_RETRY_CALL = 5
_sleep = time.sleep
_wall_clock = time.time


def sleep(seconds):
    """`_sleep(seconds)`, looked up at each call so a patched `_shipmate._sleep` reaches a module
    that imported this name."""
    _sleep(seconds)


def is_transient(exc):
    """True when `exc`, a `SystemExit`, is a `GhTimeout` or carries a `TRANSIENT` failure under
    its first line: that line is the argv, which can carry a consumer's text."""
    if isinstance(exc, GhTimeout):
        return True
    if not isinstance(exc.code, str):
        return False
    return TRANSIENT.search("\n".join(exc.code.splitlines()[1:])) is not None


def note_retry(exc):
    """Print `exc`'s first two lines (the command and gh's first stderr line) as one `::notice::`
    on stderr, never stdout: `gate-status checks` writes data there."""
    head = "\n".join(str(exc.code).removeprefix("::error::").splitlines()[:2])
    sys.stderr.write(f"::notice::{command_data(head)}\n")
    sys.stderr.flush()


def retried(call, before_retry=None):
    """`call()`, called again after each `RETRY_DELAYS` sleep while it raises a transient
    `SystemExit` (`is_transient`), each retry noted (`note_retry`). `before_retry`, when given,
    runs after each sleep and may raise to stop. Any other `SystemExit` re-raises at once; the
    third transient one re-raises unchanged, as does one whose sleep would leave less than
    `MIN_RETRY_CALL` seconds before the ambient deadline (`gh_deadline`). A write can land and
    still fail, so a retried write can overwrite what another run wrote since; a caller that
    must not passes `before_retry`."""
    for delay in RETRY_DELAYS:
        try:
            return call()
        except SystemExit as e:
            if not is_transient(e) or _past_deadline(delay + MIN_RETRY_CALL):
                raise
            note_retry(e)
        _sleep(delay)
        if before_retry:
            before_retry()
    return call()


@contextlib.contextmanager
def no_retries():
    """While the block runs, `retried` calls once process-wide (it rebinds `RETRY_DELAYS`, so it
    is not thread-safe): a transient failure raises at once, with no sleep or notice. The
    rate-limit waits of `create_retried` are unchanged. The previous `RETRY_DELAYS` is restored
    on exit, an exception included."""
    global RETRY_DELAYS
    saved, RETRY_DELAYS = RETRY_DELAYS, ()
    try:
        yield
    finally:
        RETRY_DELAYS = saved


#: The wait before a rate-limited retry: gh's stderr carries no `Retry-After` header, and GitHub
#: sent `Retry-After: 60` on a probed secondary-limit 403.
RATE_LIMIT_WAIT = 60
#: The waits one process may spend across all its `rate_limit_wait` callers.
RATE_LIMIT_WAITS = 3
#: The waits `rate_limit_wait` spent from that budget in this process.
rate_limit_spent = {"waits": 0}
#: `apply-gate`'s settled jobs listing per `(repo, run id, run attempt)` of an ended autoplan run.
#: It lives here, the one module every loaded script shares, so each process reads once.
deferred_runs = {}


def is_rate_limited(exc):
    """True when `exc`, a `SystemExit`, carries `secondary rate limit` under its first line (that
    line is the argv, which can carry a consumer's text), whatever the status. A bare `HTTP 429`
    and a primary-limit `API rate limit exceeded` do not match."""
    if not isinstance(exc.code, str):
        return False
    return "secondary rate limit" in "\n".join(exc.code.splitlines()[1:])


def rate_limit_wait(exc, spare=None):
    """Whether `exc`, a failed write's `SystemExit`, was caused by GitHub's secondary rate limit
    (`is_rate_limited`) with a wait left in the process's budget of `RATE_LIMIT_WAITS`. When it
    was, one wait is spent: noted as one `::notice::` on stderr, then slept (`RATE_LIMIT_WAIT`).
    `spare`, a one-item list, counts the caller's own waits beside the budget, spent first. A wait
    that would end after the ambient deadline (`gh_deadline`) is not taken, and spends nothing."""
    if not is_rate_limited(exc) or _past_deadline(RATE_LIMIT_WAIT):
        return False
    if spare and spare[0] > 0:
        spare[0] -= 1
    elif rate_limit_spent["waits"] < RATE_LIMIT_WAITS:
        rate_limit_spent["waits"] += 1
    else:
        return False
    write = str(exc.code).removeprefix("::error::").splitlines()[0]
    note = f"waiting {RATE_LIMIT_WAIT} s for GitHub's secondary rate limit, then retrying: "
    sys.stderr.write(f"::notice::{command_data(note + write)}\n")
    sys.stderr.flush()
    _sleep(RATE_LIMIT_WAIT)
    return True


def create_retried(fn, *, before_retry=None):
    """`fn()`, a POST that creates, called again after each wait `rate_limit_wait` spends on its
    failure. A refused write created nothing, so the retry cannot duplicate; a transient
    failure is never retried, because that write may have landed. `before_retry`, when given,
    runs after each wait and may raise to stop. The waits draw on one budget of
    `RATE_LIMIT_WAITS` per process, not per write; a failure once it is spent, and any other
    `SystemExit`, re-raises unchanged."""
    while True:
        try:
            return fn()
        except SystemExit as e:
            if not rate_limit_wait(e):
                raise
        if before_retry:
            before_retry()


def write_retried(fn, *, before_retry=None):
    """`fn()`, a write that may be repeated, through `retried` for a transient failure, each
    attempt through `create_retried` for the secondary rate limit, `before_retry` with both. The
    rate-limit wait covers the write call only: a rate-limited read inside `before_retry` fails
    the write instead of being waited out as it."""
    return retried(lambda: create_retried(fn, before_retry=before_retry), before_retry)


def command_data(s):
    """`s` escaped as workflow-command data (`%`, CR, LF): a raw newline in an author-controlled
    name would start a second workflow command."""
    return s.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def command_property(s):
    """`s` escaped as a workflow-command property value, such as `file=`: properties escape `:`
    and `,` too, unlike data, because `,` separates properties and `::` ends them."""
    return command_data(s).replace(":", "%3A").replace(",", "%2C")


#: A refusal output and a fenced reason are cut here: a comment carrying one stays far under its
#: 65,536-character cap, and an env var holding one far under Linux's 128 KiB per-string limit.
REASON_CAP = 4000

# GitHub refuses a check output.summary over 65,535 characters and, separately, over 65,535 UTF-8
# bytes; bytes bind first for any non-ASCII text.
CHECK_OUTPUT_CAP = 65_535


def print_annotated(code):
    """Print `code`, a message starting `::error::`, to stderr as one escaped `::error::`
    workflow command per error; return the errors, each a list of its lines, prefix removed.

    The runner parses workflow commands per line, so a raw multi-line message annotates only its
    first line. The code splits into lines with `splitlines`, so CR, LF and CRLF each end a
    line. A new error starts at each line starting `::error::` (joined refusals keep one
    annotation each), every other line stays with the error above it, trailing empty lines are
    dropped, and each error prints through `command_data`, which also keeps a literal `%0A` or
    `%25` in a stack path verbatim. A caller printing one cause whose lines can start
    `::error::`, such as gh's stderr, passes it on one line (`one_line`).
    """
    errors = split_errors(code)
    for lines in errors:
        message = "\n".join(lines).rstrip("\n")
        sys.stderr.write(f"::error::{command_data(message)}\n")
    sys.stderr.flush()
    return errors


def split_errors(code):
    """`code`, a message starting `::error::`, as its errors, each a list of its lines, prefix
    removed: a new error starts at each line starting `::error::` (`splitlines`)."""
    errors = []
    for line in code.splitlines():
        if line.startswith("::error::"):
            errors.append([line.removeprefix("::error::")])
        else:
            errors[-1].append(line)
    return errors


def refusal_text(lines):
    """`lines` as the `refusal` output's one line: each stripped, the non-empty ones joined by a
    space."""
    return " ".join(filter(None, map(str.strip, lines)))


def _stop_token():
    """A fresh random token for `::stop-commands::`."""
    return secrets.token_hex(16)


def write_stopped(body):
    """Write `body`, which callers end with a newline, to stderr between `::stop-commands::<token>`
    and `::<token>::`, the token from `_stop_token`, so no workflow command in it runs.

    Probed on ubuntu-latest, 2026-12-18: inside the block neither `##[` nor `::` commands run on
    stdout or stderr, a registered secret holding `##[` prints as `***`, and commands resume
    after `::<token>::`. Both streams are flushed first, best effort, and the opener is flushed
    before the body. The resume marker is written even when a write raises, after a newline
    unless the body was written whole and ends with one, so it always starts a line."""
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(OSError, ValueError):
            stream.flush()
    token = _stop_token()
    ended = False
    try:
        sys.stderr.write(f"::stop-commands::{token}\n")
        sys.stderr.flush()
        sys.stderr.write(body)
        ended = not body or body.endswith("\n")
    finally:
        sys.stderr.write(("" if ended else "\n") + f"::{token}::\n")
        sys.stderr.flush()


def _log_whole(errors, reason, own):
    """`run_annotated`'s plain `whole refusal: ` lines for `errors` and the `refusal` text
    `reason`, `own` when it is the exit's `refusal` attribute."""
    cut = len(reason) > REASON_CAP
    # The runner cuts an annotation's decoded message at 4,096 UTF-16 units.
    # Measures the message as `print_annotated` joins it; keep the two joins byte-identical. A
    # lone surrogate counts one unit instead of raising before the annotations print.
    units = (
        len("\n".join(e).rstrip("\n").encode("utf-16-le", "surrogatepass")) // 2 for e in errors
    )
    if cut or max(units) > 4096:
        texts = ([reason] if own and cut else []) + list(map(refusal_text, errors))
        # The copy may degrade; the annotations after it, the refusal's diagnostics, must not.
        with contextlib.suppress(OSError, ValueError):
            write_stopped("".join(f"whole refusal: {text}\n" for text in texts))


def run_annotated(main, *args, refusal_output=False, usage=None):
    """Call `main(*args)`; print an `::error::` exit through `print_annotated`, then exit 1.

    With `usage`, any command-line argument refuses as `::error::usage: <usage>` before `main`.
    The annotation and the `refusal` output split lines with the same `splitlines`, so the two
    surfaces agree on where a line ends. Any other `SystemExit` passes through unchanged.

    With `refusal_output`, a refusal also writes the step output `refusal`: the first error on
    one line, each of its lines stripped and joined by a space, unescaped and cut at `REASON_CAP`
    characters, so a failed command keeps the stderr cause under its first line. An exit whose
    `refusal` attribute is a non-empty string writes that instead, joined the same way, so a CR
    or LF in it cannot split `GITHUB_OUTPUT`. A `Refused` also writes `refused_by_rule=true` in
    the same call, and a text longer than `REASON_CAP` writes `refusal_cut=true` there too. When
    that text passes `REASON_CAP`, or any annotation's message passes the runner's 4,096 UTF-16
    units, each annotation prints whole first as one plain `whole refusal: ` log line, joined as
    the `refusal` output joins, after a cut `refusal` attribute's own line, all through
    `write_stopped`, before the annotations; a failed copy is skipped. The `GITHUB_OUTPUT`
    writes come after the annotations, so a failing output write cannot cost them. This is the
    one writer of those outputs.
    """
    try:
        if usage is not None and sys.argv[1:]:
            raise SystemExit(f"::error::usage: {usage}")
        main(*args)
    except SystemExit as exc:
        code = exc.code
        if not (isinstance(code, str) and code.startswith("::error::")):
            raise
        if refusal_output:
            override = getattr(exc, "refusal", None)
            own = isinstance(override, str) and override
            errors = split_errors(code)
            reason = refusal_text(override.splitlines() if own else errors[0])
            _log_whole(errors, reason, own)
        print_annotated(code)
        if refusal_output:
            # A `GITHUB_OUTPUT` line written before the step fails still reaches the job outputs.
            marks = {"refused_by_rule": True} if isinstance(exc, Refused) else {}
            if len(reason) > REASON_CAP:
                marks["refusal_cut"] = True
            write_outputs(refusal=reason[:REASON_CAP], **marks)
        raise SystemExit(1) from None


def gh_json(path, run=None, *, retry=True):
    """`gh api <path>` -> parsed JSON, through `run` so a nonzero exit raises ::error::
    with the tool's stderr in the message, from a single definition, so no caller repeats the
    `json.loads(_run(...))` pair. A transient failure is retried (`retried`); `retry=False`
    reads once, for a read that degrades per item inside a loop, where retries would hold the
    caller, the plan summary among them, for their sleeps.

    Homed beside `_run` for the same reason.
    """

    def fetch():
        return (run or _run)(["gh", "api", path])

    return json.loads(retried(fetch) if retry else fetch())


#: The GraphQL fields of a pull request's merge state that `merge_of` reads.
MERGE_FIELDS = "number merged headRefOid mergeCommit { oid }"


def merge_of(node):
    """`(number, merged, head, merge)` from one GraphQL pull request node of `MERGE_FIELDS`;
    `merge` is `mergeCommit.oid`, None while the pull request has none. Raises ValueError unless
    `number` is an int, `merged` a bool, `headRefOid` a head SHA and `mergeCommit` null or
    exactly `{"oid": <head SHA>}`."""
    commit = node.get("mergeCommit") if isinstance(node, dict) else None
    if not (
        isinstance(node, dict)
        and node.keys() >= {"number", "merged", "headRefOid", "mergeCommit"}
        and type(node["number"]) is int
        and type(node["merged"]) is bool
        and is_head_sha(node["headRefOid"])
        and (
            commit is None
            or (
                isinstance(commit, dict) and commit.keys() == {"oid"} and is_head_sha(commit["oid"])
            )
        )
    ):
        raise ValueError(f"unreadable merge state: {json.dumps(node)}")
    merge = None if commit is None else commit["oid"]
    return node["number"], node["merged"], node["headRefOid"], merge


def graphql_repository(out):
    """`data.repository` of the GraphQL answer `out`, a dict; ValueError naming why it is
    unreadable: `not JSON`, `errors: <first message>` (an `errors` key, also beside data),
    or `no repository in the answer`."""
    try:
        answer = json.loads(out)
    except ValueError:
        raise ValueError("not JSON") from None
    if isinstance(answer, dict) and "errors" in answer:
        errors = answer["errors"]
        try:
            first = errors[0]["message"]
        except (LookupError, TypeError):
            first = json.dumps(errors)
        raise ValueError(f"errors: {first}")
    try:
        repository = answer["data"]["repository"]
    except (LookupError, TypeError):
        repository = None
    if not isinstance(repository, dict):
        raise ValueError("no repository in the answer")
    return repository


def graphql_read(argv, refusal, parse, run=None):
    """`parse(graphql_repository(<stdout of argv>))`, the call `retried` through `(run or _run)`
    so `is_transient` reads gh's own stderr. A failed call, or a ValueError from the parse,
    refuses as `::error::<refusal> (<cause>)`, the cause on one line (`one_line`): a failed
    call's text (`exit_text`), else the ValueError's."""
    try:
        out = retried(lambda: (run or _run)(argv))
    except SystemExit as e:
        raise SystemExit(f"::error::{refusal} ({one_line(exit_text(e))})") from None
    try:
        return parse(graphql_repository(out))
    except ValueError as e:
        raise SystemExit(f"::error::{refusal} ({one_line(e)})") from None


def pull_merges(repo, numbers, run=None):
    """`{number: merge_of(node)}` for each distinct one of `numbers` in `repo`, from one GraphQL
    read aliasing each `p<n>`, ascending, on one line (`is_transient` scans the lines under the
    argv). No `--jq`, so the parse sees `errors`. Refuses `could not read the merge state of
    pull request(s) #<a>, #<b> (<cause>)` (`graphql_read`) on a number that is not a positive
    int, a failed call, an answer `graphql_repository` refuses, a missing or null alias, a node
    `merge_of` rejects or one whose `number` is not its alias's. The text names the cause only;
    each caller adds its remedy."""
    if not numbers:
        return {}
    bad = [n for n in numbers if not (type(n) is int and n > 0)]
    if bad:
        # Distinct by repr, as an answer's number may be unhashable or a bool beside its int.
        distinct = {repr(n): n for n in numbers}.values()
        order = sorted(distinct, key=lambda n: (type(n) is not int, n if type(n) is int else 0))
        listed = ", ".join(f"#{n}" for n in order)
        raise SystemExit(
            f"::error::could not read the merge state of pull request(s) {listed} (not a pull "
            f"request number: {bad[0]!r})"
        )
    wanted = sorted(set(numbers))
    owner, name = repo.split("/", 1)
    aliases = " ".join(f"p{n}: pullRequest(number: {n}) {{ {MERGE_FIELDS} }}" for n in wanted)
    query = (
        "query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) { "
        f"{aliases} }} }}"
    )
    argv = [
        "gh",
        "api",
        "graphql",
        "-f",
        f"query={query}",
        "-f",
        f"owner={owner}",
        "-f",
        f"name={name}",
    ]

    def parse(repository):
        merges = {}
        for n in wanted:
            node = repository.get(f"p{n}")
            if node is None:
                raise ValueError(f"no answer for #{n}")
            merges[n] = merge_of(node)
            if merges[n][0] != n:
                raise ValueError(f"#{n} answered as #{merges[n][0]}")
        return merges

    listed = ", ".join(f"#{n}" for n in wanted)
    return graphql_read(
        argv, f"could not read the merge state of pull request(s) {listed}", parse, run
    )


def stack_slug(stack):
    """The stack path with `/` as `-`, unique per environment (`build-matrix`'s
    `guard_slug_collisions`). It names a cell's artifacts, `plan.<env>.<slug>` and
    `cell-summary.<env>.<slug>` among them. Every matrix row carries it as `slug`."""
    return stack.replace("/", "-")


#: Half of GitHub's 1 MB cap on a job's outputs (workflow-syntax docs, `jobs.<job_id>.outputs`;
#: not probed). It counts Python characters; GitHub counts UTF-16, where an astral character
#: counts twice, and the half-size margin covers that.
OUTPUT_CAP = 500_000


def selected_stage(raw, key, stage, *, subject="cell"):
    """The stage map `raw` parses to when `key` is empty, else `{key: map[key]}`. The one parse
    and narrowing for a stage's pre-flight and snapshot.

    Refuses, first failure first: `raw` that does not parse; anything but a non-empty JSON object;
    a non-empty `stage`, the calling stage, that the map lacks or whose list is empty; a `key` the
    map lacks. Stages other than `stage` may be empty. `subject` names what the parse and empty-map
    refusals say could not be checked."""
    try:
        waves = json.loads(raw)
    except ValueError as exc:
        raise SystemExit(
            f"::error::the wave matrices did not parse as JSON ({exc}), so no {subject} could be "
            "checked; refusing to continue."
        ) from exc
    if not (isinstance(waves, dict) and waves):
        raise SystemExit(
            f"::error::the wave matrices hold no stage, so no {subject} could be checked; this is "
            "a malformed hand-off rather than an empty run; refusing to continue."
        )
    if stage and not waves.get(stage):
        raise SystemExit(
            f"::error::stage `{stage}` holds no cell in the wave matrices, so it cannot be "
            "checked; this is a malformed hand-off rather than an empty run; refusing to continue."
        )
    if not key:
        return waves
    if key not in waves:
        raise SystemExit(
            f"::error::stage `{key}` is none of the {len(waves)} stages in the wave matrices, "
            "so it cannot be checked alone; refusing to continue."
        )
    return {key: waves[key]}


def write_outputs(*, cap_cells=None, reserve=0, **pairs):
    """Append each `name=value` pair to the calling step's `GITHUB_OUTPUT`, a bool as
    `true`/`false`. A value holding CR or LF would end its line early. Lines end in LF on every
    platform.

    With `cap_cells`, the run's cell count, refuses before writing when the step's outputs, those
    it wrote earlier and `reserve` characters it writes later included, would total more than
    `OUTPUT_CAP` characters."""
    text = "".join(
        f"{name}={('true' if value else 'false') if isinstance(value, bool) else value}\n"
        for name, value in pairs.items()
    )
    path = os.environ["GITHUB_OUTPUT"]
    if cap_cells is not None:
        total = (
            len(text)
            + reserve
            + (len(pathlib.Path(path).read_text(encoding="utf-8")) if os.path.exists(path) else 0)
        )
        if total > OUTPUT_CAP:
            raise SystemExit(
                f"::error::the outputs for {cap_cells} cells total {total} characters "
                f"(> {OUTPUT_CAP}), past what a job's outputs carry; split the change."
            )
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def decoded(run):
    """The object check run `run`'s `external_id` decodes to, or None when it is empty, not
    JSON, or not an object. No parse error escapes."""
    record = json_or_none(run.get("external_id") or "")
    return record if isinstance(record, dict) else None


def env_flag(name):
    """Whether the environment variable `name` is `true`; unset reads as `false`, and any other
    value, empty included, refuses."""
    value = os.environ.get(name, "false")
    if value not in ("true", "false"):
        raise SystemExit(f"::error::{name} must be true or false (got: {value!r})")
    return value == "true"


def lock_who(holder: int | None) -> str:
    """Who holds a cell lock: `#<holder>`, or `an unknown holder` for None."""
    return f"#{holder}" if holder is not None else "an unknown holder"


def stacked_through(chain) -> str:
    """` through #B, #C` naming `chain`, the pull requests between a stacked holder and this
    pull request from this one outward; empty for a holder based on this one's head."""
    return f" through {', '.join(f'#{n}' for n in chain)}" if chain else ""


def lock_wait_remedy(who: str, env: str) -> str:
    """What frees a cell lock `who` (`lock_who`'s text for a known holder) holds in `env`, with no
    final period: a holder that merged or closed and kept its lock is evicted once its apply
    and auto runs have ended (the eviction refuses while one is live)."""
    return (
        f"wait for {who} to merge or close, then re-plan. If {who} has already merged or closed, "
        f"comment `shipmate unlock {env} --evict` once {who}'s apply and auto runs have ended"
    )


def joined_names(names):
    """`names` as `<a>`, `<a> and <b>` or `<a>, <b> and <c>`."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def known_holders(holders):
    """The known pull requests of `holders` as `#<n>`, ascending, without an unknown one (None):
    only a known holder's runs are checked before an eviction."""
    return [lock_who(h) for h in sorted(h for h in set(holders) if h is not None)]


# Eviction is never offered without its consequence: it is environment-wide and the holder's
# state is unread.
def evict_release(holders, env_name: str, subject: str) -> str:
    """`release the locks <who> hold(s); applying <subject> after that may overwrite what <who>
    applied to <env_name>`, naming `holders` known ascending, then an unknown one (None)."""
    names = known_holders(holders)
    if None in holders:
        names.append(lock_who(None))
    who = joined_names(names)
    hold, applied = ("holds", who) if len(names) == 1 else ("hold", "they")
    return (
        f"release the locks {who} {hold}; applying {subject} after that may overwrite what "
        f"{applied} applied to {env_name}"
    )


def event_payload(path):
    """The event payload at `path`, or {} when `path` is empty or the file cannot be read as a
    JSON object."""
    if not path:
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            payload = json.load(fh)
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def event_action():
    """The `action` of the event payload at `GITHUB_EVENT_PATH`, or "" when it cannot be read
    or names none, as a `workflow_dispatch` payload does."""
    action = event_payload(os.environ.get("GITHUB_EVENT_PATH", "")).get("action")
    return action if isinstance(action, str) else ""


def event_draft():
    """Whether the event payload at `GITHUB_EVENT_PATH` holds `pull_request.draft` exactly
    `True`; an unreadable payload or any other value is not a draft."""
    pull = event_payload(os.environ.get("GITHUB_EVENT_PATH", "")).get("pull_request")
    return isinstance(pull, dict) and pull.get("draft") is True


def utf8_output():
    """Write stdout and stderr as UTF-8: a cp1252 Windows console prints `—` and `§` as `?`.

    A stream that is not a `TextIOWrapper` is left alone, including `None` under `pythonw`.
    """
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")


#: A plan cell summary's keys and types, which plan-cell writes and the plan's publishing jobs read.
PLAN_CELL_KEYS = {"stack": str, "environment": str, "changed": bool}
#: Only a fresh plan rewrites a skewed plan cell summary, so the remedy ends in a re-plan.
PLAN_CELL_SKEW = (
    "-- plan-cell and the summary job must run the same engine revision; re-pin every engine "
    "reference to one commit, then re-plan (comment shipmate plan or push)"
)


def cell_summaries(cells_dir, keys, skew):
    """Yield ``(path, cell)`` for every ``cell.json`` under ``cells_dir``, sorted by path.

    ``keys`` maps each required key to its exact type (``type(v) is t``, so ``True`` is no
    ``int``). A cell missing a key, or holding one of another type, raises ``SystemExit`` naming
    it; ``skew`` ends that message with the producer and reader that must share one engine SHA.
    Recursive because ``actions/download-artifact`` drops the per-artifact subdirectory when one
    artifact matches.
    """
    for p in sorted(glob.glob(os.path.join(cells_dir, "**", "cell.json"), recursive=True)):
        with open(p, encoding="utf-8") as fh:
            cell = json.load(fh)
        missing = [k for k in keys if k not in cell]
        if missing:
            raise SystemExit(f"::error::cell summary {p} missing keys {missing} {skew}")
        for k, t in keys.items():
            if type(cell[k]) is not t:
                got = type(cell[k]).__name__
                raise SystemExit(
                    f"::error::cell summary {p} key {k!r} must be {t.__name__}, got {got} {skew}"
                )
        yield p, cell


def custom_branch_policy(policy):
    """Whether `policy`, an environment's `deployment_branch_policy`, is a custom policy: a
    mapping whose `custom_branch_policies` is `True`. A string, a missing key or a non-mapping
    is not, so a malformed policy reads as a protected-branches one, never as custom."""
    return isinstance(policy, dict) and policy.get("custom_branch_policies") is True


def policy_names(policies):
    """`(branches, tags)`: the entry names of a `deployment-branch-policies` answer, as sets. A
    `tag` entry admits that tag alone, never the branch of the same name. An entry with no
    `type` counts as a branch; None, the answer for no such environment, holds no entry."""
    entries = (policies or {}).get("branch_policies", [])
    tags = {p.get("name") for p in entries if p.get("type") == "tag"}
    return {p.get("name") for p in entries if p.get("type") != "tag"}, tags


def is_pr_number(value):
    """Whether `value` is a pull-request number as GitHub numbers them.

    Bounded and anchored, with no leading zero, because callers bind it into an API path.
    """
    return _PR_NUMBER.fullmatch(value) is not None


def env_pr_number(name="SHIPMATE_PR_NUMBER"):
    """The environment variable `name` once `is_pr_number` accepts it (decimal, no leading
    zero); otherwise exit with an `::error::` refusal naming `name` and the value."""
    value = os.environ.get(name, "")
    if not is_pr_number(value):
        raise SystemExit(f"::error::{name} must be a pull request number (got: {value!r})")
    return value


def is_run_id(value):
    """Whether `value` is a workflow run id: 1 to 20 digits, bounded because it is bound into a
    link."""
    return _RUN_ID.fullmatch(value) is not None


def is_head_sha(value):
    """Whether `value` is a str of exactly 40 lowercase hex characters."""
    return isinstance(value, str) and _HEAD_SHA.fullmatch(value) is not None


#: Env names come from Terramate `env/<name>` tags; comment-parse builds its env grammar
#: from this pattern. Lowercase because Terramate refuses an uppercase letter in a tag: an
#: entry carrying an uppercase letter can never name an environment, so its flags and its
#: `needs` would apply to nothing while reading as though they held.
_ENV_ENTRY = re.compile(r"[a-z0-9][a-z0-9_-]*")
#: `_ENV_ENTRY` in words, for a message that names the rule.
ENV_NAME_RULE = "lowercase letters, digits, `-` and `_`, starting with a letter or digit"


def is_env_name(name):
    """Whether `name` is in the environment-name charset, `ENV_NAME_RULE`. It holds no space,
    so no ` / `."""
    return bool(_ENV_ENTRY.fullmatch(name))


# The middle dot as an escape: a shipped string carries none literally (test_no_em_dash_emitted).
_RUN_TITLE = re.compile(
    r"shipmate \u00b7 (apply|auto|plan|unlock) pr=([^ ]*) ref=([^ ]*) comment=([^ ]*)"
)
_COMMENT_ID = re.compile(r"[1-9][0-9]{0,19}")


def parse_run_title(title):
    """`{verb, pr, ref, comment}` of a dispatched run's title, `shipmate · <verb> pr=<pr>
    ref=<ref> comment=<comment>` (CONTRACT.md §Check names), or None when it is not one.

    `apply` and `auto` need a pull request number and a head SHA, `plan` a number and no ref,
    `unlock` a head SHA and no number. `comment` is empty or a comment id, and always empty for
    `auto`. The title is unauthenticated: trust it only for a run the App dispatched."""
    m = _RUN_TITLE.fullmatch(title) if isinstance(title, str) else None
    if m is None:
        return None
    verb, pr, ref, comment = m.groups()
    if verb in ("apply", "auto", "plan") and not is_pr_number(pr):
        return None
    if verb == "unlock" and pr:
        return None
    if verb == "plan" and ref:
        return None
    if verb != "plan" and not is_head_sha(ref):
        return None
    if comment and (verb == "auto" or _COMMENT_ID.fullmatch(comment) is None):
        return None
    return {"verb": verb, "pr": pr, "ref": ref, "comment": comment}


#: The consumer's workflow every comment dispatch targets and every post-merge run runs in.
SHIPMATE_WORKFLOW = "shipmate.yml"
#: What a failed or malformed API read raises: `gh_json`'s refusal, then a missing or mistyped
#: field of its answer.
READ_ERRORS = (SystemExit, LookupError, TypeError, ValueError, AttributeError)


#: The run statuses of a run that has not ended, in the order a new run first moves through them,
#: so a run moving forward between two per-status listings is in the later one.
LIVE_RUN_STATUSES = ("requested", "pending", "queued", "waiting", "in_progress")
#: Seconds a dispatched run is listed by its creation, in any status. It covers a run's status
#: changes while jobs start; a longer window lists more ended runs, towards the page cap.
RECENT_RUNS = 15 * 60
#: GitHub's page size cap; a listing longer than `_MAX_PAGES` pages counts as incomplete.
_PAGE = 100
_MAX_PAGES = 10
#: Pages of a jobs listing: 7 worst-case apply-run attempts (arithmetic in `test_apply_runs.py`);
#: more reads as unreadable. It also bounds the all-attempt holder and `state-confirm` reads.
JOB_PAGES = 91
#: Pages a `--paginate` call's timeout covers: that of the longest listing, the jobs listing.
PAGINATE_PAGES = JOB_PAGES


def _pages(path, field, run, *, counted=False, max_pages=_MAX_PAGES, rereads=0, seen=None):
    """Every item of `field` across the pages of listing `path`, or None when a page fails, is
    malformed, or the listing runs past `max_pages` pages; the cause prints as one warning.
    With `counted`, also None unless every page advertises an int `total_count` equal to the
    items returned, and every item carries a distinct int `id`: a listing that hides an item it
    counts, or repeats one in its place, is incomplete. Such a listing is read again from page 1,
    up to `rereads` more times, each noted on stderr, before it reads None: a run may be writing
    checks while it is read. A list `seen` gets every item of each well-formed page read, also
    when the answer is None; an item read twice is in it twice."""
    seen = [] if seen is None else seen
    for left in range(rereads, -1, -1):
        items, cause, moved = _read_pages(path, field, run, counted, max_pages, seen)
        if items is not None:
            return items
        if not (moved and left):
            sys.stderr.write(f"::warning::{cause}\n")
            return None
        sys.stderr.write(f"::notice::{cause}; reading it again\n")
    return None


def _read_pages(path, field, run, counted, max_pages, seen):
    """One read of `_pages`: `(items, None, False)`, or `(None, cause, moved)` with the
    warning text and whether another read can be complete: the rows and their count disagree, or
    a row repeats. `seen` gets the rows of each well-formed page."""
    items, totals = [], []
    for page in range(1, max_pages + 1):
        sep = "&" if "?" in path else "?"
        try:
            body = gh_json(f"{path}{sep}per_page={_PAGE}&page={page}", run)
        except (SystemExit, ValueError) as exc:
            cause = exc.code if isinstance(exc, SystemExit) else repr(exc)
            return None, command_data(one_line(cause)), False
        got = body.get(field) if isinstance(body, dict) else None
        if not isinstance(got, list) or not all(isinstance(i, dict) for i in got):
            return None, f"page {page} of {command_data(path)} is malformed", False
        items += got
        seen += got
        totals.append(body.get("total_count"))
        if len(got) < _PAGE:
            if counted and not all(type(t) is int and t == len(items) for t in totals):
                cause = (
                    f"{command_data(path)} advertised {command_data(repr(totals))} entries and "
                    f"returned {len(items)}"
                )
                return None, cause, True
            ids = [i.get("id") for i in items]
            if counted and not all(type(i) is int for i in ids):
                return None, f"{command_data(path)} lists a row with no id", False
            if counted and len(set(ids)) != len(ids):
                # A row repeated across pages is the listing shifting under a write: read again.
                return None, f"{command_data(path)} lists a row twice", True
            return items, None, False
    return None, f"{command_data(path)} runs past {max_pages} pages", False


def _listed_run(r, *text_fields):
    """Whether listed run `r` has an id fit for a link (an int, not a bool, that `is_run_id`
    accepts) and a string in each of `text_fields`."""
    rid = r.get("id")
    return (
        type(rid) is int
        and is_run_id(str(rid))
        and all(isinstance(r.get(f), str) for f in text_fields)
    )


def _login(user):
    return user.get("login") if isinstance(user, dict) else None


def _live_dispatch_runs(repo, workflow_file, run=None, *, counted=False):
    """`(runs, complete)`: every live `workflow_dispatch` run of workflow `workflow_file`, each as
    listed, once per id, ascending. Read one after another, every page: the runs created in the
    last `RECENT_RUNS` seconds, whatever their status, then the older ones per
    `LIVE_RUN_STATUSES` value. A run listed `completed` has ended and is dropped here; any other
    status, a non-string one included, is live. A recent run that ends during the later reads
    still counts as live. `complete` is false when a page fails or is malformed, a listing is short
    of its `total_count` with `counted`, or a live run fails `_listed_run` with `display_title` and
    `event` (that run is left out). The live runs an incomplete listing did return are kept: a
    caller that waits for a run must not lose one it was shown.

    Can be missed: a run older than `RECENT_RUNS` whose status changes between listings other
    than forward along that order (back to `queued` between two jobs, or into or out of `waiting`
    at an environment rule), or that a page shift skips (another run leaving the listed status
    between two page reads moves it to an earlier page); and a run created, or started again,
    during the reads or seconds before them."""
    cut = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(_wall_clock() - RECENT_RUNS))
    recent, older = urllib.parse.quote(f">={cut}"), urllib.parse.quote(f"<={cut}")
    # In this order and never at once: a run that ends or moves forward meanwhile is still found.
    filters = [f"created={recent}"]
    filters += [f"status={status}&created={older}" for status in LIVE_RUN_STATUSES]
    runs, complete = {}, True
    for query in filters:
        rows = []
        page = _pages(
            f"repos/{repo}/actions/workflows/{workflow_file}/runs?event=workflow_dispatch&{query}",
            "workflow_runs",
            run,
            counted=counted,
            seen=rows,
        )
        if page is None:
            complete = False
        for r in rows:
            if r.get("status") == "completed":
                continue
            if not _listed_run(r, "display_title", "event"):
                complete = False
                continue
            runs[r["id"]] = r
    return [runs[k] for k in sorted(runs)], complete


def dispatched_by_app(r, app_slug):
    """Whether listed run `r` is a `workflow_dispatch` whose `actor` is `<app_slug>[bot]` (a
    re-run changes only `triggering_actor`); an empty slug trusts nothing."""
    return (
        bool(app_slug)
        and r["event"] == "workflow_dispatch"
        and _login(r.get("actor")) == f"{app_slug}[bot]"
    )


def apply_runs(repo, pr_number, app_slug, run=None, *, counted=False):
    """`(runs, complete)`: the live runs of `SHIPMATE_WORKFLOW` whose title parses as an
    `apply` or `auto` of pull request `pr_number`, each `{id, ref, verb, status, by_app, comment}`,
    `comment` the title's (`parse_run_title`): empty or a comment id, always empty for `auto`.

    Listed by `_live_dispatch_runs`: no other event can be trusted. `by_app` is
    `dispatched_by_app`. `complete` is also false when a trusted-shaped run's title does not
    parse: such a run is unknown, never absent. `counted` is `_live_dispatch_runs`'. Raises as
    `_pr_number_str` does, before any read."""
    _pr_number_str(pr_number)

    def by_app(r):
        return dispatched_by_app(r, app_slug)

    listed, complete = _live_dispatch_runs(repo, SHIPMATE_WORKFLOW, run, counted=counted)
    matched, unparsed = titled_runs(listed, ("apply", "auto"), pr_number)
    runs = [
        {
            "id": r["id"],
            "ref": parsed["ref"],
            "verb": parsed["verb"],
            "status": r.get("status"),
            "by_app": by_app(r),
            "comment": parsed["comment"],
        }
        for r, parsed in matched
    ]
    return runs, complete and not any(map(by_app, unparsed))


def titled_runs(listed, verbs, pr_number):
    """`(matched, unparsed)` over listed dispatch runs `listed`, in their order: each run whose
    title parses (`parse_run_title`) as a verb in `verbs` for pull request `pr_number`, a str,
    as `(run, parse)`; and each run whose title does not parse."""
    matched, unparsed = [], []
    for r in listed:
        parsed = parse_run_title(r["display_title"])
        if parsed is None:
            unparsed.append(r)
        elif parsed["verb"] in verbs and parsed["pr"] == pr_number:
            matched.append((r, parsed))
    return matched, unparsed


def live_plan_runs(repo, pr_number, run=None, *, counted=False):
    """`(runs, complete)`: each live run of `SHIPMATE_WORKFLOW` that plans pull request
    `pr_number`, a str, any actor, as listed, ascending by id: titled `plan pr=<pr_number>`, or
    titled `shipmate · plan pr=<pr_number> ` and more that does not parse (a hand dispatch that
    names a `ref`, say). Any other unparsed title is ignored: with every actor counted, it says
    nothing about this pull request. `complete` and `counted` are `_live_dispatch_runs`'."""
    listed, complete = _live_dispatch_runs(repo, SHIPMATE_WORKFLOW, run, counted=counted)
    return _plans_of(listed, pr_number), complete


def _pr_number_str(pr_number):
    """Raise `ValueError` unless `pr_number` is a str `is_pr_number` accepts: a parsed title's
    number is a str, so an int would match no run."""
    if not isinstance(pr_number, str) or not is_pr_number(pr_number):
        raise ValueError(f"pull request number {pr_number!r} is not a decimal str")


def _plans_of(listed, pr_number):
    """The runs of `listed` that plan pull request `pr_number`, ascending by id: titled
    `plan pr=<pr_number>`, or titled `shipmate \u00b7 plan pr=<pr_number> ` and more that does not
    parse. Raises as `_pr_number_str` does."""
    _pr_number_str(pr_number)
    matched, unparsed = titled_runs(listed, ("plan",), pr_number)
    prefix = re.compile(rf"shipmate \u00b7 plan pr={re.escape(pr_number)} ")
    runs = [r for r, _ in matched] + [r for r in unparsed if prefix.match(r["display_title"])]
    return sorted(runs, key=lambda r: r["id"])


_CREATED_AT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


def plan_runs_since(repo, pr_number, since, run=None):
    """`(runs, complete)`: each `workflow_dispatch` run of `SHIPMATE_WORKFLOW` created at or after
    `since`, a `created_at` timestamp, that plans pull request `pr_number` (`_plans_of`), any
    status, any actor, as listed, ascending by id. The listing's `created` filter includes the
    same second. `complete` is false, and nothing is read, when `since` is not a whole-second
    UTC timestamp: GitHub answers a malformed filter with an empty listing, not an error. It is
    also false when a page fails or is malformed, its advertised `total_count` differs from the
    runs returned (`_pages`), or a run fails `_listed_run` with
    `display_title` (that run is left out). A run dispatched seconds before the read can be
    missing from the listing. Raises as `_pr_number_str` does, before any read."""
    _pr_number_str(pr_number)
    if not isinstance(since, str) or _CREATED_AT.fullmatch(since) is None:
        return [], False
    created = urllib.parse.quote(">=" + since)
    listed = _pages(
        f"repos/{repo}/actions/workflows/{SHIPMATE_WORKFLOW}/runs"
        f"?event=workflow_dispatch&created={created}",
        "workflow_runs",
        run,
        counted=True,
    )
    if listed is None:
        return [], False
    shaped = [r for r in listed if _listed_run(r, "display_title")]
    return _plans_of(shaped, pr_number), len(shaped) == len(listed)


def holder_dispatch_runs(repo, holders, run=None):
    """`(runs, complete)`: each live `workflow_dispatch` run of `SHIPMATE_WORKFLOW` that
    may apply a cell of one of `holders` (pull request numbers), any actor: an `apply` or `auto`
    run titled for one, as `{id, verb, holder}`, and a run whose title does not parse, as
    `{id, verb: None, holder: None}`, since it may be one. `complete` is
    `_live_dispatch_runs`'."""
    listed, complete = _live_dispatch_runs(repo, SHIPMATE_WORKFLOW, run, counted=True)
    runs = []
    for r in listed:
        parsed = parse_run_title(r["display_title"])
        if parsed is None:
            runs.append({"id": r["id"], "verb": None, "holder": None})
        elif parsed["verb"] in ("apply", "auto") and int(parsed["pr"]) in holders:
            runs.append({"id": r["id"], "verb": parsed["verb"], "holder": int(parsed["pr"])})
    return runs, complete


def listed_jobs(repo, run_id, run=None, *, counted=False, job_filter="latest", attempt=None):
    """Every job of run `run_id`'s latest attempt, of every attempt with `job_filter="all"`, or of
    run attempt `attempt` when given (that attempt's endpoint, which also lists the jobs a re-run
    carried from earlier attempts), each as the API returns it, possibly none; or None when a page
    fails or is malformed or a job has no string `status` or `name`, so no caller sees a partial
    listing, or, with `counted`, when `_pages` finds the count short. Each None prints its cause
    as one warning."""
    path = f"repos/{repo}/actions/runs/{run_id}"
    jobs = _pages(
        f"{path}/attempts/{attempt}/jobs" if attempt else f"{path}/jobs?filter={job_filter}",
        "jobs",
        run,
        counted=counted,
        max_pages=JOB_PAGES,
    )
    if jobs is None:
        return None
    if not all(isinstance(j.get("status"), str) and isinstance(j.get("name"), str) for j in jobs):
        sys.stderr.write(
            f"::warning::run {command_data(str(run_id))} lists a job with no string status "
            "or name\n"
        )
        return None
    return jobs


def run_jobs(repo, run_id, run=None):
    """`(jobs, complete)`: `listed_jobs` counted, or `([], False)` when it is None or empty: a
    live run that lists no job is not read as idle, and a listing short of its `total_count` is
    not read as every job."""
    jobs = listed_jobs(repo, run_id, run, counted=True)
    return (jobs, True) if jobs else ([], False)


def attempt_jobs(repo, run_id, what, run=None):
    """`(jobs, attempts)`: run `run_id`'s latest attempt's jobs (`run_jobs`) and the sorted run
    attempts they carry, each an int. Raises `ValueError` naming `what` when the listing is
    incomplete or a job's `run_attempt` is not an int."""
    jobs, complete = run_jobs(repo, run_id, run)
    if not complete:
        raise ValueError(f"the jobs of {what} could not be listed")
    attempts = sorted(
        {j.get("run_attempt") for j in jobs}, key=lambda a: (type(a) is not int, repr(a))
    )
    if not all(type(a) is int for a in attempts):
        raise ValueError(one_line(f"the jobs of {what} carry run attempts {attempts}"))
    return jobs, attempts


def other_live_plan_run(repo, pr_number, own, run=None, *, counted=False):
    """The lowest-id live plan run of pull request `pr_number` (`live_plan_runs`) whose id is not
    `own`, a str, or None. Raises `ValueError` when the listing is incomplete: a run it missed
    may be one."""
    runs, complete = live_plan_runs(repo, pr_number, run, counted=counted)
    if not complete:
        raise ValueError(
            f"the live shipmate plan runs of pull request #{pr_number} could not be listed"
        )
    return next((r for r in runs if str(r["id"]) != own), None)


def validate_head_sha(value, source="SHIPMATE_HEAD_SHA", *, annotate=True):
    """Refuse a head SHA that is not 40 lowercase hex characters, so a malformed value
    cannot retarget the gh api URLs built from it (e.g. `/`, `?`, `..`). `source` names
    where the value came from in the refusal, prefixed `::error::` unless `annotate` is
    false. Safe to echo — not a secret."""
    if not is_head_sha(value):
        message = f"{source} must be a 40-char lowercase hex SHA (got: {value!r})"
        raise SystemExit(f"::error::{message}" if annotate else message)


def exit_text(exc):
    """The text a failed call's `SystemExit` `exc` carries, `::error::` stripped, or `gh failed`
    when its code is not text (None or an exit status); the `repr` of any other exception."""
    if not isinstance(exc, SystemExit):
        return repr(exc)
    return exc.code.removeprefix("::error::") if isinstance(exc.code, str) else "gh failed"


def one_line(text):
    """`text` with every run of line breaks `str.splitlines` ends a line at as ` | `, so no line
    of gh's output can start a workflow command in the log, and `print_annotated` reads it as one
    line."""
    return " | ".join(part for part in str(text).splitlines() if part)


def warn(cause):
    """Print `cause`, gh's stderr possibly among it, as one escaped `::warning::` line on
    stderr."""
    sys.stderr.write(f"::warning::{command_data(one_line(cause))}\n")


def status_text(status):
    """A listed run's `status` as log or refusal words: one line, `_` read as a space."""
    return one_line(status).replace("_", " ")


def pr_head(repo, pr, run=run):
    """`(head SHA, draft, state, base)` of pull request `pr` from one
    `gh api repos/{repo}/pulls/{pr}` read; `state` is GitHub's `open` or `closed`, `base` the
    base branch name. A transient failure is retried (`retried`).

    Raises `SystemExit` with one unannotated line when the read fails, its body is not a pull
    request, the SHA is not 40 lowercase hex characters, `draft` is not a bool, `state` is not
    a string, or `base` is not a non-empty string; each caller decides how to report it. `pr` is
    bound into the path: validate it first."""
    try:
        pull = gh_json(f"repos/{repo}/pulls/{pr}", run)
        sha, draft, state = pull["head"]["sha"], pull["draft"], pull["state"]
        base = pull["base"]["ref"]
    except SystemExit as exc:
        raise SystemExit(one_line(exc.code)) from None
    except (ValueError, LookupError, TypeError) as exc:
        raise SystemExit(one_line(f"unreadable pull request #{pr}: {exc!r}")) from None
    if not is_head_sha(sha) or not isinstance(draft, bool):
        raise SystemExit(one_line(f"pull request #{pr} has head SHA {sha!r} and draft {draft!r}"))
    if not isinstance(state, str):
        raise SystemExit(one_line(f"pull request #{pr} has state {state!r}"))
    if not isinstance(base, str) or not base:
        raise SystemExit(one_line(f"pull request #{pr} has base ref {base!r}"))
    return sha, draft, state, base


def check_runs(
    repo,
    sha,
    jq=".check_runs[]",
    run=None,
    name=None,
    *,
    counted=False,
    app_id=None,
    max_pages=_MAX_PAGES,
    rereads=0,
):
    """Every check-run on `sha`, or only those named `name`, as `gh api --jq` output: one `jq`
    projection per line.

    `sha` is refused before any call unless it is a head SHA. `filter=all`, because a
    re-created check name keeps its older runs and `apply-gate` judges the newest per name, so
    every reader must see the same set. `--paginate --jq` prints one JSON object per line
    across every page, so a head with more than 100 checks drops none. `run` defaults to
    `_run`. A transient failure is retried (`retried`).

    `app_id`, a decimal App id, lists only the check runs that App created (the endpoint's
    `app_id` parameter).

    `counted` lists through `_pages` instead, one JSON object per check run, and raises an
    `::error::` when the listing fails or holds fewer rows than its `total_count`, or runs
    past `max_pages` pages (100 checks each), after up to `rereads` more reads of a listing
    short of its count or repeating a row; `_pages`' warning above it names the cause. It
    serves only the `.check_runs[]` projection and refuses any other `jq` before a call."""
    validate_head_sha(sha, "head SHA")
    path = f"repos/{repo}/commits/{sha}/check-runs?filter=all"
    query = "" if app_id is None else f"&app_id={app_id}"
    if name is not None:
        query += f"&check_name={urllib.parse.quote(name, safe='')}"
    if counted:
        if jq != ".check_runs[]":
            raise SystemExit(
                f"::error::a counted check-run listing serves only .check_runs[] (got {jq!r})"
            )
        rows = _pages(
            path + query, "check_runs", run, counted=True, max_pages=max_pages, rereads=rereads
        )
        if rows is None:
            raise SystemExit(f"::error::the check-run listing on {sha} is incomplete")
        return "".join(json.dumps(r) + "\n" for r in rows)
    args = ["gh", "api", "--paginate", f"{path}&per_page=100{query}", "--jq", jq]
    return retried(lambda: (run or _run)(args))


#: `app_check_runs`' page bound. With `filter=all` every plan run of a head re-creates its apply
#: checks, up to 256 cells each, so 50 pages (4,999 App check runs: a listing that fills the 50th
#: page runs past it) cover 19 plans of a 256-cell head, where the default 10 pages cover three.
APP_CHECK_PAGES = 50
#: How many more times `app_check_runs` reads a listing short of its count or repeating a row.
APP_CHECK_REREADS = 2


def require_app_id():
    """`SHIPMATE_APP_ID`, or an `::error::` exit when it is not a decimal id."""
    app_id = os.environ.get(APP_ID_VAR, "")
    if not re.fullmatch(r"[1-9][0-9]*", app_id):
        raise SystemExit(
            f"::error::SHIPMATE_APP_ID must be the shipmate App's decimal id (got: {app_id!r}); "
            "see docs/github-app.md"
        )
    return app_id


def app_check_runs(repo, sha, run=None, name=None):
    """`(lines, app_id)`: the shipmate App's check runs on `sha`, or only those named `name`,
    as JSONL lines, and the App id `SHIPMATE_APP_ID` holds.

    A `SHIPMATE_APP_ID` that is not a decimal id refuses before any call: an empty `app_id`
    query lists every App's check runs. The listing is `check_runs` counted and scoped to the
    App, up to `APP_CHECK_PAGES` pages and `APP_CHECK_REREADS` more reads, and refuses when it
    is incomplete. It then refuses when any row's `app.id` is not the App's int id, its `id`
    is not a positive int, its `name` is not a str holding a non-whitespace character or, with
    `name` given, is not `name`, its `status` is not a str, or it has no `conclusion` key
    holding a str or null: `apply-gate.from_app` would drop the first, `latest_by_name` read
    an id of 0 as missing and skip a blank name, and any dropped row can be the newest of its
    name."""
    app_id = require_app_id()
    lines = check_runs(
        repo,
        sha,
        run=run,
        name=name,
        counted=True,
        app_id=app_id,
        max_pages=APP_CHECK_PAGES,
        rereads=APP_CHECK_REREADS,
    ).splitlines()
    for row in map(json.loads, lines):
        app, row_name = row.get("app"), row.get("name")
        if not (
            isinstance(app, dict)
            and type(app.get("id")) is int
            and app["id"] == int(app_id)
            and type(row.get("id")) is int
            and row["id"] > 0
            and isinstance(row_name, str)
            and row_name.strip()
            and (name is None or row_name == name)
            and isinstance(row.get("status"), str)
            and "conclusion" in row
            and isinstance(row["conclusion"], (str, type(None)))
        ):
            raise SystemExit(
                f"::error::the check-run listing on {sha} holds a row that is not the shipmate "
                "App's or has no valid id, name, status or conclusion"
            )
    return lines, app_id


def named(items, cap):
    """`items` joined with `, `: the first `cap`, the rest as `, and N more`."""
    listed = ", ".join(items[:cap])
    if len(items) > cap:
        listed += f", and {len(items) - cap} more"
    return listed


def json_or_none(raw):
    """`raw` parsed as JSON, or None when it is not JSON or Python refuses to parse it: an integer
    past its digit limit (a bare `ValueError`) or nesting past the recursion limit."""
    try:
        return json.loads(raw)
    except (ValueError, RecursionError):
        return None


def cred_cloud(cred):
    """The cloud a matrix row's `cred` authenticates to: `"aws"` for a dict of exactly a `role` and
    a `region`, `"gcp"` for one of exactly a `provider` and a `service_account`, `"azure"` for
    one of exactly a `client_id`, a `subscription_id` and a `tenant_id`, all non-empty strings,
    `"none"` for `{}`, else None, which every caller refuses."""
    if not isinstance(cred, dict):
        return None
    if not cred:
        return "none"
    filled = all(isinstance(value, str) and value for value in cred.values())
    shapes = {
        ("region", "role"): "aws",
        ("provider", "service_account"): "gcp",
        ("client_id", "subscription_id", "tenant_id"): "azure",
    }
    return shapes.get(tuple(sorted(cred))) if filled else None


def cell_names(raw):
    """`raw` as a JSON list of `{stack, environment}` objects with string values, each reduced to
    those two keys, or None when it is anything else (empty included)."""
    value = json_or_none(raw)
    if not isinstance(value, list) or not all(
        isinstance(c, dict)
        and isinstance(c.get("stack"), str)
        and isinstance(c.get("environment"), str)
        for c in value
    ):
        return None
    return [{"stack": c["stack"], "environment": c["environment"]} for c in value]


def current_run_url(run_id=None):
    """The page of run `run_id` of this repository, or of this workflow run when it is None, from
    the runner's default environment variables. `run_id` must already be checked (`is_run_id`)."""
    run_id = os.environ["GITHUB_RUN_ID"] if run_id is None else run_id
    return (
        f"{os.environ['GITHUB_SERVER_URL']}/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{run_id}"
    )


_CORE_RESOLVERS = (
    ("tag:yaml.org,2002:bool", r"^(?:true|True|TRUE|false|False|FALSE)$", "tTfF"),
    ("tag:yaml.org,2002:int", r"^(?:[-+]?[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+)$", "-+0123456789"),
    (
        "tag:yaml.org,2002:float",
        (
            r"^(?:[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?"
            r"|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN))$"
        ),
        "-+0123456789.",
    ),
    ("tag:yaml.org,2002:null", r"^(?:~|null|Null|NULL|)$", ("~", "n", "N", "")),
)


def _core_int(loader, node):
    # SafeLoader's own int constructor reads `08` as YAML 1.1 octal and raises.
    value = loader.construct_scalar(node)
    if value.startswith(("0o", "0x")):
        return int(value[2:], 8 if value[1] == "o" else 16)
    return int(value, 10)


def _untagged(loader, _suffix, node):
    if node.id == "mapping":
        return loader.construct_mapping(node, deep=True)
    if node.id == "sequence":
        return loader.construct_sequence(node, deep=True)
    return loader.construct_scalar(node)


def _refuse(cls, message, mark):
    raise cls(None, None, message, mark)


def _check_keys(node, key_of):
    """Refuse a non-scalar key before `key_of` constructs it, then a duplicate of `key_of`.
    A node that is no mapping (`!!map [1]`) is left to the constructor's own refusal."""
    from yaml.constructor import ConstructorError

    if node.id != "mapping":
        return
    seen = set()
    for key, _ in node.value:
        if key.id != "scalar":
            _refuse(ConstructorError, "a key must be a plain value", key.start_mark)
        value = key_of(key)
        if value in seen:
            _refuse(ConstructorError, f"duplicate key {value!r}", key.start_mark)
        seen.add(value)


def _construct_object(self, node, deep=False):
    """`WorkflowLoader.construct_object`: SafeLoader's, refusing as a `ConstructorError` at
    `node` the plain exceptions its scalar constructors raise on an explicit tag with a bad
    value (`!!int abc`), which a caller catching `YAMLError` would miss. The value is cut to
    80 characters, because the refusal reaches a pull request comment whole."""
    from yaml import SafeLoader
    from yaml.constructor import ConstructorError

    try:
        return SafeLoader.construct_object(self, node, deep)
    except (ValueError, LookupError, AttributeError, TypeError) as exc:
        if node.id != "scalar":
            raise
        tag = node.tag.replace("tag:yaml.org,2002:", "!!")
        value = node.value if len(node.value) <= 80 else node.value[:80] + "..."
        raise ConstructorError(
            None, None, f"{value!r} is not a valid {tag}", node.start_mark
        ) from exc


@functools.cache
def _loaders():
    import yaml
    from yaml.composer import ComposerError

    class ConfigLoader(yaml.BaseLoader):
        # An AliasEvent carries an `anchor` too, so the alias check comes first or every
        # alias is reported as an anchor.
        def compose_node(self, parent, index):
            event = self.peek_event()
            if isinstance(event, yaml.AliasEvent):
                _refuse(ComposerError, "an alias is not allowed", event.start_mark)
            if getattr(event, "anchor", None) is not None:
                _refuse(ComposerError, "an anchor is not allowed", event.start_mark)
            if getattr(event, "tag", None) is not None:
                _refuse(
                    ComposerError,
                    f"a tag ({event.tag}) is not allowed",
                    event.start_mark,
                )
            return super().compose_node(parent, index)

        def construct_mapping(self, node, deep=False):
            _check_keys(node, lambda key: key.value)
            return super().construct_mapping(node, deep)

    class WorkflowLoader(yaml.SafeLoader):
        def construct_mapping(self, node, deep=False):
            _check_keys(node, lambda key: self.construct_object(key, deep=True))
            return super().construct_mapping(node, deep)

    WorkflowLoader.yaml_implicit_resolvers = {}
    for tag, pattern, first in _CORE_RESOLVERS:
        WorkflowLoader.add_implicit_resolver(tag, re.compile(pattern), list(first))
    WorkflowLoader.add_constructor("tag:yaml.org,2002:int", _core_int)
    WorkflowLoader.add_multi_constructor("!", _untagged)
    WorkflowLoader.construct_object = _construct_object
    return ConfigLoader, WorkflowLoader


def _parse(loader_class, text):
    """The single document in `text`. Composing and constructing recurse once per nesting
    level, so a document nested past Python's recursion limit is refused as a `YAMLError`
    at the point the reader reached, like any other document that does not parse."""
    from yaml.composer import ComposerError

    loader = loader_class(text)
    try:
        return loader.get_single_data()
    except RecursionError:
        _refuse(ComposerError, "the document nests too deeply", loader.get_mark())
    finally:
        loader.dispose()


def load_config_text(text):
    """Parse the shipmate config: every scalar is a string, an empty document is `{}`.

    Built on `yaml.BaseLoader`, which has no implicit types and no merge keys, so `<<` is an
    ordinary key and the duplicate-key check sees every key a mapping holds. Aliases, anchors
    and explicit tags are refused while composing; a duplicate or non-scalar key while
    constructing. A leading U+FEFF and CRLF line ends are accepted. Raises `yaml.YAMLError`,
    and `ModuleNotFoundError` when PyYAML is absent.
    """
    doc = _parse(_loaders()[0], text)
    return {} if doc is None else doc


def load_workflow_text(text):
    """Parse a GitHub workflow or action file by the YAML 1.2 core schema, as GitHub does.

    `true`/`false` in three casings are booleans; decimal, `0o` and `0x` integers, floats and
    `null`/`~`/empty are typed, and `08` is the integer 8; every other scalar, `on`, `yes`,
    `no` and `1_000` included, is a string. Aliases resolve, an unknown local tag (`!foo`) reads
    as untagged, `<<` is an ordinary key, and a duplicate or non-scalar key is refused. Raises
    `yaml.YAMLError`, and `ModuleNotFoundError` when PyYAML is absent.
    """
    return _parse(_loaders()[1], text)


def yaml_error_text(exc):
    """`exc` on one line: `{problem} (line {L}, column {C})`, 1-based, from a marked error;
    otherwise `str(exc)` with its newlines replaced by spaces."""
    mark = getattr(exc, "problem_mark", None)
    if mark is None:
        return str(exc).replace("\n", " ")
    return f"{exc.problem} (line {mark.line + 1}, column {mark.column + 1})"


def _load(fname):
    loader = SourceFileLoader(fname.replace("-", "_"), str(_D / fname))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    # spec_from_loader is typed Optional; with a real loader it never returns None.
    mod = importlib.util.module_from_spec(spec)  # ty: ignore[invalid-argument-type]
    loader.exec_module(mod)
    return mod
