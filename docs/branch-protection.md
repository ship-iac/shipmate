# Recommended branch protection

This page is the settings shipmate needs to enforce apply-before-merge.
`docs/hardening.md` is its companion: who can make the engine act at all, and
the settings that bound that.

shipmate does no gating in workflow logic. Where the GitHub plan offers
rulesets (a public repository, or a private one on Pro, Team or Enterprise),
GitHub branch protection enforces the apply-before-merge guarantee by requiring
one aggregate check. A private repository on GitHub Free has neither rulesets
nor branch protection, so nothing enforces it there (§Note: free-tier private
repos). The settings:

- **Require the status check `shipmate / gate` (verbatim), and only that check.**
  The per-unit `shipmate / plan / <env> / <stack>` (plan) and
  `shipmate / apply / <env> / <stack>` checks come and go as stacks and environments
  change. Requiring the single
  `shipmate / gate` roll-up means the required-checks list never needs
  editing when a stack or environment is added or removed.
- **Require branches to be up to date before merging (strict).** Plans run
  against the pull request's branch tip, not against a merge commit, so a
  plan can describe a base the branch has not seen. Strict protection makes a
  pull request current with the base before it can merge. It gates merging
  and nothing else. It does not gate the apply path. Plan detect diffs
  from the merge base, so a stale branch plans only the stacks its own commits
  change. A changed stack that main also changed since the branch left it, or
  every changed stack when the merge of main into the branch conflicts, is not
  planned: it is behind, its apply check reads `Behind <base>: update the
  branch`, the gate stays `pending`, and every apply refuses or holds
  it, since its plan was made without main's change. Update the branch from the
  base and push to plan it. The behind check and its `pending` hold need
  `detect` to succeed: after a failed `detect` the gate is `failure`, no behind
  cell gets an apply check, and, when the merge of the base conflicts, the held
  plan comment states the conflict once.

A merge the gate did not hold, by a bypass actor or where no ruleset requires
the gate, starts no apply; [`concepts.md`](concepts.md) §Apply before merge says
what it leaves.

`shipmate / gate` is written on the PR head commit by `scripts/gate-status`,
through `actions/summary` (the plan run) and `actions/gate-refresh` (an
apply's gate write, and `plan.yml`'s `retarget` and `gate-hold`), and resolves to:

| State | gate | Merge |
|-------|-----------|-------|
| `detect` failed with an `::error::` line (a refusal, an `hcl-check` failure, or a failed tool or API call) | `failure` — "`detect failed: <the first error of the ::error:: message, its lines joined by spaces>`", cut to 140 characters | blocked |
| `detect` failed without an `::error::` line (a crash with none) | `failure` — "`change detection did not succeed (<result>); fix the shipmate / plan / detect job before merging`" | blocked |
| A plan cell failed | `failure` — "`shipmate / plan / <env> / <stack> has no plan summary; fix its plan or re-plan`", "`shipmate / plan / <env> / <stack> and <N> more have no plan summary; fix their plans or re-plan`", or, when no cell without a summary is known or the named text passes 140 characters, "`plan incomplete (plan job: failure); fix the failing plan checks before merging`" | blocked |
| The plan summary could not read the head's gate statuses or apply checks, or build the checks to publish | `failure` — "`re-plan this pull request (comment shipmate plan or push): its plan run ended before writing a final gate`" | blocked |
| A plan run is publishing its apply checks | `pending` — "`Plan run <id> holds this while it publishes; if that run has ended, re-plan (comment shipmate plan or push)`", written when it downloaded a cell summary or has an apply check to publish, a behind cell's included, or lists a behind cell the reader accepts after a `detect` that did not succeed | blocked; no apply greens it |
| The pull request's base branch changed (`plan.yml`'s `retarget`, before anything plans), unless a newer plan run holds the gate | `pending` — the publish hold above, naming the base-change run | blocked; no apply greens it |
| A plan summary found the pull request on a base branch other than the one it planned against, after it wrote its publish hold | no write: its publish hold (`pending`) stays until the next plan run replaces it: the base change's own run when it re-plans the pull request, a push or `shipmate plan` | blocked |
| The plan job was cancelled and the run was not, while this run's publish hold is the newest gate | `failure` — "`re-plan this pull request (comment shipmate plan or push): its plan job was cancelled before it published`" | blocked |
| The summary job failed after the publish hold, a lost runner included, while this run's publish hold is the newest gate | `failure` — "`re-plan this pull request (comment shipmate plan or push): its plan summary failed before it published`" | blocked |
| The summary job failed or the plan job was cancelled before any publish hold | the head keeps its earlier gate | as that gate allows (none: blocked, the required check never arrives) |
| The plan run was cancelled while its `publish` or `summary` job waited for the gate-writer queue or ran | no write: `gate-hold` skips on a run cancel. The head keeps its earlier gate, the publish hold (`pending`), or this run's final write, by when the cancel landed | as that gate allows; the publish hold blocks |
| The plan summary was cancelled and its run was not, for example at a full gate-writer queue for the head | `failure` — "`re-plan this pull request (comment shipmate plan or push): its plan summary was cancelled before it published`" | blocked |
| `detect` succeeded but its behind report did not arrive or is malformed | `failure` — "`the behind cells were not reported, so this run's evidence is unknown; re-plan before merging`" | blocked |
| `detect` and the plan job succeeded, but the cell summaries read are not one for each planned cell | `failure` — "`re-plan this pull request (comment shipmate plan or push): <n> cell(s) planned but <m> cell summary/summaries read`", or, when the count is right, "`re-plan this pull request (comment shipmate plan or push): a planned cell has no plan summary`" | blocked |
| The plan summary reported no cell count or pending flag (a defensive hold: the gate step runs only after the step that writes them succeeded) | `failure` — "`the cell summaries were not counted, so this run's evidence is unknown; re-plan before merging`" | blocked |
| A changed cell's stack was changed by the base since the branch left it, or the merge of the base conflicts | `pending` — "`<n> cell(s) behind <base>; update the branch from <base>`" | blocked |
| Plans succeeded, applies still pending | `pending` | blocked |
| Nothing for this run to apply, but an earlier plan's apply check is still open on the head | `pending` — "`an earlier plan's <n> apply check(s) are still open on this head; push a commit to re-plan`", or "`could not read this head's apply checks; push a commit to re-plan`" | blocked |
| Every apply check was done when an apply ended, the gate was not already `success`, no hold stands, and the apply found a live plan run ([`../CONTRACT.md`](../CONTRACT.md) §Comment-ops, "The aggregate gate", defines live) | `pending` — "`All applies are done. Plan run <id> was still running. If it ended and this is still pending, comment shipmate plan`" | blocked |
| Every apply check was done when an apply ended, the gate was not already `success`, no hold stands, and the apply found no live plan run and could not read both lists whole | `pending` — "`All applies are done, but the plan runs of this commit could not be read. Comment shipmate plan`" | blocked |
| Nothing left to apply, and no row above applies | `success` | allowed |

`shipmate / gate` is a commit status, not a check-run (it is commit-scoped,
so a commit that carries two plan runs — draft→ready, or a rapid re-push —
cannot strand the gate in a stale check-suite). A ruleset
`required_status_checks` entry matches a commit status by `context` exactly as
it matches a check-run.

## Reproducible ruleset (GitHub Pro / Team / Enterprise, or a public repo)

Create it after the pull request adding `.github/workflows/shipmate.yml` merges:
before then no pull request can produce `shipmate / gate`, so the ruleset blocks
the first one.

Whether a `shipmate-gate` ruleset exists decides the command. A
`scripts/onboard` run may have created one carrying the gate rule alone, and a
`POST` under a name already taken answers HTTP 422. Read its id first; it is
empty when no such ruleset exists:

```bash
id=$(gh api repos/<owner>/<repo>/rulesets \
  --jq '.[] | select(.name == "shipmate-gate") | .id')
```

Write the body outside the checkout. An untracked file left there shows up as
something to commit and trips `git-untracked`
([`setup-reference.md`](setup-reference.md) §Working-tree files):

```bash
ruleset="${TMPDIR:-/tmp}/ruleset.json"
cat > "$ruleset" <<'JSON'
{
  "name": "shipmate-gate",
  "target": "branch",
  "enforcement": "active",
  "conditions": { "ref_name": { "include": ["~DEFAULT_BRANCH"], "exclude": [] } },
  "rules": [
    { "type": "required_status_checks",
      "parameters": {
        "required_status_checks": [ { "context": "shipmate / gate", "integration_id": <SHIPMATE_APP_ID> } ],
        "strict_required_status_checks_policy": true
      } },
    { "type": "pull_request",
      "parameters": {
        "required_approving_review_count": 1,
        "require_code_owner_review": true,
        "dismiss_stale_reviews_on_push": true,
        "require_last_push_approval": true,
        "required_review_thread_resolution": false
      } },
    { "type": "non_fast_forward" },
    { "type": "deletion" }
  ]
}
JSON
```

The `pull_request` rule must cover every branch a pull request may use as a base,
not only `~DEFAULT_BRANCH`: a pull request into an uncovered branch has no review
decision, which the apply path reads as no review required. Put that rule in a
second ruleset whose `include` is `["~ALL"]`, or list each base branch here. A
ruleset that covers `shipmate/drift/**` must let the App write there
([`hardening.md`](hardening.md) §3–5).

This body is the team posture. For a single maintainer, set
`required_approving_review_count` to `0` and turn `require_last_push_approval` off
(the single-maintainer paragraph below has why). Turning `require_code_owner_review`
off as well makes `shipmate doctor` warn on every run; `docs/hardening.md` §3–5 names
the cost.

When `$id` is non-empty, replace that ruleset by its id. The `PUT` replaces the
ruleset with the body, so carry any bypass actors it already holds into the
body as its `bypass_actors` array first. Read them with:

```bash
gh api "repos/<owner>/<repo>/rulesets/$id" --jq .bypass_actors
```

Then send the body:

```bash
gh api -X PUT "repos/<owner>/<repo>/rulesets/$id" --input "$ruleset"
```

`scripts/onboard` checks only the `shipmate / gate` entry, so its next run
reports the widened ruleset `ok` while that entry keeps the App's
`integration_id` and `strict_required_status_checks_policy: true`.

When `$id` is empty, create the ruleset:

```bash
gh api -X POST repos/<owner>/<repo>/rulesets --input "$ruleset"
```

`strict_required_status_checks_policy: true` is the "require branches up to date"
setting above.

The `pull_request` rule is what `shipmate doctor`'s review-rule probe checks, and
`require_code_owner_review` is the half of it a leaked App private key cannot
satisfy — an App cannot be a CODEOWNER. It only bites for changed files a
`CODEOWNERS` entry actually covers, so keep an entry covering the paths the IaC
and the workflows live in.

**A single maintainer cannot merge with `require_last_push_approval` on, at
any approval count.** The pusher cannot approve their own last push, so even at
`required_approving_review_count: 0` nobody is left to approve, and `shipmate
doctor` warns. The sole-maintainer posture is two values:
`required_approving_review_count: 0` and `require_last_push_approval` off. At that
count keep `require_code_owner_review` on. Measured 2026-10-11 at count 0 with one
individual code owner: GitHub required no code-owner review on a pull request that
owner authored, so it merged, and held one someone else opened changing an owned
file until the owner approved. The same rule holds a pull request opened with a
leaked App key, when it changes an owned file. Two gaps stay open at count 0: a pull
request changing only files no `CODEOWNERS` entry covers needs no review from
anyone, and, inferred rather than measured, a commit someone else pushes onto the
maintainer's own pull request is not held, since the pull request's author still
owns the files and last-push approval is off. Team-owned paths and the exemption at
count 1 or more were not measured.

**Own the environment table and `CODEOWNERS` itself.** The role, service account or Azure client a cell uses is a line
in `.github/shipmate-config.yml` on the default branch, not a GitHub Environment
variable, so changing it is a pull request rather than a repository-settings
change. That holds for a value the file writes out, not for one it takes from `{vars: NAME}`
([`hardening.md`](hardening.md) §7–9). At count 0, a pull request changing that file with no `CODEOWNERS` entry
covering it needs no review at all, a leaked App key's included, and so does one
removing that entry from an unowned `CODEOWNERS`. Add `/.github/shipmate-config.yml`
and `/.github/CODEOWNERS` to `CODEOWNERS` on their own pull request: GitHub
reads `CODEOWNERS` from the base branch, so an entry added beside a role change
does not apply to that change.

Before changing `required_approving_review_count` to `0`, read
`docs/hardening.md` §3–5. That page has the reasoning for each of these rules;
this block is its recommendation made pasteable.

`<SHIPMATE_APP_ID>` is the numeric GitHub App id — the same value stored in
the `SHIPMATE_APP_ID` repo/org variable (see `docs/github-app.md` step 2).
Pinning `integration_id` makes the required check match a `shipmate / gate`
status only when it was authored by that specific App installation: a
status of the same name posted by `GITHUB_TOKEN` (the `github-actions`
identity) or by any other GitHub App does not satisfy the rule and the PR
stays blocked. Without this pin, the ruleset only matches on `context` and
any identity that can post a commit status with that exact context string
can satisfy the required check. The pin binds the merge only. The engine makes
a separate check with the same effect when it reads the gate:
`scripts/gate-status` counts only the `shipmate / gate` statuses whose creator
is the shipmate App's bot user, compared by user id, so a status of that name
from another identity neither holds the gate nor hides a hold.

`shipmate doctor`'s report and its authorization are in `troubleshooting.md`.

**Environment setup.** [`setup-reference.md`](setup-reference.md) §Environments
has the `<env>-plan` environments and `shipmate-engine`;
[`setup-reference.md`](setup-reference.md) §Environment setup has the
`<env>-apply` environments.

## Review policy for `shipmate apply`

shipmate delegates review policy to the branch ruleset and imposes no approval
rule of its own. `shipmate apply` does not apply an environment while GitHub's
`reviewDecision` is `CHANGES_REQUESTED`, or `REVIEW_REQUIRED` unless the
environment's entry holds `review: false`; `../CONTRACT.md` §Comment-ops states
which forms refuse and which hold. (If the decision
cannot be determined at all — a wiring failure, never a policy state — apply
fails closed rather than proceeding unreviewed.)

- **Sole-maintainer mode** (`required_approving_review_count: 0`, with
  `require_last_push_approval` off; §Reproducible ruleset has the two values
  and why): `shipmate apply` needs no approving review (a one-person repo can never self-approve
  on GitHub) — but a `CHANGES_REQUESTED` review still blocks apply until
  resolved. `shipmate doctor` names each environment under review when it can
  read the default branch's table, in a note while code-owner review is on and in
  a warning while it is off: `review` can only relax an existing review
  requirement, never create one, so an environment under review is held only where a
  code-owner review is required for the changed files.
- **Team mode** (`required_approving_review_count` ≥ 1 and/or code-owner
  review): GitHub enforces the approval count / CODEOWNERS / last-push-approval.
  `shipmate apply` stays blocked until `reviewDecision` clears — for every
  environment, unless some are exempted (next bullet). No shipmate
  config — set it on the ruleset (the `pull_request` rule).
- **Team mode with named environments exempted** (`review: false`): the
  ruleset requirement is repository-wide, so `review: false` on an
  environment's entry in `.github/shipmate-config.yml` lets `shipmate apply` apply
  that environment without an approving review while the merge still needs one
  ([`setup-reference.md`](setup-reference.md) §"Applying chosen environments
  without an approving review"). What it exempts and what still blocks an apply
  is in `../CONTRACT.md` §Comment-ops, and what it costs against the
  deployment-side gate in `hardening.md` §3–5.
- **Per-environment approval** — which environments require a human is your
  policy to set, per environment (production only, every apply environment, or
  anything between; `hardening.md` #6 states the trade-off). Configure it with
  required reviewers on the `<env>-apply` GitHub Environment, not in the ruleset
  (`setup-reference.md` §Environment setup has those settings). This gates every `shipmate apply`, which runs against the apply environment;
  nothing applies after the merge. An
  env holding `split: false` cannot be gated this way (`hardening.md` §6).
  - Deployment approvals differ from PR reviews: a reviewer can approve
    their own deployment by default, so a sole maintainer still gets a
    confirm-step on a gated environment. Tick "Prevent self-review" on the
    environment for genuine four-eyes once there's a team.
  - Pair a reviewer-gated production env with `apply_mode: targeted` on its entry in
    `.github/shipmate-config.yml` so the bare `shipmate apply` skips it and
    it is only ever applied via the targeted `shipmate apply <env>` (which
    then pauses for the environment reviewer).
- **Private-repo caveat:** required reviewers and wait timers need Enterprise
  on a private repository.
  `hardening.md` §Plan prerequisites has the per-row table and the posture left
  without a reviewer gate.

## Note: free-tier private repos

On a free-tier private repo `scripts/onboard` reports `unavailable gate ruleset`,
`shipmate doctor` reports a notice, and shipmate runs without merge enforcement:
every writer is trusted with the App key and each environment's apply privileges
([`hardening.md`](hardening.md) §Plan prerequisites).
