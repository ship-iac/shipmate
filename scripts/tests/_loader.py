"""Shared test-side helpers: load a ``scripts/`` helper, read an engine YAML file or a docs code
fence, or run a shipped shell body.

The YAML parser behind ``action_yaml`` and ``workflow_yaml`` is load-bearing, because a guard
that silently parses to ``[]`` asserts nothing, so it has one definition.

Loading a helper script
-----------------------

``load_script`` is the production loader ``scripts/_shipmate.py`` under the name the test
modules use; its docstring states why the loader is shaped as it is. The helpers carry no
``.py`` suffix and cannot be imported by name.

Importable from every test module because pytest's default ``prepend`` import mode puts
``scripts/tests`` on ``sys.path``, the directory having no ``__init__.py``.
"""

import ast
import copy
import functools
import json
import math
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys
import textwrap

import pytest
from _shipmate import _load, load_workflow_text

load_script = _load
SCRIPTS = pathlib.Path(__file__).resolve().parents[1]

#: The engine repo root, and the trees the source-derived guards read.
ENGINE = SCRIPTS.parent
ACTIONS = ENGINE / "actions"
WORKFLOWS = ENGINE / ".github" / "workflows"
FIXTURES = SCRIPTS / "tests" / "fixtures"


def jobs_text(name):
    """The text of `fixtures/jobs-<name>.json`, a jobs listing; its caller states provenance."""
    return (FIXTURES / f"jobs-{name}.json").read_text(encoding="utf-8")


def setup_cancelled_job():
    """The `apply` job of the cell `bench/l0` in `dev`, cancelled in the runner's `Set up job`,
    as `fixtures/job-cancel-setup-52114460279.txt` captured it, its `#` header lines dropped."""
    text = (FIXTURES / "job-cancel-setup-52114460279.txt").read_text(encoding="utf-8")
    return json.loads("".join(x for x in text.splitlines(True) if not x.startswith("#")))


def local_action(name):
    """The `uses:` an engine workflow or composite action writes for engine action `name`."""
    return f"$/actions/{name}"


_APP_KEY = {"SHIPMATE_APP_PRIVATE_KEY": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}"}
_CONSUMER_SECRETS = {"SHIPMATE_SECRETS": "${{ secrets.SHIPMATE_SECRETS }}"}
_APP_KEY_ENCRYPTION_KEY_AND_SECRETS = {
    **_APP_KEY,
    "SHIPMATE_ENCRYPTION_KEY": "${{ secrets.SHIPMATE_ENCRYPTION_KEY }}",
    **_CONSUMER_SECRETS,
}

#: The whole `secrets:` block every caller of an engine reusable workflow must write, keyed by
#: callee file name. Hand-written, never derived from the callee's own declarations: a guard that
#: reads them back passes whatever the file says --
#: `test_docs_yaml_parses.py` compares this hand-written registry *against* each callee, which
#: is the opposite direction. Two rules meet here. `secrets: inherit`
#: delivers nothing across an organization boundary and suppresses what the callee's
#: `environment:` would otherwise supply. Mapping a secret the callee does not declare is a
#: load-time failure, which is why each entry is the callee's exact declaration set: `plan.yml`
#: encrypts plan artifacts and mints the gate, so it takes both engine secrets; `drift.yml` mints
#: for the drift pull requests and encrypts nothing, so it takes no encryption key;
#: `comment-ops.yml` and `release.yml` run no cell and take the App key alone; a callee that runs a
#: cell takes `SHIPMATE_SECRETS`, which is how a consumer's own secrets reach it.
ENGINE_CALL_SECRETS = {
    "entry.yml": _APP_KEY_ENCRYPTION_KEY_AND_SECRETS,
    "plan.yml": _APP_KEY_ENCRYPTION_KEY_AND_SECRETS,
    "drift.yml": {**_APP_KEY, **_CONSUMER_SECRETS},
    "comment-ops.yml": _APP_KEY,
    "apply.yml": _APP_KEY_ENCRYPTION_KEY_AND_SECRETS,
    "apply-run.yml": _APP_KEY_ENCRYPTION_KEY_AND_SECRETS,
    # Runs no cell: `warm` takes the consumer envelope and initializes no backend, so no
    # encryption key.
    "post-merge.yml": {**_APP_KEY, **_CONSUMER_SECRETS},
    "waves.yml": _APP_KEY_ENCRYPTION_KEY_AND_SECRETS,
    "lane.yml": _APP_KEY_ENCRYPTION_KEY_AND_SECRETS,
    "stage.yml": _APP_KEY_ENCRYPTION_KEY_AND_SECRETS,
    # `save` completes the cell's check with the App key; `apply` refuses when it arrives there.
    "cell.yml": _APP_KEY_ENCRYPTION_KEY_AND_SECRETS,
    # Unlock reads no plan artifact and mints no App token, so the consumer envelope is the
    # whole block: `unlock-cell` runs `tofu init`, which a consumer's backend may configure
    # from a plain TF_VAR_*.
    "unlock.yml": _CONSUMER_SECRETS,
    # Release deletes lock refs and runs no tofu: the App key alone.
    "release.yml": _APP_KEY,
}

#: The whole `environment:` value of every engine job that holds the App key. `deployment: false`
#: keeps the environment's secrets, branch policy, reviewers and wait timer but creates no
#: deployment object.
ENGINE_ENVIRONMENT = {"name": "shipmate-engine", "deployment": False}


@functools.cache
def _parse_yaml(path):
    """Parsed engine YAML file, cached: nothing in the suite rewrites these files."""
    spec = load_workflow_text(path.read_text(encoding="utf-8"))
    # Never fall back to ``{}``: a file that parses to None, emptied by a bad merge or fully
    # commented out, would hand every guard zero steps, and a guard over zero steps passes while
    # asserting nothing.
    assert isinstance(spec, dict), (
        f"{path} did not parse to a mapping ({spec!r}) -- guards derived from it "
        "would assert nothing"
    )
    return spec


def action_yaml(action):
    """Parsed ``action.yml`` for ``action``: a composite action's name under ``actions/``, or a
    path to the file itself, which is what a parametrized guard iterating
    ``ACTIONS.glob("*/action.yml")`` already holds.

    A deep copy per call. The parse is cached, so handing out the cached object would let the
    first guard that normalizes what it was given -- dedenting a `run:`, sorting steps --
    silently rewrite what every later module asserts against, a false green that only reproduces
    in a full-suite run.
    """
    path = action if isinstance(action, pathlib.Path) else ACTIONS / action / "action.yml"
    return copy.deepcopy(_parse_yaml(path))


def workflow_yaml(workflow):
    """Parsed engine workflow: a file name under ``.github/workflows/``, or a path to it. A deep
    copy per call, for the reason ``action_yaml`` gives."""
    path = workflow if isinstance(workflow, pathlib.Path) else WORKFLOWS / workflow
    return copy.deepcopy(_parse_yaml(path))


def action_steps(action):
    """``runs.steps`` for ``action``, or ``[]`` for one that declares none. A non-composite
    action is legal, and has no bash for a guard to read."""
    return (action_yaml(action).get("runs") or {}).get("steps") or []


def engine_steps():
    """(label, step) for every step in the composite actions and engine workflows. The label is
    the action's directory name or the workflow's file name."""
    for path in sorted(ACTIONS.glob("*/action.yml")):
        for step in action_yaml(path)["runs"].get("steps") or []:
            yield path.parent.name, step
    for path in sorted(WORKFLOWS.glob("*.yml")):
        for job in (workflow_yaml(path).get("jobs") or {}).values():
            for step in job.get("steps") or []:
                yield path.name, step


def step_by(action, *, name=None, id=None):
    """The one step of ``action`` whose ``name``, or ``id``, equals the value given.

    Exactly one, asserted: a guard that takes the first of two same-named steps pins one and
    leaves the other free, and one that finds none must fail rather than check nothing.
    """
    assert (name is None) != (id is None), "pass exactly one of name= and id="
    key, value = ("name", name) if id is None else ("id", id)
    matches = [s for s in action_steps(action) if s.get(key) == value]
    assert len(matches) == 1, (
        f"{action}: expected exactly one step with {key} {value!r}, got {len(matches)}"
    )
    return matches[0]


def workflow_jobs(workflow):
    """The ``jobs`` mapping of engine workflow ``workflow``, as ``workflow_yaml`` accepts it."""
    return workflow_yaml(workflow)["jobs"]


#: GitHub's permission levels for one scope, ranked: a caller's grant covers a callee job's
#: request when it ranks at least as high. Indexed strictly, so a misspelled level raises.
PERMISSION_RANK = {"none": 0, "read": 1, "write": 2}


def permission_union(workflow):
    """{scope: strongest level} over every job's ``permissions`` in engine workflow
    ``workflow``: the ceiling a caller must grant for every job of it to run. A job whose
    ``permissions`` is not a mapping fails the assert, because it would add no scope and leave a
    comparison against the union vacuous."""
    union = {}
    for job_id, job in workflow_jobs(workflow).items():
        perms = job.get("permissions")
        assert isinstance(perms, dict), f"{workflow} job `{job_id}`: `permissions: {perms!r}`"
        for scope, level in perms.items():
            if PERMISSION_RANK[level] > PERMISSION_RANK[union.get(scope, "none")]:
                union[scope] = level
    return union


def step_using(workflow, job_id, needle):
    """The one step of job ``job_id`` in ``workflow`` whose ``uses`` contains ``needle``.

    Exactly one, asserted, for the reason ``step_by`` gives.
    """
    hits = [s for s in workflow_jobs(workflow)[job_id]["steps"] if needle in str(s.get("uses", ""))]
    assert len(hits) == 1, f"{pathlib.Path(workflow).name} {job_id}: {len(hits)} steps use {needle}"
    return hits[0]


def strings(node):
    """Every scalar string reachable in a parsed subtree, mapping keys included.

    Walk the parsed tree, not the file text: the parser discards comments, so a comment naming
    the value a guard looks for cannot satisfy it.
    """
    if isinstance(node, dict):
        for key, value in node.items():
            yield from strings(key)
            yield from strings(value)
    elif isinstance(node, list):
        for item in node:
            yield from strings(item)
    elif isinstance(node, str):
        yield node


def checkouts(steps):
    """The ``actions/checkout`` steps of ``steps``, matched on the action name before ``@``."""
    return [s for s in steps if str(s.get("uses", "")).split("@")[0] == "actions/checkout"]


#: A `secrets` context reference inside an expression: a property, an index, or the whole
#: context, but not a longer identifier such as `consumer-secrets` or `inputs.secrets`.
_SECRETS_REF = re.compile(r"(?<![\w.-])secrets(?:\.[\w-]+|\[[^\]]*\]|(?![\w-]))", re.IGNORECASE)


def secrets_refs(node):
    """Every `secrets` context reference in the ``${{ }}`` expressions of a parsed subtree's
    strings, sorted. Text outside an expression is not read, so a mapping key such as
    ``consumer-secrets`` adds nothing."""
    return sorted(
        ref
        for s in strings(node)
        for expr in re.findall(r"\$\{\{(.*?)\}\}", s, re.S)
        for ref in _SECRETS_REF.findall(expr)
    )


def run_lines(step):
    """Stripped, non-empty, non-comment lines of ``step``'s ``run:``.

    Match a whole line against this rather than a substring of the raw block: a substring is
    satisfied by a commented-out invocation, which is the accidental regression a
    "the step still calls the script" guard exists to catch.
    """
    return [
        ln.strip()
        for ln in (step.get("run") or "").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]


def doc_fences(pages, fence):
    """Every code fence ``fence`` pairs in ``pages``, as (page, 1-based line of its opener,
    dedented body).

    ``fence`` is the caller's compiled pattern with a ``body`` group, because what counts as a
    fence differs per language and, for ```yaml, is owned by ``scripts/onboard``. Indented
    fences, those inside a list item, are dedented rather than skipped: a fence this misses is a
    fence nothing checks.
    """
    for page in pages:
        text = page.read_text(encoding="utf-8")
        for m in fence.finditer(text):
            yield page, text[: m.start()].count("\n") + 1, textwrap.dedent(m.group("body"))


#: The first line of a ```yaml fence that holds a `.github/shipmate-config.yml` example.
CONFIG_FENCE_MARKER = "# .github/shipmate-config.yml"


def is_config_fence(body):
    """Whether a dedented ```yaml fence body is a config example rather than a workflow."""
    return body.partition("\n")[0] == CONFIG_FENCE_MARKER


def assert_every_fence_discovered(pages, fences, opener, lang):
    """Fail unless ``fences`` holds one entry per ``opener`` match in ``pages``.

    A fence pattern skips whatever it cannot pair, so a relabelled opener, an info string or a
    mangled closing delimiter would drop a fence out of a parametrization and leave the suite
    green over an unchecked example. ``opener`` counts openers as a reader sees them, not as the
    fence pattern pairs them.
    """
    where = " + ".join(p.relative_to(ENGINE).as_posix() for p in pages)
    openers = sum(len(opener.findall(p.read_text(encoding="utf-8"))) for p in pages)
    # A discovery bug that finds nothing parametrizes zero cases and checks nothing, which is
    # green either way without this.
    assert openers > 0, f"found no ```{lang} fence openers in {where}"
    assert len(fences) == openers, (
        f"{openers} ```{lang} fence openers but only {len(fences)} paired into checkable "
        "fences -- the unpaired ones are not parsed by anything (relabelled opener, info "
        f"string, or a broken closing delimiter); pages: {where}"
    )


@functools.cache
def usable_bash():
    """Path to a bash that actually runs, or None: what the tests that execute an action's shell
    body skip on.

    ``which("bash")`` alone is not enough on Windows. The Store and WSL ``bash.exe`` execution
    alias sits on PATH by default and answers every invocation with a UTF-16 error on stdout and
    a non-zero exit, which a test trusting it reads as the shell body misbehaving, so each
    candidate is probed before it is used. Linux CI takes the first candidate and never reaches
    the fallback.
    """
    for cand in (shutil.which("bash"), r"C:\Program Files\Git\bin\bash.exe"):
        if not cand or not pathlib.Path(cand).exists():
            continue
        try:
            probe = subprocess.run(
                [cand, "-c", "printf ok"], capture_output=True, text=True, timeout=30
            )
        except OSError:
            continue
        if probe.returncode == 0 and probe.stdout.strip() == "ok":
            return cand
    return None


#: The header pair `_shipmate.run` appends to every `gh api` REST argv, hand-written so a changed
#: version is a red compare rather than one the stubs follow.
API_VERSION_ARGS = ["-H", "X-GitHub-Api-Version: 2026-03-10"]

#: Marks a test that executes a shipped shell body. `conftest.py` skips it on a host with no
#: working bash, probing only when a marked test runs rather than at every import.
bash_only = pytest.mark.bash_only


#: The Python half of `write_python3_shim`'s `python3`; `{bash}` and `{gh}` are path literals.
_PYTHON3_SHIM = """\
import os, runpy, subprocess, sys

_run = subprocess.run


def _windows_arg(arg):
    # MSYS bash started by a native Windows process globs each unquoted argument, and one like
    # `ids[]=X` crashes it (exit 0xC0000005); a double-quoted argument is not globbed.
    if set(arg) & set("[*?") and not set(arg) & set(' \\t"\\\\'):
        return f'"{{arg}}"'
    return subprocess.list2cmdline([arg])


def _gh_through_bash(args, *rest, **kwargs):
    if isinstance(args, (list, tuple)) and args and args[0] == "gh":
        args = [{bash}, {gh}, *args[1:]]
        if os.name == "nt":
            args = " ".join(_windows_arg(a) for a in args)
    return _run(args, *rest, **kwargs)


subprocess.run = _gh_through_bash
if os.environ.get("PYTHON3_SHIM_NO_SLEEP"):
    import time

    time.sleep = lambda seconds: None
script = sys.argv[1]
sys.argv = [script, *sys.argv[2:]]
sys.path[0] = os.path.dirname(os.path.abspath(script))
runpy.run_path(script, run_name="__main__")
"""


def write_python3_shim(bin_dir):
    """Write a ``python3`` into ``bin_dir`` that runs a script with every ``subprocess.run``
    argv starting ``"gh"`` sent to ``bash bin_dir/gh`` instead.

    The caller puts ``bin_dir`` first on PATH and writes its own bash ``gh`` stub there. A PATH
    stub alone cannot reach a ``gh`` that Python spawns on Windows: the spawn resolves the real
    ``gh.EXE`` past it, and an extensionless stub run by full path raises FileNotFoundError.
    ``sys.argv`` and ``sys.path[0]`` are set as ``python3 script`` sets them, so the script reads
    only its own arguments and imports its siblings with no PYTHONPATH. ``python3 -c <code>
    args...`` runs on the real interpreter, unshimmed; ``python3 -`` does not run. With
    ``PYTHON3_SHIM_NO_SLEEP`` set, ``time.sleep`` returns at once, so a script's polling
    waits cost no wall time.
    """
    bash = usable_bash()
    assert bash is not None, "callers are bash_only-gated"
    shim = bin_dir / "python3_shim.py"
    shim.write_text(
        _PYTHON3_SHIM.format(bash=repr(bash), gh=repr(str(bin_dir / "gh"))), encoding="utf-8"
    )
    write_stub(
        bin_dir,
        "python3",
        f'if [ "$1" = -c ]; then exec "{sys.executable}" "$@"; fi\n'
        f'exec "{sys.executable}" "{shim}" "$@"',
    )


def write_stub(bin_dir, name, body):
    """Write an executable bash script ``bin_dir/name`` that runs ``body``. Without the exec
    bit, bash on Linux skips a stub on PATH and runs the real command."""
    path = bin_dir / name
    path.write_text(f"#!/usr/bin/env bash\n{body}\n", encoding="utf-8", newline="\n")
    path.chmod(0o755)


def fail_script(bin_dir, name, rc, stderr="", *, subcommand=None, stdout=""):
    """Make ``bin_dir/python3`` (``write_python3_shim``'s) exit ``rc`` for the engine script
    ``name``, or only for its ``subcommand`` when given, after printing ``stdout`` to stdout and
    ``stderr`` to stderr, each when it is not empty, and run every other script or subcommand."""
    real = bin_dir / "python3-real"
    assert not real.exists(), "one fail_script per bin_dir: a second one would replace the first"
    (bin_dir / "python3").rename(real)
    say = f"printf '%s' '{stdout}'\n" if stdout else ""
    say += f"cat >&2 <<'STDERR'\n{stderr}\nSTDERR\n" if stderr else ""
    match = f'"$1" == */{name}' + (f' && "$2" == {subcommand}' if subcommand else "")
    write_stub(
        bin_dir,
        "python3",
        f'if [[ {match} ]]; then\n{say}exit {rc}\nfi\nexec "{real.as_posix()}" "$@"',
    )


#: A bash ``gh`` for ``run_with_gh_recorder``: it appends each call's argv to ``$CALLS``, one line
#: per argument and ``--`` after each call, answers a ``--paginate`` listing with
#: ``$FAKE_LISTING``, ``$FAKE_LIST_STDERR`` on stderr and exit ``$FAKE_LIST_RC``, a
#: ``repos/<o>/<r>/pulls/<n>`` read carrying only ``API_VERSION_ARGS`` with pull JSON of head
#: ``$FAKE_HEAD``, base ``$FAKE_BASE`` (``main`` when unset), state ``$FAKE_STATE`` (``open``
#: when unset), not a draft, and exit ``$FAKE_HEAD_RC``, a ``graphql`` query with every
#: ``ids[]=`` node not minimized, a
#: ``graphql`` mutation with a minimized comment, and any other call with JSON authored by
#: ``shipmate[bot]`` and ``$FAKE_WRITE_RC``, after printing ``$FAKE_WRITE_STDERR`` (empty when
#: unset) to stderr.
_GH_RECORDER = (
    """\
printf '%s\\n' "$@" -- >> "$CALLS"
if [ "$2" = "--paginate" ]; then
  printf '%s' "${FAKE_LISTING:-}"
  printf '%s' "${FAKE_LIST_STDERR:-}" >&2
  exit "${FAKE_LIST_RC:-0}"
fi
if [ "$#" = 4 ] && [[ "$2" =~ ^repos/[^/]+/[^/]+/pulls/[0-9]+$ ]] \\
  && [ "$3 $4" = """
    + shlex.quote(" ".join(API_VERSION_ARGS))
    + """ ]; then
  printf '{"head": {"sha": "%s"}, "draft": false, "state": "%s", "base": {"ref": "%s"}}\\n' \\
    "${FAKE_HEAD:-}" "${FAKE_STATE:-open}" "${FAKE_BASE:-main}"
  exit "${FAKE_HEAD_RC:-0}"
fi
if [ "$2" = graphql ] && [[ "$4" == query=mutation* ]]; then
  echo '{"data": {"minimizeComment": {"minimizedComment": {"isMinimized": true}}}}'
  exit 0
fi
if [ "$2" = graphql ]; then
  nodes=""
  for arg in "$@"; do
    if [[ "$arg" == "ids[]="* ]]; then
      nodes="$nodes${nodes:+, }{\\"id\\": \\"${arg:6}\\", \\"isMinimized\\": false}"
    fi
  done
  printf '{"data": {"nodes": [%s]}}\\n' "$nodes"
  exit 0
fi
echo '{"id": 99, "user": {"login": "shipmate[bot]"}}'
printf '%s' "${FAKE_WRITE_STDERR:-}" >&2
exit "${FAKE_WRITE_RC:-0}"
"""
)


def read_calls(path):
    """The calls a recording ``gh`` stub appended to ``path``: one argv list per call, each
    terminated by a ``--`` line; empty when the stub never ran."""
    recorded, current = [], []
    for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else []:
        if line == "--":
            recorded.append(current)
            current = []
        else:
            current.append(line)
    return recorded


def run_with_gh_recorder(
    tmp_path,
    body,
    env,
    *,
    listing="",
    list_rc=0,
    list_stderr="",
    write_rc=0,
    write_stderr="",
    head="",
    head_rc=0,
):
    """``run_step`` ``body`` with ``write_python3_shim``'s ``python3`` and a recording ``gh`` first
    on PATH; return (process, the argv after ``gh`` of each call, in order).

    ``listing`` is what a ``--paginate`` call prints, with ``list_stderr`` on stderr, before
    exiting ``list_rc``; ``head`` is the head SHA of the not-draft pull a
    ``repos/<repo>/pulls/<n>`` read prints before exiting ``head_rc``; every other call prints
    ``write_stderr`` to stderr and exits ``write_rc``. ``env`` is extended, not replaced, with PATH
    and the stub's variables.
    """
    fake = {
        "FAKE_LISTING": listing,
        "FAKE_LIST_RC": str(list_rc),
        "FAKE_LIST_STDERR": list_stderr,
        "FAKE_WRITE_RC": str(write_rc),
        "FAKE_WRITE_STDERR": write_stderr,
        "FAKE_HEAD": head,
        "FAKE_HEAD_RC": str(head_rc),
    }
    return _run_with_gh(tmp_path, body, env, _GH_RECORDER, fake)


def _run_with_gh(tmp_path, body, env, gh, fake, text=True):
    """``run_step`` ``body`` with ``write_python3_shim``'s ``python3`` and the bash ``gh`` stub
    ``gh`` first on PATH and ``fake`` added to ``env``; return (process, recorded calls)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    write_python3_shim(bin_dir)
    write_stub(bin_dir, "gh", gh)
    calls = tmp_path / "gh-calls"
    env = {
        **env,
        "PATH": f"{bin_dir}{os.pathsep}{env.get('PATH', '')}",
        "CALLS": str(calls),
        **fake,
    }
    proc = run_step(tmp_path, body, env, text=text)
    return proc, read_calls(calls)


def run_step(tmp_path, body, env, *, cwd=None, timeout=30, text=True):
    """Run ``body`` as a bash script written under ``tmp_path``; return the CompletedProcess.

    ``env`` is the whole environment, passed as given: a test that wants the host's variables
    spreads ``os.environ`` into it, and a hermetic one does not. The script is written with LF
    endings, because bash reads a CR as part of the command. The run's cwd is ``cwd``, or
    ``tmp_path`` when that is not given. Output is decoded as UTF-8, not the locale default: the
    shipped messages carry em dashes, and a cp1252 decode mangles them into a mismatch that looks
    like a real diff. With ``text=False`` the output stays bytes, for a test that pins line ends.
    Stdin is ``/dev/null``, so a body that reads it ends rather than waiting out ``timeout``.
    """
    bash = usable_bash()
    assert bash is not None, "callers are bash_only-gated"
    script = tmp_path / "step.sh"
    script.write_text(body, encoding="utf-8", newline="\n")
    return subprocess.run(
        [bash, str(script)],
        cwd=cwd or tmp_path,
        env=env,
        capture_output=True,
        stdin=subprocess.DEVNULL,
        encoding="utf-8" if text else None,
        timeout=timeout,
    )


def setup_curl_argv(url, out):
    """curl's whole argv for one `fetch` in `actions/setup/release.sh`, hand-written: a dropped
    `-L`, timeout, `--max-time` or `--retry-all-errors`, or an added `--fail`, reds every test
    that compares a logged argv to it."""
    return [
        *("--retry-all-errors", "-sSL", "--retry", "10", "--retry-max-time", "120"),
        *("--connect-timeout", "10", "--max-time", "600", "--speed-limit", "1024"),
        *("--speed-time", "30", "-o", out, "-w", "%{http_code} %{url_effective}", url),
    ]


def refusal_output(tmp_path, stdout):
    """Assert the step wrote one `refusal=` line: its last annotation without the
    `::error title=...::` prefix. Every caller pins `stdout` whole."""
    last = stdout.splitlines()[-1]
    out = (tmp_path / "github_output").read_text(encoding="utf-8")
    assert out == "refusal=" + last.split("::", 2)[2] + "\n"


def argv_log(logs, name):
    """The argv lines stub `name` logged under `logs`, or None when it never ran."""
    path = logs / name
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else None


def bash_symlink(tmp_path, target, link):
    """Make ``link`` a symlink to ``target`` with bash's ``ln -s``, which the steps' ``[ -L ]``
    sees. Python's ``os.symlink`` needs a privilege Windows withholds; MSYS bash makes a native
    link without it under ``MSYS=winsymlinks:native``, and plain ``ln -s`` there copies."""
    r = run_step(
        tmp_path,
        f"set -e\nln -s '{pathlib.Path(target).as_posix()}' '{pathlib.Path(link).as_posix()}'\n"
        f"[ -L '{pathlib.Path(link).as_posix()}' ]\n",
        {**os.environ, "MSYS": "winsymlinks:native"},
    )
    assert r.returncode == 0, f"stdout={r.stdout!r} stderr={r.stderr!r}"


def github_outputs(path):
    """The ``key=value`` lines a helper or step wrote to its ``GITHUB_OUTPUT`` file, as a dict.

    Strict: a line without ``=`` (a ``name<<DELIM`` block, or a value that carried a newline)
    raises ``ValueError``, so no assertion can pass over a line the parser dropped.
    """
    return dict(ln.split("=", 1) for ln in path.read_text(encoding="utf-8").splitlines())


def detect_report():
    """The report object apply-detect wrote to ``SHIPMATE_REPORT_PATH``."""
    return json.loads(pathlib.Path(os.environ["SHIPMATE_REPORT_PATH"]).read_text(encoding="utf-8"))


def jsonl(*rows):
    """``rows`` as JSON lines, each newline-terminated, as a ``gh api --paginate --jq`` listing
    prints them."""
    return "".join(json.dumps(r) + "\n" for r in rows)


#: A bash ``gh`` for ``run_with_gate_gh``, keyed on the whole argv of the three listings, the
#: App bot user lookup and the write ``scripts/gate-status`` makes; any other call prints to
#: stderr and exits 1. It records each call's argv as ``run_with_gh_recorder``'s stub does. The
#: statuses listing answers ``$FAKE_PAGE1$FAKE_PAGE2`` when paginated and ``$FAKE_PAGE1`` alone
#: when not, as GitHub would. The check-runs listing, projected (``$FAKE_CHECKS``, also as
#: ``.check_runs[]`` with ``app_id=$SHIPMATE_APP_ID``) or counted (one page,
#: ``$FAKE_CHECKS_PAGE``, with or without ``app_id=$SHIPMATE_APP_ID``), also prints
#: ``$FAKE_CHECKS_STDERR`` (empty when unset) to stderr.
#: The lookup answers ``$FAKE_USER`` and ``$FAKE_USER_STDERR``. The run lists answer
#: ``$FAKE_AUTOPLANS`` for the head's ``pull_request_target`` runs, ``$FAKE_DISPATCHED`` for the
#: recent ``workflow_dispatch`` runs and no run for the older ones; the jobs of run ``<id>``
#: answer ``$FAKE_JOBS_<id>``, unexpected when unset.
_GATE_GH = (
    """\
printf '%s\n' "$@" -- >> "$CALLS"
version="""
    + shlex.quote(" ".join(API_VERSION_ARGS))
    + """
head="repos/acme/demo/commits/$FAKE_SHA"
checks="$head/check-runs?filter=all&per_page=100 --jq $FAKE_CHECKS_JQ"
app_checks="$head/check-runs?filter=all&per_page=100&app_id=${SHIPMATE_APP_ID:-} --jq .check_runs[]"
counted="$head/check-runs?filter=all&per_page=100&page=1"
app_counted="$head/check-runs?filter=all&app_id=${SHIPMATE_APP_ID:-}&per_page=100&page=1"
statuses="$head/statuses?per_page=100 --jq $FAKE_STATUSES_JQ"
runs="api repos/acme/demo/actions/workflows/shipmate.yml/runs?event="
page="&per_page=100&page=1 $version"
job_run="${2#repos/acme/demo/actions/runs/}"
job_run="${job_run%%/*}"
if [ "$*" = "api users/shipmate-test%5Bbot%5D $version" ]; then
  printf '%s' "$FAKE_USER"
  printf '%s' "$FAKE_USER_STDERR" >&2
  exit "$FAKE_USER_RC"
elif [ "$*" = "api --paginate $checks $version" ] \\
  || [ "$*" = "api --paginate $app_checks $version" ]; then
  printf '%s' "$FAKE_CHECKS"
  printf '%s' "${FAKE_CHECKS_STDERR:-}" >&2
  exit "${FAKE_CHECKS_RC:-0}"
elif [ "$*" = "api $counted $version" ] || [ "$*" = "api $app_counted $version" ]; then
  printf '%s' "$FAKE_CHECKS_PAGE"
  printf '%s' "${FAKE_CHECKS_STDERR:-}" >&2
  exit "${FAKE_CHECKS_RC:-0}"
elif [ "$*" = "api --paginate $statuses $version" ]; then
  printf '%s%s' "$FAKE_PAGE1" "$FAKE_PAGE2"
  exit "${FAKE_STATUSES_RC:-0}"
elif [ "$*" = "api $statuses $version" ]; then
  printf '%s' "$FAKE_PAGE1"
elif [ "$1 $2" = "api repos/acme/demo/statuses/$FAKE_SHA" ]; then
  echo '{}'
elif [ "$*" = "${runs}pull_request_target&head_sha=$FAKE_SHA$page" ]; then
  printf '%s' "$FAKE_AUTOPLANS"
elif [[ "$*" = "${runs}workflow_dispatch&created=%3E%3D"*"$page" ]]; then
  printf '%s' "$FAKE_DISPATCHED"
elif [[ "$*" = "${runs}workflow_dispatch&status="*"&created=%3C%3D"*"$page" ]]; then
  echo '{"total_count": 0, "workflow_runs": []}'
elif [[ "$job_run" =~ ^[0-9]+$ ]] && [ "$(printenv "FAKE_JOBS_$job_run")" ] \\
  && [ "$*" = "api repos/acme/demo/actions/runs/$job_run/jobs?filter=latest$page" ]; then
  printenv "FAKE_JOBS_$job_run"
else
  printf 'unexpected gh call: %s\n' "$*" >&2
  exit 1
fi
"""
)

#: The `--jq` projections `scripts/gate-status` sends, hand-written so a changed projection is an
#: unexpected call rather than one the stub follows.
GATE_CHECKS_JQ = ".check_runs[] | {name, status, conclusion, started_at, id, app: {id: .app.id}}"
GATE_STATUSES_JQ = ".[] | {context, state, description, target_url, id, creator: .creator.id}"
#: The `_GATE_GH` bot user lookup's default answer for `SHIPMATE_APP_SLUG=shipmate-test`; its id
#: is unlike any fixture's `SHIPMATE_APP_ID`, so an App-id comparison reddens.
GATE_USER = '{"id": 306306466, "login": "shipmate-test[bot]"}'


def gate_line(state, target_url, status_id=1, description=""):
    """One `shipmate / gate` status as `GATE_STATUSES_JQ` prints it, created by `GATE_USER`."""
    status = {
        "context": "shipmate / gate",
        "state": state,
        "description": description,
        "target_url": target_url,
        "id": status_id,
        "creator": 306306466,
    }
    return json.dumps(status) + "\n"


def status_argv(sha, target_url, state, description):
    """The whole argv after `gh` of `gate-status`'s status POST on `sha`, hand-written with the
    context literal: a value read back from the script passes whatever the script says."""
    return [
        "api",
        f"repos/acme/demo/statuses/{sha}",
        "-f",
        f"state={state}",
        "-f",
        "context=shipmate / gate",
        "-f",
        f"description={description}",
        "-f",
        f"target_url={target_url}",
        *API_VERSION_ARGS,
    ]


def _runs_page(rows):
    return json.dumps({"total_count": len(rows), "workflow_runs": list(rows)})


def run_with_gate_gh(
    tmp_path,
    body,
    env,
    *,
    sha,
    checks="",
    checks_rc=0,
    checks_jq=GATE_CHECKS_JQ,
    checks_total=None,
    page1="",
    page2="",
    statuses_rc=0,
    user=GATE_USER,
    user_rc=0,
    user_stderr="",
    autoplans=(),
    dispatched=(),
    jobs=None,
    text=True,
):
    """``run_step`` ``body`` with ``write_python3_shim``'s ``python3`` and ``_GATE_GH`` first on
    PATH; return (process, the argv after ``gh`` of each call, in order).

    ``sha`` is the head the stub answers for; ``checks`` the check-runs listing for the
    ``checks_jq`` projection (exit ``checks_rc``), and the same rows as the counted listing's one
    page, whose ``total_count`` is ``checks_total``, by default the row count; ``page1`` and
    ``page2`` the statuses listing's two pages, JSON Lines each (paginated exit
    ``statuses_rc``); ``user`` and ``user_stderr`` the bot user lookup's answer (exit
    ``user_rc``); ``autoplans`` and ``dispatched`` the rows of the head's automatic runs and of the
    recent dispatched ones; ``jobs`` the jobs listing body per run id. ``text`` goes to
    ``run_step``.
    """
    rows = [json.loads(line) for line in checks.splitlines() if line.strip()]
    total = len(rows) if checks_total is None else checks_total
    fake = {
        "FAKE_SHA": sha,
        "FAKE_CHECKS_JQ": checks_jq,
        "FAKE_CHECKS_PAGE": json.dumps({"total_count": total, "check_runs": rows}),
        "FAKE_STATUSES_JQ": GATE_STATUSES_JQ,
        "FAKE_CHECKS": checks,
        "FAKE_CHECKS_RC": str(checks_rc),
        "FAKE_PAGE1": page1,
        "FAKE_PAGE2": page2,
        "FAKE_STATUSES_RC": str(statuses_rc),
        "FAKE_USER": user,
        "FAKE_USER_RC": str(user_rc),
        "FAKE_USER_STDERR": user_stderr,
        "FAKE_AUTOPLANS": _runs_page(autoplans),
        "FAKE_DISPATCHED": _runs_page(dispatched),
        **{f"FAKE_JOBS_{run_id}": listing for run_id, listing in (jobs or {}).items()},
    }
    return _run_with_gh(tmp_path, body, env, _GATE_GH, fake, text)


def record_calls(monkeypatch, module, *names):
    """Wrap each named function of ``module`` so every call is appended to the returned list as
    ``(name, args, kwargs)`` and then passed through to the real function. Patch the instance
    the caller reads: ``_load`` returns a fresh module per call."""
    calls = []
    for name in names:
        real = getattr(module, name)

        def recorder(*args, _name=name, _real=real, **kwargs):
            calls.append((_name, args, kwargs))
            return _real(*args, **kwargs)

        monkeypatch.setattr(module, name, recorder)
    return calls


def expression_body(expression):
    """The text between `${{ ` and ` }}` of a whole-value expression."""
    assert expression.startswith("${{ ") and expression.endswith(" }}"), expression
    return expression[len("${{ ") : -len(" }}")]


def _github_format(template, *args):
    """GitHub's `format`: `{{` and `}}` are literal braces, `{n}` is argument `n`, and any
    other brace fails the expression, as on a runner."""

    def sub(match):
        if match.group(1) is not None:
            return args[int(match.group(1))]
        if match.group(0) in ("{{", "}}"):
            return match.group(0)[0]
        raise ValueError(f"invalid format string: {template!r}")

    assert all(isinstance(a, str) for a in args), args
    return re.sub(r"\{\{|\}\}|\{(\d+)\}|[{}]", sub, template)


def _github_starts_with(text, prefix):
    """GitHub's `startsWith`, which ignores case."""
    return text.casefold().startswith(prefix.casefold())


def _github_to_json(value):
    """GitHub's `toJSON`: a string as one line, any other value pretty-printed."""
    return json.dumps(value) if isinstance(value, str) else json.dumps(value, indent=2)


_FUNCTIONS = {
    "always": lambda: True,
    "format": _github_format,
    "fromJSON": json.loads,
    "startsWith": _github_starts_with,
    "toJSON": _github_to_json,
}


def _github_number(value):
    """GitHub's coercion of a value to a number for `==` across types: null and '' are 0, a
    boolean 0 or 1, a string holding a JSON number that number, anything else NaN."""
    if value is None or value == "":
        return 0.0
    if isinstance(value, (bool, int, float)):
        return float(value)
    if isinstance(value, str) and re.fullmatch(r"-?(0|[1-9]\d*)(\.\d+)?([eE][+-]?\d+)?", value):
        return float(value)
    return math.nan


def _github_kind(value):
    return (
        "number" if isinstance(value, (int, float)) and not isinstance(value, bool) else type(value)
    )


def _github_eq(left, right):
    """GitHub's loose `==`: operands of two types compare as numbers, strings ignore case, and
    an object or array equals only itself."""
    if _github_kind(left) != _github_kind(right):
        return _github_number(left) == _github_number(right)
    if isinstance(left, str):
        return left.casefold() == right.casefold()
    if isinstance(left, (dict, list)):
        return left is right
    return left == right


class _LooseEquality(ast.NodeTransformer):
    """Rewrites each `a == b` and `a != b` into a `_github_eq` call."""

    def visit_Compare(self, node):
        self.generic_visit(node)
        assert len(node.ops) == 1, "a chained comparison reads otherwise in Python"
        call = ast.Call(ast.Name("_github_eq", ast.Load()), [node.left, *node.comparators], [])
        return call if isinstance(node.ops[0], ast.Eq) else ast.UnaryOp(ast.Not(), call)


def evaluate(expr, ctx):
    """`expr` over `ctx`, a map of every dotted context path it names; a name missing from `ctx`
    raises. Knows only string literals, `true`, `false`, `null`, `!`, `&&`, `||`, `==`, `!=`,
    parentheses, a `.name` property of a parenthesized value, the functions `format`,
    `startsWith`, `toJSON` and `fromJSON` (which raises on `''`, as on a runner), `always()`, and
    `cancelled()`, which reads `ctx["cancelled()"]`. `==` and `!=` are GitHub's loose ones
    (`_github_eq`). Python's `not` binds looser than `==`, where
    GitHub's `!` binds tighter, so a `!` operand followed by `==` or `!=` raises rather than
    evaluate differently. A literal holding a backslash, or two literals side by side (GitHub's
    `'it''s'`), raises: Python's `eval` reads both otherwise than GitHub."""
    body = expression_body(expr)
    functions = {**_FUNCTIONS, "cancelled": lambda: ctx["cancelled()"]}
    tokens = re.findall(r"\s*('[^']*'|==|!=|&&|\|\||!|\(|\)|,|\.\w+|[A-Za-z_][\w.-]*)", body)
    assert "".join(tokens).replace(" ", "") == body.replace(" ", ""), expr
    tokens = [t.strip() for t in tokens]
    for prev, tok in zip(["", *tokens], tokens, strict=False):
        if tok[0] == "'" and ("\\" in tok or prev[:1] == "'"):
            raise ValueError(f"literal {tok} reads otherwise in Python: {expr}")
    for i, tok in enumerate(tokens):
        if tok == "!":
            end, depth = i + 1 + (tokens[i + 1] in functions), 0
            while (depth := depth + {"(": 1, ")": -1}.get(tokens[end], 0)) > 0:
                end += 1
            while tokens[end + 1 : end + 2] and tokens[end + 1][0] == ".":
                end += 1
            assert tokens[end + 1 : end + 2] not in (["=="], ["!="]), expr
    ops = {"&&": " and ", "||": " or ", "!": " not ", "==": "==", "!=": "!="}
    ops |= {"(": "(", ")": ")", ",": ","}
    names = {"true": "True", "false": "False", "null": "None"}
    for tok in tokens:
        assert tok[0] in "'." or tok in ops or tok in names or tok in functions or tok in ctx, (
            f"{tok} not in ctx: {expr}"
        )
    out = [
        t
        if t[0] == "'" or t in functions
        else f"[{t[1:]!r}]"
        if t[0] == "."
        else ops.get(t) or names.get(t) or repr(ctx[t])
        for t in tokens
    ]
    tree = ast.fix_missing_locations(
        _LooseEquality().visit(ast.parse("".join(out).strip(), mode="eval"))
    )
    code = compile(tree, "<expression>", "eval")
    return eval(code, {"__builtins__": {}, **functions, "_github_eq": _github_eq})  # noqa: S307 -- literals, operators, functions
