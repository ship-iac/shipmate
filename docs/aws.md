# AWS setup

The worked example for everything below is
[repo-example-stacks-aws](https://github.com/ship-iac/repo-example-stacks-aws),
the sample repository that runs on AWS. The semantics of record
are [`../CONTRACT.md`](../CONTRACT.md) §Cloud credentials, §Environment table and §State
backend. This page is how the sample satisfies them.

Nothing here is required to run shipmate. The engine ships no credential of its
own and is cloud-agnostic by default. [`gcp.md`](gcp.md) is this page's counterpart for
Google Cloud, and three other sample repositories run credential-free on a local
backend.

## S3 backend

State lives in one S3 bucket with native locking — `use_lockfile = true`, so
S3's conditional writes hold the lock and there is no separate lock table. The
sample's `root.tm.hcl` carries two mutually exclusive variants of the backend
block. This is the simpler one, generated when no dedicated state role is
configured:

```hcl
generate_hcl "_backend.tf" {
  condition = global.state_role_arn == ""
  content {
    terraform {
      backend "s3" {
        bucket       = "repo-examples-shipmate-state"
        key          = "repo-example-stacks-aws/${var.env}/${var.region}${terramate.stack.path.absolute}/terraform.tfstate"
        region       = "eu-north-1"
        use_lockfile = true
        encrypt      = true
        profile      = var.use_profile ? "${global.workload}-${var.env}" : null
      }
    }
  }
}
```

The `key` is what makes this one state file per stack × environment: it embeds
`var.env`, `var.region` and the stack's absolute Terramate path; each
environment's `vars` in the table sets `TF_VAR_env` and `TF_VAR_region`, since
`layout: tf_vars` derives no variable. The backend names its own `region`
rather than reading the credentials region from `AWS_REGION`. `profile` is for running by hand. In CI
`var.use_profile` defaults to `false` and the SDK reads the ambient OIDC session.

The other `generate_hcl "_backend.tf"` block is guarded on
`global.state_role_arn != ""` and adds an `assume_role` hop, so the backend
reaches the bucket through a dedicated state role. That is the block the sample
actually generates: `root.tm.hcl` sets `state_role_arn` to a real ARN, and only
`sandbox/box` overrides it to `""` and reaches the bucket directly. Two blocks
rather than one conditional attribute because Terramate 0.17.1 has no
`tm_unset()`, and a bare `unset` emits `assume_role = unset`, which survives
`fmt` and `validate` and dies at `init`.

Because the backend owns the state, `tofu init` records an `s3` backend and every
cell skips both `actions/state` steps: shipmate never handles a state file
([`../CONTRACT.md`](../CONTRACT.md) §State backend).

## Named profiles must be conditional

`profile` being conditional above is a constraint on how you write HCL, not a
stylistic choice. The apply jobs run inside the engine's reusable workflows and
there is no consumer step between `setup` and `apply-cell`, so there is nowhere
to write an `~/.aws/config`. The apply path holds only the OIDC session. Any
`provider` or `backend` block carrying a literal `profile` therefore fails at
apply. Gate the profile on a variable that defaults to `false` —
`var.use_profile ? "…" : null` — so the same code serves a run by hand and CI.

Such a block plans fine locally, where the named profile exists, and only fails
once it reaches the apply path.

## GitHub OIDC

[`concepts.md`](concepts.md#cloud-login) §Cloud login shows the login in one diagram.

Roles are named per identity: an `identities.<name>`
table names a plan and an apply role, and every environment whose entry carries
`identity: <name>` assumes them, through GitHub's OIDC provider
(`token.actions.githubusercontent.com`) — no long-lived access key anywhere. The
role's trust policy conditions the `sub` claim on the environment claim
(`environment:<env>-apply` for an apply role, `environment:<env>-plan` for a
read-only plan role), which is the only control that decides which environments
can actually assume it. A role that several environments assume must admit
each one's subject. [`hardening.md`](hardening.md) §7–9 explains why that,
and not where the role is named, is the enforcing bound.

Because the claim is inside the condition, renaming an environment breaks its
role's trust policy. Add the new subject before the rename and drop the old one
after.

**Dropping the old subject afterwards is not tidying.** GitHub auto-creates an
environment the instant a job binds its name, with none of that environment's
protection rules, and nothing in the pipeline probes IAM. A subject left trusted
for a deleted environment is a standing way back in, reachable by anyone who can
get a job to bind that name. Follow what the role reaches rather than what it is
called: a read-only plan role that may `sts:AssumeRole` a state role ends at
state write, not at read, and a plan of a state file it can rewrite is worth
nothing.

**Write the trust condition from the subject your own logs show, not from the
documented shape.** GitHub Actions issues the `sub` claim with the numeric
organization and repository ids embedded, captured from that sample repository.
Under the split naming the environment segment reads `dev-us-plan` or
`dev-us-apply`; an environment with `split: false` binds the bare `dev-us`, the
form this capture shows:

```
repo:ship-iac@305536692/repo-example-stacks-aws@1325724489:environment:dev-us
```

while `GET repos/{owner}/{repo}/actions/oidc/customization/sub` reports
`use_immutable_subject: false`. The API contradicts the token, so its answer is
not evidence. A trust policy written against the human-readable
`repo:<owner>/<repo>:...` form then fails with a bare `AccessDenied — Not
authorized to perform sts:AssumeRoleWithWebIdentity` and nothing wrong-looking in
the policy, the provider, or the workflow. Failed `AssumeRoleWithWebIdentity`
calls are CloudTrail management events, visible in Event history with no trail
configured, and `userIdentity.userName` is the exact subject that arrived:

```bash
aws cloudtrail lookup-events \
  --lookup-attributes AttributeKey=EventName,AttributeValue=AssumeRoleWithWebIdentity \
  --max-results 3 --region us-east-1
```

`requestParameters` is `null` on those events — the subject is only in
`userIdentity.userName`. The immutable form is also the stronger condition: a
repository renamed or recreated under an old name cannot inherit the trust.

## The environment table

A cell resolves its role from the environment table — `.github/shipmate-config.yml` —
and from nothing else. An `identities.<name>` entry names the roles once, and
each environment's entry names an identity and sets its variables in `vars`. The engine
reads the file from the repository's default branch, so a pull request cannot
change the table. Its stack tags still choose the environment and the workload, and so
one of the roles the table lists.
[`../CONTRACT.md`](../CONTRACT.md) §Environment table is the schema of record;
this is what it looks like for the AWS sample:

```yaml
# .github/shipmate-config.yml
layout: tf_vars

identities:
  dev:
    aws:
      region: eu-west-1
      plan: arn:aws:iam::9817:role/shipmate-plan
      apply:
        app: arn:aws:iam::9817:role/shipmate-apply
        net-edge: arn:aws:iam::9817:role/net-edge

environments:
  dev-eu:
    vars: {TF_VAR_env: dev-eu, TF_VAR_region: eu-west-1}
    identity: dev
    workloads: [app, net-edge]
```

Beyond the schema:

- **Give the two paths different roles, always.** The plan path is reachable
  from any branch, so an apply role in `aws.plan` hands it write access — see
  [`hardening.md`](hardening.md) §7–9, which has the whole argument.
- **A role is a role name or a full ARN.** A name needs `aws.account` and becomes
  `arn:aws:iam::<account>:role/<name>`; an ARN, as above, is used as written and
  must have no account beside it.
- **The credentials step authenticates against the identity's `aws.region`.**
  An identity without one is refused. The step exports it as `AWS_REGION` and
  `AWS_DEFAULT_REGION`, so every cell that authenticates through the identity runs
  with that one region: set the region explicitly on every provider and backend, and give
  environments that authenticate in different regions different identities. A
  change to `aws.region` between plan and apply is outside the apply-match
  fingerprint and reaches the apply with no re-plan.
- **`aws.apply` above varies by workload**, so `dev-eu` must list the workloads
  it admits. A stack tagged `workload/app` assumes the first role on the apply
  path, one tagged `workload/net-edge` the second, and both assume the one plan
  role. The tag is matched exactly as written, so two workloads whose names
  differ only in punctuation are two workloads. `{workload}` in a role string is
  the other way to vary: `shipmate-apply-{workload}` names one role per listed
  workload.
- **Workloads in one repository share one OIDC subject per environment**, even
  when their roles sit in different accounts. Every apply cell of `dev-eu` can
  assume every listed workload's apply role, and every plan cell every plan role;
  in a `split: false` environment every cell, plan or apply, can assume every
  apply role, since its identity holds no `aws.plan`. Isolation between
  workloads inside one repository rests on review and `CODEOWNERS`; across
  repositories the subject's repository part separates them. `shipmate doctor`
  names the AWS accounts each environment's subject reaches
  ([`../CONTRACT.md`](../CONTRACT.md) §Resolution).
- **A tag outside `workloads` is refused at detect**, and an untagged stack in
  `dev-eu` runs with no credential, because its identity varies. Add and remove
  a workload in the order [`../CONTRACT.md`](../CONTRACT.md) §Adding and
  removing an environment gives.
- **Several environments may name one identity.** One edit to
  `identities.dev` then retargets all of them; `shipmate doctor`'s roles lines
  list what each environment resolves ([`../CONTRACT.md`](../CONTRACT.md)
  §Resolution).
- **A stack that exists once is an environment of its own.** A management
  account's stack gets an identity and an environment naming it, and its one
  stack is tagged `env/mgmt`:

  ```yaml
  # .github/shipmate-config.yml
  layout: tf_vars

  identities:
    management:
      aws:
        region: eu-west-1
        plan: arn:aws:iam::4402:role/shipmate-plan
        apply: arn:aws:iam::4402:role/shipmate-apply

  environments:
    mgmt:
      vars: {TF_VAR_env: mgmt, TF_VAR_region: eu-west-1}
      identity: management
  ```

  A stack with no `env/*` tag is unmanaged instead: shipmate never plans or
  applies it ([`../CONTRACT.md`](../CONTRACT.md) §Tag grammar).
- **A shared environment resolves `aws.apply` on both paths**
  ([`hardening.md`](hardening.md) §7–9 has the cost).
- **Adding or removing an environment takes two pull requests**
  ([`../CONTRACT.md`](../CONTRACT.md) §Adding and removing an environment). The
  first table of all has to be on the default branch before the first plan run,
  so it lands in the commit that adds the workflow file rather than in a pull
  request of its own.

## Where the credentials step goes

**The consumer writes no credentials step on any path.** Every engine job that
runs a cell carries a `Configure cloud credentials` step — after
`actions/setup`, before the cell action. For an `aws` identity it reads the role and
the region the detect resolved onto the row, and runs `aws-actions/configure-aws-credentials`
with them. That is each apply cell's `apply` job and `unlock.yml`'s unlock job on the apply
side, reading `<env>-apply` (or the bare `<env>` under `split: false`), and
`plan.yml`'s `plan` job and `drift.yml`'s `drift` job on the plan side, reading
`<env>-plan` (or that same bare `<env>`). A consumer job's only obligation is
`id-token: write` on itself (see
[`setup-reference.md`](setup-reference.md) §Permissions and dispatch inputs).

The plan-side role is the identity's `aws.plan`. A shared environment resolves
`aws.apply` on both paths instead, so plan-time branch code holds the apply role
([`hardening.md`](hardening.md) §7–9).

**The plan and drift steps resolve a workload role too**, like the apply cells:
an `aws.plan` map or a `{workload}` in it gives each listed workload its own
plan role.

**The step assumes nothing** wherever the cell resolves no role on its path — an
environment with no entry, an entry naming no identity, an identity setting
only `aws.apply` on the plan path of a split environment, or an untagged cell
whose identity varies by workload. An environment naming no identity is credential-free on its own. A
cell tagged outside its environment's `workloads` does not reach it: detect refuses
it.

## A green plan does not size either policy

A plan against empty state refreshes nothing, so none of the resource reads the
run will eventually need are ever attempted. A too-tight policy on either role
first surfaces at the apply, and once state exists the plan role is only
exercised as far as the refresh reaches. Read a green plan as evidence that the
role could be assumed, not that it can read.

One trap survives an otherwise careful policy: an action that takes no
resource-level permission — `ssm:DescribeParameters` is the common one — can
never be satisfied by an ARN-scoped statement, so it needs its own statement on
`"*"` even where every other action on that service is correctly scoped to one
prefix.

## Runner choice

A consumer calls two engine workflows, each with a `runs_on:` input:
`entry.yml` requires it, and `drift.yml` defaults it to `ubuntu-26.04-arm`,
the label both published fences pass. GitHub publishes no
`ubuntu-latest`-style alias for arm64, so that label is pinned. The input sets the runner of every
engine job but nineteen:

- `plan.yml`: `detect`, `plan` and `summary`.
- `drift.yml`: `detect`, `drift` and `report`.
- `apply-run.yml`: `detect`, each apply cell's `apply` and
  `save` jobs in `cell.yml`, `lock`, and every stage's `entry` in `stage.yml`.
- `post-merge.yml`: `detect`, `warm` and `replan`.
- `unlock.yml`: `detect` and `unlock`.
- `comment-ops.yml`: `ops`.
- `release.yml`: `release`.

The input does not reach nineteen jobs, which run on `ubuntu-slim` and run neither
`tofu` nor `terramate`: `claim`, `facts`, `draft`, `retarget`, `progress`, `defer`, `defer-auto`, `gate-hold` and `outcome` in
`plan.yml`; `guard`,
`queue` and `outcome` in `apply.yml`; `review`, `waiters` and `summary` in `apply-run.yml`; `summary` in `post-merge.yml`;
`complete` in `stage.yml`; and
`guard` and `result` in `unlock.yml`.

`report` in `drift.yml`, `lock` in `apply-run.yml`,
`release` in `release.yml` and `replan` in `post-merge.yml` run neither tool too, yet stay on the `runs_on` runner because an `ubuntu-slim`
job stops at 15 minutes and their work is not fixed: that of `report` grows with
the drifted environments and the open drift pull requests, that of
`lock` with the cells the apply runs, that of `release` with the cells the
pull request holds locked, and that of `replan` with the open pull requests.

Every `entry` in `stage.yml` runs neither tool and takes the `runs_on` runner too: it sits on
the critical path between one stage and the next, where the `ubuntu-slim` image's pickup and run
time varied from 11 to 67 s per `entry`, and the work of an `entry` that acquires the locks grows
with the cells the apply runs. On a private repository, each stage's `entry` therefore bills at
the `runs_on` runner's rate instead of `ubuntu-slim`'s.

The `shipmate.yml` fence in [`getting-started.md`](getting-started.md) §The
workflow file sets the label once, as `runs_on: ubuntu-26.04-arm` on the
`shipmate` job, and `entry.yml` passes it to every engine workflow it calls.
The drift fence writes the label on its `drift` job. To choose x64, set the
`shipmate` job's and each drift file's `runs_on:` to `ubuntu-latest`; for a self-hosted runner, set them to its label. A label the
account or runner pool lacks leaves every job that takes it queued, waiting
for a runner that never arrives.

A plan made on one architecture applies on the other, provided each stack's
committed `.terraform.lock.hcl` holds every platform's `h1:` hash (arm64 to
x64 probed 2026-10-18). In each stack, run `tofu init -backend=false`, then
`tofu providers lock -platform=linux_amd64`, and commit the file: the lock
records every platform's `h1:` and `zh:` hashes, not only the named
platform's. `scripts/onboard` reports a lock without
the registry's `zh:` hashes, the signature of a lock that holds one platform's
`h1:` only. The provider cache key carries the runner's architecture, so
an arm64 cell and an x64 cell keep separate cache entries.

GitHub's standard arm64 runners have 4 vCPU on a public repository. On
2026-10-18 they also ran on a private repository of a Free-plan organization,
with 2 vCPU.

The three credential-free samples run on the fence's `ubuntu-26.04-arm` label;
their cells download only `hashicorp/random`. An AWS repository's
cells pull `hashicorp/aws`, a Google Cloud repository's `hashicorp/google`. The provider cache serves a stack once its
`.terraform.lock.hcl` is committed ([`../CONTRACT.md`](../CONTRACT.md)
§Terramate safeguards, "Lock files and the provider cache") and a drift
cell or a post-merge run's `warm` job has saved an entry for the same
provider addresses and versions; plan cells never save. Without a committed lock, every `init -reconfigure`
downloads the provider again. Before setting `runs_on:` to `ubuntu-slim`,
weigh two costs: the provider download, and the PyYAML install with `apt-get`
it adds to every job that parses YAML, since `ubuntu-slim` ships no PyYAML.

## The sample's workload

Every stack manages `random_pet` and `terraform_data` null resources plus one
`aws_ssm_parameter`, named
`/shipmate/repo-example-stacks-aws/<env>/<stack path>`. The real AWS footprint of
a full fan-out is therefore one SSM parameter per stack × environment, and the S3
state object beside it.

That workload is deliberately the smallest thing that still proves a real
provider, a real remote backend and real locking. The fixtures the repository
exercises (stale plan, drift, precondition failure) come from the null resources,
while the SSM parameter and the S3 lock are what make the run indistinguishable
from a production one from the engine's side.
