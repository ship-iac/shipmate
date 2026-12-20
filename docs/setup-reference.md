# Setup reference

A reference to the settings behind [`getting-started.md`](getting-started.md):
what `scripts/onboard` writes and checks, the GitHub Environments, the
environment table, how the workflow file reaches the engine, and the optional
channels and recipes. Read a section when a step or a checklist item points at
it. [`../CONTRACT.md`](../CONTRACT.md) §Keys owns the table's schema and
[`github-app.md`](github-app.md) the App runbook.

## Untagged stacks and declared environments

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
it applies. Otherwise that apply refuses, because the `<env>-apply` it binds
does not exist or, for a `split: false` entry, because the bare `<env>` the
pull request's plan auto-created has no deployment branch policy. Until a stack tags it, `scripts/onboard` names
it on its `.github/shipmate-config.yml` checklist item, and every whole-tree run (the
drift sweep, `shipmate unlock`, a bare `shipmate apply`) warns that the table
declares an environment no stack tags; that warning is expected.

## Arriving from another TACO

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

Three detect jobs report the shape as a `::notice::` line — stack count, `after`
edge count, dependency levels, and how many stacks would apply concurrently. A reader
who knows the repository can judge that last number immediately; nobody else
can. Exactly three print it: the detect jobs of a dispatched `shipmate apply <env>`,
of a bare `shipmate apply` and of the `auto` apply, so
it arrives after the plan review that would have been the place to fix the graph.
A plan run does not print it — seeing no such line there says nothing about the
graph. Before that point the equivalent is
`terramate experimental run-graph --label stack.dir` run locally.

**Tags.** Environment membership is derived from `env/<name>` tags and nothing
else; [Untagged stacks and declared environments](#untagged-stacks-and-declared-environments) covers adopting a repository whose
stacks carry no `env/*` tag yet.

**A named AWS profile in generated HCL.** The apply path holds only the OIDC
session, so a literal `profile` in a `provider` or `backend` block fails there
while still planning fine locally. See [`aws.md`](aws.md).

**`terramate.config.run.env` rewriting `TF_VAR_*`.** Terramate applies `run.env`
after the ambient environment, so an assignment to a name the environment table
resolves for a cell — `TF_VAR_env` and `TF_VAR_region` under the `tf_vars` layout,
`TF_WORKSPACE` under `workspace`, any name in an environment's `vars` — wins
over whatever the cell was given, invisibly, because the fingerprint is computed
outside `terramate run` and so agrees on both sides. Each plan, apply, drift and
unlock cell reads those names back through `terramate run` before `tofu init`
and refuses when one comes back changed or unset. A name the table does not
resolve for the cell is yours to set. [`../CONTRACT.md`](../CONTRACT.md)
§Env model has the rule and the `tm_try` form that keeps a local default.

## Working-tree files

**A `.gitignore` covering what shipmate writes into your working tree:**
`*.otplan`, `fingerprint.txt`, `planned-head.txt`, `plan.txt`, `plan.json`,
`cell.json`, `.terraform/`, and a local backend's state path. Left
untracked, they show up as something to commit, and a `terramate run` of
your own that omits `--no-recursive` refuses on them (`git-untracked`).
`scripts/onboard` appends each of these patterns the file lacks; a file holding
any `!` line gets nothing appended, and the missing patterns come back as a
`todo` to place yourself. Add the state path yourself.
[`../CONTRACT.md`](../CONTRACT.md) §Terramate safeguards states the rule.

## What `scripts/onboard` writes and checks

To pipe or redirect onboard's output under Windows PowerShell 5.1, run
`[Console]::OutputEncoding = [Text.Encoding]::UTF8` first. onboard writes UTF-8, and
PowerShell decodes a native command's piped output with the console code page, so `§`
reads as `┬º`.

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
- where the plan offers rulesets, a `shipmate-gate` ruleset requiring
  `shipmate / gate` under the App, once
  `.github/workflows/shipmate.yml` is on the default branch. Until then it reports
  `deferred gate ruleset`: the first pull request, carrying that file, merges
  normally because no ruleset requires the gate yet. Run the script again after
  merging it to create the ruleset; until you do, `shipmate doctor` reports that
  no active ruleset requires `shipmate / gate`. On a plan without rulesets (a
  private repository on GitHub Free) it reports `unavailable gate ruleset`
  instead, before and after the workflow file lands, creates none, and
  `shipmate doctor` reports a notice;
- `SHIPMATE_ENCRYPTION_KEY` as a repository secret, a random 32-byte value in
  base64, when no repository variable and no repository, organization or
  environment secret of that name exists (no copy is kept: §The encryption key);
- the patterns of §Working-tree files that `.gitignore` lacks, appended, unless
  it holds a `!` line;
- on a public repository, the event policy `Allow shipmate events`
  (§Allow shipmate's events on a public repository);
- `.github/workflows/shipmate.yml`, rendered from the `shipmate` fence of
  [`getting-started.md`](getting-started.md#the-workflow-file) and pinned to the engine checkout's release.

It then prints a checklist of what it does not set, because those values are
yours: the table with the cloud role, region and env identity your layout
injects, adding the repository to the App installation, an approving review
before apply, a `CODEOWNERS` entry, a git-tracked `.terraform.lock.hcl` in each
stack, the repository's Actions settings ([`hardening.md`](hardening.md) §10–12
and 20 lists the rows it checks), on a public repository an Actions event
policy onboard did not create (one that lacks one of shipmate's events, or a
policy list or policy it cannot read or judge), custom deployment protection
rules on `shipmate-engine`, stacks with neither an `env/*` tag nor
`shipmate/local` (`unmanaged stacks`), the stack-tag refusals a plan would
raise (`stack tags`), which stacks the drift files sweep (`drift sweeps`), and
the pull request carrying the workflow file and `.gitignore`. On a plan without
rulesets the approving-review and `CODEOWNERS` items are left out: neither can
take effect there.
[`troubleshooting.md`](troubleshooting.md) §What `scripts/onboard` reports defines each verb,
each item's `todo` and `cannot check` cases, and the refusals.

The checklist reads the working tree: stack tags, `.github/shipmate-config.yml` and
`.github/workflows/`. Re-run `scripts/onboard --app-id <id> --dry-run` after retagging a stack
or adding, editing or deleting a drift file.

## The environment table

Each environment needs two GitHub Environments, `<env>-plan` and
`<env>-apply`, or one bare `<env>` for an entry holding `split: false`, and the
repository needs `shipmate-engine` once: four split environments need nine.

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

The top-level `max_parallel`, `command_hints` and `tools` keys are in
[`../CONTRACT.md`](../CONTRACT.md) §Keys; stagger drift crons by `max_parallel`
([`drift.md`](drift.md) §"What it costs").

**What each environment and ordering key does.** Four are keys of an `environments` entry;
`after` is a Terramate stack attribute (`after = [...]` in the stack block). In the
review column, approving review is the branch ruleset's `reviewDecision`, and
environment reviewers are the GitHub Environment's required reviewers, a different
control. `—` means the key has no effect there. `split` and `review` default to on;
writing `false` gives something up. `apply_mode` is the one enum.

| Key (default) | Holds back | Bare `shipmate apply` | `shipmate apply <env>` | Review | Gives up |
| --- | --- | --- | --- | --- | --- |
| `review: false` (`true`) | — | On `REVIEW_REQUIRED`, applies it and holds the environments under review | Authorized on `REVIEW_REQUIRED` | Approving review not required; `CHANGES_REQUESTED` still holds or refuses; an unknown or absent decision fails the run. Environment reviewers untouched. At 0 required approving reviews it changes nothing: an environment under review is then held only where a code-owner review is required | The approving review before an apply |
| `apply_mode: targeted` (`bare`) | The environment from a bare apply | Skips it: its checks and the gate stay pending | — | — | A bare apply does not complete the pull request: the gate stays pending until `shipmate apply <env>` names it |
| `apply_mode: auto` (`bare`) | — | Applies it | — | Requires `review: false` on the entry. The autoplan applies it with no comment, authorized by the write access of the pusher or of whoever marked the pull request ready. Environment reviewers untouched | The comment before an apply |
| `split: false` (`true`) | — | Binds the bare `<env>` | Binds the bare `<env>` | Environment reviewers would stall its plans and drift sweeps too | The reviewer gate and the plan/apply OIDC subject split |
| `needs: [<env>]` (none) | Its applies, until the earlier env-levels complete (bare apply) | Env-levels in order; a failure skips the later levels | One env-level, not ordered by `needs`; `needs` still picks which upstream cells a cell waits on | — | Later levels wait for every earlier one |
| `after = [...]` (none) | A cell, until its upstream cells apply | Stack waves; a cell after a pending cell not applying in the run waits | Stack waves; a cell after a pending cell of another environment, or after a cell another pull request locks, waits | — | A dependent that reads its upstream's change takes two pull requests: plans do not follow `after` |

On a bare apply, an environment held for review, left out as `targeted`, holding a
waiting cell, or holding a cell another pull request locks skips the environments
ordered after it by `needs`, a review-exempt one included, and its cells that do not apply in the run make the cells ordered `after` them
wait, which can skip more; [`../CONTRACT.md`](../CONTRACT.md) §Env apply order computes the whole set. An `auto`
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
(§Environment table, §Env model), so a pull request cannot change its own. §"Applying chosen
environments without an approving review" has the `review` setup.

## Environments

Every logical environment needs a GitHub Environment pair (`<env>-plan`,
`<env>-apply`), plus the one fixed `shipmate-engine` environment that holds the
App key ([`github-app.md`](github-app.md)).
Neither half of a pair is ever named in workflow YAML: the logical env comes
from Terramate stack tags at runtime, and detect adds the suffix when it stamps
the cell's binding.

Plan cells bind `<env>-plan` and apply cells `<env>-apply` (§Environment setup); an
environment sharing one bare `<env>` (below) binds that on both. The engine jobs around
the cells, such as the plan run's `summary`, bind `shipmate-engine`.

`shipmate doctor` runs on every plan run and warns for each half of a
pair that does not exist.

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

- **`shipmate-engine`** (create once per repository): [`github-app.md`](github-app.md)
  §5 creates it; use the commands there rather than a bare `PUT`, which leaves the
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
  environment names in the table (`aws.apply` for an entry holding `split: false`)
  ([`aws.md`](aws.md) §"The environment
  table"), and nothing but that table, a literal or a variable reference in it,
  can supply one. A plan
  environment can have no protection at all, so anyone who can push a branch
  can reach whatever role a plan cell resolves; what refuses it is that role's
  own trust-policy claim condition ([`hardening.md`](hardening.md) §7–9).

`.github/shipmate-config.yml` names these environments and what each cell runs
as: §The environment table.

## Environment setup

These are the environment-level settings behind the credential controls
[`hardening.md`](hardening.md) #6–9 describes; the reviewer question below is
the one that page leaves to you. `scripts/onboard` creates each `<env>-apply`
with the deployment branch policy; the reviewer settings are yours, and it lists
the environments awaiting them. Set these in
Settings → Environments → `<name>` (or the API):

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
  token cannot take. Without them the environment is self-service and applies proceed
  unattended. On a private repository below Enterprise, GitHub refuses required
  reviewers and wait timers, so the apply gate is then an approving-review
  `pull_request` rule on the default branch, which `scripts/onboard` does not
  create ([`branch-protection.md`](branch-protection.md) §Reproducible
  ruleset), and the set of people with write access. On GitHub Free a private
  repository cannot hold that rule either, so the set of people with write
  access is the whole apply gate ([`hardening.md`](hardening.md) §Plan
  prerequisites). Teams commonly gate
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
  without that check, a cell left pending at merge stays unapplied, and the
  post-merge run refuses it.

## How `shipmate.yml` reaches the engine

`shipmate.yml` is a shim: four triggers and one job, `shipmate`, calling
engine `entry.yml` SHA-pinned. `entry.yml` routes each event to the engine
reusable workflow for it, by its own jobs' `if:`. A drift file is one job calling engine
`drift.yml` on its cron or a dispatch. The jobs behind those calls — `facts`, `detect`, `plan` and
`summary` in engine `plan.yml`, and their equivalents on the other paths — live
in the engine, so none of what they decide is wiring you can get
wrong.

In `entry.yml`'s `plan`, `release`, `comment` and `post-merge` callees and in
each drift file's `drift.yml`, the jobs that write as the App bind
`shipmate-engine` and take the App key. The plan and drift cells bind
`<env>-plan` and take `SHIPMATE_ENCRYPTION_KEY` and `SHIPMATE_SECRETS`;
`release`, `comment` and `post-merge` bind no `<env>-plan`, and `post-merge`
takes `SHIPMATE_SECRETS` for its `warm` job. `release` runs when a pull request
closes, merged or not, and releases the cell locks its applies took.
`post-merge` runs on every push to the default branch that starts a workflow
([`concepts.md`](concepts.md) §Apply before merge): it applies nothing and
refuses when the merge left a cell unapplied, then tries to dispatch
`shipmate plan` for each open pull request the push may have put behind. The
other three, `apply`, `auto` and `unlock`, need the environments and secrets of
§Environment setup.

The plan triggers are `pull_request_target` for the automatic plan on every push
to a pull request, and `workflow_dispatch` with `verb: plan` for the plan a
reviewer asks for by comment. Neither checks out the pull request's head by
default — `pull_request_target` runs at the *base* ref, a dispatched run at the
dispatch ref — and a dispatched run carries no pull request in its event payload
at all. The engine's `facts` job resolves the pull request, from the event
payload on a pull-request event and from the API by the dispatched `pr_number`
otherwise. `detect` resolves it the same way itself. When `detect` succeeds, the
run plans and publishes only when both name the same head and base branch; a failed
`detect` publishes its red gate without that check. On a payload that says draft, the
`draft` job reads the draft flag once more, so a pull request marked ready
seconds after a push plans that push.


**The job id `shipmate` is a contract literal, not decoration.** GitHub names a
called workflow's check runs `<caller job> / <callee job>`, so every engine job
name starts `shipmate / <entry.yml job> / `: the plan cells read
`shipmate / plan / <env> / <stack>`. The plan comment's `plan` links and the
engine's own reads of a run's jobs find them by that name. Keep the id, and give
the job no `name:` other than `shipmate`, which would replace it in every one of
those names, so every engine read of a run's jobs refuses; `shipmate doctor`
reports a renamed job and such a `name:` at any pin.

**The filename is load-bearing too.** `actions/build-matrix` refuses to plan a
repository that has no `.github/workflows/shipmate.yml`; `actions/dispatch`
dispatches that one filename for every verb, `entry.yml` choosing the job by the
`verb` input it sends; and `shipmate doctor` keys its `shipmate.yml` probe, which
checks the one-job shape, dispatch wiring, trigger types, the `run-name`, a drift
job and, while the file pins the engine commit doctor runs from and none of the
other checks finds anything, the whole file against the `shipmate` fence of
[`getting-started.md`](getting-started.md#the-workflow-file), on it. A file under another name is reached by nothing. A drift file's name matters to
nothing: nothing dispatches it, and doctor finds a drift file by its call of
`drift.yml`.

[`../CONTRACT.md`](../CONTRACT.md) §Post-plan topology maps each trigger to its
`entry.yml` job and engine workflow, and states when a base-branch change holds
the gate and plans.

## Permissions and dispatch inputs

**The `permissions:` block on the `shipmate` job is not optional.** A called
workflow's permissions are capped at the `uses:` boundary, so the block has to
grant every scope any engine job requests, on any event. Grant less and the run
dies at startup — no job, no log, no annotation and no `shipmate / gate`. Where
a ruleset requires the gate, that is fail-closed, since nothing then merges
without it, but nothing on the run page says why. Copy the block whole rather
than trimming it. It is the ceiling of every event, `pull_request_target`
included; each `entry.yml` job narrows its own grant to what its callee requests
([`hardening.md`](hardening.md)).

The top-level `permissions: {}` is a floor, not a grant the job inherits. A
job-level block replaces the workflow default rather than intersecting it, so
what the job declares is what `entry.yml` is capped at, and a job that loses its
block gets nothing.

**`verb` is the one required input; every other is declared `{}`.** One schema
serves four verbs, and GitHub reads an empty value for a `required: true` input
as not provided, answering HTTP 422 before the run starts, so requiring
`pr_number` would refuse every `unlock`, whose dispatch body does not carry one.
An input declared `{}` is optional and reads empty when a dispatch omits it. No
human fills a form here either: `actions/dispatch` mints an App token and sends
a body the engine builds, so `required: true` protects no real caller.

The engine is the validator, and it is the only layer with enough context to be
one: `actions/pr-facts` refuses a dispatched plan with no number, naming it, and
`apply-detect` and `unlock-detect` run `validate_head_sha` and `validate_env`. It
knows which values are legitimately empty, and its errors are annotations on the
run naming the actual value. Declare a new input `{}` for the same reason: a
`required: true` one reopens this exactly.

`id-token: write` is there for the cells' cloud credentials: `entry.yml` grants
it to every job whose callee runs one — every job but `comment`, `release` and
`post-merge`, whose callees ask for no such scope — and it applies to consumers with no cloud credentials at all. The
engine runs `aws-actions/configure-aws-credentials` in the `plan` job, gated on
a role resolving non-empty. That role is the `aws.plan` of the identity the
environment names in the table (`aws.apply` for an entry holding `split: false`), read from the default branch, and nothing but
that table, a literal or a variable reference in it, can supply one. The step is
skipped, and the consumer runs with no cloud credentials, wherever the cell
resolves no role;
where it resolves one, the role's own trust-policy claim condition is the bound
([`hardening.md`](hardening.md) §7–9). The grant is required either way,
because the job requests it whether or not the step fires.

## The encryption key

**The state path is read from `tofu init`, not configured.** A local backend's
state is cached at the path `tofu init` records for each stack, encrypted with
`SHIPMATE_ENCRYPTION_KEY`, and restored before every plan and saved after
every apply; a remote backend such as the
S3 backend of [`aws.md`](aws.md) owns its state, and the engine's state steps are skipped
([`../CONTRACT.md`](../CONTRACT.md) §State backend).

`SHIPMATE_ENCRYPTION_KEY` is required: it encrypts the machine plan file and a
local backend's cached state, and a cell without it refuses. `scripts/onboard`
generates one and sets it as a repository secret when it finds the key in no
placement. That key has no copy, because GitHub never returns a secret's value:
moving it later to an organization or environment placement means a new key,
which makes every open pull request re-plan and loses a local backend's cached
state ([`../CONTRACT.md`](../CONTRACT.md) §Plan artifact encryption,
"Rotation"). To keep a copy, set it yourself before running onboard: generate it
with `openssl rand -base64 32`, a random value rather than a human passphrase,
because anyone who can read the repository's Actions runs can download the
ciphertext ([`hardening.md`](hardening.md) §What none of this fixes). onboard
first reads, in order, the repository's variables and its repository,
organization and environment secrets, stopping at the first read that fails or
is incomplete: a repository or organization secret found before that reports
`ok`; otherwise the failed read reports `cannot check` and nothing is set. A key
held only on environments reports `todo`: every environment a cell binds needs
the same value, which onboard cannot compare. Run one onboard at a time: two
runs can each set a key, the later one winning. Set it as a repository or
organization secret, or as the same value on both `<env>-plan` and
`<env>-apply`; [`../CONTRACT.md`](../CONTRACT.md) §Plan artifact encryption lists
the placements that fail.

## Allow shipmate's events on a public repository

From 2026-12-02 GitHub blocks `pull_request_target` in a public repository
unless a repository Actions event policy allows it. A private or internal
repository needs no policy. Without one, every autoplan and `release` run ends
`startup_failure` with zero jobs; [`troubleshooting.md`](troubleshooting.md)
§A public repository's pull request gets no plan, comment or gate status has the
symptoms.

`scripts/onboard` creates this policy, named `Allow shipmate events`, only after
conclusive reads show no policy restricting `shipmate.yml`'s events and no
policy named `Allow shipmate events`, and once the default branch holds
`shipmate.yml` equal to the fence, pins aside; otherwise it reports. The policy
allows these events for `.github/workflows/shipmate.yml` on every branch, and
onboard checks only the default branch's copy. By hand, in
Settings → Actions → Policies:

- target the workflow path `.github/workflows/shipmate.yml`, and exclude none;
- set enforcement to active;
- allow exactly the events under `on:` in the `shipmate.yml` fence
  ([`getting-started.md`](getting-started.md#the-workflow-file)):
  `pull_request_target`, `issue_comment`, `push` and `workflow_dispatch`.

GitHub's documentation says such a policy allows the events. shipmate has not
yet observed a run under the block with the policy in place.

`scripts/onboard` reports whether the repository's own policies allow these
events and creates the policy as above; it edits no existing policy and does not
read an organization or enterprise policy. To read the policy back, find its ID with
`gh api repos/OWNER/REPO/actions/policies`, then run:

```bash
gh api repos/OWNER/REPO/actions/policies/ID --jq '{enforcement, conditions, rules}'
```

It prints:

```json
{"conditions":{"workflow_path":{"exclude":[],"include":[".github/workflows/shipmate.yml"]}},"enforcement":"active","rules":[{"parameters":{"allowed_events":["pull_request_target","issue_comment","push","workflow_dispatch"]},"type":"restrict_action_events"}]}
```

## The apply jobs

Stacking pull requests that
change the same cells is not recommended: while a holder is stacked, eviction
refuses, and the holder has to be retargeted to the default branch and merged
first ([`../CONTRACT.md`](../CONTRACT.md) §Cell locks).

`entry.yml`'s `apply`, `auto` and `unlock` jobs are reached through the
published `shipmate.yml`
([`getting-started.md`](getting-started.md#the-workflow-file)) and need the
environments and secrets of §Environment setup. The `comment` job dispatches
`apply` and `unlock`, and the `plan` job's autoplan dispatches `auto`.

The `comment` job turns a `shipmate <verb>` pull request comment into an
authorized `workflow_dispatch` of `shipmate.yml` itself, carrying the parsed verb
as the `verb` input. Its `if:` in `entry.yml` selects the `issue_comment` event and
nothing else: `issue_comment` fires on issues too, and the engine's own `ops` job
carries that filter. The engine `ops` job's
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
consumer file names it: your job passes the App key by name and binds no
environment of its own. The `ops` job can declare it because an
`issue_comment` run evaluates at the default branch's tip, which is what the
environment's branch policy admits — the same reason engine `drift.yml`'s
`issues` job can, on a drift file's `schedule` or a `workflow_dispatch` at the
default branch.

`shipmate apply` lands on `entry.yml`'s `apply` job, which calls the engine's
`apply.yml` with the dispatched `environment`: a targeted `shipmate apply <env>`
sends one and applies that environment alone; a bare `shipmate apply` sends none
and applies every pending environment in `needs` order, less those §The environment
table says a bare apply skips. A called workflow's
`inputs` are its own, so the job reads `github.event.inputs.environment || ''`:
the event's inputs carry no declared default, and an omitted key passes as the
empty string.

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
`unlock.yml`, which takes `environment`, `ref`, `runs_on` and
`SHIPMATE_SECRETS` — releasing a state lock reads no plan artifact and mints no
App token, so it declares neither engine secret, and mapping a secret the callee
does not declare is a load-time rejection with no job and no log, so
`entry.yml` passes it that one secret.

The `post-merge` job, on a push to the default branch, applies nothing and writes no gate. When
`detect` maps the push to a merged pull request, the job succeeds only when:

- every changed cell has an apply check, and none on the merged head is undone when `detect`
  reads it;
- its `detect` job refuses nothing else, such as a merged configuration that differs from the
  reviewed head;
- its `summary` job releases the merged pull request's cell locks.

When no merged pull request matches the push, it reads no apply check and releases no lock: it
succeeds when the push changed no managed stack, and otherwise refuses naming the changed cells,
and a re-run retries the lookup ([`concepts.md`](concepts.md) §Apply before merge).

## Why the jobs name their secrets

Both fences of [`getting-started.md`](getting-started.md) §The workflow file pass
their secrets by name, and neither uses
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
  `shipmate / apply / <env> / <stack>` checks, no plan comment.

Pass exactly the three secrets `entry.yml` and `drift.yml` declare. Naming a
secret the callee does not declare is a load-time error that kills the run with
no job and no log; `entry.yml` passes each engine workflow only the ones it
declares. A job that still gets no `SHIPMATE_APP_PRIVATE_KEY` binds no environment
holding it: the key belongs on `shipmate-engine` (§Environments).

## Consumers outside the engine's organization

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

## Variables and secrets your stacks need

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

**`SHIPMATE_VARS` costs no workflow edit.** It is a GitHub variable, so it
arrives like any other one — nothing to declare, nothing to map. Only
`SHIPMATE_SECRETS` touches `shipmate.yml`, because only secrets cross the
declaration boundary; the `shipmate` job of `shipmate.yml` and each drift
file's `drift` job already carry its line, and the comment on the `shipmate`
job's line says why deleting it breaks the channel.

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
policy — the export rules, the names shipmate reserves, which environment supplies which key, what
a value that differs between the two tiers does to the apply-match fingerprint,
and what masking does and does not cover.

## Recipe: automerge after apply

Where a ruleset requires `shipmate / gate`
([`getting-started.md`](getting-started.md) §Create the gate ruleset), GitHub's
native auto-merge composes with shipmate for free — no engine configuration,
no extra workflow. Once auto-merge is armed on a PR, GitHub merges it once the
gate and any other merge requirement are met:

1. **One-time repo setting:** allow auto-merge —
   `gh repo edit <owner>/<repo> --enable-auto-merge` (or Settings → General →
   "Allow auto-merge").
2. **Per PR:** review and approve, arm auto-merge
   (`gh pr merge <n> --auto --merge`, or the "Enable auto-merge" button), then
   comment `shipmate apply`. GitHub merges the PR once `shipmate / gate`
   reports `success` and any other merge requirement is met; finishing the
   applies alone does not merge it.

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
- **The post-merge run still runs.** GitHub performs the auto-merge as the
  user who armed it (not `GITHUB_TOKEN`), so the resulting push starts the
  `post-merge` job, which applies nothing and succeeds under the conditions in
  §The apply jobs.
- **Any merge method works.** Squash merges are fine: `post-merge-detect` maps the
  merge commit back to the PR head SHA through GitHub's API, not the commit
  graph. It reads the commit→PR association (`commits/<sha>/pulls`) for
  candidates and takes the merged one whose merge commit (GraphQL
  `mergeCommit`) is the pushed commit; when none is, it takes the one among the
  100 most recently updated merged pull requests into the branch whose merge
  commit is the pushed commit. The post-merge run refuses when two pull requests
  have the pushed commit as their merge commit, or when it cannot read their
  merge state ([`troubleshooting.md`](troubleshooting.md) §`<sha> is the merge
  commit of more than one pull request` and §`could not read which pull request
  merged <sha>`).

## Applying chosen environments without an approving review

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

`comment-ops.yml` authorizes an apply that `apply.yml` enforces, and
`entry.yml` calls both at its own commit, so the one `shipmate.yml` pin keeps
the two rules together.

What the exemption does and does not cover, including a bare `shipmate apply`
on an unreviewed pull request, is in [`../CONTRACT.md`](../CONTRACT.md)
§Comment-ops; how it compares with an environment's `required_reviewers` is in
[`hardening.md`](hardening.md) §3–5.

## Applying an environment after a push or ready click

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
whose plan changes a cell in `dev-eu`, then dispatches `verb: auto`, which `entry.yml` routes to its `auto` job.
That job applies the environment's pending cells when the pusher or the clicker
has write access; it runs as the shipmate App. A ready-for-review run that defers
to the push run's plan dispatches it the same way, authorized as the clicker.
The table refuses `apply_mode: auto` without `review: false`. A draft or
unmergeable pull request, one whose newest plan came from a `shipmate plan`
comment, or one just reopened or retargeted, does not apply this way; comment
`shipmate apply` instead. A cell whose stack the merge of the base into the
branch changes, or removes files it owns, stays pending until the branch is
updated from the base; a merge conflict, or a failure to read the base or run
that detection, refuses the run ([`troubleshooting.md`](troubleshooting.md)).
[`../CONTRACT.md`](../CONTRACT.md) §`apply_mode: auto` has every condition, and
[`troubleshooting.md`](troubleshooting.md) has each refusal.
