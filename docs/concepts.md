# Concepts

How shipmate works, for a reader deciding whether to adopt it or working out why
it behaved a certain way. [`../CONTRACT.md`](../CONTRACT.md) is the source for
exact semantics: check names, the environment model, tag grammar, pinning. This
page is the explanation behind them. The [glossary](#glossary) has each term in a line.

## A pull request, end to end

The common path: a ready pull request that changes something, with the default `apply_mode`.

```mermaid
flowchart TD
  open([Open or push]) --> plan["Plan each changed cell"]
  plan -- "plan comment, gate pending" --> review["Review plan and code"]
  review -- "push a fix" --> plan
  review -- "shipmate apply" --> apply["Apply the saved plans"]
  apply -- "a cell failed" --> review
  apply -- "gate success" --> merge([Merge])
```

A push plans the changed cells, each in its own job. shipmate then posts the plan comment, one
pending apply check per changed cell, and a pending `shipmate / gate`. The apply comment starts the
applies. When every apply check is done the gate turns `success` and the pull request can merge; a
plan of the same commit that still runs keeps it pending. A push starts over with a new plan. A
failed cell stays pending, and the gate with it.

Other paths: a plan with no change turns the gate `success` at once, a draft is planned only on
`shipmate plan`, a `targeted` environment needs `shipmate apply <env>`, and an `auto` environment
applies after the push with no comment.

## Fan-out (stack × environment)

shipmate treats each Terramate stack and each target environment as
independent units of work. A repository with, say, three stacks (network,
database, app) and two environments (staging, production) fans out into up
to six plan/apply units, each tracked and checked independently. A change to
one stack in one environment proceeds, or is blocked, without being entangled
with unrelated stack/environment combinations. Waves of applies respect
dependency ordering only where a real dependency exists.

Take a chain of three stacks, each `after` the one before, where the `production` entry holds
`needs: [staging]`:

```mermaid
flowchart TB
  subgraph staging["staging, env-level 0"]
    direction LR
    sn[network] --> sd[database] --> sa[app]
  end
  subgraph production["production, env-level 1"]
    direction LR
    pn[network] --> pd[database] --> pa[app]
  end
  staging -- needs --> production
```

A bare `shipmate apply` runs `network`, `database` and `app` in `staging`, then the same three in
`production`. If `database` fails in `staging`, its `app` and all of `production` stay pending. A
fourth stack with no `after` edge would apply beside `network`. Plans have no order: all six run at
once, up to `max_parallel`.

## Checks-first

Every unit of work — a plan, an apply — surfaces as its own GitHub check
with a predictable, parseable name (see `CONTRACT.md`). Checks are the
primary UI: reviewers approve or block a pull request by looking at check
status and check output, not by reading raw workflow logs. An aggregate
status rolls up the fan-out into one status a branch ruleset can require, so
the ruleset stays simple even as the number of underlying units grows.

## Comment-ops

Humans drive shipmate for a pull request through PR comments — `shipmate
apply <env>` and friends — rather than through a bespoke UI or external tooling.
The pull request is already the unit of review, so the commands, their replies
and their results stay in it, with an auditable history of who asked for what
and when.

A comment starts the comment-handling workflow, and the apply it authorizes is
dispatched with a short-lived token minted by a private GitHub App. The same App
authors every check, status, comment and pull request that crosses a workflow-run
boundary: the apply checks (a check run can be completed only by the App that
created it), `shipmate / gate`, the plan and `doctor` comments, the
apply result comments and the drift pull requests.

A comment-triggered apply runs only for a commenter with write or admin
permission, on a pull request from a branch of this repository that is not a
draft, is mergeable and satisfies the branch ruleset's review policy, and only
against a reviewed plan for the pull request's current head. An environment whose entry holds `review: false`
is exempt from the review requirement and from nothing else.

[`CONTRACT.md`](../CONTRACT.md) §Comment-ops holds the grammar, what each verb
may do, who may run it, and the apply requirements, with the full list of
App-authored surfaces. [`github-app.md`](github-app.md) is the one-time App
setup.

## PR comment commands

`shipmate help`, commented on any pull request, lists the commands; the verb
table in [`CONTRACT.md`](../CONTRACT.md) §Comment-ops is the same list, with
each verb's arguments and authorization. A refused or failed command's reply,
and an apply or `doctor` comment whose verdict is not 🟢, end by pointing at
`shipmate help`, so the commands are discoverable from the pull request itself.
With `command_hints: true`, a plan comment with a changed cell on a pull
request that is not a draft also lists the commands in apply order
([`CONTRACT.md`](../CONTRACT.md) §Keys, `command_hints`).

## Dynamic environments

Environments are not hardcoded into workflow YAML. An environment is
defined by its `environments.<name>` entry in `.github/shipmate-config.yml`, the
GitHub Environments named after it (`<env>-plan` and `<env>-apply`, or one shared
`<env>` — `../CONTRACT.md` §Env model) plus tags applied to the stacks that
belong to it. Adding a new environment is a data change (add the table entry,
create its Environments, tag the relevant stacks), never a workflow code change.
The table entry merges on its own pull request first, because the engine reads
the table from the default branch and the tags from the feature branch
(`../CONTRACT.md` §Adding and removing an environment). The number of
environments a repository supports is therefore independent of the complexity of
its CI configuration.

## The plan path

Opening, reopening, updating, retargeting or marking ready a pull request that
is not a draft, or a `shipmate plan` comment, plans the changed stacks, one cell per
stack × environment, and each cell is its own `shipmate / plan / <env> / <stack>`
check. The shape is the same across repo layouts and across repositories.
What differs per layout is which identity variables a cell's job environment
carries (the environment's `vars`, plus `TF_WORKSPACE` under `workspace`) and
whether a cloud role, service account or Azure client is named for that environment at all. Both come from the
repository's environment table on the default branch.

A plan cell runs branch-authored code, so it holds no App credential. A
trusted job, `publish` for a good plan and `summary` for any other, bound to the
`shipmate-engine` GitHub Environment and checking out nothing, holds the App key
and authors what the pull request shows: the pending `shipmate / apply / <env> / <stack>` checks, the plan comment
and `shipmate / gate` ([`github-app.md`](github-app.md) §Key-exposure
boundary). Other checkout-free jobs bound the same way hold the key to
write the gate and the `shipmate / plan run` check, reply, react, defer and
dispatch a deferred run's `auto` apply; `github-app.md` §Key-exposure boundary
names them, and [`CONTRACT.md`](../CONTRACT.md) §Post-plan topology says what
each does. Fork pull requests are refused before any
plan cell starts ([hardening](hardening.md) §Contributors without push
access).

The rule behind the split: a job that runs the pull request's code never holds the App key.

| Job | Runs the pull request's code | Holds |
| --- | --- | --- |
| Plan cell | Yes | The environment's plan role, service account or Azure client if it names one, or its apply one under `split: false`; `SHIPMATE_ENCRYPTION_KEY`; `SHIPMATE_SECRETS` if set |
| `publish` and `summary` of a plan run | No | The App key |
| Apply cell | Yes, at the planned commit | The environment's apply role, service account or Azure client if it names one; `SHIPMATE_ENCRYPTION_KEY`; `SHIPMATE_SECRETS` if set |
| `save`, after an apply cell | No | The App key |

Plan text lives in each plan job's step summary, one click from its check, and
in each changed cell's `shipmate / apply / <env> / <stack>` check, titled with the plan's
counts and cut to the check's 65,535-byte cap. The aggregate `gate` is a commit
status, not a check-run: a status is commit-scoped, so it cannot be
misattributed to a stale check-suite when a commit carries two plan runs
(draft→ready, or a rapid re-push) — a check-run can, silently blocking
forever a merge that requires it.

[`CONTRACT.md`](../CONTRACT.md) §Post-plan topology describes the jobs of the
plan workflow and the triggers that select it; [`github-app.md`](github-app.md)
§Key-exposure boundary holds the trust decision;
§Check names holds the check names; §Plan comment holds when a
comment is written, and what it says when the gate is held.

For who can make the engine act — push access is authority over it — and the
settings that bound that, see [`hardening.md`](hardening.md).

## Cloud login

A cell that resolves a cloud account logs in with a token GitHub signs for that one job, so the login
needs no stored key. The diagram shows the environment `dev`. *Account* means an AWS role, a
Google Cloud service account or an Azure client, which is an Entra application.

```mermaid
flowchart LR
  subgraph github["GitHub, one job per cell"]
    plan["Plan or drift<br/>in dev-plan"]
    apply["Apply or unlock<br/>in dev-apply"]
  end
  subgraph cloud["AWS, Google Cloud or Azure"]
    pa["Plan account"]
    aa["Apply account"]
  end
  plan -- "token names dev-plan" --> pa
  plan -. "refused" .-x aa
  apply -- "token names dev-apply" --> aa
```

1. The environment table on the default branch says which account the cell asks for.
2. The job requests an OIDC token from GitHub. By default the token's subject names the repository and
   the GitHub Environment the job runs in.
3. The cloud compares that subject with the role's trust policy, the service account's binding or the
   Azure client's federated credential. If the cloud accepts the login, the job gets short-lived credentials. Otherwise the job fails before
   its cell runs.

The table does not stop code in a plan cell from asking for the apply account. Only the trust policy,
the binding or the federated credential you write does, and one that admits the whole repository admits both kinds of cell. Under
`split: false` they share one GitHub Environment and one subject, so both use the apply account.

[`aws.md`](aws.md) §GitHub OIDC, [`gcp.md`](gcp.md#bind-the-subjects) §Bind the subjects and
[`azure.md`](azure.md#bind-the-subjects) §Bind the subjects have the setup, and [`hardening.md`](hardening.md) §7–9 has the exposure.

## Apply before merge

shipmate applies a pull request's changes before it merges:

1. A plan of the pull request publishes a `shipmate / apply / <env> / <stack>`
   check per changed cell: pending when its plan has changes, completed
   `neutral` when it has none.
2. `shipmate apply` applies the pending cells; an `apply_mode: targeted`
   environment, which a bare apply skips, needs `shipmate apply <env>`. An
   `apply_mode: auto` environment can apply from the autoplan with no comment
   ([`setup-reference.md`](setup-reference.md) §Applying an environment after a
   push or ready click).
3. `shipmate / gate` turns `success` once every apply check on the head is done
   and no plan hold stands. An apply leaves it `pending` while a plan run of the
   commit is live ([`branch-protection.md`](branch-protection.md) lists the gate
   states).
4. The pull request merges.

The merge starts no apply. Where the GitHub plan offers rulesets, a strict
ruleset that requires `shipmate / gate` holds every merge it applies to until
the branch is up to date and the gate is `success` on its head; a bypass
actor's merge is not held
([`branch-protection.md`](branch-protection.md)). A private repository on GitHub
Free has no rulesets and runs without merge enforcement
([`hardening.md`](hardening.md) §Plan prerequisites).

A push to the default branch starts the post-merge run, except a push made with
`GITHUB_TOKEN` or whose commit message skips CI, for which GitHub starts no
workflow and no report follows. A merge made with `GITHUB_TOKEN` starts neither
the post-merge run nor the `release` run, so it releases no cell lock;
`shipmate unlock <env> --evict` from another pull request releases them. The run tries to
re-plan the open pull requests the push may have put behind, and reports, best
effort, what a merge the gate did not hold left behind: it fails with
`post-merge refused:` when a changed cell has no apply check or an apply check
on the merged head is not done, one still in progress included, and tries to
reply on the merged pull request. A green post-merge run does not prove the
merged configuration was applied. When no merged pull request matches a push
that changed a managed stack, such as a direct push, it refuses with no reply,
and a re-run retries the lookup. [`CONTRACT.md`](../CONTRACT.md) §Apply check
lifecycle, "After a merge", has the outcomes.

The merged pull request keeps its locks on cells whose apply check is not
done. [`troubleshooting.md`](troubleshooting.md) §post-merge refused: not
applied before this merge has the recovery. A drift sweep that selects those
cells can report the difference.

shipmate does not support these flows:

- applying after the merge;
- a branch per environment;
- an environment per pull request (per-pull-request ephemeral environments);
- promoting a tag or release from one environment to the next.

## Apply and drift

shipmate follows a serverless plan→store→review→apply model: the saved plan
is stored and applied verbatim, with no server or database. An apply, by comment
(or, for an `apply_mode: auto` environment, by the autoplan), downloads the
saved `.otplan`, verifies it against the commit and the variables it was
planned with, and applies that exact plan. It never re-plans: a plan that state
has moved under is refused rather than refreshed. Applies run in waves along the
Terramate `after` DAG, across environments as well as inside one
([`CONTRACT.md`](../CONTRACT.md) §Fan-out, §Env apply order), and a
comment-triggered apply and an `auto` apply share one
concurrency group per stack × environment, so they never race on the same cell.
The apply runs of one pull request also run one at a time: a later one waits
for the earlier one to end.

A cell one open pull request applied is locked to it until it merges or closes
(a merge keeps the locks on cells whose apply check is not done, §Apply before
merge), so a second pull request's re-plan cannot roll that apply back: its
apply leaves the cell pending and names the holder, and its plan comment marks
the cell.
The lock is a git ref per cell, with no server behind it
([`CONTRACT.md`](../CONTRACT.md) §Cell locks).

Each drift sweep is a workflow file of its own: on its schedule or a
`workflow_dispatch` it plans every stack × environment, or the cells its
`tags` query selects, and opens one pull request per drifted
environment that re-applies the default branch; setup is in [drift.md](drift.md).

**Remote state and cloud credentials.** State lives in the remote backend your
stacks configure, for example S3, Google Cloud Storage or Azure Blob Storage. A plan, apply or drift cell refuses a
stack whose backend loses its state (none, `local` or `inmem`) or is unknown to shipmate.
Credentials are opt-in per environment: an environment that names no
`identities.<name>` entry resolves no account, and the engine puts no cloud credential in
the job. The plan and drift
cells log in as the AWS role, Google Cloud service account or Azure client the identity's `plan` names,
or its `apply` in a shared environment. A plan cell does so while running branch-authored code,
bounded by the role's trust policy, the service account's binding or the client's federated
credential and nothing in the engine.
[`aws.md`](aws.md), [`gcp.md`](gcp.md) and [`azure.md`](azure.md) set up each cloud. See
[`CONTRACT.md`](../CONTRACT.md) §State backend and §Cloud credentials for the semantics,
including why every `entry.yml` job but `comment`, `release` and `post-merge` grants
`id-token: write`, and
[`hardening.md`](hardening.md) §7–9 for the exposure.

## Glossary

| Term | Meaning |
| --- | --- |
| Apply check | The `shipmate / apply / <env> / <stack>` check: pending until its cell is applied, `neutral` when the plan has no change |
| Behind cell | A changed cell whose stack the base branch also changed, or any changed cell when merging the base conflicts. It is planned once the branch is updated |
| Cell | One stack in one environment: the unit that is planned, checked, applied and locked |
| Cell lock | A git ref, taken before an apply, that keeps a cell for one pull request until it merges or closes. A cell left unapplied by a merge stays locked |
| Drift pull request | A pull request that changes no file and lists one environment's drifted cells. An apply on it restores what the default branch says |
| Early cell | An apply cell whose job starts beside its stage's `entry` job, installs its tools and waits for the stage's release. It shortens each stage; [`CONTRACT.md`](../CONTRACT.md) §Fan-out says which runs have them |
| Environment | A name such as `prod-eu`: an `env/<name>` tag on stacks, the GitHub Environments named after it, and an entry in the configuration file, which `tf_vars` requires |
| Env-level | An environment's place in the order `needs` gives |
| Gate | The `shipmate / gate` commit status, the one check to require |
| Identity | An AWS region and its roles, a Google Cloud workload identity provider and its service accounts, or an Azure tenant, subscription and clients, named once under `identities` and used by the environments that name it |
| Lane | A sequence of apply stages that runs beside other lanes, because no `after` edge ties them. A run that spans env-levels has one lane |
| Post-merge run | The run a merge starts. It applies nothing, and tries to report cells the merge left unapplied |
| Reviewed plan | The saved plan file of the pull request's current commit, the only thing an apply applies |
| Wave | The stacks at one depth of the `after` graph |
