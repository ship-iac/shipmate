# Drift detection

Drift detection is recommended, not required: nothing else in shipmate depends
on it. A repository with no drift workflow file never has a stack checked
against real infrastructure, and `shipmate doctor` reports a note about it.
That note keeps doctor's verdict at ⚪ with the help hint, never 🟢 no problems
found. `scripts/onboard --app-id <id> --dry-run` marks its `drift sweeps` checklist item
`todo` when no drift workflow file exists, and once one does, names the cells no
drift file sweeps. Read [What it costs](#what-it-costs) before you add one.

Each drift workflow file is one sweep: its cron fans out over the stack ×
environment cells its `tags` query selects, every cell when it sets none — not
the changed set — and plans each one. A separate `report` job then keeps one open
pull request per drifted environment.

## Drift pull requests

A drift pull request fixes drift by applying the default branch's configuration
again. Its title is `Drift in <env>: <n> stack(s)`, its body lists the drifted
stacks with their counts, up to GitHub's body limit, and it changes no file. Opening
it starts a normal plan, which covers the listed cells only, so its plan comment shows
what drifted.
[`../CONTRACT.md`](../CONTRACT.md#drift-pull-requests) §Drift pull requests defines
one and says when it closes.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../assets/img/screenshots/drift-pull-request-dark.png">
  <img alt="A drift pull request the shipmate App opened: one drifted stack with its counts, and the plan comment under it" src="../assets/img/screenshots/drift-pull-request.png">
</picture>

- **To restore what git says**, comment `shipmate apply <env>`. Nothing applies
  without a comment, in an `apply_mode: auto` environment too. The pull request can
  close itself once nothing is left to apply for it
  ([`../CONTRACT.md`](../CONTRACT.md) §Drift pull requests, "Close").
- **When the live value is right**, change the code in a pull request of your own.
  Closing the drift pull request by hand does not dismiss the drift: the next sweep
  that finds it opens a new one.
- **When the same drift keeps coming back**, something outside git sets the value,
  such as an autoscaler. Leave the attribute to it with `ignore_changes`, or pin what
  floats, such as an image tag.

The App must be able to write the `shipmate/drift/**` branches; a branch ruleset can
prevent it ([`hardening.md`](hardening.md) §3–5).

To hear of drift in Slack, subscribe GitHub's Slack app to pull requests and workflow
runs: `/github subscribe <owner>/<repo> pulls workflows`.

### What a sweep does

For each environment it planned, and each one with an open drift pull request, the
`report` job takes the first row that matches:

| Situation | Action |
| --- | --- |
| Drift, and no drift pull request open | Opens one |
| Its commits hold no readable list of cells | Leaves it alone with a warning. Its plan refuses and says to close it |
| An apply of the pull request is queued or running, or its runs cannot all be listed | Leaves it alone |
| A new cell drifted, a listed cell's counts changed, or a listed cell is behind the default branch or no longer managed | Rebuilds it: a new commit on the default branch's head, with the new list. Comments only when a stack is new |
| A plan of it is running | Waits for it |
| Its gate failed, and this sweep did not plan every listed cell successfully | Nothing: the missing one can be what failed the plan |
| Its gate failed, and the branch is not on the default branch's head | Rebuilds it |
| Its gate failed on the default branch's head | Plans it again |
| Its gate is missing, green, or still on the hold of a plan that ended without publishing | Plans it again |
| Its gate is pending, but no apply check is open, an applied cell drifted again, a cell still to apply is clean, or its plan is more than 5 days old | Plans it again |
| Anything else | Nothing |

- A sweep never closes a drift pull request and never drops a cell because it planned
  clean. Only a plan or an apply of the pull request settles that.
- A cell whose plan failed counts as not swept.
- A sweep compares counts, not resource addresses. Comment `shipmate plan` for a
  fresh plan before you apply.
- A rebuild pushes a new head, so a ruleset that dismisses stale approvals can dismiss
  them.
- A sweep writes the title and body again when someone edited them, except a change to
  the body's last line alone.
- A pull request someone pushed a file change to is an ordinary one. The next sweep
  that finds the drift opens a new drift pull request beside it.
- One environment's failure does not stop the others. The job then fails, naming each
  environment that failed, and the next sweep tries again.
- The `report` job stops after 60 minutes, and the plans it had not dispatched wait for
  the next sweep, which goes through this table again.
- A run stopped between its writes can leave a `shipmate/drift/` branch with no pull
  request. Delete it.

**A cell another open pull request has locked is not reported.** A notice in the
`report` job names it and that pull request. What the sweep saw may be that pull
request's own apply. When the cell is already listed, it stays listed and the drift
pull request stays open; leave the cell until the other pull request merges or closes.
A cell locked by a merged or closed pull request, or by an unknown holder, is
reported: comment `shipmate unlock <env> --evict` on the drift pull request, then
`shipmate apply <env>`.

**A list holds at most 256 cells.** Cells already listed come first, and the body's
last line says how many more were waiting when the body was last written: a change in
that number alone does not rewrite it.

**A listed cell that is no longer managed leaves the list** on any sweep of the
default branch's current head, whatever its query. Its stack or environment left the
repository, or its stack lost the `env/*` tag. A sweep that plans no cell skips the
`report` job, so after deleting or untagging every stack close the drift pull requests
by hand.

## The workflow

A sweep is the `drift` job of a workflow file you save from the
`shipmate drift` fence ([`getting-started.md`](getting-started.md) §The
workflow file), under any name in `.github/workflows/`. Two things reach it:
that file's `schedule` trigger, and a `workflow_dispatch` of that file
(`gh workflow run <drift-file>.yml`), which takes no input.

The engine's jobs run on the `drift` job's `runs_on:` input, `ubuntu-26.04-arm`
in the published fence and by default. Set it to a label your account offers,
such as `ubuntu-latest` for x64; one it does not offer leaves every job waiting
for a runner that never arrives.
[`aws.md`](aws.md) §Runner choice covers the choice.

**Each swept stack needs a remote backend.** A drift cell refuses any other at
`Initialize the stack`, as plan and apply cells do
([`../CONTRACT.md`](../CONTRACT.md) §State backend). `drift.yml` does not
declare `SHIPMATE_ENCRYPTION_KEY`, and a drift file that passes it fails at
startup with no job
([`troubleshooting.md`](troubleshooting.md#invalid-secret-shipmate_encryption_key-is-not-defined-in-the-referenced-workflow)).

**`contents: read`, `id-token: write` and `actions: read` are all required** on
the `drift` job, cloud credentials or not. A called workflow's permissions are
capped at the `uses:` boundary: the engine's `drift` matrix job requests the
first two, its `report` job the first and the third, and a calling job granting
less kills the run at startup with no job and no log.

**The credential split is the point.** The engine's `drift` matrix job binds the
plan environment of the cell it is planning — the bare `<env>` for an env
holding `split: false`, `<env>-plan` otherwise
([`../CONTRACT.md`](../CONTRACT.md) §Env model) — and holds no App credential.
All it does with its result is upload one
`drift-summary.<env>.<stack-slug>` artifact holding a `cell.json`. The `report`
job binds `shipmate-engine`, and `actions/drift-pulls` mints its App installation
tokens there — it is the only job on the drift path that does
([`hardening.md`](hardening.md) §13–14). A plan
environment has to stay policy-free for planning to work, so a job naming one is
reachable from a feature branch. Keeping the App key out of it means a
compromised drift cell cannot write a branch or a pull request.

That split makes the artifact the only channel by which a cell's drift
becomes visible. `drift-cell`'s compose and upload steps run `if: always()` and
are deliberately not `continue-on-error`: were the artifact allowed to go
missing, `drift-pulls` would not see the cell — no pull request and a
green sweep over real drift. Both gated jobs also refuse to run off the
default branch, resolved from the API by `detect` rather than read from the
`schedule` event payload.

**The fork and head-commit refusals do not apply here, and the engine says so
once.** `build-matrix` refuses by default a run that states neither its head
repository — the fork refusal on the plan path
([`hardening.md`](hardening.md) §"Contributors without push access") — nor the
commit it is planning, because a `workflow_dispatch` of a sweep and a dispatched
plan are the same event and the event name cannot tell them apart. A sweep has
neither to state, so engine `drift.yml` passes `sweep: "true"`. It is
set in engine-owned YAML, in the one workflow with no pull-request context at
all; no consumer file can set it, and no plan run carries it.

The `drift` job runs the same credentials step as the plan path, in the same
position, and it logs in as the AWS role, Google Cloud service account or Azure
client the cell resolves. That account is the `plan` of the identity the environment names in the table,
or its `apply` for an environment holding `split: false`, per workload where
that field varies by workload. An environment with no entry, or naming no
identity, or whose identity sets no such field, resolves no account and the step
configures no credential. A drift cell runs only
default-branch code, so what an over-scoped account costs here is write access
a plan does not need; the role's trust-policy claim condition, the service
account's binding or the client's federated credential is what refuses it. See
[`aws.md`](aws.md) §Where the credentials step goes,
[`gcp.md`](gcp.md) §What the credentials step does,
[`azure.md`](azure.md) §What the credentials step does and
[`hardening.md`](hardening.md) §7–9.

**Every sweep is also where a stale table entry surfaces.** The drift path is
one of the three paths that compute the table warnings, with `unlock` and a
bare `shipmate apply`; plan, post-merge and a targeted apply do not. It warns that
the environment table declares an environment no stack tags — a leftover entry,
a typo in a key, or an entry declared ahead of the pull request that tags its
first stack ([`setup-reference.md`](setup-reference.md) §Untagged stacks and declared environments); for
that last cause the warning is expected until that pull request merges. It reports a `needs` predecessor matching no tag the same
way: it is inert, and the warning names what it therefore fails to do. It also
names a workload an environment's `workloads` lists and no stack in that
environment tags. A pull request introducing that typo says nothing about it:
the plan path computes none of these warnings
([`../CONTRACT.md`](../CONTRACT.md) §Environment table). `scripts/onboard
--app-id <id> --dry-run` reports the same facts over a checkout, before the pull request
merges, except that a `needs` predecessor declared as an entry counts as provisioned
ahead rather than stale.

## What it costs

`build-matrix` runs with `sweep: "true"`, so a
sweep without a `tags` query plans every stack × environment in the repository,
on every run — runner minutes scale with the whole tree, not the changed set. Each cell is a
`tofu init` plus a `tofu plan` against real state, which also means real backend
and provider API traffic on that schedule. The knobs are the cron expression,
how many environments you tag stacks into, how you split the tree across drift
files, and `max_parallel`. A sweep is one matrix, held to the same 256-cell limit as a plan
run, counted after its `tags` query: above it `detect` refuses the sweep before
any cell starts and names the remedy, splitting it across more drift files.
Each sweep runs at most `max_parallel` cells at once (10 unless the environment
table sets it, [`../CONTRACT.md`](../CONTRACT.md) §Environment table), so a
large sweep takes longer instead of starting every cell together. The cap is per
sweep: drift files whose sweeps run together each take up to `max_parallel`,
and so do a pull request's plan and a post-merge run's `warm` legs beside them,
so stagger the drift files' crons.

A drift pull request adds plans of its own:

- Opening or rebuilding one plans its listed cells once more, and so does each re-plan
  a sweep dispatches.
- A pending one is planned again once its plan is more than 5 days old.
- A sweep that finds nothing changed writes nothing and starts no plan.
- A push to the default branch can plan it again, as any open pull request with apply
  checks ([`../CONTRACT.md`](../CONTRACT.md) §Plan comment).
- Your own `pull_request` workflows run on it too.

Splitting does not lift the tree's own ceiling. Every sweep hands `drift-pulls`
the full tree's cell list in one environment variable. Past 120,000 bytes, about
1,200 cells at 60-byte stack paths, `detect` warns `the scanned tree's cell list
is <m> bytes (> 120000), past what one environment variable carries, so this sweep
takes no cell that is no longer managed off a drift pull request`. Everything else still
works, and a plan of the pull request skips such a cell.

## Scoping a sweep

One drift workflow file is one sweep, with its own crons, its own matrix and its
own 256-cell limit. To spread the tree across several sweeps, or past the limit,
save another copy of the fence under its own file name and `name:`, set its
crons, and give its `drift` job a `tags` query:

```yaml
with:
  tags: env/prod-eu,env/prod-us
```

Write the query in block form, as above: in a `{ }` flow mapping the comma
splits the value, and GitHub refuses the file.

The query grammar:

- `,` separates OR clauses, and `:` separates the terms of one clause, which
  must all match. `:` binds tighter: `env/dev-eu:workload/app,env/sbx` is
  (`env/dev-eu` and `workload/app`) or `env/sbx`.
- A term is a tag in its on-disk form (`env/dev-eu`, never `env:dev-eu`),
  matched exactly and case-sensitively. Whitespace around a term is dropped.
- A cell matches against its stack's tags minus every `env/*` tag other than its
  own. A stack tagged `env/dev-eu` and `env/dev-us` under the query `env/dev-eu`
  sweeps only its `dev-eu` cell, and `env/dev-eu:env/dev-us` matches nothing.
  The query is not a Terramate query: it is matched by shipmate over Terramate's
  on-disk tag form.
- An empty term (a trailing `,` or a doubled separator) fails the run.
- A clause matching no cell, such as one naming a tag no stack carries, matches
  nothing on its own; one notice names every such clause and the terms no stack
  carries, and the other clauses still sweep. A query matching no cell is an
  empty sweep with a notice, so a drift file can precede its first tagged stack.

Keep the queries disjoint: a cell two queries select is planned by both sweeps. Two
drift files may cover different stacks of one environment. Each adds its drifted cells
to that environment's one pull request, and the `report` jobs of a repository run one
at a time. A drift file that covers only part of an environment's listed cells never
plans or rebuilds that pull request because its gate failed: comment `shipmate plan` on
it.

A cell outside every query is never checked. `scripts/onboard --app-id <id> --dry-run` reads
the checkout's drift files and names those cells, every query or clause matching
no cell, and every sweep above the 256-cell limit; re-run it after adding,
editing or deleting a drift file. A cell
a narrowed query drops stays on its open drift pull request, whose own plans still
cover it.

Every sweep runs the repo-wide checks over the whole tree, whatever its query
selects:

- Two stack paths in one environment that slug alike (`net/edge` and `net-edge`
  both render `plan.<env>.net-edge`) fail the sweep
  ([`../CONTRACT.md`](../CONTRACT.md) §Plan artifacts). A plan run catches such
  a pair only when it changes both.
- A stack with an `env/*` tag carrying two `workload/*` tags fails the sweep.
- Under `layout: tf_vars`, an environment a stack tags with no entry in the
  environment table, or with an entry whose `vars` holds no non-empty value,
  fails the sweep.
- The unused-entry warnings above name what the table declares and no stack
  tags.

Three checks run only over the cells the query selects, so a cell it drops
escapes them:

- Resolving the cell from the environment table.
- The refusal of a cell that would bind no GitHub Environment.
- The refusal of a `workload/*` tag the environment's `workloads` list does not
  name.
