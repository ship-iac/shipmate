import json

import pytest
from _loader import SCRIPTS as _D
from _loader import github_outputs, load_script

az = load_script("authorize")

REPO = {"full_name": "ship-iac/repo-example-stacks"}
PR_OK = {
    "mergeable": True,
    "mergeable_state": "clean",
    "head": {"sha": "abc123", "repo": REPO},
    "base": {"repo": REPO},
}
#: What the gather step hands over: the plan run each App-authored apply check on
#: the PR head records. No head SHA anywhere -- a record read from that head's own
#: check-runs is for that head by construction.
RUNS_OK = {"shipmate / apply / dev-eu / stacks/app": "555"}
#: The refusal when the head names no plan run at all, hand-written: it is the
#: sentence a commenter reads on a PR, not an implementation detail.
NO_PLAN_REASON = (
    "no reviewed plan for the current PR head: no apply check on it names a plan run. If "
    "`shipmate / gate` is red, or pending with a description naming a plan run that has ended, "
    "its description says why; if it is green, there is nothing to apply; otherwise wait for "
    "this head's plan run, or start one (comment `shipmate plan` or push), then comment the "
    "same apply command again."
)
EXEMPT_DEV = frozenset({"dev-eu"})
#: The refusal an apply on a draft gets, hand-written: it is the sentence a
#: commenter reads on a PR.
DRAFT_REASON = (
    "not authorized: this pull request is a draft. A draft can be planned but not "
    "applied. Mark it ready for review, then comment the apply again."
)


def _a1(verb, permission):
    return (
        f"not authorized: `shipmate {verb}` needs write access to this repository, and the "
        f"commenter's permission is `{permission}`."
    )


def _a2(verb):
    return (
        "not authorized: could not read the commenter's permission on this repository, so "
        f"`shipmate {verb}` was not run. This run's log has the API response; comment again."
    )


def _a3(verb, permission):
    return (
        f"not authorized: `shipmate {verb}` needs write access to this repository, and GitHub "
        f"reported the commenter's permission as `{permission}`, which this engine does not "
        "admit."
    )


def _decide(**kw):
    base = dict(
        permission="write",
        review_decision="NONE",
        pr=PR_OK,
        plan_runs=RUNS_OK,
    )
    base.update(kw)
    return az.decide(**base)


def test_all_conditions_met_authorizes():
    ok, reason = _decide()
    assert ok and reason == ""


#: (permission, verb) -> the whole verdict. Apply rows that pass the permission check reach
#: `_decide`'s otherwise authorizable pull request, so they authorize too.
_PERMISSION_TABLE = [
    (p, verb, expected)
    for verb in ("apply", "unlock")
    for p, expected in (
        ("admin", (True, "")),
        ("write", (True, "")),
        ("read", (False, _a1(verb, "read"))),
        ("none", (False, _a1(verb, "none"))),
        ("", (False, _a2(verb))),
        ("WRITE", (False, _a2(verb))),
        ("wr ite", (False, _a2(verb))),
        ("write\n", (False, _a2(verb))),
        ("maintain", (False, _a3(verb, "maintain"))),
        ("triage", (False, _a3(verb, "triage"))),
        ("null", (False, _a3(verb, "null"))),
    )
]


@pytest.mark.parametrize(("permission", "verb", "expected"), _PERMISSION_TABLE)
def test_permission_decision_table(permission, verb, expected):
    """`read` is every account on a public repository and `none` any other non-collaborator, so
    both refuse. An unreadable value refuses without being quoted; an unexpected readable one
    (the docs say `maintain` and `triage` fold into `write` and `read`, unprobed) refuses too.

    Mutations: admit `read` (the read rows authorize); drop the `admin` branch (the admin rows
    land on A3); admit any non-empty value (every refusal but `""` authorizes); drop the
    charset check (`WRITE` is quoted in A3); `re.match(r"^[a-z]+$", ...)` in place of
    `fullmatch` (`"write\\n"` reaches A3)."""
    assert _decide(permission=permission, verb=verb) == expected


def test_unmergeable_rejected():
    ok, reason = _decide(pr={**PR_OK, "mergeable": False, "mergeable_state": "dirty"})
    assert not ok and "not mergeable" in reason and "dirty" in reason


def test_review_decision_none_authorizes():
    # NONE is comment-ops' sentinel for a null reviewDecision: no rule requires a review, or
    # the only review rule is code-owner review and no changed file has an owner.
    ok, reason = _decide(review_decision="NONE")
    assert ok and reason == ""


def test_review_decision_approved_authorizes():
    ok, reason = _decide(review_decision="APPROVED")
    assert ok and reason == ""


def test_review_decision_empty_fails_closed():
    # An empty value means the review signal never arrived (missing env var, wiring drift), so
    # it must not authorize, unlike the explicit NONE sentinel.
    ok, reason = _decide(review_decision="")
    assert not ok and "could not determine" in reason


def test_review_decision_unknown_value_fails_closed():
    # Unrecognized values (a future GitHub enum, the literal text "null") fail closed rather
    # than silently authorizing.
    ok, reason = _decide(review_decision="null")
    assert not ok and "could not determine" in reason and "'null'" in reason


def test_review_decision_review_required_rejected():
    ok, reason = _decide(review_decision="REVIEW_REQUIRED")
    assert not ok
    assert reason == (
        "not authorized: PR review is required by the branch ruleset and has not been satisfied; "
        "obtain the required approving review(s), then comment the same command again."
    )


def test_review_decision_changes_requested_rejected():
    ok, reason = _decide(review_decision="CHANGES_REQUESTED")
    assert not ok
    # The unblock path must not dead-end a sole maintainer, who cannot self-approve, so
    # dismissing the review is named as an option.
    assert reason == (
        "not authorized: changes were requested on this PR; resolve them and get a fresh "
        "approval (or dismiss the review), then comment the same command again."
    )


def test_review_reject_reasons_are_distinct():
    reasons = {
        _decide(review_decision=value)[1] for value in ("REVIEW_REQUIRED", "CHANGES_REQUESTED", "")
    }
    reasons.add(
        _decide(
            review_decision="REVIEW_REQUIRED",
            environment="prod-eu",
            exempt_envs=EXEMPT_DEV,
        )[1]
    )
    assert len(reasons) == 4


def test_main_reads_review_decision_env(tmp_path, monkeypatch):
    # Pins main()'s env-var wiring: REVIEW_DECISION is the name the action sends, and a rename
    # on either side must fail this test rather than fail open.
    pr_json = tmp_path / "pr.json"
    pr_json.write_text(json.dumps(PR_OK), encoding="utf-8")
    run_json = tmp_path / "plan_run.json"
    run_json.write_text(json.dumps(RUNS_OK), encoding="utf-8")
    out = tmp_path / "out.txt"
    out.touch()
    for key, value in {
        "PERMISSION": "write",
        "PR_JSON": str(pr_json),
        "PLAN_RUN_JSON": str(run_json),
        "GITHUB_OUTPUT": str(out),
        "REVIEW_DECISION": "CHANGES_REQUESTED",
    }.items():
        monkeypatch.setenv(key, value)
    az.main()
    text = out.read_text(encoding="utf-8")
    assert "authorized=false" in text and "changes were requested" in text


def _run_permission_mode(tmp_path, monkeypatch, permission, verb):
    out = tmp_path / "out.txt"
    out.touch()
    for key in ("PR_JSON", "PLAN_RUN_JSON", "REVIEW_DECISION", "SHIPMATE_ENV"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr("sys.argv", ["authorize", "--permission"])
    for key, value in {
        "PERMISSION": permission,
        "SHIPMATE_VERB": verb,
        "GITHUB_OUTPUT": str(out),
    }.items():
        monkeypatch.setenv(key, value)
    az.main()
    return out.read_text(encoding="utf-8")


#: (permission, verb) -> the whole `GITHUB_OUTPUT` of `--permission` mode, hand-written.
_PERMISSION_MODE_TABLE = [
    (p, verb, f"authorized={authorized}\nreason={reason}\n")
    for verb, cmd in (
        ("apply", "apply"),
        ("unlock", "unlock"),
        ("plan", "plan"),
        ("doctor", "doctor"),
        ("evict", "unlock --evict"),
    )
    for p, authorized, reason in (
        ("admin", "true", ""),
        ("write", "true", ""),
        ("read", "false", _a1(cmd, "read")),
        ("none", "false", _a1(cmd, "none")),
        ("", "false", _a2(cmd)),
        ("WRITE", "false", _a2(cmd)),
        ("wr ite", "false", _a2(cmd)),
        ("write\n", "false", _a2(cmd)),
        ("maintain", "false", _a3(cmd, "maintain")),
        ("triage", "false", _a3(cmd, "triage")),
        ("null", "false", _a3(cmd, "null")),
    )
]


@pytest.mark.parametrize(("permission", "verb", "expected"), _PERMISSION_MODE_TABLE)
def test_permission_mode_decides_the_permission_alone(
    tmp_path, monkeypatch, permission, verb, expected
):
    """`--permission` decides every gated verb from `PERMISSION` alone: no pull request, review
    decision or plan record is read, and the reason names the verb.

    Mutations: drop `"doctor"` or `"evict"` from the permission-mode allowlist (those rows
    exit `unknown verb`); name `evict` as itself (its rows read `shipmate evict`); return None
    from `_permission_reason` for `read` (the read rows authorize); write `authorized=true`
    unconditionally in permission mode (every refusal row reads `authorized=true`)."""
    assert _run_permission_mode(tmp_path, monkeypatch, permission, verb) == expected


@pytest.mark.parametrize("verb", ["help", ""])
def test_permission_mode_refuses_a_verb_it_does_not_gate(tmp_path, monkeypatch, verb):
    """Mutation: drop the verb check from permission mode (`help` gets a permission verdict)."""
    with pytest.raises(SystemExit, match="unknown verb"):
        _run_permission_mode(tmp_path, monkeypatch, "write", verb)


def test_action_wires_review_decision():
    # Pins the action.yml side of the coupling: gather emits the review_decision output,
    # NONE-normalized, and authz maps it to the REVIEW_DECISION env var main() reads.
    action = (_D.parent / "actions" / "comment-ops" / "action.yml").read_text(encoding="utf-8")
    assert '// "NONE"' in action
    assert 'echo "review_decision=$rd"' in action
    assert "REVIEW_DECISION: ${{ steps.gather.outputs.review_decision }}" in action


def test_a_head_whose_apply_checks_name_a_plan_run_authorizes():
    # The absence branch is the only plan-run condition left, so a mapping that carries no head
    # SHA at all must authorize. Reinstating a comparison against the PR head refuses every
    # apply, because there is nothing to compare.
    ok, reason = _decide(plan_runs={"shipmate / apply / dev-eu / stacks/app": "555"})
    assert (ok, reason) == (True, "")


def test_no_apply_check_naming_a_plan_run_refuses_with_the_shipped_sentence():
    """A red gate's description carries the remedy for its state, a docs-only head (green gate,
    no apply check) has nothing to apply, and a head with no gate yet waits for or starts a plan
    run. Mutations: drop the green-gate clause in `authorize` -- red; drop the no-gate clause
    -- red."""
    ok, reason = _decide(plan_runs={})
    assert (ok, reason) == (False, NO_PLAN_REASON)


def test_mergeable_null_reports_still_computing_not_conflict():
    # null or unknown means GitHub has not finished computing, which gets its own non-blaming
    # message. It must not say conflicts or not-mergeable.
    ok, reason = _decide(pr={**PR_OK, "mergeable": None, "mergeable_state": "unknown"})
    assert not ok and "computing" in reason and "conflict" not in reason


def test_parse_exempt_envs_empty_yields_empty_set():
    assert az.parse_exempt_envs("") == frozenset()


def test_parse_exempt_envs_splits_on_commas():
    assert az.parse_exempt_envs("dev-eu,dev-us") == frozenset({"dev-eu", "dev-us"})


def test_parse_exempt_envs_ignores_empty_fields():
    assert az.parse_exempt_envs("dev-eu,") == frozenset({"dev-eu"})


def test_parse_exempt_envs_casefolds_every_entry():
    """`gate-config` casefolds before joining, so this is defence at a cross-process string
    boundary rather than the only casefold. Kept because dropping it makes an authorization
    decision depend on an invariant held in another script, and pinned because an unpinned
    defence is the one a later simplification deletes.

    Mutation: return the entries verbatim -- `DEV-EU` then matches no environment, and the
    exemption silently stops applying.
    """
    assert az.parse_exempt_envs("DEV-EU,Dev-Us") == frozenset({"dev-eu", "dev-us"})


@pytest.mark.parametrize("entry", ["dev-eu", "dev_eu", "env1", "2dev"])
def test_parse_exempt_envs_accepts_every_env_name_shape(entry):
    # The other half of the allow-list: refusing a legal env name would refuse applies the
    # operator opted in for. Probed against Terramate, which accepts each of these as a tag.
    assert az.parse_exempt_envs(entry) == frozenset({entry})


@pytest.mark.parametrize(
    ("review_decision", "environment", "exempt_envs", "authorized"),
    [
        ("REVIEW_REQUIRED", "dev-eu", EXEMPT_DEV, True),
        ("REVIEW_REQUIRED", "prod-eu", EXEMPT_DEV, False),
        ("REVIEW_REQUIRED", "dev-eu", frozenset(), False),
        ("REVIEW_REQUIRED", "", EXEMPT_DEV, True),
        ("REVIEW_REQUIRED", "", frozenset(), False),
        ("CHANGES_REQUESTED", "dev-eu", EXEMPT_DEV, False),
        ("", "dev-eu", EXEMPT_DEV, False),
        ("BANANA", "dev-eu", EXEMPT_DEV, False),
        ("NONE", "dev-eu", EXEMPT_DEV, True),
        ("APPROVED", "dev-eu", EXEMPT_DEV, True),
    ],
    ids=[
        "listed-env-exempt",
        "unlisted-env-refused",
        "no-list-refused",
        "bare-apply-exempt",
        "bare-apply-no-list-refused",
        "changes-requested-not-exempt",
        "absent-decision-fails-closed",
        "unknown-decision-fails-closed",
        "none-authorizes",
        "approved-authorizes",
    ],
)
def test_exempt_env_decision_table(review_decision, environment, exempt_envs, authorized):
    ok, reason = _decide(
        review_decision=review_decision,
        environment=environment,
        exempt_envs=exempt_envs,
    )
    assert ok is authorized
    assert (reason == "") is authorized


def test_unlisted_env_reason_names_the_setting():
    """Compared whole, against a hand-written constant: the refusal has to name both the
    environment the commenter asked for and the setting that would exempt it, and a partial
    check leaves whichever half it does not read free to go stale."""
    ok, reason = _decide(
        review_decision="REVIEW_REQUIRED", environment="prod-eu", exempt_envs=EXEMPT_DEV
    )
    assert not ok
    assert reason == (
        "not authorized: PR review is required by the branch ruleset and has not been "
        "satisfied, and `environments.prod-eu.review` is not `false` in "
        "`.github/shipmate-config.yml`; obtain the required approving review(s), then comment "
        "the same command again."
    )


@pytest.mark.parametrize("environment", ["dev-eu", ""])
def test_empty_list_keeps_todays_review_required_message(environment):
    # With nothing exempted, the message must not mention the opt-out at all.
    ok, reason = _decide(review_decision="REVIEW_REQUIRED", environment=environment)
    assert not ok
    assert reason == (
        "not authorized: PR review is required by the branch ruleset and "
        "has not been satisfied; obtain the required approving review(s), "
        "then comment the same command again."
    )


def test_exemption_does_not_reach_the_other_checks():
    # An exempting decision must not authorize anything the other predicates refuse: the
    # exemption sits inside the review check, not around it.
    exempt = dict(review_decision="REVIEW_REQUIRED", environment="dev-eu", exempt_envs=EXEMPT_DEV)
    ok, reason = _decide(permission="read", **exempt)
    assert (ok, reason) == (False, _a1("apply", "read"))
    ok, reason = _decide(pr={**PR_OK, "mergeable": False, "mergeable_state": "dirty"}, **exempt)
    assert not ok and "not mergeable" in reason
    ok, reason = _decide(plan_runs={}, **exempt)
    assert not ok and "no reviewed plan" in reason


def test_main_reads_exempt_envs_and_environment(tmp_path, monkeypatch):
    # Pins that both SHIPMATE_GATE_EXEMPT_ENVS and SHIPMATE_ENV reach decide(). The env is
    # deliberately not review-exempt, so the refusal carries the exemption-aware message only if
    # both values arrived.
    pr_json = tmp_path / "pr.json"
    pr_json.write_text(json.dumps(PR_OK), encoding="utf-8")
    run_json = tmp_path / "plan_run.json"
    run_json.write_text(json.dumps(RUNS_OK), encoding="utf-8")
    out = tmp_path / "out.txt"
    out.touch()
    for key, value in {
        "PERMISSION": "write",
        "PR_JSON": str(pr_json),
        "PLAN_RUN_JSON": str(run_json),
        "GITHUB_OUTPUT": str(out),
        "REVIEW_DECISION": "REVIEW_REQUIRED",
        "SHIPMATE_ENV": "prod-eu",
        "SHIPMATE_GATE_EXEMPT_ENVS": "dev-eu",
    }.items():
        monkeypatch.setenv(key, value)
    az.main()
    text = out.read_text(encoding="utf-8")
    assert "authorized=false" in text.splitlines()
    assert (
        "reason=not authorized: PR review is required by the branch ruleset and has not been "
        "satisfied, and `environments.prod-eu.review` is not `false` in "
        "`.github/shipmate-config.yml`; obtain the required approving review(s), then comment "
        "the same command again."
    ) in text.splitlines()
    assert "environment=prod-eu" in text.splitlines()


def _main_output(tmp_path, monkeypatch, *, pr=PR_OK, plan_runs=RUNS_OK, **env):
    pr_json = tmp_path / "pr.json"
    pr_json.write_text(json.dumps(pr), encoding="utf-8")
    run_json = tmp_path / "plan_run.json"
    run_json.write_text(json.dumps(plan_runs), encoding="utf-8")
    out = tmp_path / "out.txt"
    out.touch()
    base = {
        "PERMISSION": "write",
        "PR_JSON": str(pr_json),
        "PLAN_RUN_JSON": str(run_json),
        "GITHUB_OUTPUT": str(out),
        "REVIEW_DECISION": "NONE",
        "SHIPMATE_ENV": "",
        "SHIPMATE_GATE_EXEMPT_ENVS": "",
    }
    base.update(env)
    for key, value in base.items():
        monkeypatch.setenv(key, value)
    az.main()
    return github_outputs(out)


def test_review_exemption_is_not_reported_when_a_later_requirement_refused(tmp_path, monkeypatch):
    # The exemption passed the review check and the apply was still refused, for want of a plan
    # run on the head, which is checked after it. The report claims permission to apply, so it
    # must not post over a refusal.
    parsed = _main_output(
        tmp_path,
        monkeypatch,
        plan_runs={},
        REVIEW_DECISION="REVIEW_REQUIRED",
        SHIPMATE_ENV="dev-eu",
        SHIPMATE_GATE_EXEMPT_ENVS="dev-eu",
    )
    assert parsed["authorized"] == "false"
    assert parsed["review_exemption"] == "false"


@pytest.mark.parametrize(
    ("decision", "environment", "exempt", "pr", "expected"),
    [
        # The exemption fired: this apply proceeds with no approving review, and the
        # comment-ops report is its only trace.
        ("REVIEW_REQUIRED", "dev-eu", "dev-eu", PR_OK, "true"),
        ("REVIEW_REQUIRED", "DEV-EU", "dev-eu", PR_OK, "true"),
        # Authorized, but not by the exemption -- an ordinary reviewed apply.
        ("APPROVED", "dev-eu", "dev-eu", PR_OK, "false"),
        ("NONE", "dev-eu", "dev-eu", PR_OK, "false"),
        # Not exempt at all.
        ("REVIEW_REQUIRED", "prod-eu", "dev-eu", PR_OK, "false"),
        ("REVIEW_REQUIRED", "dev-eu", "", PR_OK, "false"),
        # Bare apply: partitioned per env by apply-detect's bare form, which reports it.
        ("REVIEW_REQUIRED", "", "dev-eu", PR_OK, "false"),
        # Exempt from review, refused anyway (unmergeable). Reporting a permitted apply over
        # a refused one would be a false audit line.
        (
            "REVIEW_REQUIRED",
            "dev-eu",
            "dev-eu",
            {**PR_OK, "mergeable": False, "mergeable_state": "dirty"},
            "false",
        ),
    ],
)
def test_review_exemption_output_is_set_only_when_the_exemption_fired(
    tmp_path, monkeypatch, decision, environment, exempt, pr, expected
):
    parsed = _main_output(
        tmp_path,
        monkeypatch,
        pr=pr,
        REVIEW_DECISION=decision,
        SHIPMATE_ENV=environment,
        SHIPMATE_GATE_EXEMPT_ENVS=exempt,
    )
    assert parsed["review_exemption"] == expected


def test_apply_on_a_draft_is_refused_with_the_remedy():
    ok, reason = _decide(pr={**PR_OK, "draft": True})
    assert (ok, reason) == (False, DRAFT_REASON)


def test_apply_on_a_non_draft_is_unaffected():
    ok, reason = _decide(pr={**PR_OK, "draft": False})
    assert (ok, reason) == (True, "")


def test_draft_refusal_runs_after_the_permission_check():
    # A read-only commenter on a draft is told about the permission: the reason a commenter can
    # act on first, and the fail-fast order every check here relies on.
    ok, reason = _decide(permission="read", pr={**PR_OK, "draft": True})
    assert (ok, reason) == (False, _a1("apply", "read"))


def test_draft_refusal_runs_before_the_mergeable_check():
    # A draft with conflicts reports mergeable_state "dirty", so keying on that field, or
    # ordering the draft check after it, hides the draft.
    ok, reason = _decide(
        pr={**PR_OK, "mergeable": False, "mergeable_state": "dirty", "draft": True}
    )
    assert (ok, reason) == (False, DRAFT_REASON)


def test_unlock_on_a_draft_is_still_authorized():
    ok, reason = az.decide(
        permission="write",
        review_decision="",
        pr={**PR_OK, "mergeable": None, "mergeable_state": "unknown", "draft": True},
        plan_runs={},
        environment="dev-eu",
        verb="unlock",
    )
    assert (ok, reason) == (True, "")


def test_unlock_needs_only_write_access_and_a_same_repository_head():
    """Mutation: delete the `verb == "unlock"` early return in `decide()` (the merged pull
    request's null mergeability refuses the unlock)."""
    ok, reason = az.decide(
        permission="write",
        review_decision="",  # There is no decision at all.
        # The pull request is merged.
        pr={**PR_OK, "mergeable": None, "mergeable_state": "unknown"},
        plan_runs={},  # There is no reviewed plan.
        environment="dev-eu",
        verb="unlock",
    )
    assert (ok, reason) == (True, "")


def test_unlock_still_refuses_a_read_only_commenter():
    ok, reason = az.decide(
        permission="read",
        review_decision="APPROVED",
        pr=PR_OK,
        plan_runs=RUNS_OK,
        environment="dev-eu",
        verb="unlock",
    )
    assert (ok, reason) == (False, _a1("unlock", "read"))


def test_apply_is_unchanged_by_the_verb_default():
    # The apply path must not become laxer: same inputs as the unlock case above.
    ok, reason = az.decide(
        permission="write",
        review_decision="",
        pr={**PR_OK, "mergeable": None, "mergeable_state": "unknown"},
        plan_runs={},
        environment="dev-eu",
    )
    assert not ok


#: The fork-head refusals, hand-written: they are the sentences a commenter reads on a PR.
FORK_REASON = (
    "this pull request's head is in `someone/repo-example-stacks`; shipmate applies and "
    "unlocks only branches of this repository."
)
DELETED_FORK_REASON = (
    "this pull request's head is in a deleted repository; shipmate applies and unlocks only "
    "branches of this repository."
)
FORK_PR = {**PR_OK, "head": {"sha": "abc123", "repo": {"full_name": "someone/repo-example-stacks"}}}


@pytest.mark.parametrize("verb", ["apply", "unlock"])
def test_a_fork_head_is_refused(verb):
    """A fork's branch is not this repository's to apply or unlock, whatever else holds.

    Mutation: delete the head-repository condition in `_head_repo_reason` (both verbs authorize)."""
    assert _decide(pr=FORK_PR, verb=verb) == (False, FORK_REASON)


@pytest.mark.parametrize("verb", ["apply", "unlock"])
@pytest.mark.parametrize(
    "head",
    [{"sha": "abc123", "repo": None}, {"sha": "abc123"}],
    ids=["head-repo-null", "head-repo-missing"],
)
def test_a_head_in_a_deleted_repository_is_refused(verb, head):
    """REST reports a deleted fork's `head.repo` as null; that refuses rather than raising.

    Mutations: delete the head-repository condition (every case authorizes); drop `or {}` after
    `.get("repo")` (both cases raise AttributeError)."""
    assert _decide(pr={**PR_OK, "head": head}, verb=verb) == (False, DELETED_FORK_REASON)


def test_a_pull_request_with_no_base_repository_is_refused():
    """Mutation: compare only when `base.repo` is present (this case authorizes)."""
    pr = {key: value for key, value in PR_OK.items() if key != "base"}
    assert _decide(pr=pr) == (
        False,
        (
            "this pull request's head is in `ship-iac/repo-example-stacks`; shipmate applies "
            "and unlocks only branches of this repository."
        ),
    )


def test_a_same_repository_head_reaches_the_existing_checks():
    """Mutation: invert the head-repository comparison `!=` -> `==` (both cases get the fork
    refusal naming this repository)."""
    assert _decide(pr={**PR_OK, "draft": True}) == (False, DRAFT_REASON)
    assert _decide(pr=PR_OK, verb="unlock", plan_runs={}) == (True, "")


def test_the_fork_check_runs_after_the_permission_check():
    """Mutation: swap the `or` operands in `decide()` (the read-only commenter is told about
    the fork)."""
    assert _decide(permission="read", pr=FORK_PR) == (False, _a1("apply", "read"))


def test_unlock_with_review_exemption_does_not_produce_false_audit_line(tmp_path, monkeypatch):
    """unlock with review_decision="REVIEW_REQUIRED", the named env in exempt_envs and
    write permission authorizes, without the exemption. The exemption is an audit record of an
    apply without review, and unlock applies nothing, so it must not produce that audit
    line."""
    pr_json = tmp_path / "pr.json"
    pr_json.write_text(json.dumps(PR_OK), encoding="utf-8")
    run_json = tmp_path / "plan_run.json"
    run_json.write_text(json.dumps(RUNS_OK), encoding="utf-8")
    out = tmp_path / "out.txt"
    out.touch()
    for key, value in {
        "PERMISSION": "write",
        "PR_JSON": str(pr_json),
        "PLAN_RUN_JSON": str(run_json),
        "GITHUB_OUTPUT": str(out),
        "REVIEW_DECISION": "REVIEW_REQUIRED",
        "SHIPMATE_ENV": "dev-eu",
        "SHIPMATE_GATE_EXEMPT_ENVS": "dev-eu",
        "SHIPMATE_VERB": "unlock",
    }.items():
        monkeypatch.setenv(key, value)
    az.main()
    text = out.read_text(encoding="utf-8")
    assert "authorized=true" in text
    assert "review_exemption=false" in text


def test_apply_with_review_exemption_still_produces_audit_line(tmp_path, monkeypatch):
    # apply, not unlock, with review_decision="REVIEW_REQUIRED", the named env in exempt_envs
    # and write permission authorizes and records the exemption. Scoping the exemption to the
    # verb must not disable it for apply.
    pr_json = tmp_path / "pr.json"
    pr_json.write_text(json.dumps(PR_OK), encoding="utf-8")
    run_json = tmp_path / "plan_run.json"
    run_json.write_text(json.dumps(RUNS_OK), encoding="utf-8")
    out = tmp_path / "out.txt"
    out.touch()
    for key, value in {
        "PERMISSION": "write",
        "PR_JSON": str(pr_json),
        "PLAN_RUN_JSON": str(run_json),
        "GITHUB_OUTPUT": str(out),
        "REVIEW_DECISION": "REVIEW_REQUIRED",
        "SHIPMATE_ENV": "dev-eu",
        "SHIPMATE_GATE_EXEMPT_ENVS": "dev-eu",
        "SHIPMATE_VERB": "apply",
    }.items():
        monkeypatch.setenv(key, value)
    az.main()
    text = out.read_text(encoding="utf-8")
    assert "authorized=true" in text
    assert "review_exemption=true" in text


def test_no_plan_run_id_output(tmp_path, monkeypatch):
    # Each cell applies from the run its own apply check records, so a single run id for the
    # whole command is not merely unused: a consumer wiring it would apply cells from a run that
    # never planned them.
    assert "plan_run_id" not in _main_output(tmp_path, monkeypatch)


@pytest.mark.parametrize(
    ("decision", "environment", "expected"),
    [
        ("NONE", "prod-eu", True),
        ("NONE", "dev-eu", False),
        ("NONE", "DEV-EU", False),
        ("APPROVED", "prod-eu", False),
        ("REVIEW_REQUIRED", "prod-eu", False),
    ],
)
def test_review_not_required_decision_table(decision, environment, expected):
    """dev-eu holds `review: false`; prod-eu is under review.

    Mutation: compare `review_decision != "NONE"` -- the three prod-eu rows flip.
    Mutation: drop `.casefold()` -- the `DEV-EU` row is named."""
    assert az._review_not_required(decision, environment, frozenset({"dev-eu"})) is expected


@pytest.mark.parametrize(
    ("decision", "environment", "expected"),
    [
        ("REVIEW_REQUIRED", "dev-eu", True),
        ("REVIEW_REQUIRED", "DEV-EU", True),
        ("REVIEW_REQUIRED", "prod-eu", False),
        ("NONE", "dev-eu", False),
        ("APPROVED", "dev-eu", False),
    ],
)
def test_review_exemption_decision_table(decision, environment, expected):
    """dev-eu holds `review: false`; prod-eu is under review.

    Mutation: drop the `in exempt_envs` clause -- the prod-eu row goes true.
    Mutation: drop `.casefold()` -- the `DEV-EU` row goes false."""
    assert az._review_exemption(decision, environment, frozenset({"dev-eu"})) is expected


def test_permission_reason_names_the_given_subject_and_retry():
    """The auto apply's wording; the policy is the commenter's.

    Mutations: write `the commenter` back into the `read` refusal; into the unreadable one; into
    the unadmitted one; write `comment again` back for `retry`."""
    kw = {
        "subject": "the autoplan's actor @k3np",
        "retry": "push again, or a writer comments `shipmate apply`",
    }
    assert [az._permission_reason(p, "apply", **kw) for p in ("read", "", "maintain", "write")] == [
        (
            "not authorized: `shipmate apply` needs write access to this repository, and the "
            "autoplan's actor @k3np's permission is `read`."
        ),
        (
            "not authorized: could not read the autoplan's actor @k3np's permission on this "
            "repository, so `shipmate apply` was not run. This run's log has the API response; "
            "push again, or a writer comments `shipmate apply`."
        ),
        (
            "not authorized: `shipmate apply` needs write access to this repository, and GitHub "
            "reported the autoplan's actor @k3np's permission as `maintain`, which this engine "
            "does not admit."
        ),
        None,
    ]


@pytest.mark.parametrize("state", ["unknown", ""])
def test_a_mergeability_still_computing_keeps_the_commenters_remedy_by_default(state):
    """Only `apply-detect`'s auto form passes `retry`. Mutation: `, then comment` for ` and
    comment` in `_ready_reason` -- red."""
    assert az._ready_reason({**PR_OK, "mergeable": None, "mergeable_state": state}) == (
        "GitHub is still computing this PR's mergeability; wait a moment and comment the "
        "same command again."
    )
