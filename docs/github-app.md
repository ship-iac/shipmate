# GitHub App setup (one-time)

A prerequisite of [`getting-started.md`](getting-started.md#register-and-install-the-app)
§Register and install the App, not an optional extra: without the App a plan run cannot
mint a token, so no gate status and no apply checks.

shipmate's comment-ops path (`shipmate apply <env>` in a PR comment) needs a
private GitHub App to mint a short-lived `workflow_dispatch` token. A dispatch
needs `actions: write`, and the engine's comment-ops job grants its
`GITHUB_TOKEN` only `actions: read`: the write permission exists only in the
App token the dispatch step mints once the command is authorized. The same App
also authors every apply check, the `shipmate / gate` commit status, the
plan, doctor and apply result comments and drift issues, and writes the cell lock
refs — installation tokens minted
fresh per job, never a long-lived credential in the workflow. The bot
identity is derived automatically from the App name once it's registered, so
an App named `shipmate-acme` comments as `shipmate-acme[bot]`.

This is a runbook, not a tutorial: run the commands in order. Steps 1–4 are
once per owning organization or personal account: register the App and install it, selecting the repositories
it may act on. Steps 5–6 onboard one repository, and are written for the
repository you are setting up now. `scripts/onboard` performs both, plus the rest
of that repository's setup. Onboarding several at once is that script in a
loop — see the appendix.

## Prerequisites

- `gh` CLI, authenticated as an org owner or, for a repository of a personal account, as that
  account (`gh auth status`).
- HTTPS to `api.github.com`: the manifest conversion is a plain POST through the environment's
  proxy (`HTTPS_PROXY`) and Python's CA store, not `gh`'s host or CA settings.
- Admin rights on the org that will own the App; for a repository of a personal account, sign in
  as that account.
- This repo checked out locally (`app/manifest.json` is read by the steps below).

## 1. Register the App

GitHub App registration via a manifest is a browser POST, not an API call, and
GitHub answers it with a redirect carrying a single-use `code`. One command
does the whole leg:

```bash
python scripts/register-app \
  --name shipmate-<owner> \
  --repo <owner>/<your-repo> \
  --out shipmate-app.private-key.pem
```

Use `python3` where the platform has no `python` (macOS, Debian and Ubuntu
ship none by default).

It builds the self-submitting form from `app/manifest.json`, opens it in your
browser, and receives GitHub's redirect on a loopback listener it started
first, so the `code` never leaves the machine and there is nothing to copy.
Confirm the registration in the GitHub UI when the browser lands on it; the
terminal continues by itself. §2 covers what the command then stores.

`--repo` does two jobs. Its owner half is the organization or the personal
account the App is registered under, and the whole value is the repository
`SHIPMATE_APP_ID` is written to. The command reads the owner's account type
before it opens the browser. For a personal account the browser must be signed
in as that account. After the conversion it compares the App's owner with the
`--repo` owner, ignoring case, and refuses a mismatch, or an answer that names
no owner, before it writes the key or the variable. Delete that App in the
settings of the owner GitHub reported (the refusal's "created under"), or,
when it reported none, of the account it was registered under, then run again to
register from the `--repo` owner's App settings: signed in as that account for
a personal account, or as an owner of the organization for an organization. Any
other account type is refused: register the App by hand in that account's
settings.

**Edit the name.** GitHub App names are unique across all of GitHub, and
`ship-iac` already holds `shipmate`, so a verbatim paste is rejected with "Name
has already been taken" — after the browser POST, which is a slow way to find
out. `app/manifest.json` therefore ships `shipmate-<your-org>` as a placeholder,
and `--name` overrides it. Later sections' App-settings URLs
(`.../settings/apps/shipmate`) name the App you registered, so substitute
accordingly.

The knock-on is already handled: the bot identity is derived from the App name,
so a renamed App comments as `shipmate-<owner>[bot]` rather than
`shipmate[bot]`, and no lookup names a hardcoded login. Among them: the plan
and doctor comments are looked up by their marker plus a `Bot` comment author,
and the gate read takes the App's slug from its token mint, reads the bot user
`<slug>[bot]`, and counts only the `shipmate / gate` statuses that user created.

The manifest's `redirect_url` (`http://127.0.0.1:8723/callback`) is a working
default for anyone hand-building the form instead; `register-app` overrides it
with the port its listener actually bound.

## 2. What step 1 stored

The command in step 1 converts the captured code
(an unauthenticated `POST https://api.github.com/app-manifests/<code>/conversions`) and
then stores two things:

- `SHIPMATE_APP_ID` — a repository variable on `--repo`, the repository you
  are setting up. The app id is not a secret.
  It also prints it, as `App created: id=… slug=…`.
- The private key — the file named by `--out`, which must not already exist:
  the command refuses rather than overwrite, because the key it replaced could
  never be minted again. It is created mode `0600` on Linux and macOS. On
  Windows the mode is not applied at all — the file inherits the directory's
  ACLs — so run the command from a directory only you can read.

**No repository secret is created.** Nothing else on this page creates one
either: a repository secret is readable by any workflow on any branch, while the
`shipmate-engine` environment secret §5 and §6 place the key in is scoped to one
ref. That difference is the whole key-exposure boundary; §Key-exposure boundary
states it in full. A repository secret of that name, or an organization secret
available to this repository, also reaches every cell's `apply` job, because the
waves pass the key through, and every cell's `apply` job refuses at its first
step, before checkout: keep the key only on `shipmate-engine`.

Keep the `--out` file: §6 reads it for every consumer repository, and `gh`
cannot read a secret's value back once set. Shred it once every repository has
it (`shred -u shipmate-app.private-key.pem` or equivalent). If you lose it
before then, generate a replacement — App settings → Private keys →
Generate a private key — rather than re-registering. An App holds several
keys and each one mints valid tokens, so generating one invalidates nothing.

## 3. Upload a logo (optional but recommended)

The manifest flow leaves the App with GitHub's default gray-box avatar. To
give it a recognizable identity in check-run lists, PR comments, and the
installations page: App settings (`.../settings/apps/shipmate`) → Display
information → Upload a logo. Purely cosmetic — everything above works
without it.

## 4. Install the App

Registration and installation are separate. One installation per organization or
personal account covers every repository that runs shipmate's comment-ops and dispatch:

```
https://github.com/organizations/<org>/settings/apps/shipmate/installations
```

Click `Install`, choose `Only select repositories`, then pick every IaC
repository shipmate will serve. A repository added later is an edit to that
selection on the same page, not a second installation. `All repositories` also
works and widens nothing the App can do — its permission set is the manifest's
either way — but the selection is the record of which repositories are shipmate
consumers, and the key is authority over every one of them (§Key-exposure
boundary).

For a personal account, install from the App's **Install App** page (App
settings → Install App). `https://github.com/settings/installations` lists the
installed Apps; a later selection edit is that App's **Configure** button there.

## 5. Create the `shipmate-engine` environment

`SHIPMATE_APP_PRIVATE_KEY` is a secret on this environment, never a repository
or org secret. §Key-exposure boundary explains why that scoping is what keeps the
key out of a branch-authored workflow. A repository or org copy makes every
cell's `apply` job refuse at its first step, after the environment's protection
rules pass, before checkout. Create it once in
your repository, with a deployment branch policy naming exactly the default
branch — or run
`scripts/onboard`, which creates it, scopes it, and does §6 as well
([`getting-started.md`](getting-started.md) §Run onboard):

```bash
REPO=<owner>/<repo>

DEFAULT_BRANCH=$(gh repo view "$REPO" --json defaultBranchRef --jq .defaultBranchRef.name)
if [ -z "$DEFAULT_BRANCH" ]; then
  echo "could not read $REPO's default branch — creating nothing" >&2
  exit 1
fi
gh api -X PUT "repos/$REPO/environments/shipmate-engine" --input - <<'JSON'
{ "deployment_branch_policy": { "protected_branches": false, "custom_branch_policies": true } }
JSON
gh api -X POST "repos/$REPO/environments/shipmate-engine/deployment-branch-policies" \
  -f name="$DEFAULT_BRANCH"
```

The guard matters, and it has to come before the `PUT`: a typo'd name or a
repository you cannot read leaves `DEFAULT_BRANCH` empty, and without it the
`PUT` has already created the environment with `custom_branch_policies: true`
while the `POST` writes a policy named `""` (or 422s). Either way the environment
admits no ref and fails closed: every job binding `shipmate-engine` is refused,
starting with the plan run's `summary`, so no `shipmate / gate` status or apply
check is written and comment commands go unanswered. Re-running this against an already-onboarded
repository makes the `POST` fail with "name has already been taken", which is
harmless — the policy is already there.

Reading the default branch rather than hardcoding `main` is the point: the
policy must name that repository's own default branch, and a policy naming a
branch that does not exist fails closed the same way.

No reviewers on this environment — it exists to scope a secret to a ref, not
to gate a human decision (`docs/hardening.md` #16). `shipmate doctor` checks
both that this environment exists and that its policy actually names the
default branch.

No custom deployment protection rule either. Every engine job binds this
environment with `deployment: false`, so it creates no deployment, and GitHub
fails such a job when the environment has a custom deployment protection rule.
`scripts/onboard` reports an enabled one.

**What this costs across N repositories.** Key *creation* is per App, not per
repository: `docs/hardening.md` #13 asks for one App per trust domain, and one
key serves every repository in it. Placement is per repository either way. The
alternative, an org secret with `--visibility selected`, needs its repository
list edited for each new repo. So onboarding a repository under this scoping is
three API calls — the `PUT` and the `POST` above plus the `gh secret set --env`
in §6 — against one repository-list edit per repository for the org secret, whose
value itself is written once for the whole org. Rotation becomes N
`gh secret set --env` writes instead of that one org-secret write. Both scale as
loops — the appendix loops `scripts/onboard` over the checkouts.

## 6. Propagate credentials

Each consumer repo needs the app id and key from step 1. `gh` cannot
read back a secret's value once set (GitHub never exposes it), so this step reads
the `shipmate-app.private-key.pem` step 1 wrote. Keep that file until every
consumer repo has it. `scripts/onboard` does all of this, and additionally
deletes any repository-level copy of the key.

```bash
REPO=<owner>/<repo>
APP_ID=<app-id-from-step-1-output>

KEY=$(cat shipmate-app.private-key.pem)
if [ -z "$KEY" ]; then
  echo "shipmate-app.private-key.pem is missing or empty — not touching the repository" >&2
  exit 1
fi

gh variable set SHIPMATE_APP_ID --repo "$REPO" --body "$APP_ID"
gh secret set SHIPMATE_APP_PRIVATE_KEY --repo "$REPO" --env shipmate-engine \
  --body "$KEY"
# The environment secret is only scoping if no repository secret of the same
# name survives it: an environment secret is withheld from jobs that do not name
# the environment, but a repository secret is readable by any workflow on any
# branch without naming anything. Ignore the error when there was none.
gh secret delete SHIPMATE_APP_PRIVATE_KEY --repo "$REPO" 2>/dev/null || true
```

**Confirm the repository secret is gone.** `shipmate doctor` cannot see it:
listing a repository's secrets needs a permission the App manifest does not
declare, so doctor reports all clear on a repository whose environment is shaped
correctly while the key is still branch-readable (`docs/hardening.md` #16).
While that copy survives, every cell's `apply` job refuses at its first step and
names the secret. Check now:

```bash
gh secret list --repo "$REPO"
```

`SHIPMATE_APP_PRIVATE_KEY` must not appear in that output; it should appear only
under the environment (`gh secret list --repo "$REPO" --env shipmate-engine`).

`SHIPMATE_APP_PRIVATE_KEY` must not be an organization secret available to this
repository: it would reach every cell's `apply` job, which refuses. Environment
secrets are scoped to one repository's environment, so it is set per repository
as above, and step 5 runs in every consumer repository.

## 7. Rotate the private key (on suspicion of compromise)

1. In the App settings (`.../settings/apps/shipmate`), under `Private keys`,
   click `Generate a private key`. GitHub downloads a new PEM; the old key(s)
   remain valid until you delete them.
2. Store the new key everywhere it's used:

   ```bash
   REPOS="<owner>/<repo> <owner>/<repo>"   # every repository the App is installed on

   KEY=$(cat new-key.pem)
   if [ -z "$KEY" ]; then
     echo "new-key.pem is missing or empty — not touching any repository" >&2
     exit 1
   fi

   for REPO in $REPOS; do
     gh secret set SHIPMATE_APP_PRIVATE_KEY --repo "$REPO" --env shipmate-engine \
       --body "$KEY"
   done
   ```

   One new key, written N times — the key is not regenerated per repository.
   Read it once, before the loop, and abort when it is empty: a `cat` of the
   wrong filename inside the loop expands to the empty string, and
   `gh secret set --body ""` then succeeds N times and destroys the working key
   in every consumer repository. Step 3 deletes the old key next, so no App token
   could be minted anywhere — no `shipmate / gate` status gets written and every
   open pull request blocks on a required check that cannot arrive.
3. Back in App settings, delete the old private key so it can no longer
   mint tokens.
4. Shred the local PEM file (`shred -u new-key.pem` or equivalent) once it's
   stored in secrets.

## Reference: what the App can and can't do

- Permissions: `actions: write`, `pull_requests: write`, `contents: write`,
  `checks: write`, `statuses: write`, `issues: write`, `environments: read`
  (doctor's plan-environment secret listing — names only; no GitHub API returns
  a secret's value, and this permission cannot write one).
- `contents: write` writes the cell lock refs, `refs/shipmate/locks/…`
  ([`../CONTRACT.md`](../CONTRACT.md) §Cell locks). Only the mints that write a
  lock request it, plus `shipmate doctor`'s probe of the whole permission set,
  whose token nothing reads. A token holding it cannot add a file under
  `.github/workflows` (the contents API and a git-data tree both answer 403) and
  cannot move the default branch under its ruleset (422); probed 2026-10-24.
- The App mints a fresh installation token per job and authors every
  `shipmate / apply / <env> / <stack>` check (create pending, completed by the `save` job
  of the cell that applied it, or by the stage's `complete` job when the
  stage's `entry` job or one of its cells failed or was cancelled, or a `save`
  could not write it), the
  `shipmate / apply run` and `shipmate / plan run` checks that show an apply
  or a dispatched plan run is running, the
  aggregate `shipmate / gate` commit status, the plan comment (a new one per
  plan), the `shipmate doctor` report, the apply result comments (posted by
  the apply run's `summary` job, or a one-cell run's `save` job), the outcome
  reply of a plan or apply run that ends without its result, the queue reply
  of an apply run, the reply telling an apply run which run it waits behind,
  and drift issues. It cancels a pull request's stale apply
  runs ([`../CONTRACT.md`](../CONTRACT.md) §Comment-ops, "One apply run per pull
  request"). With the same `pull_requests: write` token it minimizes its earlier
  plan comments as outdated (GraphQL `minimizeComment`) after posting a new
  one. Nothing minimizes a `github-actions[bot]` reply. The plan matrix
  job's own `shipmate / plan / <env> / <stack>` auto check-run stays on the
  `github-actions` identity — it's the job's own check-run, not
  something a separate API call creates, so there's nothing for the App to
  author there. On an on-demand plan the App does author a copy of it: a
  dispatched run's job checks attach to the ref it was dispatched on, so
  they are mirrored onto the pull request head (`checks: write`, already
  granted for the apply checks).
- No webhook events (`default_events: []`, `hook_attributes.active: false`) —
  comment-ops is triggered by `on: issue_comment` in the consumer repo's own
  workflow, not by the App receiving a webhook.
- Not public (`public: false`) — this App is installed only on repos the owning
  account controls.

## Re-approve after permission changes

`app/manifest.json` is read once, when `scripts/register-app` creates the App.
When a release adds a permission to its `default_permissions`, add the same
permission in the registered App's settings (Permissions & events) and save.
GitHub puts the wider grant in a pending request that the owning account approves.
For an organization, an org owner opens:

```
https://github.com/organizations/<org>/settings/apps/shipmate/installations
```

Open the installation, review the pending permission request, and Accept
it. For a personal account, the account itself approves the request from
`https://github.com/settings/installations` → the App's **Configure**. Until
that happens, API calls using the new scopes (e.g. the App's
`statuses: write` gate POST) fail with a permission error even though the
manifest and the installed App's token both look correct. The gap is the
un-approved request, not a code or config bug. A mint that requests the new
scope fails outright, so what breaks is whatever requests it. `shipmate doctor`
mints a token requesting the manifest's whole set and reports that mint failing
on any missing permission. A scope the plan run's `summary` mint requests stops
every plan run writing apply checks or a `shipmate / gate` status. An App or
installation without `contents: write` still runs plans, but every mint that
writes a cell lock fails: every `shipmate apply` refuses at its `lock` job, or on
a one-lane run at its first stage's `entry`, and
the `release` job, the post-merge run's lock release and `shipmate unlock <env> --evict`
fail. `--evict`'s mint also requests `actions: read`, to list the lock holders'
live runs; the manifest's `actions: write` covers it.

## Key-exposure boundary

**Why this exists at all:** a server-hosted GitHub App keeps its private key on
its own service, so the key is never in reach of the repository's contributors.
shipmate has no service, so the key lives in your repository — which makes
*where* it lives in the repository the entire security boundary. That is the
trade the README's "Why setup is not two clicks" section describes, stated
concretely below.

`SHIPMATE_APP_PRIVATE_KEY` is a secret on the `shipmate-engine` GitHub
Environment, not a repository or org secret. That environment's deployment
branch policy is a custom policy naming the default branch only
(`docs/hardening.md` #16; `shipmate doctor` checks both that the environment
exists and that its policy actually says so). GitHub evaluates a deployment
branch policy against the ref the triggering job runs at, which is what does the
actual work here:

- **On the plan path the workflow file holds the line, not the deployment branch
  policy.** Under `pull_request_target` *every* job in the plan run, the
  checkout-bearing `plan` matrix job included, evaluates at
  `refs/heads/<base>` and therefore satisfies the policy. And the `plan` job's
  `environment:` is branch-authored data: it is `matrix.env_binding`, which
  `build-matrix` derives from `env/*` Terramate tags in the head checkout, so a
  pull request picks the environment its plan cells bind (`<env>-plan`, or the
  bare `<env>` for a `split: false` entry). Detect refuses the name
  `shipmate-engine`, so no plan cell binds the engine's own environment. What makes
  the rest inert is that the whole job graph is engine-owned: `secrets.SHIPMATE_APP_PRIVATE_KEY`
  is named only in the `claim`, `retarget`, `progress`, `defer`, `defer-auto`, `summary`, `gate-hold` and `outcome` jobs of engine `plan.yml`,
  none of which checks anything out, and a branch author cannot edit that file. The consumer's `shipmate.yml`
  names the secret in the `shipmate` job's `secrets:` block, and
  `pull_request_target` runs the base copy of that file rather than the pull
  request's own. A dispatched `shipmate plan` is the same shape one ref along:
  every job evaluates at the ref the dispatch named (the default branch) and
  runs that copy of the file. That one file holds every trigger, so which engine
  job runs is decided by `entry.yml`'s `if:` expressions at the engine commit the
  base or default-branch copy pins — never by anything the pull request writes.

  **The constraint that follows: no job in engine `plan.yml` other than
  `claim`, `retarget`, `progress`, `defer`, `defer-auto`, `summary`, `gate-hold` and `outcome` may reference a `shipmate-engine` secret.** Adding one hands it to a
  plan cell whose environment the branch chooses.
  `scripts/tests/test_cells_hold_no_app_key.py` is the guard.
- **A `push` to a non-default branch cannot reach the key.** Measured, not
  inferred: such a job is refused before its first step, because a branch ref
  matches no pattern the policy names.
- **A `pull_request` job cannot reach the key either.** This follows from its
  ref and was not measured: whatever `environment:` its workflow file declares,
  its ref is `refs/pull/<n>/merge`, which no pattern the policy names matches.
  `pull_request_target` is the one pull-request-side trigger that does satisfy
  the policy, which is why the plan path's trust conditions are engine-owned.
- **The jobs that can reach the key all run at the default-branch ref.** The
  autoplan reaches the `plan` job through `pull_request_target`, which evaluates
  at the base branch ref rather than the pull request head, so its trusted
  `summary` job — inside the engine's reusable `.github/workflows/plan.yml` —
  satisfies the policy. The other trigger that reaches it, the
  `workflow_dispatch` a commented `shipmate plan` sends, is dispatched on the
  default branch and satisfies the policy the way `push` does; the dispatch body
  states the verb and a pull request number, and no ref a commenter picks decides
  which workflow file runs.
  It reads the key from this environment, which resolves in the *calling*
  repository, so the caller passes the secret by name and holds nothing itself
  (that is also what makes a consumer in another organization work). The apply and
  post-merge paths reach the key the same way: a `workflow_dispatch` on the default
  branch, which comment-ops sends and any workflow's own `GITHUB_TOKEN` can also
  send, or `push` to the default branch. Either way the run executes only the
  default branch's workflow code, and `apply-run.yml`'s `review` job binds an apply
  dispatch's inputs to its pull request (`CONTRACT.md` §Comment-ops). The unlock
  dispatch reaches no key (`docs/hardening.md` names its residual). The
  `release` job reaches it on `pull_request_target` `closed`, at the base branch
  ref like the autoplan, and checks out nothing either: it reads only the event
  payload (`docs/hardening.md` §Contributors without push access). Comment-ops'
  `ops` job reaches it on `issue_comment`, which evaluates at the default
  branch's tip, never a pull request head. The drift `issues` job reaches it on
  a scheduled or manually dispatched run, which evaluates at the default branch.
- **The plan-run jobs that hold the key run no consumer repository content.**
  `claim`, which runs only on a commented `shipmate plan` dispatch, `progress`,
  which runs only on a `workflow_dispatch` and carries `summary`'s fork clause, `defer`,
  which skips at job level on a payload whose head repository id is not this
  repository's and whose
  first step refuses a head repository other than this one before any step uses
  the key, `defer-auto`, which carries `summary`'s fork clause and runs only on a
  ready-for-review run's first attempt after
  `defer` named an earlier plan run, the `summary` job, `gate-hold`, which runs only in a
  run that was not cancelled, and then when `summary` ended `cancelled` or `failure`, or
  was skipped beside a `facts` and a `detect` that both succeeded on a different
  head or base branch, which a fork's run never reaches because `detect` refuses a
  fork's head, and `outcome`, which carries `summary`'s fork clause,
  check out nothing, and a consumer
  cannot add a checkout: they call the workflow, they do not own its steps.
  Reaching the key from a pull-request-side trigger is safe only in that shape —
  see `docs/hardening.md` §Contributors without push access.
- **The plan-text digest is authored in that job, and does not widen the
  boundary.** The `summary` job hashes the whole `plan.txt` it already downloads
  for the plan comment and the apply checks: reading author-produced data is not
  executing it, and no new secret enters the job. Re-rendering the plan there instead of
  hashing it was rejected for exactly this reason — the render needs the plan
  artifact decrypted, which would put `SHIPMATE_ENCRYPTION_KEY` in the job that
  holds the App key.
- The *token* minted from the key is still readable in plaintext by any step
  in the job that mints it — the environment
  boundary controls which jobs can mint one, not what a job does with it
  once minted. The `integration_id`-pinned gate ruleset
  (`docs/branch-protection.md`) is what defends against a token minted inside
  one of those trusted jobs being used to forge a `shipmate / gate` status
  (via a supply-chain compromise reached through that job), and against any
  *other* identity — `GITHUB_TOKEN`'s `github-actions` identity, or a
  different GitHub App — posting a status under the same context, which
  without the pin would satisfy the required check outright.
- The `summary` job's `if:` is load-bearing rather than belt-and-braces. It
  refuses when the head repository the `facts` job resolved differs from
  `github.repository`, and an empty value — what a failed `facts` job yields —
  refuses too; no trigger rescues either. The head repository is produced one
  job earlier in the same engine-owned file, so nothing a consumer writes can
  weaken it. Under `pull_request_target` a fork's pull request *does* reach the
  base ref, so nothing else would stop that job. Being on the job, a refusal
  never enters the environment.
- A draft is not refused there. A draft's autoplan skips its plan jobs, enters
  `shipmate-engine` like any other plan run, and the `summary` job writes
  `shipmate / gate` pending with the draft reason. The run creates no apply
  check, so `gate-refresh` has nothing to green that status over, and the draft
  status is written only on a head that carries no gate status yet, so a draft
  run never replaces an earlier gate. A *requested* plan of a draft does run,
  and `on-demand` is how the caller says so.

What none of this defends against is a change to the trusted workflow files
themselves — the consumer's `shipmate.yml` and drift workflow files, and the engine's `plan.yml`,
`apply.yml` and the rest — landing on the default
branch, where they *would* satisfy the environment's policy. That path runs
through an ordinary pull request and merge — no `pull_request`- or
`pull_request_target`-triggered job that checks out branch content is ever in a
position to skip review and reach the key directly. The backstop there is
`require_code_owner_review` on the branch ruleset (`docs/hardening.md` #4): a
GitHub App cannot be a CODEOWNER, so the App itself can never approve a change
to its own trust boundary — a human owner has to.

Push access to a consumer repository is still meaningful authority: it lets
someone author the pull request that proposes such a change and, on a
sole-maintainer repository with `required_approving_review_count: 0`, merge
it too (see `docs/hardening.md` §1 and §3–5). It is not, by itself, enough
to read the key outright.

## Appendix: onboarding several repositories at once

First add every repository to the installation's selection (§4, one page, no
loop). Then run `scripts/onboard` once per consumer checkout. The script is the
one implementation of §5 and §6: a second, hand-written loop drifts from it, and
a repository configured by a drifted loop looks onboarded while the App key sits
on an environment that admits any ref.

Each run needs the engine checkout on a `vX.Y.Z` release tag, `terramate` on
`PATH` in the consumer checkout — the environment set is its `env/<name>` tags
together with the `environments` entries of its `.github/shipmate-config.yml` — and
`gh` authenticated with admin on that repository. It refuses rather than
half-configuring when one of those is missing.

```bash
ENGINE=<path-to-engine-checkout>    # on a release tag
CHECKOUTS="<path>/<repo> <path>/<repo>"
APP_ID=<app-id-from-step-1-output>
KEY=$PWD/shipmate-app.private-key.pem

for DIR in $CHECKOUTS; do
  echo "== $DIR"
  ( cd "$DIR" && python "$ENGINE/scripts/onboard" --app-id "$APP_ID" --key "$KEY" )
done
```

The subshell is what keeps the loop where it started: the script reads the
repository from `gh` and the environments from the working directory, so a `cd`
that leaked would reconcile the previous repository a second time. `$KEY` is
absolute for the same reason.

Read the output, not the exit codes. A run exits 0 when nothing differs (a
`cannot check` or `todo` line included), and 2 when something differs and it was
left alone — but `argparse` also exits 2 on a usage error, so a loop branching
on 2 cannot tell a drifted repository from a mistyped flag. Add `--dry-run` for
a first pass that reports what every repository would get and writes nothing.

Each run ends with the checklist of what it does not set, each item marked `ok`,
`todo` or `cannot check` from what the run read.
[`troubleshooting.md`](troubleshooting.md) §What `scripts/onboard` reports lists the items.

Then confirm, per repository, that no repository-level
`SHIPMATE_APP_PRIVATE_KEY` survived — `shipmate doctor` cannot check this for
you (§6). The script deletes one and reports the deletion, so this reads back
what the run claims:

```bash
for DIR in $CHECKOUTS; do
  echo "== $DIR"
  ( cd "$DIR" && gh secret list )
done
```

**Trademarks.** Terramate is a trademark of Terramate GmbH; Terraform is a
trademark of HashiCorp; OpenTofu is a project of the Linux Foundation. shipmate
is an independent project and is not affiliated with, endorsed by, or sponsored
by any of them; their marks are used only to identify the tools shipmate works
with.
