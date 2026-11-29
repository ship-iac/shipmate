# Getting started

This page wires shipmate into one repository, in four ordered tiers, using AWS as
the worked example. [`concepts.md`](concepts.md) explains what the engine then
does with that wiring.

## Before you start

- **A repository with Terramate stacks, every stack shipmate is to run tagged
  `env/<name>`.** The tag is how a stack declares its environment membership —
  no environment name ever appears in workflow YAML. Tag grammar:
  [`../CONTRACT.md`](../CONTRACT.md) §Tag grammar.

  `build-matrix` derives environment membership solely from `env/<name>` tags,
  and Terramate tags are otherwise free-form. So a repository that predates
  shipmate is almost certainly using them for something else entirely.

  A repository may adopt with any number of stacks untagged. Each one is
  unmanaged until a pull request tags it: shipmate never plans or applies it
  ([`../CONTRACT.md`](../CONTRACT.md) §Tag grammar, which also covers taking a
  stack out of CI). Tag a stack you keep out on purpose `shipmate/local`, and
  no notice or checklist item names it. `scripts/onboard` provisions every environment the table
  declares and every one a stack tags. So declare an environment in the table
  and run `scripts/onboard` before the first pull request tagging a stack into
  it merges. Otherwise that merge's deploy refuses, because the `<env>-apply` it
  binds does not exist; or, for a `split: false` entry, it applies in the bare
  `<env>` the pull request's plan auto-created, without the default-branch
  policy `scripts/onboard` sets. Until a stack tags it, `scripts/onboard` names
  it on its `.github/shipmate-config.yml` checklist item, and every whole-tree run (the
  drift sweep, `shipmate unlock`, a bare `shipmate apply`) warns that the table
  declares an environment no stack tags; that warning is expected.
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
- **On a public repository, a repository Actions event policy allowing
  shipmate's events.** From 2026-12-02 GitHub blocks `pull_request_target` in a
  public repository without one. `scripts/onboard` reports whether it is in
  place but does not create it; §Allow shipmate's events on a public repository
  has the settings.
- **Remote state you control, or a local backend materialized in the working
  tree.** AWS S3 is what [`aws.md`](aws.md) covers.
- **A `.gitignore` covering what shipmate writes into your working tree:**
  `*.otplan`, `fingerprint.txt`, `planned-head.txt`, `plan.txt`, `plan.json`,
  `cell.json`, `.terraform/`, and a local backend's state path. Left
  untracked, they show up as something to commit, and a `terramate run` of
  your own that omits `--no-recursive` refuses on them (`git-untracked`).
  [`../CONTRACT.md`](../CONTRACT.md) §Terramate safeguards states the rule.
- **Each stack's `.terraform.lock.hcl` committed.** It pins provider versions,
  and without it every cell downloads its providers. Write it with `tofu init -backend=false`,
  then `tofu providers lock -platform=linux_amd64`, in each stack (no backend credentials
  needed). A CLI configuration setting `plugin_cache_may_break_dependency_lock_file = true`
  makes `tofu init` record only your platform's `h1:` hash, which the runner's cache cannot
  use; `tofu providers lock` reads the OpenTofu registry whatever the cache holds. A lock from
  Terraform, or from a provider mirror on another platform, does not serve the cache either.
  [`../CONTRACT.md`](../CONTRACT.md) §Terramate safeguards, "Lock files and the provider
  cache", has the conditions and the reasoning.

The four tiers are ordered and each depends on the one before. Tier 1 alone is
not a working installation; read tier 2's first paragraphs before deciding to
stop early.

### Arriving from another TACO

A repository that already works under another Terraform automation tool arrives
with four things expressed somewhere shipmate does not read. None of them is a
shipmate defect and none of them announces itself, so each is worth a deliberate
pass before the first plan run.

**Ordering.** Wave ordering comes only from the Terramate `after` DAG, and it
orders a stack after its upstream stack in another environment too
([`CONTRACT.md`](../CONTRACT.md) §Fan-out). If
your ordering lives in the outgoing tool's configuration, it must be ported into
`after`. Nothing will report the omission, because a missing edge is
indistinguishable from a stack that is genuinely independent. Treat the outgoing
tool's config as a *lower bound* on the real graph, not as the graph: one
migration that audited the OpenTofu code instead of porting the config went from
6 declared edges to 105, and from 2 dependency levels to 6.

Four detect jobs report the shape as a `::notice::` line — stack count, `after`
edge count, dependency levels, and how many stacks would apply concurrently. A reader
who knows the repository can judge that last number immediately; nobody else
can. Exactly four print it: the detect jobs of a dispatched `shipmate apply <env>`,
of a bare `shipmate apply`, of the `auto` apply, and of the post-merge deploy, so
it arrives after the plan review that would have been the place to fix the graph.
A plan run does not print it — seeing no such line there says nothing about the
graph. Before that point the equivalent is
`terramate experimental run-graph --label stack.dir` run locally.

**Tags.** Environment membership is derived from `env/<name>` tags and nothing
else; [Before you start](#before-you-start) covers adopting a repository whose
stacks carry no `env/*` tag yet.

**A named AWS profile in generated HCL.** The apply path holds only the OIDC
session, so a literal `profile` in a `provider` or `backend` block fails there
while still planning fine locally. See [`aws.md`](aws.md).

**`terramate.config.run.env` rewriting `TF_VAR_*`.** Terramate applies `run.env`
after the ambient environment, so an assignment to a name the environment table
resolves for a cell — `TF_VAR_env` and `TF_VAR_region` under the `tf_vars` layout,
`TF_WORKSPACE` under `workspace`, any name in an environment's `vars` — wins
over whatever the cell was given, invisibly, because the fingerprint is computed
outside `terramate run` and so agrees on both sides. Each cell reads those names
back through `terramate run` before `tofu init` and refuses when one comes back
changed or unset. A name the table does not resolve for the cell is yours to
set. [`../CONTRACT.md`](../CONTRACT.md) §Env model has the rule and the
`tm_try` form that keeps a local default.

## Required — plan

This tier gets you a plan per changed stack × environment on every pull request,
and — because the engine plan workflow's `summary` job creates them — the pending
`apply / <env> / <stack>` checks and the `shipmate / gate` commit status that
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

To pipe or redirect onboard's output under Windows PowerShell 5.1, run
`[Console]::OutputEncoding = [Text.Encoding]::UTF8` first. onboard writes UTF-8, and
PowerShell decodes a native command's piped output with the console code page, so `§`
reads as `┬º`.

`--key` is needed until the App key is on `shipmate-engine`; a later run can
leave it off.

It writes:

- `shipmate-engine` and, for every environment the checkout's
  `.github/shipmate-config.yml` declares and every one your stacks' `env/<name>` tags
  declare, an `<env>-plan` / `<env>-apply` pair — each apply environment scoped to
  the default branch, with the App key on `shipmate-engine` and any
  repository-level copy of that key deleted. An environment whose entry in the
  checkout's `.github/shipmate-config.yml` holds `split: false` gets one bare `<env>`
  instead, under the same default-branch policy, so set it only where every
  pull request targets the default branch, or add each other branch they target
  to its policy (plan cells for a base it does not name are refused, and an
  apply refuses the environment with no policy at all;
  [`hardening.md`](hardening.md) rows 8 and 17, §7–9);
- the `SHIPMATE_APP_ID` repository variable;
- a `shipmate-gate` ruleset requiring `shipmate / gate` under the App, once
  `.github/workflows/shipmate.yml` is on the default branch. Until then it reports
  `deferred gate ruleset`: the first pull request, carrying that file, merges
  normally because no ruleset requires the gate yet. Run the script again after
  merging it to create the ruleset; until you do, `shipmate doctor` reports that
  no active ruleset requires `shipmate / gate`;
- `.github/workflows/shipmate.yml`, rendered from the fence on this page and
  pinned to the engine checkout's release.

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

It then prints a checklist of what it does not set, because those values are
yours: `SHIPMATE_ENCRYPTION_KEY`, the table with the cloud role, region and env
identity your layout injects, adding the repository to the App installation, an
approving review before apply, a `CODEOWNERS` entry, a git-tracked
`.terraform.lock.hcl` in each stack, the repository's Actions settings
([`hardening.md`](hardening.md) §10–12 and 20 lists the rows it checks), on a
public repository the Actions event policy that allows shipmate's events (§Allow
shipmate's events on a public repository; it reads the policy and does not
create it), and the pull request carrying the workflow file. Three items check the whole tree
before a run does: `unmanaged stacks` names the stacks with no `env/*` tag and
no `shipmate/local` tag, `stack tags` the workload and slug refusals a plan
would raise and the workload tags that disagree with the table, and
`drift sweeps` the cells no drift file sweeps. A stack carrying both
`shipmate/local` and an `env/*` tag, or an `env/<name>` tag no environment can
take, prints no item: the script stops with the plan's refusal before the
checklist. It
marks each item `ok`, `todo` or `cannot check` from what the run read, and only
a `todo` prints what to do. The items that can be `cannot check` are: the App
installation, which only an App JWT can read; the custom deployment protection
rules on `shipmate-engine`, when they cannot be listed; once a `CODEOWNERS` file
exists, whether its entries cover the IaC, the workflows,
`/.github/shipmate-config.yml` and `/.github/CODEOWNERS`, which is GitHub's
matching; `drift sweeps`, when a drift file's `tags` query cannot be read, or a
stack carrying two `workload/*` tags or two stack paths that slug alike leave no
whole tree to cover; an Actions-settings item whose read failed; and the event
policy item, when a policy read fails, the policy list spans more than one page,
or a policy names a workflow path pattern or no workflow path
([`troubleshooting.md`](troubleshooting.md) §What `scripts/onboard` reports).

The checklist reads the working tree: stack tags, `.github/shipmate-config.yml` and
`.github/workflows/`. Re-run `scripts/onboard --app-id <id> --dry-run` after retagging a stack
or adding, editing or deleting a drift file.

Branch, commit, push and pull request are yours: the script writes files and
stops. The tier sections below are the spec it implements — read them to know
what you are getting, and to configure a repository by hand instead.

### Environments for this tier

Every logical environment needs a GitHub Environment pair (`<env>-plan`,
`<env>-apply`), plus the one fixed `shipmate-engine` environment that holds the
App key ([`github-app.md`](github-app.md)).
Neither half of a pair is ever named in workflow YAML: the logical env comes
from Terramate stack tags at runtime, and detect adds the suffix when it stamps
the cell's binding.

This tier needs `<env>-plan` and `shipmate-engine`. `<env>-apply` is the apply
tier's, but create it now anyway — unless that env shares one environment
(below), where nothing binds an `<env>-apply`.

`shipmate doctor` runs on every plan run and warns for each half of a
pair that does not exist, so tier 1 with only `<env>-plan` annotates every pull
request with "GitHub Environment `<env>-apply` does not exist" until the apply
tier is done.

**One environment instead of two.** To share a single bare `<env>` between
plan and apply, set `split: false` in its `environments.<env>` entry of
`.github/shipmate-config.yml`, create `<env>` alone (no `-plan`, no `-apply`), and
re-run `scripts/onboard` after adding or removing the key: onboard creates the
bare `<env>` only for the entries it reads. It costs that env's reviewer gate
and OIDC subject split until the environment is split again
([`hardening.md`](hardening.md) §6 and §7–9).

The key is the whole configuration: detect reads it from the default branch's
table and stamps the binding on each cell, so a repository may share some envs
and split others with nothing to edit in a workflow file
([`../CONTRACT.md`](../CONTRACT.md) §Env model). The entry merges before the
first plan that needs it, like any other change to the table.

Create each environment with
`gh api -X PUT repos/<owner>/<repo>/environments/<name>`, then set protection
rules from Settings → Environments → `<name>` (or the API). `scripts/onboard`
creates all of them, including `shipmate-engine` and its branch policy:

- **`shipmate-engine`** (create once, regardless of how many env tiers you
  run): [`github-app.md`](github-app.md) §5 creates it, and is a prerequisite of
  this tier — use the commands there rather than a bare `PUT`, which leaves the
  environment with no deployment branch policy and so releases the App private
  key to any ref that names it. No reviewers — this environment's job is scoping
  the App key to trusted workflow runs, not gating a human decision. Reviewers
  here would stall every plan and apply run waiting for an approval nobody is
  meant to give.
- **`<env>-plan`** (plan): no reviewers, no deployment branch policy at all —
  reviewers block every plan cell, and a branch policy blocks every plan cell
  whose pull request targets a branch it does not name (plan jobs run at the
  pull request's *base* ref) ([`hardening.md`](hardening.md) #8;
  `shipmate doctor` warns on either). Plan-time cloud credentials are not
  configured here: a plan cell's role is the `aws.plan` of the identity the
  environment names in the table ([`aws.md`](aws.md) §"The environment
  table"), and nothing but that table, a literal or a variable reference in it,
  can supply one. A plan
  environment can have no protection at all, so anyone who can push a branch
  can reach whatever role a plan cell resolves; what refuses it is that role's
  own trust-policy claim condition ([`hardening.md`](hardening.md) §7–9).

`.github/shipmate-config.yml` names these environments and what each cell runs
as: §The table.

### The table

Use `layout: tf_vars` when one stack configuration is deployed once per environment,
its state path built from `${var.env}` and `${var.region}`
([`../CONTRACT.md`](../CONTRACT.md) §Env model). `workspace` and `folder` exist for
repositories already laid out by OpenTofu workspace or by one directory per
environment and region.

Across both tiers each environment needs two GitHub Environments, `<env>-plan` and
`<env>-apply`, or one bare `<env>` for an entry holding `split: false`, and the
repository needs `shipmate-engine` once: four split environments need nine. Under
`tf_vars`, a stack tagged into an environment with no entry, or with an entry that has
no region, is refused; under `workspace` or `folder` an `env/<name>` stack tag alone
makes an environment.

The environment identity your layout injects comes from the environment table,
`.github/shipmate-config.yml` on your repository's default branch
([`../CONTRACT.md`](../CONTRACT.md) §Environment table). It is required: a
repository without one has nothing for its cells to run as, and every run
refuses. `layout` is the discriminator — `tf_vars` derives `TF_VAR_env` and
`TF_VAR_region` from each environment's key and its region, `workspace`
derives `TF_WORKSPACE`, and `folder` derives nothing, its leaves fixing env
and region by path. `scripts/env-inject` is the cell's one writer of the job
environment: it writes what the table resolved under the names OpenTofu reads,
and composes your own variables and secrets (§Variables and secrets your stacks
need) into the same write, refusing any name two channels supply.
[`../CONTRACT.md`](../CONTRACT.md) §Env model is the per-layout table;
[`concepts.md`](concepts.md) explains where they land.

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

The OIDC subject names only the environment (`environment:<env>-apply`, or
the bare `<env>` when shared), never the workload, so every workload role
whose trust policy accepts that subject is reachable from every apply cell of
that environment, and for a shared environment from every plan cell too.
Choose how finely to split environments before writing those trust policies
([`hardening.md`](hardening.md) §7–9).

**A value can come from a GitHub variable.** Write `{vars: NAME}` in
place of any string, list items included (`apply: {vars: PROD_APPLY_ROLE}`),
except `split`, `apply_mode`, `review`, `max_parallel`, `command_hints` and `tools`
([`../CONTRACT.md`](../CONTRACT.md) §Variable references), and define the
name as a repository or organization variable. A resolved value is printed in job
outputs and logs, so reference variables only, never secrets. Never define it
on `shipmate-engine`: comment-ops and the plan summary bind that Environment,
so a variable of the same name there shadows the repository value in those
two jobs only. Run `shipmate doctor` on the pull request that adds a
reference. [`../CONTRACT.md`](../CONTRACT.md) §Variable references has the
scope, the shadowing rule and what a changed value does to a pending apply.

**The table has to be on the default branch before your first plan run.** The
engine reads it from the default branch, so a pull request that only adds the
table is refused by the branch it is compared against. Put it in the same
pull request as the workflow file. That pull request must change no stack:
its merge pushes to the default branch and runs `deploy`, and a changed stack
there has no plan run to apply from, so that deploy fails. The pull request
merges normally, because no ruleset requires `shipmate / gate`
yet. Re-run `scripts/onboard` after merging to create the gate ruleset; until
then `shipmate doctor` reports that no active ruleset requires the gate.

The top-level `max_parallel` key (default 10), beside `layout`, `identities`
and `environments`, caps how many cells one plan or drift sweep runs at once, and how many
`warm` legs a merge deploy runs at once ([`../CONTRACT.md`](../CONTRACT.md)
§Environment table). Each plan and drift sweep running at the same time takes
up to `max_parallel` cells, and each merge deploy up to `max_parallel` `warm`
legs, so stagger drift crons ([`drift.md`](drift.md)
§"What it costs").
`command_hints: true` ends each plan comment with a changed cell, on a pull
request that is not a draft, with a folded section naming, in apply order,
`shipmate apply <env>` for each `apply_mode: targeted` environment holding a
changed cell and `shipmate apply` once, at the first changed environment that is
not targeted, then `shipmate unlock <env> --evict` for an environment holding a
locked changed cell, unless a holder there is stacked on the pull request or
its walk ran out of pages, and
`shipmate help`; it is off when absent. An autoplan that dispatches an `auto`
apply names each changed `apply_mode: auto` environment in that section,
``<env> applies on its own (`apply_mode: auto`); if no apply starts, comment
`shipmate apply`.``, with or without `command_hints`. `tools` names the Terramate and
OpenTofu versions every job installs, each the pinned engine's default when
absent.

**What each environment and ordering key does.** Four are keys of an `environments` entry;
`after` is a Terramate stack attribute (`after = [...]` in the stack block). In the
review column, approving review is the branch ruleset's `reviewDecision`, and
environment reviewers are the GitHub Environment's required reviewers, a different
control. `—` means the key has no effect there. `split` and `review` default to on;
writing `false` gives something up. `apply_mode` is the one enum.

| Key (default) | Holds back | Bare `shipmate apply` | `shipmate apply <env>` | Merge deploy | Review | Gives up |
| --- | --- | --- | --- | --- | --- | --- |
| `review: false` (`true`) | — | On `REVIEW_REQUIRED`, applies it and holds the environments under review | Authorized on `REVIEW_REQUIRED` | — | Approving review not required; `CHANGES_REQUESTED` still holds or refuses; an unknown or absent decision fails the run. Environment reviewers untouched. At 0 required approving reviews it changes nothing: an environment under review is then held only where a code-owner review is required | The approving review before a pre-merge apply |
| `apply_mode: targeted` (`bare`) | The environment from a bare apply | Skips it: its checks and the gate stay pending | — | Applies it: environment reviewers are this path's control, and a shared environment has none | — | A bare apply does not complete the pull request: the gate stays pending until `shipmate apply <env>` names it |
| `apply_mode: auto` (`bare`) | — | Applies it | — | — | Requires `review: false` on the entry. The autoplan applies it with no comment, authorized by the write access of the pusher or of whoever marked the pull request ready. Environment reviewers untouched | The comment before a pre-merge apply |
| `split: false` (`true`) | — | Binds the bare `<env>` | Binds the bare `<env>` | Binds the bare `<env>` | Environment reviewers would stall its plans and drift sweeps too | The reviewer gate and the plan/apply OIDC subject split |
| `needs: [<env>]` (none) | Its applies, until the earlier env-levels complete (bare apply and deploy) | Env-levels in order; a failure skips the later levels | One env-level, not ordered by `needs`; `needs` still picks which upstream cells a cell waits on | Env-levels in order; a failure skips the later levels | — | Later levels wait for every earlier one |
| `after = [...]` (none) | A cell, until its upstream cells apply | Stack waves; a cell after a pending cell not applying in the run waits | Stack waves; a cell after a pending cell of another environment, or after a cell another pull request locks, waits | Stack waves | — | A dependent that reads its upstream's change takes two pull requests: plans do not follow `after` |

On a bare apply, an environment held for review, left out as `targeted`, holding a
waiting cell, or holding a cell another pull request locks skips the environments
ordered after it by `needs`, a review-exempt one included, and its cells that do not apply in the run make the cells ordered `after` them
wait, which can skip more; §Env apply order computes the whole set. An `auto`
apply adds three causes: an environment that is not `auto`, one holding a cell
whose stack the merge of the base into the branch changes, or whose apply check
records that its plan found the base changed it ([`../CONTRACT.md`](../CONTRACT.md)
§`apply_mode: auto`, Overlap), and one holding a cell an earlier apply run
attempted and did not apply (§`apply_mode: auto`, Attempted cells), which
`shipmate apply` retries. A bare or targeted apply refuses the whole run over a
cell whose stack the base changed or whose apply check is a behind record
(§`apply_mode: auto`, Behind the base, bare and targeted), and retries an attempted cell.

Sources: [`../CONTRACT.md`](../CONTRACT.md) §Comment-ops for `review` and `apply_mode`,
§Env model for `split`, §Env apply order for `needs` and the waiting cells, §Fan-out for
`after`'s waves. The four table keys are read from the default branch
(§Environment table, §Env model), so a pull request cannot change its own; a deploy
re-run reads `after` from the merged commit (§Env apply order). §"Applying chosen
environments without an approving review" has the `review` setup.

### The workflow file

A repository holds `shipmate.yml` and one drift file per sweep, from the two
fences below. `scripts/onboard` writes `shipmate.yml`, pinned; you save each
drift file yourself, under any name in `.github/workflows/`, and pin it.
`shipmate.yml` is a shim: four triggers and seven jobs, each job calling an
engine reusable workflow SHA-pinned. A drift file is one job calling engine
`drift.yml` on its cron or a dispatch. The jobs behind those calls — `facts`, `detect`, `plan` and
`summary` in engine `plan.yml`, and their equivalents on the other paths — live
in the engine, so none of what they decide is wiring you can get
wrong.

`shipmate.yml` and every drift file go in at tier 1, and four kinds of job are
this tier's: `plan`, `release`, `comment-ops` and each drift file's `drift`,
which need `<env>-plan`, `shipmate-engine` and the App key and nothing else
(`release` needs no `<env>-plan`). `release` runs when a pull request closes,
merged or not, and releases the cell locks its applies took. `deploy` runs from the
start too: on every push to the default branch it applies the merged pull request's cells still
pending, in the `<env>-apply` this tier has you create (a shared env's bare
`<env>`), then dispatches `shipmate plan` for each open pull request the push may
have put behind. The other three, `apply`, `auto` and `unlock`, wait for the
environments and secrets the apply tier creates.

The plan triggers are `pull_request_target` for the automatic plan on every push
to a pull request, and `workflow_dispatch` with `verb: plan` for the plan a
reviewer asks for by comment. Neither checks out the pull request's head by
default — `pull_request_target` runs at the *base* ref, a dispatched run at the
dispatch ref — and a dispatched run carries no pull request in its event payload
at all. The engine's `facts` job resolves the pull request once, from the event
payload on a pull-request event and from the API by the dispatched `pr_number`
otherwise, and every job below it plans the head SHA that job reports. A
payload that says draft costs one more API read of the draft flag, so a pull
request marked ready seconds after a push plans that push.

A draft pull request's autoplan plans nothing, and `shipmate / gate` goes
pending with the draft reason. Mark the pull request ready, or comment
`shipmate plan`, which plans a draft; applies still refuse a draft.

**`name: plan` on the `plan` job is a contract literal, not decoration.**
GitHub names a called workflow's check runs `<caller job> / <callee job>`, so
that name is what makes the plan cells `plan / <env> / <stack>` and lets the
plan comment's `plan` links resolve to them. Rename the `plan` job and its run
still happens, but every one of those links falls back to the workflow-run page
instead; `shipmate doctor` reports it. The other jobs display their verb:
`release`, `comment`, `deploy`, `apply`, `auto`, `unlock`, and each drift file's
`sweep`. A display `name:` changes only its own check-run names: no link resolves
through them, and doctor does not check them. Keep the job ids, though:
`shipmate doctor` checks each job's routing by its id.

**The filename is load-bearing too.** `actions/build-matrix` refuses to plan a
repository that has no `.github/workflows/shipmate.yml`; `actions/dispatch`
dispatches that one filename for every verb, choosing the job by the `verb`
input it sends; and `shipmate doctor` keys its `shipmate.yml` probe, which checks
the job name, dispatch wiring, event routing, trigger types, the `run-name`, the
`plan` job's `concurrency` and a drift job, on it. A
file under another name is reached by nothing. A drift file's name matters to
nothing: nothing dispatches it, and doctor finds a drift file by its call of
`drift.yml`.

Which trigger reaches which job, and which engine workflow it calls:

| Trigger | Job | Engine reusable workflow |
| --- | --- | --- |
| `pull_request_target` other than `closed`, or `verb: plan` | `plan` | `plan.yml` |
| `pull_request_target` `closed` | `release` | `release.yml` |
| `issue_comment` | `comment-ops` | `comment-ops.yml` |
| `push` to the default branch | `deploy` | `deploy.yml` |
| `verb: apply` | `apply` | `apply.yml` |
| `verb: auto` | `auto` | `apply.yml` |
| `verb: unlock` | `unlock` | `unlock.yml` |

Every job below passes a `runs_on:` input, which sets the runner of every
engine job except seventeen that run neither `terramate` nor `tofu` and stay on
`ubuntu-slim`. The `plan` job sets it once as the `&runner` anchor,
`ubuntu-26.04-arm` by default, and the other six repeat it with `*runner`.
The drift fence writes the label itself, because an anchor cannot cross
files. Set both to a label your account offers, such as `ubuntu-latest` for
x64; one it does not leaves those jobs waiting for a runner that never
arrives. [`aws.md`](aws.md) §Runner choice lists the jobs on each runner.

```yaml
name: shipmate
run-name: >-
  ${{ github.event_name == 'workflow_dispatch'
  && format('shipmate · {0} pr={1} ref={2} comment={3}', inputs.verb, inputs.pr_number, inputs.ref, inputs.comment_id)
  || format('shipmate · {0}', github.event_name == 'pull_request_target'
  && github.event.action == 'closed' && 'release'
  || github.event_name == 'pull_request_target' && 'plan'
  || github.event_name == 'issue_comment' && 'comment' || 'deploy') }}
on:
  pull_request_target:
    types: [opened, synchronize, reopened, ready_for_review, closed]
  issue_comment:
    types: [created]
  push:
    branches: [main]
  workflow_dispatch:
    inputs:
      # Only verb is required: one schema serves four verbs, and GitHub answers 422 to an
      # empty required input. The engine refuses a plan with no number, an apply with no ref
      # or no comment id.
      verb:
        description: What to run (plan, apply, unlock or auto)
        type: choice
        options: [plan, apply, unlock, auto]
        required: true
      environment:
        description: "Target environment (apply and unlock; empty apply = every environment without apply_mode: targeted)"
        required: false
        default: ''
      ref:
        description: PR head SHA (apply, unlock and auto)
        required: false
        default: ''
      pr_number:
        description: Pull request number (plan, apply and auto)
        required: false
        default: ''
      comment_id:
        description: Command comment id (plan, apply and unlock)
        required: false
        default: ''
# Deny by default: each job grants its own permissions, so a job that loses its block gets none.
permissions: {}
jobs:
  # Names the plan checks `plan / <env> / <stack>` (`<caller job> / <callee job>`),
  # the names the plan comment links to.
  plan:
    name: plan
    # `github.event.inputs` reads under pull_request_target too, and the concurrency group
    # relies on it. apply and unlock use `inputs.*`, the only form that applies declared
    # defaults, so an omitted `environment` reads as ''.
    if: (github.event_name == 'pull_request_target' && github.event.action != 'closed') || (github.event_name == 'workflow_dispatch' && github.event.inputs.verb == 'plan')
    concurrency:
      group: plan-${{ github.event.pull_request.number || github.event.inputs.pr_number }}
      # A ready run, a dispatched plan and any re-run wait for the run in flight;
      # a push, open or reopen run cancels it.
      cancel-in-progress: ${{ github.event_name == 'pull_request_target' && github.event.action != 'ready_for_review' && github.run_attempt == '1' }}
    uses: ship-iac/shipmate/.github/workflows/plan.yml@<engine-sha>  # see the latest release
    # Required: the callee is capped by these; fewer kills the run with no log.
    permissions:
      contents: read
      pull-requests: read
      id-token: write
    secrets: &engine-secrets
      SHIPMATE_APP_PRIVATE_KEY: ${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}
      SHIPMATE_ENCRYPTION_KEY: ${{ secrets.SHIPMATE_ENCRYPTION_KEY }}
      # Keep even without a repository secret: it passes the `<env>-plan` / `<env>-apply`
      # environment's envelope through. Delete it and nothing arrives.
      SHIPMATE_SECRETS: ${{ secrets.SHIPMATE_SECRETS }}
    # Runner for engine jobs but those on ubuntu-slim (docs/aws.md §Runner choice);
    # `*runner` reuses it, drift files set their own. ubuntu-latest for x64.
    with:
      runs_on: &runner ubuntu-26.04-arm
  # Releases the pull request's cell locks, merged or not.
  release:
    if: github.event_name == 'pull_request_target' && github.event.action == 'closed'
    # Its own group: the plan group cancels the run in flight.
    concurrency:
      group: release-${{ github.event.pull_request.number }}
      cancel-in-progress: false
    uses: ship-iac/shipmate/.github/workflows/release.yml@<engine-sha>  # see the latest release
    permissions: {}
    secrets:
      SHIPMATE_APP_PRIVATE_KEY: ${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}
    with:
      runs_on: *runner
  comment-ops:
    name: comment
    # The engine drops comments on issues; this only selects the event.
    if: github.event_name == 'issue_comment'
    uses: ship-iac/shipmate/.github/workflows/comment-ops.yml@<engine-sha>  # see the latest release
    permissions:
      contents: read
      issues: write
      pull-requests: write
      actions: read
    secrets:
      SHIPMATE_APP_PRIVATE_KEY: ${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}
    with:
      runs_on: *runner
  deploy:
    # Display only: the job path reads `shipmate / deploy / waves / lane <k> of <n> / L<i>-W<w> / <env> / <stack> / apply`.
    name: deploy
    if: github.event_name == 'push'
    concurrency:
      group: deploy-main
      cancel-in-progress: false
    uses: ship-iac/shipmate/.github/workflows/deploy.yml@<engine-sha>  # see the latest release
    permissions: { contents: read, checks: read, pull-requests: read, actions: read, id-token: write }
    secrets: *engine-secrets
    with:
      runs_on: *runner
  apply:
    if: github.event_name == 'workflow_dispatch' && inputs.verb == 'apply'
    uses: ship-iac/shipmate/.github/workflows/apply.yml@<engine-sha>  # see the latest release
    permissions: { contents: read, checks: read, pull-requests: read, actions: read, id-token: write }
    secrets: *engine-secrets
    with:
      environment: ${{ inputs.environment }}
      ref: ${{ inputs.ref }}
      pr_number: ${{ inputs.pr_number }}
      runs_on: *runner
  # Dispatched by the autoplan when its plan covers an `apply_mode: auto` environment;
  # no comment selects it.
  auto:
    if: github.event_name == 'workflow_dispatch' && inputs.verb == 'auto'
    uses: ship-iac/shipmate/.github/workflows/apply.yml@<engine-sha>  # see the latest release
    permissions: { contents: read, checks: read, pull-requests: read, actions: read, id-token: write }
    secrets: *engine-secrets
    with:
      auto: true
      ref: ${{ inputs.ref }}
      pr_number: ${{ inputs.pr_number }}
      runs_on: *runner
  unlock:
    if: github.event_name == 'workflow_dispatch' && inputs.verb == 'unlock'
    uses: ship-iac/shipmate/.github/workflows/unlock.yml@<engine-sha>  # see the latest release
    permissions: { contents: read, checks: read, pull-requests: write, actions: read, id-token: write }
    secrets:
      SHIPMATE_SECRETS: ${{ secrets.SHIPMATE_SECRETS }}
    with:
      environment: ${{ inputs.environment }}
      ref: ${{ inputs.ref }}
      runs_on: *runner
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

**The `permissions:` block on each calling job is not optional.** A called
workflow's permissions are capped at the `uses:` boundary, so each block above
has to grant every scope the callee's own jobs request. Grant less and the run
dies at startup — no job, no log, no annotation and no `shipmate / gate`. That
is fail-closed, since nothing merges without the gate, but nothing on the run
page says why. Copy each block whole rather than trimming it.

The top-level `permissions: {}` is a floor, not a grant the jobs inherit. A
job-level block replaces the workflow default rather than intersecting it, so
what a job declares is what its callee is capped at, and a job that loses its
block gets nothing.

**`verb` is the one required input, and every other is optional with an explicit
default.** One schema serves four verbs, and GitHub reads an empty value for a
`required: true` input as not provided, answering HTTP 422 before the run starts
— so requiring `pr_number` would refuse every `unlock`, whose dispatch body does
not carry one. No human
fills a form here either — `actions/dispatch` mints an App token and sends a body
the engine builds — so `required: true` protects no real caller.

The engine is the validator, and it is the only layer with enough context to be
one: `actions/pr-facts` refuses a dispatched plan with no number, naming it, and
`apply-detect` and `unlock-detect` run `validate_head_sha` and `validate_env`. It
knows which values are legitimately empty, and its errors are annotations on the
run naming the actual value. Keep new inputs optional for the same reason — `required` is the
default a new input drifts back to, and it reopens this exactly.

`id-token: write` is there for the cells' cloud credentials, on every job whose
callee runs one — that is every job but `comment-ops` and `release`, whose
callees ask for no such scope, and it applies to consumers with no cloud credentials at all. The
engine runs `aws-actions/configure-aws-credentials` in the `plan` job, gated on
a role resolving non-empty. That role is the `aws.plan` of the identity the
environment names in the table, read from the default branch, and nothing but
that table, a literal or a variable reference in it, can supply one. The step is
skipped, and the consumer runs with no cloud credentials, wherever the cell
resolves no role;
where it resolves one, the role's own trust-policy claim condition is the bound
([`hardening.md`](hardening.md) §7–9). The grant is required either way,
because the job requests it whether or not the step fires.

**The state path is read from `tofu init`, not configured.** A local backend's
state is cached at the path `tofu init` records for each stack, encrypted with
`SHIPMATE_ENCRYPTION_KEY`, and restored before every plan and saved after
every apply; a remote backend such as this
page's S3 example owns its state, and the engine's state steps are skipped
([`../CONTRACT.md`](../CONTRACT.md) §State backend).

`SHIPMATE_ENCRYPTION_KEY` is required: it encrypts every plan artifact and a
local backend's cached state, and a cell without it refuses. Generate it with
`openssl rand -base64 32`: use a random value, not a human passphrase, because
anyone who can read the repository's Actions runs can download the ciphertext
([`hardening.md`](hardening.md) §What none of this fixes). Set it as a
repository or organization secret, or as the same value on both `<env>-plan`
and `<env>-apply`. An environment secret reaches only a job that binds that
environment, and a plan cell binds its own plan environment, so these placements
fail ([`../CONTRACT.md`](../CONTRACT.md) §Plan artifact encryption):

- As a variable, every cell refuses it by name.
- As a secret on `shipmate-engine`, it reaches no cell, so every plan cell
  refuses at `Require the encryption key`, before it initializes the stack.
- As a secret on `<env>-apply` alone, every plan cell in that environment
  refuses the same way.
- As a secret on `<env>-plan` alone, every apply in that environment refuses at
  `Decrypt reviewed plan artifact`.
- As different values on `<env>-plan` and `<env>-apply`, every apply in that
  environment refuses at `Decrypt reviewed plan artifact`
  ([`troubleshooting.md`](troubleshooting.md) has the remedy).

#### Allow shipmate's events on a public repository

From 2026-12-02 GitHub blocks `pull_request_target` in a public repository
unless a repository Actions event policy allows it. A private or internal
repository needs no policy. Without one, every autoplan ends `startup_failure`
with no job and creates no new `plan / ` check, plan comment or `shipmate / gate`
status. The `release` run of a closed pull request is blocked the same way, so
a pull request closed without merging keeps its cell locks; a merged one's are
still released by the merge deploy's `summary`, which runs on `push`, when
the deploy mapped the merge to its pull request
([`troubleshooting.md`](troubleshooting.md) §A public repository's pull request
gets no plan, comment or gate status).

Once `shipmate.yml` is committed, create the policy in Settings → Actions →
Policies:

- target the workflow path `.github/workflows/shipmate.yml`, and exclude none;
- set enforcement to active;
- allow exactly the events under `on:` in the `shipmate.yml` fence above:
  `pull_request_target`, `issue_comment`, `push` and `workflow_dispatch`.

GitHub's documentation says such a policy allows the events. shipmate has not
yet observed a run under the block with the policy in place.

`scripts/onboard` reports whether the repository's own policies allow these
events; it does not create the policy, and it does not read an organization or
enterprise policy. To read the policy back, find its ID with
`gh api repos/OWNER/REPO/actions/policies`, then run:

```bash
gh api repos/OWNER/REPO/actions/policies/ID --jq '{enforcement, conditions, rules}'
```

It prints:

```json
{"conditions":{"workflow_path":{"exclude":[],"include":[".github/workflows/shipmate.yml"]}},"enforcement":"active","rules":[{"parameters":{"allowed_events":["pull_request_target","issue_comment","push","workflow_dispatch"]},"type":"restrict_action_events"}]}
```

## Required — apply

This tier gets you `shipmate apply` and `shipmate unlock` in a pull request
comment (a pre-merge apply of the reviewed plan, through the `apply`
job, and an OpenTofu state lock release through `unlock`), and the environment protection that
also governs the idempotent post-merge apply the tier-1 `deploy` job runs on
push to the default branch.

`shipmate apply` runs only for a commenter with write or admin permission on the
repository, on a pull request whose head branch is in this repository, that is
mergeable and satisfies the branch ruleset's review policy, and only against a
plan for the pull request's current head, and only on a pull request that is not
a draft — the six apply requirements in
[`../CONTRACT.md`](../CONTRACT.md) §Comment-ops
([`concepts.md`](concepts.md) §Comment-ops for the shape). A refused comment
names which requirement failed. Each cell an apply runs is locked to the pull
request until it merges or closes; another pull request's apply leaves that
cell pending and names the holder, and `shipmate unlock <env> --evict` releases
the lock on a cell the commenting pull request still applies. The whole command
refuses and releases nothing, naming each holder and its cause, when a holder is
stacked on the commenting pull request through a chain of pull requests at any
depth, or when a holder's walk ran out of pages (commenting again refuses the
same way: retarget the holder to the default branch, or wait until it merges or
closes); that reply also names any holder whose read failed. When no holder
blocks, a holder whose pull request cannot be read, or a holder's run that may
still apply, refuses too, and the reply says to comment again
([`../CONTRACT.md`](../CONTRACT.md) §Cell locks). Stacking pull requests that
change the same cells is not recommended: while a holder is stacked, eviction
refuses, and the holder has to be retargeted to the default branch and merged
first ([`../CONTRACT.md`](../CONTRACT.md) §Cell locks).

**The two are coupled.** If you require `shipmate / gate` as a
branch-protection check — tier 3 — then applies have to happen pre-merge, because
the gate stays non-green while any `apply / <env> / <stack>` check is pending. A
repository that only ever reaches the `deploy` job can never green the gate, so
the merge that would trigger it deadlocks. Post-merge deploys alone are
therefore sufficient only for a repository that does *not* require the gate.

### Environment setup

These are the environment-level settings behind the credential controls
[`hardening.md`](hardening.md) #6–9 describes; the reviewer question below is
the one that page leaves to you. `scripts/onboard` creates each `<env>-apply`
with the deployment branch policy; the reviewer settings are yours, and it lists
the environments awaiting them. Create each environment with
`gh api -X PUT repos/<owner>/<repo>/environments/<name>`, then set protection
rules from Settings → Environments → `<name>` (or the API):

- **Every `<env>-apply` — deployment branch policy restricted to the default
  branch.** Closes the direct-branch-secret path
  ([`hardening.md`](hardening.md) #17). This is the baseline: an apply or
  unlock that would bind an environment with no branch policy is refused before
  it starts. It is not a reviewer gate: the secrets are released without a
  human seeing the deployment. A shared env has no `<env>-apply`; the policy goes on its bare
  `<env>`, where it is the one control of this set that still applies — and,
  because plan cells run at the pull request's base ref, it also refuses any
  plan cell whose base ref it does not name ([`hardening.md`](hardening.md) #6).
- **Required reviewers and "Prevent self-review" — per environment, your
  call.** This applies to every env that has an `<env>-apply`. A shared env is
  not one of
  them: a reviewer on the bare `<env>` stalls the plan cells and every
  drift sweep covering it too, so the gate there is unavailable rather than declined, and
  turning it on later means splitting the environment again
  ([`hardening.md`](hardening.md) #6). With them, an apply to that environment
  pauses for a named team, and that pause is the one gate an App installation
  token cannot forge, since a reviewer decision is a human action a minted
  token cannot take. Without them the tier is self-service and applies proceed
  unattended. On a private repository below Enterprise, GitHub refuses required
  reviewers and wait timers, so the apply gate is then an approving-review
  `pull_request` rule on the default branch, which `scripts/onboard` does not
  create ([`branch-protection.md`](branch-protection.md) §Reproducible
  ruleset), and the set of people with write access. Teams commonly gate
  production and leave dev self-service; the maximally-hardened position gates
  every apply environment where the plan allows it.
  [`hardening.md`](hardening.md) #6 states what each choice costs — shipmate
  does not make it for you.
- **Pair a reviewer-gated environment with `apply_mode: targeted` in
  `.github/shipmate-config.yml`.**
  Set it on the bare env's entry (`environments.prod` — neither `prod-plan`
  nor `prod-apply`). A bare `shipmate apply` then skips it. While
  `shipmate / gate` is a required check, it is only ever reached via the
  targeted `shipmate apply prod`, which pauses for the environment reviewer;
  without that check, a cell left pending at merge applies post-merge, because
  the `deploy` job holds no environment back.

### The apply jobs

This tier adds no file. The `apply`, `auto` and `unlock` jobs are already in
the `shipmate.yml` published above (§[The workflow file](#the-workflow-file));
what this tier does is create the environments and secrets they need. The
`comment-ops` job that dispatches `apply` and `unlock`, the `plan` job whose
autoplan dispatches `auto`, and the `deploy` job are tier 1's;
`comment-ops` is described here because this is where its verbs land.

The `comment-ops` job turns a `shipmate <verb>` pull request comment into an
authorized `workflow_dispatch` of `shipmate.yml` itself, carrying the parsed verb
as the `verb` input. The `if:` on that job selects the `issue_comment` event and
nothing else: `issue_comment` fires on issues too, and the engine's own `ops` job
carries that filter, so a consumer cannot drop it. The engine `ops` job's
`if:` also skips a comment by a bot or one without `shipmate` in it.

Two reactions on the command comment show its progress. 👀 means shipmate
accepted the command. 🚀 means a run claimed it: for `shipmate plan` and
`shipmate apply`, the shipmate App's 🚀 marks the one run of that comment that
does the work; for `shipmate unlock` it is `github-actions[bot]`'s and only
marks the run started ([`../CONTRACT.md`](../CONTRACT.md) §Comment-ops,
"Reactions and the comment claim").

The engine's `ops` job behind that call binds `shipmate-engine`.
`shipmate-engine` is the one *literal* environment name that appears in workflow
YAML
([`../CONTRACT.md`](../CONTRACT.md)'s one carve-out to "no env names in workflow
YAML — ever"), because it names a single fixed thing rather than a per-repo
logical environment.

Every one of its appearances is inside an engine reusable workflow, and no
consumer file names it: your jobs pass the App key by name and bind no
environment of their own. The `ops` job can declare it because an
`issue_comment` run evaluates at the default branch's tip, which is what the
environment's branch policy admits — the same reason engine `drift.yml`'s
`issues` job can, on a drift file's `schedule` or a `workflow_dispatch` at the
default branch.

`shipmate apply` lands on the `apply` job, which calls the engine's `apply.yml`
with the dispatched `environment`: a targeted `shipmate apply <env>` sends one
and applies that environment alone; a bare `shipmate apply` sends none and
applies every pending environment in `needs` order. The job reads
`inputs.environment` rather than `github.event.inputs.environment`, because only
the `inputs` context applies the declared default, which is what makes an
omitted key read as the empty string.

No comment lands on the `auto` job. A plan run's `summary` dispatches
`verb: auto` after an autoplan that changes a cell of an `apply_mode: auto`
environment, or its `defer-auto` job after a ready-for-review run that deferred
to such a plan, skipped when that plan published that no `auto` environment changed,
and the job calls `apply.yml` with `auto: true`
(§Applying an environment after a push or ready click).

The apply runs of one pull request run one at a time: a later `shipmate apply`
or `auto` run waits until the earlier one ends
([`../CONTRACT.md`](../CONTRACT.md) §Comment-ops, "One apply run per pull
request").

`shipmate unlock <env>` lands on the `unlock` job. It calls the engine's
`unlock.yml`, which takes `environment`, `ref` and `SHIPMATE_SECRETS` — releasing
a state lock reads no plan artifact and mints no App token, so it declares neither
engine secret, and mapping a secret the callee does not declare is a load-time
rejection with no job and no log. That is why the `unlock` job is the one job of
the file whose `secrets:` block names no engine credential.

The `deploy` job applies, on push to the default branch, every reviewed plan
whose apply check is still pending — so it no-ops when everything was applied
pre-merge. Its `name: deploy` is display only: the run's job path reads
`shipmate / deploy / waves / lane <k> of <n> / L<i>-W<w> / <env> / <stack> / apply`.

### Why the jobs name their secrets

Every snippet above that passes secrets at all passes them by name, and none uses
`secrets: inherit`.
Two reasons, and the second one is a hard failure:

- `inherit` hands the engine every secret your repository can see, not the three
  it names ([`hardening.md`](hardening.md) §What the engine receives).
- **`inherit` works only within one organization or enterprise.** Called from a
  repository outside the engine's organization it delivers nothing. It does
  not fall back, it *suppresses*: the callee job binds
  `shipmate-engine`, that environment resolves in your own
  repository, and its value would have been used, except that `inherit`
  replaced the secrets context wholesale. So "add the environment and keep
  `inherit`" does not work; the App key never arrives, and every App-authored
  surface silently fails to exist — no `shipmate / gate`, no pending
  `apply / <env> / <stack>` checks, no plan comment.

Pass only what each callee declares. `comment-ops.yml` declares
`SHIPMATE_APP_PRIVATE_KEY` alone — it mints an App token, reads no plan
artifact, and runs no cell. `plan.yml`, `drift.yml`, `apply.yml` and
`deploy.yml` declare `SHIPMATE_ENCRYPTION_KEY` too, because each of them writes
or reads an encrypted plan artifact or encrypted local state. Every callee that runs a cell —
`plan.yml`, `drift.yml`, `apply.yml`, `deploy.yml` and `unlock.yml` — also declares
`SHIPMATE_SECRETS`, which is why `unlock.yml` declares neither engine secret and
still takes a `secrets:` block.
Naming a secret the callee does not declare is a load-time error that kills the
run with no job and no log.

### Consumers outside the engine's organization

Register and install your own App in your own organization
([`github-app.md`](github-app.md) steps 1–4). Nothing else changes. In
particular the key placement does not: it stays a secret on your own
`shipmate-engine` environment, with a deployment branch policy naming your
default branch ([`github-app.md`](github-app.md) §5), and it never becomes a
repository or organization secret. A called workflow's `environment:` resolves
in the calling repository, so only the workflow *file* comes from the engine's
organization — the credential never leaves yours.

An environment's value also wins over whatever the caller passes, empty
included. A calling job that binds no environment therefore passes
`${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}` as an empty string and the mint still
succeeds, which is why the same fence serves both same-organization and
cross-organization consumers.

`SHIPMATE_ENCRYPTION_KEY` is the exception, and it is not affected by the
boundary. The apply cells bind the env's apply environment, not `shipmate-engine`,
so `shipmate-engine` cannot supply that secret: it travels down the call chain as
a repository or organization secret you pass by name, or is set as the same
value on both `<env>-plan` and `<env>-apply`.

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

## Optional

### Variables and secrets your stacks need

Anything a stack needs that the repository does not hold — a provider endpoint,
an API key — reaches a cell through one of two channels: ordinary GitHub
variables, and a `SHIPMATE_SECRETS` envelope. Both are optional; a repository
that needs neither sets nothing.

**Keep configuration in Git.** Native `.tfvars` and Terramate-generated
configuration stay the first option for endpoints, sizes and resource settings.
These channels exist for inputs that genuinely come from outside the repository
— credentials, and values the repository should not hold. Do not re-create your
stacks' configuration as GitHub variables. A value in `.github/shipmate-config.yml`
can name a variable instead ([`../CONTRACT.md`](../CONTRACT.md) §Variable
references).

What carries what:

| carries | mechanism | your effort |
| --- | --- | --- |
| provider environment variables (`CONFLUENT_CLOUD_ENDPOINT`, `DATADOG_SITE`) | a plain GitHub variable, exported under its stored name | set the variable |
| `TF_VAR_*` for a conventional lower/snake_case OpenTofu name | a plain GitHub variable, suffix lowercased on export | set the variable |
| `TF_VAR_*` for an upper- or mixed-case OpenTofu name | `SHIPMATE_VARS`, a JSON envelope whose keys keep their case | write one JSON object |
| secrets, of any name shape | `SHIPMATE_SECRETS`, the same envelope shape held in a secret | write one JSON object |

**`TF_VAR_*` suffixes are lowercased on export**, which is surprising and worth
one paragraph. GitHub uppercases a variable name when it stores it — whichever
case you typed, through the API as through `gh` — and OpenTofu matches
`TF_VAR_<name>` case-sensitively on Linux. Conventional OpenTofu variable names
are lowercase, so the cell lowercases the suffix: `TF_VAR_ENDPOINT` →
`TF_VAR_endpoint` → `variable "endpoint"`, and `TF_VAR_MY_THING` reaches
`variable "my_thing"`. A variable declared with uppercase or mixed-case letters
— `variable "ENDPOINT"`, `variable "myThing"` — is reachable only through
`SHIPMATE_VARS`, whose JSON keys are exported exactly as written.

**`SHIPMATE_VARS` costs no workflow edit.** It is a GitHub variable, so it
arrives like any other one — nothing to declare, nothing to map. Only
`SHIPMATE_SECRETS` touches `shipmate.yml`, because only secrets cross the
declaration boundary; the five cell-running jobs of `shipmate.yml` and each
drift file's `drift` job already carry its line, and the comment on the `plan`
job's line says why deleting it breaks the channel — the others carry the same
line without a comment.

**One is a variable and one is a secret, and swapping them fails.** Setting
`SHIPMATE_SECRETS` as a variable is refused by name, because as a variable its
value is readable by anyone who can see the repository and nothing in it reaches
a cell; the run fails telling you to rotate what it held. A
`SHIPMATE_APP_PRIVATE_KEY`, `SHIPMATE_ENCRYPTION_KEY` or `SHIPMATE_PLAN_PASSPHRASE`
variable is refused too, each with its own message: rotate the key and set it as
a secret on `shipmate-engine`; choose a new encryption key and set it as a
repository or organization secret; and, because a `SHIPMATE_PLAN_PASSPHRASE`
variable can hold an encryption key, delete it and choose a new
`SHIPMATE_ENCRYPTION_KEY` if it holds that value. In both encryption-key cases
the new key cannot decrypt cached local state ([`../CONTRACT.md`](../CONTRACT.md)
§Plan artifact encryption, "Rotation"). The other direction cannot be
caught: `SHIPMATE_VARS` set as a secret is never read — nothing maps it into a
cell — so the keys simply never appear, with no error anywhere.

**Set shared values once.** A repository-level variable or secret serves both
tiers, and an organization-level one serves every repository — except that on
GitHub Free, organization **variables** do not reach a **private** repository,
so a consumer on Free with a private IaC repository holds none of the variable
side at the organization tier. Add an environment-level value only where one
genuinely differs, and reserve the `<env>-plan` / `<env>-apply` split for read
and write credentials.

**Envelopes replace, they do not merge.** An environment-level
`SHIPMATE_SECRETS` replaces the repository-level one whole, and so does an
environment-level `SHIPMATE_VARS`. There is no key-by-key merge across tiers, so
an environment envelope must carry every key that environment needs, not only
the ones that differ. Repository secret `SHIPMATE_SECRETS`:

```json
{"CONFLUENT_CLOUD_API_KEY": "read-key", "DATADOG_API_KEY": "dd-key"}
```

and the same secret on the `prod-apply` environment, meaning to swap in the
write key:

```json
{"CONFLUENT_CLOUD_API_KEY": "write-key"}
```

Cells on `prod-apply` then see no `DATADOG_API_KEY` at all: the repository
envelope is not consulted, not merged. The environment value has to name both
keys.

[`../CONTRACT.md`](../CONTRACT.md) §Consumer variables and secrets is the full
policy — the names shipmate reserves, which environment supplies which key, what
a value that differs between the two tiers does to the apply-match fingerprint,
and what masking does and does not cover.

### Drift detection

Each drift file's `drift` job plans every stack × environment, or the cells its
`tags` query selects, on its schedule or a `workflow_dispatch`, against real
state, then opens, updates and closes drift Issues from what those cells
report. The engine jobs behind it that hold a credential run only at the
default-branch ref; it needs the `shipmate-engine` environment from the plan
tier. `scripts/onboard` does not write it: save it from the `shipmate drift`
fence in §The workflow file. Name, edit and split drift files freely — a `tags`
query, other crons. When no workflow file calls `drift.yml`, `shipmate doctor`
reports a notice. `scripts/onboard --app-id <id> --dry-run` reads the drift files in the
working tree and names the cells none of them sweeps, a query or clause matching
no cell, and a sweep above the 256-cell limit; re-run it after adding, editing or
deleting a drift file. Scoping a sweep and what it costs are in
[`drift.md`](drift.md).

### Recipe: automerge after apply

Because the merge gate is the single `shipmate / gate` check, GitHub's
native auto-merge composes with shipmate for free — no engine configuration,
no extra workflow. Once auto-merge is armed on a PR, finishing the applies is
the last green check, so the PR merges itself:

1. **One-time repo setting:** allow auto-merge —
   `gh repo edit <owner>/<repo> --enable-auto-merge` (or Settings → General →
   "Allow auto-merge").
2. **Per PR:** review and approve, arm auto-merge
   (`gh pr merge <n> --auto --merge`, or the "Enable auto-merge" button), then
   comment `shipmate apply`. When every environment's applies complete,
   `shipmate / gate` flips to `success` and GitHub merges the PR.

Properties that fall out of the existing gate semantics:

- **`targeted` environments still gate.** An environment whose entry holds
  `apply_mode: targeted` is skipped by the bare `shipmate apply` and its apply checks
  stay pending — gate stays pending, so auto-merge waits until someone runs the
  targeted `shipmate apply <env>`. Arming auto-merge never weakens the
  apply-before-merge guarantee; it only removes the final click.
- **Stale bases don't sneak through the merge.** With "require branches up to
  date" (strict), a base moved since the plans ran blocks the auto-merge until
  the branch is updated. Each merge puts every other open pull request behind
  the base, and updating one re-plans it on the new head: one plan run per
  update. A pull request already applied usually re-plans with no changes,
  when nothing merged since touched its stacks, and its gate goes `success`
  without another apply. Otherwise its gate goes `pending` until the fresh
  plans are applied. The exact-plan invariant is preserved.

  Strict gates the merge and nothing else, so it does not protect the apply. A
  stack that both the branch and main changed is not planned on a stale branch:
  it is behind, and every `shipmate apply` refuses or holds it, since its plan
  was made without main's change
  ([`branch-protection.md`](branch-protection.md)). Update the branch from the
  base and push before commenting `shipmate apply`.
- **The post-merge deploy still runs.** GitHub performs the auto-merge as the
  user who armed it (not `GITHUB_TOKEN`), so the resulting push event triggers
  the `deploy` job normally — which no-ops idempotently when everything was
  applied pre-merge.
- **Any merge method works.** Squash merges are fine: `deploy-detect` maps the
  merge commit back to the PR head SHA through GitHub's API, not the commit
  graph. It reads the commit→PR association (`commits/<sha>/pulls`) and takes
  only the pull request whose `merge_commit_sha` is the pushed commit; while the
  association stays empty, it takes the merged pull request (`merged_at` set) whose
  `merge_commit_sha` is the merge commit, from one page of the 100 most
  recently updated closed pull requests into the branch.

### Applying chosen environments without an approving review

The branch ruleset's review requirement is repository-wide, so requiring an
approval before merge also requires one before every apply. To keep a low-tier
environment self-service while the rest stay under review, set `review: false` on its
entry in `.github/shipmate-config.yml`:

```yaml
# .github/shipmate-config.yml
layout: tf_vars

environments:
  dev-eu:
    region: eu-west-1
    review: false
```

Your workflow file needs no line for it, and neither does a repository setting.
Comment-ops and every apply form each resolve the flag themselves, from the file
on your **default branch** — so an edit takes effect when it merges, and a pull
request cannot exempt itself. Set it on no entry and every environment keeps
the ruleset's requirement.

The `comment-ops` and `apply` jobs must pin one engine commit:
`comment-ops.yml` authorizes an apply that `apply.yml`
enforces, so at different commits an apply authorized under one engine's rule is
enforced by another's, or by none. [`releasing.md`](releasing.md) § Re-pin a consumer
moves every pin together.

What the exemption does and does not cover, including a bare `shipmate apply`
on an unreviewed pull request, is in [`../CONTRACT.md`](../CONTRACT.md)
§Comment-ops; how it compares with an environment's `required_reviewers` is in
[`hardening.md`](hardening.md) §3–5.

### Applying an environment after a push or ready click

To apply a low-tier environment with no comment at all, set `apply_mode: auto`
beside `review: false` on its entry:

```yaml
# .github/shipmate-config.yml
layout: tf_vars

environments:
  dev-eu:
    region: eu-west-1
    review: false
    apply_mode: auto
```

Each autoplan that a push onto a ready pull request or the ready-for-review
click starts (event action `opened`, `synchronize` or `ready_for_review`), and
whose plan changes a cell in `dev-eu`, then dispatches the fence's `auto` job.
That job applies the environment's pending cells when the pusher or the clicker
has write access; it runs as the shipmate App. A ready-for-review run that defers
to the push run's plan dispatches it the same way, authorized as the clicker.
The table refuses `apply_mode: auto` without `review: false`. A draft or
unmergeable pull request, one whose newest plan came from a `shipmate plan`
comment, or one just reopened, does not apply this way; comment
`shipmate apply` instead. A cell whose stack the merge of the base into the
branch changes, or removes files it owns, stays pending until the branch is
updated from the base; a merge conflict, or a failure to read the base or run
that detection, refuses the run ([`troubleshooting.md`](troubleshooting.md)).
[`../CONTRACT.md`](../CONTRACT.md) §`apply_mode: auto` has every condition, and
[`troubleshooting.md`](troubleshooting.md) has each refusal.

### Further hardening

Everything above is the minimum that works. [`hardening.md`](hardening.md) is the
numbered set of settings that bound who can make the engine act at all, and what
each one does and does not claim.
