# Recommended settings (hardening)

`docs/branch-protection.md` covers the settings shipmate *needs* to function.
This page covers the settings that decide who can make the engine do things.

| To | Read |
| --- | --- |
| Set up a repository, setting by setting | [Checklist](#checklist) |
| Limit who can push, and to which paths | [1. Write access](#1-write-access), [2. Restrict pushes that touch executable paths](#2-restrict-pushes-that-touch-executable-paths) |
| Set the merge rules | [3–5. Branch ruleset](#35-branch-ruleset) |
| Require a person's approval before an apply | [6. Environment reviewers — the gate on each apply](#6-environment-reviewers--the-gate-on-each-apply) |
| Scope cloud credentials to one environment and path | [7–9. Credentials](#79-credentials) |
| Limit workflow tokens, fork runs and third-party actions | [10–12 and 20. Actions settings](#1012-and-20-actions-settings) |
| Keep the App key out of a branch's reach | [13–14. The App](#1314-the-app), [16. The `shipmate-engine` environment](#16-the-shipmate-engine-environment) |
| Limit what stays readable after a run | [15. Retention and disclosure](#15-retention-and-disclosure) |
| See which secrets and values the engine is given | [What the engine receives from your repository](#what-the-engine-receives-from-your-repository) |
| See what ties a plan to the pull request's head, and an apply to the reviewed plan text | [The commit a plan run states](#the-commit-a-plan-run-states), [The plan text a reviewer approves](#the-plan-text-a-reviewer-approves) |
| See what forks and people without push access can do | [Contributors without push access](#contributors-without-push-access) |
| See what a plan or apply job can reach | [What pull-request code holds](#what-pull-request-code-holds) |
| Know the risks that remain | [What none of this fixes](#what-none-of-this-fixes) |

All of it starts from one fact.

**Push access to a consumer repository is authority over the engine.**

A branch may carry its own workflow files. GitHub runs them, with whatever
secrets that job's own environment bindings grant, on push — before a pull
request exists, before review, and before `CODEOWNERS` applies.
`SHIPMATE_APP_PRIVATE_KEY` itself is out of reach this way, so a branch-pushed
workflow mints no App token, writes no gate status the required check or the
engine counts (row 3), submits no App review and
completes no apply check (row 16; `docs/github-app.md` §Key-exposure boundary)
— but the gate's verdict is still computed from artifacts the branch's own plan
run produced (see "What none of this fixes"). It can still dispatch the apply
and unlock verbs with its own `GITHUB_TOKEN`, which `apply.yml`'s `run` job
and `unlock.yml`'s `guard` job pass as a bot actor. The apply dispatch is bound
to a pull request: the `review` and `detect` jobs each refuse it unless the pull request is open,
not a draft, from this repository, and its head commit is the dispatched `ref`,
and detect refuses a cell whose apply check records another pull request or
none (`CONTRACT.md` §Comment-ops). An apply dispatch that passes `review`
holds its pull request's apply queue for its whole run, so the pull request's
other apply runs wait behind it; sending one needs write access to the
repository. Any bot-actor apply dispatch with a canonical `pr_number` takes a
slot in that queue once `run`'s condition passes it, before `review` claims its
comment or refuses it, and holds the queue while its `detect` runs before it
ends, so a flood of 101 such dispatches into an idle group (one runs, 100
wait), or 100 behind a run already holding it, makes a real `shipmate apply` arrive at a full queue and be
cancelled. Both the flood and the single held run need write access to the
repository. `apply.yml`'s `queue` job never cancels such a run: it cancels only
runs whose `actor` is the shipmate App's bot login, and it writes nothing, no
cancel and no reply, unless its own run's `actor` and `triggering_actor` are both
that login; its reply names such a run as one shipmate did not dispatch.
The run holding the queue replies only to a waiting run whose `actor` is that
login, and writes under the same rule for its own run (`CONTRACT.md`
§Comment-ops, "One apply run per pull request"). The unlock dispatch is not bound: it takes
`{environment, ref}` and runs `tofu init` over that ref inside `<env>-apply`
with OIDC. It escalates nothing beyond a comment-time `shipmate unlock`, which
needs only write access and runs the same init over a pull request head; write
access and the `<env>-apply` environment's reviewers bound both. It can also
dispatch `verb: auto`, which `run`'s condition passes and `detect` refuses: an `auto` run
must run as the shipmate App's own bot login, compared whole, and a
`GITHUB_TOKEN` dispatch runs as `github-actions[bot]` (`CONTRACT.md`
§`apply_mode: auto`).

Beyond those dispatches, two things a branch-pushed workflow *can* still do,
absent the rest of this checklist:

- declare `environment: <env>-apply` itself and claim that environment's cloud
  credentials directly, whenever that environment's deployment branch policy
  admits a branch other than the default branch (row 17 restricts it to the
  default branch alone);
- run arbitrary code inside whatever a *plan* environment holds, since a plan
  job executes branch content by design regardless of anything below (§7–9,
  "What none of this fixes").

The arbitrary-code-execution residual is upstream of any workflow shipmate
ships — nothing in the engine can prevent it. The settings below close the
apply-environment path and limit who can reach even the residual one.

Fork pull requests are outside this, and are refused outright — the engine will
not plan a pull request whose head repository is not this repository, and it
refuses by default when the head repository could not be read at all (see
"Contributors without push access").

**The question is never the trigger but the shape.** `pull_request_target` is
how the engine reaches the App key. `entry.yml`'s `plan` job runs on
`pull_request_target`, which runs the default branch's workflow at the
default-branch ref, whatever the pull request's base — the ref
`shipmate-engine`'s default-branch-only policy trusts. (The other trigger that
reaches it, the `workflow_dispatch` a commented `shipmate plan` sends, also
evaluates at the default branch and raises the same question with the same answer;
see "Contributors without push access".) That ref choice is deliberate: it is
what lets the plan run's trusted `publish` and `summary` jobs mint an App token and write the
`shipmate / gate` status. What makes it safe is a property of those jobs, not of
the trigger: they execute no *consumer* repository content. They are part of the
engine's own reusable workflow, and they check out nothing. A consumer cannot add
a checkout, because they do not own those jobs' steps. The two jobs that *do*
check out the pull request's head — `detect` and `plan` — reach no App key:
`detect` binds no environment, and `plan` binds only the environment of the
cell it is planning, `<env>-plan`, or the bare `<env>` under `split: false`,
which then holds the apply credential (§7–9). Whatever that environment holds is
executed against by branch content — the standing residual this page opens
with, unchanged by this trigger. "What pull-request code holds" lists it, and
what the apply and unlock cells hold.

The dangerous shape is the same trigger without that separation: a workflow
that checks out or otherwise acts on the pull request's own content inside a job
that names a credentialed environment — one holding the App key, or cloud
credentials. "Names an environment" is not the criterion; which environment is.
A ref the policy trusts, executing input it doesn't, is the no-push-access
version of the attack this page opens with. It is reachable regardless of the
fork refusal above, which only governs the plan path. That is the shape a
labeler or commenter workflow usually takes — don't add one to a repository that
holds the App key. `shipmate doctor` warns for every workflow file declaring the
trigger except `shipmate.yml`, matched by exact name. Every trigger the engine
uses lives in that one file, except each drift file's own `schedule` and
`workflow_dispatch`, so what separates the engine's routes is not which file
holds which trigger but each `entry.yml` job's `if:` — a `pull_request_target`
event selects the `plan` job, or on `closed` the `release` job, and no other;
`test_entry_workflow.py` pins each expression whole. The `shipmate` job's
`permissions:` block is the ceiling of every event, `pull_request_target`
included: it is the union of what any engine job requests, wider than the plan
path needs, and each `entry.yml` job narrows its own grant to what its callee
requests (`test_entry_workflow.py` pins each). doctor's `shipmate.yml` probe
compares the whole file against the fence `getting-started.md` publishes, while
the file pins the engine commit doctor runs from. See
"Contributors without push access" for the trade-off that follows.

## Checklist

| # | Setting | Where | Closes |
|---|---------|-------|--------|
| 1 | Write access only for people trusted to apply | Repo/team access | Everything below is downstream of this |
| 2 | Push ruleset restricting `.github/workflows/**` *and every other path a workflow executes* | Repo/org ruleset (push target) | Branch-authored workflows |
| 3 | Required check `shipmate / gate` with `integration_id`, strict | Branch ruleset | A *third party* posting `shipmate / gate` under another identity: any token with `statuses: write` can post that context, and the pin keeps such a status from satisfying the required check. The engine ignores it on its own side (`scripts/gate-status` counts only the statuses the shipmate App's bot user created), so it neither holds the gate nor hides a hold |
| 4 | ≥1 approving review, code-owner review, dismiss stale, require approval of most recent push | Branch ruleset | Self-merge; the code-owner review is unforgeable at merge time (an App cannot be a `CODEOWNERS` entry) *provided a `CODEOWNERS` entry actually covers the IaC paths* — the rule is a no-op for changed files with no owner — and the approval *count* never is |
| 5 | Block force-push and deletion on the default branch | Branch ruleset | History rewrite after apply |
| 6 | Required reviewers + "Prevent self-review" on the `<env>-apply` environments you decide to gate (§6 states the trade-off; the choice is yours) — on a private repository this rule needs Enterprise, see "Plan prerequisites" | Environment | Unforgeable at apply time, on each environment you apply it to |
| 7 | Cloud credentials scoped to the environment that needs them — the OIDC path's AWS role, Google Cloud service account or Azure client named by the identity each environment's entry names in the environment table; any residual static key as an environment secret — never repo- or org-level | Environment table (role, service account, client); Environment (secret) | Repo-wide exposure (for a secret, bounded *only* on an environment that also carries row 6; for the role, service account or client the table's resolution rule is the scoping — see §7–9) |
| 8 | Plan environments (`<env>-plan`; under `split: false` the bare `<env>`, which must hold the apply credential instead — §7–9) hold the least a plan can run with, and no approval rules: on AWS a read-only, blast-radius-free role; on Google Cloud a service account that also creates state objects and deletes locks ([`gcp.md`](gcp.md) §State access), so it is neither; on Azure an application that only reads, so a new stack needs its first state created ([`azure.md`](azure.md) §The first state of a stack); any branch policy must admit the default branch, where shipmate runs plan cells — a plan environment a Google service account or an Azure client is bound to and a shared environment must each carry one: for the shared one, a custom policy naming the default branch is row 17 doing real work (see below) — ideally no secret at all (`shipmate doctor` reports what it finds) | Environment | Plan-time code execution |
| 9 | OIDC instead of static keys, with an `environment:` claim condition on each AWS role and a binding to one exact subject per GitHub Environment on each Google Cloud service account and each Azure client | Cloud IdP | Long-lived credential theft — and, since every cell-running job (plan, drift, apply, unlock) can mint an OIDC token whether or not an account resolves, this condition or binding is the only thing that decides which role, service account or client any of them may use (see §7–9). Under `split: false` it separates nothing: both tokens carry the same `environment:` claim |
| 10 | Default `GITHUB_TOKEN` = read-only; Actions may not approve PRs | Settings → Actions | Token privilege creep |
| 11 | Require approval for all outside collaborators' workflow runs | Settings → Actions | Drive-by fork execution |
| 12 | Allowed-actions list (this engine, `ship-iac/shipmate/*@*` as `onboard` prints it, + the third-party actions the engine itself pulls in, not only the ones your own workflows name) | Settings → Actions | Supply chain |
| 13 | One App per trust domain; key as a per-repository `shipmate-engine` environment secret | App registration | Cross-repo blast radius |
| 14 | Rotate the App key when push access is revoked | Runbook | Ex-member with a copied PEM |
| 15 | Shorten Actions retention | Settings → Actions | `shipmate doctor` report disclosure |
| 16 | `shipmate-engine` Environment exists, deployment branch policy restricted to the default branch | Environment | Repository-secret App key readable by any branch |
| 17 | Deployment branch policy restricted to the default branch on every `<env>-apply` | Environment | Branch-authored workflow claiming apply-environment secrets directly |
| 18 | An identity named by each environment you want cloud access from, with a separate `plan` and `apply` role (`aws`), service account (`gcp`) or client (`azure`) in `.github/shipmate-config.yml` (§7–9) | Environment table | Opting in per environment. An identity names its roles, service accounts or clients once and is picked up by every environment that names it, so one edit to `identities.<name>` retargets every environment carrying `identity: <name>`; `shipmate doctor`'s roles lines show what the branch's table resolves for each environment, and in them a referenced value shows as comment-ops resolves, where a `shipmate-engine` Environment variable of the same name wins; a cell never reads that variable. Which job may use an account is bounded by the role's own trust policy, the service account's binding or the client's federated credential (§7–9). The table is default-branch content, so naming one is an ordinary pull request under row 4 rather than a settings change, unless its value is a `{vars: NAME}` reference (§7–9) — and row 4's code-owner half is a no-op unless a `CODEOWNERS` entry covers `/.github/shipmate-config.yml` (`branch-protection.md`) |
| 19 | `id-token: write` on `shipmate.yml`'s `shipmate` job and on each drift file's `drift` job | Consumer workflow YAML | Nothing — it is required: GitHub caps a called workflow's permissions at each `uses:` boundary, so without it every plan, drift, apply and unlock run fails at workflow-resolution time, cloud or not |
| 20 | Require actions to be pinned to a full-length commit SHA | Settings → Actions | A tag or branch ref moving under a workflow that was pinned only by convention |
| 21 | Row 4's `pull_request` rule targets every branch a pull request may use as a base (for example `~ALL`) | Branch ruleset | An unreviewed apply: a pull request into a branch no review rule covers has no review decision, which the apply path reads as no review required |
| 22 | On a public repository, a repository Actions event policy for `.github/workflows/shipmate.yml` alone, enforcement active, allowing exactly the `on:` events of the published `shipmate.yml` ("What pull-request code holds") | Settings → Actions → Policies | Nothing — it is required: from 2026-12-02 GitHub blocks `pull_request_target` in a public repository without one, so no autoplan or `release` run starts. A private or internal repository needs none. `scripts/onboard` creates it only after conclusive reads, when its name is free and the default branch holds `shipmate.yml` equal to the fence, pins aside, and checks only that an existing one allows shipmate's events: it reports `ok` for one that also names other workflows or allows more events |

Rows 6 and 17 name `<env>-apply`, and rows 7 and 18 the credentials bound to
it, in the default split naming (`<env>-plan` + `<env>-apply`). A logical env
whose `environments.<env>` entry holds `split: false` binds one bare `<env>` on
both paths instead (CONTRACT.md §Env model). On such an environment:

- **Row 6 is forfeited.** A protection rule gates every job that binds the
  environment, with no per-job filter, so a wait timer stalls the plan cells
  and every drift sweep covering it just as a reviewer does (§6). The reviewer gate is
  not relocated, it is gone, and rows 7 and 18 then place credentials on an
  environment plan-time code reaches.
- **Row 17 still works, conditionally (§6).** A custom deployment branch policy
  naming only the default branch admits plan cells (shipmate runs them at the
  default branch, whatever the pull request's base), a drift sweep covering it
  when scheduled or dispatched at the default branch, and the apply, while still
  refusing a branch-authored workflow that names the environment — the control
  row 17 exists for. A protected-branches policy refuses the plan cells when the
  default branch has no branch protection rules while another branch has; when
  the repository has no branch protection rules, it admits every branch and
  gives none of row 17's protection. On a repository that protects its default
  branch with a ruleset only, a protected-branches policy admitted a branch no
  rule covers. The apply and unlock pre-flight therefore refuses a shared
  environment whose policy is not a custom policy; it does not read which
  branches the custom policy names.

### Plan prerequisites

Rows 3–6 and 21 are not configurable on every GitHub plan. Check them before
you design a posture on one, because the checklist reads as if every row were
always available and row 6 is the one a production posture usually rests on.
Row 22's cells mean something else: whether the policy is needed at all.

| Row | Public repository | Private repository |
|---|---|---|
| 3–5, 21 (branch ruleset) | any plan | Pro / Team / Enterprise |
| 6 (required reviewers, wait timer) | any plan | Enterprise only |
| 16, 17 (environments, deployment branch policies) | any plan | any plan |
| 22 (Actions event policy) | required from 2026-12-02, any plan | not needed |

Row 2's push ruleset is plan-gated on its own axis — see §2. A
repository-level event policy (row 22) on Free was observed in an
organization-owned repository only.

On GitHub Free, Pro or Team, *"required reviewers are only available for public
repositories"* and *"wait timers are only available for public repositories"*
([Deployments and environments](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments)).
Creating one on a private repository is refused by the API (measured on Team, and
on Free for an organization and a personal account; a wait timer is refused
identically on Team and on a Free organization, not probed on a personal
account):

```console
$ gh api -X PUT repos/<org>/<repo>/environments/prod-apply --input reviewers.json
Failed to create the environment protection rule. Please ensure the billing plan
supports the required reviewers protection rule. (HTTP 422)
```

Deployment branches and tags are a separate rule and *are* available on private
repositories on every plan, so rows 16 and 17 hold where row 6 does not. A
private repository on Team can therefore carry every row on this page except
row 6 — the one row that is unforgeable at apply time.

**What is left when row 6 is unavailable.** On Pro or Team, it is a coherent
posture rather than a broken one:

- production's entry in `.github/shipmate-config.yml` without `review: false`, so an
  apply to it needs the approving review the ruleset (row 4) asks for;
- production's entry holding `apply_mode: targeted`, so a bare `shipmate apply`
  skips it and only the targeted `shipmate apply <env>` reaches it; it decides
  which command reaches the environment, never who may run it. The merge starts
  no apply; the post-merge run reports a production cell whose apply check is
  still open when it reads it (CONTRACT.md §Apply check lifecycle, "After a
  merge");
- row 17's deployment branch policy naming the default branch on every
  `<env>-apply`;
- rows 7–9's read/write credential split. It and a required code-owner review
  (row 4) are then the only App-unforgeable controls on this page still
  standing.

Read that list for what it does not contain: no apply-time human approval at
all. Write access decides whose `shipmate apply` runs, and `review` requires the
approving review the ruleset (row 4) asks for before an apply. Where one
approving review satisfies that rule, a holder of the App private key can supply
it, unless the rule requires a code-owner review and a `CODEOWNERS` entry covers
the changed paths.
`apply_mode: targeted` decides which command reaches an environment, row 17
which ref can bind it, and rows 7–9 which credentials a job gets. §6 is written
as though the reviewer gate were always an option. On a private repository on
Pro or Team it is not, and the pull-request review plus the code-owner
requirement is the whole gate.

**A private repository on GitHub Free** (organization or personal account) runs
shipmate without merge enforcement. GitHub answers rulesets and branch protection
there with HTTP 403 `Upgrade to GitHub Pro or make this repository public to
enable this feature.`, so rows 3–5 and 21 cannot be set, and row 6 is refused as
on Pro and Team. Environments, environment secrets and deployment branch policies
work, so rows 16 and 17 hold. shipmate still publishes `shipmate / gate` through
its normal plan path; GitHub does not require it before a merge. `scripts/onboard`
reports `unavailable gate ruleset` and `shipmate doctor` a notice. What that plan
leaves:

- Every writer is trusted with the App key and with each environment's apply
  privileges.
- A writer can merge, push to the default branch, and change the workflows, the
  engine pin and `.github/shipmate-config.yml`.
- No review can be required, before a merge or before an apply, so the list above
  holds only its `apply_mode: targeted`, row 17 and rows 7–9 items.
- A deployment branch policy restricts which ref can bind an environment, nothing
  more.
- A merge that left cells unapplied is reported, best effort, by the failed
  post-merge run and its reply on the merged pull request, and by drift where a
  drift sweep is configured (`CONTRACT.md` §Apply check lifecycle, "After a
  merge"; [`drift.md`](drift.md)).

## 1. Write access

Grant repository write only to people you would let apply to production
unreviewed, because that is what it amounts to. This is the only control that
closes the branch-authored-workflow path outright; everything else narrows it.

Write access is also the grant that runs every comment verb but `help`: apply,
unlock, plan and doctor. So review the list as you would the apply role.

On an `apply_mode: auto` environment a push or a ready click is enough. The plan
run's `publish`, `summary` or `defer-auto` job dispatches the `auto` apply with an App
token, so it runs as the shipmate App, and `detect` refuses any other actor or
triggering actor, so a human's re-run of it refuses. It is authorized as the
actor of the autoplan that started it (`opened`, `synchronize` or
`ready_for_review`): the pusher, or whoever marked the pull request ready for
review, also when that ready-for-review run deferred to the push run's plan. That
run's `actor` must also be its `triggering_actor`, and its permission must be
`write` or `admin`, decided by the same function that decides a commenter. A
plan of a push onto a draft applies automatically only under that ready click:
its apply checks record `"draft":true`, and `detect` and each wave cell refuse it
unless a ready-for-review run that deferred to it authorizes it. It
waits for no approving review, because the entry must hold `review: false`; the
`<env>-apply` environment's required reviewers (§6) still gate each cell
(`CONTRACT.md` §`apply_mode: auto`).

## 2. Restrict pushes that touch executable paths

A push ruleset (distinct from the branch ruleset in
`docs/branch-protection.md`) with a *restricted file paths* rule blocks the
malicious workflow at push time rather than at merge time.

Restrict every path whose content a workflow job executes, not only the
workflow files. A local composite action or a script a `run:` step invokes
executes inside the same job — including the job that minted an App
installation token, which any step in that job can read in plaintext — so
leaving those paths writable leaves the whole control open:

```bash
gh api -X POST repos/<owner>/<repo>/rulesets --input - <<'JSON'
{
  "name": "shipmate-workflow-files",
  "target": "push",
  "enforcement": "active",
  "rules": [
    { "type": "file_path_restriction",
      "parameters": { "restricted_file_paths": [
        ".github/workflows/**",
        ".github/actions/**"
      ] } }
  ],
  "bypass_actors": [
    { "actor_id": <TEAM_ID>, "actor_type": "Team", "bypass_mode": "always" },
    { "actor_id": <DEPENDABOT_APP_ID>, "actor_type": "Integration", "bypass_mode": "always" }
  ]
}
JSON
```

Notes before you adopt it:

- Push rulesets are plan-gated (organization-owned repositories on paid plans).
  Check availability on yours; on a plan without them, control 1 carries the
  whole load.
- Add the workflow owners as bypass actors, or nobody can change a workflow —
  including pin bumps. A team is `"actor_type": "Team"` with the team id.
- **Dependabot takes a different bypass shape.** It proposes shipmate pin bumps
  as commits touching `.github/workflows/`, and it is a GitHub App, so its bypass
  entry is `"actor_type": "Integration"` with Dependabot's app id — not the
  `Team` shape above. Adding it from the ruleset UI's bypass-list picker fills in
  the right id for you. Either add it (its pushes are generated from
  `dependabot.yml`, not from arbitrary branch content) and merge its pull request
  only when it moves every engine ref (`docs/releasing.md` § Consumers move every
  engine ref in one change), or accept that pin bumps become manual
  (`<engine>/scripts/repin`, § Re-pin a consumer).
- Add any other path your workflows execute: a `run: ./scripts/...` helper, a
  `Makefile`, a `dependabot.yml` that could be repointed. Anything a job runs.
- The rule restricts *paths*, not content: it does not stop malicious IaC code,
  which the plan cell executes from wherever the stacks live. That is control
  8's problem, and it has no path-based fix.

## 3–5. Branch ruleset

Control 3 is the ruleset in `docs/branch-protection.md` — required
`shipmate / gate` with `integration_id` pinned and
`strict_required_status_checks_policy: true`. Add to it:

```json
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
```

This is the team posture. A single maintainer sets the count to `0` and turns
`require_last_push_approval` off; `docs/branch-protection.md` §Reproducible ruleset
has why. Turning `require_code_owner_review` off as well is the costliest version,
below.

The two review-freshness settings do different jobs, and the apply path only
ever sees their combined result via `reviewDecision`:

- `dismiss_stale_reviews_on_push` dismisses existing approvals whenever new
  commits are pushed, so the pull request drops back to `REVIEW_REQUIRED`.
- `require_last_push_approval` requires the most recent push to be approved
  by someone other than the person who pushed it. It is what stops an approver
  from pushing one more commit onto an approved pull request and applying it
  themselves. Keep it even if you decide dismiss-on-push is too disruptive for
  your team — it is the one that survives that trade-off.

`required_approving_review_count` is the approval-count half of one
repository-wide review rule. The apply path never reads the count: it reads
`reviewDecision`, the whole `pull_request` rule's verdict — the count,
`require_code_owner_review` and `require_last_push_approval` combined — and
shipmate imposes no review policy of its own on top of it.

Setting the count to `0` with code-owner review off is the version that costs
the most. GitHub then reports no review decision at all, and
`scripts/authorize` passes on that for every environment, so no apply path
anywhere requires a reviewed pull request — and no merge-time control a holder
of the App private key cannot satisfy is left either. `shipmate doctor` warns
whenever code-owner review is off, whatever the count is. Count `0` with
`require_code_owner_review` on is a different setting, which doctor reports as a
note rather than a warning, naming any environments under review in it. Under it, a pull
request whose author owns the changed files needs no review, and one someone else
opens changing owned files waits for an owner's approval (measured 2026-10-11 with
one individual owner). A commit someone else pushes onto the owner's own pull
request is not held (inferred: the exemption follows the pull request's author). Count `0` with `require_last_push_approval` on warns
whatever else is set, and omits the sole-maintainer note; the note naming the
environments under review still appears.
Either way, a `CHANGES_REQUESTED` review still blocks an apply until it is
resolved or dismissed (`review: false` exempts an environment from a missing approval only; see
`docs/branch-protection.md` §"Review policy").

Keeping the count at `1` and exempting named environments is the other way to
get self-service applies on a low-blast-radius tier. The two per-environment
controls below do different jobs, and an organization can want either without
the other:

- **`review: false` exempts an environment from the code review before apply,
  and from nothing else.** It is a flag on the environment's entry in
  `.github/shipmate-config.yml` on the default branch, and the ruleset still
  requires the review before the merge. What it exempts and what still decides
  is in `CONTRACT.md` §Comment-ops; the recipe is in `setup-reference.md` §"Applying chosen environments without an approving review".
- **Environment `required_reviewers` on `<env>-apply` (§6) gates the
  deployment.** A human other than the author releases the environment's
  secrets and lets the apply proceed. It is unforgeable by a holder of the App
  private key, which the review requirement above is not.

Two things to know before relying on it:

- **What bounds the exemption is the default branch.** All three readers
  resolve the file there (`CONTRACT.md` §Comment-ops names them), so the pull
  request that benefits from an exemption cannot also grant it: adding an entry
  is a commit, under whatever your ruleset requires of one, and a reviewer reads
  it as code. Anyone who can push a branch can still *propose* the entry, so
  this bounds when it takes effect, not who may ask.
- **The setting is inert at `required_approving_review_count: 0`.** Every
  environment is already unreviewed there, so `review: false` on some narrows nothing.
  It can only relax an existing requirement, never create one: every environment
  still under review can apply without an approving review, and is held only
  where a code-owner review is required for the changed files. What
  `shipmate doctor` and the apply run's log report about it is in `CONTRACT.md`
  §Comment-ops.

`require_code_owner_review` is doing more work here than the approval count.
A GitHub App cannot be listed in `CODEOWNERS`, so a code-owner review is one of
only two controls on this page that a holder of the App private key cannot
satisfy (the other is #6). An approval *count* is not: the App holds
`pull-requests: write` and can submit an approving review that counts toward it.

That unforgeability holds only where the rule actually bites. GitHub requires a
code-owner review for a changed file that has an owner; with no `CODEOWNERS`
file, an entry that does not parse, or IaC paths left unowned, the setting
is a no-op and the App's own approving review satisfies the count on its own.
Write `CODEOWNERS` entries covering the paths the stacks and the Terramate
configuration live in, `/.github/shipmate-config.yml`, which names every cloud role,
service account and Azure client the cells use, and `/.github/CODEOWNERS` itself. Add them on their own
pull request: GitHub reads `CODEOWNERS` from the base branch. Confirm that the
reviewer requirement appears on a real pull request opened by someone who does not
own the changed files: at count 0 with one individual owner, GitHub showed no
code-owner requirement on a pull request whose author owns them (measured
2026-10-11; team ownership and higher counts were not). `shipmate doctor` warns when the rule
requires approvals but not code-owner review, and when code-owner review is required
over a `CODEOWNERS` that owns no path at all. It does not check which paths the
entries cover, and it never fails a run, so that is a warning, not enforcement.

**GitHub reads `CODEOWNERS` from the pull request's base branch,** so narrowing or
widening ownership never applies to the pull request carrying the edit — it has to
merge first, on its own.

**A drift pull request asks no code owner.** It changes no file, so no `CODEOWNERS`
entry covers it. At a required approval count of `0`, anyone with write access can
therefore apply it unreviewed. It applies only configuration already on the default
branch. A count of 1 or more holds it as it holds any pull request, except in an
environment with `review: false`.

**Let the App write `shipmate/drift/**`.** A sweep creates and force-moves these
branches and the `release` job deletes them. A branch ruleset that stops
any of these, a `pull_request` rule on `~ALL` included, must name the App in its
`bypass_actors`, as
`{ "actor_id": <APP_ID>, "actor_type": "Integration", "bypass_mode": "always" }`.
The entry bypasses every rule of that ruleset, so do not add it to the one that
protects the default branch.

## 6. Environment reviewers — the gate on each apply

**Check "Plan prerequisites" first.** On a private repository this rule requires
Enterprise, and below it the API refuses to create one. Everything in this
section describes a control that plan cannot have.

Environment reviewers are users and teams. A GitHub App installation token
cannot be a reviewer and cannot approve a pending deployment, so this is the
second of the two controls in the list that an attacker holding the App
private key cannot satisfy — the other is the code-owner review in #3–5, which
an App cannot supply because it cannot be listed in `CODEOWNERS`. They are
unforgeable at different points, which is why both matter: code-owner review
guards the merge, the `<env>-apply` reviewer guards the apply.

On an `<env>-apply` environment you decide to gate:

- add required reviewers (a team, not one person),
- tick "Prevent self-review".

A platform ceiling this control cannot be configured past:

- **Six reviewers, one approval.** An environment takes at most six users or
  teams, and a single one of them approving releases the deployment. There is
  no quorum and no per-team requirement, so "two of SRE", or "one security and
  one platform", is not expressible here. Quorum has to come from the
  pull request side — which is repository-wide, and so cannot be asked of one
  environment alone.

**Which environments to gate is a policy decision, and it is yours.** The
maximally-hardened position is a reviewer on every `<env>-apply` that holds a
secret or touches real infrastructure, dev and staging included. Many teams
accept unreviewed applies on low-blast-radius tiers to keep them self-service.
shipmate does not choose for you; what it can do is state what a tier without a
reviewer costs, so the choice is made with the price visible:

- Where one approving review satisfies the review rule (row 4), the apply to
  that environment is gated by nothing a holder of the App private key cannot
  produce, unless the rule requires a code-owner review and a `CODEOWNERS` entry
  covers the changed paths. The App can submit an
  approving pull request review, but it cannot be listed in `CODEOWNERS` and
  cannot approve a protected deployment, so an environment approval is the one
  control a person gives at the apply itself.
- Control 7's scoping buys nothing there. An environment with no protection
  rules at all hands its secrets to any job that names it, from any branch, with
  no approval and no deployment — an unprotected `dev-eu-apply` is a repository
  secret with extra steps. Row 17's deployment branch policy narrows that to
  jobs running at the default branch, which is a real bound and not a reviewer
  gate: no human sees the deployment before its secrets are released.
- **`split: false` is the strongest form of going without a reviewer.** A
  logical env holding `split: false` binds one bare `<env>` for plan and apply, and a
  reviewer on it stalls that environment's plan cells and every drift sweep covering it — so the gate
  is not merely unset, it is unavailable, and no later decision can turn it on
  without splitting the environment again. The same environment is what plan-time
  branch code runs inside, so control 7's scoping buys nothing against that code
  and the OIDC claim condition or subject binding in §7–9 can no longer tell a plan
  token from an apply one. Row 17's branch policy is the one control that survives. Who may flip this posture
  on is a separate question from what it costs — see §7–9.

Pair every environment you gate with `apply_mode: targeted` on its entry in
`.github/shipmate-config.yml`, whichever ones those are, so a bare
`shipmate apply` skips it and it is reached only by the targeted
`shipmate apply <env>`. Left off, a bare `shipmate apply` fans out into that
environment and stalls there waiting for the reviewer nobody expected to be
asked. The entry is the bare environment name — `environments.staging`, not
`staging-plan` or `staging-apply`. The name is matched against the environment
name carried by the apply checks (see CONTRACT.md), and an entry carrying either
suffix is a configuration error the engine rejects loudly.

`apply_mode` is read from the *default branch*, so editing it is a pull
request under row 4 rather than something the branch being applied can change
for itself. It is still ergonomics, not enforcement: it decides which command
reaches an environment, never who may run it. The environment reviewer is the
enforcement.

**A key holding a variable reference is governed by whoever GitHub permits to
edit the repository's or the organization's variable it names, not by a merge.**
`split`, `apply_mode`, `review`, `max_parallel`, `command_hints` and `tools`
refuse a reference, so each changes only by a merged commit. Where this page
says editing one of these keys is a pull request, that holds only for a value
the file writes out ([`../CONTRACT.md`](../CONTRACT.md) §Variable references).
Whoever may set a variable or a secret also influences what a cell runs with,
because cells export both and the reserved names are hardening, not a boundary
([`../CONTRACT.md`](../CONTRACT.md#export-policy) §Export policy).

What the reviewer sees is a deployment-approval prompt naming the environment —
not a diff. Approving it means "I have read this pull request's plans", so the
approval is only as good as that habit.

A deployment branch policy on `<env>-apply`, scoped to the default branch,
does not change *which code the engine applies* — an apply is
always dispatched on the default branch and applies the pull request head
passed as an input, which the `review` and `detect` jobs require to be the open pull
request's current head, policy or not. It is a control on secret release. Without
one, a branch-authored workflow that declares `environment: dev-eu-apply` in its
own YAML is handed that environment's secrets directly on push, bypassing
comment-ops, the gate, and everything else in this list — the same path row 16
closes for the App key. Set it on every `<env>-apply`, restricted to the default
branch, and do count it as a control: the apply and unlock pre-flight refuses an
environment with no policy or with one that is not a custom policy. A
protected-branches policy does not hold this line: on a repository that protects
its default branch with a ruleset only, it admitted a branch no rule covers. The
pre-flight does not read which branches a custom policy names, so one that also
names other branches passes; `scripts/onboard` keeps entries it did not write
and reports them `differs`.

## 7–9. Credentials

In this section `plan` and `apply` are the two fields of an identity's `aws`,
`gcp` or `azure` block, and an *account* is the AWS role, Google Cloud service
account or Azure client such a field names. A *binding* is a service account's
binding to a subject, or an Azure client's federated credential.

**The credential path is OIDC, opt-in per environment, and engine-wired on
every path.** Every job that runs a cell — each apply cell's `apply` job,
`unlock.yml`'s unlock job, `plan.yml`'s `plan` job and
`drift.yml`'s `drift` job — requests `id-token: write` and runs one credentials
step, which logs in as the account the cell resolved.

**The account is the `plan` or `apply` of the identity the environment
names** in the environment table, read from the repository's default branch
(`../CONTRACT.md` §Environment table). Branch content cannot rewrite it, and an
environment with no entry — or an entry naming no identity, or an identity
setting no account for that path — resolves none,
so the step configures no cloud credential in the job. Where an account
does resolve, what the step exports reaches `tofu`: `AWS_*` session variables,
`GOOGLE_APPLICATION_CREDENTIALS` or `ARM_*` settings. The fingerprint excludes them all (CONTRACT.md
§Apply-match fingerprint). The plan and drift cells carry the identical step,
resolving the identity's `plan` (`docs/aws.md` §Where the credentials step goes,
`docs/gcp.md` §What the credentials step does, `docs/azure.md` §What the credentials step does). Both sides are engine-wired,
and the only thing that differs between them is which field supplies the account —
which is what makes the trust policy or the binding, not the wiring, the boundary.

**A referenced account can change between a plan and its apply.** Whoever may edit the GitHub
variable behind a `{vars: NAME}` role, provider, service account or Azure id needs no review (§6).
The fingerprint leaves these values out, so the apply logs in with the new one
([`../CONTRACT.md`](../CONTRACT.md) §Variable references). Write the value out to put it under row 4.

No job interpolates a consumer *secret*: do not move a long-lived access key
into an environment secret expecting the engine to pick it up — it will not,
and that apply cell will fail at provider init. The split controls 7 and
9 describe is therefore the consumer's to configure, by giving the plan path and
the apply path different accounts — an identity's `plan` and `apply` — and
scoping each one's permissions, and its trust policy or binding, accordingly.
The engine passes through whatever account each environment resolves; it enforces
no split of its own.

- **Apply credentials belong on the `<env>-apply` environment, never at
  repository or organization level.** For a residual static key — a *secret* —
  that scoping is real: a repository secret is readable by any workflow on any
  branch, while an environment secret is released only to a job that names that
  environment. But *only* after that environment's protection rules pass, and an
  environment with no rules releases it to any branch on demand; the scoping is
  worth nothing without control 6, so treat the two as one setting.

  **The environment table settles where the account is named, and leaves the trust
  policy or the binding exactly where it was.** The table names the accounts once per identity,
  per path, on the default branch, and an identity reaches only the environments
  whose entry names it — so there is no repository- or organization-level value
  to leave behind, unless the table references one, and no pull request can add an account or change an entry.
  A pull request does choose among the accounts the table lists, because its stack
  tags name the environment and the workload. Separate accounts limit what
  each one reaches; they do not keep a writer who can retag a stack inside one
  environment. Required reviewers on the bound environment do, for the
  cells that bind it.
  One edit to an identity retargets every environment naming it; read
  `shipmate doctor`'s roles lines on that pull request to see what each
  environment then resolves. What the table does not do
  is decide who may use the account it names: that is still the trust policy's
  `environment:` claim condition, the subject the service account is bound to or
  the subject of the Azure client's federated credential, and it is the only
  control that refuses a token.

  **That last sentence is the load-bearing one.** A plan cell executes
  branch-authored HCL, so whatever account the identity's `plan` names is exposed to
  anyone who can push a branch; a drift cell runs only at the default branch
  ref, so naming an apply account there gains an over-scoped credential without the
  untrusted code. A role whose claim condition names `environment:<env>-apply`, or a
  service account or Azure client bound to that subject alone,
  refuses the `<env>-plan` token and the cell fails loudly at the credentials
  step, before `tofu init`: fail-closed and diagnosable. A role with a
  repository-wide claim condition, or a service account bound to a `principalSet://`
  that holds the whole repository, does not refuse it, and a plan of any branch
  someone with push access can push then holds apply credentials — fork pull
  requests are refused in `detect` before a cell exists. Check the claim
  condition or the binding on every account a plan environment can reach.

  **`plan` naming the apply account collapses the split. Give the two paths
  different accounts, always.** The plan path is reachable from any branch, so an
  apply account in `plan` hands any-branch plan cells the apply account's
  permissions, which is the whole of what the paragraphs above exist to prevent.
  The same ARN, address or client id written into both fields is not refused, and `shipmate doctor`
  does not compare them. Its roles lines print both paths' accounts side
  by side, as the branch's table resolves them, so review is what catches it. A
  referenced one there shows the value comment-ops resolves: a
  `shipmate-engine` Environment variable of the same name wins in comment-ops,
  and never in a cell.

  Yes:

  ```yaml
  # .github/shipmate-config.yml
  layout: tf_vars

  identities:
    prod:
      aws:
        region: eu-west-1
        plan: arn:aws:iam::9817:role/prod-plan
        apply: arn:aws:iam::9817:role/prod-apply

  environments:
    prod:
      vars: {TF_VAR_env: prod, TF_VAR_region: eu-west-1}
      identity: prod
  ```

  No — the plan path assumes the apply role:

  ```yaml
  # .github/shipmate-config.yml
  layout: tf_vars

  identities:
    prod:
      aws:
        region: eu-west-1
        plan: arn:aws:iam::9817:role/prod-apply
        apply: arn:aws:iam::9817:role/prod-apply

  environments:
    prod:
      vars: {TF_VAR_env: prod, TF_VAR_region: eu-west-1}
      identity: prod
  ```

  Nothing refuses this: one account on both paths is a legitimate shape for an
  environment whose single account really is meant for both, so the engine cannot
  tell the two intents apart. Decide it here, in the file, and pin it with a
  `CODEOWNERS` entry over `/.github/shipmate-config.yml` (§3–5).
- **Plan environments must have no approval-type protection rules (required
  reviewers, wait timers), and any deployment branch policy on them must admit
  the default branch.** An approval rule blocks every plan cell outright
  (`shipmate doctor` warns; see `docs/troubleshooting.md`). shipmate runs plan
  cells at the default branch, whatever the pull request's base, so a branch
  policy that does not admit the default branch refuses every autoplan, every
  plan shipmate dispatches and every drift cell binding the environment, and a
  protected-branches policy refuses those cells when the default branch has no
  branch protection rules while another branch has (on a repository that
  protects its default branch with a ruleset only, a protected-branches policy
  admitted a branch no rule covers). Each leaves the gate red until it is
  fixed. A default-branch-only policy stops other branches' workflows binding
  the environment directly; plan-time code from the pull request head still
  reaches its credentials. On a shared environment a custom policy naming only
  the default branch is the recommended control, row 17 doing real work; the
  apply and unlock pre-flight refuses a policy that is not a custom policy, and
  doctor warns on one. The approval-rule half is absolute in both
  namings. That constraint is not negotiable, so treat a plan environment as
  readable by anyone with push access: a plan cell runs `terramate`/`tofu` over
  branch code, which is arbitrary code execution with whatever that environment
  holds. Give it a read-only, blast-radius-free role on AWS. On Google Cloud the plan
  account cannot be read-only, because the first plan of a new stack writes its
  empty state: pull-request code can create state for a stack that has none and delete
  any lock in the bucket ([`gcp.md`](gcp.md) §State access). On Azure give the plan account
  read access only. It then changes no state and no lock, and the first plan of a new stack fails
  until someone creates its empty state ([`azure.md`](azure.md) §The first state of a stack).
  Write access there lets pull-request code overwrite any state in the container and break the lock
  of a running apply, which then loses its state ([`azure.md`](azure.md) §Write access for plans). Assume
  `SHIPMATE_ENCRYPTION_KEY` is readable by the same people for the same reason,
  and with it every plan artifact.

  The strongest version of this control is a plan environment with no secret in
  it at all, and it is reachable: name a plan account in the
  `plan` of the identity that environment names, which the engine's own
  credentials step in the plan cell logs in as ([`aws.md`](aws.md) §Where the credentials step goes,
  [`gcp.md`](gcp.md) §What the credentials step does, [`azure.md`](azure.md) §What the credentials
  step does), with the role's trust policy conditioned on, or the service account or Azure client bound to,
  the plan environment's subject (`repo:<owner>/<repo>:environment:<env>-plan`,
  the plan environment, not `<env>-apply`), so a token minted in a plan cell can
  never use the apply account. That removes the long-lived key. It does not
  remove the statement above — whatever the plan environment names is reachable
  by anyone who can push a branch, which is why that account gets no more than a plan needs. The
  same reading covers that environment's **variables**: they are enumerated into
  the cell's process alongside its secrets (§What the engine receives), so a plan
  environment with no secret in it is still readable through its variables.

  `shipmate doctor` notes the secrets a plan environment holds — including a
  `SHIPMATE_SECRETS` carrying the read key, which is the configuration
  `CONTRACT.md` §"Which environment supplies which key" asks for, so that note is
  expected rather than a finding to act on. The count is
  exact unless the listing was too long to read whole, when it reads `at least
  N`; the names it prints (names only, since no GitHub API returns a
  secret's value) are capped, so a crowded environment's later names are not
  printed; the cap keeps one finding from spending the whole report's size
  budget. It warns if `SHIPMATE_APP_PRIVATE_KEY` is one of them, and says the
  key check could not be completed rather than staying silent when the listing
  was too long to read whole.
- **Prefer OIDC to static cloud keys.** The engine wires it on every path.
  Condition the trust policy on the environment
  claim (`repo:<owner>/<repo>:environment:<env>-apply`), or bind the service account or Azure client to
  that environment's exact subject, so a token minted from a
  plan cell cannot use the apply account. Restrict that environment to the default
  branch as well (rows 8 and 17): without that policy a branch workflow that names the
  environment gets the same subject. Do this
  on every account reachable from the repository, not only the apply one: see
  "What none of this fixes" for why it is the only bound that holds. Write either from
  the subject a token carried, not from the pattern: some repositories' subjects also hold
  numeric ids ([`aws.md`](aws.md) §GitHub OIDC, [`gcp.md`](gcp.md) §Bind the subjects,
  [`azure.md`](azure.md) §Bind the subjects).
- **On Google Cloud the pool admits more than one repository.** The condition of
  [`gcp.md`](gcp.md) §Workload identity pool, on the owner's id, lets every repository of that owner exchange a token. Bind each service account
  with one exact `principal://…/subject/…` per GitHub Environment, and never with a
  `principalSet://` that holds the pool or a repository.
- **The Google credential file is a secret.** It holds the job's bearer for requesting
  GitHub OIDC tokens, and stays in the runner's temporary directory until the runner
  empties it ([`../CONTRACT.md`](../CONTRACT.md) §Google Cloud). Code in the cell can read
  the same bearer from its environment. On a self-hosted runner use one machine per job.
- **A self-hosted runner's own Google identity beats an empty credential.** A cell that
  resolves no account gets nothing from the engine, and Google's client libraries then use
  [the service account attached to the machine](https://docs.cloud.google.com/docs/authentication/application-default-credentials#attached-sa).
  Code in any cell on that machine can ask the metadata server for it, whatever the
  environment table says. Attach no service account to the runner, or one with no roles.
- **A self-hosted runner on Azure Kubernetes needs a pod without a workload identity.** Azure
  Kubernetes sets `AZURE_FEDERATED_TOKEN_FILE` in a pod that has one, and the credentials step of a
  cell that resolves an Azure client refuses it
  ([`troubleshooting.md`](troubleshooting.md#the-azure-login-is-refused)). A cell that resolves no
  account has no such check, and code in any cell of that pod can use the pod's identity.
- **A managed identity on an Azure virtual machine is open to every cell.** Code in any cell on a
  self-hosted runner there can ask
  [the machine's metadata service](https://learn.microsoft.com/en-us/entra/identity/managed-identities-azure-resources/how-to-use-vm-token)
  for a token of it, whatever the environment table says. The credentials step does not detect it.
  Assign no managed identity to the runner, or one with no roles.
- **Under `split: false` the plan path holds the apply account.** The bare `<env>`
  resolves one account — its identity's `apply` — and the apply cells use
  it, so it must be the apply account or every apply fails, and the plan and drift
  cells resolve that same field. So a separate plan account is unreachable for
  every shared env: plan cells use the write account while executing
  branch-authored HCL ("Plan-time code execution" — a provider or an `external`
  data source runs at plan time), and every drift sweep covering that env uses the write account too,
  over the default branch's code. The claim condition cannot
  separate the two paths either: both tokens carry
  `repo:<owner>/<repo>:environment:<env>` — byte-identical `sub` — so no trust
  policy or binding can admit the apply job and refuse the plan job. Naming a second
  account does not help, a `plan` included: the
  name is not a boundary, and code running in the job can log in as any account that
  admits its subject. The environment table refuses a shared environment naming an identity
  that sets `plan` for that reason, and resolves `apply` on both paths.
  The one way out is to name no account for that environment at all — no
  `identity` in its entry — which leaves the cell with no cloud credential. That stops only the
  engine's login: the job can still request its OIDC token, so remove the role's trust,
  the service account's binding or the client's federated credential for that subject too. Declining the grant is
  not an alternative: `id-token: write` is mandatory on the plan and drift jobs, and a
  job that omits it is rejected at load with no job and no log. GitHub's
  per-repository `sub` customization (adding `job_workflow_ref` to the
  claim, so the engine's apply workflow file is part of what the policy matches)
  is the escape hatch; it is consumer-side, unsupported by the engine, and out of
  scope here.
- **Read the key at the granularity of what it spends, not of where it is
  set.** `split: false` is one line per environment entry, which invites
  reading a shared cell as a setting you can revisit. The OIDC consequence is
  not revisitable. What each shared cell gives up is not a knob on that cell —
  it is shipmate's ability to say *plan may read, apply may write* for that
  cell, and the only way back is splitting the environment again. A repository
  that shares every cell cannot express the read/write split anywhere, for any
  environment. So decide it as a posture, per cell, before an environment is
  first shared: shared where plan-time branch code holding the write account is
  genuinely acceptable, split everywhere you would ever want a reviewer or a
  separate plan account.
- **The key is default-branch content.** The engine reads `split` from the
  default branch's `.github/shipmate-config.yml`, so sharing an environment is a
  merged pull request under row 4, like naming an account in row 18 — and row 4's
  code-owner half is a no-op unless a `CODEOWNERS` entry covers
  `/.github/shipmate-config.yml`. One line moves plan cells running unreviewed branch
  code onto the apply account, and every drift sweep covering that environment with them — the cell
  resolves its identity's `apply` for the bare `<env>` it now binds, and an
  identity setting `plan` refuses there, so a shared environment's identity
  never holds a plan-side account. `shipmate doctor` reads the
  key and reports a shared environment's protection shape and secrets.

## 10–12 and 20. Actions settings

Settings → Actions → General:

- **Workflow permissions.** Read repository contents, and clear "Allow GitHub
  Actions to create and approve pull requests". shipmate's workflows declare the
  permissions they need per job.
- **Fork pull request workflows.** Require approval for all outside
  collaborators (the strictest option), and never enable "Send secrets to
  workflows from fork pull requests". In workflow code the rule is about the
  shape rather than the trigger — stated in full at the top of this page, and
  the reason shipmate's own `shipmate.yml` may use `pull_request_target` while a
  labeler workflow may not.
- **Allowed actions.** Mode `selected`, with GitHub-owned actions allowed,
  verified-creator actions not, and these patterns:

  ```
  ship-iac/shipmate/*@*
  aws-actions/configure-aws-credentials@*
  ```

  The list must cover what the engine pulls in, not what your own workflows
  name. shipmate's composite actions execute inside your job, so their `uses:`
  refs are resolved against your repository's list: a consumer whose
  `shipmate.yml` names no action at all still needs the one third-party
  action above, `aws-actions/configure-aws-credentials`, on every cell path
  (plan, drift, apply and unlock) even when no cell resolves an AWS role (the engine's
  `actions/cloud-credentials` gates the step, not the `uses:`). Omit it and a plan
  run fails at "Set up job", not only an apply. Allowing
  GitHub-owned actions covers the engine's other transitive dependencies
  (`actions/cache`, `actions/create-github-app-token`,
  `actions/upload-artifact`); enumerating only the refs visible in your own
  files produces a list that fails at "Set up job" the first time an engine
  action runs.

  Switch `allowed_actions` to `selected` first, then set the list straight
  after. The selected-actions endpoint answers `409 Conflict` until the mode is
  `selected`, so the list cannot be written first; switching from `all`, the
  list was observed empty until the second call, so a shipmate run in between
  stops at "Set up job". `scripts/onboard` prints both calls in that order.

  `ship-iac/shipmate/*@*` covers every shape the engine is referenced in.
  `shipmate.yml` and the drift file reference only `ship-iac/shipmate/.github/workflows/*.yml@<sha>`.
  The workflow that creates an Azure stack's first state ([`azure.md`](azure.md) §The first state of a
  stack) references `actions/cloud-credentials`, and needs `opentofu/setup-opentofu@*` in the list too. The
  engine runs its actions through `$/`, and `manifest-load.yml` is its
  one `@main` self-reference. The pattern is stated in that width because GitHub
  does not document whether a pattern reaches an action stored in a
  *subdirectory*. Measured under that single pattern: a subdirectory action, a
  reusable-workflow call
  (`ship-iac/shipmate/.github/workflows/unlock.yml@<sha>`), and the engine
  repository referencing its own actions at `@main`, all resolved.

  The cost is that this list is a second place pins live: a third-party action
  the engine adds has to be added here too, in every repository, or the next run
  stops at "Set up job" — loudly, naming the action it refused. Engine actions
  are `$/` references, which pass with the `ship-iac/shipmate/*@*` entry the
  reusable workflows already need, measured.

  This is supply-chain hygiene; it does not constrain `run:` steps.
- **Require actions to be pinned to a full-length commit SHA.** The platform
  then enforces what this engine already asks of you, so a `uses:` naming a tag
  or a branch is refused during "Set up job" instead of being caught in review.
  GitHub documents exemptions for local `./path` actions and for reusable
  workflows referenced by tag; the engine's `$/` steps pass the setting too,
  measured; an `owner/repo/path@ref` reference is not exempt — measured here,
  even when `owner/repo` is the repository running the workflow. On a repository
  that already pins by SHA this costs nothing — it is the engine's own
  repository that cannot enable it, for the reason in `docs/releasing.md` §
  Manifest load.

**None of the settings in this section is probed by `shipmate doctor`, and none
can be.** The shipmate App's installation token is refused with `Resource not
accessible by integration`; a mint that adds the `administration: read` these
endpoints are documented to need is itself refused, with `The permissions
requested are not granted to this installation.`, because an installation token
cannot request a permission the App manifest does not declare — granting it
would mean every registered App adding it in its settings and every installation
accepting it; and the
workflow `permissions:` key has no `administration` scope at any value, so
`GITHUB_TOKEN` cannot substitute. No token a workflow run can obtain from the
platform reads them (a repository-admin PAT stored as a secret would, but an
audit credential carrying more authority than the thing it audits is not a
hardening step).

`scripts/onboard`, which runs with a repository-admin credential, checks rows
10, 12 and 20 as checklist items; each `todo` prints the `gh api -X PUT` calls
for that row, which leave the other rows' fields as they are (measured on a
repository already in mode `selected`; whether the switch from `all` keeps
`sha_pinning_required` is not probed); on a repository with Actions disabled,
rows 12 and 20 point to the Settings page instead. A failed read makes each row
it serves `cannot check`. Row 11 stays a check by hand. These reads, with the
same credential, are the by-hand route for all four:

```bash
gh api repos/OWNER/REPO/actions/permissions/workflow
gh api repos/OWNER/REPO/actions/permissions/fork-pr-contributor-approval
gh api repos/OWNER/REPO/actions/permissions
gh api repos/OWNER/REPO/actions/permissions/selected-actions
```

The first reports `default_workflow_permissions` and
`can_approve_pull_request_reviews` (row 10); the second `approval_policy`, whose
strictest value is `all_external_contributors` (row 11); the third
`sha_pinning_required` (row 20) alongside the `allowed_actions` *mode* — `all`,
`local_only` or `selected`; and the fourth the allowed-actions list itself
(row 12) — `github_owned_allowed`, `verified_allowed` and `patterns_allowed` —
once the mode is `selected`. While it is anything else that endpoint answers
`409 Conflict` with `All actions and workflows are allowed on this repository`,
which is an answer for row 12 in its own right.

An organization policy can set these for every repository it covers. A
repository-level `PUT` may then be refused (not probed), and the organization
owner changes the setting instead.

## 13–14. The App

The private key is authority over every repository the App is installed on,
regardless of how the installations are split — a key holder can enumerate
installations and mint a token for any of them. Splitting one App across repos
with different levels of push access therefore lifts the weakest repository's
trust to all of them.

- Register one App per trust domain. Repositories with wide push access get
  their own App and their own key. `SHIPMATE_APP_ID` then differs per trust
  domain; `scripts/onboard` refuses a repository variable that disagrees with
  `--app-id`.
- Set the key as a `shipmate-engine` environment secret, per repository
  (`docs/github-app.md` steps 5–6) — never at repository or org level:
  environment secrets are scoped to one repository's environment, so each consumer repo
  needs its own `shipmate-engine` environment and its own copy of the key.
- Rotate the key whenever push access is revoked — the runbook is
  `docs/github-app.md` §7. Anyone who had push access could have copied the
  PEM out of a workflow run, and revoking their access does not invalidate it.

**The App holds `contents: write`, for the cell locks and the drift branches.** A key holder can
therefore mint a token that writes any ref the repository's rulesets leave
open: that is the scope GitHub documents for `contents: write`, not something
probed here. Two limits were probed on 2026-10-24: such a token cannot add a file under
`.github/workflows` (403) and cannot move the default branch under its ruleset
(422). The engine requests `contents: write`
only in jobs bound to `shipmate-engine`: those that write a cell lock, the drift
`report` job, the `release` job deleting a closed drift pull request's branch, and `shipmate doctor`'s probe of the whole permission set, whose token nothing reads
(`docs/github-app.md` §Reference).

**The drift `report` job mints two App tokens.** One, on every sweep that planned a
cell, holds `contents: write` and `pull-requests: write` to create and move
`shipmate/drift/` branches and open and update their pull requests, plus read
access to checks, statuses and Actions. The other holds `actions: write` alone and
is minted only to dispatch `shipmate plan`. The job checks out nothing.

**The multi-repo cost, stated plainly.** GitHub has no org-level environment
secrets — environments are per repository — so an organization whose IaC is
split across N repositories places the key N times and rotates it N times. It
does not *create* N keys: creation is per App, and #13 above already asks for
one App per trust domain, so one key covers every repository in it. That is a
real operational cost. What it is and is not:

- It is not a cost this scoping introduced. The alternative, an org secret
  with `--visibility selected`, is readable by any workflow on any branch in
  every selected repository — the same exposure replicated N times, each
  independently reachable by that repository's own developers. Per-repository
  scoping is unavoidable once the key lives in the repositories at all.
- It is work to automate rather than click: place and rotate
  across every repository in one scripted pass, not one at a time. The
  cost is three API calls per repository at onboarding (create the environment,
  add its branch policy, write the environment secret) against one
  repository-list edit per repository plus a single org-secret write for the
  alternative, and rotation as N `gh secret set --env` writes rather than that
  one org-secret write.
  `docs/github-app.md` §7 and §Appendix carry the loops.
- The only way to remove it is to stop putting the key in the repositories,
  which requires something outside GitHub Actions to hold it. That is a
  different architecture, not a setting.

**A dead end, so it is not re-proposed.** A single "control repository" holding
the key on behalf of the others does not work without a server. Triggering a
workflow in another repository requires a credential in the calling repository —
a `GITHUB_TOKEN` cannot trigger another repository's workflow — so every IaC
repository would need a secret to avoid having a secret.

## 15. Retention and disclosure

The `shipmate doctor` report is written to the job summary as well as to a
comment, and a job summary cannot be edited or redacted. Shorten the Actions
retention window if that inventory is sensitive
(`docs/troubleshooting.md` §"Who can ask for the report").

Each changed cell's apply check holds plan text that Actions retention never
expires (`CONTRACT.md` §Secrets in published output).

## 16. The `shipmate-engine` environment

`SHIPMATE_APP_PRIVATE_KEY` lives as a secret on the `shipmate-engine` GitHub
Environment, not as a repository (or org) secret — see `docs/github-app.md`
§Key-exposure boundary for why that specific environment is what makes the
key unreachable from a branch-authored workflow. Three things must all be
true for that to hold. `shipmate doctor` checks the first two on every plan run
and on demand; it cannot check the third:

- the `shipmate-engine` environment exists;
- its deployment branch policy is a custom policy naming the default
  branch — not merely present, and not the "protected branches" mode, which
  admits the branches with branch protection rules, and every branch when the
  repository has none (on a repository that protects its default branch with a
  ruleset only, it admitted a branch no rule covers), rather than the default
  branch specifically;
- no repository (or organization) secret named `SHIPMATE_APP_PRIVATE_KEY`
  remains. An environment secret is released only to a job that *names* the
  environment. A repository secret of the same name is readable by any workflow
  on any branch without naming anything, so leaving one in place defeats this
  control completely — the environment becomes decoration.

That third condition is the one to be careful about, because doctor cannot see
it. Listing a repository's secrets needs a `secrets` permission
`app/manifest.json` does not declare, so the probe can only observe the
environment's *shape*. A repository that keeps the key as a repository or
organization secret after creating the environment has the key still
branch-readable and `shipmate doctor` reporting all clear. While that copy
survives, every cell's `apply` job refuses at its first step and names the
secret.
Delete it as the last step of `docs/github-app.md` §6, delete any organization
copy too, and confirm with `gh secret list --repo <owner>/<repo>` and
`gh secret list --org <org>` (or the organization's secrets settings page):
`SHIPMATE_APP_PRIVATE_KEY` must appear in neither.

A repository with no `shipmate-engine` environment — the other way to regress
this — has nothing scoping the key; if the key is a repository secret, any
branch's workflow can read it. That one the probe does catch: `shipmate doctor`
warns that the environment does not exist.

**Measured, not inferred.** The branch policy is evaluated against the ref the
run itself is at, and a job that declares this environment from a non-default
ref is refused *before its first step* — no runner, nothing handed over. The
same job on `pull_request_target` is admitted, because that trigger runs at the
default-branch ref, whatever the pull request's base. Both halves were run
against a live repository rather than
read out of documentation, with the plain `environment: shipmate-engine`
binding that preceded `deployment: false`; they are what the plan path's trusted
`publish` and `summary` jobs rest on. With `deployment: false`, the non-default-branch refusal
was re-probed on 2026-10-12, and the admitted half on 2026-12-21, on a pull
request into a branch other than the default branch.

**No deployment, and no custom deployment protection rule.** Every engine job
binds this environment as `{ name: shipmate-engine, deployment: false }`, so a
run creates no deployment object. GitHub still releases the environment's secrets
and variables to the job and still enforces the branch policy (measured: such a
job from a non-default branch is refused), required reviewers and a wait timer.
The cost: GitHub fails a `deployment: false` job when the environment has a
custom deployment protection rule, so `shipmate-engine` takes none.
`scripts/onboard` reports an enabled one.

**Tag pushes are covered, and there is one way to uncover them.** A deployment
branch policy is typed: the entry naming your default branch is a branch
policy, and it matches no tag, so a workflow run at `refs/tags/…` that declares
this environment is refused before a runner starts and is handed nothing —
measured with the plain `environment: shipmate-engine` binding, before
`deployment: false`; a tag push was not re-probed with `deployment: false`. Someone who can push tags but not branches therefore
cannot reach the key either. What breaks that is adding a tag policy to
`shipmate-engine` — for release automation, say. Do not: a tag is a ref anyone
with tag-push access can create at any commit, including one carrying a workflow
of their choosing. `shipmate doctor` warns about any extra policy here, tag ones
included, one named like the default branch too.

## What the engine receives from your repository

The documented file's `shipmate` job passes three secrets by name to `entry.yml`,
whose jobs pass on `SHIPMATE_APP_PRIVATE_KEY` to every route but `unlock`;
`SHIPMATE_ENCRYPTION_KEY` to `plan`, `apply` and `auto`, whose callees write or
read an encrypted plan artifact (`release`,
`comment`, `post-merge` and `unlock` get none); and `SHIPMATE_SECRETS` to
`plan`, `apply`, `auto`, `unlock` and `post-merge`, whose `warm` job runs
`tofu init`. Each drift file is a
workflow of its own: its `drift` job passes `SHIPMATE_APP_PRIVATE_KEY` and
`SHIPMATE_SECRETS` to `drift.yml` itself. Nothing
else crosses into a called workflow, because GHA forwards no secret a caller does
not name.

**Variables are a wider surface than that, and they are not named one by one.**
Each cell is handed `${{ toJSON(vars) }}`, which enumerates every GitHub
variable the repository, the organization and the environment the job bound
expose to it, and `scripts/env-inject` writes what survives its filter into the
cell's OpenTofu process. On the plan path that process runs the pull request
branch's HCL under `pull_request_target`. This is a change in *reach* rather
than a new disclosure: someone who can push a branch can usually already read
those variables through the API, and variables are not secrets. Treat it as the
reason not to keep anything sensitive in a variable, and note that it applies
per bound environment — a `<env>-plan` variable reaches plan and drift cells, an
`<env>-apply` one reaches apply and unlock cells. Every detect job, comment-ops
and the plan `publish`, `summary` and `defer-auto` jobs are handed `${{ toJSON(vars) }}`
too, to resolve the table's variable references, and so is the post-merge
`warm` job, which injects them into `tofu init`. comment-ops and the plan
`publish`, `summary` and `defer-auto` jobs bind `shipmate-engine`, so that environment's
variables reach them as well.

`secrets: inherit` forwards every secret the calling repository can see:
cloud access keys, PATs, third-party API tokens, anything a later, unrelated
workflow added. A reusable workflow is upgraded by moving a SHA, so the set a
consumer hands over is not the set they reviewed. If you keep `inherit` — it
still works inside one organization — treat the engine as holding your whole
secret inventory, and size the review of each pin bump accordingly.

Across an organization boundary `inherit` delivers nothing
([`setup-reference.md`](setup-reference.md#why-the-jobs-name-their-secrets)
§Why the jobs name their secrets and
[§Consumers outside the engine's organization](setup-reference.md#consumers-outside-the-engines-organization)).

## The commit a plan run states

A plan is only worth gating on if it planned the pull request's own head, and
no plan trigger checks that head out by itself: `pull_request_target` takes
the default branch, `workflow_dispatch` takes the ref it was dispatched on. So the
engine *states* the commit it is planning — `head-sha` on the `build-matrix`
step, from `detect`'s own read of the pull request, and `expected-head` on each
`plan-cell`, from the `facts` job; the cells run only when the two name one
head — and both
steps compare the statement against the tree they are actually standing in,
failing the run when the two differ.

Both refuse by default: a run that states no commit at all is refused, not
planned (the one exception is `sweep: "true"`, which only engine
`drift.yml` passes, for a drift sweep that has no pull request to state
anything about). The direction is the point. A plan workflow that forgot the
`ref:` would plan another tree against the base and could report no changes for
a pull request it had never read, greening `shipmate / gate` with nothing queued
to apply — a silent, reviewable-looking pass over unreviewed code. That is a red
`detect` naming the input, and the `ref:` lives in SHA-pinned engine YAML rather than in a file
each consumer writes.

The stated commit is not something a commenter or a dispatcher supplies: it comes
from `actions/pr-facts`, which reads the pull request itself. See below for why.

## The plan text a reviewer approves

The plan comment shows `tofu show` output a plan cell produced while executing
the pull request's own code, and the `.otplan` an apply runs comes out of that
same cell. So the two are bound to each other rather than trusted individually:
the trusted job that publishes the plan takes `sha256` over the whole `plan.txt` it downloaded
and records the digest on each apply check, and the apply re-renders the stored
plan with the command that wrote the file
(`terramate run --quiet --disable-safeguards=git-out-of-sync --no-recursive -C <stack>
-- tofu show -no-color stack.otplan`) and refuses any difference.
The digest covers the file, not the excerpts: the comment and the apply check
each embed a capped excerpt, the comment's with OpenTofu's outside-changes note folded into one
line (`CONTRACT.md` §Plan comment, §Check names), so on a
large plan a reviewer sees less than what is bound.

Four refusals hold that chain closed, each of them a refusal rather than a
warning:

- A `cell.json` with no `plan.txt` beside it fails the `summary` job. Tolerating
  it would let an author publish no text, leave no bytes to hash, and switch the
  comparison off by omission.
- An apply check carrying no digest is refused at detect, before any apply job
  starts. The remedy is a re-plan.
- A digest that never reached the apply cell fails it before `tofu init`. A
  composite action's `required: true` is not enforced, so an unwired input
  arrives empty; accepting it would skip the comparison silently. The remedy is
  a re-pin, not a re-plan, and the cell says so.
- A digest that disagrees with what the stored plan renders to fails the cell
  with nothing applied. That comparison sits after `tofu init`, because the
  render reads the data directory `init` wrote (`TF_DATA_DIR` from the stack's
  `run.env`) and, where the plan file lacks schemas, the providers it installed;
  and before `tofu apply`.

`tofu show` of a stored plan renders the same bytes on any runner at one tofu
version and one `run.env` (`CONTRACT.md` §Engine-owned tofu invocation says
what the wrapper adds). Every other measured way for the two to differ is one
tofu itself refuses: it rejects a plan file from another version, and an apply
under drifted providers fails on the dependency lock. A `run.env` value that
differs between the plan and the apply job can change the render, and a changed
render refuses the apply.

What this binds is agreement, not honesty. A privileged author still authors
both the plan text and the `.otplan`; what they cannot do is have the two
disagree. The `+add ~change -destroy` counts in the comment are read from that
same bound text, which is checked against the stored plan only when the cell
applies.

## Contributors without push access

**Fork pull requests are refused outright.** `detect`'s first step,
`actions/pr-facts`, refuses a head repository other than this repository
before the checkout, so a fork's head is never fetched. The later
`actions/build-matrix` step refuses again: it fails the step unless the
`head-repo` input states a head repository equal to this repository — and it
refuses by default, so a run that states nothing is refused
rather than planned. No input, variable or setting permits a fork: the one
opt-out, `sweep: "true"`, says the run has no pull request at all, and
only engine `drift.yml` passes it. Both values are set in engine-owned,
SHA-pinned YAML, so there is nothing a consumer can wire wrong and nothing a
pull request author can edit. A fork's plan is refused before any stack is
enumerated and before any `tofu` process starts.

**Two things keep a fork out of a plan cell, in this order.** First,
`detect`'s two refusals above plus `plan`'s `needs: detect`. Second, and
independently, `actions/checkout` itself refuses to check out a
fork's head under `pull_request_target` — measured on a current release
(2026-08-23), against a workflow naming the pull request's head SHA on its
checkout `ref:`, which is what engine `plan.yml` does (it reads that SHA from
`actions/pr-facts` rather than from the event payload; the refusal keys on the
commit, not on where the workflow found it) — unless the workflow passes
`allow-unsafe-pr-checkout: true`. That is a third party's default:
`shipmate doctor` warns on every occurrence of that input set to anything but
`false`, including a `${{ }}` value, which is unknown rather than false.
shipmate's own guard has to hold where the checkout refusal does not apply
(the dispatch leg below), which is why the engine does not rely on the second
one.

`actions/comment-ops` refuses a commented `shipmate plan` naming a fork's pull
request, rather than dispatching a run whose refusal would land on the dispatch
ref. **That is a message, not a third layer.** It reads the same head repository
the two guards above read, and a head it cannot read is dispatched anyway, so
nothing keeping a fork out of a plan cell depends on it.

`pull_request_target` does not sandbox a fork's run: nothing is withheld from
it, so a plan cell reached by a fork would read the plan environment's
variables *and its secrets* (engine `plan.yml` passes `secrets.SHIPMATE_SECRETS`
and `secrets.SHIPMATE_ENCRYPTION_KEY` into `actions/plan-cell`), and would hold
the cloud credentials of the account the cell resolved — the identity's `plan`, or `apply` in a
shared environment (the `plan` job's credentials step logs in as
the one in `matrix.cred` when the environment names one) — while executing
the pull request's own Terramate/OpenTofu code. GitHub withholds secrets from a
fork under `pull_request`, not `pull_request_target`, so that layer does not
exist here. Keep both of the layers that do —
dropping the `needs:` edge, moving `plan` off `detect`'s matrix, or turning the
checkout's own refusal off, each re-opens the surface to anyone who can fork.

`detect` and `plan` still hold no App key — the key lives only in
`shipmate-engine`, which those jobs do not bind. For an infrastructure
repository the standing residual is arbitrary code execution offered to anyone
who can open a pull request *from a branch in the repository*.

**The App key is inside a workflow a fork pull request can start.** The
reason is the trigger: `entry.yml`'s `plan` job runs on `pull_request_target`,
which fires for a fork. Two things keep it out of reach, and they are both structural
rather than conventions. The trusted `publish` and `summary` jobs decline unless the head
repository `facts` reported equals `github.repository`, and an absent or empty
value is a refusal, not a pass: a job-level `if:`, so neither job starts, no
deployment is created and the environment is never entered. And neither has a
checkout, so even admitted it would run nothing the fork wrote. The other seven
jobs holding the key check nothing out either. `claim` runs only on a
`workflow_dispatch` carrying a comment id, which a fork's pull request event never
is. `retarget`'s `if:` requires the head repository id to equal this
repository's, so a fork's base change skips it, and it checks nothing out. `progress` carries the head-repository clause in its own `if:` and runs
only on a `workflow_dispatch`. `defer` skips at job level on a payload whose
head repository id is not this repository's, and its first step refuses a head repository other
than this one before any step uses the key. `defer-auto` carries the
head-repository clause too, and
runs only on the first attempt of a ready-for-review run that deferred. `gate-hold` runs only in a
run that was not cancelled, and then when `summary` was cancelled or failed, or
was skipped beside a `facts` and a `detect` that both succeeded on a different
head or base branch. A refused `summary` is skipped, not cancelled or failed, and a
fork's run never reaches the last case: `detect` refuses a fork's head.
`outcome` carries `summary`'s head-repository clause in its own `if:`, except
after a failed `facts` on a commented plan, when no head is known.
Both the fact and
the comparison live in engine-owned, SHA-pinned YAML (`docs/github-app.md`
§Key-exposure boundary), so a consumer supplies neither and can neither fail it closed nor
loosen it.

**The `release` job holds the key on a fork's close too.** `entry.yml`'s
`release` job runs on `pull_request_target` `closed` with no fork clause, and
engine `release.yml` binds `shipmate-engine` and mints a `contents: write`
token to release the locks. Three things bound that step: the job checks nothing out, so it runs only engine
code; every value it reads is the event payload GitHub writes (the pull
request's number, head SHA, `merged` and `closed_at`), none of which the fork
can use to steer what is deleted, because the lock release reads the head SHA only on the
merged path, which a maintainer controls; and it deletes only cell locks held
by that pull request's number, which a fork never holds: `shipmate apply` refuses a head branch outside this
repository (the same-repository apply requirement, `CONTRACT.md`
§Comment-ops), so no `lock` job or acquiring `entry` or `entry-beside` ever runs for a fork. Its other
step, which deletes a closed drift pull request's branch, runs only when the head
repository's id is this repository's.

**`workflow_dispatch` keeps every fact out of a dispatcher's hands.** A commented
`shipmate plan` `workflow_dispatch`es the same `shipmate.yml` the autoplan runs
in, and a dispatch reaches strictly less than a pull-request event does: the body
carries the verb that selects `entry.yml`'s `plan` job and the pull request's number,
GitHub refuses a dispatch naming an input the file does not declare (HTTP 422, no
run), and the consumer's `shipmate` job forwards none of the file's inputs to the
engine — it passes secrets and one input, `runs_on`, a label written in the file
rather than a dispatch value, and `entry.yml`'s `plan` job passes `plan.yml` only
that `runs_on`. Everything the guards
decide on — the head SHA, the head repository, the draft flag — is then derived
from that number by `actions/pr-facts`, which asks the API for the pull request.
That derivation is deliberate: the fork refusal keys on the head repository, so
a caller holding `actions: write` — comment-ops, the post-merge run's re-plan of
open pull requests, a plan run's re-plan of a moved head, the drift
`report` job's re-plan, and the `auto` dispatch of `publish`, `summary` and `defer-auto` mint an App token to dispatch,
and any workflow file may grant itself that scope — must not be able to *state*
one. A number
cannot lie about its own head repository, and a number naming a fork's pull
request resolves to that fork, which `detect`'s `actions/pr-facts` step refuses before
its checkout, exactly as it refuses one on the autoplan leg. `pull-requests: read` sits on the
jobs that read the pull request through the API: `facts` and `detect`, which
read it by number on the dispatch leg, and `draft`, which reads the draft flag
once more on an autoplan whose payload says draft. `defer` runs
`actions/pr-facts` on a payload that is not a draft, so it reads nothing
through the API, and its job grants nothing. What the dispatch leg does add is an
authorization step ahead of comment-ops' dispatch: it sends one only for a
commenter whose permission on the repository is `write` or `admin`
([`../CONTRACT.md`](../CONTRACT.md) §Comment-ops). A branch-pushed workflow can
send the same dispatch with its own `GITHUB_TOKEN`; the run still executes only
the default branch's workflow code, and derives every fact from the number as
above.

**The `actions/checkout` refusal does not reach this leg, which is why step
order matters here.** That refusal was measured under `pull_request_target`; a
dispatched run carries no pull-request context for it to key on, so on this leg
`detect`'s own refusals are the only ones — measured 2026-08-29, without the
`actions/pr-facts` refusal: a dispatched plan naming a real fork's pull request
checked that fork's head out, `build-matrix` failed `detect` with its fork
refusal, both terramate steps were skipped (the two commands were still
separate steps; today they are one `hcl-check` step), and no trusted job
that publishes started. Engine
`plan.yml`'s `detect` therefore refuses a fork in `actions/pr-facts` before
the checkout, so the fork's head is never fetched, and runs `build-matrix`
before the `hcl-check` step, which runs `terramate fmt --check`,
`terramate generate` and `terramate run --dry-run`, so a fork is turned away
before any of them evaluates the tree it wrote. Keep that order: reversed, a fork past the `actions/pr-facts` refusal would
have its HCL evaluated (and generated from) by the `hcl-check` step first. What the reversed order would cost is
bounded — `detect` holds `contents: read` and no App key, binds no
environment, runs no `tofu`, and only a commenter with `write` or `admin`
permission can start the run at all — but a guard reaching one step less far
is exactly the kind of difference worth not having.

The refusal in `detect` is loud (a red step) rather than a quiet empty matrix,
because, where a rule requires the gate, a fork pull request could not merge
either way: with the `publish` and `summary` jobs declined, no `shipmate / gate` status is
ever written and the required check never appears. A green "nothing to plan"
would leave an outside contributor waiting on a gate that structurally cannot
arrive. Comment-ops has nothing to
dispatch either — no gate, no reviewed plan to point `shipmate apply` at.

So the fork model is safe but not self-service: a maintainer must bring the
branch into the repository (`gh pr checkout` then push to a branch) for it to
plan and apply — which is exactly what the refusal message tells the
contributor to ask for. Plan that in, rather than granting push access to make
the inconvenience go away — and resist the other shortcut, a second
`pull_request_target` workflow to do something useful on fork pull requests.
Whether that is safe is the shape question stated at the top of this page; in
the shape a labeler usually takes it trades the property this section rests on
for exactly the exposure control 1 exists to limit.

## What pull-request code holds

Three engine jobs run code from a branch: `plan.yml`'s `plan` and each apply
cell's `apply` job in `cell.yml`, on every apply path, check out the pull request's head; `unlock.yml`'s `unlock` checks out the ref it
was dispatched with, a pull request's head when commented. Each is a matrix of
cells, and each cell binds one GitHub Environment, the bound environment:
`<env>-plan` for a plan cell, `<env>-apply` for an apply or unlock cell, or the
bare `<env>` on both paths when the environment's entry holds `split: false`.
The bound environment's required reviewers, secrets, variables and OIDC subject
apply to the cell. None of the three binds `shipmate-engine`, so none holds the
App key (§16). An apply cell's `apply` job refuses at its first step, before
any pull-request code runs, when a `SHIPMATE_APP_PRIVATE_KEY` secret reaches
it: from its bound environment, or from a repository or organization secret,
which every stage passes to the cell. A repository- or organization-scoped key
therefore makes every `apply` refuse.

On a run whose cells start early (`CONTRACT.md` §Fan-out, Early cells), the
`apply` job starts before its stage is released: beside the environment pre-flight and the
other checks of its stage, not after them. In the first stage of a run of one
lane that includes the cell locks; a run of several lanes takes every lock before
its first stage. The job holds `id-token: write` from its start. Until the
release it refuses the App key, installs the tools and waits; it checks out
nothing, requests no cloud credential and runs no pull-request code. A cell that
is not released fails there. When `detect` finds required reviewers, a wait timer or a custom rule on an
environment of the run, none of its cells starts early.

The cell's `save` job, in the same `cell.yml` call, binds `shipmate-engine`
and holds the App key to complete the cell's apply check and, on a one-cell
run, post the apply result comment. It checks out nothing
and runs no pull-request code. It runs on the cell's `runs_on` runner class
right after the cell's `apply` job ran providers and provisioners from the pull
request on that class. On a GitHub-hosted runner each job gets a fresh machine.
On a reused self-hosted runner, whatever the `apply` job left on the machine
runs beside the key.

These jobs bind `shipmate-engine` too and hold the App key on the `runs_on` runner: `ops` in
`comment-ops.yml`; `review`, `lock` and `summary` in `apply-run.yml`; every stage's `entry` or `entry-beside`;
`publish` and `summary` in `plan.yml`; `release` in `release.yml`; `replan` in `post-merge.yml`; and `report` in
`drift.yml`. None runs pull-request code. On a reused self-hosted runner, whatever an earlier
`plan`, `apply` or `unlock` job left on the machine runs beside the key.
`publish` runs at the same time as the plan cells, so it uses the key only on a
GitHub-hosted runner: it is skipped under a `runs_on` other than GitHub's own
Ubuntu names, and on a self-hosted runner under one of those names it skips every
step. The key is in that job's scope until the job ends.

| Job | Runs without anyone's approval when | Holds |
|---|---|---|
| `plan` | the bound environment has no required reviewers: always for `<env>-plan`, which must have none (row 8); under `split: false` the bare `<env>`'s reviewers hold the plan cells too (§6) | the job token (`contents: read`); an OIDC token for the bound environment's role, service account or Azure client, under `split: false` the apply one (§7–9); `SHIPMATE_SECRETS` and `SHIPMATE_ENCRYPTION_KEY`; the variables the cell is handed ("What the engine receives from your repository"); a cache token that cannot save |
| apply cells' `apply` job | both: the pull-request condition below admits the apply, and the bound environment has no required reviewers | the job token (`contents`, `actions`, `checks` and `pull-requests: read`; `actions: read` lists and downloads other runs' artifacts); an OIDC token for the bound environment's role, service account or Azure client; `SHIPMATE_SECRETS` and `SHIPMATE_ENCRYPTION_KEY`; the variables; the decrypted reviewed plan; a cache token that cannot save |
| `unlock` | the bound environment has no required reviewers; unlock reads no review decision | the job token (`contents: read`, and `actions: read`, which lists and downloads other runs' artifacts); an OIDC token for the bound environment's role, service account or Azure client; `SHIPMATE_SECRETS`; the variables; a cache token that cannot save. No encryption key |

The pull-request condition is the review decision GitHub reports for the pull
request. `scripts/authorize` reads it when `shipmate apply` is commented and
refuses there any decision the list below does not admit; `apply-run.yml`'s
`review` and `detect` jobs each read it again in the apply run, `scripts/apply-detect`
decides on `detect`'s value, and the job that acquires the locks (`lock`, or a one-lane run's first stage `entry` or `entry-beside`) refuses unless the two agree. The decision admits an apply to an environment when it
is:

- `APPROVED`. The engine checks no freshness of its own: whether a push after
  the approval resets the decision is up to the ruleset's freshness settings
  (§3–5).
- `NONE`, which the engine reads when GitHub returns a null decision because no
  review rule applies — for example a rule requiring no approval with
  code-owner review off, a base branch no `pull_request` rule covers (row 21),
  or a code-owner rule owning none of the changed files.
- `REVIEW_REQUIRED`, on an environment whose entry holds `review: false`.

`REVIEW_REQUIRED` on any other environment, and `CHANGES_REQUESTED` on every
environment, do not admit it: a targeted apply refuses, a bare or `auto` apply
holds that environment, and a bare comment refuses outright when the decision
admits no environment (`CONTRACT.md` §Comment-ops). Any other value, or none,
fails every apply form before it reads a check. An `apply_mode: auto`
environment, which must hold `review: false`, applies from the push's autoplan
with no command (§1). The post-merge run reads no review decision and applies
nothing.

Three properties of these jobs bound what that code reaches:

- **The checkout keeps no copy of the job token on disk; the job still holds
  it.** Each of the three checkouts sets `persist-credentials: false`, which
  removes only the token's copy in the checkout's git configuration. Treat the
  job token in the table as held by the pull request's code.
- **Plan and unlock runs, apply cells and an apply run's `detect` job cannot
  write the Actions cache.** `plan.yml` and `unlock.yml` declare
  `cache-mode: read`, as do each apply cell's `apply` and `save` jobs and an
  apply run's `detect` job, and the cache service enforces it on the job's token:
  a save that got past `actions/cache` was refused (measured).
- **A repository-wide encryption key spans environments.** Set as a repository
  or organization secret (`CONTRACT.md` §Plan artifact encryption),
  `SHIPMATE_ENCRYPTION_KEY` is one value, and `scripts/plan-crypt` derives
  nothing per environment, so it seals every environment's plan artifacts. Code
  in a plan or apply cell can decrypt every one of them it can fetch. An
  environment holding its own value on its plan and apply environments is outside
  that set.

A plan cell holds the key, whatever the repository layout. Put environments whose
apply or unlock cells run without approval in a repository of their own, with its own
`SHIPMATE_ENCRYPTION_KEY` value. The Actions cache and the job token are per
repository, so that code then reaches only that repository's cache, token and
key. Replace the key when someone who could push such code loses that
access, as for the App key (row 14); `CONTRACT.md` §Plan artifact encryption,
"Rotation", states what a new key leaves undecryptable.

**A public repository allows `pull_request_target` for `shipmate.yml` alone
(row 22).** The event policy targets the workflow path
`.github/workflows/shipmate.yml`, so the events are allowed for that file and
never repository-wide
([`setup-reference.md`](setup-reference.md#allow-shipmates-events-on-a-public-repository)).
The engine's own fork handling does not change: a fork's pull request starts `facts`, `detect`, which refuses it, and `release`; on a payload that says draft it starts `draft`, and `detect` only when that re-read answers not draft. Plan and apply refuse it
("Contributors without push access") and unlock refuses it (`CONTRACT.md`
§Comment-ops).

## What none of this fixes

- **A fabricated planned-cell count.** The gate holds unless the number of
  `cell-summary.*` artifacts read equals the count `detect` reported and every
  cell it named has one (see `CONTRACT.md` §Plan comment). That count and those
  names come out of the plan run, which executes the pull request's own code, so
  an author with write access can report any count they like — including a zero that
  greens a quiet gate over stacks that were planned. The check catches a
  download or parse that came up short, not a privileged author, who can already
  fabricate the whole artifact surface the summary reads: the cell summaries,
  the `cell.json` verdicts, the `.otplan` files. What that author cannot
  do is publish a `plan.txt` describing a different plan from the `.otplan`
  beside it — the artifacts are still theirs, but they have to agree (see "The
  plan text a reviewer approves"). Nothing here makes the gate
  unforgeable from inside the repository; control 1 (who can push a branch) is
  what bounds that.
- **Plan-time code execution.** Reviewing a plan means reading output produced
  by a pipeline running the author's code. A hostile provider, an `external`
  data source, or a module the branch points at executes during plan. Control 8
  bounds the damage; nothing eliminates it. Binding the plan text to the
  `.otplan` makes the reviewer's copy honest about the plan; it does nothing
  about the code that ran to produce both.
  `shipmate doctor`'s plan-environment secret probe reports what such an
  environment *stores*; it cannot observe what plan-time code does with it, and
  a credential the consumer's own workflow maps in from a repository secret is
  outside what it can see at all.
  What plan-time code reads leaves over the runner's network, and a
  GitHub-hosted runner allows all outbound traffic. Restricting egress is the
  consumer's control, not the engine's: point the `shipmate` job's `runs_on:` at a
  self-hosted runner behind an egress allowlist, or at GitHub-hosted runners
  attached to a private network you filter.
- **Pull-request code in a cell that runs without approval.** A split
  environment's plan cells always run so, and apply and unlock cells do
  whenever the conditions in "What pull-request code holds" are met. That code
  holds what its cell holds: the job token, and in a plan or apply cell the
  encryption key; `persist-credentials: false` keeps neither out of its reach.
  Required reviewers on the bound environment (row 6) bound apply and unlock
  cells, and a repository of their own bounds the environments whose apply or
  unlock cells go without them. A split environment's plan cells have no bound
  in the repository beyond who can push a branch (§1–2).
- **A crafted tool or provider cache entry.** Nothing verifies a restored
  provider archive: the lock file verifies provider packages, not the archive around them. The Terramate and OpenTofu
  release files that `setup` restores in every job (`CONTRACT.md` §Runner
  prerequisites) are verified per tool against the committed signer keys, so a
  planted tool entry costs each job a download until it is deleted, never an
  unverified release file. `actions/cache` restores an entry with `tar -P`,
  though, so a crafted tool or provider entry can write files outside its cache
  directory, which nothing verifies. Only jobs running the default branch's
  merged code write tool and provider entries (a post-merge run's `detect` and
  `warm` jobs and drift cells), so a crafted entry takes a merge or write
  access to the default branch.
  `setup` replaces a restored release directory or file that is a symlink,
  unreadable or not a regular file; that handles a corrupt or stale entry and is
  no defence here, because the extraction has already run.
  Plan and unlock runs, an apply run's `detect` and apply cells' `apply` jobs
  cannot save (`cache-mode: read`).
- **Anyone who can read the repository's Actions runs can download a plan
  artifact.** It is ciphertext under `SHIPMATE_ENCRYPTION_KEY` (`CONTRACT.md`
  §Plan artifact encryption). Whoever holds the encryption key reads it (§7–9).
- **Every cell-running job can mint an OIDC token.** GHA's `permissions:`
  cannot be an expression, so `id-token: write` on the apply cell, unlock, plan and
  drift jobs is not gated on an account resolving — every consumer, cloud or not, runs
  every cell in a job that can mint an OIDC token for any audience, from a job
  that runs tofu over branch-authored configuration (see "Plan-time code
  execution"; on the apply side the cell runs the reviewed plan, but the
  Terramate configuration around it is still the branch's). The engine cannot avoid this: the grant is per job, statically.
  The only mitigation is on the cloud side — an `environment:` claim condition
  on every role that trusts this repository's OIDC provider, or an exact subject binding on
  every service account and Azure client (control 9), so
  a token minted in one job cannot use an account meant for another. A role whose
  trust policy names only `repo:<owner>/<repo>:*` is assumable from every job
  here, including a plan cell, and so is a service account bound to a `principalSet://`
  that holds the repository.
- **A `.tf` file nobody committed.** Terramate's `git-untracked` /
  `git-uncommitted` safeguards do not run on a cell (see `CONTRACT.md`
  §Terramate safeguards), and `outdated-code` only checks files Terramate
  itself generates and hand-written files that carry the name of a `generate`
  block, one that does not apply to the stack included (its `condition` is false
  or its `stack_filter` excludes the stack). A stray `evil.tf` in a stack
  directory — left by an earlier job on a self-hosted or otherwise reused runner, or written by a consumer
  workflow step that runs before `plan-cell` — is read by `tofu plan` and baked
  into the reviewed `.otplan` with nothing flagging it. On ephemeral
  GitHub-hosted runners the checkout is fresh each job and the only writer is
  shipmate itself; on a reused runner, a `git clean -xdf`-equivalent before the
  plan job is the consumer's control, not the engine's.
- **Reviewer comprehension.** The exact-plan invariant guarantees the applied
  plan is the reviewed one. It guarantees nothing about the reviewer having
  understood it.
- **Branch-controlled configuration.** Stack tags come from the pull request
  branch. They shape what the engine does; they do not constrain what it is
  allowed to do. `needs`, `apply_mode`, `review`, `max_parallel`, `command_hints` and `tools` are not on this list:
  they live in `.github/shipmate-config.yml`, read from the default branch with the
  rest of it, so a branch can neither reorder its own apply waves,
  drop its own exclusion, exempt itself from review, raise its own fan-out,
  change what its own plan comment shows nor choose the tool versions its own plan runs.
- **The gate is an assertion, not a proof.** The App identity and pull request
  approvals are out of a push-capable developer's reach only because control 16
  keeps the App private key on the `shipmate-engine` environment, unreadable
  from a branch-authored workflow. A holder of that key can forge both. The
  gate remains an assertion produced by the author's own pipeline, and the
  enforcing controls are the code-owner-required pull request approval and the
  `<env>-apply` environment reviewer. Do not claim the gate is unforgeable.
