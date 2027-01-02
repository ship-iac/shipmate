# Troubleshooting

An index of failures, what `shipmate doctor` reports and who may ask for it, then
each failure and its remedy. [`../CONTRACT.md`](../CONTRACT.md) is the source for
the semantics behind them; `branch-protection.md` and `github-app.md` are the
settings pages.

Wherever this page says the gate blocks or holds a merge, that holds where a
ruleset requires `shipmate / gate` ([`concepts.md`](concepts.md) §Apply before
merge); on a private repository on GitHub Free nothing requires it.

On an apply run whose cells start early ([`../CONTRACT.md`](../CONTRACT.md) §Fan-out,
Early cells) the job `entry-beside` does the work of a stage's `entry`, which shows as
skipped. Wherever this page names `entry`, read the one that ran.

## Find a failure

Search this page for the error text, or start from what stopped.

| What stopped | Go to |
| --- | --- |
| The comment got no reply, or a reply about starting its run; or the run's jobs are missing, skipped, without a runner, or fail before their first step | [No answer, or no run starts](#no-answer-or-no-run-starts) |
| A refused configuration file, a missing encryption key, a tool or provider install, a disk or the GitHub API | [Configuration, tools and the runner](#configuration-tools-and-the-runner) |
| A cell has no credential, or its GitHub Environment is missing or refused | [Cloud login and GitHub Environments](#cloud-login-and-github-environments) |
| The plan run failed, planned nothing or planned less than expected, or `shipmate / plan run` stays in progress | [Plan](#plan) |
| `shipmate / gate` is missing, red or stays pending | [Gate](#gate) |
| The apply waits for another run, stopped before its cells ran, or left some of them pending | [Apply refused, held or waiting](#apply-refused-held-or-waiting). Not listed there: [Apply cell](#apply-cell) or [After the merge](#after-the-merge) |
| One stack's apply job failed, or its check did not complete | [Apply cell](#apply-cell) |
| An `apply_mode: auto` environment did not apply by itself | [Auto apply](#auto-apply) |
| `🔒 locked by`, `state lock held:`, locks an apply could not take, or a refused `shipmate unlock` | [Locks](#locks) |
| A check is titled `State not confirmed` | [Unconfirmed state](#unconfirmed-state) |
| The post-merge run failed, or a merge or close left something behind | [After the merge](#after-the-merge). A lock left behind: [Locks](#locks) |

### No answer, or no run starts

- [👀 on the comment, and no plan comment or reply](#eyes-reaction-and-no-plan-comment-or-reply)
- [`could not claim this command for its run`](#could-not-claim-this-command-for-its-run-so-the-command-was-not-started)
- [`dispatching its workflow failed, so no run started`](#dispatching-its-workflow-failed-so-no-run-started)
- [`dispatching its workflow failed with a server or network error`](#dispatching-its-workflow-failed-with-a-server-or-network-error-so-a-run-may-have-started)
- [`the dispatch answered with an error, but this command's run is listed`](#the-dispatch-answered-with-an-error-but-this-commands-run-is-listed)
- [Every job of the dispatched run was skipped](#a-dispatched-verb-produced-a-run-in-which-every-job-was-skipped)
- [A public repository's run ends `startup_failure`: no plan, comment or gate](#a-public-repositorys-pull-request-gets-no-plan-comment-or-gate-status)
- [`Invalid secret, SHIPMATE_ENCRYPTION_KEY is not defined in the referenced workflow`](#invalid-secret-shipmate_encryption_key-is-not-defined-in-the-referenced-workflow)
- [Every engine job fails before its first step](#every-engine-job-fails-before-its-first-step)
- [Engine jobs stay queued with no runner](#engine-jobs-stay-queued-with-no-runner)
- [`fork pull requests are not supported`](#fork-pull-request-refused)
- [`shipmate applies and unlocks only branches of this repository`](#shipmate-applies-and-unlocks-only-branches-of-this-repository)

### Configuration, tools and the runner

- [`.github/shipmate-config.yml` is rejected, or a setting does not take effect](#githubshipmate-configyml-is-rejected-or-its-settings-do-not-take-effect)
- [`the pull request head's .github/shipmate-config.yml:`](#the-pull-request-heads-githubshipmate-configyml-refusals)
- [`SHIPMATE_ENCRYPTION_KEY is not set or is empty`](#the-encryption-key-is-missing-shipmate_encryption_key-is-not-set-or-is-empty)
- [`it configures no backend`, `its backend is`, `its backend type`, `its init record`](#it-configures-no-backend)
- [`VERSIONS` is refused](#versions-is-refused)
- [`Terramate checksum verification failed`, `OpenTofu checksum verification failed`](#terramate-checksum-verification-failed-or-opentofu-checksum-verification-failed)
- [`Terramate install failed`, `OpenTofu install failed`](#terramate-install-failed-or-opentofu-install-failed)
- [`Tool cache entry failed verification`](#tool-cache-entry-failed-verification)
- [`Failed to install provider`](#failed-to-install-provider-existing-cached-package--does-not-match-the-content-of-the-downloaded-package)
- [`Provider cache entry not saved`](#provider-cache-entry-not-saved)
- [`could not install python3-yaml`, `the engine needs PyYAML`](#could-not-install-python3-yaml-or-the-engine-needs-pyyaml)
- [`could not be encrypted: openssl or the disk failed on the runner`](#-could-not-be-encrypted-openssl-or-the-disk-failed-on-the-runner)
- [`gh did not answer within <n> s`](#gh-did-not-answer-within-n-s)
- [`waiting 60 s for GitHub's secondary rate limit`](#waiting-60-s-for-githubs-secondary-rate-limit-then-retrying-command-failed-1-gh-api-)

### Cloud login and GitHub Environments

- [The cell resolves no cloud credential](#a-cell-fails-with-no-cloud-credential)
- [The Google Cloud login is refused](#the-google-cloud-login-is-refused)
- [The Azure login is refused](#the-azure-login-is-refused)
- [`AuthorizationPermissionMismatch`, on Azure](#a-cell-fails-with-authorizationpermissionmismatch-on-azure)
- [`this run would bind GitHub Environment(s) that do not exist`](#this-run-would-bind-github-environments-that-do-not-exist)
- [`is not allowed to deploy to <environment>`, in a plan or drift cell](#a-plan-or-drift-cell-is-refused-before-its-first-step)

### Plan

- [`file(s) not formatted`, `generated file(s) stale`, `refused by terramate run as outdated`](#detect-failed-n-files-not-formatted-n-generated-files-stale-or-n-files-refused-by-terramate-run-as-outdated)
- [`stack ordering cycle through`](#stack-ordering-cycle-through-stacks)
- [`needs order inverted`](#needs-order-inverted-fix-default-branch-needs-or-tags)
- [`the pull request's head shares no history with its base`](#the-pull-requests-head-shares-no-history-with-its-base)
- [`could not resolve the merge base`](#could-not-resolve-the-merge-base-of-the-pull-requests-base)
- [`the pull request's head and its base <sha> have <n> merge bases`](#the-pull-requests-head-and-its-base-sha-have-n-merge-bases)
- [`changed path(s) hold a double quote, a backslash or a control character`](#changed-paths-hold-a-double-quote-a-backslash-or-a-control-character)
- [`plan-cell needs the expected-head input`, `The plan would describe a tree nobody reviewed`](#plan-cell-needs-the-expected-head-input-or-the-plan-would-describe-a-tree-nobody-reviewed)
- [`cell(s) are not planned`: a cell is behind the base](#a-cell-is-behind-the-base)
- [The pull request planned zero cells](#a-pull-request-planned-zero-cells)
- [A plan does not show its upstream stack's change](#a-stacks-plan-does-not-show-its-upstream-stacks-change)
- [A ready-for-review run planned nothing](#a-ready-for-review-run-planned-nothing)
- [A cancelled autoplan left red checks](#a-cancelled-autoplan-left-red-checks-on-the-pull-request)
- [`shipmate / plan run` stays in progress](#shipmate--plan-run-stays-in-progress)
- [`shipmate / plan / publish` stopped before it published](#shipmate--plan--publish-stopped-before-it-published)

### Gate

- [`shipmate / gate` never goes green](#shipmate--gate-never-goes-green)
- [`an earlier plan's <n> apply check(s) are still open on this head`](#the-gate-is-pending-over-an-earlier-plans-apply-checks)
- [`could not refresh the gate of <sha>`](#could-not-refresh-the-gate-of-sha)
- [`SHIPMATE_APP_SLUG is empty`](#shipmate_app_slug-is-empty-gate-status-reads-only-the-gate-statuses-the-shipmate-app-created-and-cannot-tell-which-those-are)
- [`could not read the shipmate App's bot user`](#could-not-read-the-shipmate-apps-bot-user-slugbot-cause)

### Apply refused, held or waiting

- [An environment is held for review, or the apply is refused with a review reason](#an-environment-was-held-for-review-or-the-apply-was-refused)
- [An environment was skipped or left pending](#a-bare-or-auto-apply-skipped-an-environment-or-left-one-pending)
- [A cell `waits on` another cell](#an-apply-comment-line-says-a-cell-waits-on-another-cell)
- [`apply refused: <n> cell(s) behind <base>`](#apply-refused-n-cells-behind-base)
- [`planned against a base branch other than <base>`](#apply-refused-stack--env-planned-against-a-base-branch-other-than-base)
- [`its plan records no base branch`](#apply-refused-stack--env-its-plan-records-no-base-branch)
- [`Pull request #<n> head is <sha>, but this dispatch names <sha>`](#pull-request-n-head-is-sha-but-this-dispatch-names-sha)
- [`pr_number is not a pull request number`](#apply-refused-pr_number-is-not-a-pull-request-number-1-to-10-digits-no-leading-zero)
- [`apply aborted: plan run`](#apply-aborted-plan-run)
- [`apply aborted: shipmate plan run <m> of this pull request is still <status>`](#apply-aborted-shipmate-plan-run-m-of-this-pull-request-is-still-status-after-8-minutes)
- [`planned <cells> while this apply waited for it`](#apply-aborted-shipmate-plan-run-m-of-this-pull-request-planned-cells-while-this-apply-waited-for-it)
- [`the live shipmate plan runs of pull request #<n> could not all be listed`](#apply-aborted-the-live-shipmate-plan-runs-of-pull-request-n-could-not-all-be-listed-for-8-minutes)
- [`apply aborted: shipmate plan run <m> of this pull request could not be read`](#apply-aborted-shipmate-plan-run-m-of-this-pull-request-could-not-be-read-for-8-minutes)
- [`the plan recorded for ... was not made on pull request #<n>`](#apply-aborted-the-plan-recorded-for--was-not-made-on-pull-request-n)
- [An apply check another run holds in progress](#an-apply-refused-an-apply-check-another-run-holds-in-progress)
- [`stage <key> cannot start`](#stage-key-cannot-start-reason)
- [`waits for an earlier apply run of this pull request to finish`](#waits-for-an-earlier-apply-run-of-this-pull-request-to-finish)
- [`waits for the apply run of this pull request to finish`](#waits-for-the-apply-run-of-this-pull-request-to-finish)
- [`may wait for an apply run of this pull request that shipmate did not dispatch`](#may-wait-for-an-apply-run-of-this-pull-request-that-shipmate-did-not-dispatch)
- [`may wait for an earlier apply run of this pull request`](#may-wait-for-an-earlier-apply-run-of-this-pull-request-its-apply-runs-could-not-all-be-listed)
- [`cancelled an apply run of this pull request waiting at an older head`](#cancelled-an-apply-run-of-this-pull-request-waiting-at-an-older-head)

### Apply cell

- [The check is titled `Failed: ...`, `Cancelled`, `Not run` or `Not applied (...)`](#an-apply-check-is-titled-failed--cancelled-not-run-or-not-applied-)
- [``apply aborted for `<env>` / `<stack>`: ...``](#an-apply-cell-refused-apply-aborted-for-env--stack-)
- [The cell did not apply because its stage was not released](#the-stage-was-not-released-within-600-s-or-another-failed-wait-for-the-stages-release)
- [`Saved plan is stale`, `does not match the reviewed plan's fingerprint`](#saved-plan-is-stale-or-does-not-match-the-reviewed-plans-fingerprint)
- [`this reviewed plan records no planned commit`, `the reviewed plan was produced from`](#this-reviewed-plan-records-no-planned-commit-or-the-reviewed-plan-was-produced-from)
- [`no plan-text digest recorded for` (also before any cell runs), `the stored plan does not render to the plan text that was reviewed`](#no-plan-text-digest-recorded-for-or-the-stored-plan-does-not-render-to-the-plan-text-that-was-reviewed)
- [`plan files cannot be transferred between different versions`](#plan-files-cannot-be-transferred-between-different-versions)
- [`reviewed plan artifact ... could not be downloaded`](#reviewed-plan-artifact--could-not-be-downloaded)
- [`reviewed plan artifact ... is missing or expired`](#reviewed-plan-artifact--is-missing-or-expired)
- [`reviewed plan artifact ... does not hold the files a plan uploads`](#reviewed-plan-artifact--does-not-hold-the-files-a-plan-uploads-or--which-this-checkout-already-has)
- [`plan artifact ... failed authentication`](#plan-artifact--failed-authentication)
- [`plan artifact ... cannot be read`](#plan-artifact--cannot-be-read)
- [`plan artifact ... could not be decrypted`](#plan-artifact--could-not-be-decrypted-openssl-or-the-disk-failed-on-the-runner)
- [`reaches pull-request code in this apply job`](#reaches-pull-request-code-in-this-apply-job)
- [The check never completes after a successful apply](#an-apply-check-never-completes-after-a-successful-apply)
- [Return an in-progress apply check by hand](#return-an-in-progress-apply-check-by-hand)

### Auto apply

- [Where to look first](#an-apply_mode-auto-environment-did-not-apply-after-its-autoplan)
- [`auto apply not started: the autoplan runs of this head could not be read`](#auto-apply-not-started-the-autoplan-runs-of-this-head-could-not-be-read)
- [`an auto apply may have started: the job that publishes this plan early ended`](#an-auto-apply-may-have-started-the-job-that-publishes-this-plan-early-ended-before-it-could-tell)
- [`auto apply not started: the dispatch failed`, `auto apply may have started`](#auto-apply-not-started-the-dispatch-failed-or-auto-apply-may-have-started-the-dispatch-answered-with-an-error)
- [`auto apply refused: the run's actor is ...`](#auto-apply-refused-the-runs-actor-is--the-runs-triggering-actor-is--or-no-check-run-on-the-head-is-authored-by-the-shipmate-app)
- [`is not the newest autoplan of the head`](#auto-apply-refused-plan-run-n-is-not-the-newest-autoplan-of-the-head-run-m-is)
- [`is <status> and newer than plan run <n>`](#auto-apply-refused-shipmate-plan-run-m-of-this-pull-request-is-status-and-newer-than-plan-run-n)
- [`planned after plan run <n>`](#auto-apply-refused-shipmate-plan-run-m-of-this-pull-request-planned-after-plan-run-n)
- [`the shipmate plan runs of this pull request could not all be listed`](#auto-apply-refused-the-shipmate-plan-runs-of-this-pull-request-could-not-all-be-listed-so-a-newer-one-may-exist)
- [`name no event action that starts an auto apply`](#auto-apply-refused-the-plan-records-of-cells-name-no-event-action-that-starts-an-auto-apply)
- [`say their plan's push landed on a draft`](#auto-apply-refused-the-plan-records-of-cells-say-their-plans-push-landed-on-a-draft)
- [`read returned a malformed answer`](#auto-apply-refused-the-read-read-returned-a-malformed-answer-error)
- [``the run's jobs are not named under the `shipmate` entry job``](#the-runs-jobs-are-not-named-under-the-shipmate-entry-job-shipmateyml-is-not-the-published-file-another-caller-job-or-a-job-beside-it-move-any-other-job-to-its-own-workflow-file-take-the-published-file-with-scriptsrepin-consumer-tag---write-fence-land-it-on-the-default-branch-then-push-a-commit-to-the-pull-request)
- [`head is <sha>, but this run applies <sha>`](#auto-apply-refused-pull-request-n-head-is-sha-but-this-run-applies-sha)
- [``not authorized: `shipmate apply` needs write access to this repository``](#not-authorized-shipmate-apply-needs-write-access-to-this-repository-and-the-autoplans-actor-logins-permission-is-)
- [`not authorized: the autoplan was started by @<login>, a bot account`](#not-authorized-the-autoplan-was-started-by-login-a-bot-account)
- [`not authorized: the autoplan run names no actor`](#not-authorized-the-autoplan-run-names-no-actor-or-no-triggering-actor-login)
- [`not authorized: the autoplan ran as @<login> but was triggered by @<login>`](#not-authorized-the-autoplan-ran-as-login-but-was-triggered-by-login)
- [`⚪ held, the base changed these stacks after this branch left it`](#-held-the-base-changed-these-stacks-after-this-branch-left-it)
- [`⚪ held, an earlier apply run did not apply these cells`](#-held-an-earlier-apply-run-did-not-apply-these-cells)

### Locks

- [A state lock is held](#a-state-lock-is-held)
- [A cell is `locked by #<n>`](#a-cell-is-locked-by-n)
- [A cell is `locked by an unknown holder`](#a-cell-is-locked-by-an-unknown-holder-or-a-lock-ref-targets-a-type-not-a-commit)
- [A cell stays locked after its pull request closed](#a-cell-stays-locked-after-its-pull-request-closed)
- [`could not lock <n> cell(s) of pull request #<pr>`](#could-not-lock-n-cells-of-pull-request-pr-updaterefs-failed-after-k-sends-)
- [`no lock handoff reached this apply's first stage`](#no-lock-handoff-reached-this-applys-first-stage-or-the-lock-handoff-is-not-the-object-this-stage-reads-or-does-not-list-as-many-distinct-cells-as-this-runs-stages-hold)
- [A lock job timed out](#a-lock-job-timed-out)
- [`--evict` refused: `is stacked on this pull request`](#shipmate-unlock-env---evict-is-refused-h-is-stacked-on-this-pull-request)
- [`--evict` refused: `needs more than 20 pages of pull requests`](#shipmate-unlock-env---evict-is-refused-its-chain-of-base-branches-needs-more-than-20-pages-of-pull-requests)
- [`--evict` failed: `could not tell whether #<h> is stacked on this pull request`](#shipmate-unlock-env---evict-failed-could-not-tell-whether-h-is-stacked-on-this-pull-request)
- [`--evict` failed: `a holder's run may still apply`](#shipmate-unlock-env---evict-failed-a-holders-run-may-still-apply)
- [`could not release <n> cell lock(s)`, in the post-merge run](#the-post-merge-runs-summary-failed-releasing-cell-locks)

### Unconfirmed state

- [`The apply step ran and its state is not confirmed`](#the-apply-step-ran-and-its-state-is-not-confirmed)

### After the merge

- [`post-merge refused`: cells were not applied before this merge](#post-merge-refused-not-applied-before-this-merge)
- [`the merged configuration differs from the reviewed head`](#a-post-merge-run-refused-a-cell-whose-merged-configuration-differs-from-its-reviewed-head)
- [`lost its env/* tag after this pull request was planned`](#a-post-merge-run-refused-an-apply-check-on-a-stack-that-lost-its-env-tag)
- [`post-merge refused`: another run holds an apply check in progress](#a-post-merge-run-refused-an-apply-check-another-run-holds-in-progress)
- [`the check-run listing on <sha> is incomplete`, also in an apply run](#a-snapshot-or-post-merge-detect-refused-the-check-run-listing)
- [`could not map <sha> to the pull request that merged it`](#could-not-map-sha-to-the-pull-request-that-merged-it-commitsshapulls-listed-listed-and-none-of-the-100-most-recently-updated-merged-pull-requests-into-branch-has-it-as-its-merge-commit-reading-it-as-a-push-to-branch)
- [`<sha> is the merge commit of more than one pull request`](#sha-is-the-merge-commit-of-more-than-one-pull-request-a-b-so-the-post-merge-run-cannot-tell-whose-apply-checks-to-read)
- [`could not read which pull request merged <sha>`](#could-not-read-which-pull-request-merged-sha-cause-the-post-merge-run-reads-no-apply-check)
- [A merge did not re-plan an open pull request](#a-merge-did-not-re-plan-an-open-pull-request)
- [A drift pull request closed with a commit someone pushed](#a-drift-pull-request-closed-with-a-commit-someone-pushed)

## shipmate doctor

`actions/plan-doctor` runs `scripts/doctor` on every plan run and emits its
findings as workflow annotations titled `shipmate doctor`
(`::warning title=shipmate doctor::<text>` / `::notice title=shipmate
doctor::<text>`) — read-only, never blocking. Comment `shipmate doctor` on a
pull request for a consolidated report: a new comment each time (marker
`<!-- shipmate:doctor -->`, the earlier report minimized as outdated)
combining fourteen live probes.

- **The `shipmate / gate` rule on the default branch is missing or mis-pinned.**
  No active ruleset requires it, or one does but does not pin `integration_id`
  to the shipmate App, or is not strict. On a plan without rulesets (a private
  repository on GitHub Free) it is one notice that merge enforcement is
  unavailable on this plan, and the review-rule probe reports nothing. When the
  rules read fails with any other answer, the step log holds one
  `rules read body:` line per run only if GitHub returned a body of valid UTF-8
  of at most 4,096 bytes that is a JSON object holding at least one of
  `message`, `status` and `documentation_url`. The line holds those of the three
  that are present, as ASCII-escaped JSON.
- **Whether the default branch's `pull_request` rule requires code-owner review
  (`hardening.md` #3–5).** An approval count alone is not reported as sufficient,
  because the shipmate App can submit an approving review. Only a CODEOWNERS
  review is out of reach of a leaked App private key, and only for changed files
  an entry actually owns — the rule is a no-op for unowned paths. This probe
  reads ruleset booleans only; the `CODEOWNERS` probe below reports a file that
  owns nothing, and no probe checks which paths an entry covers.
  `required_approving_review_count: 0` *with* code-owner review on is
  reported as a note: the supported sole-maintainer mode while
  `require_last_push_approval` is off, since at count 0 GitHub required no
  code-owner review from a pull request author who individually owns the changed
  files (measured 2026-10-11; team ownership was not). While the default
  branch's table is readable and an environment is under review, the note names
  the environments under review, which can apply without an approving review and
  are held only where a code-owner review is required for the changed files.
  Count 0 with code-owner review off leaves no unforgeable merge-time control at
  all and warns, and names the environments under review in a second warning.
  Count 0 with `require_last_push_approval` on warns, and omits the
  sole-maintainer note; the note naming the environments under review still
  appears. A sole maintainer cannot
  approve their own last push, so cannot merge. The
  booleans are unioned across every
  `pull_request` rule on the branch, since GitHub enforces the union across
  layered rulesets.
- **A `CODEOWNERS` that owns nothing while code-owner review is required.** The
  default branch's `.github/CODEOWNERS`, `CODEOWNERS` or `docs/CODEOWNERS`, the
  first one present as GitHub reads them, holds no line naming a pattern and at
  least one owner once a `#` comment is cut off, or none of the three exists. A
  pattern with no owner un-owns its paths. No path then has a code owner, so the
  code-owner review holds no pull request. Which paths a rule line matches is not
  checked. A failed file read degrades this probe alone; an unreadable ruleset
  leaves it silent, since the review-rule probe already reports that read.
- **A GitHub Environment (`<env>-plan` / `<env>-apply`, or a single shared
  `<env>`) is missing for a tagged-in environment.**
- **The plan/apply environment protection shape.** A plan environment must have
  no approval-type protection rules — required reviewers or wait timers. A
  deployment branch policy on it is not reported: doctor does not read a plan
  or shared environment's policy entries (§A plan or drift cell is refused
  before its first step). An apply environment with no approval rule is only a
  note, and "no approval rule" is deliberately not "no protection rules":
  GitHub synthesizes a `branch_policy` protection rule for any environment with
  a deployment branch policy, and a branch policy is not a review. The role
  each environment plays comes from `split: false` in its `environments.<env>`
  entry of `.github/shipmate-config.yml`, read from the default branch's copy
  that every run binds from; when that copy cannot be read or is invalid, these
  environment probes are skipped with a note. `shipmate-engine` carrying
  approval rules warns that every job reading the App private key waits for
  them. A shared environment carrying
  approval rules warns that they stall the plan cells and every drift sweep
  covering it; its missing approval rules are a note, and so is its custom
  deployment branch policy, which must admit the default branch because
  shipmate runs plan cells there. An apply or shared environment with no deployment branch
  policy warns, because every apply and unlock binding it refuses. So does one
  whose policy is not a custom policy:
  ``GitHub Environment `<name>`'s deployment branch policy is not a custom policy, so an apply or unlock that binds it is refused; in an apply, earlier stages may already have applied. On a repository that protects its default branch with a ruleset only, a protected-branches policy admits a branch no rule covers. Run `scripts/onboard` (docs/getting-started.md), which replaces it with a custom policy naming the default branch, or switch it to selected branches in the environment's settings.``
  Run `scripts/onboard`: it reports `update <name>` and replaces the policy
  with a custom one naming the default branch.
- **The secrets a plan environment holds, names only.** The API never returns a
  value. A plan cell runs branch code with whatever that environment releases
  and control 8 forbids approval rules on it, so the finding is a note giving the count
  — exact unless the listing was too long to read whole — and a capped list of
  the names. A crowded environment's later names are not printed, so that one
  finding cannot spend the whole report's size budget.
  `SHIPMATE_APP_PRIVATE_KEY` among them is a warning. A `SHIPMATE_SECRETS`
  holding the read key is the configuration
  [`../CONTRACT.md`](../CONTRACT.md) §Which environment supplies which key asks
  for, so seeing it
  named in this note is expected.
- **Whether the `shipmate-engine` environment exists, and whether its deployment
  branch policy actually names the default branch.** See `hardening.md` #16 and
  `github-app.md` §Key-exposure boundary.
- **A workflow file that does not parse as YAML.** One note per file, read at the
  commit under examination, naming the parser's message; `shipmate.yml` is read
  even when the listing does not reach it. The probes below skip such a file and
  still check every file that parses.
- **A workflow file other than `shipmate.yml` declares the `pull_request_target`
  trigger.** It runs at the default-branch ref, whatever the pull request's
  base, with the repository's secrets, and a
  workflow that also acts on content the pull request author controls from a job
  naming an environment hands those secrets to a fork (`hardening.md`).
  `shipmate.yml` is exempt by exact name because it uses the trigger in the one
  shape that is safe, with the credentialed job checking nothing out. The probe
  reads the same workflow files as the pin probe, at the same commit, so a pull
  request that removes the trigger is not still reported for it.
- **Engine action-pin freshness in the consumer's own workflow files.** Each is
  read at the commit under examination, so the pull request that bumps a stale
  pin is not itself reported stale. It covers only pins of the engine's own
  repository, which the probe learns at runtime from `SHIPMATE_ENGINE_REPO`, set
  from `job.workflow_repository` by the engine job that runs it, rather than
  from any hardcoded slug — another org's shared action is not shipmate's to
  report on. Its engine release check warnings stay out of the plan comment's
  doctor count and its post-or-skip rule. When the engine SHA pins of the
  consumer's workflow files, drift files included, hold more than one commit,
  two engines' rules run against one repository, and doctor warns
  `` The engine pins disagree: `<file>` at `<sha>`, .... Pin every workflow file to one engine commit (docs/releasing.md, Re-pin a consumer). ``.
  This warning counts toward the plan comment's doctor count. Otherwise, when a
  workflow file does not parse as a workflow mapping, its pins are unknown and
  doctor notes `` engine pin agreement not verified: `<file>` could not be read as a workflow mapping. ``
- **Whether `shipmate.yml` is wired as published.** One read of the file, at
  the commit under examination, feeds six checks, so an unreadable file
  leaves all six unverified together. A call counts only when it names the
  engine repository doctor runs from, in any letter case: a fork, a renamed
  engine or a wrapper workflow does not count. When that repository could not
  be determined, the shape, drift-call and fence checks are a note
  saying so, and the dispatch, trigger-types and `run-name` checks still run:
  - Whether it is one job, `shipmate`, calling the engine's `entry.yml`.
    GitHub names a called workflow's check runs `<caller job> / <callee job>`,
    so that job id is what makes the plan cell checks
    `shipmate / plan / <env> / <stack>` and lets the plan comment's `plan`
    links and the engine's own reads of a run's jobs find them. A file with no
    `shipmate` job calling `entry.yml` is reported, and so is a `name:` on it
    other than `shipmate`, which renames every engine job so every engine read
    of a run's jobs refuses, and each other job but a drift call: a second
    engine call runs the work twice, and any other job runs on every shipmate
    event. A file calling no engine workflow at all
    is one finding: no pull request is planned and no comment is answered.
    Take the published file with
    `python <engine>/scripts/repin <consumer> <tag> --write-fence`.
  - Whether it can serve a dispatched verb at all. That needs the
    `workflow_dispatch` trigger every commented verb dispatches; all five inputs
    those bodies name (`verb`, `environment`, `ref`, `pr_number` and
    `comment_id`); a `verb`
    offering the whole option list `entry.yml` routes, since a missing option is
    refused at the dispatch form and at the API while an extra one offers a verb
    no job selects; and no input but `verb` declared `required: true`, because a
    body that leaves one empty is refused whole — so a required input of your
    own refuses every verb, not just the one it was added for. Each is refused
    at dispatch time with an HTTP 422 and no run created; the comment-handling
    run carries the error, and the dispatch failure reply on the pull request
    links it when it can be posted. When the trigger or an input is missing,
    the reply names the remedy in place of the log pointer; for an input that
    is `scripts/repin --write-fence` (`CONTRACT.md` §Comment-ops).
  - Whether its `pull_request_target` types are exactly the fence's `opened`,
    `synchronize`, `reopened`, `edited`, `ready_for_review` and `closed`. A
    missing type starts no run for its event, and nothing else shows it: without
    `closed`, no cell lock of a pull request closed without merging is released;
    without `edited`, a retargeted pull request is not re-planned, its gate
    keeps the result planned against the old base, and a plan run in flight
    when the base changed writes nothing and leaves any publish hold it wrote. The
    finding names what each missing type loses, and any extra type, which
    starts a plan the fence never routes.
  - Whether its `run-name` is the fence's, compared as one string: outside
    `${{ }}` every character, spaces included, is title text. A dispatched run
    titled outside the grammar in `CONTRACT.md` §Check names may not be
    identified, with the consequences that section lists. Re-pin the file with
    `python <engine>/scripts/repin <consumer> <tag> --write-fence`, then review
    the Git diff and restore any local edit it replaced; if the script declines to
    write the file, reconcile it with the fence by hand.
  - Whether it calls the engine's `drift.yml`. A drift job in `shipmate.yml`
    runs on that file's triggers, and its jobs are listed outside the
    `shipmate` entry job, so every `auto` apply and every reader of a plan
    run's jobs refuses until it moves (§``the run's jobs are not named under
    the `shipmate` entry job: ...``). Move the drift job to a workflow file of its own, and drop the
    `schedule` trigger and the `drift` verb option from `shipmate.yml`
    ([`drift.md`](drift.md)).
  - Whether the whole file equals the fence
    [`getting-started.md`](getting-started.md) publishes at the engine commit
    doctor runs from, rendered for the repository's default branch. The two are
    compared parsed, so comments, quoting and key order do not count, and the
    `shipmate` job's `uses:`, a non-empty string `runs_on` and a
    `name: shipmate` are left out, so a custom runner label is not reported.
    The finding names up to six key paths that were added, removed or
    changed, such as `jobs.shipmate.permissions.checks`, and how many more; a
    key that is empty, or holds a space, a dot, a double quote, a comma or
    anything outside printable ASCII, is shown in double quotes with JSON
    escapes, and an integer too large to print shows as `<integer key>`.
    The comparison runs only while every engine ref in the file is that
    commit; a file pinned elsewhere, such as on a re-pin pull request or at
    `@main`, gets a note naming its pin instead, as does a fence that cannot
    be read. A finding of any check above skips it. `--write-fence` replaces
    every local edit, a custom runner included.
- **Whether `.github/shipmate-config.yml` at the commit under examination is valid.**
  Read through the API at that commit, never from the default branch and never
  substituted by it, so a malformed or misplaced setting is reported on the pull
  request that introduces it rather than after it merges. A missing or unreadable
  file is a note saying so, never an all-clear. Only the checks a file can be judged
  on by itself run here — the top-level keys, `layout`, `max_parallel`,
  `command_hints`, `tools` and the environment entries; `tf_vars`-layout coverage and
  unused entries need a plan matrix or a whole-tree environment scan, and the
  verdict names them as unchecked. A valid file also gets its `needs`, `apply_mode` and `max_parallel`
  values read back, absent ones included: `apply_mode: targeted` set on no entry is
  legitimate configuration that no validator can question, and it means a bare
  `shipmate apply` applies production too. Each environment set to
  `apply_mode: auto` is named on one more line, which is absent when none is. Each variable reference is resolved
  and listed as `<key> from variable <NAME>`; an unset one is the invalid-file
  finding, which is how a pull request adding it learns before the merge.
  Execution keeps reading the default branch's copy — this reports, it changes
  nothing a run uses.
- **Whether the shipmate App installation still grants the manifest's full
  permission set.**
- **Whether any workflow file calls the engine's `drift.yml`.** Read at the
  commit under examination, like the pin probe. A file counts by a job whose
  `uses:` is the call, not by its name, and a call only inside a `#` comment does
  not count. A call counts only when it names the engine repository doctor runs
  from, in any letter case: a fork, a renamed engine or a wrapper workflow does
  not count. With none, no stack is ever checked for drift, which is a note:
  a repository may decline drift on purpose. The note keeps the verdict at ⚪
  with the help hint, never 🟢 no problems found.
  An unreadable file leaves the question unverified, a note, since the call
  may sit in a file the probe could not read; a file that does not parse
  silences the missing-file note for the same reason. So does an engine repository that
  could not be determined, since no call can then be recognised.

Under `#### tool versions every run installs, from the default branch` the report
lists one notice per tool, `<tool> <version> (from <source>)`, the source `tools` or
`VERSIONS`. The lines count toward no verdict. They come from the default branch's
table, not the commit under examination, so on a pull request that changes `tools`
they show the versions in force until it merges. The section is absent when that
table cannot be read or is invalid, or when `VERSIONS` cannot be read: every run
then refuses before it installs anything.

The report carries those findings together with the warning and failure
annotations GitHub already recorded on this commit's workflow runs — shipmate's
own and any other Actions workflow run on that commit; third-party-app-authored
check runs are excluded.

Only thirteen of the fourteen probes can produce a finding from the plan path's
own `annotate`-mode run (`actions/plan-doctor`). The App-permission-drift probe
only has something to report when a full-manifest permission-set mint was
actually attempted, which only `shipmate doctor` does. It is effectively
comment-path-only. `doctor`
degrades to a "could not verify" warning naming each probe that was skipped on
an API error, and always exits 0, so a probe failure never fails the plan run.
One such failure is the App token lacking read access to `rules/branches` or
`environments` — both token mints that drive doctor also request Actions read,
which the environment reads need on some configurations. One endpoint failure
can name more than one probe: the gate-rule and the review-rule probe report
from the same shared `rules/branches` read, so one failure of that read
degrades both. GitHub's answer for a plan without rulesets is the exception: it
is one notice and degrades neither.
The drift-file probe's "could not verify" finding is a note, because its worst
finding is a note.

The engine-pin and fork-trigger probes degrade to a note instead. Both read
`.github/workflows`, and that read legitimately fails on the pull request that
first adds that directory, which is the first `shipmate doctor` any consumer
runs, so the first report a consumer sees carries two notes. Both also decline
rather than guessing when they cannot tell which commit to read, and the pin
probe when it cannot tell which repository the engine is. An environment that
exists but whose settings cannot be read is likewise a note naming it, rather
than the silence a nonexistent environment gets — a nonexistent environment is
the environment-existence probe's finding. The `shipmate-engine` probe degrades the
same way. The plan-environment secret probe warns in both of its degrade
cases: an environment whose secret listing fails is a warning naming it, and the
environments that could be read are still reported; and a
listing too long to read whole warns that whether the environment holds `SHIPMATE_APP_PRIVATE_KEY` could not be
determined, rather than reading as a routine note about the names it did see.

All three environment probes — existence, protection shape, and the
secrets a plan environment holds — cover only the environments of the stacks a
given pull request changed; the declared set comes from that commit's plan
matrix. So the report's all-clear line names the environments it actually probed
instead of implying the repository's environments are all sound, says plainly
when the set was empty, and a clean secret probe says nothing about an
environment this pull request did not touch.
The declared set is the cell summaries of the plan runs this commit's own apply
checks record, so a run whose summaries cannot be downloaded is warned about and
its environments are absent from the set.

`shipmate doctor` also emits untitled `::warning::` annotations on its own
degrade paths: an unreadable PR head SHA, unreadable plan records on this
commit's apply checks, a plan run whose cell summaries could not be downloaded,
a failed check-runs listing or reduction, a failed per-check annotations fetch,
a failed job-summary write, and a failed listing of the pull request's
comments, on which the report is not posted for that run, since the run cannot
tell which earlier reports to minimize. Those annotations land on the
`issue_comment` run executing `shipmate doctor`, at `github.sha`, not on the PR head SHA whose
check runs the harvest reads, so the harvest never reads them back. That job
checks out no consumer content and reads entirely through `gh api` and
`gh run download -R`, so `github.sha` is the default branch's tip.

Separately, the report states plainly when some of the commit's workflow runs
had not finished yet, and when the warnings harvest itself could not complete
(or may be truncated by GitHub's per-step annotation cap), rather than claiming
a false all-clear.

The harvest is deliberately uncurated: it reports the annotations as GitHub
recorded them, including ones from the third-party actions the engine pins, so a
deprecation warning from a pinned action reads the same as a shipmate warning.
That is intended — a known-noise denylist would eventually swallow a real
warning — so treat an unfamiliar line as upstream's until you have checked.

`shipmate doctor` never blocks the gate. It needs write access to the
repository, but no review or reviewed plan, unlike `shipmate apply`
(§Who can ask for the report, and who can see it).

## Who can ask for the report, and who can see it

Only a commenter with `write` or `admin` permission gets the report; it is an
ordinary pull request comment that anyone who can read the pull request can
read, and `shipmate help` is open to every commenter
([`../CONTRACT.md`](../CONTRACT.md) §Comment-ops).

The same rendered report is also written to the run's job summary, so that a
GitHub API outage which loses the comment does not discard the probes. That
surface needs repository read access too, so it admits no one the comment did
not — but it is not as retractable. Each `shipmate doctor` run posts its own
comment and minimizes the earlier ones, and a minimized comment stays readable,
so retracting a report means deleting every report comment that carries it. A
job summary cannot be edited or redacted at all, and every past run keeps its
own copy for the repository's Actions retention window (90 days by default). So
if a report disclosed something you did not want recorded, deleting the comments
is not enough — delete the workflow runs that produced it, or shorten the retention
window.

## What `scripts/onboard` reports

Every line the reconciler prints is `<verb> <subject>`, optionally `: <detail>`.
The verbs:

| Verb | Meaning |
| --- | --- |
| `ok` | already as shipmate needs it; nothing was written. |
| `create` / `update` / `set` / `delete` | the write it just performed. |
| `created` | the workflow file it just wrote to `.github/workflows/`, or the Actions event policy it created and read back. |
| `appended` | the shipmate patterns it just appended to `.gitignore`, creating the file if absent. A file holding any `!` line gets nothing appended (`todo`). |
| `deferred` | the gate ruleset is not created yet, because `.github/workflows/shipmate.yml` is not on the remote default branch, or the token cannot read it (a private repository answers 404 for both), and no pull request could produce `shipmate / gate`. Merge the pull request that adds the file, then run the script again. Not drift; it does not affect the exit code. |
| `unavailable` | GitHub answered the branch rules read or the ruleset create with HTTP 403 `Upgrade to GitHub Pro or make this repository public to enable this feature.`: this plan offers no rulesets, so the gate ruleset cannot exist and no merge is gated ([`hardening.md`](hardening.md) §Plan prerequisites). Not drift; it does not affect the exit code. |
| `pin-only` | the file matches except for the engine pin. Not drift, and it does not affect the exit code — move every engine ref to this engine's release in one commit with `scripts/repin` ([`releasing.md`](releasing.md) § Re-pin a consumer). |
| `would …` | `--dry-run`: the write that a real run would perform. |
| `todo` | a step left to you: `SHIPMATE_ENCRYPTION_KEY` held only on environments, which it will not change but cannot confirm; `.gitignore` holding a `!` line, listing the missing patterns to place where they fit; or the Actions event policy it would create while the default branch's `shipmate.yml` is absent, not the fence, or read but not decodable. A 403 on that read stops the run with exit 1 before any write. Not drift; it does not affect the exit code. |
| `cannot check` | a read it needs failed or was incomplete, or a write could not be confirmed. The detail names the read and the manual step. Not drift; it does not affect the exit code. |
| `differs` | it found something it will not change on your behalf. Every one exits the run 2. |

A `differs` line is not a failure of the run: the reconciler is additive, and
undoing a protection or a value a consumer set deliberately is outside its
mandate. Each one names what to do.

| `differs` line | What it means |
| --- | --- |
| `<name> branch policy` — also permits other branches or tags | the environment — `shipmate-engine`, an `<env>-apply`, or a shared bare `<env>` — has a deployment branch policy naming branches or tags besides the default branch, so a workflow on any of them can still claim what that environment scopes. Delete the extra entries in Settings → Environments if they were not deliberate. |
| `shipmate-engine` — GitHub Environment `shipmate-engine` has protection rules | every job that reads the App private key binds this environment, so required reviewers or a wait timer hold each of them, the jobs that write the gate included. Remove them and put reviewers on the apply environments. |
| `<env>-plan` — GitHub Environment `<env>-plan` is a plan environment but has protection rules | required reviewers or a wait timer on a plan environment stall that environment's plan cells and every drift sweep covering it. Remove them ([`hardening.md`](hardening.md) #6). |
| `<env>` — GitHub Environment `<env>` (shared between plan and apply …) has protection rules | a shared bare `<env>` is bound by the plan cells and every drift sweep covering it as well as the applies, and GitHub offers no per-job filter, so a protection rule there stalls all three. To gate applies alone, split it into `<env>-plan` / `<env>-apply` and drop `split: false` from `environments.<env>`. |
| `<env>` — the naming the engine does not bind is also present | the naming that `environments.<env>`'s `split` value does not select already exists: a bare `<env>` where the engine binds the `<env>-plan` / `<env>-apply` pair, or either half where it binds the bare `<env>`. Nothing binds the unused naming, so the run creates and changes nothing for that environment — including the naming it does bind, which is why it is reported rather than half-written. Delete the unused naming, or move the environment to the other one by setting or dropping `split: false` in its entry of the checkout's `.github/shipmate-config.yml`. |
| `gate ruleset` — the rulesets POST was rejected (HTTP 422) | most likely the name is taken by a ruleset whose enforcement is `evaluate` or `disabled`, which the effective-rules read cannot see; 422 has other causes, so read `gh api repos/OWNER/REPO/rulesets` first. Set it to active, or delete it and run again. |
| `gate ruleset` — rulesets need GitHub Pro, Team, Enterprise, or a public repository | GitHub refused the ruleset create with a 403 or 404 whose body is not the plan answer of the `unavailable` line. The message names one possible cause; another is a token without admin on the repository ([`getting-started.md`](getting-started.md) prerequisites). Read `gh api repos/OWNER/REPO/rulesets` for GitHub's answer, then configure the gate by hand from [`branch-protection.md`](branch-protection.md). |
| `gate ruleset` — `shipmate / gate` is required under another `integration_id` | the gate is required, but not pinned to the shipmate App. Unpinned (`None`), a status of that name from any identity satisfies it; pinned to another App, only that App's does and shipmate's never does. Set `integration_id` to `SHIPMATE_APP_ID`. |
| `gate ruleset` — it does not require branches to be up to date (strict) | plans can go stale against the base before merge. Turn on "Require branches to be up to date before merging". |
| `gate ruleset` — `shipmate / gate` is already required, but `.github/workflows/shipmate.yml` is not on `<branch>` yet | the gate is required while the workflow file is not on the default branch, or this token cannot read it and GitHub answered 404. `pull_request_target` runs the default branch's copy, so the pull request adding the file cannot produce the gate. Disable the gate rule until that pull request merges, or merge it through a bypass actor. |
| `Actions event policy` — a policy named `Allow shipmate events` exists but does not allow … | names are unique per repository, so onboard cannot create its own. Set that policy as [`setup-reference.md`](setup-reference.md#allow-shipmates-events-on-a-public-repository) describes, or delete it, and run again. |
| `.gitignore` — a symlink or not a regular file | git does not read a symlinked `.gitignore`, so nothing is appended. Replace it with a regular file and run again. |
| `SHIPMATE_ENCRYPTION_KEY` — a repository variable | every cell refuses it by name, and its value is readable by anyone who can see the repository. Delete it, and delete any `SHIPMATE_ENCRYPTION_KEY` secret holding the same value; then run onboard again, which sets a new key where none is left. |
| `shipmate.yml` — the published fence, never pinned | the file holds the `@<engine-sha>` placeholder from the docs rather than a pin, which `scripts/repin` ([`releasing.md`](releasing.md) § Re-pin a consumer) cannot move. Delete the file and run the script again. |
| `shipmate.yml` — differs beyond its pin, not overwritten; reconcile it by hand, or take the published fence with scripts/repin --write-fence (docs/troubleshooting.md) | the file differs from what this engine release publishes by more than its pin — a local edit, or a fence this release changed while the file stayed on an older one. The line is followed by the diff from the published fence to the file, pins masked and indented four spaces. Reconcile the file by hand; or run `scripts/repin <consumer> <tag> --write-fence`, which writes the published fence over it but keeps its push branch, so when the only difference is a push branch other than the default branch, edit that line by hand; or delete the file and run `onboard` again. |

The closing checklist marks each item with one of three verdicts. None of them
affects the exit code: every item is yours to do, so a first run exits 0 over
its `todo` items.

| Verdict | Meaning |
| --- | --- |
| `ok` | what the run read already satisfies the item. |
| `todo` | the item is not done; what to do follows. |
| `cannot check` | the run cannot read it: the App installation needs an App JWT, whether `CODEOWNERS` entries cover the IaC, the workflows, `/.github/shipmate-config.yml` and `/.github/CODEOWNERS` is GitHub's matching, `shipmate-engine`'s custom deployment protection rules could not be listed, `drift sweeps` cannot compute coverage (see below), a read of the repository's Actions settings failed, and the event policy item cannot judge the repository's policies (see below). Confirm it by hand. |

`custom deployment protection rules on shipmate-engine` appears only when the
environment exists and has an enabled custom deployment protection rule, or its
rule list cannot be read. The `todo` names each enabled rule's App and the
command that removes it: every engine job fails under one (§Every engine job
fails before its first step).

While a `pull_request` rule on the default branch requires code-owner review,
the `CODEOWNERS` item is `todo` when the checkout has no `CODEOWNERS` file or the
first one GitHub reads holds no line that is not blank or a `#` comment: no path
then has a code owner, so that review holds no pull request.

On a public repository, onboard reads `repos/OWNER/REPO/actions/policies`, then
each policy the list does not show as disabled, and considers the active
policies carrying a `restrict_action_events` rule. A policy matches when its
workflow path `include` names `.github/workflows/shipmate.yml` and its
`exclude` does not. A private or internal repository is read for nothing and
reported `ok Actions event policy`. On a public one:

- `ok Actions event policy` when at least one policy matches and every match
  allows every `on:` event of the `shipmate.yml` fence, whatever the policy is
  named.
- When no policy matches and every read is conclusive: `cannot check` when a
  listed policy has no name; `differs` when a listed policy is named
  `Allow shipmate events` (it is disabled, on another path or restricts no
  event), since names are unique and onboard edits no policy; `todo` with the
  manual step while the default branch's `shipmate.yml` is absent, not the
  fence (pins aside), or read but not decodable, in a dry run too (a 403 on that
  read stops the run with exit 1 before any write; the policy allows the events
  for that path on every branch, and onboard checks only the default branch's
  copy); otherwise it creates
  `Allow shipmate events` with the settings in
  [`setup-reference.md`](setup-reference.md#allow-shipmates-events-on-a-public-repository)
  once and reports `created` after reading it back by its id, or `cannot check`
  with the steps when it cannot confirm the create.

The checklist item `a repository Actions event policy allows shipmate's events
(public repository)` appears only for the rest:

- `todo` when a match lacks an event, naming the policy and the events, with a
  link to
  [`setup-reference.md`](setup-reference.md#allow-shipmates-events-on-a-public-repository);
- `cannot check` when a read fails, when the list or a policy is malformed or
  holds an `enforcement` other than `active` or `disabled` (`evaluate`),
  when the list's `total_count` differs from the number of policies it returned
  (onboard reads one page of 100), or when a considered policy has a pattern in
  `include` or `exclude` (a path that is not a non-empty run of letters,
  digits, `.`, `_`, `/` and `-`) or no `include` entry, because which
  workflows such a policy reaches is unprobed.

`ok` covers the repository's own policies only: onboard does not read an
organization or enterprise policy, and it edits no existing policy.

Three items check the working tree's stacks and drift files the way a run
would, so a run that would refuse or skip shows up before the pull request
that causes it merges:

| Item | `todo` when |
| --- | --- |
| `unmanaged stacks` | a stack carries no `env/*` tag and no `shipmate/local` tag. It names them; shipmate runs none of them. Tag a stack kept out on purpose `shipmate/local`. |
| `stack tags` | a stack carries two `workload/*` tags, two stack paths in one environment slug alike, a stack's `workload/*` tag is outside its environment's `workloads` list (checked only when that entry names an `identity`), or that list names a workload no stack in the environment tags. A stack carrying both `shipmate/local` and an `env/*` tag, or an `env/<name>` tag no environment can take, is never a `todo` here: `scripts/onboard` stops with the plan's refusal before printing the checklist. |
| `drift sweeps` | no workflow file calls the engine's `drift.yml`; a stack × environment cell is in no drift file's `tags` query; a query, or one clause of it, matches no cell; or a sweep refuses: its query has an empty term, selects more than 256 cells, or keeps a cell whose `workload/*` tag its environment's `workloads` list does not name (checked only when that entry names an `identity`). A refused sweep runs no cell, so that file's cells count as unswept. |

`drift sweeps` reads every `.yml` and `.yaml` file in `.github/workflows/` and
treats one as a drift file when a job's `uses:` calls the engine's `drift.yml`,
as `shipmate doctor` does; the query is that job's `with.tags`. It reads this
checkout's copies; a drift run reads the default branch's. It reports `cannot
check` and computes no coverage when a drift file's `tags` is a `${{ }}`
expression; when a file calls `drift.yml` more than once; when a file or the
directory cannot be read, a file is not UTF-8, or a file does not parse as YAML,
since it may be a drift file; when `.github/shipmate-config.yml` is absent
or fails validation, since a drift run refuses before any cell then; or when `stack tags` reports a two-tag stack or a slug collision,
which leaves the tree incomplete.

The `.github/shipmate-config.yml` item is `todo` when the table is absent or fails
validation, or when a `needs` entry names an environment that is neither an
entry nor tagged on any stack, which orders nothing. A `needs` naming a declared
entry no stack tags yet is the provisioned-ahead order and stays `ok`.

Some disagreements are refused rather than reported: the run stops before its
first write and exits 1 — no `differs` line, and nothing else runs.

There are two. The first is the `SHIPMATE_APP_ID` repository variable
differing from `--app-id`. `--app-id` does not only set that variable: it pins
the gate ruleset's `integration_id` and selects whose private key is stored on
`shipmate-engine`. Reconciling the two separately would require a
`shipmate / gate` status the workflows — which mint their token from the
variable — can never post, and the default branch would stay blocked until an
admin deleted the ruleset. Re-run with the variable's value, or change the
variable first. The second is a run without `--key` while `shipmate-engine`
holds no `SHIPMATE_APP_PRIVATE_KEY`, or does not exist yet: there is no key to
place. Re-run with `--key <path to the App's PEM private key>`.

## Common failures

When a `shipmate apply` fails at `detect` or at its lock step with an `::error::`
(whatever its cause, a failed tool or API call included), its comment shows the message's
first error on one line, in a fence under the `🔴 refused` or `🔴 failed` verdict: search
this page for its text. The lock step is the `lock` job, or on a run of one lane, which has
no `lock` job, the `entry` of its first stage (`.../waves / lane 0 of 1 / L<i>-W<w> / entry`, or `entry-beside`,
step `Acquire the cell locks`); the texts are the same from either. A lock step failure that
left a cell lock adds each lock left and the remedy after it.
A post-merge run's `detect` refusal is also replied on the merged pull request,
in a fence under `🔴 failed` (cut at 4,000 characters with a line saying so). The
reply points at the run's log: whenever the reply or any annotation is cut, the
`detect` step's log holds the whole text on its `whole refusal:` lines, best effort, untruncated and subject to the runner's masking of secrets. A direct push or an unmapped merge replies nowhere.

### `the stage was not released within 600 s`, or another failed wait for the stage's release

A cell's `apply` job is red at its step `Wait for the stage's release`, and the cell did
not apply. Only a cell that starts early has this step
([`../CONTRACT.md`](../CONTRACT.md) §Fan-out, Early cells). Every error ends
``, so <env> / <stack> did not apply. Other cells may have applied. Comment the same command again; after an automatic apply, comment `shipmate apply`, which can also apply other environments' pending cells.``
"Repeat the command" below means that: the same command, its environment included, or
`shipmate apply` after an automatic apply.

| The error starts | Cause | Do |
| --- | --- | --- |
| `the job <stage> / entry-beside ended without releasing the stage` | The stage's `entry-beside` job refused, failed or was cancelled before its release, so each cell of the stage is red. | Fix what that job's log names, not the cells. The result comment's fence can hold the same text. Then repeat the command. |
| `the step 'Release the stage' of <stage> / entry-beside ended with '<conclusion>'` | The release failed or was cancelled part way. | As above. |
| `the stage was not released within 600 s` | `entry-beside` waited for a runner, was still working, or lost its runner. GitHub takes about 35 minutes to end a job that lost its runner. | Wait until the run ends, then repeat the command. |
| `the run's jobs could not be read 5 times in a row` | GitHub did not answer. | Repeat the command once the run ended. |
| `the job <stage> / entry-beside is listed twice`, `the job <stage> / entry-beside lists the step 'Release the stage' twice`, `this job is listed as '<name>', which is no cell of a stage`, or `wait-release needs <what>` | The cell could not find the job that releases it. | Repeat the command once the run ended. When it fails the same way, report it with the log of the cell's `apply` job. |

The red cells' apply checks return to `queued`, titled `Failed: ...`, when the release
began or when `entry-beside` failed before its first step ended. Otherwise the run leaves
them as they were. "Re-run failed jobs" applies nothing.

### `Saved plan is stale`, or `does not match the reviewed plan's fingerprint`

An apply cell fails at or before `tofu apply` and its
`shipmate / apply / <env> / <stack>` check stays pending.

Two fail-safes of the exact-plan model produce this, and both mean the reviewed
`.otplan` can no longer be trusted. Either the state moved after the plan was
generated, and OpenTofu itself rejects the stored plan; or `apply-cell`'s
pre-apply check found that the current environment's `TF_VAR_*` set no longer
hashes to the fingerprint recorded with the plan — a variable was added,
removed or changed, a GitHub variable that an `environments.<env>.vars`
reference names included ([`../CONTRACT.md`](../CONTRACT.md) §Apply-match
fingerprint). That error names the current variable names only; it never
prints a value.

The apply result comment names each cell OpenTofu refused this way in a note:
``stale plan: <cells>. The cell's state changed after this plan; comment `shipmate
plan`, review the new plan, then apply.``

The fix is a re-plan and an apply of the fresh plan. Re-plan (comment
`shipmate plan` or push on an open pull request), or after the merge open a new
pull request touching the stack. Re-running the old run's plan jobs does not
re-plan, because their artifact uploads 409. There is no force: an apply that
silently re-planned would apply
something nobody reviewed, and the check left pending is exactly what stops the
gate greening over an unapplied stack.

**A retry is not a re-plan, and the pending check makes the retry look
available.** A failed apply leaves its `shipmate / apply / <env> / <stack>` check *pending*
rather than failed, so the next apply's check snapshot accepts a fresh `shipmate apply <env>` for that
cell — the right recovery when nothing moved (a credentials failure, a rate limit,
a run cancelled before its apply step). If the apply partially succeeded, the state serial advanced
and the stored plan no longer matches it, so that retry is refused here instead.
Re-plan first; the two recoveries are not interchangeable. A cell whose apply
check is titled `State not confirmed` is the exception: every apply of that head
refuses it until the check is returned or completed. Follow
§`The apply step ran and its state is not confirmed`.

A cancelled run has one further failure mode a bare retry cannot clear: it can
die holding the state lock, and every later apply of that cell then fails
acquiring it. See §A state lock is held.

**No supported route aims an apply at a superseded plan.** That is why this
error normally means the state moved rather than that the wrong plan was chosen.
The dispatched apply workflow refuses in its `guard` job any dispatch whose
actor is not a `[bot]` — a hand-run one fails with `apply refused: the
dispatching actor is not a [bot]; comment 'shipmate apply' on the pull request
instead of running a direct workflow_dispatch` — its `review` and `detect` jobs each refuse a
`ref` that is not the open pull request's current head, and
comment-ops reads the plan run each `shipmate / apply / <env> / <stack>` check on the pull
request's current head records, refusing the command when that head names none.
These fail-safes are defence in depth behind that control, not the only thing
behind it.

**If the mismatch names only variables the table holds — names in the environment's
`vars`, and `TF_WORKSPACE` under `workspace` — look at the
environment table rather than the plan.** These come from `matrix.environment`
and the table on the default branch, and both sides resolve them from that one
table, so they hash identically whatever environment the job bound. What moves
the whole set is the table changing between the plan and the apply — an
environment's `vars`, a variable a `vars` value references, or the `layout` itself, edited on the
default branch in between. A re-plan is the fix, as above.

**If it names a variable you set yourself, look at the consumer channels.** What
a cell receives through a GitHub variable or the `SHIPMATE_SECRETS` envelope
resolves against the environment the job bound — `<env>-plan` for a plan cell,
`<env>-apply` for an apply cell — so those `TF_VAR_*` values are part of the
fingerprint and the binding does reach it. Two causes, both on your side:

- a `TF_VAR_*` whose value differs between `<env>-plan` and `<env>-apply`, which
  fails every apply of that cell until the two are made identical or the value is
  renamed to a non-`TF_VAR_` name ([`../CONTRACT.md`](../CONTRACT.md) §"Values
  that differ between the two tiers" is the rule and states its cost);
- a `TF_VAR_*` secret **rotated** between the plan and the apply, which needs no
  configuration change at all — every plan reviewed before the rotation is
  invalidated by it. A re-plan clears this one.

An environment-naming or `split` change does reach this error for the
same reason. Setting `split: false` on an env swaps its two split environments
for the bare one, so a cell planned before the change and applied
after it reads its variables and its envelope from a different environment.
Re-plan after such a change. A mis-binding is a separate failure, refused by the
pre-flight of §`this run would bind GitHub Environment(s) that do not exist`
before the stage that binds it applies.

### `plan-cell needs the expected-head input`, or `The plan would describe a tree nobody reviewed`

A plan cell fails before `terramate` runs, so the cell
produces no plan and its `shipmate / plan / <env> / <stack>` check does not go green.
The failing plan job leaves `shipmate / gate` held red with
`shipmate / plan / <env> / <stack> has no plan summary; fix its plan or re-plan`, or
`plan incomplete (plan job: failure); fix the failing plan checks before merging`
when no cell without a summary is known or its name does not fit — a hold, not an absence (§`shipmate / gate` never goes green, "The
gate is deliberately held") — so nothing merges until the plan cells pass.
That run publishes no apply check. Checks an earlier plan run of the same head
published stay; on a head with none, a `shipmate apply` replies "no reviewed plan
for the current PR head".

Engine `plan.yml` supplies both values the checks compare, so no consumer setting
produces either error; report it, with the run link, through the bug report
template ([`.github/ISSUE_TEMPLATE/bug.yml`](https://github.com/ship-iac/shipmate/issues/new?template=bug.yml)).
Each check refuses:

- **`expected-head` is missing or empty.** `plan-cell` requires it — the commit
  the run is planning — and refuses rather than publishing a plan whose
  provenance nobody can verify. Engine `plan.yml` passes
  `expected-head: ${{ needs.facts.outputs.head-sha }}` to the `plan-cell` step.
- **The commit checked out is not the commit the run says it is planning.**
  Neither plan trigger checks out the pull request's head — `pull_request_target`
  takes the default branch, `workflow_dispatch` the dispatch ref — so engine
  `plan.yml`'s `detect` job names `ref: ${{ steps.facts.outputs.head-sha }}`
  and its `plan` job `ref: ${{ needs.facts.outputs.head-sha }}` on their
  checkout. Without it the cell would plan another tree and report a clean plan
  for a pull request it never read, so the mismatch is refused. `build-matrix`
  holds the same line one job earlier, in `detect`, where the wrong tree would
  also pick the wrong cells, and states its half of it two ways:
  `this run checked out <sha>, which is not the commit it is planning` when the
  `ref:` is missing, and `this run did not state the commit it is planning` when
  the step's own `head-sha` input is absent.
  Neither is optional and neither has a quiet mode — a run that cannot name its
  head is refused, not planned.

### `this reviewed plan records no planned commit`, or `the reviewed plan was produced from`

An apply cell fails before the decrypt and the apply, and its
`shipmate / apply / <env> / <stack>` check stays pending. The cell summary names the
blocked reason.

The reviewed `.otplan` carries the commit it was produced from
([`../CONTRACT.md`](../CONTRACT.md) §Apply-match fingerprint), and the applying
cell compares it against its own checkout. Two ways that ends here:

- **The record disagrees with the checkout.** The error names both commits. The
  plan describes a tree this job does not have, so it is refused rather than
  applied or silently re-planned — as with a stale plan, there is no force.
- **There is no record at all.** There is nothing to compare against the
  checkout, so the apply is refused.

Either way, re-plan (comment `shipmate plan` or push), or after the merge open a
new pull request touching the stack.

This check is per cell and additive: the apply path's plan-run binding — each
cell's plan run read from an App-authored apply check on that same head — still
holds, and a repository sees this error only for a plan run that binding
accepted.

### `apply aborted: plan run`

The apply stopped at `detect` before any cell job
started. The apply checks the plan run it names published do not match the cells
it planned. Three causes produce this:

- Its summary job failed partway through publishing them.
- A "Re-run all jobs" attempt of that run planned a different cell set and
  published checks beside the first attempt's.
- One of its apply checks records no planned cell count.

The message says what it found: `published <n> apply checks for <m> planned
cells` (fewer or more checks than cells), `records no planned cell count`, or
`records disagreeing planned cell counts`. A run with a record that has no count
names the other cause beside it, joined by `and`. `holding back` names the cells
this apply would have run.

Applying the published checks could lose an `after` ordering to a cell the apply
cannot see, so the apply is refused ([`../CONTRACT.md`](../CONTRACT.md)
§Apply-match fingerprint). When the summary job failed partway, its gate hold
stays too, so the pull request cannot merge over the missing checks.

On an open pull request, when every run the message names published fewer apply
checks than its one planned cell count, its summary job stopped partway, and the
message says to re-run that run's failed jobs, then apply again: the re-run keeps the run id,
and its summary job publishes only the apply checks the run has not yet
published. Do not use "Re-run all jobs", which can plan a different cell set and
over-count.

Otherwise, or if the refusal remains, push a commit to the pull request: the new
head's plan run plans and publishes every cell afresh, and the apply proceeds
once it completes.

A `shipmate plan` comment re-plans the same head and may not clear this. If the
re-plan no longer plans a cell of the partial run, that cell's newest apply check
still names the partial run, and an apply that includes that cell refuses again.

Nothing has been applied: the refusal runs before any wave.

### `no plan-text digest recorded for`, or `the stored plan does not render to the plan text that was reviewed`

An apply is refused over the plan text a reviewer read, at one of three points.
The first is `detect`, before any cell job starts. The other two are inside an
apply cell and leave its `shipmate / apply / <env> / <stack>` check pending: the
`digest-input` step refuses a digest that never reached the action, before
`tofu init`; the `plan-digest` step refuses a render that disagrees with it,
after `init` and before `tofu apply`. Each names its own blocked reason in the
cell summary.

The plan text and the stored plan are produced by the same job, which runs the
pull request's own code, so the two can be made to disagree. The trusted job
that publishes the plan records the digest of the whole `plan.txt`, of which the comment and the apply check
publish capped excerpts, the comment's with OpenTofu's outside-changes note folded into one
line ([`../CONTRACT.md`](../CONTRACT.md) §Apply-match fingerprint), and the applying
cell re-renders the stored plan with the command that wrote it and compares.

- **No digest is recorded.** Nothing is compared, so the apply is refused
  rather than run unverified. Re-plan (comment `shipmate plan` or push), or after
  the merge open a new pull request touching the stack.
  This is the same shape as the absent planned-commit record above, and the
  same remedy. When the cell's `digest-input` step refuses with `no usable
  plan-text digest reached this action`, the matrix wiring dropped the digest.
  Re-pin every engine reference to one commit. Then re-plan (comment `shipmate
  plan` or push), or after the merge open a new pull request touching the stack.
- **The render disagrees with the digest.** The error names both digests. Either
  the plan text published for review does not describe the plan that would run,
  or the tooling moved underneath the artifact. An OpenTofu version that moved
  between plan and apply fails the render itself (§`plan files cannot be
  transferred between different versions`); a provider that moved fails at the
  apply with `Inconsistent dependency lock file`. Neither produces this message.
  There is no force. Re-plan (comment `shipmate plan` or push), or after the
  merge open a new pull request touching the stack.

Nothing has been applied in either case: the comparison runs before
`tofu apply`, and the pending check is what keeps the gate from greening over
an unapplied stack.

### `plan files cannot be transferred between different versions`

An apply cell's `plan-digest` step fails rendering the stored plan, nothing
applied, and its `shipmate / apply / <env> / <stack>` check stays pending. OpenTofu's
`plan files cannot be transferred between different versions` text is in the
step log, and the one error annotation is:

> The stored plan was made by another OpenTofu version: `tools.tofu` in .github/shipmate-config.yml or the engine's VERSIONS changed since the plan. Nothing was applied. Re-plan (comment shipmate plan or push), or after the merge open a new pull request touching the stack.

Every job installs the OpenTofu version the default branch decides
([`../CONTRACT.md`](../CONTRACT.md) §Apply-match fingerprint), so a merged
`tools.tofu` change, or an engine re-pin that moves the `VERSIONS` default,
invalidates every plan awaiting apply. Re-plan (comment `shipmate plan` or push on
an open pull request), or after the merge open a new pull request touching the
stack.

### `this run would bind GitHub Environment(s) that do not exist`

An apply run or unlock run stopped in an environment pre-flight:

- In an apply run of more than one lane, `lock` verifies the environments of the
  first populated env-level, across every lane.
- In an apply run, the `entry` of each lane's first stage of
  an env-level, lane 0's first level included, verifies that whole lane-level.
- The `entry` of each later stage of the same env-level verifies its own stage
  key.
- A `shipmate unlock` run's `detect` runs the same pre-flight over the cells it
  unlocks and refuses with the same text.

The refusal comes before any cell that binds the environment applies or unlocks. On an
apply run whose cells start early, `detect` makes the same check for every level before any
cell binds an environment, and each stage's `entry` repeats it before the release. When the
check in `detect` fails, no cell starts early.

The error names
every environment that pre-flight checked and the repository does not have; a
later stage's pre-flight can name more.
It is the annotation of the run's failed step. An apply's result comment can
carry it too; an unlock's reply never does and says `see the run`.

Why the pre-flight refuses instead of warning: GitHub creates a missing environment
on demand, with no reviewers, no wait timer and no deployment branch policy, and
the run then proceeds inside it. An existing environment with no branch policy is
open the same way: a workflow on any branch can bind it. One with a
protected-branches policy can be: on a repository that protects its default
branch with a ruleset only, such a policy admitted a branch no rule covers. Nothing else catches
either: a cell's variables come from the environment table and
`matrix.environment`, so plan and apply hash identically whatever environment the
job actually bound, and the apply-match fingerprint pins nothing about the
binding. Existence and a custom branch policy, both checked before a cell
binds the environment, are the only controls.

Two fixes, and the error names both because either can be the right one:

- **Create each environment named.** Apply and unlock cells bind `<env>-apply` for a
  split env and the bare `<env>` for one whose `environments.<env>` entry holds
  `split: false`. Existence is matched case-exactly against the stack's env
  tag, so an environment differing from the named binding only in case does not
  satisfy the pre-flight, and GitHub may reject a second one as a duplicate.
  Rename the existing environment (or the tag) to match rather than creating
  another.
- **Correct the environment's entry in `.github/shipmate-config.yml`.** If the
  environments you created are the ones you meant, the table is what disagrees
  with them: `split: false` on an env that is really split, or missing on one
  that is really shared. The engine reads the default branch's copy, so the fix
  takes a merged pull request. `shipmate doctor` on a pull request reports, per
  env, which naming the default branch's table selects and which environments of
  it are missing, which is the fastest way to see which side is wrong.

Either way, the bound environment needs a custom deployment branch policy, or
the next pre-flight refuses it; `scripts/onboard` creates each environment
these cells bind with one.

Four neighbouring failures from the same step, all also fail-closed:

- **`could not list this repository's GitHub Environments`.** The check did not
  happen, so the run is refused rather than permitted, and the message names
  the cause. A 5xx, a timeout and most connection errors are retried twice;
  any other error, a rate limit included, refuses at once. Every engine job
  that lists them grants `checks: read` and `actions: read`, which a private
  repository needs; a `shipmate` job granting less fails to load and never
  reaches this step, so a persistent 403 that is no rate limit means the
  token cannot read environments. When a transient failure has passed, comment
  the same command again, its environment included (`shipmate unlock` takes
  one). After an automatic apply, comment a bare `shipmate apply`: it keeps the
  `needs` order and can also apply other environments' pending cells. A
  rate limit needs a wait before the next command. A re-run of an apply applies
  nothing.
- **`the environments listing is truncated`.** One page did not cover the
  repository's environments, so a missing environment cannot be told from an
  unread one. Reduce the environments to 100 or fewer, then start a new run
  the same way: the same command again, or a bare `shipmate apply` after an
  automatic apply.
- **`GitHub Environment(s) ... have no deployment branch policy`.** Each named
  environment exists, but a workflow on any branch can bind it and reach its
  secrets and its cloud role, service account or Azure client; `shipmate doctor` warns on each one before a run
  reaches it. Run `scripts/onboard`, which scopes each apply environment to the
  default branch, or set a policy in the environment's settings. Only a custom
  (selected branches) policy passes: the next refusal follows on a run that
  fixes this one with a protected-branches policy.
- **`GitHub Environment(s) ... have a deployment branch policy that is not a custom policy`.**
  The full text:
  ``GitHub Environment(s) `<name>`, … have a deployment branch policy that is not a custom policy. On a repository that protects its default branch with a ruleset only, a protected-branches policy admits a branch no rule covers, so a workflow on any branch could bind them and reach their secrets and OIDC role. Run `scripts/onboard` (docs/getting-started.md), which replaces the policy with a custom one naming the default branch, or switch the environment to selected branches naming the default branch in its settings.``
  Each named environment has a protected-branches policy, or one GitHub
  returned without `custom_branch_policies: true`. `shipmate doctor` warns on
  each one before a run reaches it. Run `scripts/onboard`, which reports
  `update <name>` and writes a custom policy naming the default branch, or
  switch the environment to selected branches naming the default branch. The
  pre-flight does not read which branches a custom policy names: one that also
  names other branches passes, and onboard keeps the entries it did not write
  and reports them `differs`.

What this does not cover, deliberately: the plan and drift bindings (those jobs
bind the row's `env_binding`; detect refuses an unusable one, but nothing on those
paths checks that the environment exists), an environment whose custom branch
policy names the wrong branches (nothing checks it; `shipmate doctor` warns on a
missing or non-custom policy only), an environment with no approval rules (`shipmate doctor` notes
it), and an environment deleted between the pre-flight and the cell that binds
it.

On an apply run whose cells start early, the last case can leave an empty environment.
Someone deleted the environment after `detect` read it, and GitHub created it again when an
early cell bound it. The stage's `entry` refuses, so nothing of that stage applies. The new
environment holds no secrets, no reviewers and no branch policy: any branch can bind it, and
later applies that bind it refuse with `have no deployment branch policy`.

1. Run `scripts/onboard`, which gives it a custom branch policy, and put back its
   secrets, variables and protection rules.
2. Comment the same apply command again; after an automatic apply, comment
   `shipmate apply`, which can also apply other environments' pending cells.

An environment that lost its branch policy after `detect` read it keeps its secrets, and any
branch can bind it. The stage's `entry` and later applies refuse with the same text. Run
`scripts/onboard`, then comment as in step 2.

An environment that gained reviewers, a wait timer or a custom rule after `detect` read it
holds the early cell until the rule lets it go, also when the stage's `entry` refused.
Other runs of that cell wait behind it. Reject the deployment, or cancel the run, from its
run page.

### A plan or drift cell is refused before its first step

The cell's job fails before any step runs, with GitHub's refusal:

```text
Branch "<branch>" is not allowed to deploy to <environment> due to environment protection rules.
The deployment was rejected or didn't satisfy other protection rules.
```

shipmate runs autoplan, shipmate-dispatched plan and drift cells at the
default branch: a `pull_request_target` run executes the default branch's
workflow at the default-branch ref, whatever the pull request's base. A plan
environment or a shared bare `<env>` whose deployment branch policy does not
admit the default branch refuses every such cell binding it. Two causes:

- A custom policy none of whose names or patterns matches the default branch.
  Remedy: add the default branch to the policy (Settings → Environments).
  Adding the branches pull requests target admits nothing these cells run at.
- A protected-branches policy while the default branch has no branch
  protection rules and another branch has. GitHub's "Deployment branches and
  tags" documentation: "Only branches with branch protection rules enabled can
  deploy to the environment. If no branch protection rules are defined for any
  branch in the repository, then all branches can deploy." On a repository
  that protects its default branch with a ruleset only, a protected-branches
  policy admitted a branch no rule covers. Remedy:
  switch to a custom policy naming the default branch.

For a plan environment, `scripts/onboard` reports `ok` and `shipmate doctor`
reports nothing: doctor does not read a plan or shared environment's policy
entries. On a shared bare `<env>`, `scripts/onboard` replaces a
protected-branches policy with a custom one and adds the default branch to it;
until then `shipmate doctor` warns and every apply and unlock binding it is
refused ([`have a deployment branch policy that is not a custom policy`](#this-run-would-bind-github-environments-that-do-not-exist)).

### `.github/shipmate-config.yml` is rejected, or its settings do not take effect

Every row below but the `workloads lists` warning refuses at `detect`, before
any cell starts, and every one of them is reported against the **default
branch's** copy of the file — that is the only copy execution reads. Plan `detect`
also checks the pull request head's `tools` before merge, under its own prefix
(§`the pull request head's .github/shipmate-config.yml:` refusals). `setup`'s
`Resolve versions` step reads the same file in every detect job before it installs
anything, so the read and parse refusals also fail it there with the same text:
among them an unreadable file, invalid YAML, a missing Python 3.12 or PyYAML, a
variable reference in a key that accepts none, and every `tools` row. A merged
`tools` refusal fails the plan of the pull request that fixes it too, so that pull
request cannot pass the gate either: disable the gate rule until it merges, or
merge it through a bypass actor.

| What `detect` says | What it means |
| --- | --- |
| `could not be read from the default branch` | the file is not on the default branch yet, or the workflow token cannot read repository contents. A pull request that only *adds* the file is refused: merge it first ([`../CONTRACT.md`](../CONTRACT.md) §Environment table, "The file must reach the default branch before the first plan run") |
| `is not valid YAML: <problem> (line <L>, column <C>)` | the parser's own message. Besides a syntax error, the file refuses a duplicate key, an anchor, an alias, a tag (`!!str`) and tab indentation. A string value starting with `{`, `[`, `*`, `&`, `!` or `#` must be quoted; a `{vars: NAME}` reference and the `workloads` and `needs` lists are the unquoted exceptions |
| `the engine needs Python 3.12 or later; this runner has …` | the `runs_on:` image is older than the floor `../CONTRACT.md` §Runner prerequisites states — `ubuntu-22.04` ships 3.10. Name a newer image |
| `the engine needs PyYAML for python3 and this runner has none` | the runner's `python3` cannot import PyYAML; see §`could not install python3-yaml`, or `the engine needs PyYAML` below |
| `declares no layout` | either the key is genuinely absent, or it is indented under another key — see the indentation trap below |
| `<key> is not a setting this engine implements` | a top-level key this engine does not have, most often a misspelled `environments`. Only `layout`, `identities`, `environments`, `max_parallel`, `command_hints` and `tools` are accepted — the message lists them. A key a newer release introduces refuses here until the repository's pin moves to that release |
| `max_parallel is …; it must be a whole number from 1 to 256` | `max_parallel` takes a bare whole number, quoted or not: no sign, space, decimal point or leading zero. GitHub runs a matrix with `max-parallel: 0` unbounded, so 0 is refused; remove the key for the default of 10 |
| `max_parallel holds a variable reference, and it accepts none` | the cap is written into the file, so what bounds the plan, drift and `warm` matrices stays a merged commit. Write the number |
| `command_hints must be true or false, got …` | `command_hints` holds `true` or `false`, bare or quoted. `yes`, `True` or a number would otherwise read as set and resolve as unset |
| `command_hints holds a variable reference, and it accepts none` | `command_hints` is written into the file, like the flags. Write `true` or `false` |
| `tools is …; it must be a mapping of terramate and tofu to versions, got …` | `tools` holds `tofu:` and `terramate:` lines indented under it. An empty `tools:` reads as a string, a list as a list |
| `tools.<key> is …; <key> is not a tool this engine installs. tools holds terramate, tofu.` | a misspelled tool name. Only `terramate` and `tofu` are accepted |
| `tools.<tool> is …; a version is written X.Y.Z in ASCII digits, such as 1.13.2, with no v, pre-release or range.` | write the release's whole version: `1.13` and `v1.13.2` both refuse |
| `tools.<tool> is …, below <floor>, the oldest <tool> this engine supports.` | the version is older than the floor in the pinned engine's `VERSIONS`. Name the floor or a newer release, or remove the key for the engine's default |
| `tools holds a variable reference, and it accepts none` | the versions are written into the file, like the flags. Write the version |
| `environments.<env>.<key> must be true or false, got …` | `split` and `review` hold `true` or `false`, bare or quoted. `no`, `False` or a number would otherwise resolve to the default |
| `environments.<env>.<key> holds a variable reference; a flag accepts no variable reference` | `split` and `review` are written into the file, so which environments are shared and which are review-exempt stays a merged commit. Write `true` or `false` |
| `environments.<env>.apply_mode must be targeted, bare or auto, got …` | `apply_mode` holds `targeted`, `bare` or `auto`. Any other value, `true` and `Targeted` included, would otherwise resolve as `bare` and put the environment on a bare `shipmate apply` |
| `environments.<env>.apply_mode holds a variable reference, and it accepts none` | `apply_mode` is written into the file, so which environments a bare `shipmate apply` skips stays a merged commit. Write `targeted`, `bare` or `auto` |
| `environments.<env>.apply_mode is auto, which requires review: false on the same entry` | an `auto` apply starts after an autoplan, so it has no approving review to wait for. Add `review: false` to the entry, or choose `targeted` or `bare` |
| `identities.<name> sets no aws.region, and the credentials step requires one` | every `aws` identity names the region its roles authenticate in. Add `region:` under the identity's `aws` |
| `identities.<name>.aws.region is empty` | `region:` with nothing after it, or `region: #eu-west-1`, which YAML reads as a comment. Write the region |
| `identities.<name>.aws.region must be a string, got …` | the region is one value for the whole identity, never a map keyed by workload. Write one region, or a `{vars: NAME}` reference |
| `identities.<name>.aws.region holds a brace; a region takes no placeholder.` | `{workload}` fills roles and service accounts only. Write the region as it is |
| `identities.<name> sets no gcp.provider, and the credentials step requires one` | a `gcp` identity names the workload identity pool provider its login goes through. Add `provider:` under the identity's `gcp` |
| `identities.<name>.gcp.provider is not the full name of a workload identity pool provider` | write `projects/<project number>/locations/global/workloadIdentityPools/<pool>/providers/<provider>`: the project number, not the project id, and no `https://` or `//iam.googleapis.com/` before it |
| `environment <env>: identities.<name>.gcp.<path> gives <cell> no valid service account address` | the value, with `{workload}` filled in, is not `<id>@<project>.iam.gserviceaccount.com`. A bare account id lands here, and so does a workload name that is too long or holds a `_`. Write the full address, or a map keyed by workload |
| `identities.<name> sets no azure.<field>, and the credentials step requires one` | an `azure` identity names the `tenant` its login goes to and the `subscription` its cells use. Add the missing one under the identity's `azure` |
| `identities.<name>.azure.<field> is not a UUID, the form of every Azure id` | the value is not 8-4-4-4-12 hexadecimal digits. In a map keyed by workload the message names `azure.<field>.<workload>`. An empty value lands here, and so does a name, a value in braces or a `{workload}` placeholder. Write the id |
| `identities.<name> holds <blocks>, and an identity holds exactly one` or `identities.<name> holds no aws, gcp or azure block` | an identity holds exactly one block. Write an identity for each cloud; an environment names one of them |
| `layout: tf_vars derives no variable, so the entry of each environment the run checks must set the variables that tell it apart in vars, and <env> has …` | a stack is tagged into `<env>` and its entry is missing or holds no non-empty `vars`. Merge an entry with `vars` naming what the backend key reads, such as `vars: {TF_VAR_env: <env>}`, on its own pull request first; the plan reads the default branch's table |
| `layout: tf_vars runs one stack directory once per environment, and environments <a> and <b> set the same vars` | a copied entry: a stack tagged with both would run twice on identical variables and share one state key. Make each environment's `vars` tell it apart. The check compares the table only: two entries differing in a variable the backend key ignores pass, and still share a state key |
| `layout: workspace keeps one state per workspace, and environments <a> and <b> select the same TF_WORKSPACE` | one entry's `vars` sets the workspace name another environment uses or derives from its own name. A stack tagged with both would share one state. Give each environment its own workspace |
| `layout: workspace, and environment <env> sets an empty TF_WORKSPACE` | an empty name selects the `default` workspace. Write `default` to keep the state there, or name another workspace. Removing the line selects the workspace of the environment's own name, where the state in `default` is not visible |
| `layout references GitHub variable <NAME>, whose value is not one of …` | the variable holds something other than `tf_vars`, `workspace` or `folder`. Fix the variable; the refusal names it rather than quoting its value |
| `environment <env>: identity names no entry under identities` | the entry names an identity the file does not declare; the message lists the ones it does. A misspelled name lands here |
| `environment <env> names identity <name>, whose roles vary by workload, and lists no workloads` (`service accounts` for a `gcp` identity, `ids` for an `azure` one) | the identity's roles, service accounts or Azure ids depend on the workload tag, so the entry must list the workloads it admits: `workloads: […]` |
| `environment <env> lists workload <w>, and identities.<name>.<field> has no <w> entry` | a listed workload has no role, service account, Azure client or Azure subscription (or, for a role name, no AWS account) in that map; `<field>` is `aws.plan`, `azure.subscription` and so on. Add the entry, or remove the workload from the list |
| `<n> cell(s) carry a workload tag their environment's workloads list does not name` | each named stack's `workload/<name>` tag is outside its environment's `workloads`. Retag the stack, or add the workload to the list on the default branch in a pull request of its own first; the plan reads the default branch's table, so the same pull request cannot fix it |
| `environments.<env>.workloads lists <w>, which no stack in <env> tags` | a warning, on drift, `unlock` and a bare `shipmate apply` only. The workload was listed ahead of the branch that tags it, or its last tag was dropped: tag a stack with it, or remove it from the list once the branch dropping its last tag has merged. An environment no stack tags at all gets the unused-entry warning instead |
| `environments.<name> is not an environment name` or `environments.<name> carries the environment suffix` | an `environments.<name>` entry whose name no stack tag can carry: Terramate refuses an uppercase letter in a tag, and the name is the bare logical env name, never `<env>-plan` or `<env>-apply`. Rename the entry to the name in the stacks' `env/<name>` tags |
| `... names 'shipmate-engine', the engine's own environment` | an entry, a `needs` item, a stack's `env/*` tag or a dispatched environment names `shipmate-engine`, with or without a `-plan`/`-apply` suffix. A `split: false` entry of that name would bind the engine's own environment, which holds the App private key, so the name is refused as a table entry, a `needs` item, a stack tag and a dispatched environment. Rename the entry, retag the stack, or comment another environment |
| `<key> references GitHub variable <NAME>, which is not set` | no repository or organization variable of that name reaches the repository. Set it with `gh variable set <NAME>`; the next run reads it, no pull request needed. A variable on a cell's `<env>-plan`, `<env>-apply` or shared `<env>` Environment is never read, and on GitHub Free an organization variable does not reach a private repository ([`../CONTRACT.md`](../CONTRACT.md) §Variable references) |
| `<key> references GitHub variable <NAME>, which is set to an empty value` | a reference never means an empty string; give the variable a value or write the value into the file |
| `<key> references GitHub variable "<name>"; GitHub variable names are uppercase` | GitHub stores every variable name uppercase. Write the reference with the spelling the message gives |
| `<key> references GitHub variable '<name>', which is not a GitHub variable name` | the name is empty or holds a character GitHub refuses in a variable name. Names are `[A-Z_][A-Z0-9_]*` |
| `<key> references GitHub variable <NAME>, but this step received no GitHub variables` | either the engine did not pass `github-vars` to the step reading the file, or no repository or organization variable reaches the repository at all. With variables set, report it as an engine defect |
| `needs is cyclic: <a> -> <b> -> <a>` | the environments' `needs` order them in a loop, so none of them can go first. The path names the loop in apply order; an env listing itself is the one-node case. Drop one of the `needs` items |
| `the apply spans <n> stages (> 256), one per populated env-level and stack-wave pair; split the change.` | detect refused before any cell ran. Each populated pair of env-level and stack wave is one stage, and one run holds at most 256. Split the change across pull requests |
| `stage <key> holds <n> cells (> 256); split the change.` | one stage, the cells of one stack wave across the environments of one env-level, holds more cells than one matrix runs. Split the change so fewer of those cells change in one pull request |
| `lane <k> env-level L<i> holds <n> cells whose env projection is <m> bytes (> 128000), past what one environment variable carries; split the change across pull requests so each env-level holds fewer cells.` | the lane's env projection for that env-level, its stage map cut to the fields the steps read, reaches its steps in one environment variable, which Linux refuses past 128 KiB. Split the change across pull requests so fewer cells of that env-level change together |
| `the run's <n> cells make a lock handoff of <m> bytes (> 120000), past what one environment variable carries; split the change across pull requests.` | detect refused before any cell ran: an apply run's `lock` job reads the run's cell list, and a one-lane run's first stage the cells with the review decisions, from one environment variable, so detect measures that handoff on every apply run. Split the change across pull requests so fewer cells apply in one run |
| `the plan's <n> cells make a cell list of <m> bytes (> 120000), past what one environment variable carries; split the change across pull requests.` | detect refused before any cell planned: the plan summary reads the planned cells' names from one environment variable, which Linux refuses past 128 KiB, so detect measures that list on every plan with a margin under that limit. Split the change across pull requests so fewer cells plan in one run |
| `the snapshot of <n> cells is <m> bytes (> 120000), past what one environment variable carries, so this step writes no snapshot.` | the stage's apply-check ids reach the steps that release and complete its checks, each cell's `save` among them, in one environment variable, so the stage refused before any of its cells applied. The snapshot holds every unfinished apply check of each cell on the pull request's head, its older plan runs' included, so many re-plans of one head grow it. Before merge, push a new commit: the pull request is planned on a fresh head whose checks are its own. |
| `the unlock queue of <n> cells is <m> bytes (> 120000), past what one environment variable carries, so no lock was probed; release these locks out of band; see the state-lock section of docs/troubleshooting.md.` | `shipmate unlock <env>` reads its queue, the env's cells with a pending apply check, from one environment variable, so it probed no cell. Release each held lock by hand, as §A state lock is held says for a cell outside the queue |
| `the apply spans <n> lanes (> 256), one per set of cells that order against each other; split the change.` | detect refused before any cell ran. Cells that order against each other share a lane, and one run holds at most 256 lanes. Split the change across pull requests |
| `the outputs for <n> cells total <m> characters (> 500000), past what a job's outputs carry; split the change.` | detect's outputs carry every cell's row, more than one job's outputs pass on. Split the change across pull requests |

**The indentation trap: a setting indented under the wrong key.** YAML nests a
line under the key above it that is indented less, so a mis-indented line is
well-formed and lands in the wrong place. Which message you get depends on
*where* it landed.

A misplaced `layout` reports `declares no layout`, plus a second line naming
the entry the key fell under. The second line is the diagnosis:

| Where it landed | The second line |
| --- | --- |
| under `environments.dev-eu` | `environment dev-eu: layout is not a key this engine implements. An environment holds vars, identity, workloads, split, needs, apply_mode, review.` |
| under `identities.dev` | `identities.dev.layout is not a key this engine implements. An identity holds one block, aws, gcp or azure.` |
| under `identities.dev.aws` | `identities.dev.aws.layout is not a field this engine implements. An identity holds aws.region, aws.account, aws.plan and aws.apply.` |
| under `identities.dev.gcp` | `identities.dev.gcp.layout is not a field this engine implements. An identity holds gcp.provider, gcp.plan and gcp.apply.` |
| under `identities.dev.azure` | `identities.dev.azure.layout is not a field this engine implements. An identity holds azure.tenant, azure.subscription, azure.plan and azure.apply.` |

The fix in every case is the same: write the top-level settings at column 1.

**Three settings refuse nothing when they are absent.** `needs`, `apply_mode`
and `max_parallel` are optional and take tolerant defaults — no ordering, no
exclusions, and at most 10 cell jobs at once per plan and drift sweep, and 10
`warm` legs per post-merge run. A file
that sets `apply_mode: targeted` on no entry is structurally valid, and a bare
`shipmate apply` then applies every environment, production included. Nothing
warns. `shipmate doctor` echoes all three on every report for exactly this reason,
and names each `apply_mode: auto` environment, which a ready pull request's autoplan
applies once it completes, with no approving review and no comment; read them
before merging.

**Editing them on a branch does not change what that branch applies.**
`needs`, `apply_mode`, `max_parallel`, `command_hints` and `tools` are read from the
default branch with the rest of the file. Validate the change with `shipmate doctor` on the pull
request, then merge it — that is what makes it take effect.

### A cell fails with no cloud credential

The credentials step configures no credential and the cell fails at `tofu init`. The log
of the cell's `Configure cloud credentials` step then holds the line
`This cell resolves no cloud credential, so the step configures none.`

Under the `tf_vars` layout an environment with no entry does not get this far:
`detect` refuses first, because that layout needs an entry with non-empty `vars`
for every environment in the matrix.

Four causes, in the order they are worth checking:

1. **The environment has no `environments.<name>` entry**, or one naming no
   `identity`. The cell resolves no role, service account or Azure client.
2. **The identity is apply-only and this is a plan cell.** An identity setting
   `apply` alone resolves nothing on the plan path unless the environment is
   `split: false` — a supported shape, and the reason a plan cell can hold no
   credential while the apply cell of the same environment holds one.
3. **The stack is untagged and the identity varies by workload.** An untagged
   cell gets nothing from a map or a `{workload}` value; tag it with a workload
   the environment's `workloads` lists.
4. **A line in the wrong entry put the fields somewhere else.** A line nests
   under the nearest key above it that is indented less, so an `identity`
   written below the *next* environment's name belongs to that environment
   instead. Check which key each line sits under; §`.github/shipmate-config.yml`
   is rejected, or its settings do not take effect has the rest of that hazard.

Confirm the default branch's copy, which is the one the engine reads:

```bash
git show origin/<default-branch>:.github/shipmate-config.yml
```

An `environments` that is genuinely empty is a valid shape, so its absence alone
is not the diagnosis: a credential-free repository whose file holds only
`layout: workspace` resolves no credential anywhere and is working as documented
([`../CONTRACT.md`](../CONTRACT.md) §Environment table).

`shipmate doctor` on the pull request reports whether the file at that commit
parses and passes the structural checks, which tells a malformed file apart from
a well-formed one that names no role, service account or Azure client.

### The Google Cloud login is refused

The cell's `Configure cloud credentials` step fails, and the cell's plan, apply or unlock
does not run. A failed plan holds the gate, and its run publishes no apply check. After a
refused apply login the cell's apply check stays unfinished. The `::error::` line is one of
these. `<cause>` is the HTTP status and Google's or GitHub's own message, or a network
error.

| The error | What to do |
| --- | --- |
| `this runner's environment sets <names>. The Google Cloud provider or the gcs backend would use that in place of the credential the environment table resolves.` | Unset the named variables on the self-hosted runner. Each would replace the credential or the endpoint the table chose. |
| `this job cannot request a GitHub identity token, so it cannot log in to Google Cloud.` | Grant `id-token: write` on the `shipmate` job of `shipmate.yml`, or on the drift file's `drift` job, as the [published files](getting-started.md#the-workflow-file) do. |
| `GitHub issued no identity token for the Google Cloud login: <cause>` | The request to GitHub failed. Try again. |
| `Google Cloud did not exchange this job's GitHub token at the provider <provider>, subject <subject>: <cause>` | Compare `<provider>` with the provider in Google Cloud: a wrong project number, pool or provider id, or a deleted or disabled one, fails here. Then check the provider: its issuer is `https://token.actions.githubusercontent.com/`, its condition admits your organization's numeric id, and it lists no audiences of its own. Then count `<subject>`: Google takes [at most 127 bytes](https://docs.cloud.google.com/iam/docs/reference/rest/v1/projects.locations.workloadIdentityPools.providers). Shorten the environment's name if it is longer. |
| `Google Cloud issued no access token for the service account <service account>: <cause>` | On HTTP 403 `PERMISSION_DENIED` the message names the `principal://…/subject/…` that needs `roles/iam.workloadIdentityUser` on that account. Check first that the table names the right service account for the path, `plan` or `apply`, and never bind an apply account to an `<env>-plan` environment. Then check that the subject names this repository and this environment, and bind it ([`gcp.md`](gcp.md) §Bind the subjects). When the binding exists, wait some minutes and try again. When it stays refused, check that the address in the table is right, that the account exists and is enabled, and that the `iamcredentials.googleapis.com` API is on. |
| `the Google Cloud credential file could not be written and exported: <reason>` | The runner could not write to its temporary directory. `<reason>` is the system's own, such as a full disk. |
| `` this cell's `cred` is neither {} nor a JSON object of exactly a non-empty role and region, a non-empty provider and service_account, or a non-empty client_id, subscription_id and tenant_id `` | An engine defect, on AWS, Google Cloud or Azure. Report it. |

After the fix, comment `shipmate plan` for a plan cell. For an apply cell comment the same command
again; after an automatic apply, comment `shipmate apply`, which can also apply other environments'
pending cells. For an unlock cell comment the same command again, and for a drift cell start the
sweep again.

### The Azure login is refused

The cell's `Configure cloud credentials` step fails, with the same effect as a refused Google
Cloud login (§The Google Cloud login is refused). The `::error::` line is one of these.
`<cause>` is the HTTP status and Azure's or GitHub's own message, or a network error.

| The error | What to do |
| --- | --- |
| `this runner's environment sets <names>. Azure settings on the runner can replace the identity the environment table resolves or change the backend's configuration.` | Unset the named variables on the self-hosted runner. Azure Kubernetes sets `AZURE_FEDERATED_TOKEN_FILE` in a pod with a workload identity: run the runner in a pod without one. |
| `this job cannot request a GitHub identity token, so it cannot log in to Azure.` | Grant `id-token: write` on the `shipmate` job of `shipmate.yml`, or on the drift file's `drift` job, as the [published files](getting-started.md#the-workflow-file) do. |
| `GitHub issued no identity token for the Azure login: <cause>` | The request to GitHub failed. Try again. |
| `Azure issued no access token for the client <client id>, subject <subject>: <cause>` | Check first that the table names the right client for the path, `plan` or `apply`, and never give an apply client the subject of an `<env>-plan` environment. The message names the issuer, the subject and the audience a federated credential of that client needs when none matches the token's issuer (`AADSTS700211`), audience (`AADSTS700212`) or subject (`AADSTS700213`), or the client has none (`AADSTS70025`). Check that the subject names this repository and this environment, then add the credential ([`azure.md`](azure.md) §Bind the subjects); all three must match exactly. When it exists, wait some minutes and try again. On another code follow Azure's message, and compare `<client id>` and the tenant in the table with the app in Azure. |
| `the Azure settings could not be exported: <reason>` | The runner could not write to the job's environment file. `<reason>` is the system's own, such as a full disk. |

After the fix, repeat the run as after a refused Google Cloud login. For an apply cell comment the
same command again; after an automatic apply, comment `shipmate apply`, which can also apply other
environments' pending cells.

A login that succeeds proves no role assignment. A missing one shows as a 403 at `tofu init` or
later.

### A cell fails with `AuthorizationPermissionMismatch` on Azure

This is Azure's general answer (HTTP 403) when the login lacks a role for a storage request. The
text around the code tells which request.

| The error | What to do |
| --- | --- |
| `Error loading state` and `failed to lock azure state`, in `tofu init`, for a blob whose name does not end in `env:<workspace>` | The key of the `backend` block has no state. `tofu init` writes an empty one under a lock, and a plan application that only reads may not write. For a new stack, create the state once per environment ([`azure.md`](azure.md) §The first state of a stack). For a stack that has a state, correct the key or the container. |
| `Failed getting state manager for workspace <workspace>`, or `failed to lock azure state` for a blob whose name ends in `env:<workspace>`, also in `tofu init` | The workspace does not exist, and creating it writes a state too. For a new stack or environment, create it with a login that may write ([`azure.md`](azure.md) §The first state of a stack). For a stack that has a state there, correct the workspace's name, the key or the container: a new workspace starts empty. |
| `Error acquiring the state lock` | The login may read the state and not lock it. In an apply or unlock cell, the apply application lacks `Storage Blob Data Contributor` on the state container ([`azure.md`](azure.md) §State access). In a run by hand, plan with `-lock=false`, or use a login that holds that role. |
| `Failed to get existing workspaces: error listing blobs` | The container does not exist, or the application the cell logs in as has no role on it. Check the container's name in the `backend` block, then the role ([`azure.md`](azure.md) §State access). A new role assignment [can take up to 10 minutes](https://learn.microsoft.com/en-us/azure/storage/blobs/assign-azure-role-data-access) to work. |
| An error that names a blob or container a stack manages | The application lacks the storage role for it: to read for a plan, to write for an apply ([`azure.md`](azure.md) §Access to what the stacks manage). An apply that failed on it may have changed other resources: after the fix, comment `shipmate plan`, review the new plan, then apply. |

In every other case, repeat the run after the fix as after a refused Google Cloud login.

### A state lock is held

This is the OpenTofu state lock; a `🔒 locked by` line is a cell lock
(§A cell is `locked by #<n>`). Every apply of the cell fails acquiring the
lock, and the apply result comment
carries a `state lock held:` note under its cell lines naming each such cell, the held lock's id, the
command that releases it, and — when the backend reported a usable timestamp —
when it was taken. Per-cell concurrency admits one apply at a time, so the
holder was that cell's own most recent apply run — one that was cancelled or
killed before it could release.

Comment `shipmate unlock <env>`. The environment is required; there is no bare
form. It dispatches your repository's own `.github/workflows/shipmate.yml` with
`verb: unlock`, which `entry.yml`'s `unlock` job selects
([`getting-started.md`](getting-started.md) publishes the file). A repository
carrying no such file gets no run at all — the dispatch is refused with a 404,
the comment-handling run carries an error saying so, and the dispatch failure
reply on the pull request links that run when it can be posted (`CONTRACT.md`
§Comment-ops). A file GitHub does
dispatch but whose jobs do not select `unlock` produces a run in which every job
skips (§A dispatched verb produced a run in which every job was skipped). It
authorizes on the commenter's write or admin permission on the repository and
the `<env>-apply` environment, not on a review — so a lock
stranded after the pull request merged is still releasable
([`../CONTRACT.md`](../CONTRACT.md) §Comment-ops has the contract). Every cell
in that environment with a pending `shipmate / apply / <env> / <stack>` check is probed;
each reports in its own job, and a cell that cannot determine its lock state
fails red rather than reporting the lock absent.

When the cells end, the run replies once on the pull request (`CONTRACT.md`
§Comment-ops, "The unlock result reply"). Every reply ends by saying that a bare
`shipmate unlock` releases OpenTofu state locks only: a cell lock (`🔒 locked
by`) stays until its pull request merges or closes, and `--evict` releases
another pull request's.

| Reply | Meaning |
|---|---|
| `⚪ released <n> state lock(s) in <env>: <stack> (<id>), ...` | Those locks are gone. Before you apply again, read "Unlocking is not recovery", below. |
| `⚪ released no state lock in <env>: no probed cell held a state lock.` | Every cell with a pending apply check was probed and none was locked. A failing apply is held by something else: a cell lock, or a lock on a cell outside the queue (below). |
| `⚪ released no state lock in <env>: no cell in <env> has a pending apply check, ...` | Nothing was probed. A lock on a cell whose check completed, or on a stack applied out of band, is released out of band (below). |
| `🔴 failed: could not determine the lock of <stack>, ...` | That cell's init, probe or `force-unlock` failed; its job in the linked run has the error. Its lock may still be held. Comment `shipmate unlock <env>` again once the cause is fixed. |
| `🔴 failed: ... <stack> did not run` | That cell left no valid result: its job was skipped or failed before its result was recorded, or its record was ignored because it did not match the cell (a record must name the cell's own index, stack and environment, which catches a mismatched record, not a forged one). Its job in the linked run says which. |
| `🔴 failed: ... result unknown for <stack>, ...` | That cell has no record, and the records may not all have arrived: the record download failed or timed out. The cells named as released or failed are from the records that did arrive, and then the reply also ends `some cells' results could not be read; see the run.` A cell under `result unknown` may have run, and its record may be one that failed to download. Each cell's job in the linked run has its outcome. |
| `🔴 failed: could not read the unlock queue; see the run.` | `detect` succeeded but its queue output could not be read; nothing in the reply describes the cells, and each cell's job has its outcome. |
| `🔴 failed: the unlock run failed before probing any cell; see the run.` | `detect` failed, for example on a missing `<env>-apply` environment; nothing was probed or released. |

No reply at all means one of these, and the run's `result` job warns with the
cause in the last three:

- the run was cancelled;
- its `guard` job failed, by rejecting the dispatch (a dispatching actor that is
  not a bot) or in its 🚀 step, so `detect` and `result` were skipped;
- the command comment could not be read;
- the command comment is not on a pull request;
- the reply could not be posted.

Unlocking is not recovery. The apply that left the lock was cancelled or killed,
and it can have changed infrastructure the state does not hold. When the state did
not advance, the reviewed plan is not stale: no fail-safe refuses it, and applying
it can create the same resources again. Before you apply the cell again, follow
§`The apply step ran and its state is not confirmed`; its step 4 is
done.

Three locks this verb does not reach:

- **A cell with no pending apply check.** A stack applied out of band, or one
  whose check already completed, is not in the queue, so release it the way
  it was locked: `tofu force-unlock <id>` in that stack's directory, with the
  backend's credentials, having confirmed the id against the error the next
  apply prints. On `gcs` and `azurerm`, a stack that has no state yet needs the removal
  below instead.
- **A lock in an oversized queue.** When the queue is more than 120,000 bytes,
  `detect` refuses with `the unlock queue of <n> cells is <m> bytes (> 120000), past what one environment variable carries, so no lock was probed; release these locks out of band; see the state-lock section of docs/troubleshooting.md.` and probes no cell. Release each held lock
  the same way: `tofu force-unlock <id>` in that stack's directory, with the
  backend's credentials, having confirmed the id against the error the next
  apply prints.
- **A lock a human is holding right now.** Someone is running OpenTofu by hand
  against the same state. That is the lock unlock must not break, and it is why
  nothing here waits on a lock or releases one it did not probe: check with
  whoever is running it before forcing anything.

**A `gcs` lock that `shipmate unlock` cannot release.** Two cases, one remedy:

- The lock's content is unreadable. The unlock reply says `could not determine the lock
  of <stack>`, and the cell's log shows `Error acquiring the state lock` with `invalid
  character` or `unexpected end of JSON input` and no `Lock Info:` block. Every apply of
  the cell fails.
- The stack has no state yet. Its first `tofu init` writes an empty state under a lock,
  and a job killed there leaves the lock and no state. Every later plan in that workspace fails in
  `tofu init` with `Error loading state` and a `Lock Info:` block, or in
  `tofu workspace select -or-create` with `Error getting the state manager` and the same block. `tofu force-unlock`
  fails with the same lock error, because it reads the state first. `shipmate unlock`
  does not reach the lock, because the failed plan has no pending apply check.

Read the lock's generation, as an account that may delete the object. `<bucket>` and
`<prefix>` come from the stack's `backend` block. `<workspace>` is the `TF_WORKSPACE` the
cell runs with, or `default` when it has none; `layout: workspace` sets it to the
environment's name, unless the environment's `vars` set another. `Path` in a
`Lock Info:` block names the object.

```bash
LOCK="gs://<bucket>/<prefix>/<workspace>.tflock"
gcloud storage objects describe "$LOCK" --format='value(generation)'
```

Check that nobody is running OpenTofu against that state. Then remove that generation. The
command fails when another run has taken the lock since:

```bash
gcloud storage rm "$LOCK" --if-generation-match=<generation>
```

Then comment `shipmate plan`, or the command that was refused.

**An `azurerm` lock that `shipmate unlock` cannot release.** The lock is a lease on the state
blob. Two cases, one remedy:

- The lease has no readable lock information, because its holder was killed between taking the
  lease and writing it. The unlock reply says `could not determine the lock of <stack>`, and the
  cell's log shows `Error acquiring the state lock` with
  `blob metadata "terraformlockid" was empty` or `error in base64 decoding lock string` and no
  `Lock Info:` block. Every apply of the cell fails.
- The first `tofu init` of the stack was killed, which leaves an empty blob under a lease. The next
  `tofu init` with write access fails with `Error loading state` and `state blob is already locked`.
  `tofu force-unlock` fails with the same lock error, because it reads the state first.
  `shipmate unlock` does not reach the lock, because the stack has no pending apply check.

**An apply whose lease is broken cannot save its state.** Before you break one, check that:

1. no apply or unlock run of the cell, no workflow that creates a first state and no person still
   uses that state;
2. `<account>`, `<container>` and `<key>` are those of the stack's `backend` block in this
   environment. In a workspace other than `default`, OpenTofu adds `env:<workspace>` to the end of the key.

Then break the lease, logged in with a role that writes blobs in that container, such as
`Storage Blob Data Contributor`. Owner of the subscription is refused without one, and so is a
reader:

```bash
az storage blob lease break --auth-mode login --account-name <account> \
  --container-name <container> --blob-name <key>
```

The lease then reads `broken`, and the next lock takes it.

After a killed first `init`, create the first state again
([`azure.md`](azure.md) §The first state of a stack) and comment `shipmate plan`. When an apply
left the lease, follow [`The apply step ran and its state is not confirmed`](#the-apply-step-ran-and-its-state-is-not-confirmed)
before you apply the cell again.

### A cell is `locked by #<n>`

The apply result comment carries
``🔒 locked by #<n>: <cells>. Wait for #<n> to merge or close, then re-plan. If
#<n> has already merged or closed, comment `shipmate unlock <env> --evict` once
#<n>'s apply and auto runs have ended.``, the plan comment ends a cell's line with `🔒 locked by #<n>`, or the apply run's
lock step (the `lock` job, or a one-lane run's first stage `entry`) fails with `` `<env>` / `<stack>` is locked by #<n>; wait for #<n> to
merge or close, then re-plan. If #<n> has already merged or closed, comment
`shipmate unlock <env> --evict` once #<n>'s apply and auto runs have ended ``,
or an apply cell
fails with `` apply aborted for `<env>` / `<stack>`: pull request #<pr> no
longer holds its cell lock (<why>) ``.

Pull request `#<n>` applied that cell first and holds its cell lock until it
merges or closes ([`../CONTRACT.md`](../CONTRACT.md) §Cell locks). This is not
an OpenTofu state lock, and `shipmate unlock <env>` does not release it. In
the comment form, the cell stays pending, the cells that run after it wait, and
the rest of the run applied. In the lock step form, `#<n>` took the cell between
this run's `detect` and its lock step, so the whole run refused and applied
nothing.

- Wait for `#<n>` to merge or close, then re-plan (comment `shipmate plan` or
  push) and apply: `#<n>`'s apply may have changed what your plan was made
  against.
- When `#<n>` has already merged or closed and kept the lock (§A cell stays
  locked after its pull request closed), wait for `#<n>`'s apply and auto runs
  to end, then comment `shipmate unlock <env> --evict` on this pull request,
  with write access. It
  releases the locks other pull requests hold on the cells in `<env>` whose
  apply check is still pending on this pull request's head, and comments on
  `#<n>` naming who released them. `#<n>`'s next apply locks again only the cells
  still pending on `#<n>`; a cell `#<n>` already applied is not locked again.
  Evicting an open `#<n>` works the same way, but applying this pull request
  afterwards may overwrite what `#<n>` applied. When `#<n>` is stacked on this pull
  request, eviction refuses (§`shipmate unlock <env> --evict` is refused: `#<h>
  is stacked on this pull request`), and when `#<n>`'s walk ran out of pages it
  refuses too (§`shipmate unlock <env> --evict` is refused: `its chain of base
  branches needs more than 20 pages of pull requests`). When this is a drift pull
  request (head branch `shipmate/drift/<env>/<run id>-<attempt>`), `#<n>`'s state
  decides instead of its walk: when it is open and not stacked, eviction
  refuses with `` #<n> is open and holds <k> of this drift pull
  request's cell(s) in <env> ``: wait until `#<n>` merges or closes. While a run of `#<n>` may
  still apply, it fails (§`shipmate unlock <env> --evict` failed: `a holder's
  run may still apply`).
- After the lock step form, comment the same apply command again (after an automatic
  apply, `shipmate apply`, which can also apply other environments' pending cells):
  the new run leaves the locked cell pending and applies the rest. "Re-run failed jobs" does not
  re-run `detect`, so its `lock` job tries the same cells again, and a one-lane
  run's re-run `entry` takes no lock, so every cell refuses.
- "Re-run failed jobs" on an apply run re-runs its failed stages without the
  `lock` job, and a re-run `entry` acquires nothing. Every apply cell checks the lock before its cloud credentials and
  refuses if this pull request no longer holds it, which the `no longer holds
  its cell lock` form reports. Comment the same apply command again instead (after an
  automatic apply, `shipmate apply`, which can also apply other environments' pending
  cells): the new run locks the cell again, or leaves it pending and names its holder.
- A lock read that fails refuses with `` could not confirm pull request #<pr>
  holds its cell lock (<why>) ``. §An apply cell refused: ``apply aborted for
  `<env>` / `<stack>`: ...`` has it and the check's other refusals.

### A cell is locked by an unknown holder, or a lock ref `targets a <type>, not a commit`

The apply result comment carries
``🔒 locked by an unknown holder: <cells>. Comment `shipmate unlock <env> --evict`.``,
the plan comment marks a cell `🔒 locked by an unknown holder`, or the lock
step (the `lock` job, or a one-lane run's first stage `entry`) fails with `` `<env>` / `<stack>` is locked by an unknown holder (<ref>) ``.

The lock ref's commit message is not the record the engine writes, or names
another cell: someone wrote or edited the ref outside shipmate. No merge or close
releases it, because no pull request is its holder. Comment
`shipmate unlock <env> --evict` on a pull request that changes the cell and
still has to apply it.

A different failure has the same cause: a ref under `refs/shipmate/locks/` that
targets something other than a commit. Every read of its environment's locks
refuses with ``the cell lock ref <ref> targets a <type>, not a commit; someone
with write access must delete it: git push origin :<ref>``: applies to that
environment, `shipmate unlock <env> --evict` there, every pull request's
`release` job and every post-merge run's lock release fail (both read every
environment's locks), and a plan with a cell in that environment marks no
locked cell at all. `--evict` cannot delete it. Run the command the error names from a clone, with write access.

### `could not lock <n> cell(s) of pull request #<pr>: updateRefs failed after <k> send(s): ...`

The apply run's lock step (the `lock` job, or a one-lane run's first stage
`entry`) failed writing the cell lock refs, and no cell applied. The rest of
the line is gh's error for the last call: `HTTP 502` or `Something went wrong`
for a GitHub fault, a secondary rate limit, or `gh did not answer within <n> s`
for a write killed at its timeout, whose outcome the read-back decided. A later
error names a read that failed after it. The job resent the write until 60 s
before its 300 s write phase ended, keeping those 60 s for the last read-back
([`../CONTRACT.md`](../CONTRACT.md) §Cell locks), then attempted to delete the
locks it created within 120 s more. It kept the ones it re-entered unless
the pull request was confirmed closed, when it attempted to delete those on this
run's commit. On a merge it keeps each one whose apply check is pending on the
merged head, and every one when those checks cannot be read. The reply reports
any lock it could not release (next item).

- Comment the same command again; after an automatic apply, comment `shipmate apply`,
  which can also apply other environments' pending cells. A secondary rate limit clears in minutes.
- When the job also fails with `pull request #<pr> holds each cell lock left`,
  the locks it names stay held by this pull request, and the apply comment's
  fence lists them after `<n> cell lock(s) left:`. A lock marked
  `may still be held` is uncertain: its create may still land. Its next apply
  re-enters them while the pull request is open; [`../CONTRACT.md`](../CONTRACT.md)
  §Cell locks states when its merge or close releases them.
- ``could not lock `<env>` / `<stack>`: <ref> moved while this run acquired it``
  means the lock was released or retaken by another run of this pull request
  while this one wrote it. Comment the same command again; after an automatic
  apply, comment `shipmate apply`, which can also apply other environments' pending
  cells.

### `no lock handoff reached this apply's first stage`, or the lock handoff `is not the object this stage reads` or `does not list as many distinct cells as this run's stages hold`

A one-lane apply run's first stage `entry` refused before it took any lock, and
no cell applied: the lock handoff its workflow passes from `detect` and `review`
did not arrive whole ([`../CONTRACT.md`](../CONTRACT.md) §Cell locks,
Acquisition). The refusal ends ``this is an engine defect, so this stage does not run.
Report it with the log of this run's failed `entry`.``: the engine's own jobs
write the handoff, so commenting `shipmate apply` again repeats the refusal.

### The post-merge run's `summary` failed releasing cell locks

The post-merge run's `summary` job fails at `Release the merged pull request's cell
locks`, with `could not release <n> cell lock(s): <reason>` followed by
`<ref> of <cell> at <sha> was not released` for each lock left, that line ending
`: <reason>` when its reason differs from the first, or with a failed App token
mint. A reason is `updateRefs failed after <k> send(s): <gh text>`, or
`not sent: the write deadline passed` for a call the deadline kept from
starting, which is the first line's reason when the first call never started. Before it
refused, the release resent its deletes until 60 s before its 300 s delete phase
ended.

The step fails before any delete, and the merged pull request keeps every
lock, when the merged head's App check listing is refused:
`the check-run listing on <sha> is incomplete` (the warning above it names the
cause: a failed read, a count it is still short of, more than 50 pages, a
repeated row, or a row with no id), or `the check-run listing on <sha> holds a row that is not the
shipmate App's or has no valid id, name, status or conclusion`.
A `SHIPMATE_APP_ID` that is not a decimal id refuses the same way before any
read, with `SHIPMATE_APP_ID must be the shipmate App's decimal id
(got: <value>); see docs/github-app.md`.

The merged pull request still holds those locks, and other pull requests' applies
leave the cells pending. For a failed read or a count still short, re-run the
post-merge run's failed jobs. Each run releases every
lock the merged pull request holds whose cell has no pending apply check, so a
re-run releases what the failed one owed.
When the warning says the listing runs past 50 pages (more than 4,999 App
check runs on the merged head), every re-run refuses the same way, because the
merged head does not change. Comment `shipmate unlock <env> --evict`
([A cell is `locked by #<n>`](#a-cell-is-locked-by-n)) once for each environment
of a held cell, on a pull request that planned the held cells: each needs a
pending apply check on its head whose plan is not behind its base, and the
eviction refuses while a run of the merged pull request that may still apply is
live. A failed mint names its cause; when the App lacks `contents: write`, or the installation
has not accepted it, see [`github-app.md`](github-app.md) §Re-approve after
permission changes.

### A cell stays locked after its pull request closed

Another pull request's apply still reports ``🔒 locked by #<n>`` after `#<n>`
merged or closed.

- **The `shipmate / release` job failed.** Open the closing run of `#<n>`'s
  `shipmate.yml` (`shipmate · closed pr=<n> ref= comment=`) and re-run it. A
  release whose App check listing of the merged head is refused (`the check-run listing on <sha> is incomplete`, or
  `... holds a row that is not the shipmate App's or has no valid id, name, status or
  conclusion`) fails before any delete and keeps every lock; so does one that
  cannot read the pull request's state. A listing that runs past 50 pages refuses
  every re-run: release the locks with `--evict` as in [The post-merge run's `summary`
  failed releasing cell locks](#the-post-merge-runs-summary-failed-releasing-cell-locks).
  A job stopped at its timeout is §A lock job timed out.
- **`#<n>`'s close started no run.** The file's `pull_request_target` types lack
  `closed`; `shipmate doctor` warns that the `pull_request_target` types are not the
  published ones. A merge
  is still released by the post-merge run's `summary` when that run mapped the
  merge to its pull request: it tries to release every lock but those of cells whose apply
  check is still pending on the head. A close without merge is not released.
- **`#<n>` merged and the cell's apply check is still pending on its head.** The
  lock stays: the post-merge run applies nothing. Release it through
  [`post-merge refused: not applied before this merge`](#post-merge-refused-not-applied-before-this-merge),
  or by that section's by-hand path when the new plan finds no change for the
  cell. A merge into a branch no post-merge run runs on leaves the check
  pending, and the lock with it.
- **`#<n>` was closed without merging, then reopened, and the lock is newer than
  the close.** The release keeps a lock taken after the close while `#<n>` is
  open again. An apply that took the lock after the close refuses and deletes
  it itself; one that remains is evicted with `shipmate unlock <env> --evict`.
- **On a public repository, GitHub blocked the closing run of `#<n>`, closed
  without merging.** Its `shipmate.yml` run ended `startup_failure` with no job,
  because no repository Actions event policy allows `pull_request_target`
  (§A public repository's pull request gets no plan, comment or gate status). A
  merge is still released by the post-merge run's `summary` when that run
  mapped the merge to its pull request and the release succeeded, except the
  locks of cells whose apply check is still pending on the head; a close without
  merge is not. Run
  `scripts/onboard`, which creates the policy when its reads are conclusive, no
  policy matching `shipmate.yml` exists yet, the name is free and the default
  branch holds `shipmate.yml` equal to the fence, or create it by hand
  ([`setup-reference.md`](setup-reference.md#allow-shipmates-events-on-a-public-repository)),
  which GitHub documents as allowing the event, and evict the lock already
  left, as below.

For the second cause, re-pin the fence
(`python <engine>/scripts/repin <consumer> <tag> --write-fence`) where it
differs. In every case, `shipmate unlock <env> --evict` from a pull request that
changes the cell and still has to apply it releases the lock once `#<n>`'s runs
have ended.

### `gh did not answer within <n> s`

An engine script killed a `gh` call that ran past its timeout. `<n>` is 120 for
one call, 1030 for a paginated read, 480 for an artifact download, 15 for a
read of `wait-release` or `wait-cells`, and less under a shared deadline, which cuts each call to the time left in it, rounded
up to whole seconds: a cell-lock phase ([`../CONTRACT.md`](../CONTRACT.md)
§Cell locks), the 15 s `apply-early` has for all its reads,
`shipmate doctor`'s 600 s download budget, and `plan-download`'s
480 s deadline, whose first attempt stops early enough to leave one retry. A call with no time left is not started:
`not sent: no time left before the deadline: <command>`.

- A call that timed out is retried like a server error, up to three attempts in
  all, wherever the engine retries that call, writes included; the last timeout
  fails the step as any failed call would. Comment the command again, or re-run the
  job. After a failed `lock`, `entry` or cell job of an apply, comment
  the same apply command again (after an automatic apply, `shipmate apply`,
  which can also apply other environments' pending cells): an
  apply's cells refuse a re-run.
- A cell-lock write that timed out may have landed: the refs are read back and
  decided by what they hold (§`could not lock <n> cell(s) of pull request
  #<pr>: updateRefs failed after <k> send(s): ...`).
- A comment dispatch that timed out is never sent again
  (§`dispatching its workflow failed with a server or network error, so a run
  may have started`).
- `shipmate doctor` downloads each plan run's cell summaries in one
  `gh run download` call, every matching artifact of the run at once. Each
  call is bounded at 480 s and all of them together at 600 s, which leaves the
  `ops` job time to post the report. On a head with many cells a call can run
  past its bound; doctor then degrades with
  `the cell summaries of plan run <run> could not be downloaded; doctor's
  environment probes may be incomplete`, and once fewer than 5 s of the 600 s
  are left it skips the runs left with one warning, `the download budget ran
  out before the cell summaries of plan run(s) <runs>; doctor's environment
  probes may be incomplete`, and reports the rest. Comment
  `shipmate doctor` again; a repeat timeout on the same head is the call's
  limit, not a fault.

### A lock job timed out

A job that writes cell locks stops at its `timeout-minutes`: the `lock` job,
an acquiring stage `entry`, the `release` job and the comment-ops `ops` job
at 30 minutes. The post-merge run's `summary` sets `timeout-minutes: 15`, which
states its `ubuntu-slim` runner's own 15-minute cap explicitly. The running step
ends `cancelled`; a later step runs only when its `if:` uses `always()` or
`cancelled()`, and one under `!cancelled()` or `failure()` skips. No later step
of these jobs uses `always()` or `cancelled()`: the post-merge run's `Release the merged
pull request's cell locks` (`!cancelled()`), the `release` job's drift branch deletion
(`!cancelled()`) and the comment-ops evict replies (`!cancelled()`, `failure()`) do not run. Locks the job created stay held. What
each stop leaves:

- **Stage `entry`.** Stopped once its stage release began (phase `releasing`),
  `complete` runs and writes back the checks it flipped. Stopped earlier, or
  after a refusal, `complete` skips and no check was flipped. When
  `Release the stage` did not succeed, an early cell of the stage fails at its wait
  and does not apply. After a successful release a cell may have applied: read its
  `apply` and `save` jobs and its apply check first. A lost runner also ends the job
  `cancelled`, after about 35 minutes: `complete` then runs, and writes back only
  the checks still `in_progress` under the run. In every case,
  comment the same apply command again (after an automatic apply, `shipmate apply`,
  which can also apply other environments' pending cells); a lock it created stays held by this pull
  request, and `shipmate unlock <env> --evict` from another pull request frees
  it.
- **`lock`.** `waves` skips, so no cell applies. `summary` runs and its result
  comment reads the run as cancelled. When `summary` posted no result comment
  or did not succeed, `apply.yml`'s `outcome` job runs: it replies when no
  result comment was posted, and otherwise only ends the running apply check.
  Comment the same command again; after an automatic apply, comment
  `shipmate apply`, which can also apply other environments' pending cells.
- **`release`.** Stopped in its reads before the deletes, it sent no delete and
  every lock stays held. Stopped during the deletes, deletes of earlier chunks
  may have landed and the rest stay held. Re-run it (§A cell stays locked after
  its pull request closed), or evict.
- **Post-merge `summary`.** Stopped in `Reply on the merged pull request`,
  whether the reply posted is unknown. Stopped in `Release the merged pull
  request's cell locks`, earlier deletes may have landed and the rest stay
  held. Re-run the post-merge run's failed jobs.
- **Comment-ops `ops` (`--evict`).** Stopped in its reads before the deletes,
  nothing was deleted. Stopped during the deletes, the locks it deleted are
  gone and their holders are not told. Either way no reply is posted; comment
  the command again.

A release or an eviction whose reads before the deletes run to the job's limit
ends with no delete sent and every lock kept: those reads have no phase budget
of their own, only each call's timeout.

### `shipmate unlock <env> --evict` is refused: `#<h> is stacked on this pull request`

The reply reads ``🔴 refused: no cell lock in `<env>` was released.``, with the
refusal fenced, one sentence pair per stacked holder, lowest first: `` #<h> is
stacked on this pull request through #<b>, #<c> and holds <n> of its cell(s)
in <env>; applying this pull request after evicting it would overwrite what it
applied. Retarget #<h> to <default branch> and merge it first, or close it,
which releases its locks. `` The chain names the pull requests between the two,
from this pull request outward; a holder based on this pull request's head
branch has none.

- Cause: `#<h>` is open, a chain of open or merged pull requests leads from its
  base branch to this pull request's head branch (its base branch is that head
  branch when no chain is named), and it holds the lock on a cell whose apply
  check is still pending on this pull request's head. Its change is built on
  this branch, so applying this pull request's plan after evicting it would
  overwrite whatever `#<h>` applied there. An old merged pull request from a
  branch in the chain into this pull request's head branch, such as a sync
  merge, also counts as a link.
- Effect: Nothing is released, no holder is told, and the comment-handling run
  fails. The other holders' locks in `<env>` stay too: the whole command
  refuses.
- Remedy: Retarget `#<h>` to the default branch, apply it and merge it first,
  so its post-merge run releases its locks, or close it, so its
  `release` job deletes them. `#<h>` carries the commits of its chain, so the
  pull requests the chain names need no retarget of their own. Then re-plan
  this pull request and apply it. Commenting the command again refuses the same
  way while `#<h>` stays stacked. The plan comment shows this in advance: it
  marks the cell `🔒 locked by #<h>, stacked on this pull request`, its line
  for `#<h>` under the verdict names the chain, and it offers no `shipmate
  unlock <env> --evict` for that environment.

### `shipmate unlock <env> --evict` is refused: `its chain of base branches needs more than 20 pages of pull requests`

The reply reads ``🔴 refused: no cell lock in `<env>` was released.``, with ``
could not tell whether #<h> is stacked on this pull request: its chain of base
branches needs more than 20 pages of pull requests. Commenting again refuses
the same way: retarget #<h> to <default branch>, or wait until it merges or
closes, after which the eviction is not blocked by it. `` fenced, one per such holder, after any
stacked holder's sentence pair.

- Cause: Walking `#<h>`'s base branches toward this pull request's head branch
  needs more than 20 pages of pull request listings: a very long chain, or
  branches with many pull requests.
- Effect: Nothing is released and no holder is told. The plan comment shows
  this in advance with `🔒 could not tell whether #<h> is stacked on this pull
  request (<reason>); the eviction is blocked by #<h>` and offers no `shipmate
  unlock <env> --evict` for that environment. The same refusal also names any
  holder whose read failed.
- Remedy: Retarget `#<h>` to the default branch, or wait until it merges or
  closes, after which the eviction is not blocked by it. Then comment the
  command again. A branch on
  the path whose pull request history alone needs more than 20 pages is an
  accepted limit ([`../CONTRACT.md`](../CONTRACT.md) §Comment-ops): shortening
  the chain does not help there.

### `shipmate unlock <env> --evict` failed: `could not tell whether #<h> is stacked on this pull request`

The reply reads ``🔴 failed: could not evict the cell locks in `<env>`. This
run's log has the error; comment again.``, with `` could not tell whether #<h>
is stacked on this pull request: <cause> `` fenced, one per such holder.

- Cause: The read of `#<h>`'s pull request, or of a pull request listing its
  walk needs, failed after its retries or answered malformed, so the command
  cannot tell whether evicting `#<h>` would overwrite a pull request stacked on
  this one. `<cause>` names the failure.
- Effect: Nothing is released and no holder is told.
- Remedy: Comment `shipmate unlock <env> --evict` again.

The same reply fencing `` SHIPMATE_HEAD_REF and SHIPMATE_DEFAULT_BRANCH must
name branches (got: '<head>', '<default>') `` means the pull request read
returned no head branch or the event named no default branch. It refuses
before any lock or pull request read, and releases nothing; comment again.

### `shipmate unlock <env> --evict` failed: `a holder's run may still apply`

The reply reads ``🔴 failed: could not evict the cell locks in `<env>`. This
run's log has the error; comment again.``, with `` no cell lock in <env> was
released: a holder's run may still apply, or the check could not tell. Wait for
each run below to end, then comment again. `` fenced, followed in the same fence
by every cause found, each after a space: ``#<h> has a live `<verb>` run: <url>``, `a live run whose title is not a
shipmate title may be a holder's: <url>` or
`could not list the live runs of shipmate.yml`. Past 4,000 characters the reply keeps the header and the causes that
fit, then `and <n> more line(s); the run log names every one`; the run log has
every cause.

- Cause: A run of the repository's `shipmate.yml` that the check counts as a
  holder's has not ended: an `apply` or `auto` run of `#<h>`, by anyone and
  in any environment (a run title names no environment), a `workflow_dispatch`
  run whose title is not a shipmate run title, which could be `#<h>`'s. Evicting under a live `apply` or `auto` run would let that
  run apply over this pull request's plan.
  A `could not` line means a read the check needs
  failed or answered malformed, or a listing ran past ten pages: 1,000 or more
  dispatched runs of `shipmate.yml` in the last 15 minutes, ended ones included,
  do that.
- Effect: Nothing is released and no holder is told.
- Remedy: Wait for each linked run to end, or cancel it if it should not
  apply, then comment `shipmate unlock <env> --evict` again; for a `could not`
  line, comment again, after 15 minutes when the log's warning says `runs past
  10 pages`. A run waiting on an environment's approval counts as
  live: approve or reject it.

The check reads the runs once, at the comment: a run dispatched in the last
few seconds, or a run older than 15 minutes that changes status between its
listings or that a page shift skips (another run leaving the listed status
between two page reads), may be missed.

### `could not map <sha> to the pull request that merged it (commits/<sha>/pulls listed <listed>, and none of the 100 most recently updated merged pull requests into <branch> has it as its merge commit); reading it as a push to <branch>`

The post-merge run's `detect` job warns this when neither read maps the merge
commit to the pull request that merged it. `<listed>` reads `none`, or the pull
requests the association lists, such as `#<n>, #<m>`; one of another repository
reads `<owner>/<repo>#<n>`.

- Cause: `commits/<sha>/pulls` lists no pull request that merged `<sha>`, and
  none of the 100 most recently updated merged pull requests into `<branch>`
  has it as its merge commit. For a merge, GitHub's commit→pull request
  association had not caught up after three reads, and the merge is older than
  those 100. A direct push warns the same way, including one by an actor the
  branch ruleset lets bypass it, of a commit an open or an earlier merged pull
  request contains: a listed pull request's apply checks describe more than, or
  other than, what the branch holds, so the run maps none of them.
- Effect: The run reads `<sha>` as a push to `<branch>`: it maps no pull
  request, reads no apply check, releases no cell lock and replies nowhere. A
  push that changed a managed stack refuses with ``post-merge refused:
  push <sha> changed <stack> / <env>, ..., and no pull request that merged it was
  found (the warning above names the lookup). Re-run this post-merge run to
  retry the lookup; if it again finds none, nothing was planned or applied for
  this push: open a pull request that changes these stacks.``;
  one that changed none is green, unless it changed
  [a path git quotes](#changed-paths-hold-a-double-quote-a-backslash-or-a-control-character).
- Remedy: For a merge commit, re-run the post-merge run once `gh api
  repos/<owner>/<repo>/commits/<sha>/pulls` lists the pull request. If it never
  does, or the commit was a direct push, follow
  [`post-merge refused: not applied before this merge`](#post-merge-refused-not-applied-before-this-merge)
  for the stacks the refusal names.

### `<sha> is the merge commit of more than one pull request (#<a>, #<b>), so the post-merge run cannot tell whose apply checks to read`

The post-merge run's `detect` job refuses with, on one line, `` <sha> is the
merge commit of more than one pull request (#<a>, #<b>), so the post-merge run
cannot tell whose apply checks to read; a re-run reads the same. Open a pull
request that changes the stacks whose apply checks are pending on their heads,
comment shipmate unlock <env> --evict on it for each environment, then apply it
``.

- Cause: GitHub records each listed pull request as merged with `<sha>` as its
  merge commit, so the run cannot tell whose apply checks to read. A re-run
  reads the same answer.
- Effect: The post-merge run fails at `detect`, writes no gate, releases no
  cell lock and replies nowhere. The apply checks on the listed pull requests'
  heads stay as they were.
- Remedy: Wait for the refused run to end. Open a pull request that changes
  every stack whose `shipmate / apply / <env> / <stack>` check is not done on a
  listed pull request's head, then follow steps 2 to 4 of
  [`post-merge refused: not applied before this merge`](#post-merge-refused-not-applied-before-this-merge),
  for each environment those checks name.

### `could not read which pull request merged <sha>: <cause>; the post-merge run reads no apply check`

The post-merge run's `detect` job refuses with `` could not read which pull
request merged <sha>: <cause>; the post-merge run reads no apply check. Re-run
the post-merge run; a transient read succeeds `` or, for an association entry,
an object, with no base repository, `` could not read which pull request
merged <sha>: commits/<sha>/pulls lists #<n> with no base repository; the post-merge
run reads no apply check. A re-run reads the same listing unless GitHub changes
it: open a new pull request that changes the stacks <sha> changed and apply it
before merging it ``.

- Cause: `<cause>` names the read that failed or answered malformed: the read
  of the candidates the association lists (`could not read the merge state of
  pull request(s) #<a>, #<b> (<cause>)`), the read of the 100 most recently
  updated merged pull requests into the branch (`could not read the merged pull
  requests into <branch> (<cause>)`), an association answer that is not a list
  (`commits/<sha>/pulls did not answer a list`), an association entry that is
  not an object (`commits/<sha>/pulls lists entry <i>, which is not an object`),
  or an association entry, an object, with no base repository
  (`commits/<sha>/pulls lists #<n> with no base repository`, or `entry <i>` for
  an entry with no integer number). `#<n>` is what the listing
  names, not a confirmed merge. The inner cause is a failed call, an `errors` answer, or a missing pull request.
- Effect: The post-merge run fails at `detect`, writes no gate, releases no
  cell lock and replies nowhere. The merged head's apply checks stay as they
  were.
- Remedy:
  - For an entry, an object, with no base repository, a re-run reads the same listing
    unless GitHub changes it. Find which pull request merged `<sha>` (its
    page, or `gh api repos/<owner>/<repo>/commits/<sha>/pulls` once GitHub
    lists it). Then recover as
    [`post-merge refused: not applied before this merge`](#post-merge-refused-not-applied-before-this-merge)
    says: a new pull request that changes the stacks `<sha>` changed, applied
    before it merges. Apply by hand only a stack no new plan can cover, in this
    order:

    1. Before applying, do step 1 of
       [Return an in-progress apply check by hand](#return-an-in-progress-apply-check-by-hand):
       wait until no shipmate run of the repository is unfinished, and pause
       merges and pushes to the default branch and pull request pushes,
       comments and re-runs, by people and by automation such as Dependabot,
       until the checks below are completed.
    2. Apply by hand, outside shipmate, each stack `<sha>` changed that no new
       plan can cover, and confirm from each stack's state that the change is
       applied and that the state holds it.
    3. Once you have confirmed which pull request merged `<sha>`, list the runs
       again as step 1 says, then complete the pending apply check of each
       stack and environment you confirmed in step 2, and no other, with the
       shipmate App's token, as steps 3 and 4 of that section do
       (`-f status=completed -f conclusion=success`).
    4. Resume merges, pushes, comments and re-runs.

    Once you know which pull request merged `<sha>`, its cell locks stay: this
    run released none. Release them as
    [`post-merge refused: not applied before this merge`](#post-merge-refused-not-applied-before-this-merge)
    says: `shipmate unlock <env> --evict` from a pull request that changes the
    cell and still has to apply it, or by hand for a cell no new plan can
    release.
  - For every other cause: Re-run the post-merge run; a transient read
    succeeds. When the same cause repeats on a re-run, follow the remedy of
    §`<sha> is the merge commit of more than one pull request ...` above.

### post-merge refused: not applied before this merge

The post-merge run's `detect` names every cell the merge left unapplied: each
changed cell with no apply check, and each App apply check on the merged head
that is not done, including checks of stacks the merge did not change and of
cells planned behind the base. The run applies nothing, writes no gate, and
replies on the merged pull request. A lock release that lists the merged
head's apply checks and whose deletes are confirmed keeps only the merged pull
request's locks on cells whose apply check there is still pending (not done),
so a listed cell with no apply check keeps no lock. A release whose check
listing fails sends no delete and fails `summary`; a delete it cannot confirm
fails `summary` too; a re-run reconciles the refs that remain
([The post-merge run's `summary` failed releasing cell locks](#the-post-merge-runs-summary-failed-releasing-cell-locks)).

1. Open a pull request from the default branch that changes every listed stack
   (any edit `terramate list --changed` marks, such as a comment line).
2. Wait for any other pull request holding a lock on a listed cell to merge or
   close, and for its apply and auto runs to end.
3. Once the new pull request has planned, comment `shipmate unlock <env>
   --evict` on it, with write access, for each environment the message names.
4. Apply it (`shipmate apply`, and `shipmate apply <env>` for a `targeted`
   environment), then merge it.

Release a listed cell's lock by hand only when no new plan can release it:

- the new pull request's plan finds no change for the cell (someone applied it
  outside shipmate), so its apply check completes at once and step 3 has no
  pending cell to release; or
- the stack no longer exists, or no longer carries that environment's tag, so
  no pull request can plan the cell.

1. Wait until every apply and auto run of the merged pull request has
   completed: a queued run, or one waiting for an environment approval, can
   still apply. When any of its cells may have run its apply and its state is
   not confirmed, follow
   [`The apply step ran and its state is not confirmed`](#the-apply-step-ran-and-its-state-is-not-confirmed)
   first.
2. Check the state:
   - No change found: confirm from the stack's state that the merged change is
     applied.
   - Stack deleted or untagged: confirm the stack's state for that environment
     reflects what the merge meant: its resources destroyed, or kept on
     purpose.
3. Compute the lock ref: `refs/shipmate/locks/<env>/<key>`, where `<key>` is
   the SHA-256 of the stack path. Run `read -r stack`, paste the path and press
   Enter, then `printf '%s' "$stack" | sha256sum | cut -d' ' -f1`.
4. Read its holder: `git fetch origin <ref>`, then `oid=$(git rev-parse
   FETCH_HEAD)` and `git log -1 --format=%B "$oid"`, which prints the lock
   record; continue only when its `pr` is the merged pull request.
5. Delete exactly that lock from a clone, with write access:
   `git push origin --force-with-lease=<ref>:"$oid" :<ref>`, with the same
   `$oid` step 4 read. Git refuses the delete when the ref changed since step 4
   (another pull request took the lock); start again from step 4.

### The encryption key is missing: `SHIPMATE_ENCRYPTION_KEY is not set or is empty`

The cell received no encryption key. It encrypts every plan artifact, so a plan
cell refuses at `Require the encryption key`, before it initializes the stack,
and an apply cell at `Decrypt reviewed plan artifact`
([`../CONTRACT.md`](../CONTRACT.md) §Plan artifact encryption). A drift cell does
not read the key.

Set `SHIPMATE_ENCRYPTION_KEY` as a repository or organization secret, or as the
same value on both `<env>-plan` and `<env>-apply`, and map it by name in the
`secrets:` block of `shipmate.yml`'s `shipmate` job. A secret on
`shipmate-engine` or on one half of a split environment alone reaches the wrong
cells ([`../CONTRACT.md`](../CONTRACT.md) §Plan artifact encryption lists each placement).

### `it configures no backend`

A plan, apply or drift cell refused the stack's backend at
`Initialize the stack`, before it planned or applied anything. The error is
`<stack>: <reason>`, and on a plan the comment shows it under the cell's line.
`CONTRACT.md` §State backend lists the backends shipmate accepts.

| Reason | Cause |
| --- | --- |
| `it configures no backend, so OpenTofu keeps its state on the runner, where it is lost.` | The stack has no `backend` block, which means the local backend. |
| `its backend is "local", which keeps the state on the runner, where it is lost.` | The stack configures the local backend. |
| `its backend is "inmem", which loses the state when OpenTofu exits.` | The stack configures the in-memory backend. |
| `its backend type "<type>" is not one shipmate supports.` | The type is not on the accepted list. |
| `its init record is not an object, so shipmate cannot tell which backend it uses.` | The record is JSON but not an object. |
| `its init record names no backend type, so shipmate cannot tell which backend it uses.` | The record has no backend type shipmate can read. |
| `its init record cannot be opened, so shipmate cannot tell which backend it uses.` | The file exists but reading it failed. |
| `its init record is not JSON, so shipmate cannot tell which backend it uses.` | The file does not parse as JSON. |

The init record is `terraform.tfstate` under `TF_DATA_DIR` (`.terraform` when
unset) in the stack. For the last four, find what else writes that file.

For the first four, do one of these in a pull request:

- Configure a remote backend, such as `s3` ([`aws.md`](aws.md) §S3 backend),
  `gcs` ([`gcp.md`](gcp.md) §State in a gcs backend) or `azurerm`
  ([`azure.md`](azure.md) §State in an azurerm backend).
- Replace the stack's `env/*` tags with `shipmate/local`. shipmate then does not
  run the stack.

### `reviewed plan artifact ... could not be downloaded`

An apply cell refused at `Download reviewed plan artifact (fail-safe if missing)`, before any apply
step: `the reviewed plan artifact '<artifact>' of plan run <run> could not be
downloaded after <n> attempt(s): <gh text>. The reviewed plan is kept: <remedy>.`
Nothing was applied. `<gh text>` is `gh run download`'s error with the query of
each URL removed, since a storage URL is signed there. gh's first `HTTP <status>`
decides, read from its own line: the cell retries `HTTP 429`, an `HTTP 403` whose
line says `API rate limit exceeded`, `API rate limit already exceeded` or
`exceeded a secondary rate limit`, and any HTTP 5xx, and refuses at once on any
other 4xx, whatever its body says. An error with no HTTP status is retried when it
matches the engine's transient patterns (for example `Something went wrong`, a
network timeout, or a refused or dropped connection) or names one of those rate
limits. Retries last up to 8 minutes from the first attempt. An attempt with more
than 4 minutes left stops 2 minutes early, so a stalled download ends `timed out
after <n> s` and is retried once; a later one may run to the deadline. Any other
error refuses at once. The reviewed plan stays in its plan run, so
`<remedy>` names the path that started the apply:

| Path | `<remedy>` |
| --- | --- |
| `auto` apply | ``comment `shipmate apply` `` |
| comment apply | ``comment the same `shipmate apply` command`` |

Act on `<gh text>`:

- **An HTTP 5xx, a timeout or a rate limit that outlasted the retries.** GitHub's
  artifact storage was unavailable. Wait, then follow `<remedy>`.
- **`HTTP 404` from the artifact listing.** GitHub answers 404 for a run the
  token cannot read, so it does not prove the plan run is gone. Check that plan
  run `<run>` exists in this repository, then follow `<remedy>`.
- **`gh exited <code> with no message`, or any other text.** Read the text;
  follow `<remedy>` once its cause is fixed.

When the step fails without a refusal, for example on an unexpected error in the
download script such as a file move failing, the cell's
blocked reason reads `the reviewed plan could not be downloaded; see the job log.
The reviewed plan is kept: <remedy>` wherever that cell's result is published, and
the job log holds the cause. A
cancelled step shows the generic earlier-step reason instead.

### `reviewed plan artifact ... does not hold the files a plan uploads`, or `... which this checkout already has`

An apply cell downloaded its reviewed plan artifact and refused at `Download
reviewed plan artifact (fail-safe if missing)`, before moving any file into the
checkout. Nothing was applied. A repeat downloads the same artifact, so each
refusal names a re-plan:

- `the reviewed plan artifact '<artifact>' of plan run <run> does not hold the
  files a plan uploads. Re-plan (comment shipmate plan or push), or after the
  merge open a new pull request touching the stack.` The artifact does not hold
  exactly `<stack>/stack.otplan`, `fingerprint.txt` and `planned-head.txt` as
  regular files.
- `the reviewed plan artifact '<artifact>' holds <path>, which this checkout
  already has. Remove <path> from the branch, then re-plan (comment shipmate plan
  or push), or after the merge open a new pull request that removes it and touches
  the stack.` A plan file would replace a path of the checkout, or pass through a
  symlink or a non-directory in it, which `<path>` then names. The plan artifact comes from a job that ran pull-request code,
  so it never overwrites checkout files.

### `reviewed plan artifact ... is missing or expired`

An apply cell refused at `Download reviewed plan artifact (fail-safe if missing)`, before any apply
step: `the reviewed plan artifact '<artifact>' of plan run <run> is missing or
expired (<gh text>). Re-plan (comment shipmate plan or push), or after the merge
open a new pull request touching the stack.` Nothing was applied. gh reported
that plan run `<run>` holds no unexpired artifact of that name
(`no artifact matches any of the names or patterns provided` or `no valid
artifacts found to download` as a line of a text with no `HTTP <status>`), or the
artifact API's archive download answered `HTTP 410` (the request URL that ends
gh's status line is `/repos/<owner>/<repo>/actions/artifacts/<id>/zip`, under
`/api/v3` on GitHub Enterprise Server, on `api.github.com` or the host of
`GITHUB_API_URL`): the artifact expired under the repository's
artifact retention, or was deleted. No repeat of the apply can find it. Re-plan
(comment `shipmate plan` or push on an open pull request), or after the merge
open a new pull request touching the stack.

### `plan artifact ... failed authentication`

An apply cell refused its reviewed plan at `Decrypt reviewed plan artifact`,
before openssl or any apply step read it, and its `shipmate / apply / <env> / <stack>`
check stays pending. The tag the plan cell wrote does not verify under the
apply side's encryption key. The engine cannot tell the causes apart:

- **The encryption key was rotated after the plan.** Re-plan.
- **The plan and apply sides read different values**, for example different
  `SHIPMATE_ENCRYPTION_KEY` secrets on `<env>-plan` and `<env>-apply`. A
  re-plan alone fails the same way. Make the two equal, then re-plan.
- **The artifact is corrupt, truncated or altered.** Re-plan; a re-run
  downloads the same artifact.

Re-plan (comment `shipmate plan` or push on an open pull request), or after the
merge open a new pull request touching the stack.

### `plan artifact ... cannot be read`

The apply cell could not open its reviewed plan artifact; the error at
the end of the message says why. Nothing was applied.

The runner's disk failed: the refusal comes before any apply step, so comment
the same apply command again (after an automatic apply, `shipmate apply`,
which can also apply other environments' pending cells). A
self-hosted runner needs its disk fixed first. Do not re-run the job: an apply is
never re-run.

### `plan artifact ... could not be decrypted: openssl or the disk failed on the runner`

openssl or the disk failed on the apply runner, not the artifact; any openssl
error is printed above the refusal. Nothing was applied. A re-plan does not
help, because the decrypt runs on the apply runner: the apply fails again until
that runner is fixed or a new apply lands on a working one. Fix a self-hosted
runner's openssl or disk, for example an openssl without `-pbkdf2` or `-iter`,
or a full disk. Then comment the same apply command again
(after an automatic apply, `shipmate apply`,
which can also apply other environments' pending cells); on a hosted runner the new job clears a transient disk
failure. Do not re-run the job: an apply is never re-run.

### `... could not be encrypted: openssl or the disk failed on the runner`

openssl or the disk failed on the runner; any openssl error is printed above
the refusal. A plan cell encrypts its plan before upload, so nothing was uploaded
or applied. Re-plan once the runner works; a transient hosted-runner disk
failure clears on its own, and a self-hosted runner needs its openssl or disk
fixed.

### `reaches pull-request code in this apply job`

A cell's `apply` job refused at its first step,
`Refuse an apply job that holds the App key`, because a secret named
`SHIPMATE_APP_PRIVATE_KEY` reached it: from the environment it binds
(`<env>-apply`, or the bare `<env>` under `split: false`), or from a
repository or organization secret, which every wave passes to the cell. A
repository- or organization-scoped key makes every `apply` refuse. The step
ran before any pull-request code, printed no value, and applied nothing.
Delete the secret where it is:
`gh secret delete SHIPMATE_APP_PRIVATE_KEY --env <binding> --repo <owner>/<repo>`,
or without `--env` for a repository secret, or with `--org <org>` for an
organization secret. Keep the key only on `shipmate-engine`
(`docs/github-app.md` §5–6), then comment the same apply command again (after an
automatic apply, `shipmate apply`, which can also apply other environments' pending
cells).

### The apply step ran and its state is not confirmed

A cell's apply may have run, and nothing confirms that the backend holds the
state it left. What the apply created can exist at the provider without the
state recording it, and another apply can then create it again.

The cell's apply check is held: `in_progress`, titled `State not confirmed`. The
apply comment names the cell under `state not confirmed:` and links its `save`
job's log. The hold stops an apply of its own head, and that head's post-merge
run. It does not stop an apply of a later head or of another pull request. After
14 days GitHub marks the check `stale`, and nothing holds the cell once it is
re-planned.

The `save` job's step `Confirm the cell's state` names the cause:

| The error starts | What happened | What the state holds |
| --- | --- | --- |
| `OpenTofu could not write the state` | The backend refused the write. The new state was in a file on the runner, which shipmate does not keep. When OpenTofu could not write that file either, it printed the state in the job log (step 3). | The state from before the apply, or a part of what the apply changed |
| `the apply was cancelled while it ran` | The run was cancelled, the job reached its time limit, or OpenTofu was interrupted twice and exited without waiting for its state write (`Error: operation canceled`). | All, a part or none of what the apply changed |
| `the apply job's state output reads ''` | The `apply` job lost its runner. Or OpenTofu crashed or was killed: the `apply` job then fails with `the apply failed and its output holds no OpenTofu error`. Or GitHub dropped the output because it contains a secret's value, such as `ended` (unprobed): every apply is then held until that secret or masked value changes. | All, a part or none of what the apply changed |
| `run attempts <n> of this cell may have applied without a confirmed state` | An earlier attempt of the run was held. | As that attempt's error says |
| `the run's job listing failed or does not list this job` | GitHub did not answer, so how the apply ended is not known. | All, a part or none of what the apply changed |
| no error: the step did not run or did not end | The `save` job was cancelled, lost its runner, or was rejected by `shipmate-engine`'s branch policy or protection rules. | All of it when the `apply` job succeeded, else not known |

The steps are the same for every cause:

1. Never re-run the job or its workflow run. Until step 6, apply and merge no plan
   of this stack in this environment, on any pull request. The stack's other
   environments are not affected.
2. For every held cell of the run, copy each `Creation complete ... [id=...]` and
   `Destruction complete` line from the `Apply the cell` step of its `apply` job's
   log. A missing line proves
   nothing: an interrupted apply can create a resource before OpenTofu logs it.
3. Look in that log for a line that holds `"serial":` and `"lineage":`. OpenTofu
   printed the state there, because it could not write the file on the runner
   either. The log is then a secret. Delete the logs of all the run's jobs with
   `gh api -X DELETE repos/<owner>/<repo>/actions/runs/<run id>/logs`, and rotate
   every secret the state held.
4. Comment `shipmate unlock <env>`. It releases the state lock the apply left, or
   replies that there is none (§A state lock is held).
5. Re-plan: comment `shipmate plan`, or after the merge open a pull request that
   changes the stack. In an `apply_mode: auto` environment, open that pull request
   as a draft, and convert an open one to a draft before you push to it: its
   autoplan would otherwise apply before you compared. A draft's autoplan plans
   nothing, so comment `shipmate plan` on a draft. Compare every create in the
   plan with the provider (the cloud console or API) and with the lines of step 2,
   the new object of a replace included:
   - The plan shows no change: the state holds what the apply did.
   - The object does not exist: the plan is right to create it.
   - The object exists: adopt it, as below, and compare the new plan again.
   - You cannot tell: do not apply the plan.
6. Apply the plan you compared. Comment the original apply command, its environment
   included; after an automatic apply, comment `shipmate apply`, which can also apply
   other environments' pending cells.
   - It is on a new head or a new pull request. In an `apply_mode: auto`
     environment, mark a draft ready only once the comparison is settled: that
     plans again and applies. Elsewhere, mark a draft ready, wait for the plan,
     then comment the command.
   - It is on the held head: first return the held check to `queued` as in
     [Return an in-progress apply check by hand](#return-an-in-progress-apply-check-by-hand).
     The command then applies the newest plan.
   - It shows no change: nothing is left to apply, and the re-plan's own check is
     done.

   A merged head's held check stays open. Recover that cell as
   [`post-merge refused: not applied before this merge`](#post-merge-refused-not-applied-before-this-merge)
   says.

To adopt an object, use the case that fits what the plan shows:

- **A create.** Add an `import` block with the object's id to the pull request.
  Its plan shows `1 to import`.

  ```hcl
  import {
    to = random_id.new[0]
    id = "<id>"
  }
  ```

- **A replace or a destroy.** The state still holds the old instance, and an
  `import` to an address the state holds is ignored without an error: the plan
  still replaces it. Use two pull requests, each planned and applied through
  shipmate like any change:
  1. The first deletes the resource block and adds a `removed` block. Its plan
     shows the resource as `to forget`.

     ```hcl
     removed {
       from = random_id.x
       lifecycle {
         destroy = false
       }
     }
     ```

  2. The second restores the resource block and adds an `import` block for
     every instance of that resource: `removed` forgets every instance of a
     `count` or `for_each` resource, and OpenTofu 1.12 accepts no instance key
     in `removed.from`. The surviving instances' ids are on the re-plan's
     `Refreshing state... [id=...]` lines.

  One plan cannot do both: a `moved` block to another address plus `removed`
  and `import` refuses with `Error: Moved object still exists`. A resource the
  apply only destroyed has nothing to import, and the re-plan plans its destroy
  again. Whether a real provider's refresh drops the deleted object from that
  plan is unprobed; where it does not, a `removed` block with `destroy = false`
  forgets it.
- **A resource whose provider does not implement import.** It cannot be adopted:
  `random_pet` refuses with `Error: Resource Import Not Implemented`. Applying
  the re-plan creates it again. That is harmless for a `random_pet` that nothing
  depends on, and a duplicate or a collision for a real one.

A provider can import fewer attributes than it wrote and then plan a replace:
`terraform_data` does not import `triggers_replace`, and `random_id` does not
import `keepers`. The import id a resource type takes is the one its provider's
documentation names, which may differ from the `id` in the log. Once applied,
delete the `import` and `removed` blocks in a later pull request.

### `could not install python3-yaml`, or `the engine needs PyYAML`

The engine's scripts parse YAML with PyYAML, through the runner's `python3`.
Before the first step that parses YAML, the engine's `python-yaml` action
checks that `python3` imports it. When it does not, the action installs
`python3-yaml` with `sudo -n apt-get`. When that install does not take, the
step warns and the job continues:

> could not install python3-yaml on this runner; the steps that read YAML report it.

The script that needs the parser then refuses with:

> the engine needs PyYAML for python3 and this runner has none. Install python3-yaml (Debian or Ubuntu) or PyYAML >= 6 for this runner's python3; CONTRACT.md section Runner prerequisites lists it.

On a plan, the gate's description is `detect failed: ` followed by the start
of this refusal, cut to the 140 characters a commit status holds.
`shipmate doctor` prints it once as a notice and skips its probes that parse
YAML.

The install needs a Debian or Ubuntu runner with passwordless `sudo`. Fix:

- A self-hosted runner without passwordless `sudo`, or not on Debian or
  Ubuntu: preinstall PyYAML 6 or later for the image's `python3` (the
  `python3-yaml` package on Debian or Ubuntu).
- A runner with passwordless `sudo` on Debian or Ubuntu: the step log shows
  `apt-get`'s own error. A package-mirror outage clears on a re-run of the
  failed job.

### `VERSIONS` is refused

The `Resolve versions` step in `actions/setup` fails with one of these, naming the
engine's `VERSIONS` path:

- `<path> does not exist: it carries the terramate and tofu versions this release pins.`
- `<path> holds no <key>= line; restore it.`
- `<path> line <key>=<value> is malformed; a version is written X.Y.Z.`

The file is the engine's, not the repository's, so this happens only on an engine
commit that broke it. Pin a released engine commit. The step's `tools` refusals are
the ones listed under §`.github/shipmate-config.yml` is rejected.

Only a detect job reads `VERSIONS` and the table: it calls `setup` with
`resolve: "true"` and outputs the pair as `tools`, and each of its cells passes
that output as `versions` and installs it. The step refuses its inputs before
any download with one of these:

- `setup was given both resolve: "true" and versions; …`
- `setup was given neither resolve: "true" nor versions. …`: a cell's detect
  job wrote no `tools` output.
- `setup's versions input is <value>; it must be the detect job's tools output, a JSON object of terramate and tofu to X.Y.Z versions.`

Each is an engine wiring fault. Pin a released engine commit.

### `Terramate checksum verification failed` or `OpenTofu checksum verification failed`

The `Verify Terramate checksums` or `Verify OpenTofu checksums` step in
`actions/setup` failed, before anything was installed. Each verifies the
release's checksum file against a signer key committed in the engine
([`../CONTRACT.md`](../CONTRACT.md) §Runner prerequisites). Every annotation
starts `Terramate <version>: ` or `OpenTofu <version>: ` and ends with the cause.
`<base>` is the release's download URL, `<sums>` OpenTofu's `tofu_<version>_SHA256SUMS`,
and `<answering-url>` the URL that answered after redirects, its query removed.
The verify and install steps also write the annotation, its lines joined into
one, as `setup`'s `refusal` output. Only the `detect` jobs of `plan.yml` and
`apply-run.yml` read it: plan's into the gate description, apply's into the apply
result comment. A failure in any other job, a cell included, shows only in that
job's log.

| Annotation ends with | Cause and remedy |
|---|---|
| `<tool> is not installed on the runner.` | The runner lacks `curl`, `openssl`, `base64` or `sha256sum`, which every verify and install step checks, or `gpg` or `gpgconf`, which the OpenTofu step also checks. Install it on the runner image. |
| "curl exited 2 on an option it does not know; shipmate needs curl 7.71 or later (CONTRACT.md §Runner prerequisites)." | The runner's curl is older than 7.71 and rejects `--retry-all-errors`. A re-run cannot help: upgrade curl on the runner image. |
| `<base>/<file> answered HTTP <code> from <answering-url> (curl exit <rc>).` | `404`: no release of that version exists; check `tools` in `.github/shipmate-config.yml` on the default branch. Plan `detect` refuses such a version in the pull request that sets it, so here that pull request merged despite the refusal, or upstream removed the release. For Terramate, every job fails, the plan of the pull request that fixes `tools` included, so that pull request cannot pass the gate either: disable the gate rule until it merges, or merge it through a bypass actor. For OpenTofu, only the cells and a post-merge run's `warm` job fail, because `detect` installs no OpenTofu: a pull request that plans cells fails, and the pull request that fixes `tools` and changes no stack passes. `warm` is a degrade job whose failure fails no run (CONTRACT.md §Terramate safeguards, "Lock files and the provider cache"). Any other `<code>` is the failed download's own status, `000` meaning no response arrived: re-run the failed job. |
| `<base>/checksums.txt.sig is not base64.` | The signature download is not a signature, such as an HTML page a proxy or rate limit served with HTTP 200. Re-run the failed job. |
| `the signature on checksums.txt did not verify against the committed Terramate key (openssl exit <rc>).` | The checksum file is not the one Terramate signed, or a key other than the committed one signed it. |
| "mktemp could not create a gpg keyring directory." | The runner could not create a temporary directory. Re-run the failed job. |
| "gpg could not import the committed OpenTofu key." | `keys/opentofu.asc` in the pinned engine commit is not a key `gpg` reads. Pin a released engine commit. |
| `the signature on <sums> did not verify against the committed OpenTofu key (gpg exit <rc>).` | The checksum file is not the one OpenTofu signed, the signature download is not a signature, or a key other than the committed one signed it. The step log carries `gpg`'s own reason. |
| `<sums> is signed by <fingerprint>, not the OpenTofu signer E3E6E43D84CB852EADB0051D0C0AF313E5FD9F80.` | The signature verified, but its primary key fingerprint is not the pinned one (`no key` when `gpg` reported none). Only the committed key is imported, so `keys/opentofu.asc` in the pinned engine commit holds another key. Pin a released engine commit. |
| `checksums.txt has no line for <asset>.` or `<sums> has no line for <asset>.` | The signed file lists no Linux `x86_64`/`amd64` or `arm64` asset for that release. Choose another version. |
| `a command exited <rc> under "<title>"; the step log names it.` | A command the step runs failed without a cause of its own, such as `mkdir` or `rm` on a full or read-only disk. The step log shows the command's error. Re-run the failed job. |

A signature that does not verify on a genuine release, every time, means upstream
changed its signer. Every install of a release the new key signs fails until an
engine release ships that key (`docs/releasing.md` §Rotate a signer key). Pin an
older version in `tools` until then, one the committed key signed. Do not install
the tool by hand.

### `the pull request head's .github/shipmate-config.yml:` refusals

Plan `detect` checks the pull request's own `.github/shipmate-config.yml`
before merge, in the `build-matrix` action: it applies every check `setup`
applies to the default branch's copy, then checks `tools`. The head resolves each tool as `setup` would after the
merge: its `tools` entry, else the engine's `VERSIONS` pin. Every tool whose
version differs from the default branch's has its release's checksum file and
signature downloaded and verified. Nothing is installed or run. Each refusal
of the head's file starts "the pull request head's .github/shipmate-config.yml: ",
so it never reads like the default branch's refusal from `setup`. Fix the file on
the pull request's branch and push. `setup` checks only the parse
(`env-config.load_config`) and `tools`, so the rest of the head's table, such as
its environments, `needs` and identities, is not checked before merge: plan
`detect` reads those from the default branch.

| Annotation continues with | Cause and remedy |
|---|---|
| a `tools` refusal, such as `tools.<tool> is …, below <floor>, …` | The head's `tools` is invalid; the table under §`.github/shipmate-config.yml` is rejected gives each one's remedy. Nothing was downloaded. |
| "the path is a directory, or it or a parent directory is a symlink. Make it a regular file in the checkout, or remove it." | The head has a directory at that path, or the path resolves through a symlink, at the file or at `.github`. A symlink refuses even when it points at a file, so the read never leaves the checkout. A head with no file resolves to the pins. |
| `could not be read: <error>` | The file exists but the runner could not read it, or it is not UTF-8. `<error>` is the system's or the decoder's message. |
| `is not valid YAML: <problem> (line <L>, column <C>)` or `must hold a mapping at the top level, got <type>` | The head's file does not parse. |
| any other refusal of the file, such as "layout must be a string, got list." | The head's file fails a check `setup` applies to the default branch's copy before reading its `tools`; the table under §`.github/shipmate-config.yml` is rejected gives each one's remedy. |
| `Terramate <version>: ` or `OpenTofu <version>: ` then a reason from §`Terramate checksum verification failed` or `OpenTofu checksum verification failed` | The head's version's release did not verify. A 404 ends `no <tool> <version> release publishes <file>; set tools.<key> to a released version.`: that version was never released. |

A failure inside one tool's turn of `Verify changed tools` carries the head
prefix and that tool's label, such as `OpenTofu <version>: gpg is not installed
on the runner.`, and the row above applies. A command that fails before the turn
has read its version gives `OpenTofu: ` or `Terramate: ` with no version, then
`a command exited <rc> under "<title>"; the step log names it.`.

These carry no head prefix and are engine wiring or runner faults:

- `build-matrix's tools input is …`: the plan workflow did not pass `setup`'s
  `tools` output to `build-matrix`. Pin a released engine commit.
- `<tool> is not installed on the runner.`: the runner lacks `curl`, `openssl`,
  `base64`, `sha256sum` or `jq`. Install it on the runner image.
- `build-matrix wrote verify=<value>, which does not map terramate or tofu, or both,
  to an X.Y.Z version.`: the `Verify changed tools` step got no tool, or a
  version that is not X.Y.Z, from `Compute plan matrix`. Pin a released engine
  commit.
- `a command exited <rc> under "<title>"; the step log names it.`: a command
  the step runs before either tool's turn failed without a cause of its own. The
  step log shows the command's error. Re-run the failed job.

### `Terramate install failed` or `OpenTofu install failed`

The `Install Terramate` or `Install OpenTofu` step in `actions/setup` failed.
Every annotation starts `Terramate <version> did not install:` or
`OpenTofu <version> did not install:` and ends with the cause. `<sums>` is the signed
checksum file: Terramate's `checksums.txt`, OpenTofu's `tofu_<version>_SHA256SUMS`,
and `<answering-url>` the URL that answered after redirects, its query removed.
The step also writes the annotation as `setup`'s `refusal` output.

| Annotation ends with | Cause and remedy |
|---|---|
| `<tool> is not installed on the runner.`, `curl exited 2 on an option it does not know; …` or `a command exited <rc> under "<title>"; the step log names it.` | As in §`Terramate checksum verification failed` or `OpenTofu checksum verification failed`. |
| `the signed <sums> yields no sha256 for <asset>; shipmate installs on Linux x86_64 and arm64.` | The runner's OS or architecture has no digest in the signed file, so nothing was downloaded. Run the job on a Linux `x86_64` or `arm64` runner. |
| `<url> answered HTTP 404 from <answering-url> (curl exit <rc>); check the signed <sums> and the runner's OS and architecture.` | No release asset exists for that version, OS and architecture. A re-run cannot help. |
| `<url> answered HTTP <code> from <answering-url> (curl exit <rc>); re-run the failed job.` | The download failed. `<code>` is the failed download's own status; `000` means no response arrived. Re-run the failed job. |
| `sha256sum printed no digest for <archive>.` | `sha256sum` could not read the archive the step just downloaded (a disk or permission fault on the runner). A restored archive it cannot read is downloaded again instead (§`Tool cache entry failed verification`). Re-run the job. |
| `<url> has sha256 <got>, not the <want> the signed <sums> names; the release asset differs from the signed one.` | The downloaded archive is not the one upstream signed. A re-run downloads the same asset: report it, and do not install it by hand. |
| `tar could not extract terramate from <url>.` or `python3 could not extract OpenTofu from <url>.` | The downloaded archive did not unpack. |
| "could not make the OpenTofu binary executable." | `chmod` failed on the unpacked binary under `RUNNER_TEMP`. |
| `the binary from <url> failed to run terramate --version.` or `the OpenTofu binary from <url> failed its version check.` | The unpacked binary did not run. |
| `<url> delivered version <got>; check the signed checksums.txt and the release asset.` or `<url> delivered <got>; check the signed <sums> and the release asset.` | The binary reports another version than the one requested. |

Setup downloads six files with curl, three per tool: the checksum file, its
signature and the archive, each only when the tool cache did not supply it.
curl retries
each after a network error, a 408, 429, 500, 502, 503 or 504 response, or a transfer below 1 KiB/s
for 30 seconds, with waits that double from 1 second or follow the server's
`Retry-After`, and gives up at once when a `Retry-After` wait would pass the limit.
It starts no new retry once 120 seconds have passed. Each attempt stops after 600
seconds, the time the largest archive, about 80 MB, takes at 133 KB/s, so one file
can take about 12 minutes before the step fails. A 403 or 404 is not retried. A
step that still fails after retries met a longer outage: re-run the job. The
failure line names both the requested URL and the URL that answered: GitHub
redirects a release download to another host, and an outage or a proxy there
shows as that host.

### `Tool cache entry failed verification`

A release file `setup` restored from the tool cache failed the check a download
gets, or is missing, unreadable, a symlink or not a regular file: the checksum file or its signature in
a `Verify Terramate checksums` or `Verify OpenTofu checksums` step, the archive
in an `Install Terramate` or `Install OpenTofu` step. The step deletes its
files, downloads them again and verifies them; the job goes on when that fresh
copy passes, and fails with the step's own annotation when it does not. The warning
gives the reason the restored files failed, then `Downloading <files> again.
Every job repeats this download until the entry is deleted: gh cache
delete <key> --repo <owner>/<repo>`, where `<files>` names the checksum file and its
signature, or the archive. A restored release directory that is a symlink or not
a directory is removed before the step reads it, so its files download again and
the warning names the first of them. The entry is corrupt, stale or was altered
([`../CONTRACT.md`](../CONTRACT.md) §Runner prerequisites).

1. Run the `gh cache delete` command the warning prints. The key starts
   `shipmate-tools-v2-`.
2. Re-run the job only if it failed. The next post-merge run or drift run saves
   a fresh entry.

### `Failed to install provider`: `existing cached package ... does not match the content of the downloaded package`

`tofu init` refused a provider package restored from the provider cache: its
content does not match the hash in the stack's `.terraform.lock.hcl`. The
cache entry is corrupt or was altered. Every cell whose lock file names the
same provider versions fails the same way until those versions change or the
entry is deleted
([`../CONTRACT.md`](../CONTRACT.md) §Terramate safeguards, "Lock files and the
provider cache").

This failure also carries the cell's `OpenTofu's init failed after restoring
provider cache entry <key>` annotation when the restore hit. Any failed init
that OpenTofu itself reports carries its first error as an annotation, naming
the cause: the backend, credentials or the configuration.

1. Read the key from the cell's error annotation, `OpenTofu's init failed
   after restoring provider cache entry <key>`, or from the line
   `Cache restored from key: <key>` in its `Initialize the stack` step log.
   It starts `tofu-providers-v2-`.
2. Delete the entry: `gh cache delete <key> --repo <owner>/<repo>`.
3. Re-run the failed jobs. The cells download their providers, and the next
   drift cell or post-merge run `warm` leg saves a fresh entry.

### `Provider cache entry not saved`

A post-merge run's `warm` leg attempted to save the provider cache entry it
names, and two exact-key lookups after the attempt found none. The run and the gate are
unaffected; cells whose lock the entry serves download their providers
until an entry exists ([`../CONTRACT.md`](../CONTRACT.md) §Terramate
safeguards, "Lock files and the provider cache").

1. Read why the save stored nothing in the leg's `Save provider cache` step
   log.
2. Check whether the entry exists now: `gh cache list --key <key>
   --repo <owner>/<repo>`. A lookup can miss an entry saved moments before; if it is
   listed, nothing more is needed.
3. Otherwise re-run the `warm` leg, or wait for the next post-merge run, whose
   `warm` saves the entry.

### `detect failed: <n> file(s) not formatted`, `<n> generated file(s) stale` or `<n> file(s) refused by terramate run as outdated`

The held plan comment reads one of these, and the gate's description its first
140 characters. When the merge of the base into the branch also conflicts, the
held comment adds `⏪ the branch conflicts with <base> (update the branch
from <base>)` under it; update the branch from the base too.

```text
detect failed: 2 file(s) not formatted; run terramate fmt and commit the result: stacks/app/globals.tm.hcl, stacks/dns/globals.tm.hcl
detect failed: 2 generated file(s) stale; run terramate generate and commit the result: stacks/app/_variables.tf, stacks/dns/_variables.tf
detect failed: 2 generated file(s) stale; run terramate generate, which deletes 1 of them (rename a hand-written one first), and commit the result: stacks/app/_variables.tf, stacks/app/notes.txt
detect failed: 1 file(s) refused by terramate run as outdated; rename them or their generate_hcl block: stacks/app/variables.tf
detect failed: terramate run refuses the tree as outdated, which terramate generate does not fix; see the hcl-check step's log
```

The plan's `detect` job runs `terramate fmt --check`,
`terramate generate --detailed-exit-code` and, when `generate` passes,
`terramate run --dry-run` over the whole repository, unmanaged stacks included,
local ones too, and the pull request's head failed at least one.
The message names the first ten files. Each file also carries its own annotation
on the `detect` job. GitHub keeps ten error annotations per step and each
failing command's summary takes one, so at most nine files are annotated, eight
when two commands fail.

For `not formatted` or `stale`:

1. Before you run `terramate generate`, look in the `hcl-check` step's log for
   files marked `[-]`, also when the message names only unformatted files:
   `terramate generate` deletes them. A hand-written file is among them when it has
   the name of a `generate_file` block that does not apply to that stack: rename it
   first.
2. Run `terramate fmt` or `terramate generate` (or both) at the repository root.
3. Commit the result and push. The push re-plans.

For `refused by terramate run as outdated`, a hand-written file has the name of a
`generate_hcl` block, often an inherited one, that does not apply to that stack:
its `condition` is false or its `stack_filter` excludes the stack. Every
`terramate run` in the stack refuses such a file, and running
`terramate generate` changes nothing, whatever Terramate's own error advises.

1. Rename the file, or change the label of the `generate_hcl` block and run
   `terramate generate`.
2. Commit the result and push. The push re-plans.

The message that names no file means the dry run's output held none the check
could read: the `hcl-check` step's log has that output.

A dry run that fails without reporting outdated code, such as on a `run.env` that
reads a variable only a cell has, passes the check. The `detect` job then carries
this notice, and the output is in the same log:

```text
terramate run --dry-run failed without reporting an outdated file, so hcl-check cannot tell whether there is one; see the hcl-check step's log
```

If there is an outdated file, it is not refused here: the next cell that runs in that
stack refuses it, unless the repository's `disable_safeguards` turns
`outdated-code` off.

When `terramate` itself fails, the message is `terramate fmt exited <code>` or
`terramate generate exited <code>` with the tool's output, `terramate generate
failed` with its first error, or `terramate <command> did not start` with the
error that stopped it. Run the command locally to see the whole output.

### `shipmate / gate` never goes green

Six distinct causes, in the order worth checking.

**No gate status was written at all, as opposed to a red or held one.** The
engine's `summary` job is skipped on a fork pull request — there is no gate, no
plan comment, and nothing on the run page saying why. The pull request cannot
merge, which is the intended direction. The head repository comes from the
`facts` job in the same engine file, so a `summary` skipped with no gate written is not
a wiring mistake: check the pull request's head repository. Beside a successful
`shipmate / plan / publish` a skipped `summary` is normal: `publish` wrote the gate,
unless its log says that the pull request moved, closed or changed base, or that a
newer plan run holds the gate. A pull request whose head is
in a fork is refused earlier still, at `detect` ("Fork pull request
refused", below). A dispatched plan whose `detect` succeeded on a head or base
branch other than the one `facts` resolved writes no gate either: the head moved
or the pull request was retargeted between the two reads. The push that moved
the head plans the new head. When the base change's own `edited` run re-plans
the pull request, it plans the new base; if no new plan appears, comment
`shipmate plan` (`CONTRACT.md` §Post-plan topology). On a public repository
where no Actions event policy allows `pull_request_target`, the autoplan starts
no job and writes no gate either (§A public repository's pull request gets no
plan, comment or gate status).

**The gate is pending with the draft reason.** The description reads "the pull
request was a draft when this run started, so nothing was planned; comment
`shipmate plan`, or mark it ready". Autoplan skips a draft's plan jobs, so the
gate has nothing to green over. Recover either way:

- Mark the pull request ready for review; its autoplan plans the head.
- Comment `shipmate plan`, which plans a draft. Applies still refuse a draft.

A head that already carried a `shipmate / gate` status when the draft run
reached it keeps that status; the draft status is written only on a head with
none. A draft marked ready while its draft run is in flight does not keep the
draft status: the ready run waits behind the draft run and plans after it. A
run whose event says draft reads the draft flag again in its `draft` job, so a
run for a push made before the pull request was marked ready that reaches the
`plan-<pr>` concurrency group after the ready run cancels the ready run and
plans its own head. The `draft` job's log line names both values, for example
`draft=false (payload draft=true, re-read draft=false)`, so a stale draft
payload reads apart from a real draft. When that read fails or answers a draft
flag that is not a boolean, the `draft` job fails with `could not re-read
whether pull request #<n> is still a draft (<cause>), so this run cannot tell
whether to plan it; push again or comment shipmate plan.`, `detect` skips, and
the gate fails with `detect failed: could not re-read whether the pull request
is a draft; push again or comment shipmate plan`. Push again or comment
`shipmate plan` to recover.

**A pending apply check nothing will complete.** `gate-refresh` greens the gate
only when every shipmate-App-authored check on that commit whose name begins
`shipmate / apply / ` has a latest run completed as `success` or `neutral`, and the apply
paths complete only the names the current plan run produced. A leftover pending
check under a name no current cell reconstructs (a renamed or deleted stack)
therefore holds the gate indefinitely. GitHub has no way to delete a check run, so the recovery is a
new head SHA: push a commit, and the plan run re-creates only the checks that
exist now.

**The gate is pending over apply checks that are all done.** When an apply
found a live plan run or could not read the run lists, the description says so.

`All applies are done. Plan run <id> was still running. If it ended and this is
still pending, comment shipmate plan`: a plan run of the commit or of the pull request
was live when the apply looked. Open `actions/runs/<id>` in the repository, with the
id from the description; the gate's own link opens the apply run.

- It still runs: wait. It writes the gate when it publishes.
- It waits for an environment approval: approve it, or cancel the run and
  comment `shipmate plan`.
- It ended and the gate is still `pending`: comment `shipmate plan`. For
  example, the run was cancelled or lost its runner before it wrote the gate, the
  pull request was a draft, or the run was a title edit or a ready click that
  planned nothing and the apply read it before its jobs showed that. A run whose
  jobs could not be listed also counts as live, and may have published before the
  apply looked. On a pull request that is not a draft, the same apply command
  again (after an automatic apply, `shipmate apply`, which can also apply other
  environments' pending cells) also writes the gate.

`All applies are done, but the plan runs of this commit could not be read. Comment
shipmate plan`: the apply run's `summary` job also fails, with `could not
read <lists>; the gate of <sha> is pending. Comment shipmate plan`. A plan
writes the gate without reading those lists.

For any other description that is not a hold (below), check whether the apply
run's `summary` reached and passed its `Complete gate if every apply check is done`
step. A `summary` cancelled after the result comment posted, for example, writes
no gate. Comment the same apply command again (after an automatic apply,
`shipmate apply`, which can also apply other environments' pending cells): once the
command passes the apply
requirements, its run's `summary` refreshes the gate whenever `review` succeeds and admits the
run, even when no cell is pending (`CONTRACT.md` §Comment-ops, "The aggregate
gate").

**The gate is deliberately held.** A gate whose state is `failure` with a
description telling you what to do, or `pending` reading `Plan run <id> holds
this while it publishes; ...`, is not "no changes"; it is a hold.
`gate-state` compares the cells `detect` planned against the cell summaries the
trusted publishing job actually read, and the job writes a hold when there are more or
fewer summaries than planned cells, when a planned cell has none, when the plan job failed or was skipped with cells planned,
when `detect` did not succeed, or when the planned count was not reported at
all. A run whose cell count is zero for any of those reasons must not claim
nothing changed: nothing applies after a merge, so a green gate over cells
nobody accounted for merges reviewed stacks that then never apply. The publishing job also holds the gate `pending` while it publishes
the apply checks, reading `Plan run <id> holds this while it publishes; if that
run has ended, re-plan (comment shipmate plan or push)`. When the run ends
before its final gate write, that hold turns `failure`: `its plan job was
cancelled before it published` for a cancelled plan job, and `its plan summary
failed before it published` from `gate-hold` for a failed summary job. It
stays `pending` when the plan run was cancelled, when the pull request moved
past the head at the plan comment step, or when the write that ends it fails;
no apply greens it. A plan
comment that could not be listed or written, or whose pull request head could
not be read just before the write (`could not read the head of pull request
#<n>, so no plan comment was written`), fails the summary job
before that write too, and before any apply check is published; the error is
in the job's annotation for a failed write and in the step log for a failed
listing or head read. A held run's comment write, which only explains the red
gate, warns on those failures instead, and the gate is still written. The
hold step's own head read, before the publish hold, only warns (`could not read
the head of pull request #<n> (<why>); this run publishes on <sha>`), and the
run publishes as if the head had not moved. What a summary job that fails part
way leaves on the comment is in
[`CONTRACT.md`](../CONTRACT.md) §Plan comment. The
summary job also holds the gate when it cannot read the head's gate statuses, the
shipmate App's bot user their creators are compared with (§`could not read the
shipmate App's bot user <slug>[bot]: <cause>`) or the apply checks, or cannot
build the checks to publish (a cell summary missing a key),
whether or not it downloaded a cell summary: a failed download leaves none over
planned cells. That hold reads `re-plan this pull request (comment shipmate plan
or push): its plan run ended before writing a final gate`. Its apply-check
publish and its final write each refuse, writing nothing and keeping the gate
as it stands, when a newer plan run of the same head holds the gate by then. A plan run whose `summary` job ended
`cancelled` and the run was not cancelled, for example at a full gate-writer
queue for the head (`CONTRACT.md` §Comment-ops, "The aggregate gate"), holds
the gate from its `gate-hold` job, reading `its plan summary was cancelled
before it published`. That hold can land after another run's summary greened the head,
closing a gate over work already applied. Every one of these holds clears the
same way: comment `shipmate plan` or push.
A run held for its `detect`, its plan job or its cell summaries also publishes no apply check.
Checks an earlier plan run of the same head published stay; on a head with none,
a `shipmate apply` replies `no reviewed plan for the current PR head`.

A re-run of a plan run waits in the `plan-<pr>` concurrency group;
`CONTRACT.md` §Post-plan topology and §Plan comment state which runs cancel it,
what it publishes and when it refuses. A `shipmate plan` whose plan job
succeeded re-runs the failed jobs of the head's newest autoplan run itself when
the conditions in `CONTRACT.md` §Post-plan topology hold; each unmet condition
logs the notice `no autoplan re-run: <reason>`.

`gate-refresh` refuses to green a held gate from apply checks alone: the apply
run fails with "shipmate / gate is held", pointing at this status description.

**The required check does not match the status.** The ruleset pins
`integration_id` to the shipmate App id, so a `shipmate / gate` status of the
right name authored by any other identity leaves the pull request blocked — as
does a pin to the wrong App id. See `branch-protection.md` §Reproducible
ruleset.

### `SHIPMATE_APP_SLUG is empty; gate-status reads only the gate statuses the shipmate App created and cannot tell which those are`

`scripts/gate-status` counts only the `shipmate / gate` statuses the shipmate
App's bot user created, and finds that user from the App's slug. Each engine
step that reads the gate passes the slug from its own App token mint, so no
consumer setting produces this error; report it, with the run link, through the
bug report template
([`.github/ISSUE_TEMPLATE/bug.yml`](https://github.com/ship-iac/shipmate/issues/new?template=bug.yml)).

Within a run, the steps that read the gate share one mint, so the first of them
refuses, judges no gate status, and nothing greens the gate:

- on a plan run, the publish hold step holds the gate (`re-plan this pull
  request (comment shipmate plan or push): its plan run ended before writing a
  final gate`) and fails, and the later steps do not run;
- on an apply run, the gate refresh fails and leaves the gate as it was.

### `could not read the shipmate App's bot user <slug>[bot]: <cause>`

The read of the shipmate App's bot user (`users/<slug>[bot]`, where `<slug>`
is the slug the step's App token mint reported) failed; a transient failure was
retried first. `<cause>` is gh's error, or the parse error when GitHub's answer
was not JSON. `its id is <value>` in place of the cause means GitHub answered
without an integer id. The read can fail at any step that reads the gate; the
step judged no gate status, and nothing greens the gate:

- the plan run's publish hold step holds the gate (`re-plan this pull request
  (comment shipmate plan or push): its plan run ended before writing a final
  gate`) and fails;
- the plan run's apply-check publish publishes nothing and fails;
- the plan run's final gate write writes nothing and fails; a draft run's gate
  read and the refresh after a `pending` write log this message as a warning
  and do not fail the step;
- an apply run's gate refresh fails and leaves the gate as it was.

A gate the run held says to re-plan, and a re-plan reads the same bot user, so
it repeats this error while the read fails. Re-run the failed jobs once GitHub
answers it; on a plan run, only when that run is the newest plan run of the
head (§`shipmate / gate` never goes green).

### An environment was held for review, or the apply was refused

The apply comment carries a line
`⚪ <env>: held, the review state does not permit applying`, or
`shipmate apply` was refused with a review reason or failed with
`could not determine the PR's review decision`.

Which review decision refuses a targeted apply, and which environments a bare
apply holds for each decision, is in [`../CONTRACT.md`](../CONTRACT.md)
§Comment-ops (the `review: false` rules).

**The apply failed with `could not determine the PR's review decision`.**
GitHub returned a review decision the engine does not know. Every
apply form fails before it reads a check and applies nothing. Check the pinned
engine version, then comment the same `shipmate apply` command again; for an
`auto` apply, push again or comment `shipmate apply`.

**The apply is refused although the environment is review-exempt.** Check which
copy of the file you edited: all three readers resolve `review` from the
**default branch**, so a flag added on the pull request asking for the apply
does nothing until it merges. Then check the entry against the rules below. The
refusal is by *shape*: a non-boolean `review`, or an entry name with a suffix or a
character outside the env charset, is rejected loudly, naming the key. Spelling
is never refused, and it warns only where a run has already scanned the whole
tree: `review: false` on `environments.dev-eu2` for `dev-eu` is accepted and
`dev-eu` simply keeps its review requirement, but a run that scanned the tree
names `dev-eu2` as an entry no stack tags
([`../CONTRACT.md`](../CONTRACT.md) §What the diagnostics can and cannot see).
See
[`setup-reference.md`](setup-reference.md) §"Applying chosen environments without
an approving review".

**The run failed with an `environments.<env>.review` or `environments.<name> is not an
environment name` error.** The value or name is rejected loudly rather than left
silently inert:

- anything but `true` or `false` — `review: no`, `review: 0` or a
  variable reference would otherwise resolve as under review while reading as
  review-exempt;
- an entry name with a `-plan` / `-apply` suffix, or outside the env charset
  (lowercase letters, digits, `-`, `_`) — the name is matched against the bare
  logical env name carried by the apply checks, so write `environments.dev-eu`,
  not `environments.dev-eu-apply`.

**`shipmate apply` answers “could not resolve the gate settings” and carries no
👀 reaction.** A malformed entry, or any other refusal of the file, is raised
while comment-ops resolves the gate settings, which is after the write-access
check but before both the 👀 reaction and the rest of the authorization. So for
a commenter with write access, a repository-wide breakage of `shipmate apply`
and `shipmate unlock` (every command, every environment, however well-formed)
arrives as that one comment, whatever the command said, and
the comment-ops run then fails. Which cause it was is the `::error::` annotation
on that run; open it from the Actions tab. A targeted
apply that was genuinely refused comments its own authorization reason instead,
so this comment points at the configuration rather than at the authorization. A
file broken this way also refuses every plan run, which is the louder signal of
the two.

**A held environment is also a `targeted` environment.** When both causes apply
it is listed once, on its held line, because the hold is the thing to
clear first. Clearing it does not release the environment into a bare
`shipmate apply`, though: its entry still holds `apply_mode: targeted`, so it still
needs a targeted `shipmate apply <env>`. The held line names that command:
``⚪ prod: held, the review state does not permit applying; once it clears, comment `shipmate apply prod` ``.

**A review-exempt environment that is also `targeted` is not held.** It gets the
targeted line, ``🟡 <env>: left pending (targeted), comment `shipmate apply <env>` `` — and that
targeted apply then succeeds without an approving review, because the environment
is review-exempt. `review` and `apply_mode` are independent: the first decides
whether a review is required, the second only decides that a bare apply will not
reach it. An environment that must never apply unreviewed must not hold
`review: false`.

### `stack ordering cycle through <stacks>`

The annotation reads:

```text
stack ordering cycle through stacks/app, stacks/dns: a stack ordered after itself, directly or through other stacks, has no first wave. Remove one `after` or `before` entry on that loop in the stack configuration.
```

The `after` and `before` entries of the named stacks form a loop, or one stack
is `after` itself, so no stack on it can run first. The plan and every apply
form read the whole tree's run-graph and refuse before any cell
runs, so the loop need not touch the pull request's own stacks, and a plan with
no cell to plan refuses too.

1. Remove one `after` or `before` entry on the loop.
2. Re-plan (push, or comment `shipmate plan`).

A loop can still reach the default branch, for example when two pull requests
each add one half of it (each head plans without a cycle, and the second merge
closes it). The loop then lives on the default branch, and every plan whose
head carries it refuses until a fix lands. Open a pull request that removes one
`after` or `before` entry on the loop, apply it (`shipmate apply`, and
`shipmate apply <env>` for a `targeted` environment), and merge it.

A drift sweep does not refuse a cycle: its cells on the loop fail at init.

### `needs order inverted, fix default-branch needs or tags`

The annotation reads:

```text
needs order inverted, fix default-branch needs or tags: platform / dev-eu before dns / dev-us, which it runs after
- platform / dev-eu (env-level 0) after dns / dev-us (env-level 1); dev-us's level comes from dev-eu -> dev-us
Env-levels apply in order, so `after` cannot be met. Drop or reverse a `needs` entry in that chain on the default branch, or retag the stacks so the edge stays inside environments that order it.
```

A stack is `after` a stack in another environment, and `needs` puts that other
environment on a later env-level, so no order meets both. The plan, a bare
`shipmate apply` or an `auto` apply refuses before anything applied; a plan
refusal holds the gate with the message, flattened and cut to 140 characters, as
its description. Each `- ` line names one
inverted pair and the `needs` chain that sets the later level.

1. Pick the order you want. Remove or reverse the `needs` entry in the named
   chain in `.github/shipmate-config.yml`, or retag the stacks so the `after`
   edge stays inside environments `needs` orders the same way.
2. Merge that change on its own pull request: every reader takes the table
   from the default branch. A pull request that only changes the table plans no
   cell and is not refused.
3. On a refused plan, re-plan the original pull request (push, or comment
   `shipmate plan`). On a refused bare or `auto` apply, comment
   `shipmate apply`.

A targeted `shipmate apply <env>` never refuses this: it does not order by
`needs`, and a cell whose upstream is pending in another environment waits
instead (§An apply comment line says a cell waits on another cell).

### `stage <key> cannot start: <reason>`

Each stage after its lane's first, before its release, reads this run attempt's
jobs and is released only when every cell of every earlier stage of its lane has
`apply` and `save` jobs that succeeded ([`../CONTRACT.md`](../CONTRACT.md) §Fan-out). Nothing of
the refused stage is released, so its checks stay pending. Its early cells are red
(§`the stage was not released within 600 s`, or another failed wait for the stage's
release).

| `<reason>` | Cause |
| --- | --- |
| `cell <env> / <stack> of stage <key> concluded <conclusion> in its <apply or save> job` | that earlier cell did not succeed; refused at once. `cancelled` with no run cancel is a job timeout |
| `the cell matrix of stage <key> never expanded: it concluded <conclusion>` | the earlier stage's cells never started; refused at once |
| `stage <key> lists <n> cells, not <m>` | the jobs list more cells under the earlier stage than detect counted; refused at once |
| ``stage <key> lists <n> of <m> cells whose `apply` and `save` jobs succeeded``, `cell ... has not ended in its ... job`, or `cell ... ended with no conclusion in its <apply or save> job` | after 2 minutes of re-reads, the earlier stage still showed no finished, successful cell job for each of its cells |
| `the run attempt's jobs could not be listed`, or `the run attempt's jobs do not list job <id>` | the jobs listing failed or lagged for 2 minutes |

Read the named cell's job log, fix the cause, then comment the same apply
command again (after an automatic apply, `shipmate apply`, which can also apply other
environments' pending cells).

### An apply comment line says a cell waits on another cell

The apply comment carries a line
`⚪ <stack> / <env>: waits on <stack> / <env>, not applied yet; <remedy>`, or,
in its compact form, `⚪ waiting on <stack> / <env> (<remedy>): <cells>`.

The first cell runs after the second through `after`
([`../CONTRACT.md`](../CONTRACT.md) §Fan-out), and the second is pending and
not applying in this run: another environment on a targeted apply, a held,
`targeted` or skipped environment on a bare one, and on an `auto` one also an
environment that is not `auto` or a cell the base also changed. On every form it can also be a
cell another pull request locks; that lock goes when its holder merges or closes,
or with `shipmate unlock <env> --evict`, and a `🔒 locked by` line names its
holder. The waiting cell's apply check
stays pending and the rest of the run applied. Follow the remedy:

- ``it is locked by #<n>; wait for #<n> to merge or close, then re-plan. If #<n>
  has already merged or closed, comment `shipmate unlock <env> --evict` once
  #<n>'s apply and auto runs have ended ``: another pull request holds the
  blocker cell's lock. Wait for it to merge or close, then re-plan; when it has
  already merged or closed and kept the lock, wait for its apply and auto runs
  to end and evict the lock with that comment.
- ``it is locked by an unknown holder; comment `shipmate unlock <env> --evict` ``:
  the lock names no holder, so no merge or close releases it; evict it.
- `the base also changed it; update the branch from the base and push`: an
  `auto` apply held the blocker (§`⚪ held, the base changed these stacks after
  this branch left it`). A blocker that is also locked names the lock's remedy
  first, then this one as its own sentence, `The base also changed it; update
  the branch from the base and push`; clear both.
- ``apply it first with `shipmate apply <env>` ``: apply the blocker's
  environment, then apply the waiting cell's environment again.
- ``it is held until the pull request is approved, then comment
  `shipmate apply <env>` ``: the blocker's environment is held and `targeted`.
  Get an approving review, then comment `shipmate apply <env>` for it.
- `it is held until the pull request is approved`: get an approving review
  (§An environment was held for review, or the apply was refused), then comment
  `shipmate apply`.
- ``its environment waits on its `needs` predecessors, which must apply first,
  including any held for review``: get any review the predecessors are held
  for, apply a `targeted` one with `shipmate apply <env>`, then comment
  `shipmate apply`.

Before any of these, check the run for a cell whose apply check is titled
`State not confirmed`: any apply of that head that covers its environment refuses
while the check is held, and applies that cell again once it is returned. Follow
§`The apply step ran and its state is not confirmed` for it first.

A targeted apply names the lock's remedy or `shipmate apply <env>`, even when
the blocker's environment is held or ordered by `needs`, because the targeted form's comment
receives no held or skipped environments. A run with no cell result rows, not even
`not attempted` ones, reads the first of these verdicts that holds:

- `🔴 refused`: `detect`, the lock job, or a one-lane run's first `entry` refused
  by rule: a cell is behind the base, a targeted apply's environment is held for
  review, a `shipmate plan` run is still live after its wait or replanned during
  it, or another pull request or an unknown holder locks a cell.
- `🔴 cancelled`: a job ended `cancelled` and none failed: `detect` ended
  `cancelled`, for example on a job timeout.
- `🔴 failed`: the run failed for any other cause.
- `⚪ nothing applied, environments are held for review`.
- `⚪ nothing applied, pending cells are locked or the base also changed their
  stacks`: a pending cell is locked, and an `auto` apply holds a cell the base
  changed.
- `⚪ nothing applied, pending cells are locked`: a pending cell is locked.
- `⚪ nothing applied, the base also changed the pending cells' stacks`: an
  `auto` apply holds a cell the base changed.
- `⚪ nothing applied, cells wait on pending cells they run after`.
- `⚪ nothing applied, the pending environments wait on the lines below`: the
  run left a pending environment to a bare apply, a `targeted` one or a skipped
  one.
- `🟢 no pending applies`.

### A stack's plan does not show its upstream stack's change

A pull request changes two stacks joined by `after`, and the dependent reads
what its upstream changes (an output, a data source lookup). Its plan shows the
upstream's current state, not the state after the upstream's change applies:
applies follow `after`, plans do not ([`../CONTRACT.md`](../CONTRACT.md)
§Fan-out). Nothing refuses the apply: a saved plan goes stale only when its own
state changes.

Split the change into two pull requests. Apply the upstream's first, then open
the dependent's, whose plan reads the applied state.

### `Pull request #<n> head is <sha>, but this dispatch names <sha>`

The apply run failed in its `review` job, before any wave, and nothing applied.
The job reads the pull request the dispatch names and refuses unless that pull
request's current head commit is the dispatched `ref`, compared whole. A push
landed between the `shipmate apply` comment and the run. Wait for the new head's
plan, then comment the same command again. An automatic apply needs nothing: the new
head's plan decides its own apply.

A run refused or cancelled in `review` after it claimed the command posts no
apply comment and leaves the gate as it was. It posts a `🔴` reply on the pull
request instead, which links the run: `its review check stopped the apply run
before any cell applied` for a refusal, `the apply run was cancelled before it
posted a result` for a cancel. A run cancelled while it waited in the pull
request's apply queue, or in `review` before its claim was recorded, posts no
reply of its own after the cancel; its `queue` job may already have posted a
waits reply. Comment the same command again (`CONTRACT.md` §Outcome reply).

An apply run whose `summary` job was cancelled before it posted, for example
at a full gate-writer queue for the head, also posts no apply comment, unless a
one-cell run's `save` posted it (below). It
replies `the apply run posted no result: its summary was cancelled
before it posted a result. Its cells' results are on their apply checks.` Its
results and its waiting cells show only on that run's page. The head's gate
keeps its last write until the head's next gate writer writes it.

A run of one cell posts its result comment from that cell's `save` job, on the
run's first attempt, when the cell applied and its evidence is complete; its
`summary` posts otherwise (`CONTRACT.md` §Apply result comment). When `save`
posted and `summary` then did not succeed, for example when it was cancelled,
`outcome` ends the run's `shipmate / apply run` check and skips its reply when
`save`'s `posted` output reached it. When `save`'s POST landed but `posted` did
not arrive (a lost response, a lost runner, the step's timeout), `outcome` can
still post its reply beside the result comment.
Whenever `save`'s `posted` output does not reach `summary` after its post
landed, `summary` posts a second result comment: for example after a lost
runner, after the post step stopped at its 3-minute timeout, or after a post
that GitHub accepted but whose response was lost. After a lost runner, on a run
with no other waiting cell, that comment's verdict reads `🔴 failed, 1 applied`
beside `save`'s 🟢 one, because `save` and `waves` read `failure`; `summary`'s
verdict also reflects the failed workflow result and any waiting cells. The
cell's apply check stays `success`. A check held `State not confirmed`
instead follows §`The apply step ran and its state is not confirmed`.

The same step refuses, also before any wave:

- **`Pull request #<n> is MERGED, not OPEN`** (or `CLOSED`). A merged pull
  request's plans no longer apply: recover its unapplied cells as
  [`post-merge refused: not applied before this merge`](#post-merge-refused-not-applied-before-this-merge)
  says. A pull request closed without merging applies nothing.
- **`Pull request #<n> is a draft`.** It was converted to a draft after the
  comment. Mark it ready for review. Then comment the same command again; after an
  automatic apply, comment `shipmate apply`, which can also apply other environments'
  pending cells.
- **`Pull request #<n> comes from a fork`.** See
  §`shipmate applies and unlocks only branches of this repository`.
- **`Pull request #<n> does not exist in this repository; nothing applies.`**
  The dispatched number names no pull request in this repository, and no
  outcome reply is posted. `shipmate apply` always sends the commenting pull
  request's number, so look for a dispatch that comment-ops did not send.
- **``Could not read pull request #<n> (gh exited <rc>); nothing applies.
  Comment the same command again; after an automatic apply, comment `shipmate apply`,
  which can also apply other environments' pending cells.``** The read failed for
  another reason, such as a server error. The outcome reply says the review
  check stopped the run; do what the refusal says.

### `apply aborted: shipmate plan run <m> of this pull request is still <status> after 8 minutes`

A bare or targeted apply's `detect` waited 8 minutes for a `shipmate plan` run of
this pull request, and run `<m>` had still not finished. Nothing applied. Wait
for it to finish, review its plan, then comment the same `shipmate apply` command
([`../CONTRACT.md`](../CONTRACT.md) §Comment-ops, "One apply run per pull
request").

### `apply aborted: shipmate plan run <m> of this pull request planned <cells> while this apply waited for it`

A `shipmate plan` run of this pull request was live during the apply's `detect`
wait, and it republished the apply checks of `<cells>` before it ended. Their
plan is no longer the one reviewed, so nothing applied. This includes an apply
commented while the plan run it was meant to apply was still finishing. Review
the plan of run `<m>`, then comment the same `shipmate apply` command.

### `apply aborted: the live shipmate plan runs of pull request #<n> could not all be listed for 8 minutes`

`detect` could not tell whether a `shipmate plan` run of this pull request was
still live: the last listing before its 8-minute deadline had a failed or
malformed page, disagreed with its `total_count`, or ran past 10 pages: 1,000 or
more dispatched runs of `shipmate.yml` in the last 15 minutes, ended ones
included, do that. The listing logs a warning naming the cause. Nothing applied.
Comment the same `shipmate apply` command again, after 15 minutes when the
warning says `runs past 10 pages`.

### `apply aborted: shipmate plan run <m> of this pull request could not be read for 8 minutes`

`detect` waited for run `<m>`, which then left the live listing, but reading the
run by id failed until the 8-minute deadline, so `detect` could not tell whether
it had ended. Each failed read logs a warning. Nothing applied. Comment the
same `shipmate apply` command again.

### `apply aborted: the plan recorded for ... was not made on pull request #<n>`

The apply detect refused every cell it would apply whose
`shipmate / apply / <env> / <stack>` check records a different pull request, or none, and
nothing applied. Each cell is named with the plan run and the pull request its
check records. Each check records the pull request its plan run planned; two
open pull requests can share one head commit, and only the newest plan on that
commit decides which of them may apply. Re-plan on this pull request (push, or
comment `shipmate plan`), then comment the same apply command again (after an automatic
apply, `shipmate apply`, which can also apply other environments' pending cells). A cell whose check
already completed is not compared. The post-merge run does not read the
record's pull request.

### An `apply_mode: auto` environment did not apply after its autoplan

An `auto` environment applies without a comment only through the autoplan of a
ready pull request ([`../CONTRACT.md`](../CONTRACT.md) §`apply_mode: auto`); a
bare or targeted `shipmate apply` also applies it. Look in this order:

1. The plan run's `publish` job, or its `summary` job when that one was not skipped,
   step `Decide whether to dispatch an auto apply`. When it dispatches nothing it logs `no auto apply
   dispatched: <reason>`: the run is not an autoplan (a `shipmate plan` run), neither a push
   nor the ready-for-review click started it (its event action is not `opened`,
   `synchronize` or `ready_for_review`: the pull request was reopened or
   retargeted), its push
   landed on a draft (`this plan's push landed on a draft; the run that marking it
   ready started decides the auto apply`), it is a
   re-run, the pull request is a draft, the gate is not pending over a complete
   plan, or no changed cell is in an `auto` environment. When another autoplan
   run of the head is newer, typically the run that marking the pull request
   ready started on the same head, it logs `autoplan run <id> of <head> is newer
   than this run; no auto apply started; comment shipmate apply to apply`. When
   that ready-for-review run deferred to this run's plan, look at its
   `defer-auto` job, step `Decide whether to dispatch an auto apply`: it
   dispatches, or logs `no auto apply dispatched: <reason>`, the clicker's
   access refusal included (`not authorized: ...`, entries below); that refusal
   past a changed `auto` environment also replies ``auto apply not
   started: <reason>``, the reason carrying its own remedy, or, when the clicker's
   permission could not be read, ``auto apply not started: what decides it for
   this ready-for-review run could not be read; comment `shipmate apply` ``. A
   provenance mismatch past a changed `auto` environment replies ``auto apply not
   started: the autoplans of <head> resolve to plan run <id> authorized by
   run <id>, not plan run <id> authorized by this run <id>; comment `shipmate apply` ``,
   unless a newer run that took over the decision authorizes, which decides
   itself unless its `defer` job later skips, is cancelled or fails (no reply then,
   `CONTRACT.md` §`apply_mode: auto`); an empty listing replies ``auto apply not started: no autoplan run
   of <head> is listed yet; comment `shipmate apply` ``. `defer-auto` is skipped
   when this run's plan published that no `auto` environment changed (the step
   `No auto environment changed` of its `shipmate / plan / publish` or
   `shipmate / plan / summary` succeeded), and, on a
   branch whose name starts `shipmate/drift/`, when it did not publish that one
   changed. A read that fails
   in its decision, or a failed `python-yaml` step, replies ``auto apply not
   started: what decides it for this ready-for-review run could not be read;
   comment `shipmate apply` `` when the plan published `An auto environment changed`, and
   only warns when it published neither. A failed `defer-auto`
   leaves that run green. A listing that lags this run replies with the
   mismatch in `defer-auto`; only the push run's `publish` or `summary` dispatches on
   a lagging listing, warning `autoplan run <id> of <head> is not listed yet;
   ...`. When it cannot decide (`detect`'s
   `auto_envs` output missing or malformed, a cell summary unparseable, the
   head's autoplan runs could not be read (a failed or malformed listing)) it warns `could not decide
   whether to dispatch an auto apply; no auto apply started`. It posts a reply
   only when the autoplan runs could not be read (below). When `publish` may
   have started the auto apply, `summary` starts none and replies so (below). Separately, when an autoplan of a
   pull request that is not a draft was started by neither a push nor the ready
   click (reopening it or another event started it, or its event could not be
   read) and a changed cell of an `auto` environment is not locked by
   another pull request, the plan comment says so under its verdict, on every
   attempt of that run:
   ``⚪ auto apply not started: <reason>; push a commit, or comment `shipmate apply`.``
   The next step, `Dispatch an auto apply`, logs `dispatched an auto apply
   of <envs> for PR #<n> (ref <sha>)`. Both steps are skipped when a newer plan
   run of the head refused this one, or when the pull request moved past this
   run's head (the publish hold's or the plan comment step's read). A moved
   run's step `Check whether the live head needs a plan` then dispatches
   `shipmate plan` for the live head, or logs why not (`pull request #<n>
   is <state>; nothing dispatched`, `pull request #<n> moved to <sha>, a draft;
   nothing dispatched`, `pull request #<n> moved from <sha> to <sha> while this
   run waited; nothing dispatched`, `pull request #<n> moved to <sha>, which
   has an autoplan run <id> in progress; nothing dispatched`, `pull request
   #<n> moved to <sha>; its shipmate plan run <id> is <status> and plans the
   live head; nothing dispatched`, or `pull request #<n> moved to <sha>, whose
   autoplan run <id> succeeded; nothing dispatched`). A dispatched plan is on
   demand, so no auto apply follows it: comment `shipmate apply` once it
   finishes.
2. The pull request's comments: an `auto apply not started` or `auto apply may have started` reply (below), or
   the `auto` run's apply result comment. A `detect` refusal sits in that
   comment's error fence; the entries below quote each one.
3. The `auto` run in the Actions tab, for a run that posted no comment.

Once the `auto` run has finished, comment `shipmate apply` to apply what it did
not, under the comment-time apply requirements, except a cell held because the
base changed its stack: update the branch from the base and push (§`⚪ held, the
base changed these stacks after this branch left it`).

### `auto apply not started: the autoplan runs of this head could not be read`

The plan run's `publish` or `summary` job found a change for an `auto` environment but could
not read the head's autoplan runs to check that this run is the newest, so it
dispatched nothing. A `::warning::` on that run names the cause. The gate is
unchanged and nothing applied. Comment `shipmate apply`. When `publish` may have
started an auto apply, `summary` posts the next entry's reply instead.

### `an auto apply may have started: the job that publishes this plan early ended before it could tell`

The pull request carries ``🔴 failed: an auto apply may have started: the job that
publishes this plan early ended before it could tell; check the Actions tab for
an apply run of this pull request before commenting `shipmate apply` ``. A
publishing step of the plan run's `publish` job failed (the job still shows green),
or the job was cancelled, timed out or lost its runner, and the plan changed a cell of an `auto` environment. `summary`
published the plan and started no `auto` run, because `publish` may have.

In the Actions tab, find a run whose title starts `shipmate · auto`
(`CONTRACT.md` §Check names) and names this pull request, created at the plan
run's time. If there is one, wait for its apply result comment. If there is none,
comment `shipmate apply`.

### `auto apply not started: the dispatch failed`, or `auto apply may have started: the dispatch answered with an error`

The pull request carries ``🔴 failed: auto apply not started: the dispatch
failed; comment `shipmate apply` ``. The plan run's `publish`, `summary` or `defer-auto`
job could not mint its dispatch token or the dispatch call failed; a
`::warning::` on that run names which. The gate is unchanged and nothing
applied. Comment `shipmate apply`.

When gh's answer shows a `shipmate.yml` older than the engine, the reply reads
``🔴 failed: auto apply not started: the dispatch failed. <remedy>`` instead, and
the plan run's log carries the remedy as an `::error::` line. For `Unexpected
inputs provided` the remedy is to write the published file over it with
`python <engine>/scripts/repin <consumer> <tag> --write-fence`; for a missing
file or trigger it points at the fence in
[`getting-started.md`](getting-started.md) §The workflow file.

``auto apply may have started: the dispatch answered with an error; check the
Actions tab before commenting `shipmate apply` `` means the dispatch failed with
a server or network error, or did not answer in time, and an `auto` run may have started (`CONTRACT.md`
§Comment-ops). It is a `⚪` notice when a `shipmate.yml` run started since the
dispatch, and `🔴 failed:` when the engine cannot tell, which a dispatch that did not
answer in time always is. Find a run whose title
starts `shipmate · auto` (`CONTRACT.md` §Check names), created at the plan run's
time, in the Actions tab: if one runs, wait for its apply result comment; if
none does, comment `shipmate apply`.

When the first recurs, check the App's `actions: write` permission and reconcile
`shipmate.yml` against the fence in [`getting-started.md`](getting-started.md)
§The workflow file, which offers `auto` as a `verb` option.

### A merge did not re-plan an open pull request

After a merge, the post-merge run's `replan` job dispatches `shipmate plan` for each
open pull request the push may have put behind (`CONTRACT.md` §Plan comment,
Re-plan after a merge). It is display-only: nothing it skips or fails holds a
gate, and its failure does not change the post-merge run's conclusion. Its `Re-plan the open pull
requests this push may put behind` step logs why a pull request got no plan:

| Line | Cause |
| --- | --- |
| `pull request #<n> was not re-planned: its <verb> run <id> is live, and a plan now would republish the apply checks it applies from` | That pull request was applying. A plan now would replace the checks the run completes. |
| `the live shipmate.yml run listing is incomplete, so no open pull request was re-planned after this push` | A page of the live run listing failed, a listing disagreed with its `total_count`, an App run's title does not parse, or `shipmate.yml` had 1,000 or more dispatched runs in the last 15 minutes, ended ones included (the log says `runs past 10 pages`), so a live apply could not be ruled out. In the last case, re-run the job when the 15 minutes have passed. |
| `post-merge detect did not report the changed stacks, so no open pull request was re-planned after this push` | `detect` failed or refused before it read the changed stacks, or its `git diff` failed (`the push's changed paths could not be read` in its log). |
| `the App id or slug is empty, so no open pull request was re-planned after this push` | `SHIPMATE_APP_ID` is unset, or the token mint returned no slug. |
| `the re-plan token mint failed, so no open pull request was re-planned after this push` | The App mint (`actions: write`, `pull-requests: read`, `checks: read`) failed; see the mint step's error. |
| `could not select the open pull requests to re-plan, so none was re-planned after this push` | The open pull requests could not be listed; the line above it names the failure. |
| `pull request #<n> was not re-planned: <failure>` | Its head's check runs could not be read. |
| `the plan dispatch for pull request #<n> failed; comment shipmate plan on it to check it against the base` | The dispatch failed with no run started. |
| `not re-planned: the re-plan budget of 10 minutes is spent; comment shipmate plan on #<n>, ...` | 10 minutes passed since the dispatch step started, selection included, so no further dispatch began; the named pull requests were not reached. The budget shortens the run's hold on `entry.yml`'s `post-merge-main` concurrency group. It bounds when a dispatch may begin, not the hold: the job's 15-minute timeout caps its runtime once it starts, and time queued for a runner is not counted. |
| `the plan dispatch for pull request #<n> answered with an error, so a plan may have started; check the Actions tab` | The dispatch failed with a server or network error, or did not answer in time. Look for a run titled `shipmate · plan pr=<n>` before commenting. |

A draft, a pull request with no App apply check, and one whose checks name no
stack the push changed (when the push changed nothing outside every stack) are
not selected, and nothing is logged for them (`CONTRACT.md` §Plan comment,
Re-plan after a merge).

When the `replan` job's 15-minute timeout stops it, the pull requests it had not
reached get no plan and no warning. Comment `shipmate plan` on any open pull
request the merge may have put behind.

Comment `shipmate plan` on the pull request: its plan marks each cell the base
changed behind. Until a plan runs, a cell the pull request already applied is
not re-checked, since an apply checks only cells with a pending apply check, and
no run applies it after a merge (`CONTRACT.md` §Plan comment); the
drift sweep reports that state.

### `apply refused: pr_number is not a pull request number (1 to 10 digits, no leading zero)`

`apply.yml` skipped `run`, and its `guard` job refused the dispatch before the run joined any
apply queue, and nothing applied. The dispatch's `pr_number` is not 1 to 10
digits without a leading zero. shipmate's comment-ops and autoplan never send
such a number, and a hand-made dispatch is refused earlier by the bot-actor
step, so a bot actor sent it: another workflow's `GITHUB_TOKEN` or another
App. Find that workflow or App and stop it dispatching `shipmate.yml`; comment
`shipmate apply` on the pull request to apply.

### `auto apply refused: the run's actor is ...`, `the run's triggering actor is ...`, or `no check run on the head is authored by the shipmate App`

The `auto` run's `detect` refused before any wave, and nothing applied. An
`auto` run must run as the shipmate App's bot login, `<slug>[bot]` compared
whole, where `<slug>` comes from the App-authored check runs on the head other
than `shipmate / apply run` and `shipmate / plan run`. Only a plan run's `publish`, `summary` or `defer-auto` job
dispatches `verb: auto`, with an App token; a run whose actor is anything else,
a workflow's `GITHUB_TOKEN` (`github-actions[bot]`) included, was dispatched by
something else. A "Re-run all jobs" of an `auto` run runs with the re-runner as
its triggering actor and refuses; do not re-run an `auto` run. "Re-run failed
jobs" keeps the passed `detect`, so each wave cell
refuses instead with `an apply is never re-run (run attempt '<n>')`. With no such check on the head there is no slug to compare.
Comment `shipmate apply` on the pull request, or push when the head carries no
apply checks yet.

### `auto apply refused: plan run <n> is not the newest autoplan of the head (run <m> is)`

`detect` reads the head's autoplans from the Actions runs listing
(`event=pull_request_target`, `head_sha=<head>`), and the newest one listed
must be the plan run every cell records. Usually plan run `<n>` is a `shipmate
plan` run (`workflow_dispatch`), which is never in this listing: anyone with
write access can dispatch it, the App on a comment included, and it does not
carry the commenter, so there is no autoplan actor to authorize. Comment
`shipmate apply`, which applies that plan under the comment-time requirements.
Otherwise a newer autoplan of the same head exists. One started by a push or a
ready click dispatches its own `auto` apply once it completes with apply checks;
one started by reopening or retargeting it never dispatches one, so comment
`shipmate apply`.
When it published no apply check, push. A ready-for-review run that deferred to
an earlier plan ("A ready-for-review run planned nothing") is never the newest:
the plan it deferred to is.

The same check refuses, each ending ``Comment `shipmate apply` on the pull
request to apply it.``:

- `plan run <n> is not listed, and no autoplan run of the head is listed`: no
  push planned the head, as when only a `shipmate plan` run did. Comment
  `shipmate apply`.
- `the cells to apply record different plan runs (...)`: no one autoplan
  planned every cell this run would apply.
- `the plan records of <cells> name other plan runs than <n>`: a cell's newest
  plan record names another plan run, so a newer plan of that cell exists, or
  names no plan run, so that cell's record was not written or holds no readable plan run.
- ``plan run <n> is a `<event>` run, not an autoplan`` or `plan run <n>
  planned <sha>, not the head <sha>`: the listing returned a run outside its own
  `event=` or `head_sha=` filter. Comment `shipmate apply`.

### `auto apply refused: shipmate plan run <m> of this pull request is <status> and newer than plan run <n>`

Someone, the App or a person, dispatched a `shipmate plan` of this pull request
after the autoplan the `auto` run applies, and it has not finished. It plans the
head again and replaces its apply records, so the older plan does not apply
under it. Wait for run `<m>` to finish. If it published a plan comment and apply
checks for the current head, review its plan, then comment `shipmate apply`; if
it published none, comment `shipmate plan`.

### `auto apply refused: shipmate plan run <m> of this pull request planned after plan run <n>`

A `shipmate plan` of this pull request was dispatched after the autoplan and
has ended. The auto apply counts run `<m>` as planned once its
`shipmate / plan / detect` job succeeded, whether or not it published. If run
`<m>` published a plan comment and apply checks for the current head, review its
plan, then comment `shipmate apply`; if it published none, comment `shipmate
plan`.

### `auto apply refused: the shipmate plan runs of this pull request could not all be listed, so a newer one may exist`

`detect` could not rule out a newer `shipmate plan` run. The causes:

- a page of the `event=workflow_dispatch&created=>=<time>` listing, or of a
  newer completed run's jobs listing, failed or was malformed;
- either listing returned another number of entries than its `total_count`
  advertises, or ran past 10 pages;
- a listed run had no int id or no string title;
- a newer run's `status`, or a completed one's `conclusion`, is not a string;
- a newer completed run's `run_attempt` is not an int, or its jobs carry
  another attempt;
- its jobs list two `shipmate / plan / detect` jobs, or one that has not ended (listed
  `completed`, or cancelled before a runner took it) or one with no non-empty
  string `conclusion`;
- the autoplan's `created_at` is not a whole-second UTC time.

A failed or malformed page and a count mismatch log a warning naming the
listing. Comment `shipmate apply`.

### ``not authorized: `shipmate apply` needs write access to this repository, and the autoplan's actor @<login>'s permission is ...``

The `auto` run applies as the actor of the autoplan that authorizes it: the
pusher, or whoever marked the pull request ready for review, also when that
ready-for-review run deferred to the push run's plan. That actor lacks `write`
or `admin`. Nothing applied. A
collaborator with write access comments `shipmate apply`, or pushes. The
permission is read with the `detect` job's `GITHUB_TOKEN`; when it cannot be
read the refusal reads `could not read the autoplan's actor @<login>'s permission on this
repository` and ends ``push again, or a writer comments `shipmate apply` ``. A
permission other than `read`, `none`, `write` or `admin` reads ``GitHub reported
the autoplan's actor @<login>'s permission as `<permission>`, which this engine does not
admit``.

### `not authorized: the autoplan was started by @<login>, a bot account`

The autoplan's actor, the pusher or the ready-for-review clicker, is a bot, such
as `renovate[bot]`. `auto` never authorizes a bot: a bot has no repository
permission to read. Nothing
applied. A collaborator with write access comments `shipmate apply`.

### `not authorized: the autoplan run names no actor or no triggering actor login`

In the autoplan's run object from the Actions runs listing, its `actor` or
`triggering_actor` login is missing or empty, so who started it is unknown. Nothing applied. A collaborator with write access comments
`shipmate apply`.

### `not authorized: the autoplan ran as @<login> but was triggered by @<login>`

The autoplan was re-run, so its `triggering_actor` is whoever re-ran it, not the
pusher or clicker in its `actor`. `auto` authorizes only the push or ready click
itself. Nothing applied.
A collaborator with write access comments `shipmate apply`.

### `auto apply refused: the plan records of <cells> name no event action that starts an auto apply`

The newest plan of the head was started by neither a push nor the ready click:
the pull request was reopened after the push, or the record names no event
action. Nothing applied. Comment `shipmate apply`. Each cell is named with its
action quoted (`'reopened'`), or `None` for a record without one. A wave cell
refuses with the same text after `apply aborted for <where>:`.

### `auto apply refused: the plan records of <cells> say their plan's push landed on a draft`

The plan's push landed on a draft, so only the ready-for-review run that
deferred to that plan authorizes its `auto` apply. That run is not listed (yet),
or the newest autoplan of the head is another run. Nothing applied. Comment
`shipmate apply`. A wave cell refuses with the same text after `apply aborted
for <where>:`.

### `auto apply refused: the <read> read returned a malformed answer (<error>)`

`<read>` is `autoplan listing`: it came back in a shape `detect` cannot read,
or names a run whose jobs are not under the entry job. Nothing applied. For a
shape `detect` cannot read, comment `shipmate apply`; when it recurs, the run's
log has the API response. For jobs not under the entry job, follow
§``the run's jobs are not named under the `shipmate` entry job: ...``.

### `` the run's jobs are not named under the `shipmate` entry job: `shipmate.yml` is not the published file (another caller job, or a job beside it): move any other job to its own workflow file, take the published file with `scripts/repin <consumer> <tag> --write-fence`, land it on the default branch, then push a commit to the pull request ``

A run of `shipmate.yml` lists a job whose name does not start `shipmate / `:
the file's caller job is not the published `shipmate` job (renamed or given a
`name:`), or another job, such as a drift job, sits beside it. An engine reader
of that run's jobs cannot tell whether it planned or deferred, so it refuses
rather than read the missing job as "did not plan". The text appears inside another message:

- an `auto` apply's `detect`: `auto apply refused: the autoplan listing read
  returned a malformed answer (...)`, nothing applied;
- an `auto` apply's cell, before it applies: `apply aborted for <where>: could
  not confirm plan run <n> is the newest autoplan of <sha> (...)`, that cell
  not applied;
- the plan run's auto apply decision, and a ready-for-review run's `defer-auto`
  job: the warning `the autoplan runs of <sha> could not be read (...)`, where
  `...` may also read `the jobs of autoplan run <n> are not named under ...`;
  no auto apply dispatched, and the pull request gets an `auto apply not
  started` reply;
- a ready-for-review run's `defer` job: the warning `could not read whether an
  earlier plan run published <sha>: autoplan run <n>: the run's jobs are not
  named under ...; this run plans`, and that run plans the head itself;
- the plan run's check of a moved head: the warning `could not decide
  whether pull request #<n> needs a plan (autoplan run <n>: the run's jobs are
  not named under ...); comment shipmate plan to plan it`, no plan dispatched.

On a `shipmate plan` run, `scripts/rerun-autoplan` also prints the notice
`no autoplan re-run: a read failed: ...` naming the same cause. It is display
only; the remedy below applies.

Move any other job out of `shipmate.yml` to a workflow file of its own (a drift
job as [`drift.md`](drift.md) shows), take the published file with
`scripts/repin <consumer> <tag> --write-fence` (`shipmate doctor` names the
difference), and land both on the default branch, whose
`shipmate.yml` the autoplan runs. Then push a commit to the pull request: these
readers read the head's autoplan runs, which only a push or a ready-for-review
starts, so a commented `shipmate plan` does not replace the refused run.

### `auto apply refused: pull request #<n> head is <sha>, but this run applies <sha>`

A push landed after the autoplan. The new head's autoplan decides its own
apply; there is nothing to do. The `auto` run's `detect` reads the pull request
until GitHub has computed its mergeability, up to 12 reads 5 s apart, and every
read compares the head. The other refusals from that read use the comment-time
wording, with these remedies:

- ``GitHub is still computing this PR's mergeability; wait a moment, then
  comment `shipmate apply` ``: still unknown after the last read.
- ``this pull request is a draft. A draft can be planned but not applied. Mark it
  ready for review, then comment `shipmate apply` ``, or `PR is not mergeable
  (state: <state>)`: mark it ready, or resolve the conflict or requirement, then
  comment `shipmate apply` or push.
- ``this pull request's head is in `<repository>`; shipmate applies and unlocks
  only branches of this repository`` (or `in a deleted repository`): see
  §`shipmate applies and unlocks only branches of this repository`.
- ``auto apply refused: a drift pull request applies only on a comment; comment
  `shipmate apply <env>`.``: comment it to apply the plan.
- `auto apply refused: shipmate could not tell whether pull request #<n> is a
  drift pull request.`: GitHub's answer left out a field. Comment `shipmate apply`.
- ``auto apply refused: could not read the base tip of pull request #<n>
  (<why>)``: the base branch's ref could not be read. Comment `shipmate apply`,
  or push.

### `⚪ held, the base changed these stacks after this branch left it`

The `auto` apply result comment carries ``⚪ held, the base changed these
stacks after this branch left it: <cells>. Update the branch from the base and
push.`` Its verdict counts them as
`N held (base changed)`, or reads `⚪ nothing applied, the base also changed the
pending cells' stacks` when the run has no cell result rows at all.
A cell another pull request also locks counts under `N locked` instead, and a
run with no cell result rows that holds a locked cell reads `⚪ nothing applied,
pending cells are locked or the base also changed their stacks`. Beside a cell
an earlier apply run did not apply, it reads `⚪ nothing applied, pending cells
are held; the lines below say why`.

The merge of the base into the branch changes those stacks, directly or
through a module they source, or removes files they own, or a cell's apply check
records that its plan found the base changed its stack. A stack is not held for
a base change the branch already holds. When the base edited a file in a stack
the branch renamed, the stack is held, or refused as a conflict when git does
not pair the rename; a base delete of that file, or a base rename of it to
another path, is a merge conflict and refuses. Each plan was made without the
base's change. The held cells stay pending, a cell that runs after one waits
with the remedy `the base also changed it; update the branch from the base and
push` (after a locked cell's remedy, the sentence `The base also changed it;
update the branch from the base and push`), and the environments ordered after
their environment by `needs` are skipped (§A bare or `auto` apply skipped an
environment, or left one pending). The rest applied.

Update the branch from the base and push: the push re-plans on the new tree, and
its autoplan dispatches again. Commenting `shipmate apply` instead refuses over
the same cells (§`apply refused: <n> cell(s) behind <base>`).

### `⚪ held, an earlier apply run did not apply these cells`

The `auto` apply result comment carries ``⚪ held, an earlier apply run did not
apply these cells: <cells>. Comment `shipmate apply` to retry.`` Its verdict
counts them as `N held (not applied earlier)`, or, when the run has no cell
result rows, reads `⚪ nothing applied, an earlier apply run did not apply the
pending cells`, or `⚪ nothing applied, pending cells are held; the lines below
say why` beside a locked or overlap cell.

An earlier apply run of the same plan attempted each cell and did not apply it:
it left the cell's apply check titled `Failed: <error>`, `Cancelled`, `Not run`
or `Not applied (<conclusion>)`, GitHub marked the check `stale` after 14 days,
or the run that set it `in_progress` ended without applying it. A later `auto`
run of the same plan, such as the second one a ready click can start, never
retries such a cell. The held cells stay pending, a cell that runs after one
waits with the remedy ``an earlier apply run did not apply it; comment
`shipmate apply` to retry``, and the environments ordered after their
environment by `needs` are skipped (next entry). The rest applied.

Read the earlier run's result comment for why each cell did not apply, fix the
cause, then comment `shipmate apply`: a bare or targeted apply retries the cell.
When the check is `stale`, comment `shipmate plan` first: an apply refuses a cell
with no unfinished check.

### A bare or `auto` apply skipped an environment, or left one pending

The result comment of a bare `shipmate apply` or an `auto` apply carries one of:

- ``🟡 <env>: left pending (targeted), comment `shipmate apply <env>` ``: `<env>`
  holds `apply_mode: targeted`, so only `shipmate apply <env>` applies it.
- ``🟡 <env>: left pending (not `apply_mode: auto`), comment `shipmate apply` ``
  (`auto` only): `<env>` has pending cells and is neither `auto`, `targeted` nor
  held. An `auto` run applies only `auto` environments; a bare `shipmate apply`
  applies it.
- `⚪ <env>: skipped, waits on <pred> (<remedy>)`: a `needs` predecessor of
  `<env>` does not fully apply in this run, so `<env>`'s cells stay pending. The
  remedy follows the predecessor's kind: `` apply it first with `shipmate
  apply <pred>` `` for a `targeted` one, `it is held until the pull request is
  approved` for a held one, `` it is held until the pull request is approved,
  then comment `shipmate apply <pred>` `` for one both held and `targeted`, `a
  cell of it does not apply this run; see its line
  below` for one holding a locked or waiting cell, or an overlap or attempted
  cell (`auto` only), and
  `` comment `shipmate apply`, which applies them in order `` for an environment
  an `auto` run leaves for a bare apply. The run log's apply-detect notice lists these
  environments as `skipped_after_targeted`.

When nothing applied, the verdict reads `⚪ nothing applied, the pending
environments wait on the lines below`. Follow each line's remedy; once the
predecessors have applied, comment `shipmate apply`, or push.

### `apply refused: <n> cell(s) behind <base>`

The annotation, and the apply result comment's error fence, read ``apply
refused: <n> cell(s) behind <base> (<stack> / <env>, ...); update the branch
from <base> and push.``, and the comment carries ``⚪ not applied,
behind <base>: <cells>. Update the branch from <base> and push.`` Nothing applied.

A bare or targeted `shipmate apply` checks every cell it would apply: the merge
of the base into the branch changes its stack, directly or through a module it
sources, or removes files it owns, or its apply check records that its plan found
the base changed it. Its plan was made without the base's change, so the whole
run refuses. A cell of an
environment the apply does not select (held for review, or `targeted` on a bare
apply) is not checked.

Update the branch from the base and push. The push re-plans on the new tree;
review the plan, then apply again.

A failed read of the pull request or its base tip refuses with ``apply refused:
could not read the base tip of pull request #<n> (<why>); comment the same
command again.`` A merge conflict refuses with `change detection on the merge of
the base into the branch failed: <cause>. Update the branch from the base and
push.` (§`could not resolve the merge base of the pull request's base`).

### `apply refused: <stack> / <env>: planned against a base branch other than <base>`

The annotation, and the apply result comment's error fence, read ``apply
refused: <stack> / <env>: planned against a base branch other than <base>; push
a commit to re-plan``. A wave cell refuses with the same text after ``apply
aborted for `<env>` / `<stack>`: ``. Nothing applied.

The cell's apply check records the base branch its plan was made against, and
the pull request targets another one: it was retargeted after that plan. A
base-change plan run re-plans the cells it finds changed; the check of a cell
outside that set keeps its old record and stays open. Push a commit to re-plan
the head against the current base, review the plan, then apply again.

### `apply refused: <stack> / <env>: its plan records no base branch`

The annotation, and the apply result comment's error fence, read ``apply
refused: <stack> / <env>: its plan records no base branch; push a commit to
re-plan``. A wave cell refuses with the same text after ``apply aborted for
`<env>` / `<stack>`: ``. Nothing applied.

The cell's apply check records no base branch in the form this engine writes,
so no apply can tell which base its plan was made against. Push a commit to
re-plan, review the plan, then apply again.

``apply refused: no base branch was read for the pull request, so no plan
record can be checked against it`` refuses the run before any cell is read.
Comment the same command again; after an automatic apply, comment `shipmate apply`,
which can also apply other environments' pending cells.

### An apply cell refused: ``apply aborted for `<env>` / `<stack>`: ...``

Every apply cell, on every apply form, runs a read-only pre-apply check
before its cloud credentials ([`../CONTRACT.md`](../CONTRACT.md) §Cell locks):
a "Re-run failed jobs" skips `detect`, and a wave can wait hours on an
environment approval. The refused cell gets no cloud credential, its apply check
stays pending, and the apply result comment gives it the refusal as its blocked
reason. On every form it refuses when:

- `pull request #<pr> no longer holds its cell lock (<why>)`: §A cell is
  `locked by #<n>`.
- `pull request #<pr> is <state>; nothing applies`: the pull request closed or
  merged since `detect`. Recover a merged pull request's unapplied cells as
  [`post-merge refused: not applied before this merge`](#post-merge-refused-not-applied-before-this-merge)
  says.
- `pull request #<pr> is at <sha>, not at <head>, the head this apply was
  requested for`: a push landed since `detect`. Wait for the new head's plan,
  then comment the same command again. Under `auto`, the new head's autoplan
  dispatches its own apply; there is nothing to do.
- `could not confirm <what> (<why>)`: a read failed. Push, or comment the same
  apply command again (after an automatic apply, `shipmate apply`, which can also apply
  other environments' pending cells).
- `the base branch moved from <sha> to <sha> since this apply was detected;
  this cell and every later wave and environment level of this run are not
  applied`: any push to the base branch refuses the wave, whatever the stack,
  because a wave cannot repeat `detect`'s per-stack check before its
  credentials. A base merge during a running bare apply leaves it half-applied.
  Update the branch from the base and push, then apply again: its `detect` runs
  the per-stack check.
- `its plan records no base branch; push a commit to re-plan` or `planned
  against a base branch other than <base>; push a commit to re-plan`: §`apply
  refused: <stack> / <env>: planned against a base branch other than <base>`.
- `the cell's newest apply check no longer records plan run <n> (it
  records <what>)`: a newer plan republished the cell's check while the wave waited.
  The text ends with the remedy for what the record names:
  - `plan run <m>`, with a plan-text digest: review the plan of run `<m>`, then
    comment the same `shipmate apply` command.
  - `plan run <n> with another plan-text digest`: review its plan, then comment
    the same `shipmate apply` command.
  - `no plan run`, or a plan run with no digest: comment `shipmate plan`,
    review, then apply.
  - `a behind check`: that plan found the base changed the stack. Update the
    branch from the base and push.

  Of the record cases, an `auto` cell reaches only those of its own plan run
  (another digest, or no digest); its review remedy reads
  ``review its plan, then comment `shipmate apply` ``.
- `the apply reached the wave without its base tip, plan run and plan-text
  digest`: `detect`'s outputs did not reach the wave. Comment the same command
  again; after an automatic apply, comment `shipmate apply`, which can also apply other
  environments' pending cells.
- `an apply is never re-run (run attempt '<n>')`: an apply run's failed jobs
  were re-run ("Re-run failed jobs"). A re-run's `entry` jobs write no apply
  check and its completion jobs write only successes and held checks, since a later run may have
  completed those checks already. Comment the same command again; after an automatic
  apply, comment `shipmate apply`, which can also apply other environments' pending
  cells. "Re-run all jobs" reaches this check only when no earlier
  attempt reacted and the claim can pass: the claim failed on its key, its token
  mint or a transient write before its reaction landed, or the run was cancelled
  before `review` claimed. The re-run's claim then owns the comment, and the cell
  refuses on the attempt number. A claim refused on its actor fails again at
  `review` on every re-run, so no cell starts. Otherwise a commented apply's claim
  finds its comment taken and the run applies nothing, and an `auto` run refuses at
  `detect` (`a re-run of an auto apply never applies`).

An `auto` cell also refuses when:
- `plan run <p> is not the newest autoplan of the head (run <n> is)` (or `plan
  run <p> is not listed, and no autoplan run of the head is listed`), or `the
  plan records of <cells> name other plan runs than <p>`: a newer autoplan, or a
  newer plan of this cell, exists. Comment `shipmate apply`, or push.
- ``plan run <p> is a `<event>` run, not an autoplan`` or `plan run <p>
  planned <sha>, not the head <head>`: the Actions runs listing returned a run outside
  its own `event=` or `head_sha=` filter. Comment `shipmate apply`, or push.
- `shipmate plan run <m> of this pull request is <status> and newer than plan
  run <n>, which this auto apply applies`: a `shipmate plan` of this pull request
  created at or after the plan run, with a greater id, has not completed while
  the wave waits: dispatched since `detect`, missing from `detect`'s listing,
  cancelled before its `detect` and re-run, or re-run after its `shipmate / plan / detect`
  failed or was skipped. Wait for it to finish; if it published a plan, review
  it, then comment `shipmate apply`; if it published none, comment `shipmate
  plan`.
- `shipmate plan run <m> of this pull request planned after plan run <n>, which
  this auto apply applies`: such a plan ran and ended, its `shipmate / plan / detect` job
  succeeded, while the wave waited. If it published a plan, review it, then
  comment `shipmate apply`; if it published none, comment `shipmate plan`.
- `could not confirm no newer shipmate plan run of pull request #<pr> (the
  listing is incomplete)`: the plan runs created since the plan run could not be
  judged, for the causes under ``auto apply refused: the shipmate plan runs of
  this pull request could not all be listed`` above. Comment `shipmate apply`,
  or push.
- `an auto apply reached the wave without its plan run and base tip`: `detect`'s
  outputs did not reach the wave. Comment `shipmate apply`.
- `the wave row applies plan run <r>, not plan run <p>, which this auto apply
  applies`: the wave matrix and the provenance run `detect` bound disagree, so
  the plan the cell would download is not the one checked. Comment `shipmate
  apply`.
- `pull request #<pr> is a draft`: it was converted to draft since `detect`.
  Mark it ready for review, then comment `shipmate apply`.
- an autoplan actor refusal in `detect`'s wording (`not authorized: ...`, entries
  above), read again before each cell: that actor's access changed since `detect`, or
  the autoplan was re-run after `detect` (its triggering actor changed). Comment
  `shipmate apply`.

### `the pull request's head shares no history with its base`

The `detect` annotation reads:

```text
the pull request's head shares no history with its base <sha>, so shipmate cannot tell which stacks the pull request changes. Rebase the branch onto the base, or recreate it from the base, and push.
```

Plan detect diffs from the merge base of the pull request's base and head, and
`git merge-base` found no common ancestor: the branch was created without the
base's history, for example from an orphan branch or an unrelated repository.
The plan refuses before any cell starts. The gate's description is
`detect failed: ` followed by the start of this refusal, cut to the 140
characters a commit status holds.

1. Rebase the branch onto the base, or recreate it from the base and re-apply
   its changes.
2. Push. The push re-plans.

### `the pull request's head and its base <sha> have <n> merge bases`

The `detect` annotation reads:

```text
the pull request's head and its base <sha> have <n> merge bases, so shipmate cannot tell which stacks the pull request changes. Update the branch from the base and push.
```

The branch merged the base, and the base merged an earlier state of the branch,
for example through a stacked pull request landed with a merge commit. A diff
from one merge base can then hide that the branch reverts what the other holds,
so the plan refuses before any cell starts. An apply's `detect` refuses with the
same text.

Update the branch from the base, by a merge or a rebase, and push. The base's tip
is then the one merge base.

### `changed path(s) hold a double quote, a backslash or a control character`

The `detect` annotation reads:

```text
<n> changed path(s) hold a double quote, a backslash or a control character, so shipmate cannot tell which stacks they change: <paths>. Rename each file this pull request adds, or update the branch from the base if the base changed it, and push. docs/troubleshooting.md says how to remove one the base already holds.
```

git quotes such a path in the list Terramate reads, and Terramate then finds no
stack for it, while OpenTofu still loads the file. The plan refuses before any
cell starts, because a green gate would cover a change nobody planned.

1. The pull request adds the file: rename it and push.
2. The base changed it after the branch started: update the branch from the base
   and push.
3. The base branch already holds it: renaming or deleting it refuses too, because a
   stack's `watch` can name the file and nothing else would show that. Rename or
   delete it on a pull request that changes nothing else, check by hand which
   stacks use it, and merge it through a bypass actor. Then plan those stacks on a
   new pull request that changes each of them.

An apply's `detect` lists the stacks the base changed the same way and refuses
with this text. The post-merge run of a merge or push that changed such a path
refuses with it too, unless another refusal comes first. A re-run refuses again
and nothing is left to fix in that run; check the file's stacks by hand as in
step 3. When the base brought the path
in after the reviewed head was planned, the text stands inside `could not compare
the merged configuration with the reviewed head`, and its advice to re-run does
not help either.

### `could not resolve the merge base of the pull request's base`

The `detect` annotation reads:

```text
could not resolve the merge base of the pull request's base <sha> and its head: <git's error>. Re-run the workflow; if it fails again, the base commit is not reachable from this checkout.
```

`git merge-base` failed for a reason other than unrelated histories. The plan
refuses before any cell starts. The gate's description is `detect failed: `
followed by the start of this refusal, cut to the 140 characters a commit status
holds; git's own error is in the `detect` annotation after the colon.

1. Re-run the failed run, comment `shipmate plan`, or push. Each reads the tip
   of the base branch again.
2. If the plan refuses again, the base tip is not reachable from the checkout.
   Update the branch from the base and push.

A base tip missing from the checkout that cannot be fetched into it refuses the
plan with `could not fetch the base tip <sha> (<why>). Update the branch from the
base and push.`

Every apply's `detect` with a cell to apply computes the same merge base, between the base tip
and the head, to tell whether the base changed any file since the branch left
it. It refuses with the same text, ending `Update the branch from the base and
push; if it fails again, the base commit is not reachable from this checkout.`,
and nothing applies; a failed diff from that merge base to the base tip refuses
with git's error. A base tip missing from the checkout that cannot be fetched
into it refuses with `could not fetch the base tip <sha> (<why>). Update the
branch from the base and push.`, and nothing applies. It also
runs change detection on the merge of the base into the branch, to find the
stacks the merge changes. When the merge conflicts or that detection fails, it
refuses with `change detection on the merge of the base into the branch
failed: <cause>. Update the branch from the base and push.`, and nothing applies;
`<cause>` is git's conflict lines, or the failed step's error. A conflict
anywhere in the repository refuses, not only in a stack, and so does a file the
base added under a directory the branch renamed: a base commit can land after
GitHub reported the pull request mergeable. If the runner's git is older than
2.38 (`git --version`), merge-tree fails here; see
[`../CONTRACT.md`](../CONTRACT.md) §Runner prerequisites. A bare or targeted
`shipmate apply` runs the same detection and refuses the same way.

### A public repository's pull request gets no plan, comment or gate status

A push to a pull request in a public repository starts a `shipmate.yml` run that
ends `startup_failure` with zero jobs. It creates no new `shipmate / plan / ` check, no plan
comment update and no `shipmate / gate` status; the results of an earlier run on
the same head may remain. From 2026-12-02 GitHub blocks `pull_request_target` in
a public repository unless a repository Actions event policy allows it. A
private or internal repository is unaffected.

The `release` run of a closed pull request is blocked the same way, so a pull
request closed without merging keeps its cell locks (§A cell stays locked after
its pull request closed). A merged one's locks are still released by the
post-merge run's `summary` when that run mapped the merge to its pull request and
the release succeeded, except the locks of cells whose apply check is still pending on its head: the
post-merge run starts on `push`, which the block does not touch. A drift sweep is
unaffected: it runs on `schedule` and `workflow_dispatch`.

Run `scripts/onboard --app-id <id>`: it creates the policy only after conclusive
reads show no policy restricting `shipmate.yml`'s events and no policy named
`Allow shipmate events`, and once the default branch holds `shipmate.yml` equal to the fence, pins aside; otherwise it reports what it found (§What
`scripts/onboard` reports). Or create it by hand
([`setup-reference.md`](setup-reference.md#allow-shipmates-events-on-a-public-repository)). GitHub's
documentation says such a policy allows the events; shipmate has not yet
observed a run under the block with the policy in place.

### `Invalid secret, SHIPMATE_ENCRYPTION_KEY is not defined in the referenced workflow`

A drift run ends `startup_failure` with no job. `gh run view` says only
`This run likely failed because of a workflow file issue`; the run's page has
GitHub's error: `The workflow is not valid. .github/workflows/<drift-file>.yml
(Line: <n>, Col: <n>): Invalid secret, SHIPMATE_ENCRYPTION_KEY is not defined in
the referenced workflow.`

The `drift` job passes a secret that engine `drift.yml` does not declare. Delete
the `SHIPMATE_ENCRYPTION_KEY` line from the drift file's `secrets:` block.

### A cell is behind the base

The plan comment reads ``⏪ <n> cell(s) are not planned: a plan of this branch
would leave out changes from <base> that affect them. Update the branch
from <base>.``, then one line per listed base commit, ``⏪ `<sha>` <subject> changed <cells>
since this branch left <base>.``, a ``⏪ Further base commits changed <cell>
(<m>) ...`` line when a cell has more base commits than it lists, and
``⏪ Merging <base> into this branch marks <cells> as changed (base commits
`<since7>..<tip7>`).`` for cells with no base commit under their own files; the
cell's apply check
is queued as `Behind <base>: update the branch`, and the gate is `pending`,
`<n> cell(s) behind <base>; update the branch from <base>`. With every changed
cell behind, the verdict is `⏪ nothing planned: <n> cell(s) behind <base>`; when
the merge of the base conflicts, it is `⏪ nothing planned: the branch conflicts
with <base> (update the branch from <base>)`, with no line per cell. Only a plan
with changed cells merges the base. A plan with no changed cell never does, so it
has no behind cell and its verdict is `⚪ nothing planned`; whether an autoplan
writes that comment follows [A pull request planned zero cells](#a-pull-request-planned-zero-cells). The
base changed the stack, files it depends on such as a module it sources, a
`watch` file, or removed a whole stack nested in it, after the branch left it, or the merge of
the base into the branch conflicts, so the cell was not planned and no apply of
the head reaches it. Update the branch from the base and push: the push plans
the cell on the merged tree. A plan whose behind
report could not be read holds the gate with `the behind cells were not
reported, so this run's evidence is unknown; re-plan before merging`; re-plan.
A report whose tip equals its merge base, that lists a stack and environment
twice, or whose cell lists fewer than three base commits with a count of more
reads as not reported too. A plan whose `detect` failed checks no behind report:
the gate is `detect`'s `failure` and no behind cell gets an apply check; when
the merge of the base conflicts, the held comment shows `⏪ the branch conflicts
with <base> (update the branch from <base>)` under the reason. Fix the `detect`
failure and update the branch from the base.

When every behind cell is behind on a base change and a behind line does not fit
beside the cell lines under the comment cap, it and the rest of the behind lines
are left out, with one warning. A report with a conflict leaves each line that
does not fit out on its own, with a warning each. A behind report
over 100 KiB refuses `detect` with ``<n> cell(s) are behind <base>, and the
report naming them is <size> bytes, over the <limit>-byte limit the summary job
reads. Update the branch from <base> and push.``. About 191 behind cells fit
under that limit when each lists three distinct base commits with 120-character
ASCII subjects and has a 30-character stack path and a 10-character environment
name. Longer names or subjects fit fewer cells; cells sharing base commits fit
far more.

### The gate is pending over an earlier plan's apply checks

`an earlier plan's <n> apply check(s) are still open on this head; push a commit
to re-plan`: this plan run had nothing of its own to apply (zero cells, or only
no-change cells), but an apply check an earlier plan run of the head published
is still open, so the gate would green over a change nobody applies. A later
refresh can green it once those checks are done; otherwise push a commit, whose plan
publishes the head's checks afresh. `could not read this head's apply
checks; push a commit to re-plan` is the same hold when the listing failed.

### A pull request planned zero cells

No per-cell `shipmate / plan / <env> / <stack>` checks appear, no plan comment is
posted — unless a plan comment is visible, `doctor`
raised a warning on that run outside the repository-settings probes and the
engine release check, the pull request changes a stack with no `env/*` tag
that is not local, it removes one `env/*` tag from a stack that keeps another
(the lost pairs line), or a `shipmate plan` command started the run, any
of which still posts one, headlined `⚪ nothing planned` when no cell is behind
the base (otherwise a `⏪ nothing planned` verdict, see [A cell is behind the
base](#a-cell-is-behind-the-base)). With no cell behind, the gate goes green over
no work, unless an earlier plan's apply check is still open on the head (§The gate
is pending over an earlier plan's apply checks, above); a behind cell keeps it
`pending`.
The skipped plan job's one check shows its name expression literally,
`shipmate / plan / ${{ matrix.environment }} / ${{ matrix.stack }}`, skipped; GitHub
renders a skipped matrix job that way.

Change detection is `terramate list --changed` from the merge base of the base
and the head, so a pull request that touches no stack's own files and changes
no generated `.tf` — an engine-pin bump, a docs edit — plans nothing. This is expected, not a fault.

A changed stack with no `env/*` tag is unmanaged and plans nothing either.
Unless it carries `shipmate/local`, the plan comment names it under the verdict
and the `detect` log carries a notice naming it. A pull request that removes one
`env/*` tag from a stack that keeps another drops that stack / environment pair
the same way; the plan comment names the pair on its own line. Tag the stack
`env/<name>` to bring it under shipmate
([`../CONTRACT.md`](../CONTRACT.md) §Tag grammar).

The same rule drops a stack whose change was applied and then
reverted on the branch. The branch matches its merge base again, so no
cell plans and the gate goes green, while state still holds what was applied.
Closing the pull request leaves state ahead of the default branch until drift
or the next pull request touching the stack shows it. To undo the apply, keep
the stack in the changed set until the undo applies: any edit to the stack's own
files plans the destroy of what the revert removed from configuration, and a
`removed` block forgets it from state instead.

### A drift pull request closed with a commit someone pushed

The App reads the pull request once more after closing it and reopens it when a
push arrived. A push that lands after that read leaves the pull request closed. The
commit stays on its branch, which the `release` job deletes only at the head the
pull request closed at. Reopen the pull request, or move the commit to a pull request
of its own.

### `the dispatch answered with an error, but this command's run is listed`

The pull request carries ``⚪ the dispatch answered with an error, but this
command's run is listed in the Actions tab, so it was not dispatched again.``.
The dispatch call failed with a server or network error, or did not answer
within its timeout, and before deciding the reply the engine found a `shipmate.yml` run the App dispatched for this command: its
title names this verb and this comment's id (`CONTRACT.md` §Comment-ops). Wait
for its answer on the pull request.

### `dispatching its workflow failed, so no run started`

The pull request carries ``🔴 failed: the command was authorized, but
dispatching its workflow failed, so no run started.`` and one more sentence.
GitHub refused the dispatch without a server or network error, so no run
started. The sentence names the remedy (`CONTRACT.md` §Comment-ops):

- ``This repository's .github/workflows/shipmate.yml does not declare every
  input this engine's dispatch sends, ...``: GitHub answered `Unexpected inputs
  provided`, because the file is older than the engine pin. Run
  `python <engine>/scripts/repin <consumer> <tag> --write-fence`, read the diff
  it prints, merge it, and comment the command again.
- ``This repository has no .github/workflows/shipmate.yml, or that file
  declares no workflow_dispatch trigger. ...``: add the file from
  [`getting-started.md`](getting-started.md) §The workflow file, merge it, and
  comment again.
- ``The error is in this run's log.``: open the comment run the footer links;
  its log holds gh's error. `shipmate doctor` reports the other wiring that
  GitHub refuses at dispatch time.

### `dispatching its workflow failed with a server or network error, so a run may have started`

The pull request carries ``🔴 failed: the command was authorized, but
dispatching its workflow failed with a server or network error, so a run may
have started. Check the Actions tab before commenting again; the error is in
this run's log.``. The dispatch call failed with a server or network error
and no later attempt succeeded, or it did not answer within its timeout and no
run of this command is listed, or the listing that decides whether to retry it
failed, so the engine cannot tell whether a run started. A timed-out dispatch is
never sent again, since GitHub may have accepted it; its log line reads
`dispatch outcome unknown; the run may have started: gh did not answer
within <n> s: ...`. The comment-handling
run's log holds gh's error: the final failure printed is the dispatch's own,
or the listing's when the listing failed, and then the dispatch's failures are
in the retry notices above it.

Open the Actions tab and filter the runs of `shipmate.yml` created at the
comment's time. A run whose title is `shipmate · <verb> pr=…` with this comment's
id in its `comment=` slot (`CONTRACT.md` §Check names) means it started: wait for
its answer on the pull request. Ignore the run titled `shipmate · created pr=…`
with the same id: it is the comment's own run, not the command's. When no run is
the command's, comment it again.

### A dispatched verb produced a run in which every job was skipped

The comment was accepted, the dispatch succeeded and the run page shows the
`shipmate` job's seven `entry.yml` jobs skipped and nothing else — which is
what a healthy run also shows for the six jobs the event did not select.

The dispatched `verb` is one no `entry.yml` job selects: the
`.github/workflows/shipmate.yml` `verb` option list offers a verb `entry.yml`
does not route. `shipmate doctor`'s `shipmate.yml` probe reports an option list
other than the fence's on every plan run. The run is in the Actions tab. The comment shows 👀
and no 🚀, since no job of the run claimed it. For `shipmate plan` and
`shipmate apply` no reply follows, since the job that would answer never ran;
for `shipmate unlock` the started-run reply links the run when it carries a
link. Reconcile the file against the
fence in [`getting-started.md`](getting-started.md) §The workflow file.

### Eyes reaction and no plan comment or reply

A `shipmate plan` or `shipmate apply` comment got 👀, and neither a result nor
a 🔴 reply followed within a few minutes. Which reactions it carries says where
the run stopped (`CONTRACT.md` §Comment-ops, "Reactions and the comment
claim"):

- 👀 and no 🚀: no run claimed the command. An apply run's `guard` refused it,
  the run failed at startup, its claim (the `claim` job, or the claim step of
  `review` in an apply run) failed at the App key check or token mint (no reply
  is possible there), or every job was skipped
  (§A dispatched verb produced a run in which every job was skipped). An apply
  run claims only once it leaves its pull request's apply queue: one still
  waiting behind an earlier apply run shows `pending` in the API and claims once
  a runner takes its `review` job, and one cancelled while it waited never claims and posts nothing
  (`CONTRACT.md` §Comment-ops, "One apply run per pull request"); comment
  the same command again.
- 👀 and 🚀: a run owns the command, and its `outcome` job shows why it did not
  answer: skipped (`CONTRACT.md` §Outcome reply lists when), failed at its key
  check or token mint, or green with a `could not post the no-result reply`
  warning. A commented apply whose `review` runner was lost after the 🚀, or
  that was cancelled after the 🚀 and before `review` recorded the claim, skips
  `outcome` and posts nothing: comment the same command again.

A run whose claim (the `claim` job, or `review` in an apply run) summary says another run of
this comment owns it planned or applied nothing by design; the run that owns the comment answers. An
apply run's `detect`, `queue` and `waiters` jobs still run, and `queue` can still post a queue reply. "Re-run all jobs" of the
plan run that owns the comment plans again, because GitHub deleted that run's
plan artifacts; of a run that lost the claim it plans or applies nothing.

Open the Actions tab and filter the runs whose title starts `shipmate · <verb>`
(`CONTRACT.md` §Check names). A failed
`guard`, or a `review` or `queue` whose check step refused, names its refusal in an `apply refused:` annotation; a failed `claim`,
`facts` or `review` names it in its job log. A startup failure shows on the run
page with no jobs started, with GitHub's error for the workflow file.

### `could not claim this command for its run, so the command was not started`

The pull request carries ``🔴 failed: could not claim this command for its run,
so the command was not started. Comment it again.``. The dispatched run's claim
(the `claim` job, or `review` in an apply run) could not add the App's 🚀 to the command comment: GitHub's answer was
neither a new reaction nor an existing one, or the request failed. On a "Re-run all jobs" of a plan run, the
claim also fails when it cannot list an earlier attempt's jobs. The run planned or applied nothing; the job log names
the answer. Comment the command again. Re-running a `shipmate plan` run
instead can also start it, so do one or the other, not both; a re-run of an
apply run applies no cell (`CONTRACT.md` §Comment-ops, "Reactions and the
comment claim").

### `waits for an earlier apply run of this pull request to finish`

Another apply run of this pull request holds its apply queue, and this run starts
once that run and any run queued before this one end. The reply links the run
it waits behind. That run may itself wait on an `<env>-apply` environment's
approval: approve or reject it there, or cancel it from its run page, to let
this run start (`CONTRACT.md` §Comment-ops, "One apply run per pull request").
A run that will not own its command, such as a second run of the same comment,
can get this reply before it reads the claim taken; it then applies nothing and
posts no result or outcome reply, and ends red when its `detect` refuses, for
example after a "Re-run all jobs" once the pull request merged. Its `queue` job
can still cancel stale runs and post a waits reply. When its claim reads taken,
its `waiters` job can tell the runs waiting behind it while it holds the queue;
a refused claim fails `review` and runs no `waiters` job.

### `waits for the apply run of this pull request to finish`

The run holding this pull request's apply queue posted this comment on the
pull request. It links the waiting run, the apply command comment that started
it, and the holding run. It comes from the holding run's `waiters` job, so
it can arrive after the command's own run has started waiting. The remedy is the
one above: the waiting run starts once the holding run ends, and an
`<env>-apply` approval the holding run waits on is approved, rejected or
cancelled from that run's page. shipmate does not cancel a holding run at an
older head while one of its lanes has finished and another waits on an
approval (`CONTRACT.md` §Comment-ops, "One apply run per pull request"): reject that run's pending deployment, or
cancel the run, from its run page. A waiting run that will not own its command
gets this reply too; once it starts it applies nothing and posts no result or
outcome reply, though its own `waiters` job can tell the runs waiting behind it
when its claim reads taken (a refused claim fails `review` and runs none), and
it ends red when its `detect` refuses.

### `may wait for an apply run of this pull request that shipmate did not dispatch`

A live run of `shipmate.yml` is titled as an apply of this pull request, but it
was not dispatched by the shipmate App: its actor is not the App's bot login,
so a person or another workflow sent it. shipmate never cancels such a run. If
it holds the queue, this run waits behind it. Open the linked run, check who
started it, and cancel it from its run page if it should not run.

### `cancelled an apply run of this pull request waiting at an older head`

A `shipmate apply` or `auto` run was dispatched for a head the pull request no
longer has, and it was still waiting: in the apply queue, or on an
`<env>-apply` environment's approval. This run cancelled it. A run cancelled in
the queue changed nothing. A run cancelled at an approval leaves the apply
check of each cell that waited on the approval pending on the old head, titled
`Cancelled`. A cell of the same stage whose `apply` and `save` had already
succeeded reads `success`, written by its `save`, or by that stage's `complete`
when its `save` could not write it; any other finished cell is written as
`CONTRACT.md` §Apply check lifecycle says. The checks of later stages stay `queued` as
they were. The gate that counts is
the current head's, which carries its own apply checks.

### `may wait for an earlier apply run of this pull request; its apply runs could not all be listed`

The list of this pull request's apply runs failed or came back malformed,
`shipmate.yml` had 1,000 or more dispatched runs in the last 15 minutes, ended
ones included (the log warns `runs past 10 pages`), or a
run the shipmate App dispatched carries a title outside the grammar in
`CONTRACT.md` §Check names, so this run cancelled nothing and cannot say what it
waits behind. A warning in the `queue` job's log is one clue, not the whole
answer: compare the titles of the live `shipmate.yml` runs the App dispatched
with that grammar. If the App's runs keep leaving it, `shipmate.yml`'s
`run-name` is not the published one; re-pin it as §shipmate doctor says. After
1,000 runs, the next apply lists them again when the 15 minutes have passed. The
run still starts once the apply queue frees.
Open the Actions tab and filter the runs whose title starts `shipmate · apply`
or `shipmate · auto` (`CONTRACT.md` §Check names) to see the others.

### A ready-for-review run planned nothing

The plan run started by marking the pull request ready for review shows
`shipmate / plan / facts` and `shipmate / plan / defer` green, `shipmate / plan / defer-auto` run unless that
plan changed no `auto` environment, and every other plan job skipped. The `shipmate / plan / defer`
notice reads `plan run <id> planned and published <sha> (auto environment
changed: <state>); this ready-for-review run plans nothing`: the push run of that head
was planning when the pull request was marked ready, and its plan comment,
apply checks and `shipmate / gate` stand. `<state>` is `yes`, `no` or
`unread` (`CONTRACT.md` §Post-plan topology, `defer`); unless it is `no`, or not `yes`
on a branch whose name starts `shipmate/drift/`,
`shipmate / plan / defer-auto` decides the `auto` apply of that plan (§An
`apply_mode: auto` environment did not apply after its autoplan). To plan the
head again, comment `shipmate plan`. A re-run of the ready-for-review run defers
again, and the earlier plan stays; a push plans the new head.

A `shipmate plan` comment made while that push run planned can be replaced in
the `plan-<pr>` queue by the ready-for-review run. The comment then shows only
👀 and no reply, and the push run's plan, published after the comment, stands.

### A cancelled autoplan left red checks on the pull request

A newer plan run of the same pull request (a first-attempt push, open, reopen or
base-change run) cancelled the autoplan, and the autoplan's checks (`shipmate / plan / detect`,
`shipmate / plan / publish`, `shipmate / plan / summary`, the `shipmate / plan / <env> / <stack>` matrix check) stay red or
cancelled on its head. `shipmate / plan / gate-hold` shows skipped: it never runs in a
cancelled run.

While that head is still the pull request's, a `shipmate plan` comment plans it
again. Its plan comment names an autoplan run under the verdict only when the
newest `shipmate / plan / ` check of a name across the head's autoplan runs is that run's
and reads red: `⚪ <n> check(s) from autoplan run [#<run>](<url>) still read red
on this head; this run's plan supersedes them, and they stay until a push plans
a new head or a re-run of that run replaces them.` A run on the same head that
cancelled the autoplan and succeeded is itself an autoplan run with newer checks
of the same names, so the cancelled run stays unnamed. None of these checks is a
required check, so the merge gates on `shipmate / gate` alone.

When a newer head's run cancelled it, those checks sit on a head the pull
request has left, and the merge gates on the live head alone: nothing needs
recovering. A re-run
of it waits for any plan run in flight, then writes nothing on its head and
ends green at its hold step, with the notice `pull request #<n> has moved
past <sha>; this run writes no comment, apply check or gate on it`. It dispatches
`shipmate plan` for the live head only when no run of the live head planned it
or is about to (below); that plan is on demand, so no auto apply follows it.

A push, open, reopen or base-change run of an older head that arrives while the live head's
autoplan runs cancels that autoplan. When that older run finds the
head moved, it dispatches `shipmate plan` for the live head if the pull request
is open, is not a draft, and no run of the live head planned it or is about to;
it logs why otherwise, and warns to check the Actions tab when that
dispatch may have started a plan. In every case, once no plan run is in flight,
comment `shipmate plan` if the plan comment does not show the live head, then
`shipmate apply` for an environment that applies automatically: an on-demand
plan starts no auto apply.

When a run on the same head cancelled it (open or reopen), a re-run of the
cancelled run can clear its checks. A `shipmate plan` does not start that
re-run: it re-runs only the head's newest autoplan run, only when none of its
jobs was cancelled, only cells that uploaded nothing, and only a run of the
same engine pin (`CONTRACT.md` §Post-plan topology). Re-run any other case by
hand. "Re-run failed jobs"
(`gh run rerun <id> --failed`) re-runs every failed or cancelled job, so it
clears the checks only when none of them had already uploaded its plan; a full
re-run (`gh run rerun <id>`) fails every cell that already uploaded its plan,
successful ones included, because the artifact names carry no attempt and the
upload does not overwrite. The re-run waits in the `plan-<pr>` concurrency
group for any plan run in flight. When the newer run holds the gate or
published apply checks on the head, the re-run's `summary` writes nothing and
ends green at its hold step, with a notice naming that run (`plan run <id>
holds the gate of <sha> and is newer than this run`, or `plan run <id>, newer
than this run (<id>), published apply checks on this head`). A plan run of the
same pull request that starts while the re-run is in flight cancels the re-run
when it is a first-attempt push, open, reopen or base-change run, as it cancelled the
autoplan; any other plan run waits for the re-run instead, and a later arrival
replaces a waiting run.
Whatever the re-run ends with, pushing a commit after the newer plan run has
finished clears the red checks: a new head carries only fresh checks.

### `shipmate / plan run` stays in progress

The plan run it links to ended without completing it. The check is display only,
and nothing waits for it. The remedy depends on whether the pull request still
has that head:

- A push moved the pull request to a new head, and its autoplan cancelled the
  `shipmate plan` run. The check stays on the old head, which the pull request
  no longer merges or lists checks for, and a new `shipmate plan` plans the new
  head and never reaches it. Nothing to do.
- The head is unchanged: the run was cancelled by hand, a runner was lost, or
  the completion write failed. Comment `shipmate plan` on the pull request.
  When that run starts, it completes the stale check: `cancelled` or `failure`
  as the linked run concluded, else `neutral`, titled `Plan ended`.

### `shipmate / plan / publish` stopped before it published

A notice on the run names the reason, and the stop fails no job. `publish` publishes a
good plan early; when it stops, `shipmate / plan / summary` publishes the plan once the
cells ended. Nothing to do for the stop itself. Doctor's annotations can show twice on
such a run.

| Notice | Meaning |
| --- | --- |
| `a plan cell failed: <artifacts>`, `<check> did not end with success` | A cell failed or was cancelled. Fix the plan as for any failed cell |
| `<check> has not started after 45 s` | No runner took the cell in time |
| `<check> is listed twice` | GitHub listed two jobs of one cell |
| `the plan cells have not all uploaded within 600 s`, `the plan cells have not all ended within 120 s` | The plan is slower than the wait |
| `the run's <artifacts or jobs> could not be read 5 times in a row: <cause>` | GitHub's answers failed or were incomplete |
| `only <n> API requests are left in this hour` | The App's hourly limit is nearly used; `publish` leaves the rest to the publishing |
| `<directory> holds <n> cell summaries, not the <m> planned, each once`, `a cell summary under <directory> cannot be read: <cause>` | A download came up short or held a broken summary. One such notice is followed by a second download; only two stop the job |
| `this run publishes only a complete plan (comment mode '<mode>')` | The gate would be held; `summary` writes the hold and its reason |

An apply on the same commit refreshes the gate and posts its result comment only once
`publish` ended (`CONTRACT.md` §Post-plan topology, `publish`). Only a one-cell apply that
succeeded on its first attempt with complete evidence posts its comment without that wait. A `publish` that lost its
runner holds them up until GitHub ends the job, about 45 minutes.

A run cancelled while `publish` waited can leave `shipmate / gate` `pending` with
`Plan run <id> holds this while it publishes; ...`. Comment `shipmate plan` or push.

### Fork pull request refused

`detect` fails with `fork pull requests are not supported`.
`this run did not state its head repository` comes only from a caller that
passes `actions/build-matrix` no `head-repo`, not from engine `plan.yml`.
`this pull request's head repository no longer exists (a deleted fork)` appears
when the pull request that `actions/pr-facts` resolves has a null head
repository, GitHub's answer for a deleted fork, in whichever of `facts`,
`draft` or `detect` read it. An absent head repository is a partial read and
refuses with `this run's pull request is missing head_repo` instead.

`detect`'s first step, `actions/pr-facts`, refuses a fork before the checkout:
engine `plan.yml` passes it `refuse-fork: "true"`, and it compares the head
repository it reads itself with this repository.
`actions/build-matrix` refuses again on its `head-repo` input, and refuses by
default: a run that states no head repository is refused, with a message naming
the input.
No input allows a fork; engine `drift.yml`'s `sweep: "true"`, which
says the run has no pull request at all, is the only opt-out
(`docs/drift.md`). [`hardening.md`](hardening.md) §Contributors without push
access states why, and what a fork's plan cell would receive.

Push the branch to this repository (`gh pr checkout`, then push) and open the
pull request there.

### `shipmate applies and unlocks only branches of this repository`

`shipmate apply` or `shipmate unlock` was refused at comment time because the
pull request's head branch is in a fork, or in a repository that was deleted.
Nothing was dispatched. As for a plan, push the branch to this repository
(`gh pr checkout`, then push) and open the pull request there.

### Every engine job fails before its first step

All twenty-four jobs that bind `shipmate-engine` fail before any step runs: `plan.yml`
`claim`, `retarget`, `progress`, `defer`, `defer-auto`, `publish`, `summary`, `gate-hold` and `outcome`, `comment-ops.yml` `ops`, `apply.yml` `queue` and `outcome`,
`apply-run.yml` `review`, `waiters`, `lock` and `summary`, `stage.yml` `entry`,
`entry-beside` and `complete`, `cell.yml` `save`, `post-merge.yml` `summary` and `replan`,
`drift.yml` `report` and `release.yml` `release`. No `shipmate / gate` status,
plan, doctor or apply comment, or comment reply is written, and no cell lock is released.

`shipmate-engine` has an enabled custom deployment protection rule. Every engine
job binds that environment with `deployment: false`, which creates no deployment,
and GitHub fails such a job when the environment has a custom deployment
protection rule. `shipmate doctor` runs inside those jobs, so it cannot report
this; `scripts/onboard --app-id <id> --dry-run` does, with the command that
removes the rule. List the rules with
`gh api repos/<owner>/<repo>/environments/shipmate-engine/deployment_protection_rules`.

### Engine jobs stay queued with no runner

The run starts, but `review`, `detect`, the cells or `ops` stay queued and never start.
Only the `ubuntu-slim` jobs that need none of the queued ones can complete: `claim`, `facts`,
`draft`, `retarget`, `progress` and `defer` in a plan run, `queue` in an apply run and `guard` in
an unlock run. No step of the queued jobs runs, so nothing reports it.

The `runs_on` label is one the account or the self-hosted runner pool lacks.
The fences' label, and `drift.yml`'s default, `ubuntu-26.04-arm`, is a
GitHub-hosted arm64 label. Set the
`runs_on:` on `shipmate.yml`'s `shipmate` job, or the drift file's
`runs_on:`, to a label the account has, such as `ubuntu-latest` for x64.
Cancel the queued run and start a new one once the change is on the default
branch: a re-run reads the workflow file of the original run's commit, so it
keeps the old label. [`aws.md`](aws.md) §Runner choice lists the jobs each
label reaches.

When the runners go away during an apply, its `summary` waits for one too, and so
can a cell's `save`. Until a runner takes them or GitHub ends the queued jobs (after
24 hours for a self-hosted label), `shipmate / gate` is not refreshed, the result
comment can be missing, and later applies of the pull request wait behind the run. A
finished cell's result is on its apply check.

- To let the run finish, bring a runner with the label back.
- When none comes back, change `runs_on:` on the default branch as above. Once no
  `apply` or `complete` job of the run is in progress, end it with
  `gh run cancel <run id> --repo <owner>/<repo> --force`. A plain cancel is not
  enough: `summary` and `save` run under `always()`, which GitHub keeps through it.
  Then follow §The apply step ran and its state is not confirmed for every cell whose
  `apply` job started and whose `save` did not succeed. When there is no such cell,
  comment the same command again; after an automatic apply, comment `shipmate apply`,
  which can also apply other environments' pending cells.

### An apply check is titled `Failed: ...`, `Cancelled`, `Not run` or `Not applied (...)`

That run did not complete the cell's `shipmate / apply / <env> / <stack>` check.
The check went back to `queued`, titled with the outcome; the plan summary is unchanged
(CONTRACT.md §Apply check lifecycle). The gate stays pending.

- `Failed: <first error line>`: the cell's job failed. The check's details link
  opens that job; the line is its first error annotation other than the runner's
  `Process completed with exit code <n>.`, or that one when the job left no other. An early
  cell whose stage's release failed reads this way too. `Failed` alone: the
  job left no error annotation, or it could not be read. Fix the cause, then
  comment the same apply command again (after an automatic apply, `shipmate apply`,
  which can also apply other environments' pending cells).
- `Cancelled`: the cell's job was cancelled before its apply step ran, by a cancel of the run or by a
  newer apply run of the pull request (§`cancelled an apply run of this pull
  request waiting at an older head`). Comment the same command again; after an
  automatic apply, comment `shipmate apply`, which can also apply other environments'
  pending cells. Or the job was
  cancelled after its apply ended and its state was confirmed: when the
  state moved, the apply you comment then refuses the plan as stale. Re-plan: the
  plan shows what is left.
- `Not run`: the job listing shows no start of the cell's job: its stage's
  `entry` job failed after release began or before its first step ended, or lost its
  runner after release began, or the run was cancelled before the cell started. Fix what
  stopped the stage, then comment the same apply command again (after an automatic
  apply, `shipmate apply`, which can also apply other environments' pending cells). The listing can miss a job
  that started (CONTRACT.md §Apply check lifecycle, Accepted limits): when the
  run's page shows that the cell's `apply` job did start, do not comment, and
  follow [`The apply step ran and its state is not confirmed`](#the-apply-step-ran-and-its-state-is-not-confirmed).
- `Not applied (<conclusion>)`: the job ended with another conclusion, such as
  `timed_out` or a rejected environment approval. Comment the same command
  again; after an automatic apply, comment `shipmate apply`, which can also apply other
  environments' pending cells.

CONTRACT.md §Apply check lifecycle states what each stage outcome writes. For a
check left `in_progress` because a re-run writes only `success` and held
entries, or a `complete` whose snapshot refuses writes nothing, follow
[Return an in-progress apply check by hand](#return-an-in-progress-apply-check-by-hand).
A check that stays `in_progress` and is titled `State not confirmed` is a
deliberate hold, not a dead run: follow
[`The apply step ran and its state is not confirmed`](#the-apply-step-ran-and-its-state-is-not-confirmed)
first. Any other check that stays `in_progress` after its run ended was left by
a run that died, or by a stage's `complete` job that failed, whatever the stage,
such as one whose jobs listing never showed how the cell's job ended
(`the retries were exhausted and these apply checks are left pending`). That
failed `complete` job also leaves the check of an applied cell whose `save`
could not write it. Follow
[Return an in-progress apply check by hand](#return-an-in-progress-apply-check-by-hand)
for those checks. The next apply reads that run: a bare or targeted
`shipmate apply` applies the cell when the run never applied it, and an `auto`
run holds it as attempted when that check is the cell's newest and the run would
otherwise apply it, and under a newer autoplan re-plan check applies it like a
bare apply (CONTRACT.md §`apply_mode: auto`, Attempted cells;
§`⚪ held, an earlier apply run did not apply these cells`). Otherwise the apply
refuses with one of the sentences in §An apply refused an apply check another
run holds in progress; follow the remedy that sentence names.

### An apply check never completes after a successful apply

The apply itself succeeded, but the `shipmate / apply / <env> / <stack>` check stays
pending. Either the job that completes it, the cell's `save` job or the stage's
`complete` job, failed, or the `save` job succeeded with its log showing
`failed to write apply check <id>` and the stage's `complete` job then failed
or never ran.

`complete` never runs for such a cell when `shipmate-check-write-failed`
contains the value of a consumer secret or an `::add-mask::` value, a short one
such as `check` included: GitHub skips a job output that contains a secret's
value, and the `save` job logs
`Skip output 'unwritten' since it may contain secret`, so the flag that runs
`complete` is lost. The check stays
`in_progress`, the lane's later stages still apply, and the gate stays
pending. Change the
secret or masked value so `shipmate-check-write-failed` does not contain it,
then:

- Open pull request: comment `shipmate plan`. The applied cell plans no change
  and gets a newer `neutral` "no changes" check, which the gate counts as done.
  A later `shipmate apply` leaves the cell out and applies any other pending
  cell.
- Merged pull request: the post-merge run refuses the check as left in
  progress (§A post-merge run refused an apply check another run holds in
  progress). Complete the check by
  [Return an in-progress apply check by hand](#return-an-in-progress-apply-check-by-hand),
  since the change is applied and its state confirmed.

The `shipmate-engine` environment's deployment branch policy names a branch that
does not exist — a typo, or a repository whose default branch is not `main`. A
policy naming a nonexistent branch fails closed: the completion job is denied
`SHIPMATE_APP_PRIVATE_KEY`, so it can mint no App token and can complete no
check. Fix the policy per `github-app.md` §5, which reads each repository's own
default branch rather than hardcoding one. `shipmate doctor` probes both that
the environment exists and that its policy actually names the default branch.
Then, for a cell whose `save` job the policy rejected, which confirmed no state,
follow §`The apply step ran and its state is not confirmed`.

### `waiting 60 s for GitHub's secondary rate limit, then retrying: command failed (1): gh api ...`

A notice in the log of a job that writes apply checks or the gate. GitHub
refused the write with an error naming its secondary rate limit, which it
applies to bursts of writes. The step waits 60 seconds and sends the same
write again; the pause is not a hang. The rest of the line is the `gh api`
command that was refused. A primary-limit `API rate limit exceeded` does not
wait.

- The writes that wait: completing an apply check, creating one in a plan
  run, and every gate write (`post`, `hold`, `publishing`, `end`,
  `refresh`, `settle`), and every cell lock write, which reads its refs back
  after the wait. Other API calls do not wait.
- The process shares three waits across all its writes; an acquisition's
  cleanup may spend one more. With no wait left, the next rate-limited write
  fails like any failed write. After a failed gate write the gate keeps the last
  write GitHub accepted, which can be green: read it before you choose the
  recovery. A lock write refuses with gh's text unless its refs show it applied.
  Re-run the job, but after a refused lock write of an apply comment the same
  apply command again (after an automatic apply, `shipmate apply`,
  which can also apply other environments' pending cells): an
  apply's cells refuse a re-run. The exception is the plan run's `refresh` after its
  final `pending` write, which warns instead (`could not refresh the gate
  of <sha>`, below).
- Before retrying, the plan run's apply-check creation and final gate
  write read the gate again and stop without writing when a newer plan run
  holds it; a `refresh` or a `settle` stops when any hold stands.
- `hold`, `publishing` and `end` re-post after a wait with no re-check: a hold
  can overwrite a newer run's gate (a re-plan clears it).

### `could not refresh the gate of <sha>`

A warning from the plan run's `Create/refresh gate` step, after its final
`pending` gate write. The step passes either way; the line before it names the
cause.

- `it stays pending until an apply refreshes it`: the refresh failed, for
  example on a failed read. The `pending` gate stands until an apply's refresh
  greens it.
- `it is held until a new plan run rewrites it`: the refresh
  found a hold, before its write or while it waited to retry. No apply clears
  it: re-plan (comment `shipmate plan` or push).

A refresh lists the head's check runs that the shipmate App created
(`app_id=<SHIPMATE_APP_ID>`), counted, and refuses rather than judge a listing
that may hide an open apply check. It then writes nothing and prints
`the check-run listing on <sha> is incomplete`: a warning here, and an error
that fails the step on an apply run's gate refresh.
The line before it names the cause:

- `<listing> advertised [<counts>] entries and returned <n>`: the listing was
  still short of its `total_count` after two more reads. Each re-read is noted first as `<listing> advertised ...;
  reading it again`. Re-run the job: a listing that moved settles once the
  checks stop changing.
- `<listing> lists a row twice`: a page repeated a check run, which can hide
  another in its place, on every one of three reads (each re-read noted as
  `<listing> lists a row twice; reading it again`). Re-run the job.
- `<listing> lists a row with no id`: a row cannot be told apart from another.
  Re-run the job.
- `<listing> runs past 50 pages`: 5,000 or more App check runs on the head.
  Re-running refuses again on the same head: while the pull request is open,
  push a commit, so a new head is planned with its own checks. On a merged
  head, see [A snapshot or post-merge `detect` refused the check-run listing](#a-snapshot-or-post-merge-detect-refused-the-check-run-listing).

A listing whose rows all arrived can still refuse, with `the check-run listing
on <sha> holds a row that is not the shipmate App's or has no valid id, name, status or
conclusion` and no warning before it: a row it cannot attribute or read could be
the newest of its name. Re-run the job.

The gate keeps the state it had until a refresh succeeds.

An apply run's gate write also lists the plan runs of the commit and the pull
request. When it finds no live plan run and cannot read a list whole, it writes
the gate `pending` and fails the step with `could not read <lists>; the
gate of <sha> is pending. Comment shipmate plan`
([`shipmate / gate` never goes green](#shipmate--gate-never-goes-green)).

A refresh with a `SHIPMATE_APP_ID` that is not a decimal id prints only
`SHIPMATE_APP_ID must be the shipmate App's decimal id (got: <value>); see
docs/github-app.md` and lists nothing. Set the variable to the App's id
([`github-app.md`](github-app.md)), then re-run the job.

### A snapshot or post-merge `detect` refused the check-run listing

The `detect` of an apply, an unlock and the post-merge run, and the snapshot step of
`lock`, of a stage's `entry` and of its `complete`, read the head's App check runs and refuse the
listings a gate refresh refuses: `lock` and `entry` before their cells apply,
`complete` with no write. An early cell's `save` takes the same snapshot after its cell
applied. When that refuses, `save` fails, and the stage's `complete` writes the check.
`detect` fails with
`the check-run listing on <sha> is incomplete`, or `the check-run listing
on <sha> holds a row that is not the shipmate App's or has no valid id, name,
status or conclusion`. A snapshot step fails with `could not list the
check runs on <sha>; the step log names the cause`, and its log holds one of
those two lines. The causes are those under
[`could not refresh the gate of <sha>`](#could-not-refresh-the-gate-of-sha).

- A short or moving listing, a repeated row, a row with no id, or an unreadable
  row: re-run the post-merge run. For `lock`, `entry`, `save` or an apply's
  `detect` comment the same apply command again (after an automatic
  apply, `shipmate apply`, which can also apply other environments' pending cells), because an apply's cells refuse a re-run; for an unlock's `detect`
  comment the unlock again. For `complete` see below.
- Past 50 pages on an open pull request's head: push a commit to plan a new
  head.
- Past 50 pages on a merged head: every re-run of the post-merge run refuses,
  because the merged head does not change, and the merged pull request's cells
  stay as they are. Follow
  [`post-merge refused: not applied before this merge`](#post-merge-refused-not-applied-before-this-merge)
  for every stack the merged pull request changed.

A snapshot step also refuses, before any cell applies, a cell with no apply
check it can bind:

```text
no App-authored apply check named '<name>' that is not yet completed and records plan run <run> with its plan-text digest on the head SHA before apply; this cell would apply with nothing to complete afterwards, stranding its check pending. Re-plan.
```

Re-plan as the message says.

After an apply, in an early cell's `save` or a `complete`, the refusal ends:

```text
no App-authored apply check named '<name>' that is not yet completed and records plan run <run> with its plan-text digest on the head SHA, so no check of this cell can be completed here. Comment `shipmate plan`; a cell that applied then plans no change.
```

No unfinished check of the cell records this plan any more, for example because an earlier
attempt of the run completed it. When the cell's newest apply check is not `success`, comment `shipmate plan`.

A `complete` that refuses writes nothing, and a `complete` stopped at its
`ubuntu-slim` runner's 15-minute cap may not finish its writes: either can
leave its stage's checks `in_progress`: follow
[Return an in-progress apply check by hand](#return-an-in-progress-apply-check-by-hand).

### A post-merge run refused a cell whose merged configuration differs from its reviewed head

The annotation reads:

```text
post-merge refused: <stack> / <env>: the merged configuration differs from the reviewed
head <sha> (the base changed this stack). These other cells of this merge were not
applied before it either: <other stack> / <env>. Open a new pull request that changes
every listed stack (any edit that `terramate list --changed` marks, such as a comment
line). It plans the current default branch for all of them, this merged change
included. Once it has planned, comment `shipmate unlock <env> --evict` on it for each
environment where this merged pull request still holds a lock on a listed cell, then
apply its cells before merging it (`shipmate apply`, and `shipmate apply <env>` for a
`targeted` environment). Re-running this post-merge run reads the apply checks again
and refuses while any listed cell stays unapplied. This merge's apply checks stay open
on the merged pull request.
```

The message is one line; it is wrapped here. With more than one stack it reads
`(the base changed these stacks)`. The base branch changed these stacks after
the reviewed head was planned, and the pull request merged without being updated
from it, so neither the reviewed plan nor an apply made before the merge matches
the merged configuration. A cell is listed whether its apply check is done or
not. Open the pull request the message describes, review its plan, and apply it.

A listed stack with no file of its own changed by the merge can be a false
refusal: the base deleted a stack nested under it, and the merge diff is more
than the deletion of nested stacks' own files. Compare the merge with the reviewed head
(`git diff --name-status <sha> <merge sha>`); when no path under the listed stack
outside the deleted one changed, its own files did not change; a module or
global it reads from outside its directory may still have. The remedy is the
same.

``the post-merge run could not compare the merged configuration with the
reviewed head: <step> failed (<why>). Re-run the post-merge run.`` is a failed
git fetch, commit, diff, checkout or Terramate listing. Re-run the post-merge
run.

### A post-merge run refused an apply check on a stack that lost its env tag

The annotation reads:

```text
post-merge refused: shipmate / apply / <env> / <stack>: the stack of each lost its env/*
tag after this pull request was planned, so its reviewed change was not applied. These
other cells of this merge were not applied before it either: <other stack> / <env>. Open
a new pull request that retags each stranded stack and changes every other listed stack
(any edit that `terramate list --changed` marks, such as a comment line). It plans the
current default branch for all of them, this merged change included. Once it has
planned, comment `shipmate unlock <env> --evict` on it for each environment where this
merged pull request still holds a lock on a listed cell, then apply its cells before
merging it (`shipmate apply`, and `shipmate apply <env>` for a `targeted` environment).
If an untag was deliberate, apply that stranded change by hand instead of retagging; the
pull request still changes every listed stack, and with none listed no pull request is
needed. Re-running this post-merge run reads the apply checks again and refuses while
any listed cell stays unapplied. This merge's apply checks stay open on the merged pull
request.
```

The message is one line; it is wrapped here. The these-other-cells sentence is
present only when the merge left other cells unapplied. The merged pull request
changed a stack, and another pull request removed that stack's `env/*` tag, or
one of them, and merged first. The merged change reached the default branch,
but no cell of the merge carries it. The refusal makes the stranded change
visible instead of skipping it with a notice on a path no operator watches.
The list names every cell the merge left unapplied, with an apply check or
without.

Follow the message. For a deliberate untag, see
[`../CONTRACT.md`](../CONTRACT.md) §Taking a stack out of CI.

For any other `detect` failure after it mapped the merge, read the `detect`
job's `::error::` annotation, which the reply on the merged pull request
quotes too. A refusal states its
cause: search this page for its text. A `command failed` annotation names the
command that failed (`gh api`, `terramate`, `git`) and carries its stderr. The
engine's Python scripts retry a transient failure (a 5xx, a dropped connection,
a truncated body) of a `gh api` call twice, 2 and 5 seconds later, for most
reads whose failure would fail the job and for the writes of the gate, a
dispatch and an apply check; each retry is logged as a notice naming the command
and gh's first stderr line. A retry notice naming the same command above a
`command failed` annotation in the step log means that call was retried; none
means it was a single attempt. For a `command failed` annotation only, re-run
the post-merge run once, and if it fails the same way, that stderr is the cause. When no
annotation but `Process completed with exit code` names the cause, read the
failed step's log: a traceback or a failed checkout or setup step shows there.

### A post-merge run refused an apply check another run holds in progress

The annotation starts `post-merge refused:` and names, per cause, the cells
with an apply check `in_progress` under another run, the newest or an older one
under a newer re-plan check. It ends naming every other cell the merge left
unapplied. A stage's `entry` job flips a cell's check to `in_progress` with a link to its run, and that
run's completion writes it again. A gate-bypassing merge while
that run is live, or a run that ended before its completion wrote the check,
leaves the check `in_progress` on the merged head. The post-merge run reads the
linked run: a live run may still apply the cell, and an ended one may have
applied it with its state not confirmed (`CONTRACT.md` §Apply check lifecycle,
In-progress checks).

| The annotation says | Do |
| --- | --- |
| `are held in progress by run <id>, which is still running` | Once run `<id>` ends, re-run the post-merge run, which reads the checks again. If the run's page shows it ended and the post-merge run still refuses with this text, follow [Return an in-progress apply check by hand](#return-an-in-progress-apply-check-by-hand). |
| `were left in progress by run <id>, which ended after their apply may have started, so their state is not confirmed` | Run `<id>` lists no job of the cell under the names this engine reads, or an `apply` job of the cell in it does not show that it never applied (the job ended with no steps, a non-success conclusion and no runner: `runner_id` 0 or null in `gh api --paginate 'repos/<repo>/actions/runs/<id>/jobs?filter=all'`, every attempt of the run, not counting re-run copies; or the job ended `cancelled` and lists exactly one step, `Set up job`, `cancelled` too; or `Apply the cell` `skipped`; or a failed `Pre-apply check`), and no `save` job of the cell confirmed its state, so it may have changed infrastructure that the state does not record. A held check (`State not confirmed`) reads this way too. Read that run's cell `apply` and `save` job logs. When the apply may have run, follow [The apply step ran and its state is not confirmed](#the-apply-step-ran-and-its-state-is-not-confirmed) before applying the stack again. When the cell refused before applying, the state is intact: return each of those checks to `queued`, or complete each when the change is applied and the state holds it, as in [Return an in-progress apply check by hand](#return-an-in-progress-apply-check-by-hand). After a merge, recover a cell still not applied as [`post-merge refused: not applied before this merge`](#post-merge-refused-not-applied-before-this-merge) says. |
| `were left in progress by run <id>, which may have applied them; their state is confirmed` | Run `<id>` ended without completing the check; its `save` job confirmed the state, and it may have applied the cell. Find out whether the change was applied. When it was, complete each such check; otherwise return it to `queued`; both as in [Return an in-progress apply check by hand](#return-an-in-progress-apply-check-by-hand), then re-run the post-merge run, which names each cell still not applied. |
| `run <id> could not be read completely` | The run or its jobs listing could not be read completely; a warning above the annotation names the cause. Re-run the post-merge run. If it fails the same way, follow [Return an in-progress apply check by hand](#return-an-in-progress-apply-check-by-hand). |
| `apply check <check id> is in progress with no run named` | The check's details link is not exactly a run page of this repository, `<server>/<owner>/<repo>/actions/runs/<id>`, so the post-merge run cannot tell which run holds the cell or whether that run applied it. A renamed or transferred repository is one way a link stops matching. Follow [Return an in-progress apply check by hand](#return-an-in-progress-apply-check-by-hand). |

A cell whose holding run ended without applying it draws no sentence here:
every `apply` job of the cell, in every attempt and not counting re-run copies,
ended with no steps and a conclusion other than `success` and was never
assigned to a runner (`runner_id` 0 or null on each of those jobs in
`gh api --paginate 'repos/<repo>/actions/runs/<id>/jobs?filter=all'`), ended
`cancelled` and lists exactly one step, `Set up job`, `cancelled` too, shows
`Apply the cell` `skipped`, or shows a failed `Pre-apply check`, after which
`apply-cell` only refuses. The cell stays among those the merge left unapplied,
with no warning, and a later refusal names it:
[`post-merge refused: not applied before this merge`](#post-merge-refused-not-applied-before-this-merge)
when nothing else refuses first. When the run lists no job of the cell under
the names this engine reads, the post-merge run refuses with the
`which ended after their apply may have started` row's text, since it cannot
tell whether the cell applied.

### An apply refused an apply check another run holds in progress

A `shipmate apply` reads the App apply checks of the cells it would apply (an
`auto` run also those it holds as attempted) the same way the post-merge run
reads those of the cells the merge left unapplied, and refuses the whole run
with `apply refused:` and the sentences of §A post-merge run refused an apply
check another run holds in progress, ending ``comment the same apply command
again (after an automatic apply, `shipmate apply`, which can also apply other
environments' pending cells)`` where
the post-merge run's end `re-run this post-merge run, which reports each cell
still not applied`. Two differ: a live run ends
``Wait for it to end, then comment the same apply command again (after an automatic
apply, `shipmate apply`, which can also apply other environments' pending cells).``, and an ended run that may
have applied the cell with its state not confirmed reads
``<cells> may have been applied by run <id> and their state is not confirmed; follow docs/troubleshooting.md section The apply step ran and its state is not confirmed, then return or complete each check as in docs/troubleshooting.md section Return an in-progress apply check by hand.``
Follow the same table, with the same apply command (after an automatic apply,
`shipmate apply`, which can also apply other environments' pending cells) in place of a
post-merge re-run: before a merge, that command applies a returned check. A
cell whose holding run ended without applying it applies on a bare or targeted
`shipmate apply`; an `auto` run holds it instead when that check is the cell's
newest and the run would otherwise apply it, and under a newer autoplan
re-plan check applies it like a bare apply (CONTRACT.md §`apply_mode: auto`, Attempted cells; §`⚪ held, an earlier apply run did not apply these cells`). An `auto` run
refuses the same way, over its attempted cells too; comment `shipmate apply`
once the remedy is done.

### Return an in-progress apply check by hand

Not for a check titled `State not confirmed` until you followed
[The apply step ran and its state is not confirmed](#the-apply-step-ran-and-its-state-is-not-confirmed),
which says when to return it. On a merged head, leave that check alone.

1. Wait until no shipmate run of the repository is unfinished, whatever its
   title: a plan or comment run can still dispatch an apply. This lists every
   run of the last 1,000 that has not completed or still awaits approval:

   ```bash
   gh run list --repo <owner>/<repo> --workflow shipmate.yml --limit 1000 \
     --json databaseId,status,conclusion,displayTitle \
     --jq '.[] | select(.status != "completed" or .conclusion == "action_required")'
   ```

   Cancel or delete a listed run that awaits approval; it may not end for
   days. Continue when the command prints nothing, and run it again right
   before step 4. The engine cannot hold off new runs for you: a shipmate run
   that starts after your last listing, until the apply of step 5 has applied
   the cell, can apply it beside that apply. Pull request pushes by people or by
   automation such as Dependabot, comments and re-runs start one, so pause them
   for that time.
2. Find out whether the cell's change was applied: read its recent apply runs, and
   compare the stack's state with the provider. Compare them also when you cannot
   read the run that holds the check. When the provider has an object the state
   does not hold, follow
   [The apply step ran and its state is not confirmed](#the-apply-step-ran-and-its-state-is-not-confirmed)
   first.
3. Mint an installation token of the shipmate App. Only the App that created a
   check run can update it, so neither `GITHUB_TOKEN` nor a personal token can.
   GitHub's flow signs a JWT with the App's private key and calls
   `POST /app/installations/<installation id>/access_tokens`.
4. With that token as `GH_TOKEN`, take each of the cell's apply checks that is
   `in_progress` on the head, and either return it to `queued`, so the next
   apply applies the cell:

   ```bash
   gh api -X PATCH repos/<owner>/<repo>/check-runs/<check id> -f status=queued
   ```

   or, only when the reviewed change is already applied and the state holds it,
   complete it:

   ```bash
   gh api -X PATCH repos/<owner>/<repo>/check-runs/<check id> \
     -f status=completed -f conclusion=success
   ```

   A newer check of the cell that a re-plan queued stays `queued`, and the
   next apply applies the cell from it. When the change is already applied
   and the state holds it, complete that newer check the same way too; when the
   cell should be applied again, leave it queued.
5. Before the merge, comment the same apply command again (after an automatic apply,
   `shipmate apply`, which can also apply other environments' pending cells). After
   the merge, a returned check stays open and the post-merge run refuses it:
   recover the cell as
   [`post-merge refused: not applied before this merge`](#post-merge-refused-not-applied-before-this-merge)
   says.
