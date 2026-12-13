# Getting started

This page wires shipmate into one repository, in four ordered tiers, using AWS as
the worked example. [`concepts.md`](concepts.md) explains what the engine then
does with that wiring.

## Before you start

- **A repository with Terramate stacks, every stack shipmate is to run tagged
  `env/<name>`.** The tag is how a stack declares its environment membership —
  no environment name ever appears in workflow YAML. Tag grammar:
  [`../CONTRACT.md`](../CONTRACT.md) §Tag grammar.
- **Nothing to set for the Terramate and OpenTofu versions.** Every job installs
  the defaults in [`../VERSIONS`](../VERSIONS) at the engine commit your workflow
  file pins. To run other versions, such as the ones you run locally, name them
  under `tools` in `.github/shipmate-config.yml` and merge it
  ([`../CONTRACT.md`](../CONTRACT.md) §Environment table). A version other than
  the default is untested by that engine release.
- **`gh` authenticated with admin on the repository.** Every tier creates
  environments, variables or rulesets.
- **A GitHub plan that carries the controls you intend to use.** On a private
  repository, environment required reviewers and wait timers need GitHub
  Enterprise, and rulesets and environments need Pro, Team or Enterprise.
  [`hardening.md`](hardening.md) §Plan prerequisites has the table.
- **Remote state you control, or a local backend materialized in the working
  tree.** AWS S3 is what [`aws.md`](aws.md) covers.
- **Each stack's `.terraform.lock.hcl` committed.** It pins provider versions,
  and without it every cell downloads its providers. Write it with `tofu init -backend=false`,
  then `tofu providers lock -platform=linux_amd64`, in each stack (no backend credentials
  needed). A CLI configuration setting `plugin_cache_may_break_dependency_lock_file = true`
  makes `tofu init` record only your platform's `h1:` hash, which the runner's cache cannot
  use; `tofu providers lock` reads the OpenTofu registry whatever the cache holds. A lock from
  Terraform, or from a provider mirror on another platform, does not serve the cache either.
  [`../CONTRACT.md`](../CONTRACT.md) §Terramate safeguards, "Lock files and the provider
  cache", has the conditions and the reasoning.

## Required — plan

This tier gets you a plan per changed stack × environment on every pull request,
and — because the engine plan workflow's `summary` job creates them — the pending
`shipmate / apply / <env> / <stack>` checks and the `shipmate / gate` commit status that
branch protection will require.

**This tier is not usable alone.** The `summary` job mints a GitHub App
installation token, so without the App it cannot mint one: no gate status and no
apply checks at all, and the run goes red.

Register and install the App first. [`github-app.md`](github-app.md) is the
one-time runbook. It is a prerequisite of this tier, not an optional extra.

### Quick path

`scripts/onboard` reconciles every tier on this page in one command. Run it
from inside the consumer checkout, with `gh` authenticated against that
repository, `terramate` on `PATH`, and an engine checkout sitting on a `vX.Y.Z`
release tag:

```bash
python <engine-checkout>/scripts/onboard \
  --app-id <app-id> --key shipmate-app.private-key.pem
```

Use `python3` where the platform has no `python` (macOS, Debian and Ubuntu
ship none by default).

`--key` is needed until the App key is on `shipmate-engine`; a later run can
leave it off.

It reads before it writes and creates or updates only what differs, so a second
run over a configured repository changes nothing. What it will not touch — an
environment carrying a protection it did not set, a ruleset it did not create —
it reports as a `differs` line and exits 2
([`troubleshooting.md`](troubleshooting.md) §What `scripts/onboard` reports).
Some disagreements are not reported but refused, before the first write and
with exit 1 rather than a `differs` line. A `SHIPMATE_APP_ID` repository variable
that differs from `--app-id` stops the run, because `--app-id` also pins the gate
ruleset to an App and a ruleset pinned to one the workflows do not use blocks the
default branch. So does a run without `--key` while
`shipmate-engine` holds no `SHIPMATE_APP_PRIVATE_KEY`. `--dry-run` reports every change and performs no write.

Three items check the whole tree before a run does:
`unmanaged stacks` names the stacks with no `env/*` tag and no `shipmate/local`
tag, `stack tags` the workload and slug refusals a plan would raise and the
workload tags that disagree with the table, and `drift sweeps` the cells no
drift file sweeps. A stack carrying both `shipmate/local` and an `env/*` tag, or
an `env/<name>` tag no environment can take, prints no item: the script stops
with the plan's refusal before the checklist. It marks each item `ok`, `todo` or
`cannot check` from what the run read, and only a `todo` prints what to do. The
items that can be `cannot check` are: the App installation, which only an App
JWT can read; the custom deployment protection rules on `shipmate-engine`, when
they cannot be listed; once a `CODEOWNERS` file exists, whether its entries
cover the IaC, the workflows, `/.github/shipmate-config.yml` and
`/.github/CODEOWNERS`, which is GitHub's matching; `drift sweeps`, when a drift
file's `tags` query cannot be read, or a stack carrying two `workload/*` tags or
two stack paths that slug alike leave no whole tree to cover; an
Actions-settings item whose read failed; and the event policy item, when a
policy read fails, the policy list or a policy is malformed or holds an
enforcement other than `active` or `disabled`, the policy list spans
more than one page, or a policy names a workflow path pattern or no workflow path
([`troubleshooting.md`](troubleshooting.md) §What `scripts/onboard` reports).

Branch, commit, push and pull request are yours: the script writes files and
stops. The tier sections below are the spec it implements — read them to know
what you are getting, and to configure a repository by hand instead.

### The table

Use `layout: tf_vars` when one stack configuration is deployed once per environment,
its state path built from `${var.env}` and `${var.region}`
([`../CONTRACT.md`](../CONTRACT.md) §Env model). `workspace` and `folder` exist for
repositories already laid out by OpenTofu workspace or by one directory per
environment and region.

Under `tf_vars`, a stack tagged into an environment with no entry, or with an entry that has
no region, is refused; under `workspace` or `folder` an `env/<name>` stack tag alone
makes an environment.

```yaml
# .github/shipmate-config.yml
layout: tf_vars

identities:
  dev:
    aws:
      plan: arn:aws:iam::9817:role/shipmate-plan
      apply: arn:aws:iam::9817:role/shipmate-apply

environments:
  dev-eu:
    region: eu-west-1
    identity: dev
```

Give the plan and apply paths separate roles: the plan path is reachable from
any branch ([`hardening.md`](hardening.md) §7–9).
[`../CONTRACT.md`](../CONTRACT.md) §Environment table has the schema,
including identities, per-workload roles, `workloads` and the order in which
to add one, and [`aws.md`](aws.md) §"The environment table" has a
per-workload example.

**The table has to be on the default branch before your first plan run.** The
engine reads it from the default branch, so a pull request that only adds the
table is refused by the branch it is compared against. Put it in the same
pull request as the workflow file and `.gitignore`. That pull request must change no stack:
its merge pushes to the default branch and runs `deploy`, and a changed stack
there has no plan run to apply from, so that deploy fails. The pull request
merges normally, because no ruleset requires `shipmate / gate`
yet. Re-run `scripts/onboard` after merging to create the gate ruleset; until
then `shipmate doctor` reports that no active ruleset requires the gate.

### The workflow file

A repository holds `shipmate.yml` and one drift file per sweep, from the two
fences below. `scripts/onboard` writes `shipmate.yml`, pinned; you save each
drift file yourself, under any name in `.github/workflows/`, and pin it.

A draft pull request's autoplan plans nothing, and `shipmate / gate` goes
pending with the draft reason. Mark the pull request ready, or comment
`shipmate plan`, which plans a draft; applies still refuse a draft.

The `shipmate` job passes a `runs_on:` input, `ubuntu-26.04-arm` in the fence,
which sets the runner of every engine job except nineteen that run neither
`terramate` nor `tofu` and stay on `ubuntu-slim`. The drift fence sets its own.
Set both to a label your account offers, such as `ubuntu-latest` for
x64; one it does not leaves those jobs waiting for a runner that never
arrives. [`aws.md`](aws.md) §Runner choice lists the jobs on each runner.

```yaml
name: shipmate
run-name: shipmate · ${{ inputs.verb || github.event.action || github.event_name }} pr=${{ inputs.pr_number || github.event.pull_request.number || github.event.issue.number }} ref=${{ inputs.ref }} comment=${{ inputs.comment_id }}
on:
  pull_request_target:
    types: [opened, synchronize, reopened, edited, ready_for_review, closed]
  issue_comment:
    types: [created]
  push:
    branches: [main]
  workflow_dispatch:
    inputs:
      verb:
        description: What to run (plan, apply, unlock or auto)
        type: choice
        options: [plan, apply, unlock, auto]
        required: true
      environment: {}
      ref: {}
      pr_number: {}
      comment_id: {}
permissions: {}
jobs:
  # Load-bearing id: every engine check name starts with it (`shipmate / plan / <env> / <stack>`).
  shipmate:
    uses: ship-iac/shipmate/.github/workflows/entry.yml@<engine-sha>  # see the latest release
    # Required: every engine job is capped by these; fewer kills the run with no log.
    permissions: { contents: read, checks: read, actions: read, issues: write, pull-requests: write, id-token: write }
    secrets:
      SHIPMATE_APP_PRIVATE_KEY: ${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}
      SHIPMATE_ENCRYPTION_KEY: ${{ secrets.SHIPMATE_ENCRYPTION_KEY }}
      # Keep even without a repository secret: it passes the `<env>-plan` / `<env>-apply`
      # environment's envelope through. Delete it and nothing arrives.
      SHIPMATE_SECRETS: ${{ secrets.SHIPMATE_SECRETS }}
    with:
      runs_on: ubuntu-26.04-arm
```

On a repository whose default branch is not `main`, change `branches: [main]`
to that branch; `scripts/onboard` writes the file that way.

Save the drift sweep from this second fence under any file name in
`.github/workflows/`, with `@<engine-sha>  # see the latest release` replaced by
`@<sha> # vX.Y.Z`, as `shipmate.yml`'s pin reads. Each sweep is its own file;
[`drift.md`](drift.md) §Scoping a sweep covers splitting the cells across
several:

```yaml
name: shipmate drift
on:
  schedule:
    - cron: "17 3 * * *"   # nightly, off-peak
  workflow_dispatch:
permissions: {}
jobs:
  drift:
    name: sweep
    uses: ship-iac/shipmate/.github/workflows/drift.yml@<engine-sha>  # see the latest release
    permissions:
      contents: read
      id-token: write
      actions: read
    secrets:
      SHIPMATE_APP_PRIVATE_KEY: ${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}
      SHIPMATE_ENCRYPTION_KEY: ${{ secrets.SHIPMATE_ENCRYPTION_KEY }}
      SHIPMATE_SECRETS: ${{ secrets.SHIPMATE_SECRETS }}
    with:
      runs_on: ubuntu-26.04-arm
```

**The two are coupled.** If you require `shipmate / gate` as a
branch-protection check — tier 3 — then applies have to happen pre-merge, because
the gate stays non-green while any `shipmate / apply / <env> / <stack>` check is pending. A
repository that only ever reaches the `deploy` job can never green the gate, so
the merge that would trigger it deadlocks. Post-merge deploys alone are
therefore sufficient only for a repository that does *not* require the gate.

## Required — enforce the gate

Require the status check `shipmate / gate` (verbatim) on the default branch, and
only that check. It is a commit status, not a check-run — a
`required_status_checks` entry matches a commit status by `context` exactly as it
matches a check-run. The ruleset must also pin `integration_id` to the shipmate
App's numeric id (`SHIPMATE_APP_ID`), so that a status of that name posted by any
other identity does not satisfy the rule.

[`branch-protection.md`](branch-protection.md) has the pasteable ruleset and the
gate's state table. Configure it from there, after the pull request adding
`.github/workflows/shipmate.yml` merges: a ruleset created earlier blocks that
pull request, which cannot produce the gate.
`scripts/onboard` creates a `shipmate-gate` ruleset carrying that one rule; the
`pull_request`, `non_fast_forward` and `deletion` rules on that page stay a
choice you make, so that a repository already carrying a `pull_request` rule
does not end up with a conflicting second one. To add them, follow
[`branch-protection.md`](branch-protection.md) §Reproducible ruleset, and leave
the `pull_request` rule out of the body when another ruleset already carries
one.
