"""Every App-token mint identifies the App with `client-id`, never `app-id`.

`actions/create-github-app-token` declares `app-id` with a `deprecationMessage`,
so the runner logs a warning for every mint that passes that key — and, because
`shipmate doctor` harvests the warning annotations GitHub records on a commit's
workflow runs, those warnings surface in the doctor report on every commit.

The rename is key-only, not value-only. Upstream resolves the two inputs as
`getInput("client-id") || getInput("app-id")` and passes the result straight
through as the JWT `iss` claim, which GitHub accepts as either the App ID or the
Client ID. So `client-id: <numeric App ID>` mints exactly the token `app-id:
<numeric App ID>` minted, and consumers keep supplying one App-identity value.

Two things must therefore hold together, and this module pins both:

1. No mint step carries the `app-id` key at all. The runner warns on the
   *presence* of a deprecated key in `with:`, not on its value, so blanking it
   while leaving the key in place would still log the warning.
2. Every mint step passes `client-id`, threading the App-identity value the
   engine already has. A mint with neither key fails at runtime with
   upstream's "must be set to a non-empty string".

`app-id` remains the spelling of the engine's *own* public action input, which
consumers pass as `SHIPMATE_APP_ID`; that name is shipmate's, not the
third-party action's, and `test_gate_name_consistency` pins its threading.

**Before bumping the `actions/create-github-app-token` pin:** what makes the rename safe is
upstream's internal resolution, not its documented contract. `client-id` is described upstream as
the App's Client ID (`Iv23li…`), and the engine supplies the numeric App ID under that key.
Upstream could add a format check on `client-id`, or resolve `app-id` first, without considering
it a breaking change, and every mint in the engine would fail at once: no `shipmate / gate`
status, so every pull request is unmergeable, no apply checks, `shipmate apply` and `doctor`
silent. These tests cannot catch that -- they read the engine's YAML, not the pinned action's
code, and the deprecation warning that used to be the early signal is gone because of this
change. On any bump, re-read the new version's input resolution and confirm the value still
reaches the JWT `iss` claim unvalidated before merging.

The same bump can change what each token may do and where it applies, which these tests cannot see
either. Re-read upstream `lib/get-permissions-from-inputs.js` (an empty `permission-*` value is
skipped, and a mint naming none is granted every installation permission) and `lib/main.js`
`resolveInstallationTarget` (no `owner` and no `repositories` mints for the running repository;
`owner` alone mints for every repository the installation covers).
"""

from _loader import ACTIONS as _ACTIONS
from _loader import ENGINE as _ROOT
from _loader import action_yaml, strings, workflow_yaml

_GITHUB = _ROOT / ".github"

_MINT = "actions/create-github-app-token"

#: The App-identity expressions the engine legitimately threads into a mint: a composite action
#: reads its own `app-id` input, a workflow reads the repository variable consumers set. Pinned
#: as a closed set, so a mint cannot quietly start identifying the App from some other,
#: unreviewed source.
_IDENTITY_VALUES = frozenset(
    {
        "${{ inputs.app-id }}",
        "${{ vars.SHIPMATE_APP_ID }}",
    }
)


def _engine_yaml():
    """Every YAML file under `actions/` and `.github/`, recursively.

    Deliberately not a narrow `actions/*/action.yml` plus `.github/workflows/*.yml` pair. GitHub
    accepts a mint in shapes those globs miss -- `action.yaml`, a nested
    `actions/<a>/<b>/action.yml`, `.github/actions/<a>/action.yml`, a `.yaml`-spelled workflow --
    and a guard that silently skips a file is worse than no guard, because it reads as coverage.
    Sweeping every YAML in both trees costs nothing: a file with no mint step contributes
    nothing.
    """
    for root in (_ACTIONS, _GITHUB):
        yield from sorted(root.rglob("*.y*ml"))


def _mints_in(steps, label):
    return [(label, s) for s in steps or [] if _MINT in (s.get("uses") or "")]


def _mint_steps():
    """Every `create-github-app-token` step in the engine, as
    (source label, step dict) pairs.

    Reads both shapes out of each document, a composite action's `runs.steps` and a workflow's
    `jobs.<name>.steps`, so which shape a mint lives in never decides whether it is checked.
    """
    found = []
    for path in _engine_yaml():
        # Both loaders refuse a file that parses to no mapping rather than skipping it.
        doc = (action_yaml if path.is_relative_to(_ACTIONS) else workflow_yaml)(path)
        label = path.relative_to(_ROOT).as_posix()
        found += _mints_in((doc.get("runs") or {}).get("steps"), label)
        for job_name, job in (doc.get("jobs") or {}).items():
            if isinstance(job, dict):
                found += _mints_in(job.get("steps"), f"{label}:{job_name}")
    return found


def test_no_mint_passes_the_deprecated_app_id_key():
    offenders = [label for label, step in _mint_steps() if "app-id" in (step.get("with") or {})]
    assert not offenders, (
        "mint step(s) still pass the deprecated `app-id` key, which logs a "
        f"runner warning that doctor then harvests: {offenders}"
    )


def test_every_mint_identifies_the_app_with_client_id():
    offenders = []
    for label, step in _mint_steps():
        got = (step.get("with") or {}).get("client-id")
        if got not in _IDENTITY_VALUES:
            offenders.append(f"{label}: client-id is {got!r}")
    assert not offenders, (
        "every mint must identify the App via `client-id`, threading an "
        f"App-identity value from {sorted(_IDENTITY_VALUES)}: {offenders}"
    )


def test_every_mint_names_a_permission():
    """A mint naming no `permission-*` input is granted every permission the installation holds.

    Mutation: delete every `permission-*` from `actions/dispatch`."""
    offenders = [
        label
        for label, step in _mint_steps()
        if not any(k.startswith("permission-") for k in step.get("with") or {})
    ]
    assert offenders == []


#: Every `(file[:job], step id)` mint requesting `contents: write`, which can write refs.
#: `fullmint` requests the manifest's whole set to probe the installation; no step reads its
#: token (test_no_step_reads_the_full_permission_probe_token).
_CONTENTS_WRITERS = {
    ("actions/lock-acquire/action.yml", "token"),
    ("actions/lock-release/action.yml", "token"),
    ("actions/drift-branch-delete/action.yml", "token"),
    ("actions/drift-pulls/action.yml", "token"),
    ("actions/comment-ops/action.yml", "evicttoken"),
    ("actions/comment-ops/action.yml", "fullmint"),
}


def test_only_the_ref_writers_mint_contents_write():
    """Mutation: add `permission-contents: write` to `actions/gate-refresh`."""
    writers = {
        (label, step.get("id"))
        for label, step in _mint_steps()
        if (step.get("with") or {}).get("permission-contents") == "write"
    }
    assert writers == _CONTENTS_WRITERS


def test_no_step_reads_the_full_permission_probe_token():
    """`fullmint`'s token can write refs; comment-ops consumes only its `outcome`.

    Mutation: pass `steps.fullmint.outputs.token` to the doctor report step's env."""
    readers = [
        value
        for doc in (action_yaml("comment-ops"), workflow_yaml("comment-ops.yml"))
        for value in strings(doc)
        if "steps.fullmint.outputs" in value
    ]
    assert readers == []


def _composite(**permissions):
    """A composite action's whole mint `with`: its own identity inputs plus `permissions`."""
    return {
        "client-id": "${{ inputs.app-id }}",
        "private-key": "${{ inputs.private-key }}",
        **{f"permission-{name.replace('_', '-')}": level for name, level in permissions.items()},
    }


#: Every mint's whole `with` mapping, by `(file[:job], step id)`. No entry names `owner` or
#: `repositories`: upstream then mints for the running repository, while `owner` alone mints for
#: every repository the installation covers.
_MINT_INPUTS = {
    (".github/workflows/apply-run.yml:review", "token"): {
        "client-id": "${{ vars.SHIPMATE_APP_ID }}",
        "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
        "permission-pull-requests": "read",
    },
    ("actions/apply-complete/action.yml", "token"): _composite(checks="write"),
    ("actions/apply-queue/action.yml", "token"): _composite(actions="write", pull_requests="write"),
    ("actions/apply-release/action.yml", "token"): _composite(checks="write"),
    ("actions/apply-run-check/action.yml", "token"): _composite(checks="write", actions="read"),
    ("actions/apply-snapshot/action.yml", "token"): _composite(checks="write"),
    ("actions/apply-summary/action.yml", "token"): _composite(checks="read", pull_requests="write"),
    ("actions/apply-waiters/action.yml", "token"): _composite(
        actions="read", pull_requests="write"
    ),
    ("actions/auto-dispatch/action.yml", "maintoken"): _composite(
        actions="read", checks="read", contents="read", statuses="read", pull_requests="write"
    ),
    ("actions/auto-dispatch/action.yml", "autotoken"): _composite(actions="write"),
    ("actions/await-cells/action.yml", "token"): _composite(
        checks="read",
        statuses="read",
        pull_requests="read",
        contents="read",
        actions="read",
        environments="read",
    ),
    ("actions/base-push-plan/action.yml", "token"): _composite(
        actions="write", pull_requests="read", checks="read"
    ),
    ("actions/cell-complete/action.yml", "token"): _composite(checks="write"),
    ("actions/claim/action.yml", "token"): _composite(pull_requests="write", actions="read"),
    ("actions/comment-ops/action.yml", "doctortoken"): _composite(
        checks="read", contents="read", pull_requests="write", actions="read", environments="read"
    ),
    ("actions/comment-ops/action.yml", "fullmint"): _composite(
        actions="write",
        pull_requests="write",
        contents="write",
        checks="write",
        statuses="write",
        environments="read",
    ),
    ("actions/comment-ops/action.yml", "evicttoken"): _composite(
        contents="write", checks="read", pull_requests="write", actions="read"
    ),
    ("actions/comment-ops/action.yml", "apptoken"): _composite(checks="read"),
    ("actions/dispatch/action.yml", "token"): _composite(actions="write"),
    ("actions/drift-branch-delete/action.yml", "token"): _composite(
        contents="write", pull_requests="read"
    ),
    ("actions/drift-close/action.yml", "token"): _composite(
        pull_requests="write", statuses="read", actions="read"
    ),
    ("actions/drift-pulls/action.yml", "token"): _composite(
        contents="write",
        pull_requests="write",
        checks="read",
        statuses="read",
        actions="read",
    ),
    ("actions/drift-pulls/action.yml", "plantoken"): _composite(actions="write"),
    ("actions/gate-refresh/action.yml", "token"): _composite(
        checks="read", statuses="write", actions="read"
    ),
    ("actions/lock-acquire/action.yml", "token"): _composite(
        contents="write", checks="read", pull_requests="read"
    ),
    ("actions/lock-release/action.yml", "token"): _composite(
        contents="write", checks="read", pull_requests="read"
    ),
    ("actions/outcome-reply/action.yml", "token"): _composite(pull_requests="write"),
    ("actions/plan-defer/action.yml", "token"): _composite(
        actions="read", statuses="read", pull_requests="read"
    ),
    ("actions/summary/action.yml", "token"): _composite(
        checks="write",
        statuses="write",
        pull_requests="write",
        contents="read",
        actions="read",
        environments="read",
    ),
    ("actions/summary/action.yml", "reruntoken"): _composite(actions="write"),
    ("actions/summary/action.yml", "plantoken"): _composite(actions="write"),
}


def test_every_mint_requests_exactly_its_permissions_for_this_repository():
    """Mutations: delete `permission-actions: write` from `actions/dispatch`; change
    `lock-acquire`'s `pull-requests` to `write`; drop `lock-acquire`'s `permission-checks`;
    put `owner: ${{ github.repository_owner }}` back on `base-push-plan`; add `owner:` alone to
    `gate-refresh`; add `enterprise: x` to `claim`'s mint; add `.github/workflows/x.yaml` holding a
    raw mint with no `permission-*`."""
    found = {(label, step.get("id")): dict(step.get("with") or {}) for label, step in _mint_steps()}
    assert found == _MINT_INPUTS
