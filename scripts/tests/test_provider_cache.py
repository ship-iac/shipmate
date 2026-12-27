"""The provider plugin cache is restored per stack from a committed lock file and saved by drift
cells and by the post-merge run's `warm` legs.

`actions/cell-init` holds the restore and the `tofu init` every plan, drift and apply cell runs, and
each cell calls it as one step with `id: init`. It restores the entry keyed on the provider
addresses and versions in the stack's own `.terraform.lock.hcl` (`scripts/provider-cache-key`),
exact match: a `restore-keys` prefix would hand one stack another stack's partial provider set. The
entry name comes whole from that one script at every site, so a prefix change is one edit there.
`drift-cell` saves; plan and apply cells never do, since pull-request code runs in both. The save
runs only after a restore that missed and an `init` that left at least one file in the cache, and it
reuses the restore step's key, computed before `init -reconfigure` can rewrite the committed lock: a
key computed after it could name a lock no restore reads. The cells read both through `cell-init`'s
outputs. `warm` (`actions/warm`) runs the script itself and initializes through `cell-init` with
`backend: "false"`, which skips the backend check. When `init` fails installing a provider after a
restore that hit, `cell-init` names the restored entry in one `::error::`, so a corrupt entry can be
deleted by key; any other init failure (a backend or credentials) gets no cache remedy.

Threat model: accidental regression of an engine file that is SHA-pinned and reviewed, such as a
save added to another cell, a dropped guard or a widened key. Each value is compared whole against a
hand-written constant.

Mutations that red this module: `!= 'true'` to `== 'true'` in the check step's `if:`; the
`cache-hit` clause dropped from `drift-cell`'s check; drift's check `if:` reverted to
`steps.provider-cache.outcome == 'success'`; the save's key
rebuilt from the key step's digest; the restore's key rebuilt in YAML as `tofu-providers-v2-${{
runner.os }}-${{ runner.arch }}-<digest>`; `-backend=false` dropped from cell-init's no-backend
init; the `if:` dropped from `Refuse a backend that loses state`; a `Save provider cache` step added
to `apply-cell`;
`-type f` dropped from the check's `find`; `restore-keys` added to the restore; `STACK` dropped from
the key step's `env:`; `actions/cache/save` of the cache directory added to another action; the
combined `actions/cache` action used anywhere; `failure() &&`, `steps.init.outcome == 'failure'` or
the `cache-hit` clause dropped from the annotation's `if:`; the `cache-primary-key` output deleted,
`cache-hit` mapped to `steps.provider-cache-key`, `init-outcome` mapped to
`steps.provider-cache.outcome`, or `backend-outcome` mapped to `steps.init.outcome`; one cell's call
step `id` changed to `cell-init`, or a second input passed to it.
"""

import os
import pathlib

import pytest
from _loader import (
    ACTIONS,
    WORKFLOWS,
    action_yaml,
    bash_only,
    local_action,
    run_step,
    step_by,
    workflow_yaml,
    write_python3_shim,
)

_INIT_ACTION = "cell-init"
FIXTURES = pathlib.Path(__file__).parent / "fixtures"

_KEY_STEP = {
    "name": "Provider cache key",
    "id": "provider-cache-key",
    "shell": "bash",
    "env": {"STACK": "${{ inputs.stack }}"},
    "run": 'python3 "$GITHUB_ACTION_PATH/../../scripts/provider-cache-key"',
}

_RESTORE = {
    "name": "Restore provider cache",
    "id": "provider-cache",
    "if": "${{ steps.provider-cache-key.outputs.entry != '' }}",
    "uses": "actions/cache/restore",
    "with": {
        "path": "${{ env.TF_PLUGIN_CACHE_DIR }}",
        "key": "${{ steps.provider-cache-key.outputs.entry }}",
    },
}

_INIT_STEP = {
    "name": "Initialize the stack",
    "id": "init",
    "shell": "bash",
    "env": {"STACK": "${{ inputs.stack }}", "BACKEND": "${{ inputs.backend }}"},
    "run": "set -euo pipefail\n"
    "flags=(-input=false -reconfigure)\n"
    '[ "$BACKEND" != false ] || flags+=(-backend=false)\n'
    "set +e\n"
    "terramate run --quiet --disable-safeguards=git-out-of-sync --no-recursive -C "
    '"$STACK" -- tofu init "${flags[@]}" 2>&1 | tee "$RUNNER_TEMP/init.txt"\n'
    "status=${PIPESTATUS[0]}\n"
    "# Once the backend lists several workspaces, OpenTofu refuses init for a missing one.\n"
    "# Create only the name the engine set: one from `run.env` is not in this shell.\n"
    'if [ "$status" -ne 0 ] && grep -qF "Currently selected workspace '
    '\\"${TF_WORKSPACE:-}\\" does not exist" "$RUNNER_TEMP/init.txt"; then\n'
    '  echo "Creating workspace $TF_WORKSPACE."\n'
    "  # May fail on a module path that reads terraform.workspace; the backend is ready by then.\n"
    "  terramate run --quiet --disable-safeguards=git-out-of-sync --no-recursive -C "
    '"$STACK" -- env -u TF_WORKSPACE tofu init "${flags[@]}"\n'
    "  terramate run --quiet --disable-safeguards=git-out-of-sync --no-recursive -C "
    '"$STACK" -- env -u TF_WORKSPACE tofu workspace select -or-create "$TF_WORKSPACE" 2>&1 '
    '| tee "$RUNNER_TEMP/init.txt"\n'
    "  status=${PIPESTATUS[0]}\n"
    '  if [ "$status" -eq 0 ]; then\n'
    "    terramate run --quiet --disable-safeguards=git-out-of-sync --no-recursive -C "
    '"$STACK" -- tofu init "${flags[@]}" 2>&1 | tee "$RUNNER_TEMP/init.txt"\n'
    "    status=${PIPESTATUS[0]}\n"
    "  fi\n"
    "fi\n"
    "set -e\n"
    '[ "$status" -eq 0 ] || python3 "$GITHUB_ACTION_PATH/../../scripts/tofu-error" '
    '< "$RUNNER_TEMP/init.txt" || true\n'
    'exit "$status"\n',
}

#: What each cell reads back. `init-outcome` is init's own outcome, not the composite's: a failed
#: key or restore step skips init, and apply-cell-summary must not call that a failed init.
#: `backend-outcome` is the backend check's own: apply-cell-summary names a refused backend by it,
#: so any other mapping would blame another step.
_OUTPUTS = {
    "cache-hit": "${{ steps.provider-cache.outputs.cache-hit }}",
    "cache-primary-key": "${{ steps.provider-cache.outputs.cache-primary-key }}",
    "init-outcome": "${{ steps.init.outcome }}",
    "backend-outcome": "${{ steps.backend.outcome }}",
}

#: The one step each cell runs in place of the ones `cell-init` holds. Every
#: `steps.init.outputs.*` read in the cell resolves through its `id`.
_CALL = {
    "name": "Initialize the stack",
    "id": "init",
    "uses": local_action(_INIT_ACTION),
    "with": {"stack": "${{ inputs.stack }}"},
}

#: Inside `terramate run`, as init is, so the record is read with the TF_DATA_DIR OpenTofu saw. No
#: status function, so a failed init skips it, and no `continue-on-error`, so a refusal fails the
#: cell.
_BACKEND = {
    "name": "Refuse a backend that loses state",
    "id": "backend",
    "if": "${{ inputs.backend != 'false' }}",
    "shell": "bash",
    "env": {"STACK": "${{ inputs.stack }}"},
    "run": (
        "terramate run --quiet --disable-safeguards=git-out-of-sync --no-recursive -C "
        '"$STACK" -- python3 "$GITHUB_ACTION_PATH/../../scripts/state-backend"'
    ),
}

_CELLS = ["apply-cell", "drift-cell", "plan-cell"]

_CHECK = {
    "name": "Check the provider cache",
    "id": "provider-cache-files",
    "if": "${{ steps.init.outputs.cache-primary-key != '' && "
    "steps.init.outputs.cache-hit != 'true' }}",
    "shell": "bash",
}

_SAVE = {
    "name": "Save provider cache",
    "if": "${{ steps.provider-cache-files.outputs.populated == 'true' }}",
    "uses": "actions/cache/save",
    "with": {
        "path": "${{ env.TF_PLUGIN_CACHE_DIR }}",
        "key": "${{ steps.init.outputs.cache-primary-key }}",
    },
}


def _without_ref(step):
    """``step`` with its ``uses:`` cut to the action path: the ref is a pin bumped on its own
    schedule."""
    return {**step, "uses": step["uses"].split("@")[0]}


def test_the_key_is_computed_from_the_stacks_own_lock_file():
    """Mutation: drop `STACK` from the key step's `env:`."""
    assert step_by(_INIT_ACTION, name="Provider cache key") == _KEY_STEP


def test_the_restore_is_keyed_on_the_stacks_own_lock_file():
    """Mutation: add `restore-keys: tofu-providers-v2-` to the restore."""
    assert _without_ref(step_by(_INIT_ACTION, name="Restore provider cache")) == _RESTORE


def test_init_runs_unconditionally_under_the_id_the_outputs_read():
    """Mutations: drop `-reconfigure` from the init; drop `-backend=false` from the no-backend
    init."""
    assert step_by(_INIT_ACTION, name="Initialize the stack") == _INIT_STEP


def test_the_backend_is_checked_inside_terramate_run_unless_init_used_none():
    """Mutations: run `python3 .../scripts/state-backend` bare, outside `terramate run`; drop the
    `if:`; add `continue-on-error: true`; add another name to the `env:`."""
    assert step_by(_INIT_ACTION, name="Refuse a backend that loses state") == _BACKEND


def test_cell_init_takes_the_stack_and_the_backend_switch():
    """A cell passes only `stack`, so `backend`'s default is what checks its backend.
    Mutations: `default: "false"` on `backend`; add a `slug` input."""
    inputs = action_yaml(_INIT_ACTION)["inputs"]
    assert {
        name: {k: v for k, v in spec.items() if k != "description"} for name, spec in inputs.items()
    } == {"stack": {"required": True}, "backend": {"required": False, "default": "true"}}


def test_cell_init_exposes_the_restore_key_and_inits_own_outcome():
    """Mutations: delete the `cache-primary-key` output; map `cache-hit` to
    `steps.provider-cache-key`; map `init-outcome` to `steps.provider-cache.outcome`; map
    `backend-outcome` to `steps.init.outcome`."""
    outputs = action_yaml(_INIT_ACTION)["outputs"]
    assert {name: spec["value"] for name, spec in outputs.items()} == _OUTPUTS


@pytest.mark.parametrize("cell", _CELLS)
def test_each_cell_initializes_through_cell_init_under_id_init(cell):
    """Mutations: change one cell's call `id` to `cell-init`; pass
    `backend: "false"`."""
    assert step_by(cell, name="Initialize the stack") == _CALL


def test_drift_checks_the_cache_only_after_a_restore_that_missed():
    step = step_by("drift-cell", name="Check the provider cache")
    assert {k: v for k, v in step.items() if k != "run"} == _CHECK


def test_drift_saves_only_a_populated_cache_under_the_restore_key():
    assert _without_ref(step_by("drift-cell", name="Save provider cache")) == _SAVE


def _uses_steps(node):
    """Every mapping carrying a `uses:` anywhere in a parsed YAML document."""
    if isinstance(node, dict):
        if isinstance(node.get("uses"), str):
            yield node
        for value in node.values():
            yield from _uses_steps(value)
    elif isinstance(node, list):
        for item in node:
            yield from _uses_steps(item)


def _engine_tree():
    docs = {p.parent.name: action_yaml(p) for p in sorted(ACTIONS.glob("*/action.yml"))}
    docs |= {p.name: workflow_yaml(p) for p in sorted(WORKFLOWS.glob("*.yml"))}
    assert len(docs) > 20, f"expected the whole engine tree, found {len(docs)} files"
    return docs


def test_every_cache_save_is_pinned_by_file_and_path():
    """Every `actions/cache/save` in the engine, by file and path: drift's and warm's provider
    saves, setup's Terramate and OpenTofu release saves, and the state save. Mutations: a save step
    with `path: ${{ runner.temp }}/.tofu-plugin-cache` added to `plan-cell`; warm's save `path:`
    spelled `${{ runner.temp }}/.tofu-plugin-cache`; re-add apply-cell's provider save."""
    saves = sorted(
        (name, (step.get("with") or {}).get("path"))
        for name, doc in _engine_tree().items()
        for step in _uses_steps(doc)
        if step["uses"].split("@")[0] == "actions/cache/save"
    )
    assert saves == [
        ("drift-cell", "${{ env.TF_PLUGIN_CACHE_DIR }}"),
        ("setup", "${{ runner.temp }}/terramate-release"),
        ("setup", "${{ runner.temp }}/tofu-release"),
        ("state", "${{ inputs.path }}"),
        ("warm", "${{ env.TF_PLUGIN_CACHE_DIR }}"),
    ]


_ENTRY = "${{ steps.provider-cache-key.outputs.entry }}"
_RESTORED = "${{ steps.init.outputs.cache-primary-key }}"


def test_every_provider_cache_site_takes_its_name_from_the_one_builder():
    """Every `actions/cache` step on the provider cache directory, by file, step and key, and
    every step running `scripts/provider-cache-key`. Each key is that script's `entry` output, read
    directly or through `cell-init`'s `cache-primary-key` (the restore's own key), and no key in
    the engine spells the `tofu-providers-v2-` prefix. Mutations: restore cell-init's key as
    `tofu-providers-v2-${{ runner.os }}-${{ runner.arch }}-${{
    steps.provider-cache-key.outputs.digest }}`; key warm's save on
    `${{ steps.init.outputs.cache-primary-key }}`."""
    sites = sorted(
        (name, step.get("name"), (step.get("with") or {}).get("key"))
        for name, doc in _engine_tree().items()
        for step in _uses_steps(doc)
        if step["uses"].split("@")[0].startswith("actions/cache/")
        and (step.get("with") or {}).get("path") == "${{ env.TF_PLUGIN_CACHE_DIR }}"
    )
    assert sites == [
        ("cell-init", "Restore provider cache", _ENTRY),
        ("drift-cell", "Save provider cache", _RESTORED),
        ("warm", "Look up the provider cache entry", _ENTRY),
        ("warm", "Look up the saved entry", _ENTRY),
        ("warm", "Look up the saved entry, try 2", _ENTRY),
        ("warm", "Save provider cache", _ENTRY),
    ]
    builders = sorted(
        path.parent.name
        for path in ACTIONS.glob("*/action.yml")
        for step in action_yaml(path)["runs"]["steps"]
        if "scripts/provider-cache-key" in step.get("run", "")
    )
    assert builders == ["cell-init", "warm"]
    assert step_by("warm", name="Provider cache key") == _KEY_STEP
    spelled = [
        name
        for name, doc in _engine_tree().items()
        for step in _uses_steps(doc)
        if "tofu-providers" in str((step.get("with") or {}).get("key", ""))
    ]
    assert spelled == []


def test_nothing_uses_the_combined_restore_and_save_action():
    # `actions/cache` saves in its post step on every job it restores in, detect jobs included.
    users = {
        name
        for name, doc in _engine_tree().items()
        for step in _uses_steps(doc)
        if step["uses"].split("@")[0] == "actions/cache"
    }
    assert users == set()


def _run_check(tmp_path, populate):
    cache = tmp_path / "cache"
    cache.mkdir()
    populate(cache)
    out = tmp_path / "github_output"
    out.write_text("", encoding="utf-8")
    env = {
        **os.environ,
        "TF_PLUGIN_CACHE_DIR": cache.as_posix(),
        "GITHUB_OUTPUT": out.as_posix(),
    }
    body = step_by("drift-cell", name="Check the provider cache")["run"]
    r = run_step(tmp_path, body, env)
    assert r.returncode == 0, f"stdout={r.stdout!r} stderr={r.stderr!r}"
    return out.read_text(encoding="utf-8")


def _nested_file(cache):
    leaf = cache / "registry.opentofu.org" / "hashicorp" / "null" / "3.2.4" / "linux_amd64"
    leaf.mkdir(parents=True)
    (leaf / "terraform-provider-null").write_bytes(b"\x7fELF")


@bash_only
@pytest.mark.parametrize(
    "populate",
    [lambda cache: None, lambda cache: (cache / "registry.opentofu.org").mkdir()],
    ids=["empty", "empty-subdirectory"],
)
def test_an_empty_cache_is_not_reported_populated(tmp_path, populate):
    assert _run_check(tmp_path, populate) == ""


@bash_only
def test_a_cache_holding_a_nested_file_is_reported_populated(tmp_path):
    assert _run_check(tmp_path, _nested_file) == "populated=true\n"


_ANNOTATE_IF = (
    "${{ failure() && steps.init.outcome == 'failure' && "
    "steps.provider-cache.outputs.cache-hit == 'true' }}"
)


def test_the_entry_is_named_only_when_init_fails_after_a_hit():
    """Mutation: drop `failure() &&` from the annotation's `if:`."""
    step = step_by(_INIT_ACTION, name="Name the restored provider cache entry")
    assert {k: v for k, v in step.items() if k != "run"} == {
        "name": "Name the restored provider cache entry",
        "if": _ANNOTATE_IF,
        "shell": "bash",
        "env": {"KEY": "${{ steps.provider-cache.outputs.cache-primary-key }}"},
    }


@bash_only
@pytest.mark.parametrize(
    ("fixture", "expected"),
    [
        (
            "init_error_cache_mismatch_ansi.txt",
            (
                "::error::OpenTofu's init failed after restoring provider cache entry "
                "tofu-providers-Linux-X64-abc123. If the log above says a cached package does not "
                "match the content of the downloaded package, delete the entry with gh cache "
                "delete tofu-providers-Linux-X64-abc123 --repo o/r and re-run.\n"
            ),
        ),
        ("init_error_backend_ansi.txt", ""),
    ],
    ids=["cache-mismatch", "backend"],
)
def test_the_annotation_names_the_key_only_for_a_provider_install_failure(
    tmp_path, fixture, expected
):
    """The step body runs `tofu-error cache-entry` over init's teed output: a backend failure
    after a cache hit gets no cache remedy. Mutation: restore the unconditional `echo` of the
    annotation (reds `backend`)."""
    body = step_by(_INIT_ACTION, name="Name the restored provider cache entry")["run"]
    runner_temp = tmp_path / "rt"
    runner_temp.mkdir()
    (runner_temp / "init.txt").write_bytes((FIXTURES / fixture).read_bytes())
    # Git Bash's `python3` on Windows is the Store alias: it would red the cache case and pass
    # the empty one vacuously.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_python3_shim(bin_dir)
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "KEY": "tofu-providers-Linux-X64-abc123",
        "GITHUB_REPOSITORY": "o/r",
        "GITHUB_ACTION_PATH": str(ACTIONS / _INIT_ACTION),
        "RUNNER_TEMP": str(runner_temp),
    }
    r = run_step(tmp_path, body, env)
    assert r.returncode == 0, f"stdout={r.stdout!r} stderr={r.stderr!r}"
    assert r.stdout == expected


@bash_only
@pytest.mark.parametrize(
    ("backend", "flags"),
    [("false", "-input=false -reconfigure -backend=false"), ("true", "-input=false -reconfigure")],
)
def test_the_init_passes_the_backend_flag_and_keeps_tofus_exit_status(tmp_path, backend, flags):
    """The init's exit is tofu's, not `tee`'s, with and without a backend. Mutations: `!=` to
    `=` in the `flags+=` test; `exit "$status"` becomes `exit 0`."""
    body = step_by(_INIT_ACTION, name="Initialize the stack")["run"]
    stub = 'terramate() { echo "$*" ; return 3 ; }\n'
    runner_temp = tmp_path / "rt"
    runner_temp.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_python3_shim(bin_dir)
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "STACK": "stacks/app",
        "BACKEND": backend,
        "RUNNER_TEMP": str(runner_temp),
        "GITHUB_ACTION_PATH": str(ACTIONS / _INIT_ACTION),
    }
    r = run_step(tmp_path, stub + body, env)
    assert r.returncode == 3, f"stdout={r.stdout!r} stderr={r.stderr!r}"
    assert (runner_temp / "init.txt").read_text(encoding="utf-8") == (
        "run --quiet --disable-safeguards=git-out-of-sync --no-recursive -C stacks/app -- "
        f"tofu init {flags}\n"
    )


_MISSING = "init_error_missing_workspace_ansi.txt"
_FIRST = "tofu init -input=false -reconfigure"
_WITHOUT = "env -u TF_WORKSPACE tofu init -input=false -reconfigure"
_CREATE = "env -u TF_WORKSPACE tofu workspace select -or-create dev-us"


@bash_only
@pytest.mark.parametrize(
    ("fixture", "workspace", "without", "create", "commands", "status", "last"),
    [
        (_MISSING, "dev-us", 0, 0, [_FIRST, _WITHOUT, _CREATE, _FIRST], 0, "initialized\n"),
        (_MISSING, "dev-us", 1, 0, [_FIRST, _WITHOUT, _CREATE, _FIRST], 0, "initialized\n"),
        (_MISSING, "dev-us", 0, 4, [_FIRST, _WITHOUT, _CREATE], 4, "create\n"),
        ("init_error_backend_ansi.txt", "dev-us", 0, 0, [_FIRST], 1, None),
        (_MISSING, "", 0, 0, [_FIRST], 1, None),
        (_MISSING, "other", 0, 0, [_FIRST], 1, None),
    ],
    ids=["created", "module-path", "create-refused", "other-failure", "run-env", "other-name"],
)
def test_a_missing_workspace_is_created_and_initialized(
    tmp_path, fixture, workspace, without, create, commands, status, last
):
    """OpenTofu refuses `init` for a workspace the backend does not list, once it lists another
    besides `default`. The step creates the workspace the engine named and runs its first init
    again. The init before the creation may fail (`module-path`); a refused creation ends the
    step with its own exit and output. A name only `run.env` set is not in the step's shell, so
    that cell stays refused (`run-env`).

    `init_error_missing_workspace_ansi.txt` is the combined output of `terramate run ... -- tofu
    init -input=false -reconfigure` with OpenTofu v1.13.1 on Linux, TF_WORKSPACE=dev-us and a local
    backend holding `dev-eu`, redirected to a file (no TTY). One substitution: the path of the
    tofu binary.

    Mutations: match only `Currently selected workspace` (reds `run-env` and `other-name`); drop
    the `grep` (reds those and `other-failure`); make the creation wait for the init before it with
    `&&` (reds `module-path`); drop the inner `if` (reds `create-refused`); drop either
    `env -u TF_WORKSPACE` or the last init (reds `created`)."""
    body = step_by(_INIT_ACTION, name="Initialize the stack")["run"]
    stub = (
        "terramate() {\n"
        '  local command="$*" ; command="${command#* -- }"\n'
        '  echo "$command" >> "$CALLS"\n'
        '  case "$command" in\n'
        '    "env -u TF_WORKSPACE tofu init "*) return "$WITHOUT" ;;\n'
        '    "env -u TF_WORKSPACE tofu workspace "*) echo create ; touch "$CALLS.created" ;'
        ' return "$CREATE" ;;\n'
        "  esac\n"
        '  if [ -e "$CALLS.created" ]; then echo initialized ; return 0 ; fi\n'
        '  cat "$FIXTURE" ; return 1\n'
        "}\n"
    )
    runner_temp = tmp_path / "rt"
    runner_temp.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_python3_shim(bin_dir)
    calls = tmp_path / "calls.txt"
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "STACK": "stacks/app",
        "BACKEND": "true",
        "TF_WORKSPACE": workspace,
        "RUNNER_TEMP": runner_temp.as_posix(),
        "GITHUB_ACTION_PATH": str(ACTIONS / _INIT_ACTION),
        "CALLS": calls.as_posix(),
        "FIXTURE": (FIXTURES / fixture).as_posix(),
        "WITHOUT": str(without),
        "CREATE": str(create),
    }
    r = run_step(tmp_path, stub + body, env)
    assert r.returncode == status, f"stdout={r.stdout!r} stderr={r.stderr!r}"
    assert calls.read_text(encoding="utf-8").splitlines() == commands
    expected = (FIXTURES / fixture).read_bytes() if last is None else last.encode()
    assert (runner_temp / "init.txt").read_bytes() == expected
