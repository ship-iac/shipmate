"""`scripts/apply-end`: how a cell's apply ended, and the output the cell publishes.

Threat model: an accidental edit that reads an apply whose state may be unwritten as ended, that
publishes an output holding the state, or that turns an unreadable end into a value. A cell lying
about itself is out of scope: its own code already controls its state.

`fixtures/state-printed.raw` and `fixtures/state-in-errored-file.raw` are raw captures of a
`tofu apply` whose state write failed (OpenTofu 1.13.1, stdout and stderr to a file, not a TTY).
In the first OpenTofu could not write `errored.tfstate` either, so it printed the state.

`fixtures/apply-interrupted-twice.raw` is `tofu apply -input=false stack.otplan > <file> 2>&1` (same
version and sink) that got two `SIGINT`s one second apart while the `http` backend held the state
write for 12 seconds. OpenTofu exited 1 five seconds after the second, before the write's answer.
"""

import http.server
import os
import shutil
import subprocess
import sys
import threading

import pytest
from _loader import ENGINE, FIXTURES, github_outputs

SCRIPT = ENGINE / "scripts" / "apply-end"
WITHHELD = (
    "OpenTofu could not write the state. Its output is withheld here because it can hold the"
    " state, secrets included. The job log has it."
)
UNREADABLE = (
    "OpenTofu ended without an error message shipmate can read. Its output is withheld here because"
    " it can hold the state, secrets included. The job log has it."
)
PRINTED = (FIXTURES / "state-printed.raw").read_bytes()
IN_FILE = (FIXTURES / "state-in-errored-file.raw").read_bytes()
TWICE = (FIXTURES / "apply-interrupted-twice.raw").read_bytes()
#: The printed state alone: a cancel can come before OpenTofu prints the diagnostics after it.
STATE_ONLY = PRINTED[: PRINTED.index("\x1b[31m╷".encode())]
#: The shape of the same print under `-json`; the real-`tofu` test below makes one.
JSON_STATE = b'{"@level":"info","state":{"version":4,"serial":1,"lineage":"x"},"type":"log"}\n'
SECRET = b"secret-value-123"
BOX = "╷\n│ Error: {}\n│ \n│ {}\n╵\n"
FAILED = BOX.format("creating thing", "quota exceeded").encode()


def _run(tmp_path, outcome, log=None, *, stale=None):
    temp = tmp_path / "temp"
    temp.mkdir(exist_ok=True)
    if log is not None:
        (temp / "apply-output.txt").write_bytes(log)
    if stale is not None:
        (temp / "apply.txt").write_bytes(stale)
    out = tmp_path / "github_output"
    out.write_text("", encoding="utf-8")
    env = {
        **os.environ,
        "APPLY_OUTCOME": outcome,
        "RUNNER_TEMP": str(temp),
        "GITHUB_RUN_ATTEMPT": "3",
        "GITHUB_OUTPUT": str(out),
    }
    r = subprocess.run(
        [sys.executable, str(SCRIPT)], env=env, capture_output=True, encoding="utf-8", check=False
    )
    return r, github_outputs(out), temp


def _published(temp):
    path = temp / "apply.txt"
    return path.read_bytes() if path.exists() else None


@pytest.mark.parametrize(
    ("outcome", "log", "value"),
    [
        ("success", b"Apply complete!\n", "ended"),
        ("success", None, "ended"),
        ("success", PRINTED, "ended"),
        ("cancelled", b"Creating...\n", "cancelled"),
        ("cancelled", FAILED, "cancelled"),
        ("cancelled", None, "cancelled"),
        ("failure", FAILED, "ended"),
        ("failure", b"\xff\xfe\n" + FAILED, "ended"),
        ("failure", TWICE, "cancelled"),
        ("failure", FAILED + TWICE, "cancelled"),
        ("failure", BOX.format("execution halted", "").encode(), "ended"),
        ("failure", BOX.format("operation canceled by the provider", "").encode(), "ended"),
    ],
    ids=[
        "success",
        "success-no-log",
        "success-with-signs",
        "cancelled",
        "cancelled-diagnostic",
        "cancelled-no-log",
        "failure",
        "failure-not-utf-8",
        "interrupted-twice",
        "interrupted-twice-second-diagnostic",
        "interrupted-once",
        "longer-title",
    ],
)
def test_an_end_with_no_failed_write_publishes_the_log(tmp_path, outcome, log, value):
    """The log moves to `apply.txt` byte for byte. Mutations: read `cancelled` as `ended`; read
    the log on `success`; refuse `success` without a log; print the value without its attempt;
    decode the log strictly; read a second interrupt as `ended`; look for its title in the first
    diagnostic only, or as a prefix."""
    r, outputs, temp = _run(tmp_path, outcome, log)
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    assert outputs == {"state": f"{value} attempt=3"}
    assert _published(temp) == log
    assert not (temp / "apply-output.txt").exists()


@pytest.mark.parametrize("outcome", ["failure", "cancelled"])
@pytest.mark.parametrize(
    "log",
    [PRINTED, STATE_ONLY, JSON_STATE, IN_FILE, b"\xff\xfe\n" + IN_FILE, TWICE + IN_FILE],
    ids=["both", "printed-state", "printed-json", "title", "title-not-utf-8", "interrupted-twice"],
)
def test_a_failed_state_write_withholds_the_output(tmp_path, outcome, log):
    """Each sign holds alone. Mutations: drop the title sign; drop the printed-state sign; publish
    the log when a sign is found; look for the `Error:` diagnostic before the signs; let a second
    interrupt win over a sign."""
    r, outputs, temp = _run(tmp_path, outcome, log)
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    assert outputs == {"state": "state-not-written attempt=3"}
    assert _published(temp) == WITHHELD.encode()
    assert not (temp / "apply-output.txt").exists()


def test_an_escape_open_across_the_state_line_does_not_hide_it(tmp_path):
    """Mutation: strip the escape codes over the whole output, where one that ends on a later line
    takes the state's line with it."""
    r, outputs, temp = _run(tmp_path, "cancelled", b"\x1b]\n" + JSON_STATE + b"\x07\n")
    assert (r.returncode, r.stderr) == (0, "")
    assert outputs == {"state": "state-not-written attempt=3"}
    assert _published(temp) == WITHHELD.encode()


def test_the_captures_hold_the_signs_their_cases_claim():
    """Without this a changed capture leaves `printed-state` or `title` testing the other sign."""
    title, state = b"Failed to save state", b'"lineage":'
    assert [(title in x, state in x) for x in (PRINTED, STATE_ONLY, IN_FILE)] == [
        (True, True),
        (False, True),
        (True, False),
    ]
    assert SECRET in STATE_ONLY


@pytest.mark.parametrize(
    "extra",
    [
        "terraform_data.a (local-exec): Error: Failed to save state\n",
        'terraform_data.a (local-exec): {"version":4,"serial":1}\n',
        'terraform_data.a (local-exec): {"lineage":"x"}\n',
        '{"serial":1}\n{"lineage":"x"}\n',
        "Error: Failed to save state\n",
        BOX.format("creating thing", "Error: Failed to save state"),
        BOX.format("Failed to save state of the thing", "quota exceeded"),
    ],
    ids=[
        "exec-title",
        "exec-serial",
        "exec-lineage",
        "two-lines",
        "unboxed-title",
        "detail-title",
        "longer",
    ],
)
def test_a_signs_words_elsewhere_in_an_ordinary_failure_do_not_hold(tmp_path, extra):
    """Mutations: match the title anywhere in the log; match it as a prefix; drop
    either of the printed state's two keys; look for them in the whole log, not in one line."""
    log = extra.encode() + FAILED
    r, outputs, temp = _run(tmp_path, "failure", log)
    assert (r.returncode, r.stderr, outputs) == (0, "", {"state": "ended attempt=3"})
    assert _published(temp) == log


@pytest.mark.parametrize(
    "log",
    [None, b"", b"terramate: no such stack\nError: not in a box\n"],
    ids=["none", "empty", "no-diagnostic"],
)
def test_a_failure_with_no_diagnostic_writes_no_value(tmp_path, log):
    """OpenTofu's end is then unknown, and so is what its output holds. Mutations: read it as
    `ended`; publish the unjudged log."""
    r, outputs, temp = _run(tmp_path, "failure", log)
    assert (r.returncode, r.stdout, outputs) == (1, "", {})
    assert r.stderr == (
        "::error::the apply failed and its output holds no OpenTofu error, so how it ended is"
        " not known.\n"
    )
    assert _published(temp) == (None if log is None else UNREADABLE.encode())
    assert not (temp / "apply-output.txt").exists()


@pytest.mark.parametrize("outcome", ["", "bogus"])
def test_an_unknown_outcome_writes_no_value_and_publishes_nothing(tmp_path, outcome):
    """Mutations: read `""` as `skipped`; publish the log before the outcome is known."""
    r, outputs, temp = _run(tmp_path, outcome, IN_FILE, stale=b"another job")
    assert (r.returncode, r.stdout, outputs) == (1, "", {})
    assert r.stderr == (
        f"::error::the apply step's outcome {outcome!r} is not one this step knows, so how the"
        " apply ended is not known.\n"
    )
    assert _published(temp) is None


def test_a_skipped_apply_drops_another_jobs_output(tmp_path):
    """The apply step, which removes a stale `apply.txt`, did not run. Mutation: keep a stale
    `apply.txt`."""
    r, outputs, temp = _run(tmp_path, "skipped", stale=b"another job")
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    assert (outputs, _published(temp)) == ({"state": "not-applied attempt=3"}, None)


def test_a_crash_publishes_nothing(tmp_path):
    """The log is a directory, so its read raises. Mutation: publish before the log is judged."""
    (tmp_path / "temp" / "apply-output.txt").mkdir(parents=True)
    r, outputs, temp = _run(tmp_path, "failure")
    assert r.returncode != 0
    assert (outputs, (temp / "apply.txt").exists()) == ({}, False)


#: OpenTofu's state encryption, as `TF_ENCRYPTION`.
ENCRYPTION = """
key_provider "pbkdf2" "k" {
  passphrase = "correct-horse-battery"
}
method "aes_gcm" "m" {
  keys = key_provider.pbkdf2.k
}
state {
  method = method.aes_gcm.m
}
"""


class _FailingWrites(http.server.BaseHTTPRequestHandler):
    """An `http` backend with no state that answers each write with 500."""

    def do_GET(self):
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.send_response(500)
        self.end_headers()

    def log_message(self, format, *args):
        pass


@pytest.mark.skipif(shutil.which("tofu") is None, reason="tofu is not on PATH")
@pytest.mark.parametrize(
    ("printed", "extra"),
    [
        (True, {}),
        (True, {"TF_CLI_ARGS_apply": "-json"}),
        (True, {"TF_ENCRYPTION": ENCRYPTION}),
        (False, {}),
    ],
    ids=["printed", "printed-json", "printed-encrypted", "in-errored-file"],
)
def test_a_real_failed_write_is_read_as_not_written(tmp_path, printed, extra):
    """The installed OpenTofu still prints both signs. A directory named `errored.tfstate` makes
    it print the state, whose line alone, after a cancel, is a sign in every form. Mutations: change
    the title in `apply-end`; require the state's line to start with `{"version":`."""
    stack = tmp_path / "stack"
    stack.mkdir()
    if printed:
        (stack / "errored.tfstate").mkdir()
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), _FailingWrites) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        (stack / "main.tf").write_text(
            "terraform {\n"
            '  backend "http" {\n'
            f'    address   = "http://127.0.0.1:{server.server_port}/s"\n'
            "    retry_max = 0\n"
            "  }\n"
            "}\n"
            f'resource "terraform_data" "a" {{ input = "{SECRET.decode()}" }}\n',
            encoding="utf-8",
        )

        env = {k: v for k, v in os.environ.items() if not k.startswith("TF_")} | extra

        def tofu(*args):
            return subprocess.run(
                [str(shutil.which("tofu")), *args],
                cwd=stack,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=60,
                check=False,
            )

        for args in (("init", "-input=false"), ("plan", "-input=false", "-out=stack.otplan")):
            r = tofu(*args)
            assert r.returncode == 0, r.stdout
        applied = tofu("apply", "-input=false", "stack.otplan")
        server.shutdown()
    assert applied.returncode == 1, applied.stdout
    assert b"Failed to save state" in applied.stdout
    dump = [ln for ln in applied.stdout.splitlines(keepends=True) if b'"lineage":' in ln]
    assert len(dump) == printed
    assert (SECRET in applied.stdout) == (printed and "TF_ENCRYPTION" not in extra)
    r, outputs, temp = _run(tmp_path, "failure", applied.stdout)
    assert (r.returncode, outputs) == (0, {"state": "state-not-written attempt=3"}), r.stderr
    assert _published(temp) == WITHHELD.encode()
    if printed:
        r, outputs, temp = _run(tmp_path, "cancelled", dump[0])
        assert (r.returncode, outputs) == (0, {"state": "state-not-written attempt=3"}), r.stderr
        assert _published(temp) == WITHHELD.encode()
