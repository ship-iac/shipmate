"""`scripts/hcl-check`: what it prints and writes for each `terramate fmt --check`,
`terramate generate --detailed-exit-code` and `terramate run --dry-run` outcome, and the `detect`
wiring that runs it.

The `fmt-*` and `generate-*` fixtures are raw captures: Terramate 0.17.1 on Windows, in a clone
of `repo-example-stacks`, cwd the clone's root, stdout and stderr redirected to separate files
(no TTY), `<name>.exit` the exit status. Two substitutions make them Linux-shaped, and no other
byte changed: `fmt-two-files.stdout`'s `\\` separators became `/`, and in
`generate-eval-error.stdout` and `fmt-parse-error.stderr` the Windows scratch-clone prefix became
`/home/runner/work/ex/ex`, its `\\` separators `/`. The synthetic cases are built here.

The `generate-deletes` fixture is a raw capture of Terramate 0.17.1 on Linux, redirected the same
way, in a scratch repository whose one stack holds a hand-written `notes.txt`, the name of a
`generate_file` block with `condition = false`, and lacks the `_g.tf` and `_h.tf` of two
`generate_hcl` blocks.

The `run-clean`, `run-env-error` and `run-outdated` fixtures are raw captures of Terramate 0.17.1
running `RUN` in a scratch Git repository, stdout and stderr redirected to separate files (no
TTY), `<name>.exit` the exit status. One substitution: the scratch path became `/tmp/repo`.

Every case but the real-`terramate` one drives `main` through `run_annotated`, with
`subprocess.run` replaced by a double that takes the call the script makes and fails on any other
argv, and compares the whole stderr and the whole `refusal` output against hand-written constants.
The raw-output echo on stderr is pinned whole in two cases, one for the first two commands and
one for the dry run, with the stop-commands token made deterministic, and cut from the rest.
"""

import os
import pathlib
import re
import shutil
import subprocess
import types

import pytest
from _loader import action_steps, action_yaml, github_outputs, load_script, workflow_jobs

hc = load_script("hcl-check")

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
FMT = ("terramate", "fmt", "--check")
GENERATE = ("terramate", "generate", "--detailed-exit-code")
RUN = (
    "terramate",
    "run",
    "--quiet",
    "--log-fmt=json",
    "--disable-safeguards=git-out-of-sync",
    "--dry-run",
    "--",
    "true",
)

FMT_LINE = "not formatted; run terramate fmt"
STALE_LINE = "generated code is stale; run terramate generate"
DELETED_LINE = (
    "generated code is stale; terramate generate deletes this file, so if it is hand-written, "
    "rename it before you run terramate generate"
)
OUTDATED_LINE = (
    "terramate run refuses this file as outdated and terramate generate does not fix it: a "
    "generate_hcl block that does not apply to this stack has the same name; rename one of them"
)
OUTDATED_ONE = (
    "1 file(s) refused by terramate run as outdated; rename them or their generate_hcl block: "
    "s/b/variables.tf"
)
OUTDATED_ONE_FILE = f"::error file=s/b/variables.tf::{OUTDATED_LINE}\n"
OUTDATED_NO_FILE = (
    "terramate run refuses the tree as outdated, which terramate generate does not fix; see the "
    "hcl-check step's log"
)
DRY_RUN_NOTICE = (
    "::notice::terramate run --dry-run failed without reporting an outdated file, so hcl-check "
    "cannot tell whether there is one; see the hcl-check step's log\n"
)
#: The dry run's two marks of an outdated tree, as 0.17.1 prints them.
JSON_MARKER = (
    b'{"level":"error","action":"checkOutdatedGeneratedCode()","filename":"s/b/variables.tf",'
    b'"time":1797976555,"message":"outdated code found"}\n'
)
TEXT_MARKER = (
    b"Error: outdated generated code detected: please run: 'terramate generate' to update "
    b"generated code\n"
)
FMT_TWO = (
    "2 file(s) not formatted; run terramate fmt and commit the result: "
    "stacks/app/globals.tm.hcl, stacks/dns/globals.tm.hcl"
)
STALE_TWO = (
    "2 generated file(s) stale; run terramate generate and commit the result: "
    "stacks/app/_variables.tf, stacks/dns/_variables.tf"
)
FMT_TWO_FILES = (
    f"::error file=stacks/app/globals.tm.hcl::{FMT_LINE}\n"
    f"::error file=stacks/dns/globals.tm.hcl::{FMT_LINE}\n"
)
STALE_TWO_FILES = (
    f"::error file=stacks/app/_variables.tf::{STALE_LINE}\n"
    f"::error file=stacks/dns/_variables.tf::{STALE_LINE}\n"
)
FMT_TWELVE = (
    "12 file(s) not formatted; run terramate fmt and commit the result: f01.hcl, f02.hcl, "
    "f03.hcl, f04.hcl, f05.hcl, f06.hcl, f07.hcl, f08.hcl, f09.hcl, f10.hcl, and 2 more"
)
#: The parse error's two lines as the generic error's detail: each indented two spaces.
PARSE_ERROR = (
    "  Error: unable to parse configuration%0A  > "
    "/home/runner/work/ex/ex/stacks/dns/globals.tm.hcl"
    ":4,9-10: HCL syntax error: loading from /home/runner/work/ex/ex/stacks: loading from "
    "/home/runner/work/ex/ex/stacks/dns: There is no closing brace for this block before the end "
    "of the file. This may be caused by incorrect brace nesting elsewhere in this file."
)
EVAL_ERROR = (
    "terramate generate failed; fix the first error it reports: "
    "/home/runner/work/ex/ex/stacks/root.tm.hcl:34,17-28: evaluating content: generate_hcl "
    '"_variables.tf": partial evaluation failed: /home/runner/work/ex/ex/stacks/root.tm.hcl:'
    '34,23-28: eval expression: This object does not have an attribute named "nope".'
)
MISSING = "[Errno 2] No such file or directory: 'terramate'"
_ECHO = re.compile(r"::group::.*?::endgroup::\n", re.S)


def _capture(name):
    """(exit, stdout bytes, stderr bytes) of fixture capture `name`."""
    rc = int((FIXTURES / f"{name}.exit").read_text(encoding="utf-8"))
    return (
        rc,
        (FIXTURES / f"{name}.stdout").read_bytes(),
        (FIXTURES / f"{name}.stderr").read_bytes(),
    )


def _twelve_unformatted():
    return 1, b"".join(b"f%02d.hcl\n" % i for i in range(1, 13)), b""


def _run(monkeypatch, tmp_path, capsys, fmt, generate, exists=None, dry_run=None):
    """(exit code or None, captured stdout and stderr, `refusal` or None when no output was
    written) of one run; `fmt`, `generate` and `dry_run` are each an (exit, stdout, stderr) answer
    or an exception to raise, `dry_run` by default the clean capture. The dry run must be called
    exactly when `generate` exits 0. `exists` stands in for `isfile`; by default every non-empty
    line of `fmt`'s stdout names a file."""
    if exists is None:
        listed = set() if isinstance(fmt, BaseException) else set(fmt[1].decode().splitlines())
        exists = listed.__contains__
    monkeypatch.setattr(hc, "isfile", exists)
    answers = {FMT: fmt, GENERATE: generate, RUN: dry_run or _capture("run-clean")}
    calls = []

    def run(args, *, capture_output):
        assert capture_output is True
        calls.append(tuple(args))
        if tuple(args) not in answers:
            pytest.fail(f"unexpected argv {args!r}")
        answer = answers[tuple(args)]
        if isinstance(answer, BaseException):
            raise answer
        rc, out, err = answer
        return types.SimpleNamespace(returncode=rc, stdout=out, stderr=err)

    monkeypatch.setattr(hc, "subprocess", types.SimpleNamespace(run=run))
    outputs = tmp_path / "github-output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(outputs))
    try:
        hc.run_annotated(hc.main, refusal_output=True)
        code = None
    except SystemExit as exc:
        code = exc.code
    generated = not isinstance(generate, BaseException) and generate[0] == 0
    assert calls == ([FMT, GENERATE, RUN] if generated else [FMT, GENERATE])
    refusal = github_outputs(outputs)["refusal"] if outputs.exists() else None
    return code, capsys.readouterr(), refusal


def _check(monkeypatch, tmp_path, capsys, fmt, generate, exists=None, dry_run=None):
    """`_run`, keeping stderr alone of the captured output, less the raw-output echo groups that
    `test_each_commands_raw_output_is_echoed_in_a_group_with_workflow_commands_stopped` and
    `test_the_dry_runs_raw_output_is_echoed_in_a_group_of_its_own` pin."""
    code, captured, refusal = _run(monkeypatch, tmp_path, capsys, fmt, generate, exists, dry_run)
    return code, _ECHO.sub("", captured.err), refusal


def _check_dry_run(monkeypatch, tmp_path, capsys, dry_run):
    """`_check` with `fmt` and `generate` clean."""
    clean = _capture("fmt-clean"), _capture("generate-clean")
    return _check(monkeypatch, tmp_path, capsys, *clean, dry_run=dry_run)


def test_two_unformatted_files_each_get_an_annotation_and_one_summary(
    monkeypatch, tmp_path, capsys
):
    """Mutation: return no annotations from `_fmt` -- red."""
    result = _check(
        monkeypatch, tmp_path, capsys, _capture("fmt-two-files"), _capture("generate-clean")
    )
    assert result == (1, FMT_TWO_FILES + f"::error::{FMT_TWO}\n", FMT_TWO)


def test_stale_generated_files_are_named_relative_to_the_repository(monkeypatch, tmp_path, capsys):
    """Mutation: keep the leading `/` of the stack -- red."""
    result = _check(
        monkeypatch, tmp_path, capsys, _capture("fmt-clean"), _capture("generate-stale")
    )
    assert result == (1, STALE_TWO_FILES + f"::error::{STALE_TWO}\n", STALE_TWO)


def test_a_file_generate_deletes_is_named_as_deleted(monkeypatch, tmp_path, capsys):
    """Mutations: give every stale file `_STALE_FILE`; count the files not deleted; drop the
    warning from the summary -- each red."""
    summary = (
        "3 generated file(s) stale; run terramate generate, which deletes 1 of them (rename a "
        "hand-written one first), and commit the result: s/_g.tf, s/_h.tf, s/notes.txt"
    )
    result = _check(
        monkeypatch, tmp_path, capsys, _capture("fmt-clean"), _capture("generate-deletes")
    )
    files = (
        f"::error file=s/_g.tf::{STALE_LINE}\n::error file=s/_h.tf::{STALE_LINE}\n"
        f"::error file=s/notes.txt::{DELETED_LINE}\n"
    )
    assert result == (1, files + f"::error::{summary}\n", summary)


def test_both_failing_run_both_and_the_refusal_is_fmts(monkeypatch, tmp_path, capsys):
    """Mutations: skip `generate` when `fmt` failed; run the dry run although `generate`
    failed -- each red."""
    result = _check(
        monkeypatch, tmp_path, capsys, _capture("fmt-two-files"), _capture("generate-stale")
    )
    assert result == (
        1,
        FMT_TWO_FILES + STALE_TWO_FILES + f"::error::{FMT_TWO}\n::error::{STALE_TWO}\n",
        FMT_TWO,
    )


def test_an_evaluation_error_names_the_first_error_and_no_file(monkeypatch, tmp_path, capsys):
    """Mutation: keep the `error: ` prefix in the reason -- red."""
    result = _check(
        monkeypatch, tmp_path, capsys, _capture("fmt-clean"), _capture("generate-eval-error")
    )
    assert result == (1, f"::error::{EVAL_ERROR}\n", EVAL_ERROR)


def test_a_clean_tree_prints_nothing_and_writes_no_refusal(monkeypatch, tmp_path, capsys):
    """Mutation: drop `main`'s `if errors:` guard -- red."""
    result = _check(
        monkeypatch, tmp_path, capsys, _capture("fmt-clean"), _capture("generate-clean")
    )
    assert result == (None, "", None)


def test_a_path_holding_comma_and_colon_is_escaped_as_a_property(monkeypatch, tmp_path, capsys):
    """Mutation: drop `command_property` for `command_data` in `main` -- red."""
    summary = "1 file(s) not formatted; run terramate fmt and commit the result: s/a,b:c.hcl"
    result = _check(
        monkeypatch, tmp_path, capsys, (1, b"s/a,b:c.hcl\n", b""), _capture("generate-clean")
    )
    assert result == (1, f"::error file=s/a%2Cb%3Ac.hcl::{FMT_LINE}\n::error::{summary}\n", summary)


def test_twelve_unformatted_files_annotate_nine_and_keep_the_summary(monkeypatch, tmp_path, capsys):
    """GitHub keeps 10 error annotations per step. Mutation: remove the annotation budget --
    red."""
    files = "".join(f"::error file=f{i:02d}.hcl::{FMT_LINE}\n" for i in range(1, 10))
    result = _check(
        monkeypatch, tmp_path, capsys, _twelve_unformatted(), _capture("generate-clean")
    )
    assert result == (1, files + f"::error::{FMT_TWELVE}\n", FMT_TWELVE)


def test_twelve_unformatted_and_stale_annotate_eight_of_fmts_and_both_summaries(
    monkeypatch, tmp_path, capsys
):
    """Mutation: remove the annotation budget -- red."""
    files = "".join(f"::error file=f{i:02d}.hcl::{FMT_LINE}\n" for i in range(1, 9))
    result = _check(
        monkeypatch, tmp_path, capsys, _twelve_unformatted(), _capture("generate-stale")
    )
    assert result == (
        1,
        files + f"::error::{FMT_TWELVE}\n::error::{STALE_TWO}\n",
        FMT_TWELVE,
    )


def test_a_root_stack_names_the_file_alone(monkeypatch, tmp_path, capsys):
    """Mutation: keep the leading `/` of the stack -- red."""
    report = b"Code generation report\n\nSuccesses:\n\n- /\n\t[~] _variables.tf\n"
    summary = (
        "1 generated file(s) stale; run terramate generate and commit the result: _variables.tf"
    )
    result = _check(monkeypatch, tmp_path, capsys, _capture("fmt-clean"), (2, report, b""))
    assert result == (
        1,
        f"::error file=_variables.tf::{STALE_LINE}\n::error::{summary}\n",
        summary,
    )


def test_a_parse_error_is_the_generic_error_for_both(monkeypatch, tmp_path, capsys):
    """An `fmt` exit 1 with empty stdout. Mutation: drop the tool's output from the generic
    error -- red."""
    parse = _capture("fmt-parse-error")
    fmt = "terramate fmt exited 1; run it locally to see why"
    generate = "terramate generate exited 1; run it locally to see why"
    result = _check(monkeypatch, tmp_path, capsys, parse, (1, b"", parse[2]))
    assert result == (
        1,
        f"::error::{fmt}%0A{PARSE_ERROR}\n::error::{generate}%0A{PARSE_ERROR}\n",
        f"{fmt} {PARSE_ERROR.replace('%0A  ', ' ').lstrip()}",
    )


def test_a_file_line_before_any_stack_is_the_generic_error(monkeypatch, tmp_path, capsys):
    """Mutation: skip a file line before any stack line instead of failing the parse -- red."""
    report = b"\t[~] _variables.tf\n- /stacks/app\n\t[~] main.tf\n"
    first = "terramate generate exited 2; run it locally to see why"
    result = _check(monkeypatch, tmp_path, capsys, _capture("fmt-clean"), (2, report, b""))
    assert result == (
        1,
        f"::error::{first}%0A  \t[~] _variables.tf%0A  - /stacks/app%0A  \t[~] main.tf\n",
        f"{first} [~] _variables.tf - /stacks/app [~] main.tf",
    )


def test_non_utf8_stderr_is_the_generic_error(monkeypatch, tmp_path, capsys):
    """Mutation: decode stderr with `errors="strict"` -- red, a UnicodeDecodeError traceback."""
    first = "terramate fmt exited 1; run it locally to see why"
    result = _check(
        monkeypatch, tmp_path, capsys, (1, b"", b"Error: \xff bad\n"), _capture("generate-clean")
    )
    assert result == (1, f"::error::{first}%0A  Error: � bad\n", f"{first} Error: � bad")


def test_a_missing_terramate_is_the_generic_error_for_both(monkeypatch, tmp_path, capsys):
    """Mutations: drop the `OSError` handler -- red, a FileNotFoundError traceback; append the
    OS error without the two-space indent -- red."""

    def missing():
        return FileNotFoundError(2, "No such file or directory", "terramate")

    fmt = "terramate fmt did not start; run it locally to see why"
    generate = "terramate generate did not start; run it locally to see why"
    result = _check(monkeypatch, tmp_path, capsys, missing(), missing())
    assert result == (
        1,
        f"::error::{fmt}%0A  {MISSING}\n::error::{generate}%0A  {MISSING}\n",
        f"{fmt} {MISSING}",
    )


def test_generate_exit_1_with_empty_stdout_is_the_generic_error(monkeypatch, tmp_path, capsys):
    """Mutation: take `lines[0]` of the `error:` search -- red, an IndexError traceback."""
    first = "terramate generate exited 1; run it locally to see why"
    result = _check(
        monkeypatch, tmp_path, capsys, _capture("fmt-clean"), (1, b"", b"Error: boom\n")
    )
    assert result == (1, f"::error::{first}%0A  Error: boom\n", f"{first} Error: boom")


def test_generate_exit_2_with_nothing_parsed_still_fails(monkeypatch, tmp_path, capsys):
    """Mutation: return no error when `generate` exits 2 with nothing parsed -- red, exit 0."""
    first = "terramate generate exited 2; run it locally to see why"
    result = _check(
        monkeypatch, tmp_path, capsys, _capture("fmt-clean"), (2, b"something else\n", b"")
    )
    assert result == (1, f"::error::{first}%0A  something else\n", f"{first} something else")


def test_a_detail_line_starting_with_an_error_command_stays_in_one_annotation(
    monkeypatch, tmp_path, capsys
):
    """A tool line starting `::error::` would otherwise start an annotation of its own and spend
    the step's budget. Mutation: append the detail lines without the two-space indent -- red."""
    first = "terramate generate exited 1; run it locally to see why"
    result = _check(monkeypatch, tmp_path, capsys, _capture("fmt-clean"), (1, b"", b"::error::x\n"))
    assert result == (1, f"::error::{first}%0A  ::error::x\n", f"{first} ::error::x")


def test_an_fmt_file_list_with_a_stderr_warning_still_annotates_each_file(
    monkeypatch, tmp_path, capsys
):
    """Real files under the cwd, and the real `isfile`. Mutation: skip reading the file list when
    stderr is not empty -- red, the generic error."""
    monkeypatch.chdir(tmp_path)
    for name in ("stacks/app/globals.tm.hcl", "stacks/dns/globals.tm.hcl"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("", encoding="utf-8")
    rc, out, _ = _capture("fmt-two-files")
    result = _check(
        monkeypatch,
        tmp_path,
        capsys,
        (rc, out, b"Warning: deprecated\n"),
        _capture("generate-clean"),
        exists=os.path.isfile,
    )
    assert result == (1, FMT_TWO_FILES + f"::error::{FMT_TWO}\n", FMT_TWO)


def test_an_fmt_stdout_line_that_is_not_a_file_is_the_generic_error(monkeypatch, tmp_path, capsys):
    """Mutation: drop the `isfile` test from `_fmt` -- red, `not a file` annotated."""
    first = "terramate fmt exited 1; run it locally to see why"
    out = b"stacks/app/globals.tm.hcl\nnot a file\n"
    result = _check(
        monkeypatch,
        tmp_path,
        capsys,
        (1, out, b""),
        _capture("generate-clean"),
        exists=lambda p: p == "stacks/app/globals.tm.hcl",
    )
    assert result == (
        1,
        f"::error::{first}%0A  stacks/app/globals.tm.hcl%0A  not a file\n",
        f"{first} stacks/app/globals.tm.hcl not a file",
    )


def test_an_outdated_file_generate_calls_current_refuses(monkeypatch, tmp_path, capsys):
    """Mutation: return `(None, [])` from `_outdated` always -- red, exit None."""
    result = _check_dry_run(monkeypatch, tmp_path, capsys, _capture("run-outdated"))
    assert result == (1, OUTDATED_ONE_FILE + f"::error::{OUTDATED_ONE}\n", OUTDATED_ONE)


def test_a_dry_run_failing_on_run_env_passes(monkeypatch, tmp_path, capsys):
    """`detect` has no cell variables, so a `run.env` reading one fails the dry run on a clean
    tree. Mutations: return None from `_outdated` when no marker is found -- red, the generic
    error; drop the notice -- red."""
    result = _check_dry_run(monkeypatch, tmp_path, capsys, _capture("run-env-error"))
    assert result == (None, DRY_RUN_NOTICE, None)


def test_a_marker_after_another_error_refuses(monkeypatch, tmp_path, capsys):
    """Mutation: stop reading at the first line that is no marker -- red, exit None."""
    err = _capture("run-env-error")[2] + JSON_MARKER
    result = _check_dry_run(monkeypatch, tmp_path, capsys, (1, b"", err))
    assert result == (1, OUTDATED_ONE_FILE + f"::error::{OUTDATED_ONE}\n", OUTDATED_ONE)


def test_a_line_break_in_an_outdated_files_name_starts_no_second_error(
    monkeypatch, tmp_path, capsys
):
    """Mutation: drop `one_line` from the summary -- red, a second summary."""
    err = b'{"filename":"s/a\\n::error::x","message":"outdated code found"}\n'
    summary = (
        "1 file(s) refused by terramate run as outdated; rename them or their generate_hcl "
        "block: s/a | ::error::x"
    )
    result = _check_dry_run(monkeypatch, tmp_path, capsys, (1, b"", err))
    assert result == (
        1,
        f"::error file=s/a%0A%3A%3Aerror%3A%3Ax::{OUTDATED_LINE}\n::error::{summary}\n",
        summary,
    )


def test_a_raw_line_separator_in_an_outdated_files_name_keeps_the_name(
    monkeypatch, tmp_path, capsys
):
    """Mutation: split stderr with `splitlines` -- red, no file named."""
    err = '{"filename":"s/a\u2028b.tf","message":"outdated code found"}\n'.encode()
    summary = (
        "1 file(s) refused by terramate run as outdated; rename them or their generate_hcl "
        "block: s/a | b.tf"
    )
    result = _check_dry_run(monkeypatch, tmp_path, capsys, (1, b"", err + TEXT_MARKER))
    assert result == (
        1,
        f"::error file=s/a\u2028b.tf::{OUTDATED_LINE}\n::error::{summary}\n",
        summary,
    )


def test_the_json_marker_alone_refuses_naming_the_file(monkeypatch, tmp_path, capsys):
    """Mutations: require both markers; drop the JSON marker -- each red, exit None."""
    result = _check_dry_run(monkeypatch, tmp_path, capsys, (1, b"", JSON_MARKER))
    assert result == (1, OUTDATED_ONE_FILE + f"::error::{OUTDATED_ONE}\n", OUTDATED_ONE)


def test_the_text_marker_alone_refuses_naming_no_file(monkeypatch, tmp_path, capsys):
    """Mutations: require both markers; drop the text marker -- each red, exit None."""
    result = _check_dry_run(monkeypatch, tmp_path, capsys, (1, b"", TEXT_MARKER))
    assert result == (1, f"::error::{OUTDATED_NO_FILE}\n", OUTDATED_NO_FILE)


@pytest.mark.parametrize(
    "line",
    [b"{", b"[]", b"5", b'"outdated code found"', b'{"filename":"s/a.tf","message":"other"}'],
)
def test_a_line_that_is_no_marker_passes(monkeypatch, tmp_path, capsys, line):
    """Mutations: parse with `json.loads` unguarded -- red on `{`; drop the object test -- red on
    `[]`, `5` and the string; drop the `message` test -- red on the object; drop the
    notice -- red on each."""
    result = _check_dry_run(monkeypatch, tmp_path, capsys, (1, b"", line + b"\n"))
    assert result == (None, DRY_RUN_NOTICE, None)


@pytest.mark.parametrize("line", [b"1" * 5000, b"[" * 200_000], ids=["digits", "nesting"])
def test_a_line_python_refuses_to_parse_hides_no_marker(monkeypatch, tmp_path, capsys, line):
    """Mutation: catch `json.JSONDecodeError` alone in `_shipmate.json_or_none` -- red on both, a
    traceback."""
    err = line + b"\n" + JSON_MARKER
    result = _check_dry_run(monkeypatch, tmp_path, capsys, (1, b"", err))
    assert result == (1, OUTDATED_ONE_FILE + f"::error::{OUTDATED_ONE}\n", OUTDATED_ONE)


def test_markers_on_stdout_refuse_nothing(monkeypatch, tmp_path, capsys):
    """Mutation: read stdout and stderr -- red."""
    result = _check_dry_run(monkeypatch, tmp_path, capsys, (1, JSON_MARKER + TEXT_MARKER, b""))
    assert result == (None, DRY_RUN_NOTICE, None)


@pytest.mark.parametrize("filename", [b"", b'"filename":"",', b'"filename":5,'])
def test_a_marker_without_a_file_name_refuses_naming_no_file(
    monkeypatch, tmp_path, capsys, filename
):
    """Mutation: drop the `filename` type and emptiness test -- red."""
    err = b"{" + filename + b'"message":"outdated code found"}\n'
    result = _check_dry_run(monkeypatch, tmp_path, capsys, (1, b"", err))
    assert result == (1, f"::error::{OUTDATED_NO_FILE}\n", OUTDATED_NO_FILE)


def test_a_dry_run_that_exits_0_passes_whatever_it_prints(monkeypatch, tmp_path, capsys):
    """Mutation: read the output before the exit status -- red."""
    result = _check_dry_run(monkeypatch, tmp_path, capsys, (0, b"", JSON_MARKER + TEXT_MARKER))
    assert result == (None, "", None)


def test_an_outdated_file_is_reported_beside_an_unformatted_one(monkeypatch, tmp_path, capsys):
    """Mutation: skip the dry run when `fmt` failed -- red."""
    result = _check(
        monkeypatch,
        tmp_path,
        capsys,
        _capture("fmt-two-files"),
        _capture("generate-clean"),
        dry_run=_capture("run-outdated"),
    )
    assert result == (
        1,
        FMT_TWO_FILES + OUTDATED_ONE_FILE + f"::error::{FMT_TWO}\n::error::{OUTDATED_ONE}\n",
        FMT_TWO,
    )


def test_a_dry_run_that_does_not_start_refuses(monkeypatch, tmp_path, capsys):
    """Mutation: return `(None, [])` for an `OSError` -- red."""
    first = "terramate run did not start; run it locally to see why"
    missing = FileNotFoundError(2, "No such file or directory", "terramate")
    result = _check_dry_run(monkeypatch, tmp_path, capsys, missing)
    assert result == (1, f"::error::{first}%0A  {MISSING}\n", f"{first} {MISSING}")


def test_twelve_outdated_files_annotate_nine_and_the_summary_names_ten(
    monkeypatch, tmp_path, capsys
):
    """Mutation: remove the annotation budget -- red."""
    err = b"".join(
        b'{"filename":"f%02d.tf","message":"outdated code found"}\n' % i for i in range(1, 13)
    )
    files = "".join(f"::error file=f{i:02d}.tf::{OUTDATED_LINE}\n" for i in range(1, 10))
    summary = (
        "12 file(s) refused by terramate run as outdated; rename them or their generate_hcl "
        "block: f01.tf, f02.tf, f03.tf, f04.tf, f05.tf, f06.tf, f07.tf, f08.tf, f09.tf, f10.tf, "
        "and 2 more"
    )
    result = _check_dry_run(monkeypatch, tmp_path, capsys, (1, b"", err + TEXT_MARKER))
    assert result == (1, files + f"::error::{summary}\n", summary)


def test_each_commands_raw_output_is_echoed_in_a_group_with_workflow_commands_stopped(
    monkeypatch, tmp_path, capsys
):
    """A file name is branch-controlled, so the echo must not run a workflow command it holds,
    and the runner reads stdout and stderr apart, so the echo shares the annotations' stream and
    closes before them. Mutations: drop the `::stop-commands::` line or its resume line; drop
    `err` from the echo; drop `::endgroup::`; write the echo to stdout -- each red."""
    monkeypatch.setattr("_shipmate._stop_token", lambda: "tok16")
    report = b"- /stacks/app\n\t[~] ::warning::x.tf"
    code, captured, _ = _run(
        monkeypatch, tmp_path, capsys, (1, b"::warning::a.hcl\n", b""), (2, report, b"warn\n")
    )
    assert code == 1
    assert captured.out == ""
    assert captured.err == (
        "::group::terramate fmt --check\n"
        "::stop-commands::tok16\n"
        "::warning::a.hcl\n"
        "::tok16::\n"
        "::endgroup::\n"
        "::group::terramate generate --detailed-exit-code\n"
        "::stop-commands::tok16\n"
        "- /stacks/app\n"
        "\t[~] ::warning::x.tf\n"
        "warn\n"
        "::tok16::\n"
        "::endgroup::\n"
        f"::error file=%3A%3Awarning%3A%3Aa.hcl::{FMT_LINE}\n"
        f"::error file=stacks/app/%3A%3Awarning%3A%3Ax.tf::{STALE_LINE}\n"
        "::error::1 file(s) not formatted; run terramate fmt and commit the result: "
        "::warning::a.hcl\n"
        "::error::1 generated file(s) stale; run terramate generate and commit the result: "
        "stacks/app/::warning::x.tf\n"
    )


def test_the_dry_runs_raw_output_is_echoed_in_a_group_of_its_own(monkeypatch, tmp_path, capsys):
    """A dry run that fails without a marker passes, and its notice points at the echo above it.
    Mutation: skip `_echo` for `RUN` -- red."""
    monkeypatch.setattr("_shipmate._stop_token", lambda: "tok16")
    code, captured, _ = _run(
        monkeypatch,
        tmp_path,
        capsys,
        (0, b"", b""),
        (0, b"", b""),
        dry_run=(1, b"", b"::warning::x\n"),
    )
    assert code is None
    assert captured.out == ""
    assert captured.err == (
        "::group::terramate fmt --check\n"
        "::stop-commands::tok16\n"
        "::tok16::\n"
        "::endgroup::\n"
        "::group::terramate generate --detailed-exit-code\n"
        "::stop-commands::tok16\n"
        "::tok16::\n"
        "::endgroup::\n"
        "::group::terramate run --quiet --log-fmt=json --disable-safeguards=git-out-of-sync "
        "--dry-run -- true\n"
        "::stop-commands::tok16\n"
        "::warning::x\n"
        "::tok16::\n"
        "::endgroup::\n" + DRY_RUN_NOTICE
    )


@pytest.mark.skipif(shutil.which("terramate") is None, reason="terramate not installed")
def test_real_terramate_refuses_a_hand_written_file_named_like_a_generate_block(
    tmp_path, monkeypatch, capsys, git_env
):
    """Stack `b` holds a `variables.tf` nobody generated, and the inherited `generate_hcl
    "variables.tf"` has a false condition there: `generate` calls the tree current and `run`
    refuses it, before it evaluates the `run.env` that reads an unset variable. Without the file
    the same tree passes, with the notice that `run.env` failed the dry run. A failure on
    a new Terramate means its outdated-code message or its verdict on this tree changed
    (`docs/releasing.md` §Bump Terramate or OpenTofu).

    Mutation: misspell both markers in the script -- red, exit None."""
    repo = tmp_path / "repo"
    monkeypatch.delenv("SHIPMATE_TEST_UNSET", raising=False)
    for path, text in {
        "terramate.tm.hcl": (
            "terramate {\n"
            "  config {\n"
            "    run {\n"
            "      env {\n"
            "        X = env.SHIPMATE_TEST_UNSET\n"
            "      }\n"
            "    }\n"
            "  }\n"
            "}\n"
        ),
        "stacks/gen.tm.hcl": (
            'generate_hcl "variables.tf" {\n'
            '  condition = terramate.stack.name == "a"\n'
            "  content {\n"
            '    variable "x" {}\n'
            "  }\n"
            "}\n"
        ),
        "stacks/a/stack.tm.hcl": 'stack {\n  name = "a"\n}\n',
        "stacks/b/stack.tm.hcl": 'stack {\n  name = "b"\n}\n',
        "stacks/c/stack.tm.hcl": 'stack {\n  name = "c"\n}\n',
        "stacks/b/variables.tf": 'variable "y" {}\n',
    }.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_bytes(text.encode())
    monkeypatch.chdir(repo)
    outputs = tmp_path / "github-output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(outputs))

    def call(*argv):
        subprocess.run(argv, check=True, capture_output=True)

    def commit():
        call("git", "add", "-A")
        call("git", "commit", "-q", "-m", "tree")

    call("git", "init", "-q", "-b", "main")
    call("terramate", "generate")
    commit()
    call(*GENERATE)
    with pytest.raises(SystemExit) as excinfo:
        hc.run_annotated(hc.main, refusal_output=True)
    summary = (
        "1 file(s) refused by terramate run as outdated; rename them or their generate_hcl "
        "block: stacks/b/variables.tf"
    )
    assert excinfo.value.code == 1
    assert _ECHO.sub("", capsys.readouterr().err) == (
        f"::error file=stacks/b/variables.tf::{OUTDATED_LINE}\n::error::{summary}\n"
    )
    assert github_outputs(outputs)["refusal"] == summary

    (repo / "stacks/b/variables.tf").unlink()
    commit()
    hc.run_annotated(hc.main, refusal_output=True)
    assert _ECHO.sub("", capsys.readouterr().err) == DRY_RUN_NOTICE


#: `detect`'s whole step list. `pr-facts` refuses a fork head before the checkout. `checks` has
#: no `if:`: it runs only when `matrix`, which also refuses a fork, succeeded. PyYAML gives the
#: int 0 for `fetch-depth`.
DETECT_STEPS = [
    {"id": "facts", "uses": "$/actions/pr-facts", "with": {"refuse-fork": "true"}},
    {
        "uses": "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
        "with": {
            "ref": "${{ steps.facts.outputs.head-sha }}",
            "fetch-depth": 0,
            "filter": "blob:none",
        },
    },
    {
        "id": "setup",
        "uses": "$/actions/setup",
        "with": {"tofu": "false", "resolve": "true"},
    },
    {
        "id": "matrix",
        "uses": "$/actions/build-matrix",
        "with": {
            "base-ref": "${{ steps.facts.outputs.base-ref }}",
            "head-repo": "${{ steps.facts.outputs.head-repo }}",
            "head-sha": "${{ steps.facts.outputs.head-sha }}",
            "head-ref": "${{ steps.facts.outputs.head-ref }}",
            "github-vars": "${{ toJSON(vars) }}",
            "tools": "${{ steps.setup.outputs.tools }}",
        },
    },
    {"id": "checks", "uses": "$/actions/hcl-check"},
]


def test_detect_runs_hcl_check_after_build_matrix():
    """Mutations: swap `matrix` and `checks`; restore `plan.yml`'s `fmt check` step; add
    `if: always()` to `checks`; set setup's `tofu` to "true"; drop setup's `resolve`; drop
    build-matrix's `tools`; move the `pr-facts` step after the checkout (a fork head is checked
    out before it is refused); drop its `refuse-fork` -- each red."""
    assert workflow_jobs("plan.yml")["detect"]["steps"] == DETECT_STEPS


def test_the_action_runs_the_script_and_outputs_its_refusal():
    """Mutation: point the action's `refusal` output at `steps.build` -- red."""
    assert action_steps("hcl-check") == [
        {
            "name": "Check formatting and generated code",
            "id": "check",
            "shell": "bash",
            "run": 'python3 "$GITHUB_ACTION_PATH/../../scripts/hcl-check"',
        }
    ]
    outputs = action_yaml("hcl-check")["outputs"]
    assert {k: v["value"] for k, v in outputs.items()} == {
        "refusal": "${{ steps.check.outputs.refusal }}"
    }
