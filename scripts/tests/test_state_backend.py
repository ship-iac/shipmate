import json
import os
import shutil
import subprocess
import sys

import pytest
from _loader import ENGINE, load_script

sb = load_script("state-backend")

STACK = "stacks/app"
REMEDY = (
    " Configure a remote backend, such as s3, gcs or azurerm, or replace the stack's env/* tags "
    "with shipmate/local so shipmate does not run it. See CONTRACT.md §State backend."
)
NO_BACKEND = (
    "it configures no backend, so OpenTofu keeps its state on the runner, where it is lost."
    + REMEDY
)
LOCAL = 'its backend is "local", which keeps the state on the runner, where it is lost.' + REMEDY
INMEM = 'its backend is "inmem", which loses the state when OpenTofu exits.' + REMEDY


def _unsupported(quoted):
    return f'its backend type "{quoted}" is not one shipmate supports.' + REMEDY


def _unclear(wrong):
    return f"its init record {wrong}, so shipmate cannot tell which backend it uses."


NO_TYPE = _unclear("names no backend type")


def _record(kind):
    return {"backend": {"type": kind, "config": {"key": "hunter2"}}}


CASES = [
    (_record("azurerm"), None),
    (_record("consul"), None),
    (_record("cos"), None),
    (_record("gcs"), None),
    (_record("http"), None),
    (_record("kubernetes"), None),
    (_record("oss"), None),
    (_record("pg"), None),
    (_record("remote"), None),
    (_record("s3"), None),
    (None, NO_BACKEND),
    (_record("local"), LOCAL),
    (_record("inmem"), INMEM),
    (_record("cloud"), _unsupported("cloud")),
    (_record("S3"), _unsupported("S3")),
    (_record(" s3"), _unsupported(" s3")),
    (_record("a\nb"), _unsupported(r"a\nb")),
    (_record(f"a{chr(0x2028)}b"), _unsupported("a" + chr(92) + "u2028b")),
    (_record("x" * 61), _unsupported("x" * 60)),
    (_record("\n" * 59 + "x"), _unsupported(r"\n" * 30)),
    ({}, NO_TYPE),
    ({"backend": None}, NO_TYPE),
    ({"backend": "s3"}, NO_TYPE),
    ({"backend": {"config": {}}}, NO_TYPE),
    (_record(None), NO_TYPE),
    (_record(3), NO_TYPE),
    (_record(["s3"]), NO_TYPE),
    (_record(""), NO_TYPE),
    (_record(" \n"), NO_TYPE),
    ([], _unclear("is not an object")),
    ("s3", _unclear("is not an object")),
]


@pytest.mark.parametrize(("record", "reason"), CASES)
def test_check_accepts_only_the_listed_types(record, reason):
    """Mutations: read None as accepted; add `inmem` to `ACCEPTED`; drop `pg` from it; compare
    `kind.lower()` (`S3` passes); compare `kind.strip()` (`" s3"` passes); print the type
    unquoted; drop the cut at 60; cut before quoting (the 60 line breaks print as 120)."""
    assert sb.check(record) == reason


def test_the_longest_message_fits_an_annotation():
    """The pull request picks the type. Mutation: drop the cut at 60 characters."""
    assert len(f"{'s' * 200}: {sb.check(_record('é' * 5000))}") <= load_script("tofu-error").CAP


def _run(tmp_path, content=None, data_dir=".terraform", **env):
    """Run the script in a stack whose `data_dir` record holds `content`, none when None. Returns
    (exit status, stdout, stderr, refusal file or None, GITHUB_OUTPUT)."""
    stack, temp, out = tmp_path / "stack", tmp_path / "temp", tmp_path / "github_output"
    stack.mkdir(exist_ok=True)
    temp.mkdir()
    out.write_text("", encoding="utf-8")
    if content is not None:
        record = stack / data_dir / "terraform.tfstate"
        record.parent.mkdir(parents=True)
        record.write_text(content, encoding="utf-8")
    base = {k: v for k, v in os.environ.items() if not k.startswith("TF_")}
    base |= {"STACK": STACK, "RUNNER_TEMP": str(temp), "GITHUB_OUTPUT": str(out)}
    proc = subprocess.run(
        [sys.executable, str(ENGINE / "scripts" / "state-backend")],
        cwd=stack,
        env={**base, "PYTHONIOENCODING": "utf-8", **env},
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=60,
    )
    refusal = temp / "backend-refusal.txt"
    text = refusal.read_text(encoding="utf-8") if refusal.exists() else None
    return proc.returncode, proc.stdout, proc.stderr, text, out.read_text(encoding="utf-8")


def _refused(reason, stack=STACK):
    message = f"{stack}: {reason}"
    return 1, "", f"::error::{message}\n", message, ""


PASSED = (0, "", "", None, "")
S3 = json.dumps(_record("s3"))


def test_a_stack_with_no_record_refuses(tmp_path):
    """Mutations: read an absent record as accepted; skip the refusal file."""
    assert _run(tmp_path) == _refused(NO_BACKEND)


def test_an_accepted_backend_prints_and_writes_nothing(tmp_path):
    """Mutations: print the type on a pass; write the refusal file on every run."""
    assert _run(tmp_path, S3) == PASSED


@pytest.mark.parametrize(
    ("written", "value"),
    [("dd", "dd"), ("b", "a/../b"), (".terraform", "")],
    ids=["set", "through-a-missing-directory", "empty"],
)
def test_the_record_is_read_where_opentofu_put_it(tmp_path, written, value):
    """OpenTofu cleans the path lexically, so `a` need not exist. Mutations: ignore
    `TF_DATA_DIR` (reds `set`); drop the path cleaning (reds `through-a-missing-directory`); read
    `TF_DATA_DIR` without the `.terraform` fallback for an empty value (reds `empty`)."""
    assert _run(tmp_path, S3, written, TF_DATA_DIR=value) == PASSED


@pytest.mark.parametrize(
    ("content", "wrong"),
    [
        ("{not json", "is not JSON"),
        ("", "is not JSON"),
        ("[" * 200_000, "is not JSON"),
        ("null", "is not an object"),
        ("[]", "is not an object"),
        ("{}", "names no backend type"),
    ],
    ids=["broken", "empty", "deep", "null", "list", "object"],
)
def test_a_record_the_script_cannot_read_refuses(tmp_path, content, wrong):
    """Mutations: catch no `ValueError` or no `RecursionError`; accept a JSON `null`, or read it as
    no record."""
    assert _run(tmp_path, content) == _refused(_unclear(wrong))


def test_a_record_that_cannot_be_opened_refuses(tmp_path):
    """A directory where the record belongs. Mutation: catch only FileNotFoundError."""
    (tmp_path / "stack" / ".terraform" / "terraform.tfstate").mkdir(parents=True)
    assert _run(tmp_path) == _refused(_unclear("cannot be opened"))


def test_an_empty_stack_refuses(tmp_path):
    """Mutation: drop the empty-STACK check, and the s3 record passes."""
    assert _run(tmp_path, S3, STACK="") == _refused("STACK is empty.", "state-backend")


def test_a_percent_escape_in_the_type_stays_text(tmp_path):
    """The runner turns `%0A` into a line break; the file holds the raw text. Mutation: print the
    refusal without `command_data`."""
    message = f"{STACK}: {_unsupported('a%0Ab')}"
    annotation = f"::error::{message.replace('%', '%25')}\n"
    assert _run(tmp_path, json.dumps(_record("a%0Ab"))) == (1, "", annotation, message, "")


def _tofu(stack, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("TF_")}
    return subprocess.run(
        [str(shutil.which("tofu")), *args, "-input=false", "-no-color"],
        cwd=stack,
        env=env,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _init(tmp_path, config):
    stack = tmp_path / "stack"
    stack.mkdir(exist_ok=True)
    (stack / "main.tf").write_text(config, encoding="utf-8")
    proc = _tofu(stack, "init", "-reconfigure")
    assert proc.returncode == 0, proc.stderr
    return stack


@pytest.mark.skipif(shutil.which("tofu") is None, reason="tofu is not on PATH")
@pytest.mark.parametrize(
    ("config", "reason"),
    [
        ("terraform {}\n", NO_BACKEND),
        ('terraform {\n  backend "local" {}\n}\n', LOCAL),
        ('terraform {\n  backend "inmem" {}\n}\n', INMEM),
    ],
    ids=["none", "local", "inmem"],
)
def test_a_real_init_of_a_backend_that_loses_state_refuses(tmp_path, config, reason):
    """Mutations: read an absent record as accepted (reds `none`); add `inmem` to `ACCEPTED` (reds
    `inmem`)."""
    _init(tmp_path, config)
    assert _run(tmp_path) == _refused(reason)


@pytest.mark.skipif(shutil.which("tofu") is None, reason="tofu is not on PATH")
def test_opentofu_refuses_the_plan_over_a_committed_record(tmp_path):
    """With no backend block, init leaves a committed record in place, so the check passes the
    `s3` it names; OpenTofu's own plan refuses."""
    record = tmp_path / "stack" / ".terraform" / "terraform.tfstate"
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({"version": 3, **_record("s3")}), encoding="utf-8")
    stack = _init(tmp_path, 'resource "terraform_data" "x" {}\n')
    assert _run(tmp_path) == PASSED
    plan = _tofu(stack, "plan")
    assert plan.returncode == 1
    assert 'Unsetting the previously set backend "s3"' in plan.stderr
