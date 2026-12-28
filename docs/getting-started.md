# Getting started

This page takes a repository of Terramate stacks to its first applied pull request, on AWS, Google
Cloud or Azure, in the order each step needs the one before. [`setup-reference.md`](setup-reference.md) has the settings
behind each step; [`concepts.md`](concepts.md) explains what the engine does with the wiring, and
[`hardening.md`](hardening.md) the settings that bound who can make it act.

| Step | Done when |
| --- | --- |
| 1. [Prepare the repository](#before-you-start) | Every stack to run has an `env/<name>` tag and a committed lock file |
| 2. [Register and install the App](#register-and-install-the-app) | You have its id and key file, and the App is installed on the repository |
| 3. [Write the table](#write-the-table) | `.github/shipmate-config.yml` has a `layout` and, under `tf_vars`, an entry with its own `vars` per environment |
| 4. [Run onboard](#run-onboard) | The encryption key is set, and the checklist items that section says to resolve are |
| 5. [Merge the setup pull request](#merge-the-setup-pull-request) | `shipmate.yml` and `shipmate-config.yml` are on the default branch |
| 6. [Create the gate ruleset](#create-the-gate-ruleset) | A second `onboard` run reports the lines that section lists |
| 7. [Open your first infrastructure pull request](#open-your-first-infrastructure-pull-request) | `shipmate / gate` is `success` and the pull request merges |

## Before you start

- **A repository with Terramate stacks, every stack shipmate is to run tagged
  `env/<name>`.** The tag is how a stack declares its environment membership —
  no environment name ever appears in workflow YAML. Tag grammar:
  [`../CONTRACT.md`](../CONTRACT.md) §Tag grammar.
  A stack without the tag stays unmanaged until a pull request tags it
  ([`setup-reference.md`](setup-reference.md) §Untagged stacks and declared environments).
- **Python 3.12 or later with PyYAML, `terramate` on `PATH`, and a shipmate checkout on release tag
  `v0.65.0` or later**, for `scripts/onboard`. A `gcp` identity needs `v0.71.0` or later, an `azure` identity
  `v0.74.0` or later.
- **Nothing to set for the Terramate and OpenTofu versions.** Every job installs
  the defaults in `VERSIONS` at the engine commit your workflow file pins
  ([`main`'s copy](https://github.com/ship-iac/shipmate/blob/main/VERSIONS)). To run other versions, such as the ones you run locally, name them
  under `tools` in `.github/shipmate-config.yml` and merge it
  ([`../CONTRACT.md`](../CONTRACT.md) §Environment table). A version other than
  the default is untested by that engine release.
- **`gh` authenticated with admin on the repository.** `scripts/onboard` creates
  environments, variables, secrets and rulesets.
- **A GitHub plan that carries the controls you intend to use.** On a private
  repository, environment required reviewers and wait timers need GitHub
  Enterprise, and rulesets need Pro, Team or Enterprise. A private repository on
  GitHub Free runs shipmate without merge enforcement: every writer is trusted
  with the App key and each environment's apply privileges.
  [`hardening.md`](hardening.md) §Plan prerequisites has the table.
- **Remote state you control.** [`aws.md`](aws.md) covers S3,
  [`gcp.md`](gcp.md) a `gcs` backend and [`azure.md`](azure.md) an `azurerm` one.
- **For stacks in a cloud, an account per path.** For AWS, the OIDC provider and the plan and apply roles of
  [`aws.md`](aws.md) §GitHub OIDC. For Google Cloud, the pool, the service accounts and their
  access of [`gcp.md`](gcp.md), up to its §The environment table. For Azure, the applications and
  their access of [`azure.md`](azure.md), up to its §The environment table. The remaining sections
  of both need the GitHub Environments and the workflow file this page creates.
- **Each stack's `.terraform.lock.hcl` committed.** It pins provider versions,
  and without it every cell downloads its providers. Write it with `tofu init -backend=false`,
  then `tofu providers lock -platform=linux_amd64`, in each stack (no backend credentials
  needed). A CLI configuration setting `plugin_cache_may_break_dependency_lock_file = true`
  makes `tofu init` record only your platform's `h1:` hash, which the runner's cache cannot
  use; `tofu providers lock` reads the OpenTofu registry whatever the cache holds. A lock from
  Terraform, or from a provider mirror on another platform, does not serve the cache either.
  [`../CONTRACT.md`](../CONTRACT.md) §Terramate safeguards, "Lock files and the provider
  cache", has the conditions and the reasoning.

## Register and install the App

Register the App with `scripts/register-app` from the shipmate checkout and install it on this
repository ([`github-app.md`](github-app.md) steps 1 and 4). For a repository owned by a personal
account, `--repo` names that account, the browser must be signed in as it, and the App is installed
from its **Install App** page. Give `--out` an absolute path in a directory only you can read,
outside both checkouts. Note the id in the `App created: id=…` line it prints: that id is
`--app-id` and the key file is `--key` in [§Run onboard](#run-onboard), which places the key on
`shipmate-engine`. Without the App a plan run cannot mint a token, so it posts no
`shipmate / gate` status and no apply checks.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../assets/img/screenshots/app-install-dark.png">
  <img alt="The App's Repository access on GitHub: Only select repositories is chosen, and five sample repositories are listed" src="../assets/img/screenshots/app-install.png">
</picture>

## Write the table

Use `layout: tf_vars` when one stack configuration is deployed once per environment,
its state path built from `${var.env}` and `${var.region}`
([`../CONTRACT.md`](../CONTRACT.md) §Env model). `workspace` and `folder` exist for
repositories already laid out by OpenTofu workspace or by one directory per
environment and region.

```yaml
# .github/shipmate-config.yml
layout: tf_vars   # or workspace, or folder

identities:
  dev:
    aws:
      region: eu-west-1
      plan: arn:aws:iam::9817:role/shipmate-plan
      apply: arn:aws:iam::9817:role/shipmate-apply

environments:
  dev-eu:
    vars: {TF_VAR_env: dev-eu, TF_VAR_region: eu-west-1}
    identity: dev
```

`tf_vars` derives no variable: each environment sets the variables that tell it apart in its
`vars`. `workspace` derives `TF_WORKSPACE`, and `folder` derives nothing, its leaves fixing
environment and region by path. `aws.region` is the region the credentials step authenticates in;
it becomes the cell's `AWS_REGION`, so set the region explicitly on every provider and backend.
On Google Cloud the identity holds a `gcp` block instead, which names a workload identity provider and two
service accounts and no region: [`gcp.md`](gcp.md) §The environment table has that example.
On Azure it holds an `azure` block, which names a tenant, a subscription and two client ids:
[`azure.md`](azure.md) §The environment table.

Under `tf_vars`, a stack tagged into an environment with no entry, or with an entry whose `vars`
holds no non-empty value, is refused, and so are two entries setting the same `vars`; under
`workspace` or `folder` an `env/<name>` stack tag alone makes an environment.

Give the plan and apply paths separate roles, service accounts or Azure clients: the plan path is reachable from
any branch ([`hardening.md`](hardening.md) §7–9).
[`../CONTRACT.md`](../CONTRACT.md) §Environment table has the schema,
including identities, per-workload accounts, `workloads` and the order in which
to add one, and [`aws.md`](aws.md), [`gcp.md`](gcp.md) and [`azure.md`](azure.md), each in §"The environment table", have a
per-workload example.

On AWS, replace the example account and role ARNs with the plan and apply roles of [`aws.md`](aws.md)
§GitHub OIDC, and give each environment the name your stacks' `env/<name>` tags carry.

`scripts/onboard` creates a GitHub Environment for every environment this file declares, so write it
before the next step. [`setup-reference.md`](setup-reference.md) §The environment table describes
the table, and [`../CONTRACT.md`](../CONTRACT.md) §Keys lists every key.

## Run onboard

`scripts/onboard` generates `SHIPMATE_ENCRYPTION_KEY` when complete reads find none, and no copy of
it is kept anywhere. Moving that key later is a rotation: every open pull request needs a fresh
plan, because its plans no longer decrypt. To keep a copy, set the secret yourself before this step
([`setup-reference.md`](setup-reference.md) §The encryption key).

`scripts/onboard` performs this page's repository setup in one command. Run it
from inside the consumer checkout, with `gh` authenticated against that
repository and the shipmate checkout §Before you start names:

```bash
python <engine-checkout>/scripts/onboard \
  --app-id <app-id> --key <absolute path to the key file>
```

Use `python3` where the platform has no `python` (macOS, Debian and Ubuntu
ship none by default).

`--key` is needed until the App key is on `shipmate-engine`; a later run can
leave it off.

It writes, for every environment the table declares or a stack tags, a GitHub Environment pair;
`shipmate-engine` with the App key; the `SHIPMATE_APP_ID` variable; that `SHIPMATE_ENCRYPTION_KEY`;
the `.gitignore` patterns it lacks; on a public repository, once the setup pull request has merged,
the Actions event policy shipmate's events need; and `.github/workflows/shipmate.yml` from the fence
below. It reads before it writes, so a second run changes nothing, and `--dry-run` writes nothing.
[`setup-reference.md`](setup-reference.md) §What `scripts/onboard` writes and checks has each write.
Continue when its `SHIPMATE_ENCRYPTION_KEY` line reads `ok` or `set`. After `cannot check`
nothing was set. After a `todo` key held on environments only, continue once the same value is on
every environment a cell binds.

It ends with a checklist of what it does not set, each item `ok`, `todo` or `cannot check`. Before
the first infrastructure pull request, resolve each of these that is not `ok`:
`.github/shipmate-config.yml`, the App installation item,
`custom deployment protection rules on shipmate-engine`, `stack tags`, an `allowed actions` or
`actions pinned…` item reporting Actions disabled for the repository, and an `allowed actions` item
reporting `local_only`, `github_owned_allowed` off or a missing pattern, since a mode or allowlist
that excludes what the fence uses stops the first plan at "Set up job". `unmanaged stacks` may keep naming stacks you leave out
on purpose. `adoption pull request` and, on a public repository, the `todo Actions event policy`
line are the next two steps. The other items harden the repository or add drift sweeps, and can
follow ([`hardening.md`](hardening.md)). The checklist does not change the exit code; a `differs`
line exits 2 and names its remedy ([`troubleshooting.md`](troubleshooting.md) §What
`scripts/onboard` reports).

From a `--dry-run` on example-tfvars-gcp with `v0.71.0`, shortened:

```text
Still yours, each item marked from what this run read:

ok            `.github/shipmate-config.yml`
cannot check  ship-iac/example-tfvars-gcp in the App installation's repository selection
ok            GITHUB_TOKEN read-only, Actions may not approve pull requests (hardening.md row 10)
ok            allowed actions (hardening.md row 12)
todo          actions pinned to a full-length commit SHA (hardening.md row 20)
todo          approving review before apply
cannot check  CODEOWNERS entry covering the IaC, workflows, shipmate-config.yml and CODEOWNERS
ok            Provider lock files
ok            unmanaged stacks
ok            stack tags
ok            drift sweeps
ok            adoption pull request
```

### The workflow file

A repository holds `shipmate.yml` and one drift file per sweep, from the two
fences below. `scripts/onboard` writes `shipmate.yml`, pinned; you save each
drift file yourself, under any name in `.github/workflows/`, and pin it.
[`setup-reference.md`](setup-reference.md) §How `shipmate.yml` reaches the engine explains the file.

The `shipmate` job passes a `runs_on:` input, `ubuntu-26.04-arm` in the fence,
which sets the runner of every engine job except nineteen that run neither
`terramate` nor `tofu` and stay on `ubuntu-slim`. The drift fence sets its own.
Set both to a label your account offers, such as `ubuntu-latest` for
x64; one it does not leaves those jobs waiting for a runner that never
arrives. [`aws.md`](aws.md) §Runner choice lists the jobs on each runner.

```yaml
name: shipmate
run-name: shipmate · ${{ inputs.verb || github.event.action || github.event_name }} pr=${{ inputs.pr_number || github.event.pull_request.number || github.event.issue.number }} ref=${{ inputs.ref }} comment=${{ inputs.comment_id || github.event.comment.id }}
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

The drift sweep is optional. It opens a pull request per drifted environment. Each
scheduled run plans every cell it covers, with
the runner time and provider API calls [`drift.md`](drift.md) §What it costs
counts. To add one, save it from this second fence under any file name in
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
      SHIPMATE_SECRETS: ${{ secrets.SHIPMATE_SECRETS }}
    with:
      runs_on: ubuntu-26.04-arm
```

## Merge the setup pull request

Commit `.github/workflows/shipmate.yml`, `.github/shipmate-config.yml` and `.gitignore` on a branch
and open a pull request that changes no stack; branch, commit, push and pull request are yours. The
pull request runs no shipmate job, because `pull_request_target` runs the default branch's
workflow, which has no `shipmate.yml` yet, and it merges normally, because no ruleset requires
`shipmate / gate` yet. Its merge pushes to the default branch and runs the post-merge run, which
refuses a changed stack that was never planned or applied. The engine reads the table
from the default branch, so the first plan needs this merge.

## Create the gate ruleset

Run the same `scripts/onboard` command again, without `--key`. With `shipmate.yml` on the default
branch it handles:

- where the plan offers rulesets, the gate rule. It reads the rules in effect on the default
  branch, and when none requires `shipmate / gate` it creates the `shipmate-gate` ruleset with
  that rule, strict and pinned to the App's `integration_id`. A rule that requires the gate but
  is not strict, or is not pinned to that `integration_id` (unpinned included), reads
  `differs`, and you correct it by hand. The pin means a status of that name from any other
  identity does not count; strict means a branch must be up to date with the
  default branch before it merges. This rule is what holds a merge until its cells are applied
  ([`concepts.md`](concepts.md) §Apply before merge);
- on a public repository, the `Allow shipmate events` policy. Until the policy exists, every
  autoplan and `release` run ends `startup_failure` with zero jobs
  ([`setup-reference.md`](setup-reference.md) §Allow shipmate's events on a public repository).

Continue only when:

- the run's `gate ruleset` line reads `ok`, `create`, `created` or `unavailable`;
- its `Actions event policy` line reads `ok`, `create` or `created`;
- the checklist item `a repository Actions event policy allows shipmate's events (public repository)` is `ok` or absent.

For any other line (`differs`, `todo` or `cannot check`), follow
[`troubleshooting.md`](troubleshooting.md) §What `scripts/onboard` reports and, for the policy, the
manual step in [`setup-reference.md`](setup-reference.md) §Allow shipmate's events on a public
repository: a workflow file that differs from the fence, such as a changed `runs_on`, gets no
policy created.

Where the plan offers rulesets, `shipmate doctor` reports that no active ruleset requires the gate
until the rule exists, and onboard's ruleset carries that one rule: to add the `pull_request`,
`non_fast_forward` and `deletion` rules, follow [`branch-protection.md`](branch-protection.md)
§Reproducible ruleset, and leave `pull_request` out when another ruleset already carries one.

On a private repository on GitHub Free the `gate ruleset` line reads `unavailable gate ruleset`:
GitHub offers no rulesets there, so no ruleset is created and no merge is gated. shipmate still
publishes `shipmate / gate` through its normal plan path, and `shipmate doctor` reports a notice
instead of the missing-ruleset warning.

## Open your first infrastructure pull request

On Google Cloud, before you open it, restrict each plan environment to the default branch:
[`gcp.md`](gcp.md) §GitHub Environments. Your first plan and first apply are then refused until
you bind each service account to the subject the refusal prints: [`gcp.md`](gcp.md) §Bind the
subjects.

On Azure, before you open it, restrict each plan environment to the default branch, bind each
application to its subject and create the first state of each stack that has none:
[`azure.md`](azure.md) §GitHub Environments, §Bind the subjects and §The first state of a stack.

Change a tagged stack on a branch of this repository so that its plan shows a change, and open a
pull request against the default branch. Each changed stack × environment gets a
`shipmate / plan / <env> / <stack>` check. Once every plan succeeds, each also gets a pending
`shipmate / apply / <env> / <stack>` check, the pull request gets a plan comment, and
`shipmate / gate` goes pending. A cell whose plan has no
change gets a completed `neutral` apply check instead.

The plan comment of [example-tfvars-gcp#10](https://github.com/ship-iac/example-tfvars-gcp/pull/10),
with the plan of its changed cell opened:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../assets/img/screenshots/first-plan-dark.png">
  <img alt="A plan comment from the shipmate App: 1 of 2 cells change, the plan text of app in dev under its line, and no changes in prod" src="../assets/img/screenshots/first-plan.png">
</picture>

A draft pull request's autoplan plans nothing, and `shipmate / gate` goes
pending with the draft reason. Mark the pull request ready, or comment
`shipmate plan`, which plans a draft; applies still refuse a draft.

Comment `shipmate apply`. It applies the reviewed plans, completes the apply checks and turns the
gate green; where an environment has required reviewers, approve its deployment when the apply
waits. A bare `shipmate apply` skips an environment with `apply_mode: targeted`; apply it with
`shipmate apply <env>` ([`../CONTRACT.md`](../CONTRACT.md) §Comment-ops). An approving review is
needed only when a ruleset requires one, which onboard's gate-only ruleset does not;
[`branch-protection.md`](branch-protection.md) §Reproducible ruleset adds that rule. A refused comment names the requirement that failed ([`../CONTRACT.md`](../CONTRACT.md)
§Comment-ops).

Merge once `shipmate / gate` is `success` on the latest commit. The merge starts no apply, so apply
every cell before it. The gate stays non-green while any `shipmate / apply / <env> / <stack>`
check is pending. Where the gate rule requires it, the merge waits for the applies; without the
rule, a merge can land unapplied cells, which the post-merge run then reports, best effort
([`concepts.md`](concepts.md) §Apply before merge).

When the latest plan run fails before it publishes, the gate can stay absent or keep an earlier
result. Re-run it and wait for that new plan run to finish before reading the gate: after
`shipmate plan` on the same commit, an earlier `success` can stand until the new run publishes,
while a push gives a commit with no earlier result ([`branch-protection.md`](branch-protection.md)
lists the gate states).
