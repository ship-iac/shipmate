"""Engine `entry.yml`: the one reusable workflow every consumer event reaches, routing it to
the engine workflow for that event by each job's `if:`.

Pinned whole against hand-written constants. Threat model: an accidental regression in this
reviewed, SHA-pinned file (a dropped line, a widened grant, a copy-paste between routes), not a
hostile edit. That each route grants what its callee's jobs request is covered in
`test_apply_stage_permission_capping.py`.
"""

import pytest
from _loader import ENGINE_CALL_SECRETS, evaluate, workflow_yaml

RUNS_ON = "${{ inputs.runs_on }}"
DISPATCH = "github.event_name == 'workflow_dispatch' && github.event.inputs.verb == "
APPLY_GRANT = {
    "contents": "read",
    "checks": "read",
    "pull-requests": "read",
    "actions": "read",
    "id-token": "write",
}


def _input(name):
    return f"${{{{ github.event.inputs.{name} || '' }}}}"


#: Every job of `entry.yml`, whole, without `secrets` (compared to `ENGINE_CALL_SECRETS`).
EXPECTED_JOBS = {
    "plan": {
        "if": "(github.event_name == 'pull_request_target' && github.event.action != 'closed'"
        " && (github.event.action != 'edited' || github.event.changes.base))"
        " || (github.event_name == 'workflow_dispatch' && github.event.inputs.verb == 'plan')",
        "concurrency": {
            "group": "plan-${{ github.event.pull_request.number"
            " || github.event.inputs.pr_number }}",
            "cancel-in-progress": "${{ github.event_name == 'pull_request_target'"
            " && github.event.action != 'ready_for_review' && github.run_attempt == '1' }}",
        },
        "uses": "./.github/workflows/plan.yml",
        "permissions": {"contents": "read", "pull-requests": "read", "id-token": "write"},
        "with": {"runs_on": RUNS_ON},
    },
    "release": {
        "if": "github.event_name == 'pull_request_target' && github.event.action == 'closed'",
        "concurrency": {
            "group": "release-${{ github.event.pull_request.number }}",
            "cancel-in-progress": False,
        },
        "uses": "./.github/workflows/release.yml",
        "permissions": {},
        "with": {"runs_on": RUNS_ON},
    },
    "comment": {
        "if": "github.event_name == 'issue_comment'",
        "uses": "./.github/workflows/comment-ops.yml",
        "permissions": {
            "contents": "read",
            "issues": "write",
            "pull-requests": "write",
            "actions": "read",
        },
        "with": {"runs_on": RUNS_ON},
    },
    "post-merge": {
        "if": "github.event_name == 'push'",
        "concurrency": {"group": "post-merge-main", "cancel-in-progress": False, "queue": "max"},
        "uses": "./.github/workflows/post-merge.yml",
        "permissions": {
            "contents": "read",
            "checks": "read",
            "pull-requests": "read",
            "actions": "read",
        },
        "with": {"runs_on": RUNS_ON},
    },
    "apply": {
        "if": DISPATCH + "'apply'",
        "uses": "./.github/workflows/apply.yml",
        "permissions": APPLY_GRANT,
        "with": {
            "environment": _input("environment"),
            "ref": _input("ref"),
            "pr_number": _input("pr_number"),
            "runs_on": RUNS_ON,
        },
    },
    "auto": {
        "if": DISPATCH + "'auto'",
        "uses": "./.github/workflows/apply.yml",
        "permissions": APPLY_GRANT,
        "with": {
            "auto": True,
            "ref": _input("ref"),
            "pr_number": _input("pr_number"),
            "runs_on": RUNS_ON,
        },
    },
    "unlock": {
        "if": DISPATCH + "'unlock'",
        "uses": "./.github/workflows/unlock.yml",
        "permissions": {
            "contents": "read",
            "checks": "read",
            "pull-requests": "write",
            "actions": "read",
            "id-token": "write",
        },
        "with": {
            "environment": _input("environment"),
            "ref": _input("ref"),
            "runs_on": RUNS_ON,
        },
    },
}


def _callee(job):
    return job["uses"].removeprefix("./.github/workflows/")


def test_every_route_is_pinned_whole():
    """Mutations: delete the `unlock` route; drop `auto: true`; swap `unlock`'s `environment`
    for `pr_number`; add `name: plan` to `plan`; widen `release` to `contents: read`; drop
    `SHIPMATE_SECRETS` from `post-merge`; drop `post-merge`'s `queue: max`; restore its
    `id-token: write`; `checks: write` on `auto`."""
    jobs = workflow_yaml("entry.yml")["jobs"]
    expected = {
        job_id: {**job, "secrets": ENGINE_CALL_SECRETS[_callee(job)]}
        for job_id, job in EXPECTED_JOBS.items()
    }
    assert jobs == expected


@pytest.mark.parametrize(
    ("event", "action", "base", "verb", "expected"),
    [
        ("pull_request_target", "edited", {"ref": {"from": "main"}}, "", True),
        ("pull_request_target", "edited", None, "", False),
        ("pull_request_target", "closed", None, "", False),
        ("pull_request_target", "synchronize", None, "", True),
        ("workflow_dispatch", "", None, "plan", True),
    ],
)
def test_the_plan_route_takes_a_base_change_and_no_other_edit(event, action, base, verb, expected):
    """A title or body edit starts no plan; a base-branch change re-plans. Mutations: drop the
    `(github.event.action != 'edited' || github.event.changes.base)` arm -- the bare edit, red;
    invert its `!=` to `==` -- `synchronize`, red."""
    ctx = {
        "github.event_name": event,
        "github.event.action": action,
        "github.event.changes.base": base,
        "github.event.inputs.verb": verb,
    }
    cond = workflow_yaml("entry.yml")["jobs"]["plan"]["if"]
    assert bool(evaluate(f"${{{{ {cond} }}}}", ctx)) is expected


def test_the_call_interface_and_floor_are_pinned_whole():
    """Mutations: `runs_on` `required: false`; drop `SHIPMATE_ENCRYPTION_KEY` from the
    declared secrets; top-level `permissions: { contents: read }`."""
    spec = workflow_yaml("entry.yml")
    assert spec["on"] == {
        "workflow_call": {
            "inputs": {"runs_on": {"type": "string", "required": True}},
            "secrets": {
                "SHIPMATE_APP_PRIVATE_KEY": {"required": False},
                "SHIPMATE_ENCRYPTION_KEY": {"required": False},
                "SHIPMATE_SECRETS": {"required": False},
            },
        }
    }
    assert spec["permissions"] == {}


def test_each_route_passes_only_what_its_callee_declares():
    """An undeclared `with:` input or `secrets:` key rejects the whole file at load, every event
    included. Mutation: map `SHIPMATE_APP_PRIVATE_KEY` into `unlock`."""
    jobs = workflow_yaml("entry.yml")["jobs"]
    assert jobs, "entry.yml has no jobs -- guard is vacuous"
    for job_id, job in jobs.items():
        call = workflow_yaml(_callee(job))["on"]["workflow_call"]
        assert set(job.get("with") or {}) <= set(call.get("inputs") or {}), job_id
        assert set(job.get("secrets") or {}) <= set(call.get("secrets") or {}), job_id
