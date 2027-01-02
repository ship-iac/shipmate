# CONTRACT

This document is the naming, environment, tag-grammar, and pinning contract
that every shipmate action and every consuming repository must follow. Where
a value is marked verbatim, it must be used exactly as written — these
strings are parsed by other parts of the system (check-name matching,
comment-ops, tag-based stack selection) and are not free-form prose.

| To look up | Read |
| --- | --- |
| Which keys `.github/shipmate-config.yml` takes, and what is refused | [Environment table](#environment-table) |
| Which GitHub Environments an environment binds, and what a cell injects | [Env model](#env-model) |
| Which tags put a stack in an environment or out of CI | [Tag grammar](#tag-grammar) |
| How `needs` orders environments | [Env apply order](#env-apply-order) |
| How a cell logs in to AWS, Google Cloud or Azure | [Cloud credentials](#cloud-credentials-optional) |
| Which variables and secrets reach a stack | [Consumer variables and secrets](#consumer-variables-and-secrets) |
| Where state lives, and which state the engine handles | [State backend](#state-backend) |
| What each comment command requires, does and answers | [Comment-ops](#comment-ops) |
| When an environment applies without a comment | [`apply_mode: auto`](#apply_mode-auto) |
| When a cell is locked, and what releases it | [Cell locks](#cell-locks) |
| What makes a pull request a drift pull request | [Drift pull requests](#drift-pull-requests) |
| How a run splits into cells, waves and jobs, and its limits | [Fan-out](#fan-out) |
| Which inputs must match between plan and apply | [Apply-match fingerprint](#apply-match-fingerprint) |
| Which `tofu` commands a cell runs | [Engine-owned tofu invocation](#engine-owned-tofu-invocation) |
| Which Terramate safeguards apply | [Terramate safeguards](#terramate-safeguards) |
| What each check is named, and what its states mean | [Check names](#check-names) |
| What a plan comment holds | [Plan comment](#plan-comment) |
| What an apply result comment holds | [Apply result comment](#apply-result-comment) |
| What a run replies when it posts no result | [Outcome reply](#outcome-reply) |
| Which secrets can show in comments and checks | [Secrets in published output](#secrets-in-published-output) |
| What the plan artifact is named | [Plan artifacts](#plan-artifacts) |
| What the apply summary artifact is named and holds | [Apply summary artifacts](#apply-summary-artifacts) |
| How the plan artifact is encrypted | [Plan artifact encryption](#plan-artifact-encryption) |
| Which jobs the workflow file starts, and the rule for its permissions | [Post-plan topology](#post-plan-topology) |
| How to pin the engine | [Consumption](#consumption) |
| What a runner must have installed | [Runner prerequisites](#runner-prerequisites) |

## Check names

Every plan and apply unit of work reports as its own GitHub check, using
these names verbatim:

- plan job check-run: `shipmate / plan / <env> / <stack>`
- apply check-run: `shipmate / apply / <env> / <stack>`

`<env>` and `<stack>` are placeholders substituted with the actual
environment name and the Terramate stack path (as emitted by
`terramate list` / `experimental run-graph --label stack.dir`, e.g.
`stacks/network`) for that unit of work (for example,
`shipmate / plan / staging / stacks/network` and
`shipmate / apply / staging / stacks/network`). Both name a cell `<env> / <stack>`, the
order every cell job name uses. The check name uses the stack path, never a
display name.

The job checks of a commented apply run (`entry.yml` route `apply`),
`shipmate / apply / guard`, `shipmate / apply / queue`, `shipmate / apply / outcome`,
`shipmate / apply / run` and every job under `shipmate / apply / run / `, share the prefix with the apply checks and differ from them by
author: the shipmate App authors the apply checks, GitHub Actions the jobs. A ruleset, alert or
dashboard that selects apply checks by name prefix alone also matches those jobs.

The engine creates no plan check: it is the plan matrix job's own
auto-generated check-run, whose name is the job's `name:` (`<env> / <stack>`),
and GitHub names a called workflow's check runs `<caller job> / <callee job>`.
The consumer's one job is `shipmate`, calling engine `entry.yml`, whose `plan`
job calls `plan.yml`, so the check is `shipmate / plan / <env> / <stack>`; the
same rule makes the two jobs of the engine plan workflow that publish a plan
report as `shipmate / plan / publish` and `shipmate / plan / summary`.

That job id is a contract element a consumer must match, with no `name:` other
than `name: shipmate`, under which the job still displays as `shipmate`.
`shipmate doctor` reports a file without a `shipmate` job calling `entry.yml`.
Under any other name the readers that decide whether a run planned or deferred
refuse as cannot-tell (§Post-plan topology), so no auto apply proceeds.

`entry.yml` gates each of its jobs on the event (§Post-plan topology), so every
run also carries one two-segment check-run per `entry.yml` job that did not
run, `shipmate / <job>` — `shipmate / release`, `shipmate / comment`,
`shipmate / post-merge`, `shipmate / apply`, `shipmate / auto`,
`shipmate / unlock` on a plan run — with conclusion `skipped`. They are display
artefacts of the routing, and nothing depends on them: `shipmate / gate` is
the required check.

A changed cell's apply check carries its plan: the title is the plan's counts
(`+a ~c -d`, `+? ~? -?` when no tally line can be read), and the summary is the
rendered `plan.txt` in a `diff` fence, cut at a line boundary to 65,535 UTF-8
bytes with a link to the plan run, whose plan job's raw log has the full plan
until the repository's Actions log retention expires it; when no whole line
fits, the summary is that link alone. No later write changes the summary; a
completion restores the title (§Apply check lifecycle). A no-change cell's check is created completed and `neutral`, titled
`no changes`, with no plan text.

In addition to the per-unit checks, one aggregate commit status rolls up
the full fan-out into a single required status, named verbatim:

- `shipmate / gate`

An apply run also shows as the App's `shipmate / apply run` check while it
runs (§Apply run check), and a dispatched plan run as `shipmate / plan run`
(§Plan run check).

Branch protection rules should require `shipmate / gate`, not the
individual per-unit checks, so that the set of required checks does not
need to be edited every time a stack or environment is added or removed.

Wherever this document says the gate blocks or holds a merge, that holds where
a ruleset or branch protection rule requires `shipmate / gate` ([`docs/concepts.md`](docs/concepts.md)
§Apply before merge); on a private repository on GitHub Free nothing requires it.

`shipmate / gate` is the only required check — it is matched by exact string
in a repository ruleset. The engine plan workflow's own jobs include
`shipmate / plan / facts`, `shipmate / plan / detect`,
`shipmate / plan / publish` and `shipmate / plan / summary` (§Post-plan topology). A job's check run is always
created by the GitHub Actions app, so its name cannot say which tool produced
it; its leading `shipmate` segment does, and every check or job name the engine
matches on starts `shipmate / `. These are not required
checks.

Everything in the check/status namespace is ASCII and slash-delimited, which
is GitHub's own convention for status contexts (`ci/circleci`), and — for
`shipmate / gate` specifically — the property that matters most: the one
shipmate string an operator types by hand into a ruleset must be typeable and
free of lookalike characters. A required context that differs from the posted
one by an invisible character is never satisfied, so every pull request is
unmergeable while the status itself renders green.

The middot is reserved for `shipmate.yml`'s `run-name`, a run title GitHub
renders and no check or ruleset matches on. The published `run-name` titles
every run `shipmate · <word> pr=<pr> ref=<ref> comment=<comment>`. A dispatched
run's `<word>` is the `verb` input, and `pr`, `ref` and `comment` are the
`pr_number`, `ref` and `comment_id` inputs as sent; an input the dispatch omits
renders empty (`pr=`). The grammar of a dispatched title, per verb: `apply` and
`auto` carry a decimal pull request number and a 40-lowercase-hex `ref`; `plan`
a number and an empty `ref`; `unlock` a `ref` and an empty `pr`; `comment` is
empty or a comment id, and always empty for `auto`. Any other run's `<word>` is
GitHub's event action, such as `synchronize`, `closed` or `created`, or the
event name when the event has none (`push`); its `pr` is the pull request's or
issue's number, empty for a push, and its `ref` is empty. A comment run's
`comment` is the id of the comment that started it, so a command's run and the
run it dispatches carry the same id; the id does not say that the comment was a
command. Every other undispatched run's `comment` is empty. A
base-branch change and a title or body edit are both titled `edited`:
`entry.yml` routes by the event, not the title, and every route skips the title
or body edit. The title is built from dispatch inputs, so anyone who can
dispatch the workflow chooses it, and a title alone does not prove who
dispatched the run. shipmate may not identify a dispatched run whose title
leaves this grammar. Then an apply run may not cancel a stale apply run of the
pull request and may say it may wait for an earlier one without naming it;
`shipmate unlock <env> --evict` may refuse while such a run is live; a commented
dispatch whose answer was lost may start its command twice; and a
`shipmate plan` run may go uncounted where the engine checks for a newer or live
plan. `shipmate doctor` reports a `run-name` that is not the published one,
compared as one string. That file's own `name:` is plain `shipmate`. The
published drift fence sets no `run-name`, so a sweep's run is titled by the
file's own `name:` (`shipmate drift` in the published fence).

The gate is a commit status rather than a check-run deliberately: a check-run
is bound to a check-suite, and an imperatively-created one attaches to an
arbitrary suite when a commit carries more than one plan run (a draft→ready
transition or a rapid re-push spawns two runs = two suites). The merge
evaluator then reads the live suite, finds no gate there, and blocks the PR
forever while the green gate sits in the stale suite. A commit status is
commit-scoped and immune. (The per-unit `plan`/`apply` checks stay check-runs;
they are not required, so a stale-suite copy is only cosmetic.)

`shipmate / gate` is created (and refreshed on every plan run) by the
`summary` action. When the run was not cancelled, `plan.yml`'s `gate-hold`
holds it when `summary` ended `cancelled`, for example at a full gate-writer
queue for the head, and turns this run's publish hold `failure` when `summary`
ended `failure`. It is completed to success by whichever of these happens
first, one at a time per head (§Comment-ops, "The aggregate gate"):

- the plan run's own `publish` or `summary`, right after it writes `pending`, when it
  published no queued apply check, found no behind cell, and every `shipmate / apply / <env>
  / <stack>` check on the PR head is already complete (an apply's gate write ran before that
  write);
- an apply's gate write, by the apply run's `summary` job, once every
  `shipmate / apply / <env> / <stack>` check on the PR head is complete and its look
  rules out a live plan run (§Comment-ops, "The aggregate gate") — a targeted `shipmate apply <env>` of only
  some environments leaves the gate pending.

### Apply check lifecycle

An apply run writes a `shipmate / apply / <env> / <stack>` check only while it is not
`completed`, and only when its record names the wave row's plan, or an older
plan of the same pull request and no behind record: a check that a newer plan,
or a plan that found the cell behind the base, published after the run's detect
is never written by that run, and a completed same-head duplicate is never
relinked or retitled. A cell with no check recording the wave row's plan
refuses before its stage applies: in lane 0's first env-level of an apply run
with more than one lane, at `lock`, before any cell applies; elsewhere at an `entry`. The `entry` of a
lane's first stage of an env-level snapshots that whole lane-level, so a missing
check of a later wave refuses at that first stage, and the `entry` of each
later stage of the same env-level snapshots its own stage key again. Either can
be after another lane or an earlier stage applied (First level, below).

1. Created `queued` by the plan run, titled with the plan's counts, its summary
   the plan. A behind cell (§Plan comment, Behind cells) gets a `queued` check
   titled `Behind <base>: update the branch`, its summary
   ``⏪ <stack> / <env> is behind <base>: `<sha>` <subject>; ... and <m> more
   commit(s) changed it since this branch left <base>. A plan of this branch
   would leave out changes from <base> that affect it. Update the branch
   from <base>.`` (` and <m> more commit(s)` only when the stack has more base
   commits than it lists), with ``merging <base> into this branch marks this
   stack as changed (base commits `<since7>..<tip7>`).`` in place of the
   commits for a stack with no base commit under its own files, or with
   ``the branch conflicts with <base>.`` and no leave-out sentence on a
   conflict; then ``This cell is not planned until the branch is updated
   from <base>.`` Each check's `external_id` holds the plan's
   record; GitHub keeps 255 characters of an `external_id`, so a record over
   that refuses the plan summary.
2. Flipped to `in_progress` when its stage is released, linked to the apply run,
   its start time set to the release, so GitHub's duration counts from the
   release. Each stage's own `entry` job releases it (First level, below). On a run
   whose cells start early (§Fan-out, Early cells) that job is `entry-beside`;
   `entry` in this document names whichever of the two ran.
3. Written once the cell's outcome is read. The summary is never rewritten; the
   error goes in the title. A check returned to `queued` keeps its last start
   time. A cell's `save` job writes its `success`, at its step
   `Complete this cell's apply check`, once the cell's `apply` job and the
   `save` job's `Confirm the cell's state` step succeeded. The stage's `complete`
   job runs when the stage's `entry` job or one of its cells failed or was
   cancelled, or the run was cancelled, and then writes every check of the
   stage. It also runs when a cell's `save` could not read or write its check and
   nothing failed. In two cases it writes only the stage's checks still `in_progress`
   under the run, going on past a failed write and failing at the end:
   - a cell's `save` could not read or write its check, even when a cell also
     failed;
   - the stage's `entry` never started, was cancelled before its first step
     ended, or lost its runner (First level, below).

   A stage refused before its release (§Fan-out) writes nothing.

| Cell outcome | Write |
| --- | --- |
| applied, state confirmed | `completed` / `success`, linked to the cell's apply job, titled with the plan's counts. A check whose record holds no title, or that has no summary, keeps its current title, so one retitled `Failed: ...` keeps that title after a later success |
| failed, an early cell whose stage's release failed included (§Fan-out, Early cells), except an `apply` job held below | `queued`, titled `Failed: <first error line>`, linked to the failed job: the cell's apply job, or its `save` job when the apply never ran |
| cancelled, except an `apply` job held below | `queued`, titled `Cancelled` |
| not run: the job listing shows no start of the cell's job, after its stage's release began, or after its `entry` failed before its first step ended (First level, below, says when that write lands) | `queued`, titled `Not run` |
| any other conclusion (`timed_out`, `action_required`, `neutral`, `stale`, an unknown value), except an `apply` job held below | `queued`, titled `Not applied (<conclusion>)` |
| held: in some attempt of the run, the apply may have run and its state is not confirmed (below), including an `apply` job a runner took (`runner_id` above 0) that reported no step before it ended: held once its `save` job is listed and concluded, or at once when the run lists that apply `cancelled` with no `save` job; until then the check is left untouched and retried | `in_progress`, titled `State not confirmed`, linked to the run page. The apply result comment names the cell under `state not confirmed:`, links its `save` job's log when the run lists one and names [`docs/troubleshooting.md`](docs/troubleshooting.md) §`The apply step ran and its state is not confirmed` |
| unresolved: the run cannot read the cell's outcome | none: the check is left as it was and the run fails; the next apply of the cell reads a check left `in_progress` as **Dead runs** and **Failed completion** describe |

A write other than `success` leaves alone a check another writer has
completed. The first error line is the message of the failed
job's first `failure` annotation other than the runner's own
`Process completed with exit code <n>.`, or that one when the job has no other:
its first line, control characters stripped, cut at 120 characters, or `Failed`
alone when there is none or it cannot be read.

The backend stores the state; shipmate saves none. The `apply` job hands the
cell's `save` job one value, `<value> attempt=<run attempt>`:

| Value | How the apply ended | `Confirm the cell's state` |
| --- | --- | --- |
| `not-applied` | the apply step did not run | succeeds |
| `ended` | OpenTofu applied, or failed with an error that is neither a failed state write nor a second interrupt | succeeds |
| `state-not-written` | OpenTofu could not write the state | fails |
| `cancelled` | the apply was cancelled while it ran, or a second interrupt made OpenTofu exit without waiting for its state write | fails |
| none, or any other value | not known: the runner was lost, or OpenTofu failed without an error message, as after a crash or a kill | fails, unless the run's job listing shows that this attempt's apply never started |

It also fails when an earlier attempt of the run may have applied the cell and
its state was not confirmed. A cell's state counts as confirmed when that step
succeeded, whatever the job's conclusion. GitHub skips a job output that
contains a secret's value: a consumer secret or `::add-mask::` value that the
value above contains, such as `ended`, leaves no value and holds every cell that
applies (unprobed for this output). A `save` job whose check read or
write fails after that step, or whose check read answers no check object, logs
`failed to write apply check <id>` and still succeeds: its lane's later stages
run, and the stage's `complete` writes the cell's check `success`. A
`complete` that fails fails the stage, so its lane's later stages do not
start, and the check stays `in_progress` (**Failed completion**); the apply
result comment then shows the cell applied and `not recorded`, and its
`not recorded:` note says to re-plan. A `save` job
that fails after that step for another reason (a missing key, a failed pull
request read, a refused decision, a failed token, or, for an early cell, a
refused snapshot of its checks) confirmed the state: its stage
fails, so its lane's later stages do not start, and the stage's `complete`
writes the cell's check `success`. The apply result comment then shows that
cell applied, the cells that did not start `not attempted`, and
``retry with `shipmate apply` ``, or ``retry with `shipmate apply <env>` `` after a
targeted apply: comment the same apply command again (after an automatic apply,
`shipmate apply`, which can also apply other environments' pending cells). It applies
only the checks still pending. A `save` job that
ends or is rejected before `Confirm the cell's state` reports `success` confirmed
nothing; GitHub rejects one before its first step under `shipmate-engine`'s
deployment branch policy or protection rules. A cell whose apply may have run is
then held.

A held check holds until a person returns or completes it. GitHub ends a check
left open for 14 days as `stale`, and a stale check holds nothing. The next bare
or targeted `shipmate apply` of its head applies the cell only when a re-plan has
queued a newer check for it. Without one it refuses before it applies, and says
to re-plan.

GitHub skips a job output that contains a secret's value, and the `save` job
logs `Skip output 'unwritten' since it may contain secret`. With a consumer
secret or `::add-mask::` value that `shipmate-check-write-failed` contains, a
short one such as `check` included, a `save` that could not write its check
hides that from the stage's `complete`, which then does not run for that cell:
its check stays `in_progress`, the lane's later stages still apply, since its
`apply` and `save` succeeded, `shipmate / gate` stays
pending. Change that secret or
masked value so `shipmate-check-write-failed` does not contain it, and recover
by [`docs/troubleshooting.md`](docs/troubleshooting.md) §An apply
check never completes after a successful apply.

**Re-runs.** On a re-run of an apply or `auto` run (`GITHUB_RUN_ATTEMPT` above 1),
each cell refuses:
``an apply is never re-run (run attempt '<n>'): comment the same apply command again
(after an automatic apply, `shipmate apply`, which can also apply other environments'
pending cells)``.
An early cell whose stage the re-run does not release fails at its wait instead
(§Fan-out, Early cells).
The re-run writes only `success` and held writes: a later run may have
completed the same checks. A re-run cannot confirm the state of an earlier
attempt: when one may have applied the cell and its state was not confirmed, the
re-run's `save` job fails and the cell stays held.

**Dead runs.** A run that ends after a flip without writing its checks (a lost
runner, a second cancel) leaves them `in_progress`, and the gate stays pending.
The next apply of the cell reads the run that holds the check. When
that run never applied the cell, a bare or targeted `shipmate apply` applies
it, and an `auto` run holds it as attempted when that check is the cell's newest and the run would otherwise apply it, and under a newer autoplan re-plan check applies it like a bare apply (§`apply_mode: auto`, Attempted cells). Otherwise each refuses (In-progress checks, below).

**Failed completion.** A check of a cell whose `save` did not write its
`success` is written by the stage's `complete` alone. A `complete` that fails,
including one whose jobs listing still lags after its about 2 minutes of
retries, leaves the stage's failed and cancelled cells' checks, and the check
of an applied cell whose `save` could not write it, `in_progress`,
linked to the run, and the next apply of the cell reads that run as
the holder (table below):

- Never applied: a bare or targeted `shipmate apply` applies the cell; an `auto` run holds it as attempted when that check is the cell's newest and the run would otherwise apply it, and under a newer autoplan re-plan check applies it like a bare apply (§`apply_mode: auto`, Attempted cells); comment
  `shipmate apply` for a held cell.
- State confirmed, and it may have applied: refused. Find
  out whether the change was applied, then complete the check, or return it to
  `queued` to apply again, by
  [`docs/troubleshooting.md`](docs/troubleshooting.md) §Return an in-progress
  apply check by hand.
- May have applied and its state is not confirmed, or the run lists no job of
  the cell: refused. Follow [`docs/troubleshooting.md`](docs/troubleshooting.md)
  §`The apply step ran and its state is not confirmed`, then return or complete
  each check by the same hand procedure.

**First level.** In an apply run of more than one lane, `apply-run.yml`'s `lock` runs the environment
pre-flight (§Env model) over every cell of the run's first populated env-level,
in every lane (§Fan-out), but snapshots only lane 0's first level, so a check
record that snapshot refuses stops the run before any lane starts. `lock` flips
no check. An apply run of one lane runs no `lock`: its first stage's `entry`
acquires the locks (§Cell locks, Acquisition), then pre-flights and snapshots as below. In an apply run, the `entry` of a lane's
first stage of each env-level, lane 0's first level included, pre-flights and
snapshots that whole lane-level, the `entry` of each later stage of the same
env-level pre-flights and snapshots its own stage key, and every stage releases
itself; a re-run of an apply flips nothing. An `entry` never reads another lane's checks, so a check record
its snapshot refuses, such as a missing check of lane 1 or later, stops that
lane only, possibly after another lane has started applying. A run that ends
before a stage's `entry` job started, or a refusal that `entry` records, leaves
that stage's checks with the status and title they had. When an `entry`
ends without reporting how far it came, the stage's `complete` snapshots the stage again:

- An `entry` that loses its runner, at any step, ends `cancelled` after about
  35 minutes (measured 2026-12-31), also when it had released the stage.
  `complete` then writes only the checks still `in_progress` under the run, each
  from its cell's own jobs. When nothing was released it writes nothing.
- An `entry` that fails before its first step ended, such as in its job set-up,
  released nothing. `complete` writes every check of the stage from its cell's
  own jobs.

In both, `Not run` is the fallback for a cell with no other evidence: an earlier
`success` or a hold takes precedence, and the write lands only on a first
attempt. A re-run writes only `success` and held entries, so a check an
earlier attempt released stays `in_progress`. A `complete` whose snapshot refuses writes nothing, so the checks
stay as they were ([`docs/troubleshooting.md`](docs/troubleshooting.md) §Return an
in-progress apply check by hand). Whether a later `auto` run holds a `Not run`
cell is decided by §`apply_mode: auto`, Attempted cells.

A snapshot, at `lock`, `entry`, `complete` or an early cell's `save` (§Fan-out), and the `detect` of an apply, an unlock
and the post-merge run read the head's App check runs and refuse when that listing is short of its
count, runs past 50 pages (more than 4,999 App check runs), or holds a row that
is not the App's or has no valid id, name, status or conclusion; `lock` and
`entry` refuse before their cells apply. An early cell's `save` refuses after its
cell applied, and the stage's `complete` writes the check. A snapshot step fails
with `` could not list the check runs on <sha>; the step log names the cause ``;
`detect` fails with `` the check-run listing on <sha> is incomplete `` or
`` the check-run listing on <sha> holds a row that is not the shipmate App's
or has no valid id, name, status or conclusion ``. Re-run the post-merge run;
for `lock`, `entry`, `save` or an apply's `detect` comment the same apply command again
(after an automatic apply, `shipmate apply`,
which can also apply other environments' pending cells), since an apply's cells refuse a
re-run, and for an unlock's `detect` the unlock. Past 50 pages every further read refuses on the same head: while the pull request is open,
push a commit to plan a new head; on a merged head, follow
[`docs/troubleshooting.md`](docs/troubleshooting.md) §A snapshot or post-merge
`detect` refused the check-run listing.

**In-progress checks.** The post-merge run reads every App apply check of its
refusal set (After a merge, below) that is `in_progress` under another run, and
an apply those of the cells it would apply (an `auto` run also those it holds as attempted), whether that check is the cell's newest or an older
one under a newer re-plan check; an apply reads only its pull
request's head. The check's details link
names the holding run only when it is exactly
`<server>/<owner>/<repo>/actions/runs/<id>` of this repository. A link to the
run's own page passes.
A held check is `in_progress` under the run that held it, so an apply of its
head and that head's post-merge run refuse the cell.

| Holding run | Post-merge run | Apply |
| --- | --- | --- |
| still running, or a job of the cell has not ended and has no conclusion or still has a runner | refuses: ``<cells> are held in progress by run <id>, which is still running. Once it ends, re-run this post-merge run: it reads their apply checks again and names each cell still not applied.`` If the run's page shows it ended and the post-merge run still refuses with this text, follow [`docs/troubleshooting.md`](docs/troubleshooting.md) §Return an in-progress apply check by hand | refuses: ``<cells> are held in progress by run <id>, which is still running. Wait for it to end, then comment the same apply command again (after an automatic apply, `shipmate apply`, which can also apply other environments' pending cells).`` |
| ended, never applied the cell | names the cell as not applied before this merge (``post-merge refused: <cells>: not applied before this merge ...``, After a merge, below), with no warning | a bare or targeted apply applies the cell; an `auto` run holds it as attempted when that check is the cell's newest and the run would otherwise apply it, and under a newer autoplan re-plan check applies it like a bare apply (§`apply_mode: auto`, Attempted cells) |
| ended, may have applied the cell and its state is not confirmed, or lists no job of the cell | refuses: ``<cells> were left in progress by run <id>, which ended after their apply may have started, so their state is not confirmed. Follow docs/troubleshooting.md section The apply step ran and its state is not confirmed before applying them again.`` | refuses: ``<cells> may have been applied by run <id> and their state is not confirmed; follow docs/troubleshooting.md section The apply step ran and its state is not confirmed, then return or complete each check as in docs/troubleshooting.md section Return an in-progress apply check by hand.`` |
| ended, may have applied the cell, and its state is confirmed | refuses: ``<cells> were left in progress by run <id>, which may have applied them; their state is confirmed. Follow docs/troubleshooting.md section Return an in-progress apply check by hand, then re-run this post-merge run, which reports each cell still not applied.`` | refuses with the same text, ending ``then comment the same apply command again (after an automatic apply, `shipmate apply`, which can also apply other environments' pending cells).`` |
| the run or its jobs listing could not be read completely | refuses: ``<cells>: run <id> could not be read completely; re-run this post-merge run, which reports each cell still not applied. If it fails the same way, follow docs/troubleshooting.md section Return an in-progress apply check by hand.`` | refuses with the same text, ``comment the same apply command again (after an automatic apply, `shipmate apply`, which can also apply other environments' pending cells)`` in place of `re-run this post-merge run, which reports each cell still not applied` |
| the link names no run of this repository | refuses: ``<cells>: apply check <check id> is in progress with no run named; follow docs/troubleshooting.md section Return an in-progress apply check by hand, then re-run this post-merge run, which reports each cell still not applied.`` | refuses with the same text, ending ``then comment the same apply command again (after an automatic apply, `shipmate apply`, which can also apply other environments' pending cells).`` |

Each post-merge refusal starts `post-merge refused:`, applies nothing, and
names every other cell the merge left unapplied
([`docs/troubleshooting.md`](docs/troubleshooting.md) §A post-merge run refused
an apply check another run holds in progress). Each apply refusal starts
`apply refused:` and applies nothing.

**After a merge.** The post-merge run applies nothing: a cell is applied
before its pull request merges. Its `detect` maps the merge commit to the
merged pull request and reads that head's App apply checks once. Its refusal
set holds each changed cell of the merge with no apply check, and each apply
check on the merged head that is not done, whether or not the merge changed
its stack, cells planned behind the base included. It refuses in this order,
each refusal naming every other cell of the set:

1. a cell another run holds `in_progress` (In-progress checks, above);
2. a changed cell whose merged configuration differs from the reviewed head
   (§`apply_mode: auto`, Merged configuration);
3. an open check of a stack that lost its `env/*` tag (§Tag grammar), or whose
   name is outside the check name grammar;
4. any cell left, with:

```text
post-merge refused: <cells>: not applied before this merge (no apply check, or one not done). Open a new pull request that changes every listed stack (any edit that `terramate list --changed` marks, such as a comment line); its plan covers the current default branch, this merged change included, and publishes their apply checks. Once it has planned, comment `shipmate unlock <env> --evict` on it for each of <environments> where this merged pull request still holds a lock on a listed cell, then apply it before merging it (`shipmate apply`, and `shipmate apply <env>` for a `targeted` environment). A listed stack that no longer exists or no longer carries that environment's tag cannot be planned; once its state reflects what the merge meant, release its lock by hand. Steps: docs/troubleshooting.md section post-merge refused: not applied before this merge. Re-running this post-merge run reads the apply checks again and refuses while any listed cell stays unapplied.
```

`<cells>` lists each `<stack> / <env>` once, sorted, and `<environments>`
each of their environments once, in backticks.

A push that merged no pull request reads no apply check. When it changed a
managed stack it refuses with
``post-merge refused: push <sha> changed <cells>, and no pull request that merged it was found (the warning above names the lookup). Re-run this post-merge run to retry the lookup; if it again finds none, nothing was planned or applied for this push: open a pull request that changes these stacks.``;
otherwise it succeeds, unless it changed a path git quotes (§Fan-out).

On every attempt whose `detect` fails after it mapped the merge to its pull
request, the run's `summary` replies on the merged pull request under
`### shipmate post-merge`: ``🔴 failed: the post-merge run stopped; its
reason:``, then the refusal in a fence. A refusal over 4,000 characters is cut
there, and the line
``The reason was cut at 4,000 characters; the run's log holds the whole of it.``
follows the fence. A failure with no refusal text replies
``🔴 failed: the post-merge run failed; its reason is in the run's log.``
The run writes no `shipmate / gate`, so a green post-merge run proves no
apply: it found no unapplied cell when it read the checks. Post-merge runs
queue in one concurrency group, which holds up to 100 waiting runs; a run that
arrives past that is cancelled with no report. Recover a refused merge by
[`docs/troubleshooting.md`](docs/troubleshooting.md) §post-merge refused: not
applied before this merge.

Accepted limits:

- A read of a run's job listing counts below only when it lists the stage's own
  `complete` job.
- When a run was cancelled and no read of its job listing shows a job of a cell
  or of another cell of its stage, the cell can be written `Not run` even if it
  started before the cancel (First level, above, says when that write lands). Its
  check returns to `queued` and is not held, so a later apply is not refused although
  the state is not confirmed.
- When one read of a cancelled run's job listing shows a job of a cell, or of
  another cell of its stage, and a later read does not, the cell is never written
  `Not run`. The stage's `complete` job reads the listing again for about
  2 minutes. When no read shows how the cell ended, its check stays `in_progress` and the job fails, naming the
  cell. The next apply refuses it as left by a dead run, unless that run's job
  listing then shows that the cell never applied (**Dead runs**, above).
- `in_progress` marks the stage's release, not the cell's start, and lands after
  a runner delay: a cell waiting on an environment approval, or for another run
  of the same cell to finish, already reads `in_progress`.
- The cells' job rows and the `<env>-apply` deployments stay under the default
  branch's commit, where the dispatched run is; the pull request shows only the
  App apply checks and the run's `shipmate / apply run` check (§Apply run check).
- A merge that bypasses the gate while an apply run is live does not stop that
  run's check writes: its release flip and its eligible first-attempt
  completion writes proceed after the merge under the existing completion
  rules, and a cell refuses to apply when its pre-apply read sees the pull
  request not open (a merge landing after that read is not seen). The
  post-merge run refuses a check still in progress under the in-progress rules
  above. The cell locks such a run leaves are released as §Cell locks,
  Lifecycle, states for the merge and the post-merge run.
- A held check holds only its own head: an apply of a later head of the pull
  request (after a push) and another pull request's apply do not read it, and
  apply the cell.
- A cell whose `apply` job ends before it records how the apply ended, on a lost
  runner for example, is held `State not confirmed` even when the backend holds
  the whole state. A person compares the state with the provider, then returns or
  completes the check ([`docs/troubleshooting.md`](docs/troubleshooting.md)
  §`The apply step ran and its state is not confirmed`).
- A cell whose `apply` job a runner took (`runner_id` above 0) but that reported
  no step before it ended has an unknown apply outcome: the apply check
  lifecycle table above decides whether and when it is held `State not confirmed`
  rather than written `Cancelled`, `Failed: ...` or `Not applied (<conclusion>)`;
  a held cell, or one a later apply or the post-merge run refuses as possibly applied with
  its state not confirmed, needs the recovery in
  [`docs/troubleshooting.md`](docs/troubleshooting.md) §`The apply step ran and
  its state is not confirmed`.
- A cell whose `apply` job ended `cancelled` and lists exactly one step,
  `Set up job`, `cancelled` too, never applied: the job was cancelled while the
  runner set it up, before any step of the cell. It is not held for that job.
- A plan re-run can create a fresh duplicate apply check after the run's
  detect; it is left pending (its plan was not applied by this run), which
  keeps `shipmate / gate` from greening on a plan the apply never used.

### Apply run check

An apply run (targeted, bare or `auto`) shows on the pull request head as one
more App check run, named verbatim:

- `shipmate / apply run`

`apply-run.yml`'s `review` creates it `in_progress`, titled `Apply running` and
linked to the run, once `ref` reads as the pull request's head. `summary`
completes it `neutral`, titled `Apply ended`, once the result comment posted,
from `summary` or from a one-cell run's `save` (§Apply result comment);
otherwise `apply.yml`'s `outcome` does, after posting its reply or, when the
result comment posted and `summary` did not end `success`, without one (§Outcome
reply). The name is outside `shipmate / apply / `, so no apply-check reader selects it. It
is not a commit status, never writes or holds `shipmate / gate`, and is not a
required check. It is display only: nothing reads it to decide, and a failed
write fails no job. The post-merge run writes none.

| Case | Check |
| --- | --- |
| `apply.yml` refuses the dispatch, the claim reads taken, the run is cancelled while it waits in `shipmate-apply-<pr_number>`, or `review` refuses | none is created |
| the App key is missing or the token mint fails | `review` fails first, so none is created |
| `review` passes | created `in_progress`, linked to the run |
| `summary`, or a one-cell run's `save`, posts the result comment, after a run cancel included | `summary` completes it `neutral` |
| the result comment posted and `summary` did not end `success`, for example a one-cell run's `save` posted and `summary` was cancelled at a full gate-writer queue | `outcome` completes it `neutral` and skips its reply when `save`'s `posted` output reached it; when `save`'s POST landed but `posted` did not arrive (a lost response, a lost runner, the step's timeout), `outcome` can still post its reply beside the result comment |
| no result comment posts (`summary` failed, was cancelled at a full gate-writer queue, or its post failed) and `outcome` posts its reply | `outcome` completes it `neutral` |
| neither the result comment nor the reply is posted | stays `in_progress`: no result exists |
| a second cancel, a lost runner, or a failed completion | stays `in_progress` |
| `review`'s runner is lost after it created the check | stays `in_progress`, and `outcome` posts nothing (§Outcome reply) |

A check left `in_progress` is completed `neutral` by the next apply run of the
same head when that run starts and reads the linked run as ended. It keeps its
link to the run that left it, titled `Apply ended`. On a head the pull request
has moved past, no later apply run starts, and the check stays `in_progress`
off the pull request's checks list.

### Plan run check

A `shipmate plan` run, or a plan run shipmate dispatches itself (§Plan comment),
of a pull request whose head branch is in this repository shows on the pull
request head as one more App check run, named verbatim:

- `shipmate / plan run`

An autoplan shows none: its own job checks are already on the head. The plan
run's `shipmate / plan / progress` job creates the check `in_progress`, titled
`Plan running` and linked to the run, while the run plans. It ends one of
three ways, titled `Plan ended` unless a row below says otherwise, with a link
to the run:

- `shipmate / plan / summary` succeeded: it completes the check after the plan
  comment and the gate are written, with the summary `The plan run ended. Its
  result is on the pull request.`, or ``The plan run ended. Its plan comment could
  not be written; `shipmate / gate` on the head commit carries its result.`` when
  it wrote no plan comment. The first matching row decides:

  | The run | Conclusion |
  | --- | --- |
  | found the pull request moved past its head, on another base branch or no longer open, or a newer plan run holding the gate, and wrote no plan comment, apply check or final gate | `neutral`, titled `Plan superseded`, with the summary `The plan run stopped publishing: the pull request moved on, or a newer plan run of it started.` |
  | held the gate (the plan comment says why), or its plan job was cancelled | `failure` |
  | wrote its final gate | `success` |
  | anything else | `neutral` |

- `shipmate / plan / summary` failed (a failed apply check or final gate write included),
  was cancelled while the run went on, or was skipped because `detect` succeeded on a
  head or base branch other than the one `facts` resolved:
  `shipmate / plan / gate-hold`'s last step completes the check `failure`, with
  the summary `The plan run ended before it finished publishing its
  result. Comment shipmate plan to plan again.`
- Otherwise (the run was cancelled before either, a runner was lost, or a
  completion failed), the check stays `in_progress` until the next dispatched
  plan run of the same head starts. That run completes it when it reads the
  linked run as ended: `cancelled` or `failure` as that run concluded, else
  `neutral`, never `success`, titled `Plan ended`, with a link to the run that
  ended it. On a head the pull request has moved past, no later plan run
  starts, and the check stays `in_progress` off the pull request's checks list.

A full re-run of a plan run completes its earlier attempt's open check
`neutral` before it creates its own. A re-run of failed jobs follows the same
rules: a `shipmate / plan / progress` it runs creates a check unless its attempt's
`shipmate / plan / summary` already ended, and a `shipmate / plan / summary` or `shipmate / plan / gate-hold` it
runs completes the run's check if it is still open. A check no job of the run
completes stays `in_progress` until the next dispatched plan run of the same
head, as above. A `shipmate / plan / progress` that starts after its attempt's
`shipmate / plan / summary` ended creates no check and says so in a notice. One
that sees its `shipmate / plan / summary` ended after it creates the check
completes it, unless the check is already completed. It writes `failure`
with `shipmate / plan / gate-hold`'s summary when `shipmate / plan / summary`
failed or was cancelled, else `neutral` with the summary `The plan run ended
before this check was created; its run page has the result.`

It is not a commit status, never writes or holds `shipmate / gate`, and is not
a required check. It is display only: nothing reads it to decide, and no job
waits for `shipmate / plan / progress`, which can end `failure` while the run
stays green. A failed write that completes the check fails no job. That job
check stays on the commit the run was dispatched on and is not mirrored onto
the head (§Plan comment).

## Env model

- Every logical environment (for example `staging`, `production`) is carried by
  GitHub Environments named after it: `staging-plan` and `staging-apply` by
  default, or a single `staging` under `split: false` (both namings below). The
  Environment is always the unit of binding, apply-gating, protection, and the
  plan/apply split; the engine reads no identity variable from it. What a cell
  injects depends on how the consumer repo models environments (its IaC layout):

  | Repo layout | Env identity injected | Mechanism |
  |-------------|--------------------------------------------------|-----------|
  | **Variable-driven backend**, `layout: tf_vars` (one stack config deployed N×; backend path `…/${var.env}/${var.region}/…`) | the `TF_VAR_*` names the environment's `vars` sets, such as `TF_VAR_env` and `TF_VAR_region`; the layout derives none | OpenTofu variables drive the backend path and resources |
  | **Workspace-per-env** | `TF_WORKSPACE` | OpenTofu selects the named workspace; the first cell to use it creates it (§Engine-owned tofu invocation) |
  | **Folder-per-env/region** (leaf per env×region, hardcoded state) | *none* | env/region are fixed by the leaf's path; each leaf owns its state |

  `tf_vars` is the layout for one stack configuration deployed once per
  environment; `workspace` and `folder` fit repositories already laid out by
  OpenTofu workspace or by one directory per environment and region. The folder
  layout trades away shipmate's "add an env = table entry + GitHub Environment +
  tags, zero code" property: adding an env there means adding leaf directories
  (a code change). Membership in an environment is always by tag, regardless of
  layout.

  **The environment table supplies those values.** Every repository declares a
  `layout` in `.github/shipmate-config.yml`, and every cell takes its identity from
  that file on the repository's default branch (§Environment table). There is no
  second source.
- **One writer puts those variables in the cell's process.**
  `scripts/env-inject` writes every entry of the row's `tf_vars` into the
  cell's job environment under the name the table resolved, before the cell's
  `terramate run`. It composes the consumer channels of §Consumer variables and
  secrets into that same write, and refuses any name two channels supply, so
  there is no precedence rule. `terramate.config.run.env` is applied after it,
  inside `terramate run`; the `run.env` rule below says which names it may set.
  - **OpenTofu reads the name exactly as its variable is declared.** `TF_VAR_ENV` is a
    different variable from the `TF_VAR_env` a variable `env` reads, and the table's
    `vars` allowlist accepts either spelling. Nothing refuses the mis-cased one:
    plan and apply resolve it from the same table, so it hashes identically on
    both sides. The variable simply never reaches OpenTofu, and the stack runs on
    whatever default it declares for the name it does read.
  - A `tf_vars` entry holding the empty string is written through as empty rather
    than dropped, which is what the fingerprint already excludes (see
    Apply-match fingerprint, below).
  - A cell whose row's `tf_vars` is empty or `null` refuses before
    `terramate run`; `{}`, a `folder` row with no `vars`, is legitimate.
  - Both consumer channels (§Consumer variables and secrets) are optional; a
    repository that exports nothing through either is the normal case.
- Protected environments (typically anything beyond the lowest-trust
  environment) carry required reviewers configured on the GitHub
  Environment itself, so approval gating is enforced by GitHub, not by
  workflow logic.
- **Plan and apply bind different GitHub Environments by default
  (`split: true`).** For a logical env `<env>`, plan jobs (and each drift sweep covering it) bind
  `<env>-plan`, apply jobs bind `<env>-apply`. This lets apply carry stricter
  protection rules (required reviewers, wait timers) than plan, even though both
  act against the same logical environment. "The apply environment" below means
  `<env>-apply` by default and the bare `<env>` under `split: false`.
- **The default branch's environment table maps each env to its GitHub
  Environments.** No workflow file names one, so a repository may mix shared and
  split envs.
- **A logical env may opt into one shared environment (`split: false`).**
  `split: false` in its `environments.<env>` entry makes both paths bind the
  bare `<env>` — one environment, no suffix. The price is stated in
  `docs/hardening.md` (§6 and §7–9): a protection rule on a shared environment
  gates the plan cells and every drift sweep covering it too, so the reviewer gate is
  given up rather than relocated, and plan and apply OIDC tokens become identical
  in `sub`, so no trust policy can separate them.
  - The key is read from the default branch like the rest of the file, so a
    pull request cannot move its own cells between the two namings. Changing it
    is an ordinary pull request to the default branch, under the same review as
    any other change to the table.
  - `split` must be `true` or `false`: any other value (`no`, `False`) refuses
    at detect rather than reading as split. An absent key and `split: true`
    both mean split.
  - **`-plan` and `-apply` are reserved suffixes for logical env names.** A
    logical env literally named `foo-apply` makes the naming undecidable (is an
    existing `foo-apply` that env's shared environment, or `foo`'s apply
    environment?) and binds `foo-apply-apply` on the apply path. An
    `environments.<name>` entry, a `needs` item, an `env/<name>` stack tag or a
    dispatched environment carrying the suffix refuses. `shipmate-engine` is
    reserved too, and the same four refuse it: a `split: false` entry of that
    name would bind the engine's own environment, which holds the App private
    key, and one rule for every name is simpler than a shared-only rule.
- **A binding that disagrees with the environment names is invisible to the
  fingerprint, on every layout.** Both sides derive a cell's variables from
  its environment's name and the same default-branch table, so they hash
  identically whatever environment the job actually bound. The apply-match
  fingerprint pins plan and apply agreeing on values; it pins nothing about the
  binding. What catches a mis-binding is the environment pre-flight in the next
  bullet, which is unconditional on the apply-side binding, plus `shipmate
  doctor`, which reports a naming mismatch advisorily on a pull request.

  That is the reason for the symmetric `-plan` / `-apply` naming: the pre-flight
  refuses only a binding that names nothing or names an environment without a
  custom deployment branch policy, and under an asymmetric naming the dangerous
  direction names something: an apply wave bound to the live plan environment
  binds one that exists, and is refused only while that environment carries no
  custom branch policy. A cell that applies
  inside an auto-created environment holds no reviewers, no wait timer and no
  deployment branch policy, against the right code and the right state.
- **A binding that names no existing environment, or one without a custom
  deployment branch policy, is refused before any cell that binds it applies or unlocks.** The
  pre-flight runs:
  - in `apply-run.yml`'s `lock`, over every cell of an apply run's first
    populated env-level, in every lane, when the run has more than one lane;
  - in `stage.yml`'s `entry` at a lane's first stage of an env-level, over the
    lane's whole level, at every level of an apply run;
  - in `entry` at each later stage of such a level, over that stage's own cells
    again;
  - in `unlock.yml`'s `detect`, over the cells a `shipmate unlock` run unlocks.

  On an unlock, and on an apply run whose cells start after `entry`, that is before any
  cell binds the environment. `apply-run.yml`'s `detect` checks the environments of every
  level before it lets cells start early (§Fan-out, Early cells), so before any of them
  binds one, and each stage's `entry` checks again before the release. The check in
  `detect` refuses nothing: when it fails, the cells start after `entry`. The pre-flights
  above still run, and refuse when the problem persists.

  The pre-flight takes the GitHub Environment
  each cell it covers binds, lists the repository's environments once,
  and fails the run naming every binding the repository does not have, plus
  both ways to fix it: create that environment, or correct the environment's
  entry in `.github/shipmate-config.yml`; either way the bound environment needs a
  custom branch policy. It then fails the run naming every
  binding whose `deployment_branch_policy` is null: a workflow on any branch can
  bind such an environment and reach its secrets and OIDC role. It then fails
  the run naming every binding whose policy is not a custom policy
  (`custom_branch_policies: true`): on a repository that protects its default
  branch with a ruleset only, a protected-branches policy admitted a branch no
  rule covers. One cause per run, in that order: a run that binds a
  null-policy environment and a protected-branches one names only the first.
  It does not read which branches a custom policy names, so a custom policy that
  also names other branches passes. It is
  what refuses a binding naming no environment: it compares existence and the
  kind of branch policy, not table content, and a cell resolves its variables
  from the table whatever it bound. A run can therefore
  have completed earlier stages' applies before a later stage is refused — a
  partial deploy, not an unverified apply: every stage's environments are
  verified before it applies.
  - Its own failures are fail-closed as well. A listing that could not be read,
    or one whose `total_count` exceeds the number of environments returned,
    fails the run rather than letting a cell apply or unlock — a check that did not
    happen is not a passed check. An unread listing's refusal names the
    cause; a 5xx, a timeout and most connection errors are retried twice first,
    and a rate limit refuses at once and needs a wait before the next command.
    The remedy is the same command again, its environment included, or a bare
    `shipmate apply` after an automatic apply, which keeps the `needs` order and
    can also apply other environments' pending cells; a re-run of an apply
    applies nothing (§Apply check lifecycle, "Re-runs").
  - It costs a caller nothing, but not because it needs nothing: listing
    environments needs `actions: read` — on a private repository the default
    `GITHUB_TOKEN` gets a 403 with `checks: read` alone — and every apply route's
    call site already grants `actions: read` for its stages, so
    the `uses:` permission cap is already high enough; `lock` and `entry`
    request `actions: read` and `checks: read` themselves. A hand-written wrapper
    calling `waves.yml`, `lane.yml` or `stage.yml` must grant it. The environment check uses no
    App key or App permission. The pre-flight job binds `shipmate-engine`, verifies
    the App key arrived and mints an App token whose only use is to prove the
    key authenticates, so a missing, revoked or wrong key fails the pre-flight
    job (`lock` for the first level of an apply run of more than one lane, and each stage's `entry`) before its stage applies.
  - Deliberately out of scope, so what it promises stays readable: the
    plan-side environments, which engine `plan.yml` and `drift.yml` bind but
    this pre-flight does not enumerate; an environment whose custom branch policy
    names the wrong branches, which nothing checks (`shipmate doctor` warns on a
    missing or non-custom policy only); an environment with no approval rules, which `shipmate
    doctor` notes; and an environment created, changed or deleted in the window
    between the check and the cell jobs. On a run whose cells start early that
    window lasts from `detect` to the cell's stage, minutes in a long run
    (§Fan-out, Early cells, has what follows).
- **No env names in workflow YAML — ever.** Workflow files must not
  hardcode `staging`, `production`, or any other environment name. Workflows
  discover environments dynamically from stack tags (see Tag grammar,
  below) and GitHub Environment configuration. Adding a new environment is
  purely a data change: add its entry to the environment table, create its
  GitHub Environments (`<env>-plan` and `<env>-apply`, or one bare `<env>`
  when its entry holds `split: false`), then tag the stacks that belong to it. The
  table entry merges on its own pull request, before the tags — §Adding and
  removing an environment has why the order is not optional. No workflow YAML is
  edited to add or remove an environment — every cell job takes its
  binding from the table. The one carve-out is `shipmate-engine` — a single fixed
  environment name, not a logical environment a consumer defines or names
  itself, that exists purely to scope the App private key to the
  default-branch ref (see `docs/github-app.md` §Key-exposure boundary).
  It appears only inside the engine's reusable workflows — `plan.yml`'s
  `claim`, `retarget`, `progress`, `defer`, `defer-auto`, `publish`, `summary`, `gate-hold` and `outcome` jobs, `comment-ops.yml`'s `ops` job, `drift.yml`'s
  `report` job, `release.yml`'s `release` job, and the apply path (`apply.yml`'s
  `queue` and `outcome` (`guard` holds none), `apply-run.yml`'s `review`, `waiters`, `lock` and `summary`, `stage.yml`'s `entry`,
  `entry-beside` and `complete`, `cell.yml`'s `save`), and
  `post-merge.yml`'s `summary` and `replan`. No consumer file names it: the consumer's `shipmate.yml`
  and each drift workflow file pass the key by name and bind no environment of
  their own. Each of those
  engine jobs runs at a ref the environment's default-branch policy admits —
  the default branch under
  `pull_request_target` (`closed` included, whatever the pull request's base), `issue_comment` and `push`,
  a drift file's `schedule`, and a `workflow_dispatch` of
  `shipmate.yml` or a drift file at the default branch — which is what lets them declare it at all. What never
  happens is a *logical* environment name
  (`staging`, `dev-eu`) hardcoded anywhere — `shipmate-engine` is the one
  literal exception, spelled identically everywhere it appears because it
  names one fixed thing, not a per-repo variable.
  The App key must be a `shipmate-engine` environment secret. Every wave
  passes the caller's `SHIPMATE_APP_PRIVATE_KEY` to `cell.yml`, so a key
  stored as a repository or organization secret reaches every cell's `apply`,
  as does one on a cell's apply environment. Either fails that `apply` at its
  first step, before any pull-request code runs:
  ``SHIPMATE_APP_PRIVATE_KEY reaches pull-request code in this apply job: the environment <binding>, or a repository or organization secret, holds it; delete it there and keep the key only on shipmate-engine``.
  A repository- or organization-scoped key therefore makes every `apply`
  refuse. Delete the secret where it is and keep the key only on
  `shipmate-engine`. Binding `shipmate-engine` subjects confirming a cell's
  state to that environment's deployment branch policy and protection rules: a
  `save` job they reject fails before `Confirm the cell's state`, and a cell
  whose apply may have run is held (§Apply check lifecycle).
- For every name in the row's `tf_vars` — the environment's own `vars`, plus
  `TF_WORKSPACE` under `layout: workspace` — the value `tofu` receives is the table's. A
  consuming repository's `terramate.config.run.env` may read any name, and may
  set any name the row does not hold. Terramate applies `run.env` to the child
  process after the ambient environment, so an assignment to one of the row's
  names wins over whatever `env-inject` wrote — and silently: the plan/apply
  fingerprint is computed outside `terramate run`, so both sides hash the same
  correct job environment while `tofu` on both sides ran under the rewritten
  one. Cells then collapse onto one state key with plan, gate and apply all
  green. To give local runs a default, read the injected name first in the
  chain — `tm_try(env.TF_VAR_env, env.env, "dev")`. To let `run.env` own a
  variable, leave it out of the environment's `vars`.
  - What the row does not hold stays the consumer's. `TF_VAR_env` is an
    ordinary variable wherever the environment's `vars` does not name it, and `TF_WORKSPACE` is the
    table's only under `workspace` or through a `vars` entry. Under the
    `tf_vars` and `folder` layouts, a `run.env` `TF_WORKSPACE` selects the same
    workspace at plan and apply. `TF_DATA_DIR` is the same: consumer-declared,
    never derived by the table, and read inside `terramate run` by the backend
    check (§State backend). The export policy
    still reserves both names from GitHub variables and envelopes in every
    layout (§Export policy), so `run.env` is where a consumer sets them.
  - Each plan, apply, drift and unlock cell checks the rule before `tofu init`:
    it reads the row's `tf_vars` names back through `terramate run` in its
    stack, never the whole environment, which holds the raw `SHIPMATE_SECRETS`
    envelope. A row whose `tf_vars` is `{}` (`folder` with no `vars`) runs
    nothing. Otherwise the cell refuses when a name comes back different from
    the table's value or unset, when `terramate run` exits non-zero, when what
    it reads back is not a JSON object, and when the step received no stack. The
    values the check compares against are read before `run.env` applies, so no
    `run.env` assignment can change them. The post-merge `warm` job runs the
    same check on a provider-cache miss; its refusal does not fail the run. The
    comparison is against the real
    value, so a `run.env` literal equal to it passes in that cell and refuses in
    any cell where it differs.
  - `run.env` is evaluated per stack, and a `terramate.config.run.env` block
    below the root applies to the stacks under it, so no one stack answers for
    the tree. Each cell checks its own stack, which covers every path that runs
    a cell, the dispatched and bare `shipmate apply` included. A repository
    with an overriding `run.env` therefore fails once per affected cell, not
    once at detect.

## Environment table

A repository declares its environments, their variables and the credentials they
name in `.github/shipmate-config.yml`, a YAML file read with PyYAML.
The file is required, and so is `layout`: it selects the repository's environment
model and the checks that go with it. Both absences refuse at detect (§Refusals): a
file absent from the default branch, and a file that parses but declares no
`layout`.

The file holds six top-level settings and no others: `layout`,
`identities`, `environments`, `max_parallel`, `command_hints`, `tools`. Any other top-level
key refuses, naming the offending key and the six that are allowed. An engine refuses a key
it does not implement, so a repository moves its pin before it adds a key a newer
release introduces.

Reading it needs Python 3.12 and PyYAML, as §Runner prerequisites states.
Both are checked before the parse; the refusal names the contract clause, and
the version found when the Python is older.

**The engine resolves identity and credentials from the file on the repository's
default branch, never from the branch under test.** It reads
`.github/shipmate-config.yml` for that through the contents API with no ref,
which GitHub answers from the default branch. A pull request cannot change the
roles, service accounts, Azure ids, regions or workspaces the table writes out,
nor which variables it references; that takes a merge to the default branch. The
value of a referenced variable changes without one (§Variable references). Its
stack tags name the environment and the workload, so it does choose which of the
table's entries its own plan uses. The read names `GITHUB_REPOSITORY`, which is
the base repository under both pull-request events, and a fork pull request is
still refused in `detect` before it plans.

**`needs`, `apply_mode`, `review`, `max_parallel`, `command_hints` and `tools` come
from the default branch too.** They are read from the same parsed mapping as the
environment table, and a branch therefore cannot reorder its own apply waves, drop its
own production exclusion, exempt itself from the review requirement, raise its own
fan-out, change what its own plan comment shows or choose the Terramate and OpenTofu
versions its own plan runs.

**The file must reach the default branch before the first plan run.** A pull
request that only *adds* it is refused, because the branch its plan is compared
against still has none. For a new consumer the file lands in the same commit as
the workflow file, on the default branch.

Every failure to read it refuses the run: a failed contents read (the file
absent on the default branch, or a token without contents read), a file over
1 MB, and a body that is not valid YAML — the parser's message, with its line
and column, is surfaced as the refusal. "This repository has no file" and "the
file could not be read" cannot be told apart without reading it, so treating a
read failure as absence would hand the decision back to branch content.

### Keys

The file is read with a strings-only YAML loader: every value stays exactly as
written, so `111111111111`, `4402` and `false` need no quotes, and an account id
keeps a leading `0`. Indentation is the one structure rule.

```yaml
# .github/shipmate-config.yml
layout: tf_vars                    # tf_vars | workspace | folder
max_parallel: 10                   # jobs one plan, drift or warm matrix runs at once
# command_hints: true              # end a plan comment with a changed cell with its commands
# tools:                           # versions every job installs; VERSIONS defaults when absent
#   tofu: 1.13.2
#   terramate: 0.17.3

identities:
  dev:
    aws:
      region: eu-west-1            # the region the credentials step authenticates in
      account: 111111111111        # a role name below becomes arn:aws:iam::<account>:role/<name>
      plan: shipmate-plan-{workload}
      apply: shipmate-apply-{workload}
  prod:
    aws:
      region: eu-west-1
      apply: arn:aws:iam::4402:role/shipmate-apply   # a full ARN is used as written
  lab:
    gcp:                           # Google Cloud: a service account per path
      provider: projects/123456789012/locations/global/workloadIdentityPools/github/providers/github
      plan: shipmate-plan@acme-lab.iam.gserviceaccount.com
      apply: shipmate-apply@acme-lab.iam.gserviceaccount.com
  web:
    azure:                         # Azure: an application's client id per path
      tenant: 11111111-1111-1111-1111-111111111111
      subscription: 22222222-2222-2222-2222-222222222222
      plan: 33333333-3333-3333-3333-333333333333
      apply: 44444444-4444-4444-4444-444444444444

environments:
  dev-eu:
    vars: {TF_VAR_env: dev-eu, TF_VAR_region: eu-west-1}   # the cell's TF_VAR_*
    identity: dev
    workloads: [core, net-edge]    # the workload tags this environment admits
    review: false                  # applies without an approving review
  prod:
    identity: prod
    needs: [dev-eu]                # dev-eu fully applies first
    apply_mode: targeted           # a bare `shipmate apply` skips it
    vars:
      TF_VAR_env: prod
      TF_VAR_region: eu-west-1
      TF_VAR_account: 4402
  lab:
    vars: {TF_VAR_env: lab, TF_VAR_region: europe-north1}
    identity: lab
  web:
    vars: {TF_VAR_env: web, TF_VAR_region: northeurope}
    identity: web
  sbx:
    vars: {TF_VAR_env: sbx, TF_VAR_region: eu-west-1}
    split: false                   # one bare `sbx` Environment on both paths
```

An environment entry holds `vars`, `identity`, `workloads`,
`split`, `needs`, `apply_mode` and `review`, and nothing else. `split: false`
binds the environment
as one bare `<env>` on both paths instead of the `<env>-plan` / `<env>-apply` pair
(§Env model). `apply_mode: targeted` keeps the environment out of a bare
`shipmate apply`, and `review: false` exempts it from the review requirement
(§Comment-ops). `split` and `review` hold `true` or `false`, bare or quoted, and
default to `true`: writing `false` gives something up. `apply_mode` holds
`targeted`, `bare` or `auto` and defaults to `bare`; `auto` requires `review: false`
on the same entry.

**`command_hints: true` ends the plan comment with its commands.** It holds
`true` or `false`, bare or quoted, and is `false` when absent. When it is `true`,
a plan comment with a changed cell on a pull request that is not a draft ends
with a folded `shipmate commands` section naming, in apply order:
``<env> applies on its own (`apply_mode: auto`); if no apply starts, comment `shipmate apply`.``
for each changed `apply_mode: auto` environment no other pull request locks,
under an autoplan (§`apply_mode: auto`) started by a push or the
ready-for-review click, on its first attempt, of a pull request the run reads as
not a draft (from the event, or from a re-read when the event says draft);
`shipmate apply <env>` for each `apply_mode: targeted` environment holding a
changed cell; and `shipmate apply` once, at the first changed environment
neither targeted nor named by an `auto` line. The targeted and bare lines are
each left out when they would apply a behind cell. Then come
`shipmate unlock <env> --evict` for each environment holding a changed cell
another pull request holds, unless one of those holders is stacked on this pull
request, its walk ran out of pages or, on a drift pull request, it is open or its
state could not be read (§Comment-ops), and `shipmate help`
(§Plan comment). The `auto` lines show whatever `command_hints` is. A drift pull
request has its own apply line (§Drift pull requests). It changes no plan or apply.

**`tools` chooses the Terramate and OpenTofu versions every job installs.** It
maps `terramate`, `tofu` or both to a release version written `X.Y.Z` in ASCII
digits, such as `1.13.2`: no `v`, pre-release or range. A tool it leaves out, and
every tool when it is absent, installs the default the engine's `VERSIONS` file
names at the commit the consumer pins. A version below that tool's floor in
`VERSIONS` (`terramate_min`, `tofu_min`) refuses; versions compare numerically per
component, so `1.13.10` is above `1.13.9`. A floor rises only in an engine release
that starts relying on a newer feature of the tool or ships a new upstream signer
key, never with a routine default bump. An engine release is tested at its
`VERSIONS` defaults only, so any other value is untested by that release. `tools`
accepts no variable reference. Each run's detect job reads it from the default
branch once, and its cells install that pair (§Runner prerequisites), so a pull
request that changes it plans with the default branch's versions until it merges.
Plan `detect` checks the pull request's own `tools` before merge: it refuses any
value this section refuses, and for each tool whose version differs from the
default branch's it downloads that release's checksum file and signature and
verifies them as `setup` does, installing and running nothing. A version that was
never released therefore fails the pull request's plan, not the plans after the
merge. A merged
`tools.tofu` change invalidates every plan awaiting apply (§Apply-match
fingerprint). Change `tools.tofu` in a pull request that changes no stack, since
that pull request's plans ran on the old version. `shipmate doctor` lists each
tool's version and its source as the default branch decides them
(`docs/troubleshooting.md` §shipmate doctor).

**`max_parallel` caps the plan and drift matrices and the post-merge run's
`warm` matrix.** It is a whole number from 1 to 256, and 10 when absent: each
plan matrix, drift sweep and `warm` matrix runs at most that many jobs at once, and the rest queue, so a plan or sweep over the cap
takes longer, in batches. The cap is per matrix per run. 10 is half of the 20
concurrent jobs GitHub allows standard GitHub-hosted runners on Free (40 on
Pro, 60 on Team, 500 on Enterprise;
[Actions limits](https://docs.github.com/en/actions/reference/limits)), so one
plan or sweep leaves room for other jobs, but a plan and a drift sweep running
together can fill a Free account's pool: stagger the drift files' crons. The
default is sized for GitHub-hosted runner limits; a repository whose `runs_on`
names a larger self-hosted pool raises it. The cap also bounds how many stacks
call one cloud account's APIs at once: each cell's `tofu` runs up to 10
operations in parallel, and some provider APIs throttle per account. GitHub runs a matrix with `max-parallel: 0` unbounded, so
0 refuses, and so does anything that is not a whole number from 1 to 256.

**Apply waves and unlock are not capped.** Both bind `<env>-apply`, and GitHub
applies a bound environment's wait timer again to every batch of a capped
matrix (probed on a public repository with a wait timer; required reviewers
were not probed and are assumed to do the same), and a capped cell
queued behind a live apply's concurrency group would hold a slot the others
need. Plans and drift
sweeps bind `<env>-plan`, which carries no reviewers (§Env model). The one
exception is a `split: false` environment: it binds its bare `<env>` on plans
and drift too, so its reviewers or wait timer apply again to each batch of a
plan or sweep over the cap.

One quoting rule: a string value starting with `{`, `[`, `*`, `&`, `!` or `#`
is quoted (`"{workload}-plan"`). Unquoted, YAML reads the character as syntax:
`{` and `[` open a mapping or list, which is meant only in a reference
(`{vars: NAME}`) and in the `workloads` and `needs` lists; `*`, `&` and `!` an
alias, anchor or tag, each refused; and `#` a comment that empties the value. Only a
`vars` value may be empty, so only there is a `#`-led value not refused.

**An identity names credentials once.** `identities.<name>` holds exactly one
block, `aws`, `gcp` or `azure`. `aws` requires `region`, `gcp` requires
`provider`, `azure` requires `tenant` and `subscription`, and each requires at
least one of `plan` and `apply`:

| Field | Holds |
| --- | --- |
| `aws.region` | the region the credentials step authenticates in: a non-empty string with no brace, never a map |
| `aws.account` | the 12-digit account id |
| `aws.plan` | the plan path's role |
| `aws.apply` | the apply path's role |
| `gcp.provider` | the full name of the workload identity pool provider, `projects/<project number>/locations/global/workloadIdentityPools/<pool>/providers/<provider>`, never a map |
| `gcp.plan` | the plan path's service account |
| `gcp.apply` | the apply path's service account |
| `azure.tenant` | the id of the Microsoft Entra tenant the login goes to, never a map |
| `azure.subscription` | the id of the subscription the cell's `ARM_SUBSCRIPTION_ID` names |
| `azure.plan` | the plan path's client id |
| `azure.apply` | the apply path's client id |

- **`plan` and `apply` of every cloud, `aws.account` and `azure.subscription`
  are each a string or a map keyed by workload** (`{core: 111111111111, network:
  222222222222}`). A workload name, as a map key or a `workloads` element,
  follows the environment-name charset, and `vars` is reserved: `{vars: …}` is a
  variable reference.
- **`aws.region` sets `AWS_REGION` in the cell.** The credentials step exports
  the identity's region as `AWS_REGION` and `AWS_DEFAULT_REGION`, so every
  cell that authenticates through one identity runs with that one region. A provider or
  backend that names no region uses it, with no error: set every provider's and
  backend's region explicitly. Environments that authenticate in different
  regions name different identities.
- **A role is a role name or a full ARN.** A name (`shipmate-plan`, or under an
  IAM path `ci/shipmate-plan`) becomes `arn:aws:iam::<account>:role/<name>`. A
  value starting `arn:` is used as written, which covers a third account,
  `aws-cn` and `aws-us-gov`.
- **The account rule is per workload, over both paths.** A workload whose role is
  a name on either path needs an account; one whose role is an ARN must have
  none. A name on one path and an ARN on the other refuses: write both as ARNs.
  An account map may hold keys no environment lists, because another environment
  naming the identity may list them.
- **A service account is a full address**, `<id>@<project>.iam.gserviceaccount.com`,
  with an id of 6 to 30 lowercase letters, digits or `-` that starts with a letter
  and does not end with `-`. A project id that carries a domain is accepted. The
  address is checked with `{workload}` filled in, for each workload the environment
  lists: `net_edge` is a workload name, and no address may hold its `_`.
- **A `gcp` identity sets no project and no region.** The stack's `provider`
  block sets both.
- **Every Azure id is a UUID**, 8-4-4-4-12 hexadecimal digits in either case, and
  is passed on as written. No Azure id takes a placeholder: write a map for a
  client or a subscription per workload.
- **`{workload}` is the only placeholder.** A role or a service account may carry
  it, and it is filled from the cell's `workload/<name>` tag exactly as written,
  and only when the environment's `workloads` lists that name. Any other brace in a role refuses,
  so a role under an IAM path holding a brace cannot be written.
- **No `plan` means the engine supplies the plan path no credential**, unless the
  environment is `split: false`. That is legal as apply-only access. A
  self-hosted runner with a cloud identity of its own still has that one. An
  identity setting neither `plan` nor `apply` refuses.

**An environment names one identity** with `identity: <name>`, and so uses one
cloud. An identity varies by workload when any field is a map or a role or
service account carries `{workload}`. `workloads` lists the workload tags the
environment admits, and it is the one membership rule:

| The environment's identity | `workloads` | A cell tagged outside the list | An untagged cell |
| --- | --- | --- | --- |
| varies by workload | required | refused at detect | no credential |
| does not vary | optional | refused at detect when a list is written | the identity's credential |
| none | refused | runs credential-free; the tag is inert | no credential |

Every workload the list names must resolve on each path the environment
consults: a listed workload missing from a `plan` or `apply` map refuses, and so
does one missing from an `aws.account` map when its role is a name, or from an
`azure.subscription` map. A shared environment consults `apply` on both paths, so
naming an identity that sets `plan` from one refuses.

In the fence above, `dev-eu` is the first row, `prod`, `lab` and `web` the
second and `sbx` the third.

**The file is data.** It has no expression language: no anchors, aliases or
tags, no functions, no way to derive one entry from another. The file has two
indirections, a variable reference (§Variable references) and one placeholder,
`{workload}`; each fills a value from a closed source (a named variable; the
environment's `workloads`), and neither derives one entry from another. A repository with many environments
repeats `identity`, `workloads`, `vars` and its flags on each entry,
deliberately — an audit of one environment reads one entry. There is no
`defaults` entry and no merge rule between environments: an environment holds
no credential field, the identity it names arrives whole, and an identity reaches
only the environments that name it. The cost is that one edit to an identity
retargets every environment naming it; `shipmate doctor`'s roles lines list what
each environment resolves (§Resolution).

**An indentation mistake nests a key under the previous one.** A setting
indented too far lands inside the entry above it: `layout` indented under
`identities.dev` becomes `identities.dev.layout`. The strict key checks catch it,
in several places: a misplaced `layout` always reaches the missing-`layout`
refusal, and also refuses as an unimplemented environment key, identity key or
identity field, depending on where it landed. `docs/troubleshooting.md` has the
message for each position.

**An identity is optional.** An environment naming none gets no credential from
the engine. A file
holding only `layout: workspace` is a complete, warning-free table.

**What each layout derives**, before the environment's own `vars` merges over it:

| `layout` | Injected |
|---|---|
| `tf_vars` | nothing |
| `workspace` | `TF_WORKSPACE = <environment key>` |
| `folder` | nothing |

**Under `tf_vars`, each environment's `vars` tells it apart.** The layout runs
one stack directory once per environment and derives no variable, so two checks
guard the table:

- **Coverage.** Every environment a run checks needs an entry whose `vars`
  holds a non-empty value. Detect refuses one with no entry, or with an entry
  whose `vars` holds no non-empty value. A plan checks every environment of the
  stacks it changed; an apply, unlock or post-merge run checks the environments
  of the cells it reads; a drift sweep checks every environment a stack in the
  whole tree tags, regardless of its `tags` filter. `scripts/onboard`
  also checks the table entries no stack tags yet. A staged entry passes every
  run but onboard until a stack tags its environment.
- **Distinctness.** No two entries holding non-empty `vars` may set the same
  `vars`. Empty values are dropped before the compare, as the fingerprint drops
  them (§Apply-match fingerprint). The check runs wherever the file is
  validated: detect, comment-ops, `shipmate doctor` and `scripts/onboard`. The
  refusal names the environments and quotes no value.

**Under `workspace`, no two entries may select the same `TF_WORKSPACE`,** the
derived name or the one in `vars`, and none may set it empty, which selects the
`default` workspace. The check runs where the distinctness check does.

The checks read the table alone. These stay the repository's to get right:

- Which variables the backend key reads. Two entries that differ only in a
  variable the backend ignores pass, and share a state key.
- A mis-cased name such as `TF_VAR_ENV`, which never reaches OpenTofu (§Env model);
  a stack with a default then runs every environment on the default.
- Values set through GitHub variables, `SHIPMATE_VARS` or `run.env` rather than
  the table.
- An environment with no entry. Under `workspace` it uses the workspace of its own
  name, and an entry that sets `TF_WORKSPACE` to that name shares its state. Give each
  environment an entry when one sets `TF_WORKSPACE`.

`vars` accepts only `TF_VAR_*` and `TF_WORKSPACE` names and only string values.
Without that allowlist the table would be a general environment injector and
would stop describing environment identity.

### Variable references

Any string value in the file except `split`, `apply_mode`, `review`,
`max_parallel`, `command_hints` and `tools` may instead name a GitHub variable:

```yaml
# .github/shipmate-config.yml
layout: tf_vars

identities:
  prod:
    aws:
      region: {vars: PROD_REGION}
      apply: {vars: PROD_APPLY_ROLE}

environments:
  prod:
    needs: [{vars: FIRST_ENV}]
    identity: prod
    vars:
      TF_VAR_env: prod
      TF_VAR_account: {vars: PROD_ACCOUNT}
```

- **Shape.** Exactly `{vars: NAME}`, in flow or block form: a mapping with one
  key, `vars`, holding a string, named after GitHub's `vars` context. It is valid at every
  string position, list items and an identity map's values included, except
  `split`, `apply_mode`, `review`, `max_parallel`, `command_hints` and `tools` (see Values),
  and it replaces the whole string before `{workload}` is filled. Any other
  mapping is ordinary data for the checks in §Refusals.
- **Resolution.** Every reader of the file replaces each reference with the
  variable's value before it validates anything; readers include every detect,
  comment-ops, `shipmate doctor` and `scripts/onboard`. The checks then run on
  the values, unchanged. A file holding no reference reads no variable.
- **Scope.** A reference reads repository and organization variables;
  `scripts/onboard` gives a repository variable precedence over an organization
  variable of the same name, as GitHub does. The variables of a cell's
  `<env>-plan`, `<env>-apply` or shared `<env>` Environment are never read: the
  jobs that bind one do not read the file: their `setup` installs the `tools`
  versions their detect job resolved, so no reference resolves there. Of the jobs that resolve
  references, comment-ops and the plan `publish`, `summary` and `defer-auto` jobs are the
  four that bind `shipmate-engine`, so a variable of the same name on that
  Environment shadows the repository value in those four jobs, and nowhere
  else.
- **Values.** A resolved value is always a string. `split`, `apply_mode`,
  `review`, `max_parallel`, `command_hints` and `tools` accept no reference: one refuses before it
  resolves, so the refusal never quotes the variable's value. A referenced
  `layout` whose value is not a layout refuses naming the variable, not the
  value. The name is
  uppercase (`[A-Z_][A-Z0-9_]*`), as GitHub stores it.
- **Variables only, never secrets.** A resolved value is not hidden: it lands in
  job outputs, the detect `matrix` among them, and in step logs, and
  `configure-aws-credentials` prints `role-to-assume`. Secret cell inputs travel
  in `SHIPMATE_SECRETS` (§Consumer variables and secrets).
- **Pull requests.** A pull request adding a reference is not checked by its own
  plan, because plans read the default branch's file. `shipmate doctor` on that
  pull request resolves the branch's file, reports an unset or empty variable
  as an invalid file, and lists every reference as `<key> from variable <NAME>`.
  After the merge, a missing variable refuses every run until it is set; the fix
  is a variable edit, not a pull request.
- **Authority.** A referenced value is governed by whoever GitHub permits to
  edit the repository's or the organization's variable it names, not by whoever
  can merge to the default branch. That includes a referenced `needs` item.
  Who may edit a variable is a GitHub permission setting, outside this
  contract. A variable edit takes effect on the next run.
- **Plan and apply.** A cell's role, credentials region, service account,
  provider and Azure tenant, subscription and client ids are outside the
  apply-match fingerprint (§Apply-match fingerprint): a variable feeding one,
  changed between plan and apply, reaches the apply with no re-plan; a changed
  region arrives as the apply's `AWS_REGION`. A stack that sets its region
  explicitly is unaffected. A changed subscription arrives as the apply's
  `ARM_SUBSCRIPTION_ID` and moves the provider to it. A stack that must be held
  to the planned subscription reads it from a `TF_VAR_*` in the environment's
  `vars`, which is inside the fingerprint. A referenced
  `environments.<env>.vars` value is inside the fingerprint: changing that
  variable between plan and apply refuses the apply as stale, and a re-plan
  clears it.

### Refusals

Every condition below refuses at detect, before any cell starts. A file that
loads and resolves gets one refusal naming every structural error it holds. `shipmate doctor` reports
every structural row, the ones judged on the file alone, on the pull request that
introduces it. The absent-file, runner, `tf_vars` coverage, workload-tag and
variable rows depend on the run as well as the file, so they are not structural.

| Condition | Why |
|---|---|
| `.github/shipmate-config.yml` is absent from the default branch, or unreadable | absence and a failed read cannot be told apart, so neither may be read as "this repository has no table" |
| The file is not valid YAML, or holds a duplicate key, an anchor, an alias, a tag or tab indentation | the parser's message, with its line and column, is the refusal. A duplicate key would otherwise win silently, and the file gains nothing from anchors, aliases or tags |
| The runner's Python is older than 3.12, or cannot import PyYAML | §Runner prerequisites requires both; the refusal names the missing one, and the version found |
| The table declares no `layout` | it selects the repository's environment model and the checks that go with it, and a `layout` indented under another key lands inside it rather than at the top level, so a misplaced `layout` arrives here as an undeclared one |
| `layout` is not `tf_vars`, `workspace` or `folder` | a typo would silently disable injection. A referenced `layout` is named by its variable, never its value |
| `layout: tf_vars` and a matrix environment has no entry, or an entry whose `vars` holds no non-empty value | the layout derives no variable, so the environment's cells would run on nothing that tells them apart from another environment's |
| `layout: tf_vars` and two entries holding non-empty `vars` set the same `vars`, empty values dropped | a stack tagged with both would run twice on identical variables. One refusal per group names its environments and quotes no value |
| `layout: workspace` and two entries select the same `TF_WORKSPACE`, derived or set in `vars`, or an entry sets it empty | the workspace keeps the environments' states apart, so a stack tagged with both would share one. The refusal names the environments and quotes no value |
| A cell's `workload/<name>` tag its environment's `workloads` does not list | a listed workload is the only one the default branch grants a credential to. One refusal names every such cell. Checked only for the cells the run plans, applies or unlocks: a completed, excluded or held cell is not refused, and neither is an untagged cell, a tag in an environment naming no identity, or one in an environment writing no list |
| An environment name outside the env-name charset, carrying a `-plan`/`-apply` suffix, or `shipmate-engine` | the name is matched against the bare logical env name from a stack's tag, so such an entry resolves for nothing, and anything it declares orders nothing. A `split: false` entry named `shipmate-engine` would bind the engine's own environment, which holds the App private key, so that name is refused as a table entry, a `needs` item, a stack tag and a dispatched environment |
| An environment key other than `vars`, `identity`, `workloads`, `split`, `needs`, `apply_mode`, `review` | catches a misspelled key and a top-level setting indented under an entry; credentials live in `identities.<name>`, never in an entry |
| `identity` that is not a string, or names no `identities.<name>` entry | the refusal lists the identities the file declares |
| `workloads` on an environment naming no identity | without an identity a workload tag is inert, so the list would admit nothing |
| `workloads` that is not a non-empty list of distinct strings | membership is read from this list alone, so a shape it cannot mean is refused rather than guessed at |
| An environment naming an identity whose roles, service accounts or Azure ids vary by workload, with no `workloads` | a varying identity grants a credential only to a listed workload, so the environment must say which |
| A listed workload missing from the identity's `plan` or `apply` map, from its `azure.subscription` map, or, when its role is a name, from its `aws.account` map | the cell would resolve no credential for a workload the environment admits |
| For one workload, a role name on one path and a full ARN on the other | the account rule is per workload over both paths; write both as ARNs |
| For one workload, a role name and no account | a name becomes `arn:aws:iam::<account>:role/<name>` and has no account to go in it |
| For one workload, a full ARN and an account | an ARN carries its own account, so the file would hold two for one role |
| A `gcp.plan` or `gcp.apply` that, with `{workload}` filled in, is not a service account address | the login would fail in every cell that uses it. The refusal names the environment, the key path and the workload, never the value |
| `split` or `review` that is not `true` or `false`, or `apply_mode` that is not `targeted`, `bare` or `auto` | any other value would otherwise resolve to the default: `split: no` binds the split pair the repository believes it gave up, `apply_mode: Targeted` puts the environment on a bare `shipmate apply`, and `review: no` leaves it under review. A variable reference refuses before it resolves, even one that would resolve to a valid value, so the refusal never quotes its value |
| `apply_mode: auto` on an entry that does not hold `review: false` | an `auto` apply starts after an autoplan and does not wait for an approving review, so an entry under review cannot take it. One refusal names both keys |
| A `split: false` environment naming an identity that sets `plan` | a shared environment is one GitHub Environment, and it resolves `apply` on both paths; the file would read as a read-only plan credential while every plan cell uses the apply one |
| `vars` naming anything outside `TF_VAR_*` / `TF_WORKSPACE`, or holding a non-string | see the allowlist above |
| Malformed shape | a string where a mapping is required, and the reverse |
| An identity holding more than one of `aws`, `gcp` and `azure`, or none | an environment uses one cloud, and an identity with no block grants no credential |
| An identity key other than `aws`, `gcp` or `azure`, an `aws` field other than `region`, `account`, `plan`, `apply`, a `gcp` field other than `provider`, `plan`, `apply`, or an `azure` field other than `tenant`, `subscription`, `plan`, `apply` | the refusal names what the identity or its block may hold |
| An `aws` identity with no `aws.region`, or one that is not a string, is empty, or holds a brace | the credentials step authenticates in one region and requires it; a region is one value, so it takes no workload map and no placeholder |
| A `gcp` identity with no `gcp.provider`, or one that is not a string or not the full name of a workload identity pool provider | the login exchanges its token there; Google reserves pool and provider ids that start with `gcp-` |
| An `azure` identity with no `azure.tenant` or `azure.subscription`, a tenant that is not a string, or an id that is not a UUID, in a workload map included | the login goes to that tenant as that client, and the backend and provider use that subscription. The refusal names the key path and the workload, never the value |
| An identity setting neither `plan` nor `apply` | it grants no credential; apply-only is legal, all-empty is not |
| An `aws.account`, `azure.subscription`, `plan` or `apply` field that is neither a string nor a map keyed by workload, or a map value that is not a string | a field resolves to one string per cell, so no other shape has a meaning |
| A workload name, as a map key or a `workloads` element, outside the env-name charset, or `vars` | a workload name is a Terramate tag, and `{vars: …}` is a variable reference |
| An empty string or an empty map in `aws.account`, `azure.subscription`, `plan` or `apply` | that resolves to a cell with no credential |
| `aws.account` that is not 12 digits | an AWS account id is exactly 12 digits, a leading `0` included |
| A brace in a role or service account outside `{workload}` | `{workload}` is the only placeholder |
| `max_parallel` that is not a whole number from 1 to 256, or holds a variable reference | GitHub runs a matrix with `max-parallel: 0` unbounded and fails the run on an empty or non-numeric value; the cap is written into the file, like the flags |
| `command_hints` that is not `true` or `false`, or holds a variable reference | anything else reads as set to a person and would resolve as unset; the setting is written into the file, like the flags |
| `tools` that is not a mapping, names a key other than `terramate` or `tofu`, holds a value not written `X.Y.Z` or a version below that tool's floor in `VERSIONS`, or holds a variable reference | a version becomes a download URL, so only a release version is accepted; a version below the floor lacks a feature the engine relies on; the versions are written into the file, like the flags. `setup` refuses the same `tools` in every detect job before it installs anything, and plan `detect` refuses a pull request head's `tools` that breaks any of these before merge |
| A top-level key other than `layout`, `identities`, `environments`, `max_parallel`, `command_hints`, `tools` | catches a misspelled `environments`, which would otherwise yield zero environments and leave every cell without its role |
| Malformed `needs` | one entry point validates every field, so an ordering error refuses at detect rather than when an apply finally reads it |
| A cycle across `needs`, a self-edge included | an ordering with no first environment sorts into no levels at all, and the refusal is decidable from the file alone, so it lands with the other structural checks rather than at the apply that topologically sorts it |
| A reference to a variable that is unset or empty, whose name holds a lowercase letter, or a name that is not a GitHub variable name | §Variable references; the refusal names the key path and the variable, never a value |
| A file holding a reference, read by a step whose variables input is absent or empty | the engine did not pass `github-vars` to that step, or the repository reaches no variables at all; named as such rather than blamed on one variable |

### Resolution

The table chooses on every path; a reference in it is resolved from a repository
or organization variable (§Variable references). The role, service account or
Azure client comes from the identity the environment names. An environment
absent from the table or naming no identity, a path the identity sets nothing
for, a tag outside the entry's `workloads`, and an untagged cell whose identity
varies by workload each resolve no credential, and the cell's credentials step
configures none. A `split: false` environment resolves `apply` on both paths. An
AWS role is assumed in the identity's `aws.region`, a Google service account
through its `gcp.provider`, and an Azure client in its `azure.tenant`, with the
`azure.subscription` of the cell's workload. The cell's job binds the bare
`<env>` when the environment is shared, and `<env>-plan` or `<env>-apply` for
its path otherwise.

**`shipmate doctor` lists the role, service account or Azure client each
environment resolves**, one notice per environment naming an identity: ``
`<env>` resolves these credentials at the commit under examination: … ``, one
item per path and listed workload, and `no credential` for a path the identity
grants nothing on. An identity that does not vary shows `every cell`, or
`untagged and listed cells` when the entry writes `workloads`, because a tag
outside the list resolves none. The notices share an 8,000-character budget, so
the report stays under GitHub's comment limit: an environment over it alone has
its items cut and counted, and one final notice counts the environments left
out. One notice per GitHub Environment the roles bind then names the distinct
AWS accounts its roles reach: `` `<subject>` reaches these AWS accounts at the
commit under examination: … ``. The OIDC subject is per environment, so every
cell bound to it can assume each of those roles. A subject with no AWS role gets
no notice. The account notices share their own 4,000-character budget, cut and
counted as the roles notices are, and their final notice points back to the
roles notices. Doctor reads the branch's table, so it is the audit read for an
identity edit before it merges. Both notices show a referenced role, service
account or client as comment-ops resolves it, and the AWS account drawn from a
role: a `shipmate-engine` Environment variable of the same name wins there, and
never in a cell (§Variable references).

### Adding and removing an environment

**The table comes from the default branch and the environment list from the
feature branch, so an environment that needs a table entry arrives and leaves
over two pull requests.** The order is configuration first when adding,
configuration last when removing:

1. **Adding:** merge the table entry on its own. Until the stacks land, the
   entry is unused and every run warns about it by name.
2. Then merge the branch that tags the stacks. The warning stops.
3. **Removing:** merge the branch that untags the stacks first. The entry is now
   unused and warns.
4. Then merge the removal of the entry.

Doing it the other way round fails rather than warns, and not always as a
refusal: a branch whose stacks produce a matrix row for an environment the
default branch's table does not name is refused at detect under the `tf_vars`
layout, while
under `folder` or `workspace` nothing refuses it: the cell gets no credential
from the engine, and fails at `tofu init` only when the stack needs one the
runner does not have. The sequence applies to
any environment that needs an entry: every environment under the `tf_vars`
layout, and under
`workspace` or `folder` any environment naming an identity. An
environment needing no entry at all lands in one pull request.

The same order applies to a `workloads` entry: merge the workload into the list
before the branch that adds its `workload/<name>` tag, and remove it after the
branch that drops the last tag. A tag outside the list refuses at detect, and a
listed workload no stack tags warns, so this order passes through a warning and
never a refusal.

**An unused entry warns rather than refusing, and that is what makes the
sequence available.** Refusing both the missing entry and the unused one leaves
no order in which the two pull requests can land — every add and every remove
deadlocks. The refusal stays on the side that would otherwise run a cell with no
environment identity at all.

An entry name holding an uppercase letter refuses (§Refusals), so no entry can
differ from a tag only in case. Entry keys are matched exactly against the
tag-derived environment names, as resolution matches them, so a lowercase entry
no stack tags is unused and warns.

### What the diagnostics can and cannot see

The unused-entry warning, and its sibling naming a listed workload that no stack
in its environment tags, are computed over every stack's environment membership
on the sweep paths only: every drift sweep, `unlock`, and a bare
`shipmate apply`. The plan, post-merge and targeted-apply paths read every stack's
tags too, but build membership over a changed set or a workset, compute neither
warning, and stay silent.

**A `needs` predecessor is checked the same way.** It names an environment
rather than declaring one, and a predecessor matching no tag warns by name under
the same rule, on the same paths, naming what it therefore fails to do: it is fail-open,
and orders nothing. A predecessor needs no entry of its own, so it warns rather
than refuses. `apply_mode` and `review` sit on the entry itself, so a flag on a
misspelled entry is named by the unused-entry warning above. The charset refusal
catches only names no environment name could take; a plain misspelling reaches
these warnings instead.

**A typo'd table key therefore does not surface on the pull request that
introduces it.** It surfaces on the next drift sweep, `unlock` or bare
`shipmate apply`. Refusals are unaffected — they need only the environments
already in the matrix, so a tagged environment missing from the table still
refuses on every path.

## State backend

A stack that shipmate runs needs a remote backend. State kept on the runner or in
memory is lost, so an apply would report `applied` over infrastructure that no
state records.

Nothing declares the backend to shipmate. After `tofu init` succeeds, each plan,
apply and drift cell reads the `type` in the record init wrote,
`${TF_DATA_DIR:-.terraform}/terraform.tfstate` in the stack. It reads the record
inside `terramate run`, so a `TF_DATA_DIR` set in `run.env` applies.

| Init record | Result |
| --- | --- |
| `type` is an accepted type | passes |
| absent | refused: no backend block means the local backend |
| `type` is `local` or `inmem` | refused: the state is lost |
| any other `type` | refused: unknown to shipmate |
| unreadable, or a shape shipmate does not recognize | refused: shipmate cannot tell the backend |

Accepted types, matched exactly: `azurerm`, `consul`, `cos`, `gcs`, `http`,
`kubernetes`, `oss`, `pg`, `remote` and `s3`. shipmate is tested on `s3`,
`gcs` and `azurerm` only. `remote` works only with local execution, because remote execution
refuses a saved plan. A `cloud` block fails the init itself: OpenTofu refuses
`init -reconfigure`, which every cell runs, for it.

A refused cell plans and applies nothing. Its `Initialize the stack` step fails
with `<stack>: <reason>`, for example:
`<stack>: it configures no backend, so OpenTofu keeps its state on the runner, where it is lost. Configure a remote backend, such as s3, gcs or azurerm, or replace the stack's env/* tags with shipmate/local so shipmate does not run it. See CONTRACT.md §State backend.`

The held plan comment shows the text under the cell's line (§Plan comment). An
apply cell is `blocked: the stack's backend loses its state, is not one
shipmate supports or could not be read; see the job log`. A refusal over an
unreadable or unrecognized record names no remedy;
[`docs/troubleshooting.md`](docs/troubleshooting.md) §`it configures no backend`
has each reason.

Unlock cells and the post-merge `warm` job do not check the backend: neither
applies anything.

shipmate never handles a state file. The backend and its locking are the
consumer's configuration.

shipmate never reads `.terraform/environment`: the engine selects a
workspace through `TF_WORKSPACE` alone, and runs `tofu workspace select` only to
create a missing one (§Engine-owned tofu invocation).

**On the state key.** Where the consumer's backend derives a key per stack,
derive it from `terramate.stack.path.absolute` (as `docs/aws.md`,
`docs/gcp.md` and `docs/azure.md` do), which is unique by construction across the whole tree. A key built from
`${global.workload}/${terramate.stack.name}` is not: a stack's default name is
its directory's basename, so `accounts/sandbox/network` and
`stacks/prod/network` both name `network` and, when both carry the same
`workload/<name>` tag, render one key and share one state file.

## Cloud credentials (optional)

The engine is cloud-agnostic by default and ships no credential of its own. A
consumer opts in per environment, by naming an identity (`identities.<name>`) from
that environment's entry on the default branch (§Environment table). The table
chooses on every path: a reference in it is resolved from a repository or
organization variable (§Variable references), and no variable the table does
not reference can widen what it resolved. An identity names an AWS role, a
Google Cloud service account or an Azure client per path; this section says
"account" for each. The enforcing control is the trust policy on each role
(`docs/hardening.md` §7–9), the `roles/iam.workloadIdentityUser` binding on each
service account or the federated credential on each client: the table decides
which account a cell names, not who may use it.

With no account resolving — no identity named, no entry for the environment, or
no account for the path — the engine supplies no credential. A self-hosted
runner that has a cloud identity of its own still has it. Every cell-running job
on every path is wired the same way: each apply cell's `apply` job,
`unlock.yml`'s unlock job, `plan.yml`'s `plan` job and `drift.yml`'s `drift` job
each request `id-token: write` and run one `Configure cloud credentials` step
before the cell step. It runs `aws-actions/configure-aws-credentials` when an
AWS role resolves, and logs in to Google Cloud or Azure itself when a service
account or a client does. It reads the row's `cred`, which the detect resolved
from the identity's `apply` on the first two and its `plan` on the other two,
except that a shared environment (`split: false`) resolves `apply` on every
path. The `lock`, `entry`, `entry-beside` and `complete` jobs and each apply cell's `save` job
deliberately get no cloud credential.

### Google Cloud

The credentials step fails, and no cell step runs, unless Google accepts the whole
login. In order, it:

1. Refuses a runner whose own environment sets, non-empty, a variable that the
   Google Cloud provider or the `gcs` backend would use in place of the table's
   credential or that points them at another endpoint: `GOOGLE_CREDENTIALS`,
   `GOOGLE_CLOUD_KEYFILE_JSON`, `GCLOUD_KEYFILE_JSON`,
   `GOOGLE_OAUTH_ACCESS_TOKEN`, `GOOGLE_IMPERSONATE_SERVICE_ACCOUNT`,
   `GOOGLE_BACKEND_CREDENTIALS`, `GOOGLE_BACKEND_IMPERSONATE_SERVICE_ACCOUNT`,
   `GOOGLE_BACKEND_STORAGE_CUSTOM_ENDPOINT`, `GOOGLE_STORAGE_CUSTOM_ENDPOINT`,
   `STORAGE_EMULATOR_HOST` or `GOOGLE_BACKEND_UNIVERSE_DOMAIN`. One refusal names
   all that are set. Only a self-hosted runner can set one here.
2. Refuses a job with no token-request URL or token, naming `id-token: write`.
3. Requests a GitHub identity token for the audience
   `https://iam.googleapis.com/<provider>`, which is the provider's default.
   A provider that lists its own allowed audiences must include it.
4. Exchanges it at `sts.googleapis.com`. A refusal shows Google's message, the
   provider and the token's subject.
5. Requests an access token for the service account at
   `iamcredentials.googleapis.com`. A refusal shows Google's message and the
   service account. When Google answers 403 `PERMISSION_DENIED`, it also names the
   `principal://…/subject/<subject>` that needs
   `roles/iam.workloadIdentityUser` if the service account is the right one for the
   job. Never bind an apply account to an `<env>-plan` environment. A new binding can take
   minutes to work.
6. Writes a credential file with mode 0600 in a new directory under
   `$RUNNER_TEMP` and exports its path as `GOOGLE_APPLICATION_CREDENTIALS`.

Steps 3 to 5 try three times on a network error, HTTP 429 or HTTP 5xx, and follow
no redirect. Any other status, or a 200 without a token, fails at once.

The file is an external-account configuration. It holds no Google token and no
key. It holds the job's bearer for requesting GitHub identity tokens, with which
the provider and the `gcs` backend fetch and renew their own short-lived
tokens. Code that runs in the cell can read that bearer from its environment too.
The engine does not delete the file; the runner empties `$RUNNER_TEMP` at the
beginning and the end of each job, except for files it has no permission to delete.

### Azure

The credentials step fails, and no cell step runs, unless Azure accepts the whole
login. In order, it:

1. Refuses a runner whose own environment sets, non-empty,
   `AZURE_FEDERATED_TOKEN_FILE`, `AZURESUBSCRIPTION_SERVICE_CONNECTION_ID` or any
   name that starts with `ARM_`. One of them can replace the table's
   identity or change the backend's configuration. One refusal names all that are
   set. Other `AZURE_` names pass: GitHub's runner images set
   `AZURE_EXTENSION_DIR`.
2. Refuses a job with no token-request URL or token, naming `id-token: write`.
3. Requests a GitHub identity token for the audience `api://AzureADTokenExchange`.
4. Exchanges it at `login.microsoftonline.com`, in the identity's tenant, for an
   access token of the client. A refusal shows Azure's message, the client id and
   the token's subject. It also names the issuer, the subject and the audience a
   federated credential needs, if the client is the right one for the job, when no
   credential of the client matches the token's issuer (`AADSTS700211`), audience
   (`AADSTS700212`) or subject (`AADSTS700213`), or it has none (`AADSTS70025`).
   Never give an apply client the subject of an `<env>-plan` environment. The issuer is the
   token's own, because a GitHub Enterprise can have one of its own. A new
   credential can take minutes to work.
5. Exports six variables: `ARM_USE_OIDC=true`, `ARM_USE_AZUREAD=true`,
   `ARM_USE_CLI=false`, `ARM_TENANT_ID`, `ARM_SUBSCRIPTION_ID` and
   `ARM_CLIENT_ID`.

Steps 3 and 4 retry and fail as the requests of the Google Cloud login do, and
follow no redirect.

The step writes no file but the job's environment and exports no token. The
`azurerm` backend and provider request their own short-lived tokens with the job's
bearer for requesting GitHub identity tokens. Code that runs in the cell can read
that bearer from its environment too.

- **The step does not set `ARM_STORAGE_USE_AZUREAD`.** `ARM_USE_AZUREAD` makes the
  backend read state with the client's own roles instead of the storage account's
  key. The provider's own blob calls need `storage_use_azuread` in the stack's
  `provider` block.
- **A login that succeeds proves no role assignment**, and does not check the
  subscription. A missing role shows as a 403 at `tofu init` or later.
- **The login does not cover the stack's own configuration.**
  `terramate.config.run.env` or the stack's HCL can still set these names or
  another identity, as for the other two clouds. The federated credential is what
  limits which client the job can log in as.

### Which account a cell uses

On the apply path the engine passes through whatever account the environment
resolves, and nothing more: which one that is — and whether two environments'
roles live in different AWS accounts — is the consumer's configuration, not
something the engine resolves further or validates.

**An environment resolves the accounts of the identity its entry names, and nothing
else.** An identity is named once and picked up by every environment that
names it, so one edit to `identities.<name>` retargets all of them. The reach
is bounded and visible: only the entries carrying `identity: <name>`, and
`shipmate doctor`'s roles lines list every account each one resolves
(§Resolution). An environment with no entry, or naming no identity, resolves
none. The only bound on who may use a resolved account is its own trust-policy
claim condition (`docs/hardening.md` §7–9), its binding or its federated credential.

**The plan and drift paths run that same step, per-workload accounts included.** An
identity's `plan` is what a consumer sets for plan-time and drift-time cloud
access. A per-workload account is a map keyed by workload or, for an AWS role or
a Google service account only, a value with `{workload}`. The
engine runs the step on every cell path, so no consumer workflow file decides
whether a cell gets credentials; the environment table alone decides the account.

**A plan cell executes branch-authored Terramate/OpenTofu** — a provider or an
`external` data source runs at plan time — so whatever the identity's `plan`
names is used while running code from the branch under review. What *authorizes*
it is the role's trust policy, the service account's binding or the client's
federated credential, and nothing in the engine bounds it further: one
conditioned on `repo:<owner>/<repo>:environment:<env>-apply` refuses the
`<env>-plan` token, so the credentials step fails and the cell fails loudly
before `tofu init`. A repository-wide condition does not refuse it, and that
configuration hands apply credentials to a plan of any branch someone with push
access can push (fork pull requests are refused in `detect` before a cell
exists). `docs/hardening.md` §7–9 is the threat model.

It follows that the plan/apply split is the consumer's to configure and to
enforce: an identity's `plan` and `apply`, and a trust-policy claim condition on
each role, a binding to one subject on each service account or a federated
credential for one subject on each client. The engine verifies nothing about
what either account may do, or whether the two differ. See `docs/hardening.md`
§7–9 for the threat model this bounds.

The engine reads no `AWS_*` environment variable itself. The credentials step
exports an assumed role's short-lived session variables,
`GOOGLE_APPLICATION_CREDENTIALS` or the six `ARM_*` settings into the job, and
OpenTofu's provider consumes them. None is a `TF_VAR_*`, so they are excluded from
the apply-match fingerprint by construction — it hashes only non-empty
`TF_VAR_*` plus `TF_WORKSPACE` (see Apply-match fingerprint, below).

**Every job whose callee runs a cell must grant `id-token: write`, cloud
or not.** GitHub caps a called workflow's permissions at each `uses:` boundary,
so the consumer's `shipmate` job and each drift file's `drift` job grant it, and
so do `entry.yml`'s `plan`, `apply`, `auto` and `unlock` jobs;
its `comment`, `release` and `post-merge` jobs do not, because no job in engine
`comment-ops.yml`, `release.yml` or `post-merge.yml` requests it. This applies to a consumer that
uses no cloud credentials whatsoever: without the grant the run fails at
workflow-resolution time. The grant belongs on the calling
job and nowhere else — a job-level `permissions:` block replaces the
workflow-level default rather than intersecting it, so a top-level block that
omits `id-token` takes nothing away from a job that declares it.

**No calling job of a post-merge run or a drift sweep caps the cache mode.**
Their jobs save tool and provider entries, and a caller's `cache-mode: read` caps
every job it calls. So neither the consumer's `shipmate.yml`, on its `shipmate`
job or at its workflow level, nor `entry.yml`'s `post-merge` job, nor a drift
file declares `cache-mode: read`.

## Tag grammar

Two forms of the same concept exist, because Terramate does not permit `:`
in tag values:

- **Conceptual** form (used in documentation, discussion, and design):
  `env:<name>` and `workload:<name>`. For example, `env:staging` or
  `workload:api`.
- **On-disk** form (the literal tag value written into Terramate stack
  configuration): `env/<name>` and `workload/<name>`. For example, the stack
  configuration carries the tag `env/staging`, not `env:staging`.
- **Local** tag: `shipmate/local`, exact and case-sensitive, with no
  conceptual form. It marks a stack kept out of CI on purpose.

Everywhere this document or any other project document writes `env:<name>`
or `workload:<name>`, it is describing the concept; the literal value that
must appear in Terramate stack tag lists is the `env/<name>` /
`workload/<name>` form. A stack may carry several `env/*` tags at once (for
example, a shared stack tagged both `env/staging` and `env/production`)
when the same stack participates in more than one environment.
A stack carries at most one `workload/<name>` tag; a stack carrying two
is refused at detect when a run builds its cell. A stack the unlock queue
leaves out does not refuse the run, and every apply form builds cells only for
stacks with an apply check.

Terramate refuses an uppercase letter in a tag, so an environment name is
lowercase letters, digits, `-` and `_` — never uppercase. The `environments`
table's own keys and each `needs` item are held to that charset, to the
`-plan`/`-apply` suffix rule and to the reserved `shipmate-engine`, and an
uppercase name is refused rather than left to match nothing. An `env/<name>` tag
takes an environment-table name (lowercase letters, digits, `-`, `_`, no
`-plan`/`-apply` suffix, not `shipmate-engine`). A run whose scan includes
a stack carrying any other `env/*` tag refuses: plan and post-merge scan the changed
stacks; drift, a bare `shipmate apply`, an `auto` apply and `scripts/onboard`
the whole tree. A run whose scan includes a stack carrying both `shipmate/local`
and an `env/*` tag refuses too, naming every such stack:

```text
::error::stack 'stacks/lab' carries 'shipmate/local' and 'env/dev': a local stack carries no env/* tag. Remove 'shipmate/local' for shipmate to run the stack, or its env/* tags to keep it out of CI.
```

A targeted `shipmate apply` and `shipmate unlock` check only the environment
they act on, and never refuse a local stack's `env/*` tag.

A stack with no `env/*` tag is unmanaged: plan, post-merge, apply and drift skip it.
An unmanaged stack carrying `shipmate/local` is local: no notice, count, plan
comment line, lost-tag warning or `scripts/onboard` item below names or counts
it. Every other unmanaged stack is reported: plan, post-merge and drift print a
notice counting the ones they scanned (the changed set on plan and post-merge, the
whole tree on drift) and naming the first ten, then `, and M more`. A bare
`shipmate apply`, an `auto` apply, `shipmate unlock` and `scripts/onboard` print
it too, over the whole tree, and `scripts/onboard` also lists these stacks on its
`unmanaged stacks` checklist item. The plan comment names these stacks when a
pull request changes them, under its verdict. A `workload/*` tag on an unmanaged
stack is never checked. An `env/<name>` tag whose environment has no entry in
the environment table still refuses the run under `layout: tf_vars`. The
trade-off is accepted: a forgotten tag on a new stack is a notice and a line in
the plan comment, not a refusal, and the gate goes green over a stack that plans
nothing. When a pull request removes a stack's last `env/*` tag, plan detect
also writes a `::warning::` naming it, because the same green gate then hides a
live stack's unapplied change; a stack the same pull request tags
`shipmate/local` draws none. A pull request removing one `env/*` tag from a
stack that keeps another gets a `::warning::` and a plan comment line naming
each `<stack> / <env>` pair, for the same reason. A post-merge run refuses
with `post-merge refused:` when its merged pull request holds an open apply
check for a stack and environment the merge no longer pairs: the stack, changed
by that pull request, lost that `env/*` tag (or every one) after the pull
request was planned, so no cell carries its reviewed change. The refusal also
names every other cell the merge left unapplied, as `<stack> / <env>`. A new
pull request that retags each stranded stack and changes every other named
stack plans the current default branch; apply its cells before merging it.
After a deliberate untag, the stranded change is applied by hand instead, and
the pull request still changes every named stack, or is not needed when none
is named. Re-running the post-merge run reads the apply checks again and
refuses while any named cell stays unapplied
([`docs/troubleshooting.md`](docs/troubleshooting.md) §A post-merge run refused
an apply check on a stack that lost its env tag). An open check of a stack that
no longer exists at the merge commit, deleted on the default branch after
planning, is named by the not-applied refusal, whose remedy releases its lock
by hand once the stack's state reflects what the merge meant
([`docs/troubleshooting.md`](docs/troubleshooting.md) §post-merge refused: not
applied before this merge).

**A drift sweep's `tags` query narrows what the sweep plans, never what it
scans.** Engine `drift.yml` takes it as an input, one literal query per drift
workflow file:

- `,` separates OR clauses and `:` separates the terms of one clause, which
  must all match, so `:` binds tighter. Terramate forbids `:` inside a tag, so a
  `:` in a query is always the operator.
- A term is a tag in its on-disk form, stripped of surrounding whitespace and
  matched exactly. A cell matches against its stack's tags minus every `env/*`
  tag other than its own, so a stack tagged for two environments matches a
  one-environment query in that environment's cell alone.
- An empty term refuses the run. A clause matching no cell, such as one naming
  a tag no stack carries, matches nothing on its own; one notice names every
  such clause and the terms no stack carries. A query matching no cell is an
  empty sweep with a notice, not a refusal.
- A query on any run but a drift sweep refuses: on a plan run it would drop
  changed stacks, and a dropped stack gets no apply check while
  `shipmate / gate` greens.

The repo-wide checks run over the full tree every sweep scans, before the query
applies: slug collisions, two `workload/*` tags on one stack,
`tf_vars`-layout coverage of every tagged environment, and the unused-entry
warnings. The 256-cell matrix limit counts the cells the query keeps.

Three checks run per selected cell, after the query, so a cell it drops escapes
them: resolving the cell from the environment table, the refusal of a cell
that would bind no GitHub Environment, and the refusal of a
`workload/*` tag its environment's `workloads` list does not name.

### Taking a stack out of CI

To keep a stack out for good, remove every `env/*` tag from it and add
`shipmate/local` in the same pull request. No plan comment, notice or warning
names it, and merging applies nothing for it. That pull request's head plans
no cell for the stack, so its own post-merge run reads no apply check for it. Another
pull request that planned the stack under its `env/*` tag before the move
merged holds an apply check on it; when that check is still open, that pull
request's post-merge run refuses (§Tag grammar).

To take a stack out for a while:

1. Remove every `env/*` tag from the stack in a pull request. Its plan comment
   names the stack as unmanaged, its plan run warns that the stack lost its last
   `env/*` tag, and merging applies nothing for it.
2. Work on the stack by hand.
3. Retag the stack in a later pull request to bring it back, or delete it.

Removing one environment's tag from a stack that keeps others takes only that
pair out; its plan comment and its plan run's warning name the `<stack> / <env>`
pair.

Every plan's `detect` still runs three commands over the whole repository,
unmanaged stacks included, local ones too, in its `hcl-check` step:

- `terramate fmt --check` refuses an unformatted file.
- `terramate generate --detailed-exit-code` refuses stale generated code.
- `terramate run --dry-run`, only when `generate` passes, executes nothing and
  refuses a file `terramate run` calls outdated although `generate` calls the
  tree current: a hand-written file named like a `generate_hcl` block that does
  not apply to that stack, because its `condition` is false or its `stack_filter`
  excludes the stack.

Keep an unmanaged stack formatted, its generated code current and its
hand-written files clear of those names, or every plan's `detect` fails, naming
the files. A dry run that fails for another reason passes: the step prints a
notice that it cannot tell whether a file is outdated, and the output is in its log.

An open drift pull request that lists the stack drops it on a later sweep
([`docs/drift.md`](docs/drift.md) §"What a sweep does").

A stack that exists once, such as one in a management account, is a
single-stack environment, not an unmanaged stack: give it an environment of its
own ([`docs/aws.md`](docs/aws.md) §The environment table).

## Comment-ops

`shipmate <verb> [env]` in a PR comment drives shipmate's
comment-based commands. The grammar is strict and anchored — the whole
comment line must match one regex, and the parsed values are never
interpolated into a shell. A comment authored by a bot account (any login
ending `[bot]`) is ignored outright before parsing — a loop guard, since
shipmate's own comments (help output, apply results, the doctor report) can
themselves contain text that matches the command grammar. The engine's `ops`
job starts only for a pull-request comment whose author is not a bot and whose
body contains `shipmate` in any case; every other comment starts no runner.

| verb | args | authorization |
|---|---|---|
| `shipmate apply [env]` | optional env | apply requirements, below |
| `shipmate doctor` | none | write access (below); read-only |
| `shipmate help` | none | none — read-only, open to any commenter |
| `shipmate plan` | none | write access (below); changes no infrastructure |
| `shipmate unlock <env> [--evict]` | required env | write access and same repository, plus the `<env>-apply` environment — no review policy, no mergeable check, no draft check, no reviewed plan (below); with `--evict`, write access alone |

`shipmate unlock <env> --evict` is its own route, `evict`, answered inside the
comment-handling run and never dispatched. It deletes each cell lock in `<env>`
that another pull request (or an unknown holder) holds on a stack whose
App-authored `shipmate / apply / <env> / <stack>` check on this pull request's head is
pending: its newest run is not completed `success` or `neutral` (no change), so
a failed or cancelled cell counts and an applied one does not. It comments once
on each holder's pull request, `` 🔓 <cells> released by
@`<login>` from #<pr>; re-plan before applying them. `` (each cell as
`` `<env>` / `<stack>` ``), and replies naming the evicted cells, or that there
was none. A lock whose delete is refused does not stop the others: the
holders of the deleted ones are still told. A refused delete or a notice that
cannot be posted turns the reply into `🔴 failed:`, naming the cells not
released and the holders not told, and fails the run.

Before any delete, it reads each holder's pull request once and walks its
base branches. A holder is stacked on a pull request when it is open and a
chain of pull requests leads from its base branch to that pull request's head
branch, at any depth; an unknown holder never is, and neither is a closed or
merged one. Nothing is stacked on a pull request whose head branch is the
default branch: no holder is read for stacking there, so none refuses as
stacked or unread (the live-run check below still reads each one). A path of
the walk ends at the default branch or at a branch already reached, and the
refusal names a shortest chain. The walk is cut short, and cannot tell, when a
read fails or answers malformed or when the holder needs more than 20 listing
pages; a page an earlier holder already read still counts against each holder
that reads it.

Three limits are accepted:

- A merged pull request from a branch on the path into this pull request's head
  branch, such as an old sync merge, also makes the holders based on that branch
  stacked: eviction then refuses and names the chain, which fails closed.
- A closed, unmerged pull request is not followed, so a holder whose only link
  to this pull request is closed and unmerged reads not stacked.
- A branch whose pull request history needs more than 20 listing pages runs any
  walk through it out of pages, however short the chain: eviction refuses until
  the holder is retargeted to the default branch, merges or closes.

Evicting a stacked holder and then applying this pull request would overwrite
what the holder applied, so any stacked holder refuses the whole command and
nothing is released. The reply is ``🔴 refused: no cell lock in `<env>` was
released.`` with the refusal fenced, one sentence pair per stacked holder,
lowest first: `#<h> is stacked on this pull request through #<b>, #<c> and
holds <n> of its cell(s) in <env>; applying this pull request after evicting it
would overwrite what it applied. Retarget #<h> to <default branch> and merge it
first, or close it, which releases its locks.` The chain lists the pull
requests between the two from this pull request outward (for #D on #C on #B on
this one, ``  through #B, #C ``) and is absent for a holder based on this pull
request's head branch. Retargeting the holder alone is enough: it carries the
commits of its chain. After them, in the same refusal, comes one sentence per
holder whose walk needs more than 20 pages, lowest first: `could not tell
whether #<h> is stacked on this pull request: its chain of base branches needs
more than 20 pages of pull requests. Commenting again refuses the same way:
retarget #<h> to <default branch>, or wait until it merges or closes, after
which the eviction is not blocked by it.` Then one sentence per holder whose read fails or answers
malformed, lowest first: `could not tell whether #<h> is stacked on this pull
request: <cause>`. One refusal names every such holder, so nothing is released.
The run log names each of them; the reply carries the refusal on one line of at
most 4,000 characters, and when the sentences would pass that, it keeps the
leading whole sentences that fit and ends `and <n> more holder(s); the run log
names every one`. When not even the first sentence fits beside that ending, the
reply keeps the first sentence cut to fit and ending `...`, then the ending (`the
run log has it in full` when it is the only sentence). With a stacked holder, a walk out
of pages or an open holder of a drift pull request's cells (below), the reply is the
`🔴 refused:` one above; with only failed reads, it
is ``🔴 failed: could not evict the cell locks in `<env>`. This run's log has
the error; comment again.`` An empty head branch or
default branch refuses the same way before any read.

On a drift pull request (§Drift pull requests), every holder whose pull request is
open refuses the command, stacked or not: the drift pull request re-applies the
default branch, so applying it would roll back what the holder applied. Here the
branch name alone decides, so a commit pushed to the branch changes nothing. A stacked
holder keeps its sentence pair. Each other open holder gets, after them, lowest
first: `#<h> is open and holds <n> of this drift pull request's cell(s) in <env>;
applying after evicting it would roll back what it applied. Wait until #<h> merges
or closes.` A holder whose state cannot be read refuses with `the state of pull
request #<h> could not be read (<cause>)`. The other two sentences above do not
apply: a merged or closed holder's lock is evicted whatever its walk answered.

With no blocking holder and every holder read, while any known holder remains,
it then refuses, releasing nothing, while a run of `shipmate.yml` (the file
every comment dispatch targets, whatever workflow the comment ran in) is live
for a holder: a live `apply` or `auto` run titled for the holder, whoever
dispatched it, which may still apply its cells; or a live `workflow_dispatch`
run whose title does not parse, since it may be the holder's. A listed run
whose status is not `completed` counts as live; `workflow_dispatch` runs are
read with one listing of those created in the last 15 minutes, whatever their
status, then one of the older ones per live status (`requested`, `pending`,
`queued`, `waiting`, `in_progress`). A listing that fails or answers malformed, or a runs
listing past ten pages, refuses too: 1,000 or more dispatched runs in the last
15 minutes, ended ones included, do that. The refusal collects every cause found under ``no cell
lock in <env> was released: a holder's run may still apply, or the check could
not tell. Wait for each run below to end, then comment again.``:
``#<h> has a live `<verb>` run: <url>``, `a live run whose title is not a
shipmate title may be a holder's: <url>` or
`could not list the live runs of shipmate.yml`, fenced in the `🔴 failed:` reply above, joined by spaces. Past 4,000 characters the reply keeps the
header and the lines that fit and ends `and <n> more line(s); the run log names
every one`. A run title carries no
environment, so a holder's live apply run in any environment refuses the
eviction in every environment.

The check is a point in time, not a hold. A run dispatched in the last few
seconds may not be listed yet, a run older than 15 minutes that changes status
between the per-status listings other than forward from `requested` towards
`in_progress` can be missed (one going back to `queued` between two jobs, or
entering or leaving `waiting` at an environment rule), such an older run can be
skipped when another run leaves the listed status between two page reads of
one listing (the rest shift to an earlier page), and a holder can
start a run right after it. A run dispatched after the lock read re-enters its
lock under a new commit, so that lock's delete misses and it stays held. Locks
of an unknown holder are evicted with no runs listing: an unknown holder has no
pull request to match a run against. §Cell locks has the store and the rest of
the lock's lifecycle.

`plan`, `doctor`, `apply`, `unlock` and `unlock --evict` require the commenter's
write access (the "write access" apply requirement below defines it), read and decided once
per comment before any step that mints a token, reads the pull request or
dispatches. A refused
commenter gets one `🔴 refused:` reply naming the verb and the permission read,
or saying the permission could not be read. `help` answers anyone.

**Reactions and the comment claim.** Two reactions on the command comment say
how far a command got:

- 👀 (`eyes`): shipmate accepted the command. Comment-ops writes it with its
  job token: on `help` at once, on `doctor` and `unlock --evict` once the
  commenter's permission allows them, and on `plan`, `apply` and `unlock` once
  the command is authorized, right before the dispatch. A refused command gets
  none.
- 🚀 (`rocket`): a run claimed the command. On `plan` and `apply` the shipmate
  App writes it from `plan.yml`'s `claim` job or the claim step of
  `apply-run.yml`'s `review` job, and it decides whether a plan run does any
  work, and whether an apply run locks, applies and posts its result comment or
  outcome reply (below). On `unlock`, `unlock.yml`'s `guard` writes it with the
  job token, so it shows as `github-actions[bot]`'s, after its actor check and
  only for a `comment_id` that is a comment id; it is display only and gates
  nothing, since a second `unlock` finds no lock.

A 👀 that cannot be posted is ignored; an `unlock` 🚀 that cannot be posted
warns.

A dispatch from a comment carries the comment's id as `comment_id`, and a
commented `plan` or `apply` run claims its comment. An autoplan, a
comment-less plan (a plan run's replan of a moved head, the post-merge run's re-plan of
open pull requests, the drift `report` job's re-plan of a drift pull request)
and an `auto` run carry no comment: the claim is skipped and
the run proceeds. `apply.yml` refuses a run without `auto` that carries no
`comment_id`, on any event. The claim posts the App's 🚀 on the comment once,
never retried, and one run of a comment does the work:

- The first run to claim it owns the comment and proceeds.
- A later run of the comment finds it taken. A plan run does nothing and writes
  nothing on the pull request; an apply run applies nothing and posts no result
  comment or outcome reply, though its ungated jobs run: `detect`, which needs
  no job, and `queue`, beside `run`, run whatever the claim reads, so `queue`
  can still cancel stale runs and post a queue reply; `waiters` runs after a
  successful `review`, a taken claim included ("One apply run per pull
  request"). Its job summary
  says another run owns the comment.
- A failed claim (the reaction POST fails, or GitHub's answer is neither a new
  reaction nor an existing one; on a "Re-run all jobs" of a plan run, also a
  failure to list an earlier attempt's jobs): the job fails, the run plans or applies
  nothing, and it replies ``🔴 failed: could not claim this command for its run, so the
  command was not started. Comment it again.``. A reply that cannot be posted
  is a warning.
- A `comment_id` that is not a comment id, a `pr_number` that is not a pull
  request number, or a run whose `actor` is not the App's `<slug>[bot]`: the
  job fails before any POST and replies nothing, because only the App
  dispatches a commented run.
- A missing App key or a failed token mint fails the job with no reply, since
  there is no token to post one. The comment shows 👀 alone and the run is red.

An apply run claims in `review`, after its call joined
`shipmate-apply-<pr_number>` and waited its turn there (§Comment-ops, "One
apply run per pull request"). So the 🚀 appears once a runner takes
`review`, not when the run is dispatched or starts, and the comment belongs to the first run of it to reach
`review`: a run cancelled while it waits never claimed it, and a later dispatch
of the same comment can own it. A run that loses the claim, or whose claim
refuses its actor, has still waited in the group, and holds it while `detect`
runs before it ends having applied nothing. An apply whose `review` runner is
lost after the claim, or that is cancelled after the claim reacted and before
`review` recorded it, gets no reply (§Outcome reply); its comment keeps its
🚀. Comment the same command again.

Re-runs follow from the claim's recorded result. For a plan
run, "Re-run failed jobs" keeps a finished claim's result: an owned run stays
owned and a taken one stays taken. For an apply run, it keeps a successful
`review` and its claim's result, so any cell job it re-runs refuses as a run
attempt above 1, and no `save` job of a re-run attempt posts the result
comment: `summary` posts it unless an earlier attempt's `save` did (§Apply
result comment). It re-runs a failed
`review` whole: after a claim that reacted, the claim reads taken, so the attempt applies nothing, ends without a
reply, and the comment shows only its 🚀; comment the same command again. "Re-run all
jobs" claims again, and GitHub deletes the earlier attempts'
artifacts. For a plan run, when `facts` ran in an earlier attempt (`success`, `failure` or `timed_out`),
this run owned the comment, so it owns it again and plans again. Any other
conclusion of `facts`, such as skipped or cancelled, or no `facts` job, means
the comment is taken, and the re-run does nothing; comment again. For an apply run, "Re-run
all jobs" applies nothing and posts no result comment or outcome reply unless
no earlier attempt reacted: its claim failed
before reacting (below), or the run was cancelled before `review` claimed.
Re-running a run whose claim failed claims again; when the failed attempt wrote
no reaction the run starts, so comment the command again or
re-run that run, not both. A re-run of an apply run applies no cell either way
(§Apply check lifecycle, "Re-runs").

Every dispatching verb dispatches the same file,
`.github/workflows/shipmate.yml`, and the `verb` input in the dispatch body
selects `entry.yml`'s job: `plan` → its `plan` job, `apply` → its `apply` job, `unlock` → its `unlock`
job. A fourth verb, `auto` → its `auto` job, is sent only by a plan run (its `publish`,
`summary` or `defer-auto` job) through `actions/auto-dispatch` after an autoplan
(§`apply_mode: auto`); no comment sends it, and
`actions/dispatch` refuses it. That file carries four triggers; `workflow_dispatch` is the one a
commented verb reaches, and the other three (`pull_request_target`,
`issue_comment`, `push`) fire from their own events. `doctor`, `help` and
`unlock --evict` dispatch nothing: each is answered inside the comment-ops run itself. A
repository with no `.github/workflows/shipmate.yml`, or one that declares no
`workflow_dispatch` trigger or not the inputs a verb's dispatch sends, fails at
dispatch time on that comment-handling run — for every verb alike, since they share the file. That
run is not visible from the pull request, so the refusal of an unwired verb or
an unknown one, a failure building the request or creating the temporary file
for gh's error output, and a failed dispatch each try to post a reply there
whose footer links the run. The run holds the error; a reply never carries the
API's answer. A reply that cannot be posted is a warning on the
comment-handling run, and the step keeps its own status.

A dispatch that fails transiently (a 5xx, a refused, reset or timed-out
connection, a truncated body) may have started a run, since GitHub can start
one and still answer 502, so it gets up to two more attempts. Before each retry
`scripts/dispatch-body` lists `shipmate.yml`'s runs; what stops the retry
depends on the dispatch. An attempt whose `gh` call did not answer within 120 s
is never sent again; a comment's dispatch and a comment-less `plan` have their
run looked for the same way at once:

- A comment's dispatch and a comment-less `plan` stop at a `workflow_dispatch`
  run whose `actor` is the App's `<slug>[bot]` and whose title (§Check names)
  is this dispatch's: this verb and comment id, with this pull request, or for
  `unlock` no pull request and this ref. A comment-less plan's title carries no
  comment id and is shared by every comment-less plan of the pull request, so
  its run must also be created at or after five seconds before the first
  attempt, and two of a plan run's replan of a moved head, the post-merge run's re-plan
  and the drift `report` job's re-plan landing in one window stop each other's
  retries; either plans the head.
  Without the App's slug no run can be told to be this dispatch's, so the
  dispatch is refused before it is sent.
- An `auto` dispatch stops when any `workflow_dispatch` run was created at or
  after five seconds before its first attempt, whatever its title, since nothing
  marks such a run as this dispatch's. A concurrent dispatch of another command
  landing in that window stops the retry too; a wrong stop costs a comment, a
  wrong retry a double start. A timed-out `auto` dispatch looks for no run and
  ends undetermined: its window reaches back to five seconds before the first
  attempt, more than the whole 120 s, so another dispatch's run would read as
  its own.

A failed comment dispatch posts one of three replies:

- ``🔴 failed: the command was authorized, but dispatching its workflow failed,
  so no run started. The error is in this run's log.`` when it failed before the
  first attempt, or the first attempt failed with a failure that is not
  transient (a 4xx, the refusals of an unwired file included). The step fails.
  When gh's answer shows a `shipmate.yml` older than the engine, a remedy
  replaces `The error is in this run's log.`: for `Unexpected inputs provided`,
  ``This repository's .github/workflows/shipmate.yml does not declare every
  input this engine's dispatch sends, so it is older than the engine pin. Write
  the published file over it with
  `python <engine>/scripts/repin <consumer> <tag> --write-fence`.``; for an HTTP 404 or a missing `workflow_dispatch`
  trigger, ``This repository has no .github/workflows/shipmate.yml, or that
  file declares no workflow_dispatch trigger. docs/getting-started.md publishes
  it; re-pinning cannot create it.``. The remedy is also an `::error::` line in
  the comment-handling run's log.
- ``⚪ the dispatch answered with an error, but this command's run is listed in
  the Actions tab, so it was not dispatched again.`` when the listing found
  this command's run. The step warns and passes.
- ``🔴 failed: the command was authorized, but dispatching its workflow failed
  with a server or network error, so a run may have started. Check the Actions
  tab before commenting again; the error is in this run's log.`` when the
  attempts ended on transient failures, a later attempt failed after a
  transient one, an attempt timed out and the listing found no run of this
  command, or the listing failed or was malformed. A timed-out dispatch is
  never sent again: GitHub may have accepted it. The step fails. After
  a failed listing, the last failure `dispatch-body` prints is the listing's;
  the dispatch's own failures are in the retry notices above it.

The look for the run is a point in time: a run that landed but is not yet
listed, or a runner clock ahead of GitHub's by more than five seconds, can hide
it, so a failed attempt is retried and the command can start twice; a
timed-out one gets the `🔴 failed:` reply above instead.

A double-started `plan` or `apply` of one comment does no harm: the second run
reads the claim as taken and plans or applies nothing. A double-started `auto` run still
starts, waits in `shipmate-apply-<pr_number>` until the first ends ("One apply
run per pull request") and posts its own result comment. Its `detect` finds
the checks the first run applied completed, so it applies none of them, and it
never applies a cell whose apply check an earlier apply run wrote as not
applied, or released and never applied: it holds the cell
(§`apply_mode: auto`, Attempted cells), and `shipmate apply` retries it. A
cell whose newest apply check a dispatched plan wrote refuses the `auto` run
(§`apply_mode: auto`, Provenance). A cell the first run may have applied
with its state not confirmed refuses it too: its apply check is held
(§Apply check lifecycle, In-progress checks);
`docs/troubleshooting.md` §`The apply step ran and its state is not confirmed` is
the recovery. A double replan costs one extra
plan run and one minimized comment, and a double `unlock` finds no lock and
exits green.

A dispatch that started a `plan` or `apply` run posts no reply: 👀 marks the
command accepted and the run's 🚀 marks it claimed, and the run
answers on the pull request itself, with its plan comment or apply result
comment, or, in the cases §Outcome reply lists, with the outcome reply.
A dispatch that started an `unlock` run then tries to post the started-run
reply, a `⚪` notice:

- With a usable run id it reads `started [the unlock run](<url>)`, linking the
  run it started by a URL the engine builds from the `workflow_run_id` the API
  returns (accepted only as 1 to 20 digits, never the API's `html_url`).
- Without one it reads `started the unlock run; it is listed in this
  repository's Actions tab` and links no started run.
- It may not be posted at all: the run has already started, so a reply that
  fails is a warning on the comment-handling run, not a failure, and the pull
  request gets nothing.

Nothing minimizes or edits the started-run reply. It says only that the run
started; the unlock run then posts its own result reply, saying what it
released (the unlock result reply, below).

Every reply comment-ops posts (a refusal or failure in place of running a
command, or a notice posted alongside the dispatch it reports) has one shape: the
header `### shipmate <verb>` (with `<env>` when the command named one, and
`### shipmate` alone when the comment did not parse or named no known verb), a
blank line, one verdict line, a blank line, and a footer linking the
comment-handling run that posted the reply, never the run a dispatch started.
A refusal or a failure asks the commenter to act, so its
footer carries the help hint:

``[comment run](<run url>). Comment `shipmate help` for the available commands.``

A notice's footer is `[comment run](<run url>)` alone. A reply posted by a
dispatched run has the same shape, but its footer links that run and names it:

- `[plan run]` or `[apply run]`: the claim's not-started reply and the outcome
  reply;
- `[plan run]`: the auto apply replies an autoplan's `publish` or `summary` posts;
- `[apply run]`: the apply queue's notice;
- `[unlock run]`: the unlock result reply.

The verdict line is `🔴 refused: <reason>` when the engine decided not to run
the command (grammar, authorization, an unresolvable `.github/shipmate-config.yml`),
`🔴 failed: <reason>` when it could not (an App token mint, a workflow
dispatch, an errored read or decision of the commenter's permission), and
`⚪ <text>` for a notice, the unlock dispatch's started-run reply and a
dispatch that may have started a run included.

`shipmate plan` plans the pull request's changed stacks, or a drift pull request's
listed cells (§Drift pull requests), on demand, authoring
what a push-triggered plan authors: the plan comment, the per-cell plan
checks, the plan artifacts an apply consumes, and `shipmate / gate` (§Plan
comment; a dispatched run's cell checks reach the pull request head as
App-authored mirrors, described with the App identities below). It differs in
two ways: a run that plans no cell still posts its plan comment, whose verdict is
`⚪ nothing planned` when no cell is behind the base and a `⏪ nothing planned`
verdict otherwise (§Plan comment, Verdict line), and a run that ends without writing its plan comment, and was neither
cancelled nor superseded, posts the outcome reply (§Outcome reply).
It takes no arguments — there is one plan of record per head commit, and a
run holding a single environment's artifacts would leave every other
environment's workset empty at the next apply, so an env alongside it is
rejected. Unlike autoplan it plans a draft pull request —
a plan a draft can hold but not apply, since the apply requirements below
refuse a draft.
Re-issuing it re-plans rather than reporting the existing plan current: the new
run's plan replaces the plan of record for the current head, and doing so is
safe because a plan changes nothing but shipmate's own comment, checks and
artifacts. A commenter without write access is refused as above and nothing
is dispatched; the plan route mints no App token of its own. A pull request
whose head is in another repository is refused in its own words and likewise
not dispatched: the run's own fork refusal (§Post-plan topology) lands on
checks attached to the dispatch ref, where the pull request cannot see it. That
is a message, not a layer — it reads the same head repository that guard reads,
and a head it cannot read is dispatched, leaving the refusal where it is
enforced.

A verb documented as taking no arguments (`doctor`, `help`, `plan`) rejects an
env given alongside it with an explicit "takes no arguments" error rather than
silently ignoring the extra token. An unknown verb's error points the commenter at
`shipmate help`, and so does every other refusal of a line that does not match
the grammar: for `apply` or `unlock`, the reply names a token after the env
("unexpected `<token>` after the environment") or an env outside lowercase
letters, digits, `-` and `_`, starting with a letter or digit ("environment
`<token>` is not ..."); any other shape (a capitalized verb, a double space)
gets "malformed: expected `shipmate <verb> [env]`". The reply quotes the
commenter's token, an unknown verb included, only inside a code span, and only
when it is non-empty, at most 40 characters and free of backticks; otherwise it
says "an unexpected token", "the environment name" or "an unknown verb". The reply to a refused line names no environment in its
header, and names its verb only when the verb is known and the line fits the
grammar (`### shipmate help` for `shipmate help foo`).
`shipmate help` posts the list of verbs as a fresh comment every time, marked
with the HTML comment `<!-- shipmate:help -->`, which nothing reads back. The list sits under the header
`### shipmate help`, carries no verdict line (it examines nothing), and ends with
`[comment run](<run url>)` alone, without the help hint.

`shipmate doctor` posts a consolidated report — a new comment each run,
identified by the HTML marker `<!-- shipmate:doctor -->` (distinct from the plan
comment's `<!-- shipmate:summary -->`) and posted through
`scripts/upsert-comment --new`, which then minimizes the App's earlier visible
reports as outdated, as §Plan comment describes for the plan comment. It opens with the header `### shipmate doctor` and a verdict line
counting errors (🔴, harvested failure annotations), warnings (🟠) and notices
(⚪), zero counts omitted, plus `harvest incomplete` (⚪) when the harvest failed
or is still pending; the line takes the worst circle, reads `🟢 no problems found`
when there is nothing to count, and ends
`at [<sha7>](<commit url>) in [run #<n>](<run url>)`, linking the commit examined
and this run (`at an unknown commit in [run #<n>](<run url>)` when the commit
is not a 40-character lowercase hex SHA). Each finding and harvested annotation
carries the same circles. Under any verdict but 🟢 the report ends with the help
hint ``Comment `shipmate help` for the available commands.``; a 🟢 report has
no footer. It combines fourteen live settings probes, listed in
`docs/troubleshooting.md` §shipmate doctor with their scopes and degrade paths,
and a harvest of the warning and failure annotations GitHub already recorded on
this commit's workflow runs (shipmate's own and any other Actions workflow run
on that commit; third-party-app-authored check runs are excluded).
Only thirteen of the fourteen probes can produce a finding from the plan path's own
`annotate`-mode invocation: the App-permission-drift probe reports only on a
full-manifest permission-set mint, which only `shipmate doctor` attempts. An
empty harvest is
reported as an all-clear only when the harvest both completed and had nothing
left to wait for: if any of the commit's relevant check runs had not finished
when the report was rendered, it says so and asks for the command again once
they have, and if the harvest itself could not be read in full it says that
too — the two are separate statements, since a run that has not finished has
recorded nothing yet while a run that could not be read may have recorded
plenty.

The plan comment carries no doctor findings; the plan body carries only their
count (see §Plan comment). Instead,
`actions/plan-doctor` runs `scripts/doctor` on every plan run and emits its
findings as workflow-command annotations, verbatim, a second time when `publish`
stopped after it ran doctor (§Post-plan topology):

- `::warning title=shipmate doctor::<text>` for a misconfiguration,
- `::notice title=shipmate doctor::<text>` for an informational finding.

`shipmate doctor`'s harvest skips annotations titled `shipmate doctor`, so it
never re-reports a finding the live probes already re-state fresh against
current settings. `shipmate doctor` is entirely
read-only: it dispatches nothing and changes no setting, and writes nothing
but its own report comment, a copy of its report in the job summary
and the 👀 reaction on the triggering comment (§Comment-ops, "Reactions and
the comment claim"), a `🔴 failed:` reply when it
cannot mint an App token or when reading or deciding the commenter's permission
errors, a `🔴 refused:` reply when the commenter may not have
the report (below), and untitled `::warning::` annotations on its own degrade
paths, which `docs/troubleshooting.md` §shipmate doctor lists. `shipmate doctor`
never affects `shipmate / gate`.

Because the report enumerates the guardrails a repository is *missing* — a
default branch no ruleset gates, an apply environment with no approval rule, an App
installation short of the manifest's permissions — the `doctor` route requires
the commenter's write access (above). A refused commenter gets the refusal
reply and nothing else happens — no App token is minted, no probe runs, no
report is composed. `shipmate help` is not gated — it renders the verb list
and discloses nothing about the repository. The report is an ordinary pull
request comment, so once someone with write access asks for it, everyone who
can read the pull request can read it. `app/manifest.json` declares
`"public": false` for a related reason: the App is registered per organization
and intended for repositories the installing organization controls.

The env is optional for `apply`. A targeted `shipmate apply <env>` applies one
environment; a bare `shipmate apply` applies every environment that has a
reviewed plan for the current PR head, in `needs` env-levels (see Env
apply order, below), except environments whose entry holds `apply_mode: targeted`
in `.github/shipmate-config.yml` and environments held for review (below). In both
forms a cell that runs after a pending cell not applying in that run waits and
stays pending (see Env apply order). `targeted`
environments (typically production) must always be named: their
`shipmate / apply / <env> / <stack>` checks stay pending under a bare apply — so
`shipmate / gate` keeps gating the merge — until someone runs
`shipmate apply <env>` for them. An entry without `apply_mode`, or with
`apply_mode: bare` or `auto`, is part of a bare apply. Any value but
`targeted`, `bare` or `auto` fails loud, `Targeted` and `true` included: read as `bare`, it would put the
environment on a bare apply. An `auto` environment also applies without a
comment, after its autoplan (§`apply_mode: auto`).

`apply_mode` constrains the bare `shipmate apply` only. Nothing applies after a
merge: a `targeted` environment's cells apply before it, with `shipmate
apply <env>`, or the post-merge run refuses them as not applied (§Apply check
lifecycle, After a merge).

A parsed `shipmate apply <env>` command is authorized only when it satisfies
apply requirements — named, Atlantis-style, checked in order, each with
its own actionable rejection reason:

- **write access**: the commenter's permission on the repository is `write` or
  `admin`, read from GitHub's repository permission for the commenter at comment
  time. GitHub reports the `maintain` role as `write` and `triage` as `read`,
  and a custom role as the base role it extends, so a maintainer can apply and
  a triager cannot. `read` and `none` are refused, and so are any other value
  and a permission that could not be read. Every account can read a public
  repository, so there a commenter who is not a collaborator has `read` and is
  refused;
- **same repository**: the pull request's head branch is in this repository.
  A fork's head, or one whose repository was deleted, is refused: shipmate
  applies and unlocks only branches of this repository;
- **not a draft**: the pull request is not a draft. `shipmate plan` plans a
  draft on request, so a draft head can carry apply checks with plan runs on
  them; a draft says the change is not ready for review, and applying it is
  what that must not permit. Keyed on the pull request's `draft` flag, not on
  `mergeable_state` — that field has one slot and reports `dirty` for a draft
  with conflicts;
- **mergeable**: the pull request is mergeable;
- **reviewed**: the pull request satisfies the branch ruleset's review policy
  — GitHub's `reviewDecision` is `APPROVED`, or is null (no rule requires a
  review, or the only review rule is code-owner review and no changed file has an
  owner; normalized to the explicit `NONE` sentinel in transit). The
  ruleset (required approving reviews, CODEOWNERS, last-push approval) is the
  single source of review policy; shipmate imposes none of its own. A ruleset
  requiring zero approvals reports no decision even when an approval exists,
  but a `CHANGES_REQUESTED` review still blocks. `REVIEW_REQUIRED` and
  `CHANGES_REQUESTED` do not satisfy it; a bare comment names no environment and
  passes `REVIEW_REQUIRED` when any entry holds `review: false`, and the apply
  run then holds the environments that do not. Any other value — including an
  absent or empty one in transit (GitHub's null arrives as `NONE`) — is
  refused when commented and fails an apply run, both with `could not
  determine the PR's review decision`. An environment whose entry holds `review: false` is exempt from this requirement, and from
  no other (below);
- **undiverged**: at least one `shipmate / apply / <env> / <stack>` check on the pull
  request's current head names the plan run its plan came from (each check
  records that run at plan time). The records are read from that head's own
  check runs, so no plan run reached here can belong to another head and none is
  compared against one: a head new commits landed on carries no apply checks
  yet, names no plan run, and is refused — re-plan required. A plan run with
  incomplete evidence publishes no apply check (§Plan comment), so a head whose
  only plan runs are such runs is in the same state.

`undiverged` is only the comment-time half of shipmate's exact-plan rule.
The cell that applies re-verifies the reviewed `.otplan` against current state,
against the TF_VAR fingerprint recorded at plan time, and against the commit the
plan was produced from (§Apply-match fingerprint). Each refuses in its own
words — OpenTofu's "saved plan is stale" for the state case, "current env does
not match the reviewed plan's fingerprint" and "the reviewed plan was produced
from …" for the other two — and none of them re-plans.
Together they are strictly stronger than a base-divergence check: a plan
the base branch never moved under, but that state moved under, is refused too.

Review policy is read from GitHub's own `reviewDecision` — the verdict the
branch ruleset computes. The apply path never parses `CODEOWNERS` and keeps no
second copy of the rule: whatever the ruleset requires (approval counts,
code-owner review, last-push approval) is what the apply path waits for, and
there is no owners parser here to disagree with it.

A bare `shipmate apply` is authorized once at comment time, by the same six
apply requirements. Comment time is never the whole review decision: both comment
forms re-read `reviewDecision` server-side before anything applies (below), so
an approval dismissed between the comment and the dispatch counts as the
**reviewed** requirement reads it; the `auto` form re-reads it too. Both comment forms
dispatch the consumer's `shipmate.yml` with `verb: apply`; the optional
`environment` input selects the form `apply.yml` runs (set → targeted, empty → bare). Both
share the same App-minted `workflow_dispatch` mechanism and the same per-env
`apply-<env>-<stack>` concurrency groups. The third form, `auto`, is dispatched
with `verb: auto` by the plan run and has no comment time; detect decides what
comment-ops decides for the other two (§`apply_mode: auto`).

The dispatch is bound to its pull request after it arrives. The
`review` job, and `detect` beside it, each read the pull request `pr_number` names and refuse the run, before
any wave, unless it is open, not a draft, not from another repository, and its
head commit equals the dispatched `ref`, compared whole. A merged pull request is
refused too: nothing applies its plans after the merge. So at dispatch time
`review` and `detect` re-check open, draft, same repository, head and review decision,
and the lock step refuses unless both read the same decision (§Cell locks, "Limit: the
race between `detect` and the lock step");
mergeability is checked at comment time only, because GitHub computes it
asynchronously and a conflict bypasses no review. The `auto` form checks it in
detect instead (§`apply_mode: auto`). Then each apply form's
detect refuses a cell it would apply whose apply check records another pull
request, or none (§Apply-match fingerprint); the remedy is a re-plan on this pull
request.

**One apply run per pull request.** One apply run (`apply` or `auto`) of a
pull request runs at a time: `apply-run.yml`, which `apply.yml`'s `run` job
calls, runs in the concurrency group `shipmate-apply-<pr_number>` with
`cancel-in-progress: false` and `queue: max`, and a later run waits until it
ends.

A dispatch that the shared condition of `apply.yml`'s `run` and `queue` jobs
refuses skips both and binds no environment, and its `guard` job fails naming the refusal, or with ``apply refused:
this dispatch did not meet the apply job's conditions and no rule names why;
comment 'shipmate apply' on the pull request`` when no check names one. A
dispatch the condition passes and a step refuses fails `shipmate / apply / run / review` and
`shipmate / apply / queue` (`shipmate / auto / ...` in an `auto` run) with its `apply refused:` text before any step reads the App
key. `outcome` runs after `run` (§Outcome reply).

GitHub starts waiting runs first in, first out by the time each began waiting,
and does not guarantee that order. The group holds one running run and up to
100 waiting ones; a run that arrives at a full queue is cancelled. A run waiting
on an `<env>-apply` environment's approval holds the queue for its pull request
until a reviewer approves or rejects it, or the approval wait times out.
`apply.yml` refuses a `pr_number` that is not 1 to 10 digits without a leading zero
before the number keys the group, so two spellings of one pull request cannot
reach two groups. Every dispatch that passes `run`'s condition takes a place in
the group, whether or not it will own its comment: a second run of a comment,
or a `[bot]` dispatch the claim refuses, waits its turn, then holds the group
while `detect` runs, read-only, and ends having applied nothing. It posts no
result or outcome reply, but its `queue` job can still cancel stale runs and post
a waits reply. A second run of a comment, whose claim reads taken, also runs
`waiters` while it holds the group, which can tell the runs waiting behind it; a
refused claim fails `review`, so `waiters` does not run. Either run's `detect` still refuses as any run's does, so such a run can
end red, for example when "Re-run all jobs" re-runs it after the pull request merged. No bound on that hold is claimed: it covers `detect`'s runner
pickup, checkout, setup and wait for plan runs, and a lost `detect` runner holds
it until GitHub ends the job. A run cancelled while it waits never reached its
claim, so it gets no reply (§Outcome reply). The per-cell
`apply-<env>-<stack>` groups (below) still order applies across pull
requests.

In a bare or targeted apply, `detect` first waits while a `shipmate plan` run of
the pull request is live: a `workflow_dispatch` run of `shipmate.yml` by any
actor whose title is a `shipmate plan` of this pull request (§Check names),
listed in any status but `completed`.
Autoplans are not listed. It waits after its own pull-request read and before it reads the
head's checks, sleeping at most 30 seconds between polls for up to 8 minutes of elapsed time; a
run that starts during the wait joins it within the same 8 minutes. An `auto`
apply does not wait (§`apply_mode: auto`, Newer plan). The apply then applies
the records as they stand once no `shipmate plan` run of the pull request is
live, refusing a cell a run it waited for planned. Nothing on the pull request
says an apply is waiting; the `detect` log carries `waiting for shipmate plan
run <m> of this pull request (<status>) before reading the apply checks`. The
wait precedes the check-runs read, so a bare apply whose environments are all
held for review, or a targeted apply whose cells are all applied, still waits
while a plan run is live. An apply commented while the plan run it was meant to
apply is still finishing waits for that run, then refuses its cells. The wait
and the check after it can refuse four ways, `<status>` the run's last read status with `_` as a space
and `<cells>` the cells that record the run, `<stack> / <env>`, the first 10
then `, and <k> more`:

- the last listing before the deadline was complete and a run is still live,
  listed or read by id, the lowest such id: ``apply aborted: shipmate plan
  run <m> of this pull request is still <status> after 8 minutes; wait for it to
  finish, review its plan, then comment the same `shipmate apply` command``;
- a run the apply waited for rewrote a cell's record, the lowest such id:
  ``apply aborted: shipmate plan run <m> of this pull request planned <cells>
  while this apply waited for it; review its plan, then comment the same
  `shipmate apply` command``;
- the last listing before the deadline was incomplete, whatever runs are known live: ``apply aborted: the live shipmate plan
  runs of pull request #<n> could not all be listed for 8 minutes, so a plan in
  flight may change what this apply applies; comment the same `shipmate apply`
  command again``;
- the last listing was complete and no run is known live, but a run the apply
  waited for could not be read by id at the deadline, the lowest such id: ``apply aborted: shipmate plan run <m> of this pull request
  could not be read for 8 minutes, so it may still change what this apply
  applies; comment the same `shipmate apply` command again``.

The first two are refusals by rule; the last two are failed reads (§Apply
result comment). None applies anything: `detect` writes no outputs, so `lock`
and every stage skip.

`detect` does not wait for `review`, so a `review` that fails on its App token
alone does not stop it. On a commented apply the claim runs the first key check
and mint, before `review` admits the run, so their failure posts no reply. On a
commented apply, a failure after admission (the second key check and mint, an
error from the pull-request read) gets the outcome reply, so a bare or targeted
apply can still wait up to 8 minutes for plan runs before `outcome` replies. This limit is accepted: the wait is read-only.

An apply run is cancelled by a manual cancel (the Actions UI or `gh run
cancel`). GitHub cancels the run's call into `apply-run.yml` when the call
arrives at a full queue (`run` ends `cancelled`, and `guard` and `outcome`
skip); that is GitHub's documented `queue: max` behaviour, not
probed for this group. A job of the run can
also end `cancelled` while the run is not: a cell that arrived at a full queue
of its cell's concurrency group, a job timeout, or a `summary` at a full gate-writer queue
(§Outcome reply says which text each selects). A run cancelled while
it waits in the queue, by hand, at a full queue or as a stale run, runs
no job of `apply-run.yml`: its apply checks and `shipmate / gate` stay as they
were, and it posts no reply of its own after the cancel; its `queue` job may
already have posted a waits reply. The command comment shows 👀 alone. Comment
the command again.

`apply.yml`'s `queue` job cancels this pull request's stale apply runs and says which run this one
waits behind. It runs beside `run`, outside the group, under an App token. It
lists the live `workflow_dispatch` runs (every status but `completed`) of
`shipmate.yml` whose title (§Check names) is an `apply` or `auto` of this pull request. A listed run is trusted
when its `actor` is the App's `<slug>[bot]`; any other run's title is
unauthenticated, and an untrusted run is never cancelled. `queue` reads the pull
request's live head, then the jobs of each trusted run's latest attempt, and,
when this run's own `ref` is the live head, reads the head again. A trusted run whose title names another head than the live head
is stale, and `queue` cancels it only when this run's own `ref` is the live head (stale runs
otherwise stay until a run at the live head cancels them or they reach
`review`, which refuses the moved head) and the stale run either:

- (a) waits for `shipmate-apply-<pr_number>`: no job of its attempt inside the
  call has run (a full re-run's earlier attempt may have applied); or
- (b) waits on environment approval: every unfinished job of its call is a
  cell's `apply` job listed `waiting`, or that cell's `save` job, which has not
  started, and every lane of the call has such a job. A finished lane cannot be
  told from one between its stages, so a run with a finished lane beside a lane
  waiting on approval is kept. To free the queue, reject the old run's pending
  deployment, or cancel that run, from its run page.

`queue` reads a stale run's jobs again right before its cancel and cancels it
only when they still show (a) or (b). Anything else keeps the run, whatever its status. A run past `review` with a job
`pending` on its own concurrency group is kept, and so is a run whose jobs are
named under a caller other than `shipmate / apply` or `shipmate / auto`, one
created before the entry point included. An incomplete runs listing, an
App-dispatched run whose title does not parse, or a failed head read cancels
nothing, and a stale run is kept when its jobs cannot all be listed or the two
head reads disagree. `queue` writes, a cancel or a reply, only when its own run's `actor`
and `triggering_actor` are both `<slug>[bot]`, so a human re-run of an
App-dispatched run writes nothing. The queue reports and tidies but never
gates: no job needs `queue`, so its failure or a lost runner fails only
`shipmate / apply / queue`.

An `apply` run posts one ⚪ reply joining these sentences in this order, links
built from run ids; an `auto` run posts only the cancel sentences, and nothing
when it cancelled no run:

- ``[the apply run](<url>) waits for [an earlier apply run](<url>) of this pull request to finish.``
  It names the trusted run holding the group (an unfinished job of its `run`
  call and a `review` that is not `pending`), else the oldest kept trusted run
  older than this one with an unfinished job of its call, else nothing. A run
  left only in `outcome` is not named. It is left out only when this run's own
  call's `review` is listed running or done, because this run already holds the
  group or its call ended. When the listings cannot tell, it names
  the run as above and the `queue` job warns.
- ``[the apply run](<url>) may wait for [an apply run](<url>) of this pull request that shipmate did not dispatch.``
  It names the untrusted run with the lowest run id, and is left out, as the first
  sentence is, when this run's own call's `review` is listed running or done.
- ``[the apply run](<url>) cancelled [an apply run](<url>) of this pull request waiting at an older head (<short sha>).``
  One per cancelled run.
- ``[the apply run](<url>) may wait for an earlier apply run of this pull request; its apply runs could not all be listed.``
  Alone, when the runs listing is incomplete and this run's own call's `review`
  is not listed running or done, read as for the first sentence; an `auto` run
  posts nothing then.

A reply holding the first sentence starts with the line
``<!-- shipmate:waits-<run id> -->``, `<run id>` this run's; no other queue reply carries it.

The run holding the group tells each waiting run too: a run's `queue` can end
before the run it then waits behind holds the group, or before GitHub lists its
own call waiting, and so names no holder, as when two commands arrive together. `apply-run.yml`'s `waiters` job, which runs
after a successful `review`, finds each App-dispatched run of the pull request
with a command comment whose call waits for this run. Each waiting run not yet
told gets one ⚪ reply:

- ``[the apply run](<url>) for [this comment](<url>) waits for [the apply run](<url>) of this pull request to finish.``
  The links are the waiting run, its command comment and this run, built from
  run, comment and pull request ids.

The reply's first line is ``<!-- shipmate:waits-<run id> -->``, `<run id>` the
waiting run's. A waiting run counts as told when a comment by `<slug>[bot]`
starts with that whole line, so `queue`'s holder reply and the holder's
`waiters` reply count as one. The step writes under `queue`'s
`actor` rule, so a holder the App did not dispatch, or that a person re-ran,
posts nothing; an `auto` holder replies. An `auto` waiting run has no comment and
a run the App did not dispatch is not trusted; neither is told. The step is
display only: neither its failure nor a hung call fails `waiters`.

A cancelled stale run writes, by where it waited:

- In the group, before its call started (a): no job of `apply-run.yml` ran, so its
  apply checks and `shipmate / gate` stay as they were, and it posts no reply of
  its own after the cancel: it never claimed its comment. Its `queue` job may
  already have posted a waits reply.
- On an `<env>-apply` environment's approval (b): each lane's waiting stage ends `cancelled`,
  and its `complete` writes each cell's check from that cell's own jobs (§Apply check
  lifecycle): a cell whose `apply` waited returns to `queued` titled `Cancelled`, a
  cell of the stage whose `apply` and `save` had already succeeded reads `success`,
  written by its `save`, or by that `complete` when its `save` could not write it,
  and any other finished cell is written per that table. The run's cancel starts no later stage in any lane, so their checks stay
  `queued`. `summary` runs after a
  successful `review`, posts the apply comment and refreshes the old head's gate,
  so `outcome` stays silent.

These limits are accepted:

- A stale run's job can start between `queue`'s last jobs read and its cancel, and
  the cancel then stops it mid-run; only a cell whose `ref` is the live head
  passes `pre-apply`, so that window needs a force-push back to the stale head.
- A run older than 15 minutes that changes status between two of the per-status
  listings, or within one listing between its page reads, can be missed, and is
  then neither cancelled nor named.
- A waiting run whose call joins the group after the holder's `waiters` listed
  the runs is not told by that holder; the next holder's `waiters` tells it if it
  still waits then.
- The reply is display only: a waiting run that `queue` did not tell stays
  untold when the holder's waits step does not tell it: a failed or refused
  `review` skips the `waiters` job, and a failure inside the step can leave some
  runs untold.
- A waiting run is told once, naming the run that held the group when it was
  seen; it is not told again when it then waits behind another run.
- A waiting run can be told more than once, by `queue` and `waiters`,
  when the comments listing does not yet show an earlier reply.
- A run that will not own its comment can be told it waits, by `queue` or
  `waiters`, before its `review` reads the claim taken.
- An unfinished `waiters` job keeps its run holding the group, so the next run
  starts only once it ends, and a stale run whose `waiters` job is pending is not
  cancelled. That lasts while the job waits for a runner, and while a lost
  `waiters` runner goes unnoticed: GitHub ends that job after about 45 minutes.
  The job holds `continue-on-error: true`, so a lost runner or a setup error fails
  `waiters` and not the run.

`review: false` on an entry in `.github/shipmate-config.yml` lets that environment be
applied without an approving review. The entry's name is matched against the env
on the apply checks:

```yaml
# .github/shipmate-config.yml
layout: tf_vars

environments:
  dev-eu:
    vars: {TF_VAR_env: dev-eu, TF_VAR_region: eu-west-1}
    review: false
```

It exempts one requirement, `reviewed`, and only its `REVIEW_REQUIRED`
value. Everything else still decides, on a review-exempt environment exactly as on any
other: `write access`, `same repository`, `not a draft`, `mergeable`,
`undiverged` and the exact-plan rule are unchanged; a `CHANGES_REQUESTED` review still refuses,
because an explicit human "no" is not an absent review; and an unknown or
absent decision still fails closed. Nor does it touch the `<env>-apply`
environment's required reviewers — that is a different control, gating the
deployment rather than the code review (see `docs/hardening.md`).

`review` holds `true` or `false`. Any other value — `no`, `False`, `0`, a variable
reference — is a loud configuration error naming `environments.<env>.review`: a
silently inert value would leave an operator believing an environment is
review-exempt when it is not. The entry's own name is held to the env-name charset and the
`-plan` / `-apply` suffix rule, so an entry no stack's tag can name is refused
rather than left to exempt nothing, and it may not be the reserved
`shipmate-engine` (§Tag grammar).

**Absent means under review**: an entry without `review`, or with `review: true`, keeps
the ruleset's review requirement. There is no second source for an absent key
to fall through to.

Opting in takes two things, and the setting alone is not enough:

1. `review: false` on the environment's entry on the default branch, and
2. the consumer's `shipmate.yml` pinning its one `.github/workflows/entry.yml@`
   reference, as §Consumption's one-change rule requires. `entry.yml` calls
   `comment-ops.yml`, which authorizes an apply under the exemption, and
   `apply.yml`, which enforces it, at its own commit, so the one pin keeps the two
   rules together.

**One source, three readers.** `actions/comment-ops` resolves the review-exempt set
before it authorizes, and each apply form's detect resolves it again before it
enforces —
`scripts/gate-config` and every form of `scripts/apply-detect`, all
three reading `.github/shipmate-config.yml` on the **default branch** through the same
`env-config` reader. The three share that reader, so no value a consumer can write is honoured by
one reader and ignored by another. A pull request cannot grant itself the
exemption, because its own edit to the file is not read until it merges.

The decision has two seats, because a comment gets one verdict while a bare
apply spans many environments:

`apply.yml` re-reads `reviewDecision` itself, in `apply-run.yml`'s `review` and
`detect` jobs, rather than trusting a dispatch input: `detect` decides on its own
read, the lock step (§Cell locks, Acquisition) refuses unless `review` read the same, and `review`
is unconditional — the
default branch's `review: false` entries are the only source of this policy, and only
engine-owned scripts read it.

- **Targeted `shipmate apply <env>`** — the env is known at comment time, so
  `actions/comment-ops` refuses early: `REVIEW_REQUIRED` on a review-exempt env
  authorizes, and a reply records the exemption; when the reply cannot be posted
  the comment run carries it as a warning annotation and the apply still starts.
  On any other env it refuses with the usual message extended to
  name the env's `review` setting. `apply-run.yml`'s `detect` then
  re-applies the identical rule to the freshly read decision and refuses the
  run before any wave, leaving every apply check — and the gate — pending.
- **Bare `shipmate apply`** — authorized at comment time whenever any entry is
  review-exempt, then partitioned per environment by `apply-run.yml`'s `detect`.
  `NONE` / `APPROVED` apply everything; `REVIEW_REQUIRED` applies the
  review-exempt environments and holds the rest — all of them when none is
  review-exempt; `CHANGES_REQUESTED` holds everything, review-exempt
  environments included. An unknown value or no decision fails the run before
  any wave, as on a targeted apply.
- **`auto`** — no comment authorizes it; `apply.yml` partitions the decision as
  for a bare apply. Every `auto` environment holds `review: false`, so
  `REVIEW_REQUIRED` applies them and `CHANGES_REQUESTED` holds every one; an
  unknown value or no decision fails the run.

A held environment travels the path `targeted`-environment exclusions already
travel: dropped before env-levels are built, its `shipmate / apply / <env> / <stack>`
checks left pending — so `shipmate / gate` stays pending and the merge
stays blocked — and environments ordered after it are skipped. The apply run
names both halves: its result comment names the environments held for review,
and a notice annotation in its log names each environment permitted to apply
under the exemption (§Apply result comment).

`review` can only relax an existing review requirement, never create one. When
no branch rule requires an approving review, the decision is `NONE` (unless a
requested-changes review stands, which still refuses), and both paths apply an
environment under review without one. A notice annotation in the apply run's log
names each `review: true` environment that applied that way (§Apply result
comment), and `shipmate doctor` names the environments under review when it can read the default
branch's table: in a note while code-owner review is on, since they are still
held wherever a code-owner review is required (a pull request changing owned
files, opened by someone who does not own those files), and in a warning beside
the code-owner warning while that review is off. With the table unreadable, doctor
reports only the sole-maintainer note, or only the code-owner warning when that
review is off.

What bounds the exemption is the default branch, not an admin boundary. Anyone who
can open a pull request can propose `review: false`; what they cannot do is have it take
effect on that pull request, because all three readers resolve the file from the
default branch. Relaxing the gate is therefore a merged commit, under whatever
the branch ruleset requires of one, rather than a line in the pull request that
benefits from it. `shipmate doctor` validates the file it is in and reports a malformed
entry, but does not list the `review: false` entries; its count-0 finding names
their complement, the environments under review. `review` accepts no variable
reference (§Variable references), so the decision stays a merged commit.

`shipmate unlock <env>` releases an OpenTofu state lock stranded by a cancelled
or killed apply. The env is required: a destructive verb gets no wildcard,
so there is no bare form. It never releases a cell lock (§Cell locks), and
`shipmate unlock <env> --evict` never releases a state lock.

It is authorized at comment time by the commenter's write access and a head
branch in this repository (the `write access` and `same repository` apply
requirements), plus the `<env>-apply` environment its job binds — the same required reviewers and the
same OIDC subject an apply of that environment binds. The other four apply
requirements are deliberately absent: reviewed, because an approving review
reviews a diff and an unlock applies none; not a draft, because a draft says
the change is not ready for review, which bounds applying it and not releasing
its state lock; mergeable and undiverged,
because a merged pull request reports `mergeable: null` — which the apply path
reads as "still computing" — so keeping them would leave a merged pull
request's state lock unreleasable.

Because that environment is part of the authorization, the run refuses when it
does not exist or has no custom deployment branch policy — the same pre-flight the
apply path runs before its first wave, on the unlock queue. GitHub would
otherwise create the environment on demand with no reviewers, no wait timer and
no branch policy, and keep it: an unlock into a missing environment would retire
the reviewer gate for every later apply of that env.

Its queue is the cells in that environment whose `shipmate / apply / <env> / <stack>` check
is still pending, not the reviewed plan artifacts: a state lock outlives the run
that stranded it, and those artifacts may be long expired. Each queued cell runs
`tofu init`, then a probe (`tofu plan -input=false -refresh=false`, which takes
the lock and so prints the holder's `Lock Info:` block when one is held), then
`tofu force-unlock -force <id>` on the id parsed from that block — and nothing
else. Three outcomes per cell: no lock held and lock released are both green,
while `could not be determined` fails the cell with an `::error::` and is
never reported as "no lock held". A cell whose apply check is not pending is not
in the queue and not reachable by this verb. A queue whose JSON is more than
120,000 UTF-8 bytes, what one environment variable carries, probes no cell:
`detect` refuses with
`::error::the unlock queue of <n> cells is <m> bytes (> 120000), past what one environment variable carries, so no lock was probed; release these locks out of band; see the state-lock section of docs/troubleshooting.md.`

It needs no IAM change. On an S3 backend with `use_lockfile`, releasing a
state lock is the same `s3:DeleteObject` on `…/terraform.tfstate.tflock` that taking
one already requires, so a role that can apply an environment can already
unlock it.

The `unlock` job posts no comment: it runs the pull request's HCL, so it
requests no `pull-requests: write`. Two jobs that check nothing out request it:
`guard`, to add the 🚀 reaction (§Comment-ops, "Reactions and the comment
claim"), and `result`, to post the unlock result reply. The comment-handling run
may post the started-run reply; §Comment-ops says when it is posted and when it
links the unlock run. Per-cell detail lands in each job's step summary, and a
failed cell reds the run. `entry.yml`'s `unlock` job passes only
`SHIPMATE_SECRETS` to `unlock.yml`: an unlock run receives neither
`SHIPMATE_APP_PRIVATE_KEY` nor `SHIPMATE_ENCRYPTION_KEY`.

**The unlock result reply.** Each `unlock` leg uploads a record of its
outcome, even when it failed; the `result` job downloads and reads the records
only when `detect` succeeded. The outcome is `released` only when `force-unlock` succeeded, `none`
when a clean probe found no lock, and `failed` otherwise (a failed init, probe
or `force-unlock`, or a leg that failed before `unlock-cell`). The `result` job
runs unless the run was cancelled or `detect` was skipped, and posts one reply:
the header `### shipmate unlock <env>`, the verdict line, then a blank line and
``A bare `shipmate unlock` releases OpenTofu state locks only; this pull request's cell locks stay until it merges or closes, and `--evict` releases another pull request's.``,
and the footer `[unlock run](<url>)` linking the unlock run, followed on a
failure by the help hint. Unlike a comment-ops reply, it is posted by the
dispatched run, so its footer links that run, and its label says so. The
verdict line is one of:

- ``⚪ released <n> state lock(s) in <env>: <stack> (<id>), ...`` when every
  probed cell recorded `released` or `none` and at least one released.
- ``⚪ released no state lock in <env>: no probed cell held a state lock.``
- ``⚪ released no state lock in <env>: no cell in <env> has a pending apply check, ...``
  for an empty queue: the warning `detect` prints, whole.
- ``🔴 failed: could not determine the lock of <stack>, ...; <stack>, ... did not run; released <n> state lock(s) in <env>: ...``,
  each clause present when it names a cell: `failed` cells, then cells with no
  valid record, then the released ones.
- When the results may not all have arrived (the download failed or timed out),
  the records that arrived are still read, and a cell without one reads
  ``result unknown for <stack>, ...`` in place of `did not run`. When at least
  one cell has a record, the reply ends ``; some cells' results could not be
  read; see the run.`` When every cell has its record, the reply is the one
  a successful download gives.
- ``🔴 failed: could not read the unlock queue; see the run.`` when `detect`
  succeeded and its queue is not a list of cells.
- ``🔴 failed: the unlock run failed before probing any cell; see the run.``
  when `detect` failed; no record is read.

The reply is display only and gates nothing. A record is written by a job that
runs the pull request's HCL, so it can be forged. The reply names a cell only as
`detect`'s queue entry at the record's index, never by a name in the record, and
a record counts only when it is read as `shipmate-unlock-<n>.json`, its `index`
is `<n>`, its outcome is one of the three, and it is at most 4,096 bytes; a
larger one is ignored without being decoded. Its `stack` and `environment` must also equal that queue
entry's: this catches a record that reached the wrong cell, not a forged one,
which can copy them. Any other entry is ignored. A lock id outside the charset
`scripts/lock-info` accepts is dropped, and stack names are escaped.
A comment not on a pull request, an unreadable comment or a failed post posts
nothing and warns. None of these, nor a failed download, fails `result`: the
`unlock` legs' results stay the run's.

**Unlocking is not recovery.** The apply that left the lock was cancelled or
killed, and it can have changed infrastructure the state does not hold. When the
state did not advance, the reviewed plan is not stale: the exact-plan fail-safe
does not refuse it, and applying it can create the same resources again. After the unlock, follow
`docs/troubleshooting.md` §`The apply step ran and its state is not confirmed`
before you apply the cell again. The apply comment's `state lock held:` note and
the unlock job's step summary say so.

The GitHub App carries this permission set: `actions: write`,
`pull_requests: write`, `contents: write`, `checks: write`,
`statuses: write`, `environments: read` — the last for
`shipmate doctor`'s plan-environment secret listing (names only; no GitHub REST
path returns a secret's value, and this permission cannot write one).
`contents: write` is for the cell lock refs (§Cell locks) and the branches of drift
pull requests (§Drift pull requests): only the mints
that write a lock or such a branch request it, and comment-ops' doctor probe, which requests the
whole set to detect an installation missing a permission and reads nothing
with that token. Every other mint names the permissions it needs, `contents:
write` never among them.

The App authors every check, status, comment and pull request that crosses a
workflow-run boundary:

- **Apply checks** (`shipmate / apply / <env> / <stack>`) — created pending by
  `actions/summary`, completed by `actions/cell-complete` in each cell's `save`
  job in `cell.yml`, and by `actions/apply-complete` in `stage.yml`'s
  `complete` job, which also completes a check its cell's `save` could not
  write (both bound to `shipmate-engine`) — creator and completers each mint an App installation token, so completion works across the create/complete
  workflow-run boundary (check runs are only updatable by the app that
  created them; using the same App on both sides keeps that identity
  consistent). Each stage's `entry` job flips them `in_progress` first. A completion sends
  `output` only with the check's own summary, read back first, so the plan a
  changed cell's check was created with stays on it (§Apply check lifecycle).
- **The aggregate gate** (`shipmate / gate`) — read and written only by
  `scripts/gate-status`, under an App token; its writers are `actions/summary`
  in `plan.yml`'s `publish` and `summary` jobs (the plan run's gate) and `actions/gate-refresh`
  in three jobs: `apply-run.yml`'s `summary` (an apply's gate write), and
  `plan.yml`'s `retarget` (the publish hold of a base-change run) and
  `gate-hold` (a hold, or the end of a publish hold). `scripts/gate-status` counts only the gate statuses the shipmate App's
  bot user `<slug>[bot]` created, taking `<slug>` from the calling step's App
  token mint; `newest`, `refuse-newer`, `refresh`, `settle`, `post`, `end` and
  `published` refuse an empty `SHIPMATE_APP_SLUG` before any API call, and read
  the bot user's id once, before their first statuses listing; a failed read of
  it refuses too, since no status counts without it. A hold is a `failure` gate or a plan run's publish
  hold: `pending`, with the description `Plan run <id> holds this while it
  publishes; if that run has ended, re-plan (comment shipmate plan or push)`
  naming the run its link points to, compared whole. `publishing` writes this
  run's publish hold, and `end` turns it `failure` only while it is the newest
  gate. Any token with `statuses: write` can post the context; a status
  from another identity, such as a workflow `GITHUB_TOKEN` or a personal access
  token, neither holds the gate nor hides a hold, and the gate ruleset's
  `integration_id` pin keeps it from satisfying the required check
  (`docs/branch-protection.md`). The plan `publish`, the plan and apply `summary` and
  `plan.yml`'s `retarget` jobs run in one job-level concurrency group,
  `shipmate-gate-<head sha>` with `cancel-in-progress: false` and `queue: max`,
  shared across runs and called workflows, so one of them at a time reads and
  writes a head's gate. `publish` holds the group while it waits for the plan cells
  (§Post-plan topology). The post-merge run writes no gate. The group holds one running writer and
  up to 100 pending ones. GitHub starts pending writers first in, first out by
  the time each began waiting, and does not guarantee that order. A later
  writer does not cancel a pending one. One of these jobs can end `cancelled`, for
  example at a full gate-writer queue for the head. What that costs:
  - a plan `publish` cancelled while its run was not: `summary` publishes the
    plan and starts no `auto` apply (§`apply_mode: auto`, Dispatch);
  - a plan `summary` cancelled while its run was not: its run publishes nothing
    more, and `gate-hold` writes a hold naming the recovery, `shipmate plan`.
    `gate-hold` writes outside the group, since a hold only closes the gate,
    and is not ordered against the head's other writers: its hold can land
    after one of them greened the head, a closed gate over applied work that
    `shipmate plan` reopens. A plan `summary` that failed while its run was
    not cancelled leaves its publish hold `pending` when it wrote one, and
    `gate-hold` turns that hold `failure` (`end`), outside the group too;
  - an apply `summary`: unless a one-cell run's `save` posted it, the run posts
    no apply comment, so its results and its waiting cells show only in the run
    itself. The head's gate keeps its last
    write until its next writer: a plan run writes the gate from its plan;
    an apply `summary` writes it once every apply check is done, as the table
    below says, and otherwise leaves it as it is. It fails the run over a hold. It also
    fails the run, writing nothing, when it cannot read the head's App check runs
    whole: the listing is still short of its `total_count` or still repeats a row
    after two more reads, lists a row with no id, or runs past 50 pages, or
    holds a row that is not the App's or has no valid id, name, status or conclusion, or
    `SHIPMATE_APP_ID` is not a decimal id. Re-run the apply run, or comment
    the same apply command again (after an automatic apply, `shipmate apply`, which
    can also apply other environments' pending cells); past 50 pages a re-run refuses again on the same head,
    so, while the pull request is open, push a commit to plan a new head
    (`docs/troubleshooting.md` §`could not refresh the gate of <sha>`). Its waiting cells keep their
    apply checks pending, so no refresh greens the gate until they apply. An
    apply `summary` cancelled after the result comment posted, its own or a
    one-cell run's `save`'s, refreshes no gate: the gate keeps its last write
    until the next refresh, and `outcome` ends the `shipmate / apply run` check
    (§Apply run check) and skips its reply when the `posted` output reached it;
    when `save`'s POST landed but `posted` did not arrive (a lost response, a
    lost runner, the step's timeout), `outcome` can still post its reply beside
    the result comment. To refresh the gate, comment the same apply
    command again (after an automatic apply, `shipmate apply`, which can also apply
    other environments' pending cells): once the command passes the apply requirements (§Comment-ops), its run's
    `summary` refreshes the gate whenever `review` succeeds and admits the run,
    even when no cell is pending. The comment step stops at 5 minutes, which leaves the gate refresh the
    rest of the job's 15 minutes; a comment step stopped there after its POST
    landed leaves `posted` unwritten, so `outcome` may post an ended reply beside
    the result comment;
  - the post-merge run's `summary`, which writes no gate and runs outside the
    group: the merged pull request keeps the cell locks that run owed, and the
    reply may not have posted; re-run the post-merge run's failed jobs.

  Once every apply check on the head is done, unless the gate is already `success`,
  an apply `summary` lists the automatic plan runs of the commit and the
  `shipmate plan` runs of the pull request. When no hold stands, it writes the gate
  by what it finds:

  | It finds | Gate | Apply run |
  | --- | --- | --- |
  | both lists read whole, no live plan run | `success` | as its cells ended |
  | a live plan run, whether or not it could read both lists | `pending`, `All applies are done. Plan run <id> was still running. If it ended and this is still pending, comment shipmate plan` | as its cells ended, with a notice of the same text |
  | no live plan run, and a list it could not read whole | `pending`, `All applies are done, but the plan runs of this commit could not be read. Comment shipmate plan` | fails, with an error that names the list |

  A plan run that GitHub lists when the apply looks is live until it ends, unless its
  jobs show that it has published or plans nothing (a title edit, a closed pull
  request, a ready click that defers). It does not count either when a newer plan
  run of the commit has already held the gate: it is superseded and stops before its
  final gate write, for example the re-run of an automatic plan after a
  `shipmate plan`. The apply does not wait for a live run. Neither text is a hold: a
  later plan or apply run replaces it. When none does, comment `shipmate plan`
  (`docs/troubleshooting.md` §`shipmate / gate` never goes green).

  The gate can still be `success` while a plan of the commit runs:

  - it was `success` before that plan started: it stays so until the plan
    writes it, and an apply writes `success` again without looking;
  - GitHub did not list the plan run yet, or the plan started while the apply read
    the lists or after; a base change is open this way until its run is listed or
    writes its publish hold;
  - a `shipmate plan` run older than 15 minutes changed status while the apply
    listed it;
  - the run is a `shipmate plan` of another pull request on the same commit;
  - another plan run of the commit wrote `success` while the newer one waited.

  Plan runs of one head can write out of order. An older run that
  writes after a newer run of the head published apply checks or a hold writes
  nothing: its hold step's `refuse-newer` and `pending-checks` refuse, whatever
  its own cell count. An older run with cells that writes after a newer
  zero-cell run, which left no apply checks or hold, publishes its queued apply
  checks and writes `pending` over that run's `success`. A plan run with nothing
  of its own to apply (zero cells, or only no-change cells) writes `pending`, not
  `success`, while the newest App apply check of any name it does not publish is
  not done: `an earlier plan's <n> apply check(s) are still open on this head;
  push a commit to re-plan`, or `could not read this head's apply checks; push a
  commit to re-plan` when its listing could not be read. Every attempt of a run
  shares its run id, so an earlier attempt's open check counts too. The run's
  own refresh then greens the gate once those checks are done.

  A race stays open. A refresh already past its status read and before its
  write, one API round trip, can overwrite a `gate-hold` hold. It
  needs a plan `summary` cancelled while its run was not (for example at a full
  gate-writer queue for the head) while another writer of the head is past its
  status read, and the hold landing inside that round trip. A `gate-hold` `end`
  has the converse window: a write by another writer of the head between its
  status read and its `failure` write is covered by that `failure`, a closed
  gate that `shipmate plan` reopens. Closing either needs a conditional
  write, which GitHub commit statuses lack.
- **The plan comment** — App-authored (marker + any Bot author for the
  lookup, since a consumer org's App bot login may differ from
  `shipmate[bot]`), posted new by `actions/summary` through
  `scripts/upsert-comment --new`, or, on a quiet no-change run, written over
  the newest visible one through `--update-only` (§Plan comment). The run then
  minimizes the App's other visible plan comments as outdated (GraphQL
  `minimizeComment`), except as §Plan comment says.
- **The `shipmate doctor` report** — App-authored (its own marker +
  Bot-author lookup, same posture as the plan comment), posted new by
  `actions/comment-ops` through `scripts/upsert-comment --new`, which minimizes
  the App's earlier visible reports as outdated.
- **The apply result comment** — posted fresh by `actions/apply-summary` on
  every apply run (targeted, bare and `auto`), in `apply-run.yml`'s `summary`
  job or, on a one-cell run, in its cell's `save` job, both bound to
  `shipmate-engine` (§Apply result comment); it carries no marker, so nothing
  edits or minimizes it, and a failure-then-retry sequence stays visible across
  separate comments — an audit trail.
- **The outcome reply** — posted by the `outcome` job of `plan.yml` and
  `apply.yml`, and by a post-merge run's `summary`, all bound to
  `shipmate-engine` (§Outcome reply).
- **The apply run check** — created by `actions/apply-run-check` in
  `apply-run.yml`'s `review` job and completed by it in `apply-run.yml`'s
  `summary` or `apply.yml`'s `outcome` job, all bound to `shipmate-engine`
  (§Apply run check).
- **The queue reply** — posted by `actions/apply-queue` in `apply.yml`'s `queue`
  job, bound to `shipmate-engine` (§Comment-ops, "One apply run per pull
  request").
- **The waits reply** — posted by `actions/apply-waiters` in `apply-run.yml`'s
  `waiters` job, bound to `shipmate-engine`, as a pull
  request comment for each App-dispatched apply run with a command comment
  waiting behind the run that holds the queue. Its
  `<!-- shipmate:waits-<run id> -->` first line is read only to skip a waiting
  run already told, matched at the start of a comment by `<slug>[bot]`; nothing
  edits or minimizes it (§Comment-ops, "One apply run per pull request").
- **Drift pull requests** (§Drift pull requests) — opened and updated, their
  commits and new-drift comments included, by `actions/drift-pulls` in
  `drift.yml`'s `report` job; closed, with the closing comment, by
  `actions/drift-close` in the `summary` job of `plan.yml` and `apply-run.yml`;
  their branches deleted by `actions/drift-branch-delete` in `release.yml`. All
  are bound to `shipmate-engine`. A drift cell holds no App token: it plans and
  uploads a drift-summary artifact.

GitHub Actions creates each job's own check-run, plan and drift cells
included, on the `github-actions` identity; no separate API call authors it, so
it stays there regardless of App permissions. An on-demand plan carries
App-authored *copies*: GitHub attaches a dispatched run's job checks to the
commit of the ref it was dispatched on, never to the pull request head, so
`actions/summary` mirrors that run's completed checks whose names begin
`shipmate / plan / `, except `shipmate / plan / progress`, the newest per name,
onto the head as App-authored check-runs holding a fixed line and a link back to the original,
whose step summary keeps the plan text. They exist so the pull request shows the
cells, a failed one above all, and because the plan comment links each cell
line's plan through them. No gate or apply queue reads them: none falls inside
the `shipmate / apply / ` namespace those select on. `shipmate doctor`'s
annotation harvest is the one other reader, and it skips them for the same
reason: outside that namespace it takes only the `github-actions` rows, because
a mirrored copy shares its name with the check it was copied from and carries
none of its annotations. The harvest also skips the App's
`shipmate / apply run` and `shipmate / plan run` checks (§Apply run check,
§Plan run check), so an apply or plan in progress, or a check a dead run left
`in_progress`, never reads as an unfinished run.

One apply or `shipmate unlock` of a stack in an environment runs
at a time, from the start of its `apply` job to the end of its `save` job, so no
other run applies the cell before its state is confirmed or held. Later ones wait in arrival order, which
GitHub does not guarantee, up to 100 waiting; one arriving at a full queue is
cancelled. A cell waiting for environment approval holds the cell for the whole
wait, and an early cell (§Fan-out) holds it while it waits for its stage's
release. A waiting apply never cancels the one before it, and is refused by the
exact-plan fail-safe if that one advanced the state.

## Cell locks

A cell (one stack in one environment) that an open pull request applies is
locked to that pull request until it merges or closes. Another pull request's
apply leaves that cell pending and names the holder, so a fresh plan of one
pull request cannot roll back what another applied. The lock is per cell, never
per environment.

**Store.** A locked cell is one git ref,
`refs/shipmate/locks/<env>/<key>`, where `<key>` is the lowercase hex SHA-256
of the UTF-8 stack path, one ref segment, so nested stacks lock independently.
The ref targets a parentless commit whose message is one line of JSON,
`{"pr": <number>, "acquisition": "<run id>.<run attempt>", "cells": [{"env": "<env>", "stack": "<stack>"}, ...]}`,
listing every cell of the acquisition sorted by environment, then stack; the
refs of one acquisition share its commit. Its committer date is the server's
time of the acquisition. The ref name is the lock's identity. A message that is
not exactly that record, that lists a cell twice, or whose `cells` do not
include the ref's cell, is a lock of unknown holder, which renders as
`an unknown holder`; closing or merging never releases it, and only
`shipmate unlock <env> --evict` does. A lock ref that targets anything but a
commit refuses every read of its environment's locks (a `release`, every
environment's) with
`` the cell lock ref <ref> targets a <type>, not a commit; someone with write
access must delete it: git push origin :<ref> ``, because no conditional delete
can remove it. No workflow run fires on a lock ref's creation or deletion.
Every read lists its refs in one unpaginated listing, observed complete at 350
refs; a repository holding more locks than one listing returns is unprobed.

Every create, re-entry and delete is conditional on the commit the writer read
(a create on the ref being absent), so two releasers cannot delete a lock taken
after the one they read. Each write call applies all of its refs or none. After
a failed call the refs are read again and decided by what they hold. For a
delete, an absent ref counts as deleted and is reported so, a ref on another
commit is not this deleter's lock, and one still on the same commit is sent
again. Each `gh` call the engine's scripts make is killed after 120 s (1,030 s for a
paginated read, 480 s for an artifact download; the retries of `plan-download`'s artifact download
share one 480 s deadline) and fails with `` gh did not answer within <n>
s: <command> ``; whether a killed write took effect is unknown, so its refs are
read back as after any failed call. A call inside a phase gets at most the time
left in it; with none left it is not started and fails with `` not sent: no
time left before the deadline: <command> ``. An acquisition runs three
phases: its lock reads and holder commit end within 180 s, its writes within
the 300 s after that, and its cleanup and close check within the 120 s after
the writes' end. A release's and an eviction's deletes end within 300 s of the
first of them. Their reads before the deletes have no phase budget: each call
has its own 120 s, and the job its `timeout-minutes` (30 minutes for the
`release` and comment-ops `ops` jobs; the post-merge run's `summary` sets 15, the
`ubuntu-slim` runner's own cap, explicitly).
Within the write and delete phases, the last 60 s stay reserved for the
read-back after the last send: no throttle wait ends in them, and no send
starts, nor resend delay ends, within 10 s of them, so a send has time to
finish. Each read-back ends within 60 s; one that fails or does
not finish in time leaves the call's outcome unread. A call refused by GitHub's secondary rate limit waits 60 s,
from the process's budget of three such waits, before its refs are read again;
an acquisition's cleanup, its close check over re-entered locks included, may spend one more wait beside that budget, and the close check after an acquisition that succeeded may spend one such wait of its own;
when the budget is spent or the wait would end inside that reserve, it skips the
wait and refuses unless its refs show it applied. A delete still on its commit
then refuses, naming each lock left:
`` could not release <n> cell lock(s): <reason> ``, then
`` <ref> of <cell> at <sha> was not released `` per lock, followed by
`` : <reason> `` when that lock's reason differs from the first. In an
acquisition's cleanup, an unsure create (its create call failed) whose refs were
not read on this run's commit, because its delete's read-back failed or ran out
of time or no delete was sent, reads `` <ref> of <cell> at <sha> may still be held `` instead: its create
can still land. A reason is
`` updateRefs failed after <k> send(s): <gh text> ``, or `` not sent: the write
deadline passed `` for a call the deadline kept from starting, which is the
headline's reason when the first call never started. A read after a failed
call that fails itself adds its own error after gh's.

**Lifecycle.**

| Event | Job | Effect |
| --- | --- | --- |
| `shipmate apply`, bare or targeted | `apply-run.yml` `detect` | Refuses the whole run first when a cell it would apply is behind the base (§`apply_mode: auto`, Behind the base, bare and targeted). Reads the locks of the pending cells' environments; a bare apply reads none in an environment held for review or excluded as targeted. A pending cell another pull request, or an unknown holder, locks stays pending and out of the waves, exactly like a waiting cell: the cells that run after it wait, and on a bare apply the environments `needs` orders after its environment are skipped (§Env apply order). The apply result comment names it on a locked line (§Apply result comment) |
| the same run | the lock step: `apply-run.yml` `lock`, after `review` and `detect` and before the first stage; on a one-lane run, its first stage's `entry` (Acquisition, below) | Refuses before any lock when `review` and `detect` read different review decisions (below). Locks every cell the stages will apply, then pre-flights and snapshots as §Apply check lifecycle, First level, states. A cell this pull request already holds is re-entered: its ref is moved to this run's new commit, conditional on the commit read, so a release still running against the old commit cannot delete it. Any other holder refuses the run (below) |
| merge | `entry.yml` `release` job (`release.yml`) | Deletes every lock the pull request holds except those whose `shipmate / apply / <env> / <stack>` check is still pending on its head, including locks on cells the pull request applied and then dropped from its diff. A cell planned behind the base keeps its lock: its check stays open, the post-merge run refuses the cell, and the next pull request's `--evict` releases it. A listing of the head's App checks that is short of its count, cannot be read, or holds a row that is not the App's or has no valid id, name, status or conclusion keeps every lock and refuses, with `` the check-run listing on <sha> is incomplete `` or `` the check-run listing on <sha> holds a row that is not the shipmate App's or has no valid id, name, status or conclusion ``. A listing past 50 pages (more than 4,999 App check runs) refuses every re-run on the same merged head; `shipmate unlock <env> --evict` (§Comment-ops) releases those locks, once for each environment of a held cell, from a pull request that planned the held cells: each needs a pending apply check on its head whose plan is not behind its base, and the eviction refuses while a run of the merged pull request that may still apply is live |
| post-merge run | `post-merge.yml` `summary` | Deletes every lock the merged pull request holds whose cell has no pending apply check, whether or not `detect` refused. A cell the merge left unapplied keeps its lock through its open check. A check listing that fails as on merge keeps every lock and refuses |
| close without merge | `entry.yml` `release` job (`release.yml`) | Lists the pull request's locks, then reads its state. Still closed, it deletes every one of them; merged since, it applies the merge rule: every one but those whose `shipmate / apply / <env> / <stack>` check is still pending on the head it merged at; reopened since, only those whose commit is no newer than the close. A state that cannot be read, a merged head that is not a commit SHA included, refuses and deletes none, and so does a merged head's check listing that fails as on merge |
| `shipmate unlock <env> --evict` | comment-ops `ops` | Deletes the other pull requests' locks on this pull request's cells in `<env>` whose apply check is pending on its head and is no behind record, a cell this pull request cannot apply; refuses, deleting none and naming every such holder in the run log (the reply may summarise past 4,000 characters), when a holder is stacked on this pull request at any depth, its walk is cut short or it cannot be read (on a drift pull request, when a holder is stacked or open, or its state cannot be read), or while a run that may still apply a holder's cells is live or the runs cannot all be read (§Comment-ops). A listing of its head's checks that fails as on merge refuses before any lock is read |
| plan | `plan.yml` `publish` or `summary` | Ends each changed cell's plan comment line that another pull request locks with `🔒 locked by #<n>` (`🔒 locked by an unknown holder` for an unknown holder). When `#<n>` is stacked on this pull request, the marker goes on `, stacked on this pull request`, one line under the verdict per stacked holder names its chain and says to retarget it to `<default branch>` and merge it first, and a pending gate reads `stacked #<n> holds <k> cell(s); retarget it to <default branch> and merge it first`; a holder whose walk is cut short gets a `could not tell` line instead and leaves the gate alone. On a drift pull request no holder gets a `could not tell` line; an open one that is not stacked gets a line saying to leave its cells until it merges or closes (§Plan comment) |

**Acquisition.** The lock step acquires. In an apply run of more than one lane it
is `apply-run.yml`'s `lock` job. A run of one lane skips `lock`: the `entry` of
its first stage (`.../waves / lane 0 of 1 / L<i>-W<w> / entry`, or `entry-beside`
when the cells start early) checks the lock
handoff from `detect` and `review`, then acquires in its step `Acquire the cell
locks` before its environment pre-flight, on the run's first attempt only. A
handoff that does not arrive refuses before any lock with ``no lock handoff reached
this apply's first stage; this is an engine defect, so this stage does not run. Report it
with the log of this run's failed `entry`.``, one that is not the object the stage
reads with ``the lock handoff is not the object this stage reads; this is an engine
defect, so this stage does not run. Report it with the log of this run's failed `entry`.``,
and one whose `cells` are not as many distinct cells as the run's stages hold with
``the lock handoff does not list as many distinct cells as this run's stages hold;
this is an engine defect, so this stage does not run.
Report it with the log of this run's failed `entry`.``; one whose review decisions
differ refuses with the review decision text below; a
re-run attempt acquires nothing, and every cell's pre-apply check refuses it
(below). The texts below are the same from either job; only the job that fails
differs. Below, `lock` names either.

`lock` reads the locks of the cells' environments first and
refuses, writing nothing, when another pull request or an unknown holder locks
any cell, naming each such cell (texts below). It then writes one commit
listing every cell and moves each ref to it, over one or more calls: an absent
ref is created, and a ref this pull request holds is re-entered, conditional on
the commit read. After a failed call, all of its refs
on the new commit is done, all of them where they were is sent again (within
the write phase above), a mix is read once more before it refuses when the next
delay and a read-back end before that phase does, and a ref anywhere else refuses: naming its holder when
another pull request or an unknown holder has it (the holder, not gh's text), else with `` could not lock
`<env>` / `<stack>`: <ref> moved while this run acquired it ``. A call still
unapplied when no send can start fails with `` could not lock <n> cell(s) of pull request
#<pr>: updateRefs failed after <k> send(s): <gh text> ``.

A refusal or failure after the first call cleans up every call that started,
the failing one included, within the cleanup phase above. It deletes each ref this run
created that still holds this run's commit, the creates of a call that may still
land in calls of their own after the rest. A create can land after the cleanup, and after
the merge or close release listed the refs; a merge release also keeps a
pending cell's lock. Such a lock is this pull request's: its next apply
re-enters it, or another pull request's `shipmate unlock <env> --evict` releases
it under the usual rules. A re-entered ref stays where the call left
it, on this run's commit or its earlier one, and goes through the close check
below: on a confirmed close the ref is read again and deleted when it holds this
run's commit, unless the merge rule below keeps it, and one still on its earlier
commit is named and left to the pull request's own release, which keeps a merged
pull request's lock on a pending cell; open, or a state that cannot be read,
keeps it. Restoring the earlier commit would re-arm a release still deleting it.
A lock the cleanup or close check set out to delete whose delete is refused or
not sent is named. A create of the failed call that no delete call confirmed
released is named, and marked `may still be held` unless its ref reads this
run's commit, because that call can still land. When that call ended on another holder's ref,
such a create that reads absent is not named: a call applies every ref or none,
and a create needs an absent ref. A create whose call applied and whose ref then
reads absent is released, and a ref read as another holder's is not named. The
names are followed by
`` pull request #<pr> holds each cell lock left: its next apply re-enters it
while the pull request is open; CONTRACT.md §Cell locks states when its merge or
close releases it ``. The lock step's `refusal`, which the apply result
comment shows, then reads `` <first error>; <n> cell lock(s) left: <ref> of
`<env>` / `<stack>`, ...; pull request #<pr> holds each cell lock left: ... ``,
each such lock followed by `` (may still be held) `` where the log says so.
Past 4,000 characters it lists whole locks, then `` and <k> more; the run log
names every one `` (no tail is reserved for the last lock), lists the first lock
as its ref alone, keeping `` (may still be held) ``, when its whole entry does
not fit, and cuts the first error with `...` when it leaves no room for that
lock. After every ref is installed, `lock`
reads the pull request's state and newest close event and refuses unless the pull request is open and
that close (if any) is older than every installed lock's commit. A commit
created before a close and installed after a reopen therefore refuses. On that
confirmed close it deletes every lock it installed, except on a merge: each
re-entered lock whose `shipmate / apply / <env> / <stack>` check is pending on the head
the pull request merged at is the pull request's earlier hold, which the merge
release keeps, so `lock` deletes the locks it created first, then reads those
checks, keeps each such lock and adds `` ; <ref>, ... kept: their
apply check is pending on the merged head ``. When those checks cannot be read
(a failed or incomplete listing, or a row that is not the App's or has no valid id, name,
status or conclusion)
it keeps every re-entered lock and adds `` ; the merged head's apply checks
could not be read; the locks it re-entered are kept ``. An acquisition that
re-entered no lock reads no check. A state
read that fails or answers malformed refuses too, but deletes only the locks
this run created: a re-entered lock is the pull request's earlier hold, and
deleting it on an unconfirmed close would free a cell it may still hold.

**Limit: the race between `detect` and the lock step.** `detect` reads the locks and
`lock` takes them in a later job. A cell another pull request acquires in
between refuses the whole run in `lock`, naming the holder
(`` `<env>` / `<stack>` is locked by #<n>; wait for #<n> to merge or close, then
re-plan. If #<n> has already merged or closed, comment `shipmate unlock <env>
--evict` once #<n>'s apply and auto runs have ended ``), and no cell
applies.
This is the one case in which a locked cell stops the pull request's other
cells. Comment the same apply command again (after an automatic apply,
`shipmate apply`, which can also apply other environments' pending cells): its
`detect` leaves that cell pending and the rest apply. "Re-run all jobs" of a commented apply applies
nothing: its claim finds the comment taken (§Comment-ops, "Reactions and the
comment claim"). "Re-run failed jobs" does
not re-run `detect`, so its `lock` job tries the same cells again; on a one-lane
run the re-run `entry` takes no lock, and every cell refuses at its pre-apply check.

The review decision has the same race: `review` and `detect` each read it, and
`lock` compares the two, case-sensitive, before it takes any lock. When they
differ or either is empty it refuses the run with ``the review decision changed
while this run started (review read '<review decision>', detect read '<detect decision>');
comment the same apply command again (after an automatic apply, `shipmate apply`,
which can also apply other environments' pending cells)``, and no cell applies.
The new command reads the decision afresh.

**Limit: every env-level is locked up front.** The lock step acquires the cells of
every env-level before the first stage is released. When an earlier level fails, the later
levels are skipped, and their cells stay locked to this pull request until it
merges or closes, or another pull request evicts them with
`shipmate unlock <env> --evict`.

**Every apply cell runs a pre-apply check.** "Re-run failed jobs" re-runs the failed
stage jobs and neither `detect` nor the `lock` job, and a first attempt's stage can wait hours
on an environment approval. So on every attempt each apply cell first runs
the pre-apply check, read-only, after the App-key refusal (for an early cell,
also after the wait for its release) and before its checkout and cloud credentials. It refuses unless the pull request holds the
cell's lock (an eviction, or a release after a close, takes it away), with
`` apply aborted for `<env>` / `<stack>`: pull request #<pr> no longer holds its
cell lock (<why>); comment the same apply command again (after an automatic apply,
`shipmate apply`, which can also apply other environments' pending cells) to lock it
or name its holder ``,
unless the pull request is open at the applied head, unless the run attempt is
`1`, unless the base branch's tip,
read from its ref, is still the one detect read, whatever the stack, and unless the
cell's newest apply check still records the wave row's plan run and plan-text digest
and is no behind record (§`apply_mode: auto`, Wave re-check, for the texts).
In an `auto` run it also runs the `auto` checks that §`apply_mode: auto`, Wave
re-check, lists. Mergeability is not re-read: a base move refuses already. A
read that fails refuses with
`` apply aborted for `<env>` / `<stack>`: could not confirm <what> (<why>); push,
or comment the same apply command again (after an automatic apply, `shipmate apply`,
which can also apply other environments' pending cells) ``, a newer plan run's refusal
names the remedy for a run that published a plan and for one that did not
(§`apply_mode: auto`), and each other `auto` mismatch names itself and its
remedy; a closed pull request refuses with `nothing applies`. A refused cell
gets no cloud credential, and the apply result comment gives it the refusal, less
its `apply aborted for` prefix, as the blocked reason, or `could not confirm the
pull request still allows this apply (see the job log)` when no refusal arrived.

**The post-merge run's `detect` reads no lock;** its `summary` lists the merged
pull request's locks to release them. A release that lists the merged head's
checks and deletes without failure keeps only the merged pull request's locks
on cells whose apply check is still pending on that head, so a cell the merge
left with no apply check keeps no lock. A release whose check listing fails
sends no delete and fails `summary`. A delete it cannot confirm fails `summary`
too (the write may still have landed); a re-run reconciles the refs that remain
(Lifecycle, `merge`). The recovery pull request's `shipmate unlock <env> --evict` releases those locks
([`docs/troubleshooting.md`](docs/troubleshooting.md) §post-merge refused: not
applied before this merge).
`--evict` is environment-wide: in `<env>` it deletes every other pull request's
lock, an unknown holder's included, on the cells whose apply check is pending
on the evicting pull request's head (failed and cancelled included), so the
comment comes after its plan has published them, and it releases a merged pull
request's leftover locks on those cells too. It refuses with a `🔴 refused:`
reply, releasing nothing, when a holder is stacked on the evicting pull request
or its walk needs more than 20 pages, or when the evicting pull request is a drift
pull request and a holder is open, and with a `🔴 failed:` reply while a
holder's run that may still apply is live (§Comment-ops).

**Release is reconciled, not queued.** On a merge, each run of the `release`
job and of the post-merge run's `summary`, re-runs included, deletes each lock
the merged pull request holds whose cell has no pending apply check. The
post-merge run's release step runs whenever `post-merge-detect` found the merged
pull request, whether or not `detect` refused, so either job alone releases
every such lock, although the run applies no cell. The `release` job alone handles a close
without merge and a merge that starts no post-merge run. A post-merge run
cancelled or failed in its delete leaves a lock its re-run still releases.

**Failure.** A lock read or write that fails refuses, in `apply-run.yml`'s
`detect`, `apply-run.yml`'s `lock`, a one-lane run's acquiring `entry`, each apply cell,
the `release` job, the post-merge run's release step (whose failure fails the post-merge run's
`summary`) and `--evict`. A holder's pull request read or a listing read its
walk needs that fails refuses `--evict` before any delete, unless the pull
request's head branch is the default branch, where no holder is read for
stacking, or it is a drift pull request, where a failed read of the holder's state
refuses instead; a runs listing of the live-run check, or that check's own holder
read, that fails refuses too. A release and an eviction continue past a delete
that refuses, then fail naming each lock left held. A failed release stays owed
until a re-run of that job succeeds, except one refused over a merged head's
App check listing past 50 pages, which every re-run refuses again (Lifecycle,
`merge`). The plan comment's marker alone degrades: a lock read that fails
there warns, and the comment marks no cell; a holder whose walk
is cut short warns, and the comment says it cannot tell whether it is stacked. On
a drift pull request only a holder whose state cannot be read warns, and the
comment offers no eviction where it holds a changed cell.

**Permissions.** `apply-run.yml`'s `detect` and each apply cell
read locks with their `GITHUB_TOKEN` at `contents: read`. `plan.yml`'s `publish`
or `summary` reads them, each holder's pull request (once per distinct holder) and the
listings its walk needs (up to 20 pages per holder in every plan summary, each
read once with no retry, and a page read for one holder is not read again
for another), with the App token it already mints; `--evict` reads
the same way with its own App token, retrying a transient failure, and that
token also requests `actions: read` to list the live runs of the consumer's
workflow (a subset of the App's `actions: write`, so no re-approval). Every lock write mints an App token with `contents: write`
in a job bound to `shipmate-engine`: `apply-run.yml`'s `lock`, a one-lane run's
acquiring `entry` in `stage.yml`, `release.yml`'s
`release`, `post-merge.yml`'s `summary` and `comment-ops.yml`'s `ops`.
The acquiring job also requests `checks: read`, to read the merged
head's apply checks in its close check (a subset of the App's `checks: write`,
so no re-approval). An
installation that has not accepted `contents: write` fails each of those
mints, so every `shipmate apply` refuses at its lock step (`docs/github-app.md`
§Re-approve after permission changes).

## `apply_mode: auto`

An environment whose entry holds `apply_mode: auto` applies after its autoplan,
with no comment, except on a drift pull request (§Drift pull requests). The entry
must also hold `review: false` (§Refusals): an
`auto` apply starts after an autoplan, so there is no approving review to wait for. A
bare and a targeted `shipmate apply` reach an `auto` environment as they reach a
`bare` one.

**Dispatch.** After it writes the gate, the job that publishes the plan (`publish`
or `summary`, §Post-plan topology) dispatches
`.github/workflows/shipmate.yml` with exactly `{verb: "auto", ref: <head sha>,
pr_number: <n>}` when all of these hold:

- the run was not superseded, and its head is still the pull request's: neither
  the publish hold's head read nor the plan comment step's found the pull
  request moved past it, and no newer plan run of the head refused it
  (§Plan comment);
- the run is a `pull_request_target` run, an autoplan, on its first attempt: a
  `shipmate plan` run and a re-run dispatch nothing;
- the event payload's `action` is `opened`, `synchronize` or `ready_for_review`:
  a push, or the click that marks the pull request ready for review. An autoplan
  started by reopening the pull request, by changing its base branch, or with an
  unreadable payload, dispatches nothing, and `shipmate apply` applies it;
- the event payload's `pull_request.draft` is not `true`: a push onto a draft
  dispatches nothing and logs "this plan's push landed on a draft; the run that
  marking it ready started decides the auto apply";
- the pull request is not a draft;
- the gate is `pending` over a completely published plan with an apply check
  pending;
- a changed cell of this run is in an `apply_mode: auto` environment of the
  default branch's table;
- this run is the head's newest autoplan run, the check the `auto` run's
  provenance check repeats. A run whose jobs show it skipped the `plan` route, a
  title or body edit or a close, is passed over; one whose route its jobs do not
  yet show counts. A ready-for-review run of the same head is the newest unless
  it completed after deferring to an earlier plan (§Post-plan topology,
  `defer`). So a push run of a head marked ready for review while it ran starts
  no `auto` run: the ready-for-review run is still waiting behind it, and
  decides the `auto` apply of this run's plan when it defers to it (Deferred
  dispatch, below). A newer run logs `autoplan run <id> of <head> is newer than
  this run; no auto apply started; comment shipmate apply to apply`. A listing
  that holds no run as new as this one lags it, and this run counts as the newest,
  with the warning `autoplan run <id> of <head> is not listed yet; this run is
  treated as the newest, and the auto apply's own provenance check refuses if it
  is not`; a failed or
  malformed listing dispatches nothing, warns, and posts one reply, ``🔴 failed:
  auto apply not started: the autoplan runs of this head could not be read;
  comment `shipmate apply` ``, or the reply of the next condition when that one
  does not hold. An autoplan created after this read still makes
  the `auto` run refuse;
- in `summary`, `publish` cannot have started the `auto` apply: it was skipped,
  or it stopped before it wrote the plan comment. When every other condition
  holds, or the autoplan runs could not be read, but `publish` was lost, cancelled or failed later, `summary` dispatches
  nothing and posts one reply, ``🔴 failed: an auto apply may have started: the
  job that publishes this plan early ended before it could tell; check the
  Actions tab for an apply run of this pull request before commenting
  `shipmate apply` ``.

**Deferred dispatch.** When a ready-for-review run defers to the push run's
published plan (§Post-plan topology, `defer`), its `defer-auto` job sends the
same body for that plan when all of these hold:

- the run is the first attempt of a `pull_request_target` `ready_for_review`
  run of a pull request that is not a draft and not from a fork, its `defer`
  named the earlier plan run, and that run did not record that no
  `auto` cell changed (§Post-plan topology, `summary`). On a branch whose name
  starts `shipmate/drift/`, that run recorded that one did;
- the head's newest `shipmate / gate` is `pending`, names that plan run, and is
  not that run's publish hold;
- a queued apply check of that plan run that is no behind record and names the
  event action `opened`, `synchronize` or `ready_for_review` is in an
  `apply_mode: auto` environment of the default branch's table;
- the head's autoplans resolve to that plan run as the plan and this run as its
  authorizer (Provenance, below);
- this run's actor, the clicker, passes the autoplan actor check (below): a bot
  or a clicker without write access dispatches nothing.

A failed condition logs `no auto apply dispatched: <reason>` and dispatches
nothing. Past that change, a provenance mismatch posts no reply only when the
head's autoplans resolve, as the authorizer, to a newer run that took over the
decision: its `shipmate / plan / defer` job is listed `queued`, `waiting`, `pending`,
`requested` or `in_progress` and has not ended, or ended `success`. A newer run whose
`shipmate / plan / defer` job ended `skipped`, `cancelled` or `failure`, or is not
listed, has not taken over: a reopened or other non-ready run skips `defer` and
states its own auto line in its plan comment. Accepted limits, both without a
reply: a newer ready-for-review run cancelled after its `defer` job succeeded,
and a newer run whose `defer` job is listed but has not ended and that
later does not succeed (skipped, cancelled or failed; a reopened run states its
own auto line). Any other mismatch, such as a
listing that does not show this run yet, posts one reply, ``🔴 refused: auto apply not started:
the autoplans of <head> resolve to plan run <id> authorized by run <id>, not plan
run <id> authorized by this run <id>; comment `shipmate apply` ``, and a listing
that holds no autoplan run of the head replies ``🔴 refused: auto apply not
started: no autoplan run of <head> is listed yet; comment `shipmate apply` ``.
When the clicker's check refuses on a permission it read, a change already called
for an auto apply, so it also posts one reply, ``🔴 refused: auto apply not
started: <reason>``, the autoplan actor check's reason as worded below. The `auto` run applies the push run's plan, authorized as the clicker.
Accepted: a ready click on a pull request that was not a draft, landing while
the push run publishes, can make both runs dispatch. Both `auto` runs start and
post a result comment, the second after the first ends in the pull request's
apply queue, and the second never applies a cell the first attempted
(Attempted cells, below): it applies none after a full apply, holds the cells
the first left failed, cancelled or not run, or refuses as the first did.
A read that fails before a change of an `auto` environment is known warns, and
replies when the deferred-to plan published that an `auto` environment changed
(`yes`, §Post-plan topology, `summary`); it warns with no reply only when that
plan published neither. A failed autoplan listing, or a clicker's permission
that could not be read, warns and posts the reply whatever the plan published.
The reply reads
``🔴 failed: auto apply not started: what decides it for this ready-for-review
run could not be read; comment `shipmate apply` ``. A failed `python-yaml`
step posts the same reply under `yes`. Further limits without a reply: a
failed `verify-app-key` step, which runs before any token exists, and a failed
mint of the token the decision reads with, which leaves the reply none. A failed dispatch replies as
below. Only a failed `verify-app-key` or `python-yaml` step ends `defer-auto`
`failure`, and the run still ends `success`; a failed decision or dispatch warns
or replies and ends `defer-auto` `success`.

The dispatch token is an App token minted for it alone, with `actions: write`. A
failed mint or dispatch warns on the plan run and posts one reply, ``🔴 failed:
auto apply not started: the dispatch failed; comment `shipmate apply` ``, or,
when gh's answer shows a `shipmate.yml` older than the engine, ``🔴 failed: auto
apply not started: the dispatch failed. <remedy>`` with the remedy §Comment-ops
quotes for a failed dispatch. The dispatch retries under the `auto` rule
(§Comment-ops); one that may have started a run warns and posts ``auto apply may
have started: the dispatch answered with an error; check the Actions tab before
commenting `shipmate apply` `` instead, a `⚪` notice when the listing found a
run and `🔴 failed:` when the outcome is undetermined, which a timed-out dispatch
always is. A run that cannot decide (`detect`'s `auto_envs` output missing or
malformed, a cell summary unparseable) warns and posts no reply. Neither changes
the gate.

When an autoplan of a pull request that is not a draft changes a cell of an
`auto` environment that no other pull request locks, but neither a push nor the
ready-for-review click started it (a reopen, a base-branch change or an unreadable event did), its plan
comment says why no `auto` apply follows, under the verdict:
``⚪ auto apply not started: <reason>; push a commit, or comment `shipmate apply`.``,
whatever `command_hints` is. A re-run of such an autoplan keeps the
line: no attempt of it dispatches. A `shipmate plan` run carries no such line: it
cannot tell whether an `auto` apply of the head is running. Known limit: an
autoplan started by closing and reopening the pull request on the same head
while an earlier `auto` apply of it runs shows the line although that apply is
running.

An autoplan started by a push or the ready-for-review click, on its first
attempt, of a pull request the run reads as not a draft (from the event, or from
a re-read when the event says draft), says in its command section instead,
whatever `command_hints` is:
``<env> applies on its own (`apply_mode: auto`); if no apply starts, comment `shipmate apply`.``,
one per changed `auto` environment no other pull request locks (§Plan comment).
The comment is written before the dispatch and the apply's own checks are
decided, so the line can show for an environment that no `auto` apply then
applies. A push that landed on a draft marked ready before the run re-read its
draft flag shows the line too: the run that marking it ready started decides
the `auto` apply, deferring to this plan (Deferred dispatch, above) or, with no
published plan to defer to, planning on its own and deciding the `auto` apply as
any autoplan does.

**What an `auto` run applies.** It passes `apply.yml`'s `run` condition, waits in its
pull request's apply queue and passes `apply-run.yml`'s `review` as any apply
dispatch does (§Comment-ops). `detect`, which runs beside `review`, runs the
bare form over the pending cells of the `auto` environments. Every other pending
environment counts as not fully applying, so its `needs` successors are
skipped. A pending environment that is neither `auto`, `targeted` nor held is
left for a bare apply (`bare_envs`) and named in the result comment. Review
holds, cell locks, waiting cells and `targeted` exclusions are the bare form's.

`detect` refuses the run before any wave in these cases. Each refusal reading
`auto apply refused:`, except the moved head's, a drift pull request's and a
counted newer plan's, ends
``Comment `shipmate apply` on the pull request to apply it.``

- **Actor.** The run's `github.actor` and `github.triggering_actor` must each
  equal `<slug>[bot]`, compared whole, where `<slug>` is the shipmate App's
  slug, taken from its check runs on the head other than `shipmate / apply run`
  and `shipmate / plan run`; a head with no such check refuses:
  ``auto apply refused: no check run on the head is authored by the shipmate App,
  so its bot login is unknown. Comment `shipmate apply` on the pull request to
  apply it.`` A `GITHUB_TOKEN` dispatch runs as `github-actions[bot]`, which
  `apply.yml`'s `run` condition passes and this check refuses:
  ``auto apply refused: the run's actor is '<actor>', not the shipmate App: only the
  App dispatches an auto apply, after an autoplan. Comment `shipmate apply` on the
  pull request to apply it.`` A human's "Re-run all jobs" of an `auto` run makes the
  human its triggering actor, so the re-run refuses:
  ``auto apply refused: the run's triggering actor is '<triggering actor>', not the
  shipmate App: a re-run of an auto apply never applies. Comment `shipmate apply` on
  the pull request to apply it.`` "Re-run failed jobs" keeps the passed
  `detect`, so each wave cell's pre-apply check refuses any run attempt but
  `1`, of an `auto` run as of any apply run (§Apply check lifecycle):
  ``an apply is never re-run (run attempt '<n>'): comment the same apply command
  again (after an automatic apply, `shipmate apply`, which can also apply other
  environments' pending cells)``.
- **Mergeability.** With a pending cell in an `auto` environment neither held
  nor `targeted`, `detect` reads the pull request
  until GitHub reports `mergeable` as non-null, at most 12 reads 5 s apart.
  Every read refuses when the head is no longer `ref`: the new head's autoplan
  decides its own apply. A drift pull request (§Drift pull requests) refuses:
  ``auto apply refused: a drift pull request applies only on a comment; comment `shipmate apply <env>`.`` A read with no head branch, or on a
  branch named like one with no default branch or changed file count, refuses: `auto apply
  refused: shipmate could not tell whether pull request #<n> is a drift pull
  request.` The same-repository, draft and mergeable apply
  requirements then decide in their comment-time wording, except that the draft
  and still-computing refusals end ``comment `shipmate apply` ``. A `mergeable`
  still null after the last read refuses as still being computed.
- **Base tip.** The base branch's tip is read from the branch ref, never from
  the pull request's `base.sha`: on a probed pull request `base.sha` kept the
  old tip for 20 s and more after a push to the base, while the branch ref
  answered the new tip at once. An unreadable tip refuses.
- **Provenance.** Every cell to apply must record one plan run, and it must be
  the newest `pull_request_target` run of `shipmate.yml` on the head whose jobs
  do not show it skipped the `plan` route, every page of the listing read, or,
  when that run is a ready-for-review run whose jobs show it deferred, running
  or completed `success`, the newest earlier run it deferred to; that run's
  `event` must also be `pull_request_target` and its `head_sha` the head. Cells of
  different plan runs refuse: ``auto apply refused: the cells to apply record
  different plan runs (plan run <n>: <cells>; plan run <m>: <cells>), so no one
  autoplan planned them all. Comment `shipmate apply` on the pull request to apply
  it.`` A
  `shipmate plan` run is a `workflow_dispatch`, never in this listing, so a cell
  whose newest plan record names one refuses the run as ``plan run <n> is not
  the newest autoplan of the head (run <m> is)`` or, with no autoplan of the
  head listed, ``plan run <n> is not listed, and no autoplan run of the head is
  listed``; `shipmate apply` applies it under the comment-time requirements. A
  newer autoplan of the head that published no apply check refuses it too, which
  the record-based binding of the bare and targeted forms cannot see
  (§Apply-match fingerprint). Every cell's record must also name the event
  action `opened`, `synchronize` or `ready_for_review`: a reopen or base-change
  autoplan of the head dispatches nothing yet becomes its newest autoplan. A
  record with no action refuses too: ``auto apply refused: the plan records
  of <cells> name no event action that starts an auto apply (opened, synchronize or
  ready_for_review).`` A plan run whose event payload said draft, a push onto a
  draft, writes `"draft":true` into each of its apply checks' `external_id`
  records; the key is written only when true. Such a plan applies only when its
  authorizer is a distinct ready-for-review run of the head, newer than the plan
  run, whose jobs show it deferred; otherwise: ``auto apply refused: the plan
  records of <cells> say their plan's push landed on a draft, and no
  ready-for-review run of the head that deferred to plan run <n> is listed, so
  nothing authorizes it.`` The wave pre-apply check repeats both on the cell's
  newest record, the draft one as ``apply aborted for <where>: the plan records
  of <cells> say their plan's push landed on a draft, and no ready-for-review
  run of the head that deferred to plan run <n> is listed, so nothing authorizes
  it; comment `shipmate apply` on the pull request``.
- **Newer plan.** Once provenance passes, `detect` lists the
  `workflow_dispatch` runs of `shipmate.yml` through a `created` filter from the
  plan run's `created_at`, the same second included, every page and status, and
  counts each run of this pull request's `shipmate plan`, by any actor, whose id
  is greater than the plan run's. Ids decide, not times: two runs can share a
  second. A run's title must parse as `shipmate · plan pr=<n> ref= comment=<comment>`
  or, failing the parse, start `shipmate · plan pr=<n> ` (a hand dispatch that
  names a ref). Any actor counts because `plan.yml` checks no dispatcher: a
  human's `verb: plan` dispatch plans and publishes records as the App's does,
  so applying the older plan under it would apply what the reviewer no longer
  sees. A live run refuses:
  ``auto apply refused: shipmate plan run <m> of this pull request is <status>
  and newer than plan run <n>, which this auto apply applies; wait for it to
  finish, review its plan if it published one, then comment `shipmate apply`;
  if it published none, comment `shipmate plan`.`` `<status>` is the listed
  status with `_` as a space. A completed run refuses when its latest attempt
  lists one `plan / detect` job concluded `success`, whatever the run's
  conclusion, since a failed plan run may have planned and published no record:
  ``auto apply refused: shipmate plan run <m> of this pull request planned
  after plan run <n>, which this auto apply applies; review its plan if it
  published one, then comment `shipmate apply`; if it published none, comment
  `shipmate plan`.`` A
  completed run that never reached `detect` or skipped it, or whose jobs
  listing is complete and empty (cancelled while queued, a startup failure),
  does not count. Runs are judged in id order and the read stops at the first
  that counts. It cannot rule a newer plan out, and refuses with ``auto apply
  refused: the shipmate plan runs of this pull request could not all be listed,
  so a newer one may exist. Comment `shipmate apply` on the pull request to
  apply it.``, when:
  - a page of the listing, or of a completed run's latest-attempt jobs listing,
    fails or is malformed;
  - either listing returns another number of entries than its `total_count`
    advertises, or runs past 10 pages of 100;
  - a listed run has no int id or no string title;
  - a judged run's `status`, or a completed one's `conclusion`, is not a string;
  - a completed run's `run_attempt` is not an int, or its jobs carry another
    attempt;
  - its jobs list two `shipmate / plan / detect` jobs, or one that has not ended (listed
    `completed`, or cancelled before a runner took it) or one with no non-empty
    string `conclusion`;
  - the plan run's `created_at` is not a whole-second UTC time (GitHub answers a
    malformed `created` filter with an empty listing, so nothing is read).

  Known limit: the read is a point in time; a run dispatched in the seconds
  before it can be missing from the listing, and a re-run of a plan run created
  before the plan run is outside the window. Each wave cell repeats the check
  over the same window (§Wave re-check).
- **Autoplan actor.** The authorizing run's `actor` must equal its
  `triggering_actor` and must have write access. A run that lacks either login
  refuses: ``not authorized: the autoplan run names no actor or no triggering actor
  login, so who started it is unknown; a writer comments `shipmate apply`.`` The actor is the pusher of a
  push onto a ready pull request, the clicker of a ready-for-review run that
  planned, or the clicker of a ready-for-review run that deferred to the plan
  (Provenance, above). A re-run of the autoplan keeps `actor` and names the
  re-runner as `triggering_actor`, so it refuses: ``not authorized: the autoplan
  ran as @<actor> but was triggered by @<triggering actor>, so it was re-run,
  and auto authorizes only the push or ready click itself; a writer comments
  `shipmate apply`.`` A re-run by the same login passes, but only a first
  attempt dispatches. The permission is read with the `detect` job's
  `GITHUB_TOKEN` and decided by the function that decides a commenter: ``not
  authorized: `shipmate apply` needs write access to this repository, and the
  autoplan's actor @<login>'s permission is `<permission>`.`` for `read` and
  `none`, and ``... and GitHub reported the autoplan's actor @<login>'s
  permission as `<permission>`, which this engine does not admit.`` for any
  other value. An unreadable permission ends ``push again, or a writer comments
  `shipmate apply`.`` A actor whose login ends `[bot]` refuses without a read:
  ``not authorized: the autoplan was started by @<login>, a bot account, which
  auto never authorizes; a writer comments `shipmate apply`.``

With no cell to apply, neither the autoplan listing nor the autoplan actor is read.

**Overlap.** A cell `detect` would apply is held when merging the base tip into
the head changes its stack, directly or through a module it sources on the
merged tree. Terramate's change detection runs once: on the merge of the base
tip into the head (`git merge-tree`), committed as a child of the head and
checked out in one worktree, from the head. The merge-tree step drops every
inherited `GIT_*` variable, ignores the runner's global and system git config
and system and XDG attributes, and pins `merge.renames=true`,
`merge.directoryRenames=conflict`, `merge.renameLimit=32767`,
`merge.default=text` and an empty `core.attributesFile` on its command line
against repository config; `safe.directory=*` disables the ownership check for
this step, because the isolation drops the runner's exemption. The merge step's
own `commit-tree`, `git diff` and `git worktree add`, and the listing's git and
Terramate calls, run with normal config; `git worktree add` sets
`GIT_LFS_SKIP_SMUDGE=1`, so Git LFS content is not downloaded, and a worktree
that cannot be removed afterwards draws a `::warning::` naming it, never a
refusal. The engine checkout's `.git/config` and
`.git/info/attributes` and the consumer's tracked `.gitattributes` (for example
`merge=union`) still shape the merge, as the consumer chose. Detection is
skipped when the base changed no file since the merge base of the base tip and
the head. A stack is not held for a base change the branch already holds, which
changes nothing in the merge. A base edit of a file in a stack the branch
renamed is held, or refused as a conflict when git does not pair the rename
(below its similarity threshold, a modify/delete conflict); a base delete of
that file, or a base rename of it to another path, is a merge conflict. A merge
conflict anywhere in the repository, not only in a stack, refuses the whole run
before any checkout, a file the base added under a directory the branch renamed
included: the pull request's mergeable flag is read before the base tip, so a
base commit landing between the two reads can conflict. When the merge conflicts
or the listing fails, `detect` refuses with ``change detection on the merge of
the base into the branch failed: <cause>. Update the branch from the base and
push.`` and nothing applies; `<cause>` is git's conflict lines, or the failed
step's error. Terramate lists only the stacks the merge still has, so a stack
whose own files (not a nested stack's) the merge deletes or renames away from
the head is held too. A held cell's plan was made without the base's change. A held cell
is not applied: its apply check and the gate stay pending, it stops its
environment's `needs` successors as a locked cell does, a cell that runs after
it waits, and the result comment names it with ``⚪ held, the base changed these
stacks after this branch left it: <cells>. Update the branch from the base and
push.`` The push re-plans, and its autoplan
dispatches again. A cell whose newest apply check is a behind record (its plan
found that the base changed its stack after the branch left it) is held the same
way and named on the same line.

**Attempted cells.** A cell `detect` would apply, neither locked nor an
overlap cell, and not waiting (§Env apply order), is held when its newest App
apply check shows that an earlier apply run attempted it and did not apply it: the check is not `in_progress` and its
title differs from the one its plan record holds (a completion retitled it
`Failed: <error>`, `Cancelled`, `Not run` or `Not applied (<conclusion>)`);
it is `completed` `stale`, which GitHub sets on a check left incomplete for 14
days; or it is `in_progress` under another apply run that ended without
applying it. An `auto` run never retries a cell unattended. A held cell is not
applied: its apply check and the gate stay pending, it stops its environment's
`needs` successors as a locked cell does, a cell that runs after it waits, and
the result comment names it with ``⚪ held, an earlier apply run did not apply
these cells: <cells>. Comment `shipmate apply` to retry.`` A refusal over
another check of the cell (§Apply check lifecycle, In-progress checks) still
refuses the run. A bare or targeted `shipmate apply` retries the cell.

**Behind the base, bare and targeted.** A bare or targeted `shipmate apply`
selects the cells it would apply: a bare apply's pending cells in environments
neither held for review nor `targeted`, a targeted apply's pending cells of its
environment. With a selected cell, `detect` reads the pull request once and the
base tip from the branch ref, and runs the change detection above over the
selected cells' stacks, before any lock read. When it holds a selected cell, or
a selected cell's newest apply check is a behind record, the whole run refuses
with ``apply refused: <n> cell(s) behind <base> (<stack> / <env>, ...); update
the branch from <base> and push.``, and nothing applies; the result comment
names the cells on ``⚪ not applied, behind <base>: <cells>. Update the branch
from <base> and push.`` (§Apply result comment). A merge conflict refuses as
above. A pull request or tip read that fails refuses with ``apply refused: could
not read the base tip of pull request #<n> (<why>); comment the same
command again.`` A cell that is not selected is not checked. `detect` checks out the
head's full history, blobless, on every form.

**Plan base.** Each apply check's plan record holds `base`, the first 8 hex
characters of the SHA-256 of the base branch name its plan was made against;
a plan summary given no base branch publishes no apply check (``SHIPMATE_BASE_REF
is empty: an apply check must record the base branch its plan was made against;
this run publishes no apply check``). A bare, targeted or `auto` apply's `detect`
reads the pull request's base branch with the base tip and refuses the whole run
at the first selected cell whose newest record holds no `base`, or another base
branch's: ``apply refused: <stack> / <env>: its plan records no base branch; push
a commit to re-plan`` or ``apply refused: <stack> / <env>: planned against a base
branch other than <base>; push a commit to re-plan``. A run that read no base
branch refuses with ``apply refused: no base branch was read for the pull
request, so no plan record can be checked against it``. A base-change plan run
re-publishes the apply checks of the cells it plans; the check of a cell outside
its changed set stays `queued` with the old base, so a bare or targeted apply
that selects it refuses until a push re-plans the head. The post-merge run reads
no `base`: it compares the merged tree instead (below).

**Merged configuration.** When the merge commit is not the reviewed head, the
post-merge run's `detect` lists the stacks whose configuration in the merged tree
differs from the head: the stacks Terramate's change detection lists for the
merged tree against the head, and every stack that owns the old or new path of
a file the merge changes. It refuses when a cell of the merge, its apply check
done or not, is in one: ``post-merge refused: <stack> / <env>, ...: the merged
configuration differs from the reviewed head <sha> (the base changed this
stack).`` (``these stacks`` for more than one stack), followed by the other
cells the merge left unapplied and the new pull request that
plans them all afresh. Neither the reviewed plan nor an apply before the merge
matches the merged configuration. A failed fetch, commit, diff, checkout or
listing refuses with ``the post-merge run could not compare the merged
configuration with the reviewed head: <step> failed (<why>). Re-run the
post-merge run.`` A stack
Terramate lists only because the base deleted a stack nested under it is
passed over only when the merge diff is nothing but the deletion of nested
stacks' own files; when the merge changes, adds or renames any other path too,
the parent of the deleted stack refuses although its own configuration did not
change. Such a refusal names the parent and no
file of it changed in the merge ([`docs/troubleshooting.md`](docs/troubleshooting.md)
§A post-merge run refused a cell whose merged configuration differs from its reviewed head).

**Merge mapping.** When two pull requests record the merge commit as their
merge commit, the post-merge run's `detect` refuses:
``<sha> is the merge commit of more than one pull request (#<a>, #<b>), so the
post-merge run cannot tell whose apply checks to read; a re-run
reads the same. Open a pull request that changes the stacks whose apply checks
are pending on their heads, comment shipmate unlock <env> --evict on it for each
environment, then apply it``. When an entry of `commits/<sha>/pulls` is an object
with no base repository, it refuses with ``could not read which pull request
merged <sha>: commits/<sha>/pulls lists #<n> with no base repository; the post-merge
run reads no apply check. A re-run reads the same listing unless GitHub changes it: open a new pull
request that changes the stacks <sha> changed and apply it before merging it`` (`entry <i>` in place of `#<n>` for an entry
with no integer number). When any other read of which pull request merged it
fails or answers malformed, it refuses with ``could not read which pull request
merged <sha>: <cause>; the post-merge run reads no apply check. Re-run the
post-merge run; a transient read succeeds``; a cause that repeats on a re-run takes the remedy of the
merge-commit-of-more-than-one-pull-request refusal above. Each refusal writes no
gate, releases no cell lock and replies nowhere
([`docs/troubleshooting.md`](docs/troubleshooting.md) §`<sha> is the merge commit
of more than one pull request ...`, §`could not read which pull request
merged <sha>: ...`).

**`needs` predecessors.** An `auto` environment whose `needs` predecessor does
not fully apply this run is skipped, its checks pending, and the result comment
names the predecessor with its remedy by kind: `` `shipmate apply <pred>` `` for a
`targeted` one, an approving review for a held one, followed by
`` `shipmate apply <pred>` `` when it is also `targeted`, `a cell of it does not
apply this run; see its line below` for one holding a locked, overlap, attempted
or waiting cell, and `shipmate apply` otherwise (§Apply result comment).

**Wave re-check.** Every wave cell's pre-apply check (§Cell locks)
refuses unless the run attempt is `1`, the base tip, read from the branch ref,
is still the one `detect` read, and the cell's newest apply check still records
the wave row's plan run and plan-text digest and is no behind record. Each
`auto` wave cell also refuses unless the wave row's plan run is the plan run
`detect` bound, the plan run `detect` bound is still the
head's newest autoplan, a `pull_request_target` run of the head, and the run the
cell's newest plan record names, that record names an event action that starts an
auto apply (`opened`, `synchronize` or `ready_for_review`), a record saying its
push landed on a draft is still authorized by a ready-for-review run that deferred
to its plan, the pull request is still not a draft, no newer
`shipmate plan` run of the pull request counts (the Newer plan check above), and
the autoplan actor still passes the autoplan actor check above. The cell lists the plan runs created
since the plan run's `created_at`, the window `detect` read, not since the apply
run's: a plan run `detect` listed as ended can be re-run while the wave waits,
keeping its `created_at`, and one missing from `detect`'s lagging listing shows
here. It sees the `shipmate plan` runs of the pull request created at or after the
plan run, with a greater id: such a run refuses the cell while it is live, and
once completed when its `shipmate / plan / detect` job succeeded, as at `detect`. A
counted live plan refuses with ``apply aborted for `<env>` / `<stack>`:
shipmate plan run <m> of this pull request is <status> and newer than plan
run <n>, which this auto apply applies; wait for it to finish, review its plan if it
published one, then comment `shipmate apply`; if it published none, comment
`shipmate plan` ``, a completed one with ``apply aborted for `<env>` /
`<stack>`: shipmate plan run <m> of this pull request planned after plan
run <n>, which this auto apply applies; review its plan if it published one, then
comment `shipmate apply`; if it published none, comment `shipmate plan` ``, and
a check that cannot rule one out (the causes above) with
``could not confirm no newer shipmate plan run of pull request #<pr> (the
listing is incomplete)``. Known limit: a plan dispatched after a cell's check,
one missing from a listing read seconds after its dispatch, and a re-run of a
plan run created before the plan run, at `detect` or at the cell, do not stop
that cell. A bare or targeted cell lists no plan runs, and its pre-apply check
reads the record once, so a `shipmate plan` run the apply did not wait for (a
plan comment or a hand dispatch after `detect`'s last listing, or one missing
from it) binds the cell to its record only when it publishes before the cell's
check: the cell then refuses with the changed-record text below. One that
publishes later leaves the cell to apply the record `detect` bound. Nor
is a plan run that ends between the apply comment and `detect`'s first listing
(through the wait for the pull request's earlier apply runs, unbounded behind
an approval hold) waited for: `detect` binds the
cells to its records, which the pre-apply check then finds unchanged. The base
comparison is whole-branch, whatever the stack: a wave cannot run Terramate's change detection before its
credentials. It fails closed, so any base merge, whatever stack it changed,
refuses a wave still waiting on its approval, with ``apply aborted for `<env>` /
`<stack>`: the base branch moved from <a> to <b> since this apply was detected;
this cell and every later wave and environment level of this run are not
applied. Update the branch from the base and push, then apply again``. A base
merge during a running bare apply so refuses every later wave and environment
level, and leaves the run half-applied until the branch is updated and applied
again, whose `detect` runs the per-stack check. A changed record refuses with
``apply aborted for `<env>` / `<stack>`: the cell's newest apply check no longer
records plan run <n> (it records <plan run m, no plan run, or plan run n with
another plan-text digest>); <remedy>``, and a
behind record with ``... (it records a behind check); update the branch from the
base and push``. `<remedy>` is ``review the plan of run <m>, then comment
the same `shipmate apply` command`` when the record names another plan run and a
plan-text digest, ``review its plan, then comment the same `shipmate apply`
command`` when it names plan run `<n>` with another digest, and ``comment `shipmate
plan`, review, then apply`` when it names no plan run or no digest. An `auto`
cell reaches only the cases of its own plan run, another digest or no digest,
and its review remedy reads ``review its plan, then comment `shipmate apply` ``. A
record that names the plan run but no `base`, or another base branch's (Plan
base, above), refuses with ``apply aborted for `<env>` / `<stack>`: its plan
records no base branch; push a commit to re-plan`` or ``apply aborted for
`<env>` / `<stack>`: planned against a base branch other than <base>; push a
commit to re-plan``, before the `auto` provenance checks. An empty base tip, plan run or
digest refuses the cell before any read.

**Visibility.** An `auto` run posts the apply result comment as a bare apply
does, under `### shipmate apply`, also when it applies nothing: its verdict and
lines name why, and a run that applied nothing and left a pending environment
for a bare apply, a `targeted` one or a skipped one is never `🟢` (§Apply result
comment). A
`detect` refusal shows in the comment's error fence. Under the verdict line, the
comment says ``dispatched as an `apply_mode: auto` apply``. When `detect` wrote
the authorizing autoplan's actor (the opener for `opened`, the
pusher for `synchronize`, the clicker for `ready_for_review`), the line goes on
`` , after an autoplan triggered by @<!-- -->`<login>` ``: the login sits in a
code span after `@<!-- -->`, so it mentions nobody. `detect` writes the login
only when it ends with a cell to apply, so a refusal anywhere in `detect`, the
autoplan actor check included, leaves it out.

**Permissions.** `entry.yml`'s `auto` and `apply` jobs grant
`pull-requests: read`: `detect` and the wave pre-apply check read the pull
request, and a called workflow cannot exceed its caller's permissions.

## Drift pull requests

A drift sweep keeps one open pull request per drifted environment. It re-applies
the default branch's configuration and changes no file.
[`docs/drift.md`](docs/drift.md) covers applying one, what each sweep does with
it, and the cost.

A pull request is a drift pull request when all of these hold:

- its head branch is in this repository and named
  `shipmate/drift/<env>/<run id>-<attempt>`;
- its base is the default branch;
- it changes no file.

A sweep updates one, a run closes one and the `release` job deletes its branch
only when the shipmate App also opened it. The branch name alone decides three
rules: `--evict` with an open holder (§Comment-ops), the plan comment's holder
lines (§Plan comment), and `defer-auto` (§Post-plan topology).

**Texts.** The title is `Drift in <env>: <n> stack(s)`. A sweep that adds a stack
to an open one comments `New drift in <env>: <stacks>.`

**Plan.** The commit message lists the drifted cells of `<env>`, and `detect` plans
those instead of the changed stacks. The newest list among the pull request's
commits counts, so "Update branch" keeps it. A listed cell the tree no longer
manages is not planned, with the notice
`not planned, no longer managed in <env>: <stacks>`. Every other plan
check runs as on any pull request. Once a pushed commit changes a file, or the base
is another branch, the list is ignored and the pull request plans its changed
stacks. `detect` refuses:

- `this drift pull request's commits hold no readable drift record for <env>, so
  shipmate cannot tell which cells to plan. Close it; the next drift sweep opens a
  new one while the drift remains.`
- `shipmate cannot tell which commit of <default branch> this drift pull request
  re-applies. Close it; the next drift sweep opens a new one while the drift
  remains.` The branch has more than one merge base with the default branch, or one
  outside the default branch's first-parent history.
- `the event names no default branch, so shipmate cannot tell whether this drift
  pull request re-applies it. Re-run the workflow.`

**Apply.** It applies on a comment only, whatever the environment's `apply_mode`.
Its plan publishes that no `auto` environment changed (§Post-plan topology,
`summary`), and an `auto` run refuses it (§`apply_mode: auto`). With
`command_hints: true` the plan comment names `shipmate apply <env>` under the
conditions of any pull request (§Environment table). Reviews, cell locks and the gate
work as on any pull request.

**Close.** The plan or apply run that turns its gate `success` can close it, with
the comment ``Closed: this pull request has nothing left to apply for `<env>`.`` The
run closes it only when its close step succeeds and all of these hold, and
otherwise leaves it open:

- this is the run's first attempt;
- the pull request is open at the head the run wrote the gate for;
- the newest `shipmate / gate` on that head is `success`, written by this run;
- no other apply run the App dispatched for it is live, and its runs could all be
  listed.

A later plan of it, such as the run an apply found live or a `shipmate plan`, can
close one left open under the same conditions. The next sweep that plans a cell dispatches
one, unless an apply or a plan of it is queued or running, its runs cannot all
be listed, or the sweep rebuilds it, which starts a plan too. A push the run sees right after closing reopens the pull
request, with a warning in the run log and no comment.

**Branch.** The `release` job deletes the branch of a closed drift pull request,
whoever closed it, when no push moved the branch since and no open pull request is
based on it. A branch kept for either reason stays until someone deletes it.

## Post-plan topology

The consumer's workflow is one file, `.github/workflows/shipmate.yml`: four
triggers, and one job, `shipmate`, with no `if:`, calling engine `entry.yml`,
SHA-pinned. Top-level `permissions: {}`; the job declares its own. It passes
`SHIPMATE_APP_PRIVATE_KEY`, `SHIPMATE_ENCRYPTION_KEY` and `SHIPMATE_SECRETS`
by name (never `secrets: inherit`) and one input, `runs_on`.
Everything a `uses:` line reaches is engine-owned,
SHA-pinned YAML. `entry.yml` routes the event: each of its jobs runs on the
events in its row and calls one engine reusable workflow at `entry.yml`'s own
commit, passing each callee only the secrets it declares.

| event or verb | `entry.yml` job | engine callee |
|---|---|---|
| `pull_request_target` other than `closed`, and `edited` only with a base change, or `workflow_dispatch` with `verb: plan` | `plan` | `plan.yml` |
| `pull_request_target` `closed` | `release` | `release.yml` |
| `issue_comment` | `comment` | `comment-ops.yml` |
| `push` | `post-merge` | `post-merge.yml` |
| `workflow_dispatch` with `verb: apply` | `apply` | `apply.yml` |
| `workflow_dispatch` with `verb: auto` | `auto` | `apply.yml` |
| `workflow_dispatch` with `verb: unlock` | `unlock` | `unlock.yml` |

The drift sweep is not in that file. Each drift workflow file holds one job,
`drift`, with no `if:`, calling engine `drift.yml` from the file's own
`schedule` and `workflow_dispatch` triggers (`docs/drift.md`).

**The consumer job's id is a contract literal.** The job is `shipmate`, with no
`name:` other than `name: shipmate`, and `entry.yml`'s jobs carry no `name:` and
display as their job id; a drift file's `drift` job carries `name: sweep`.
GitHub names a called workflow's check runs `<caller job> / <callee job>`, so
only a consumer job displayed as `shipmate` produces
`shipmate / plan / <env> / <stack>` plan cells and the
`shipmate / plan / publish`, `shipmate / plan / summary`,
`shipmate / plan / facts` and `shipmate / plan / detect` names beside them. Each cell line's `plan` link
resolves by that exact name, and the engine's readers of a run's jobs select by
it. A job displayed as anything else names every engine job outside
`shipmate / `: the readers that decide whether that run planned or deferred
refuse as cannot-tell: an `auto` apply's `detect` and cells refuse, the plan
run's auto apply decision and a ready-for-review run's `defer-auto` dispatch no
auto apply, its `defer` plans the head itself, and a plan run's check of a
moved head dispatches no plan; a dispatched plan's check mirror and the
`shipmate / plan run` check's recheck of the summary job match no job, and
every `plan` link falls back to the workflow-run page. `shipmate doctor` reports a
file with no `shipmate` job calling `entry.yml`, and, while the file pins the
engine commit doctor runs from, any difference from the published fence other
than the `shipmate` job's `uses:`, a non-empty string `runs_on` and a
`name: shipmate` on that job.

**Adopting this topology takes one ungatable pull request.** A
`pull_request_target` run uses the workflow file on the default branch. On the
pull request that adds `shipmate.yml`, the default branch holds no file
declaring the trigger, so that pull request produces no plan run and no
`shipmate / gate`. `scripts/onboard` therefore creates the gate ruleset, where
the plan offers rulesets, only once the file is on the remote default branch, so
that pull request merges without one; re-running `onboard` after the merge
creates it, and every pull request following it gates normally. On a plan
without rulesets (a private repository on GitHub Free) no ruleset is created:
shipmate still publishes `shipmate / gate` through its normal plan path, and
GitHub does not require it before a merge. A ruleset created by hand follows
the same order: create it after that pull request merges.

For a repository migrating from another TACO, that same pull request is
checked by neither system: the outgoing tool's checks are being removed
in it, and shipmate's cannot run on it yet. Review it as the one change nothing
plans.

**Each calling job's `permissions:` block must be a superset of every per-job
block in the workflow it calls** — for the `shipmate` job, the union of what
every engine job requests on any event. A called workflow's permissions are capped at each `uses:`
boundary, so a caller that grants less kills the run at startup: no job, no
log, no annotation, and no `shipmate / gate`. Fail-closed, since the pull
request cannot merge without the gate, but nothing on the run page says why.
The file's top-level `permissions: {}` grants nothing to fall back on, which is
the point: a job that loses its block gets nothing rather than everything the
file granted. Copy
the reference file whole rather than trimming its `permissions:` block.

Nothing matches on the workflow's `name:`. Doctor reads the consumer's
workflow files, including `shipmate.yml`'s wiring and its difference from the
published fence, and reports rather than fails (`docs/troubleshooting.md`
lists the probes).

The file path is still load-bearing, and nothing diagnoses a rename as the
cause: `actions/build-matrix` refuses a checkout that has no
`.github/workflows/shipmate.yml`; `actions/dispatch` sends every commented verb
to that literal filename, naming the verb in the dispatch body, so a renamed
file is dispatched nowhere, and the pull request is at most told that the
dispatch failed (§Comment-ops), with the API's refusal left in the
comment-handling run; and doctor keys on the exact name for its `pull_request_target`
exemption and for its `shipmate.yml` probe, which reads that one path.
Rename the file and planning is refused from that commit on, the `shipmate.yml`
probe reports it could not read `.github/workflows/shipmate.yml`, and the
renamed file starts drawing doctor's own `pull_request_target` warning. Each
symptom surfaces on its own — the refusal names the path it looked for — but
none of them names the rename.

No apply path matches on it to find work already planned: a dispatched or bare
apply reads each cell's plan run from that cell's own apply check, so
a rename strands nothing that was planned before it. It does stop the dispatch
itself, for apply exactly as for plan.

**What each event does to the gate and the plan comment.**

- A push, open or reopen (`pull_request_target` `synchronize`, `opened`,
  `reopened`) of a pull request that is not a draft plans the head: `publish`
  or `summary` writes the `shipmate / gate` status, and the apply checks and plan comment
  §Plan comment calls for. Only a first-attempt push, open, reopen or base-change run cancels the plan run in
  flight. Every re-run of a plan run, a ready run and a dispatched
  `shipmate plan` wait in `plan-<pr>`, and a later arrival replaces a waiting
  run.
- A base-branch change (`pull_request_target` `edited` with a base change) of a
  pull request that is not a draft holds the gate (`retarget`, below) and plans
  the head against the new base as a push does. Any other `edited` run, a title
  or body edit, runs no job.
- A draft's autoplan plans nothing (below).
- A `ready_for_review` run plans the head unless `defer` (below) ends it.
- A dispatched `shipmate plan`, an `on-demand` run, plans the head, a draft's
  included. Every
  check-run its own jobs create attaches to the dispatch ref rather than to the
  pull request, so `summary` mirrors this run's completed `shipmate / plan / `
  checks, except `shipmate / plan / progress`, onto the head commit, the newest
  per name.
- A pull request whose head is in another repository is not planned, and no
  input permits one: `detect` fails outright, before it checks anything out,
  unless the head repository it resolves equals the running repository, and no
  `shipmate / gate` is ever written for a fork head, so the refusal is loud
  rather than an empty matrix (`docs/hardening.md` §Contributors without push
  access).
- A re-run of a plan run waits in `plan-<pr>` (first bullet). A re-run of a
  deferred ready-for-review run defers again (`defer`, below). A `shipmate plan`
  can itself re-run the failed jobs of the autoplan it supersedes (`summary`,
  below).

A failed `detect` or `plan` still produces a red gate with an explanation:
`summary` does not require either to have succeeded. A failed `facts` on an
autoplan writes no gate: `publish`, `summary` and `gate-hold` are skipped, and a
head that carries no `shipmate / gate` cannot merge until a re-plan writes one.

`facts` decides what `publish` and `summary` publish; `detect` reads the same facts itself,
and a `detect` that succeeded on a head or base branch other than `facts`'
publishes nothing. The base is compared by branch name, not commit: a push to
the base branch between the two reads still publishes. On a dispatched run both
read the pull request from the API, so they disagree when the head moved or the
pull request was retargeted between the two reads, or when a re-run of failed
jobs re-ran `facts` beside a `detect` carried from an earlier head or base
branch. Then no cell plans, `publish` and `summary` are skipped, no gate is written,
`gate-hold` logs the notice `this run planned nothing: detect read head <sha>
on base branch <branch>, facts read head <sha> on base branch <branch>; comment
shipmate plan to plan the pull request as it is now`, the run's
`shipmate / plan run` check ends `failure` (§Plan run check) and a commanded
plan gets the ended reply (§Outcome reply). A push that moved the head plans
it; otherwise comment `shipmate plan`.

**Drafts.** On a pull-request event whose payload says draft, the `draft` job
reads the pull request once more and takes its `draft`, and `detect`, `publish`
and `summary` follow that answer, so a pull request marked ready in the seconds
after a push plans that push's head, and the ready-for-review run that follows
plans nothing (`defer`). A failed read, or a `draft` that is not a boolean,
fails `shipmate / plan / draft` with an error naming the cause; `detect` is
skipped and `summary` writes `shipmate / gate` `failure` with the description
"detect failed: could not re-read whether the pull request is a draft; push
again or comment shipmate plan". Any other run takes the draft flag `facts`
resolved. A draft's
autoplan skips `detect` and `plan` and still reaches `summary`, which writes
`shipmate / gate` pending with the
description "the pull request was a draft when this run started, so nothing
was planned; comment `shipmate plan`, or mark it ready". Nothing greens that
status: `gate-refresh` greens only over completed apply checks, and a draft run
creates none. The draft status is written only on a head that carries no
`shipmate / gate` status yet: an existing one is kept, and a failed read of it
writes nothing. The plan comment is left as it is.

**The plan run's jobs.** Engine `plan.yml`'s jobs show as
`shipmate / plan / <job>` checks:

- **`claim`** (a commented `shipmate plan` only) — claims the command comment
  for this run with the App's 🚀 (§Comment-ops, "Reactions and the comment
  claim"). The run plans only when the claim owned the comment or was skipped.
- **`facts`** — resolves the pull request's facts from the event payload,
  reading the pull request through the API only for a dispatched run. Its
  refusals, each with an error naming the cause, include a pull request whose
  facts it cannot read, one from a deleted fork, and one that is not open. Its facts decide what `publish` and `summary` publish.
- **`draft`** (a pull-request event whose payload says draft) — reads the pull
  request's `draft` once more; `detect`, `publish` and `summary` follow its answer
  (Drafts, above).
- **`retarget`** (the first attempt of a base-change run of a pull request that
  is not a draft and whose head repository id is this repository's) — writes
  this run's `pending` publish hold on the payload head in the
  `shipmate-gate-<head sha>` group, unless a newer plan run holds the gate, so
  the head's earlier gate, planned against the old base, stops satisfying the
  required check before anything plans. A failed write fails the job and the
  run: a later ready-for-review run of the head plans instead of deferring to
  it, the readers of a run's outcome read it as not succeeded, and a
  `shipmate plan` does not re-run its failed jobs. Between the base change and
  the hold landing, the earlier gate, green included, still satisfies the
  required check; a merge in that window meets the post-merge run's
  merged configuration compare (§`apply_mode: auto`, Merged configuration),
  which refuses a cell whose stack the new base changed.
- **`progress`** (a `workflow_dispatch` of a head in this repository) —
  starts the display-only `shipmate / plan run` check on the head; `summary` or
  `gate-hold` ends it (§Plan run check). Nothing waits for it.
- **`defer`** (a `ready_for_review` run of a pull request that is not a draft
  and whose head repository id is this repository's) — when the pull request's push run
  planned and published this head while the ready click waited, this run plans
  nothing and posts no plan comment: `shipmate / plan / defer` succeeds with the notice `plan
  run <id> planned and published <sha> (auto environment changed: <state>); this
  ready-for-review run plans nothing`, and `progress`, `detect`, `plan`, `publish`, `summary`,
  `gate-hold` and `outcome` are skipped. `<state>` is what that run
  published (`summary`, below): `yes` or `no` when exactly one of its two steps
  succeeded, `unread` for any other shape.
  That run's plan comment, apply checks and gate stand, and `defer-auto` decides
  its `auto` apply unless `<state>` is `no`, or, on a branch whose name starts
  `shipmate/drift/`, is not `yes`. A re-run of this run defers
  again, so the earlier plan stays; a push plans the new head. When it cannot
  tell, a missing App key or a failed read included, it warns and the run
  plans.
- **`defer-auto`** (the first attempt of a `ready_for_review` run whose
  `defer` named an earlier plan run and did not read `no`, and read `yes` on a
  branch whose name starts `shipmate/drift/`) — decides whether
  that plan's `apply_mode: auto` environments get an `auto` apply, and
  dispatches it (§`apply_mode: auto`, "Deferred dispatch"). Only a failed
  `verify-app-key` or `python-yaml` step ends this job `failure`, and the run
  still ends `success`; a failed decision or dispatch warns or replies and ends
  it `success`.
- **`detect`** — resolves the pull request's facts itself, refuses a fork's
  head before it checks anything out, and finds the cells to plan: the changed
  stacks', or those a drift pull request lists (§Drift pull requests). On a
  pull-request event it also refuses a checkout with no
  `.github/workflows/shipmate.yml`.
- **`plan`**, one `shipmate / plan / <env> / <stack>` check per cell — plans
  the pull request's head commit, only when `detect` resolved the head and base
  branch `facts` did.
- **`publish`** — starts beside the plan cells and publishes a good plan as soon
  as the last cell ended: it writes what `summary` (below) writes, and
  `shipmate / plan / summary` then shows as skipped. Any other plan is
  `summary`'s, which starts once the cells and `publish` ended.

  `publish` runs only when all of these hold, and is skipped otherwise:
  - the run is the first attempt of a pull-request event's run (no
    `shipmate plan` run), on a head in this repository, and not of a drift pull
    request;
  - `detect` succeeded, on the head and base branch `facts` resolved, with a cell
    to plan;
  - the plan has fewer than 20 cells, and no more than `max_parallel`;
  - `runs_on` is `ubuntu-latest`, `ubuntu-24.04`, `ubuntu-24.04-arm`,
    `ubuntu-26.04` or `ubuntu-26.04-arm`. On a self-hosted runner under one of
    these names the job ends green after its first step was skipped, and
    `summary` publishes.

  It waits at most 10 minutes for every cell's summary, then writes the publish
  hold (§Plan comment), then waits at most 2 minutes for every cell's job to end
  `success`. Before that it writes nothing on the head but the hold. It stops, with a notice
  naming the reason, when:
  - a cell failed or was cancelled, or its job is listed twice;
  - a cell's job has not started 45 seconds after the wait began;
  - the downloaded cell summaries are not one for each planned cell, twice in a
    row, or the gate would be held;
  - the run's artifacts or jobs could not be read five times in a row, or fewer
    than 500 API requests are left in the hour;
  - a wait reached its limit;
  - it could not read or build what it needs to publish (an error, not a notice).

  A stop fails neither the job nor the run: `summary` publishes. It does so too when
  `publish` failed part way, was cancelled at a full gate-writer queue, reached its
  20-minute `timeout-minutes` or lost its runner, which GitHub can take about 45
  minutes to end; after these it starts no `auto` apply unless `publish` stopped
  before it wrote the plan comment (§`apply_mode: auto`, Dispatch).

  `publish` holds the head's `shipmate-gate-<head sha>` group from its start, so
  an apply run's `summary` on the same commit, with its gate refresh and result
  comment, waits until `publish` ends. The two waits are at most 12 minutes of that; the
  downloads and the publishing come on top. A one-cell apply's `save` posts its
  result comment without that wait, but only on a successful first attempt with
  complete evidence (§Apply result comment, "Who posts"). A run cancelled after `publish` wrote the hold leaves it
  `pending`: comment `shipmate plan` or push.
- **`summary`** — publishes every plan `publish` did not: writes the `shipmate / gate` status, and the pending
  `shipmate / apply / <env> / <stack>` checks and plan comment §Plan comment calls for, and on an `on-demand` run the
  mirrored checks and the plan comment when no cell was planned
  (`⚪ nothing planned`, or a `⏪ nothing planned` verdict when a cell is behind
  the base). Its fork clause skips it for a fork's head: the head repository
  `facts` resolved must equal the running repository, an empty value refuses,
  and no trigger, `on-demand` included, rescues a fork's run. It is also skipped
  when `publish` published the plan in the same attempt,
  after `defer` named an earlier run, and when `detect` succeeded on a head or
  base branch other than the one `facts` resolved. Two steps at the end of the job that
  published, shown on the run page, publish whether the plan changed an `auto` environment by which
  one succeeds: `An auto environment changed` when a changed cell is in an
  `apply_mode: auto` environment of the default branch's table, `No auto environment
  changed` when none is. Both skip when `detect` gave no readable list of that
  table's `auto` environments, or the run was superseded before it built its comment. `defer` reads them.
  A run that sees its pull request on another base branch (`retargeted`)
  writes no comment, apply check or final gate, leaves any publish hold it
  already wrote until the next plan run replaces it, and dispatches no plan.
  A run that reads its pull request no longer open, closed or merged
  (`closed`), writes no comment, apply check or final gate on it, leaves any
  publish hold it already wrote, and ends its run check `neutral`; a merge
  after that read still lets the run publish.
  A run that sees its pull request moved past its head writes no comment, apply
  check or final gate on it, leaving any publish hold it already wrote, and
  re-plans the live head when the pull request is open and not a draft and no
  run of that head planned it or is about to (§Plan comment).
  After it writes the gate, a `shipmate plan` run whose plan job succeeded
  re-runs the failed jobs of the head's newest autoplan run when all of these
  hold:
  - that autoplan run is `completed`;
  - no other `shipmate plan` run of the pull request is live, and their listing
    is complete;
  - its latest attempt's jobs are listed whole, and it planned;
  - each of its jobs ended `success`, `skipped` or `failure`, so a cancelled or
    timed-out autoplan is not re-run;
  - a plan cell this run also planned failed in it, and every failed job is such
    a cell, `shipmate / plan / publish` or `shipmate / plan / summary`;
  - none of its failed cells uploaded its plan or cell summary;
  - it ran the same engine `plan.yml` commit as this run.

  Each read runs once, unretried. The first unmet condition, or a failed read,
  logs the notice `no autoplan re-run: <reason>`; when the decision itself
  fails, `summary` warns `could not decide whether to re-run the superseded
  autoplan; no re-run started`. A re-run logs
  `re-ran the failed jobs of autoplan run <id>, superseded by this plan`; a
  failed token mint or request warns `could not re-run the failed jobs of
  autoplan run <id>; its failed plan checks stay red until a push plans a new
  head`. None of these fails the run. The re-run plans its failed cells again,
  so each such cell carries two green `shipmate / plan / <env> / <stack>` checks: this
  run's mirror and the autoplan's. The re-run attempt's `summary` finds this
  newer run's gate, writes nothing, and ends green at its hold step; when that
  read fails, it holds the gate (`re-plan this pull request (comment shipmate
  plan or push): its plan run ended before writing a final gate`), which a
  re-plan clears. One limit: a `shipmate plan` dispatched after this run last
  lists the live plan runs and before it requests the re-run, or one that
  listing missed, waits in `plan-<pr>`, is replaced by the re-run, and ends
  cancelled with no reply (§Outcome reply). Comment `shipmate plan` again.
- **`gate-hold`** — runs only in a run that was not cancelled, and then when
  `summary` ended `cancelled` or `failure` (§Comment-ops, "The aggregate gate"),
  or was skipped beside a `facts` and a `detect` that both succeeded on a
  different head or base branch. When `summary` was cancelled, for example at a full
  gate-writer queue for the head, it writes a hold reading `re-plan this pull
  request (comment shipmate plan or push): its plan summary was cancelled before
  it published`. When `summary` failed, it turns this run's publish hold
  `failure`, reading `re-plan this pull request (comment shipmate plan or push):
  its plan summary failed before it published`, and writes nothing when the
  newest gate is anything else. When `summary` was skipped on that mismatch, it
  writes no gate and logs the notice naming both heads and base branches. It runs
  outside the `shipmate-gate-<head sha>` group, since its writes only close the
  gate. It is skipped beside a `summary` that `publish` made unnecessary. A `summary`
  skipped by its fork clause or after `defer` sits beside a
  refused or skipped `detect`, so `gate-hold` never runs for a fork's head.
- **`outcome`** — posts the outcome reply when a `shipmate plan` run ends
  without writing its plan comment (§Outcome reply).

`docs/github-app.md` §Key-exposure boundary states which engine jobs hold the
App key and why a pull request's own code cannot reach it.

## Consumption

- Consuming repositories and workflows pin every shipmate reusable workflow by
  commit SHA, never by a tag or branch name (for example,
  `uses: ship-iac/shipmate/.github/workflows/entry.yml@<full-commit-sha>`, not
  `@v1` or `@main`). This guarantees that the engine code a workflow runs cannot
  change without an explicit bump of the pinned SHA in the consuming repository.
- A pinned SHA may carry a trailing `# vX.Y.Z` comment naming the release
  that SHA belongs to
  (`uses: ship-iac/shipmate/.github/workflows/entry.yml@<sha> # v0.1.0`).
  The comment is for human readers and for Dependabot's own bookkeeping; the ref
  that resolves is always the SHA. shipmate applies the same convention to the
  third-party actions it pins internally.
- `.github/workflows/` is protected by a `CODEOWNERS` entry, so changes to
  workflow files (including pin bumps) require review from the designated
  owners before merge. This is review hygiene, not a security boundary: a
  workflow file added or modified on a feature branch runs — with the
  repository's secrets — as soon as it is pushed, long before `CODEOWNERS`
  applies. Restricting who can push, and restricting pushes that touch
  `.github/workflows/**`, are the controls that act at push time; see
  `docs/hardening.md`.
- The engine holds no pins of itself. Every engine step calls its action as `$/actions/<name>`,
  which GitHub resolves in this repository at the commit the consumer's `uses:` resolved to, so
  the consumer's one pin names the whole tree that runs. The consumer surface is two
  reusable workflows, `entry.yml` and `drift.yml`; the workflows `entry.yml` calls and the
  composite actions are engine-internal.
- Every engine reference moves in one change: a repository that bumps some refs and leaves
  others behind runs two engine versions against one contract.
  `docs/releasing.md` § Re-pin a consumer moves a consumer's pins together. The SHA
  of record for a release is named in that release's section of `CHANGELOG.md`.
- A release tag may be annotated, so `git/ref/tags/<tag>` can return the tag object's SHA,
  which a workflow cannot check out. Resolve a tag with
  `gh api repos/ship-iac/shipmate/commits/<tag> --jq .sha`, or locally
  `git rev-parse <tag>^{commit}`; both resolve an annotated and a lightweight tag alike.
- shipmate publishes a GitHub Release per release SHA. `shipmate doctor` reports a pin that
  differs from the latest release; a pin at an untagged commit has no release to compare
  against.

## Runner prerequisites

- shipmate's actions are composite actions: their steps run under `bash`
  and call Python scripts, `git`, `curl`, `jq`, `openssl`, and the `gh` CLI. A
  runner must therefore provide: `bash`, `python3` (Python ≥ 3.12, with
  PyYAML ≥ 6 importable by it), `git` ≥ 2.38 (every apply `detect`'s change detection runs
  `git merge-tree --write-tree`), `curl` ≥ 7.71, `jq`, `openssl` (its `enc` must accept `-aes-256-ctr` and
  `-pbkdf2`), `gh`, and a
  coreutils `sha256sum`, GNU or uutils (`setup` hashes the Terramate and OpenTofu
  downloads with it; `apply-cell` hashes the rendered plan from stdin and reads the first
  field). The Ubuntu 26.04 images ship uutils (probed 2026-10-17 on
  `ubuntu-26.04`, x64, and 2026-10-18 on `ubuntu-26.04-arm`).
- Every GitHub-hosted Ubuntu image from 24.04 on, `ubuntu-slim` included,
  provides these tools other than PyYAML. PyYAML differs per image: the
  `ubuntu-24.04` and `ubuntu-26.04` x64 images ship it (probed 2026-10-15), the
  `ubuntu-26.04-arm` image ships Python 3.14.4 and PyYAML 6.0.3 (probed
  2026-10-18), and `ubuntu-slim` has none, so there it arrives through the
  install step below.
  The `ubuntu-slim` image's
  [included-software list](https://github.com/actions/runner-images/blob/066b3201a74f4551f70c221a71c49746d02c0864/images/ubuntu-slim/ubuntu-slim-Readme.md)
  names the GitHub CLI. Self-hosted runners must preinstall these tools.
- A runner that runs `setup` must also provide `gpg`, `gpgconf` and a coreutils
  `base64`, GNU or uutils, which only `setup` and plan `detect`'s `tools` check
  call, and only in the jobs that take `runs_on`: no `ubuntu-slim` job runs
  either. `gpgconf` serves the OpenTofu verify's daemon cleanup below. The included-software lists of the
  [`ubuntu-24.04`](https://github.com/actions/runner-images/blob/4da2307112a0fad2fd2ecaca8ba7d08683b8c581/images/ubuntu/Ubuntu2404-Readme.md),
  [`ubuntu-26.04`](https://github.com/actions/runner-images/blob/4da2307112a0fad2fd2ecaca8ba7d08683b8c581/images/ubuntu/Ubuntu2604-Readme.md) and
  [`ubuntu-26.04-arm`](https://github.com/actions/runner-images/blob/4da2307112a0fad2fd2ecaca8ba7d08683b8c581/images/ubuntu/Ubuntu2604-Arm64-Readme.md) images name `gnupg2`
  (read 2026-10-31); `gpg`, `gpgconf` and `base64` on those runners are unmeasured.
  Self-hosted runners must preinstall these.
- A consumer calls two engine workflows, each with a `runs_on` input:
  `entry.yml` requires it, and `drift.yml` defaults it to `ubuntu-26.04-arm`.
  It sets the runner of every engine job but seventeen, which run on
  `ubuntu-slim` whatever `runs_on` the caller passes: `plan.yml`'s `claim`, `facts`, `draft`, `retarget`, `progress`,
  `defer`, `defer-auto`, `gate-hold` and `outcome`, `apply.yml`'s `guard`, `queue` and `outcome`, `apply-run.yml`'s `waiters`, `post-merge.yml`'s `summary`,
  `stage.yml`'s `complete`, and `unlock.yml`'s
  `guard` and `result`. `docs/aws.md` §Runner choice lists the jobs per workflow.
  A `runs_on` label the account lacks leaves the jobs that take `runs_on` waiting
  for a runner. An account that cannot use `ubuntu-slim` leaves the seventeen
  `ubuntu-slim` jobs waiting for a runner.
- PyYAML is the scripts' one third-party dependency; they parse the config
  and workflow files with it. Before the first step that parses YAML, the
  engine's `python-yaml` action checks that `python3` imports it and, when it
  does not, installs `python3-yaml` with `sudo -n apt-get`. That works on a
  Debian or Ubuntu runner with passwordless `sudo`, as GitHub-hosted Ubuntu
  runners are. Any other runner must preinstall PyYAML ≥ 6 for its
  `python3`. The install never fails the step: when it does not take, the step
  warns, and the script that needs the parser refuses, naming this section;
  `shipmate doctor` notes it once instead and skips the checks that parse YAML.
  Nothing is `pip install`ed.
- Nothing in the engine installs or pins a Python, so the engine checks the
  interpreter's version before reading the config and refuses with the version
  it found and this section. A `runs_on:` image older than 3.12 —
  `ubuntu-22.04` ships 3.10 — fails at `detect`.
- Engine steps use GitHub's `$/` self-repository syntax, which needs runner 2.336.0 or newer,
  and shipmate supports it on github.com only. A self-hosted runner below that version, and
  GitHub Enterprise Server, cannot run the engine. The error such a runner shows is unmeasured.
- Terramate and OpenTofu are not assumed to be on the image: the `setup` action
  installs them in every job that runs them, at the versions `tools` in the
  default branch's `.github/shipmate-config.yml` names, else at the defaults in
  the engine's root-level `VERSIONS` file, read at the commit the consumer pins
  (§Environment table). Each detect job resolves the pair once, and its cells
  install that pair and read neither the table nor `VERSIONS`, so one run
  installs one version pair. To read the table, a detect job's `setup` makes one
  contents-API read with the job's `GITHUB_TOKEN`, retried on a transient
  failure, and parses it with `python3` and PyYAML, so it needs both as above.
  Every refusal of that read and parse (§Environment table) fails the step in
  every detect job, as do an invalid `tools` and a missing or malformed
  `VERSIONS` line, rather than installing a default.
- `setup` verifies each download against its release's signed checksum file
  before it installs anything. For OpenTofu it fetches `tofu_<v>_SHA256SUMS` and
  its `.gpgsig`, verifies the signature with `gpg` against `keys/opentofu.asc`,
  and requires the primary key fingerprint
  `E3E6E43D84CB852EADB0051D0C0AF313E5FD9F80`. For Terramate it fetches
  `checksums.txt` and its `.sig`, decodes the signature with `base64` and
  verifies it with `openssl` against `keys/terramate-cosign.pub`. Both keys are
  committed in the engine and never fetched at run time. The verified file's
  Linux `x86_64`/`amd64` and `arm64` digests then bind each tool's archive,
  which `setup` fetches with the same `curl` call as the checksum files: the
  Terramate `.tar.gz`, extracted with `tar`, and the OpenTofu `.zip`, extracted
  with `python3`. The call sends no `Authorization` header, starts no retry
  after 120 seconds and stops each attempt after 600 seconds. Any failure of a
  fresh download fails the step with one `::error::`: a missing tool, a failed
  fetch, a signature that does not verify, a file with no line for the asset, an
  archive whose digest differs. A failed fetch names the requested URL, the HTTP
  status, the URL that answered after redirects (its query removed) and curl's
  exit code. In the `detect` job of a plan or apply run, a failed version
  resolve, download, verification or install becomes the job's refusal, which
  the gate description or the apply result comment's error fence carries; a
  failure of any other `setup` step does not. Nothing installs unverified and nothing falls back. The
  OpenTofu verify imports the key into a temporary keyring and stops every
  daemon of that keyring, such as `gpg-agent`, then removes the keyring, when
  the step ends, whether it passes or fails. Neither key carries an expiry, so
  the keys change only when upstream changes its signer: from then on, every
  install of a release the new signer signs fails until an engine release ships
  the new key.
- `setup` keeps each tool's three release files (checksum file, signature,
  archive) in the Actions cache, one entry per tool, version, runner OS and
  runner architecture, keyed `shipmate-tools-v2-<os>-<arch>-<tool>-<version>`,
  exact match. Every job restores the entry and verifies every restored file as
  it would a download: the checksum file against its signature and the committed
  key, the archive against the verified digest. When a restored file fails, is
  missing, is a symlink, cannot be read or is not a regular file, or the
  restored release directory is a symlink or not a directory, the step deletes
  its files (the checksum file and signature, or the archive), downloads them
  once more and warns `Tool cache entry failed verification`, naming those
  files, the entry's key and its `gh cache delete` command; the entry stays, so
  every later job downloads again until it is deleted. A job that installs no
  OpenTofu restores and saves no OpenTofu entry. Only a post-merge run's
  `detect` job (Terramate), its `warm` job (both tools) and a drift run's cells
  (both tools) save an entry, after a restore that missed and only after the
  tool installed; a failed save does not fail the job. They save in the default
  branch's cache scope, which every run reads. Plan, unlock and apply runs save
  no tool or provider entry. Until one of those jobs saves an entry for a tool
  version, runner OS and architecture, every job that needs it downloads and
  verifies the release files. Parallel legs of one `warm` job or drift run that
  miss the same key each save; one stores the entry and the others log
  `Unable to reserve cache` without an annotation. Each leg of a post-merge
  run's `warm` job (§Terramate safeguards, "Lock files and the provider cache")
  installs OpenTofu at the versions its `detect` resolved, so a post-merge run
  saves the entry for its runner's operating system and architecture, which the
  key carries, and a plan cell on another runner type still misses. When no
  managed stack commits a lock naming a provider, or the list of locks cannot be
  built, `warm` runs one tools-only leg that installs the tools and nothing
  more. `warm` runs on every post-merge run that `detect` accepts, at most
  `max_parallel` legs at once, each up to its 15-minute timeout, and the
  post-merge run waits for it, so it can hold the post-merge concurrency group
  for longer than one timeout; no job, the gate, the cells or the lock release
  read it, and its failure shows on that job only. An entry is keyed on its
  path, which lives under `RUNNER_TEMP`: a job on a runner image whose
  `RUNNER_TEMP` differs from the saving runner's misses and downloads. This
  replacement handles a corrupt or stale entry; it does not defend against a
  crafted one, which `actions/cache` extracts with `tar -P` before any engine
  step runs (`docs/hardening.md`, "A crafted tool or provider cache entry").

## Fan-out

- One unit of work is one stack × one environment. A repository with N
  stacks and M environments (accounting for which stacks are tagged into
  which environments) fans out into up to N×M plan units and N×M apply
  units, each with its own check (see Check names, above).
- The plan fan-out is bounded at 256 cells, the GitHub Actions matrix limit.
  Above it `detect` fails the run before any cell starts. An apply run then
  holds at most 256 cells, two jobs each (`apply` and `save`).
  The way past it is to split the change across several pull requests: the
  matrix is built over `terramate list --changed` from the merge base of the
  pull request's base and head, so a narrower diff is a smaller matrix. A
  branch behind its base plans only the stacks its own commits change, not
  stacks only the base changed. A stack both changed is not planned: it is
  behind the base (§Plan comment) until the branch is updated from the base.
  Splitting cannot help when the fan-out comes from a one-line
  edit to a shared local module — that correctly marks every dependent stack
  changed and is one atomic change by nature — and there the only lever is to
  reduce the number of environments in play. A drift sweep's limit counts the
  cells its `tags` query keeps, so the way past it is more drift workflow files
  with narrower queries (§Tag grammar). A drift pull request's limit counts the
  cells it lists. A targeted `shipmate apply <env>`
  is not a way past it: the ceiling is enforced in the plan fan-out, so a run
  that trips it produces no reviewed plan artifact for any apply path to use.
- A pull request whose head and base have more than one merge base refuses at
  `detect` before any cell starts: `` ::error::the pull request's head and its base <sha> have <n> merge bases, so shipmate cannot tell which stacks the pull request changes. Update the branch from the base and push. ``
- A changed path that holds a double quote, a backslash or a control character
  refuses at `detect` before any cell starts, because Terramate lists no stack for
  it: `` ::error::<n> changed path(s) hold a double quote, a backslash or a control character, so shipmate cannot tell which stacks they change: <paths>. Rename each file this pull request adds, or update the branch from the base if the base changed it, and push. docs/troubleshooting.md says how to remove one the base already holds. ``
  A deleted or renamed one refuses too.
- A plan whose cell list, the planned cells' names, is more than 120,000 UTF-8
  bytes refuses at `detect` before any cell starts:
  `::error::the plan's <n> cells make a cell list of <m> bytes (> 120000), past what one environment variable carries; split the change across pull requests.`
  Splitting cannot help when one atomic edit changes the cells, as above.
- Plans fan out flat: all applicable plan units for a pull request run with no
  ordering dependency between them, up to `max_parallel` at a time
  (§Environment table).
- Applies run in waves: the `after` relationships between Terramate stacks
  form a DAG over the full run-graph, and applies execute in topological
  levels of that DAG. A wave spans every environment of its env-level (§Env
  apply order), so `after` orders cells across environments. Within a lane
  (below), every cell of a lower wave completes before a cell of the next
  wave applies. A cycle in the
  `after`/`before` graph, a stack ordered after itself included, has no first
  level. Every plan but a drift sweep refuses it, a plan with no cell
  included. Every apply form refuses it. Each refuses when
  it reads the run-graph, before any other ordering check and before any cell
  runs. The read
  covers the whole tree, so a cycle anywhere refuses every pull request's plan.
- An apply runs in stages, one per populated pair of env-level `<i>` (§Env
  apply order) and wave `<w>`, the stack's level in the full run-graph, keyed
  `L<i>-W<w>`. A pair with no cell in the run takes no stage.
- The stages run in lanes. Two cells share a lane when one runs after the
  other (the cell order below), directly or through other stacks, unchanged
  ones included; a run that populates more than one env-level is one lane,
  since `needs` orders every cell of a later level after every cell of an
  earlier one. Lanes that hold the same stage keys merge into one. Lane 0
  holds the run's first stage. Each lane runs as the job
  `<caller> / waves / lane <k> of <n>` (`shipmate / apply / run / waves / ...` or
  `shipmate / auto / run / waves / ...` in an apply run), `<n>` the lane count, and
  the lanes run side by side. A lane's stages run one at a time, ordered by
  `<i>`, then `<w>`, each as the job `... / lane <k> of <n> / L<i>-W<w>`, its
  cells `... / L<i>-W<w> / <env> / <stack> / apply` and `... / save` in
  parallel. Two lanes can hold the same stage key. Each lane's cells wait on
  their own `<env>-apply` approvals, so approvals arrive per lane.
- A stage that fails starts no later stage of its lane; the other lanes run to
  their end, and `waves` ends `failure` (`cancelled` after a job timeout or
  a run cancel). Lanes merged into one share its
  fate: a failure or a slow approval in one holds the other's later stages. A
  run cancel starts no later stage in any lane. A stage whose cell ends
  `cancelled` without a run cancel (a job timeout) lets its lane's next
  stage's `entry` start, and that `entry` refuses:
  `::error::stage <key> cannot start: cell <env> / <stack> of stage <key> concluded cancelled in its apply job`.
  Each stage after
  its lane's first is released only when this run attempt's jobs show every cell of
  every earlier stage of its lane with `apply` and `save` jobs that succeeded; otherwise, after
  up to 2 minutes of re-reads, it refuses before its release with
  `::error::stage <key> cannot start: <reason>`, where `<reason>` names the
  first unproven cell or the stage's observed and expected cell counts. An
  earlier stage whose cell matrix ended unexpanded with no cell job refuses at
  once: `the cell matrix of stage <key> never expanded: it concluded <conclusion>`.
- **Early cells.** A cell's `apply` job starts after its stage's `entry` job
  succeeded. On a run that meets every condition below it starts beside that job
  instead: it installs the tools, then waits for the stage's release. Until the
  release it checks out no pull-request code and asks for no cloud credential.
  `apply-run.yml`'s `detect` decides once for the whole run:

  - `runs_on` is `ubuntu-latest`, `ubuntu-24.04`, `ubuntu-24.04-arm`,
    `ubuntu-26.04` or `ubuntu-26.04-arm`, and `detect` itself runs on a
    GitHub-hosted runner;
  - the run needs at most 20 runners at once: the cells of each lane's largest
    stage plus one, added up over the lanes;
  - the run has at most 100 cells, over all lanes and stages;
  - every environment its cells bind passes the environment pre-flight (§Env
    model);
  - neither those environments nor `shipmate-engine` has required reviewers, a
    wait timer or a custom deployment protection rule. A failed or unreadable
    answer counts as a rule, except that HTTP 404 for the custom rules counts as
    none.

  When one of the last four fails, `detect` logs the notice ``the cells start
  after their stage's `entry` job: <reason>``.

  On a run whose cells start early:

  - `entry-beside` does the work of `entry`, and `entry` shows as skipped. On any
    other run `entry-beside` shows as skipped.
  - A cell whose stage is not released fails without applying, so its job is red:
    when `entry-beside` refuses, fails or is cancelled, or when no release came
    within 10 minutes. It also fails when the run's jobs could not be read five
    times in a row. No later step applies it: comment the same apply command
    again; after an automatic apply, comment `shipmate apply`, which can also apply
    other environments' pending cells. The result comment shows it `not attempted`. Its apply check
    returns to `queued`, titled `Failed: ...` (§Apply check lifecycle), when the
    release began or when `entry-beside` failed before its first step ended.
    Otherwise the run leaves the check as it was.
  - A cell takes its place in its `apply-<env>-<stack>` group before its stage is
    released. When `entry-beside` refuses while another run applies the cell, the
    result comment waits until that other apply ended.

  Accepted limit: an environment changed after `detect` read it. The stage's
  `entry` checks the environments again, but its cells may have started.
  Nothing applies without a release.

  - Deleted: GitHub creates it again when the cell starts, with no secrets, no
    reviewers and no deployment branch policy, so a workflow on any branch can
    bind it. It stays, and every later apply that binds it refuses until it has a
    custom branch policy
    ([`docs/troubleshooting.md`](docs/troubleshooting.md) §this run would bind
    GitHub Environment(s) that do not exist).
  - Its branch policy removed: the environment keeps its secrets, and a workflow
    on any branch can bind it. Every later apply that binds it refuses until it
    has a custom branch policy again.
  - Given reviewers, a wait timer or a custom rule: the cell waits for it and
    holds its group, so other runs of the cell wait too, also when `entry`
    refused.
- Detect refuses before any cell runs when the apply spans more than 256
  stages, counted across lanes:
  `::error::the apply spans <n> stages (> 256), one per populated env-level and stack-wave pair; split the change.`;
  when a stage holds more than 256 cells, across lanes:
  `::error::stage <key> holds <n> cells (> 256); split the change.`; when it
  spans more than 256 lanes:
  `::error::the apply spans <n> lanes (> 256), one per set of cells that order against each other; split the change.`;
  when one lane's env projection for env-level `<i>` (the `<i>` of its stage
  keys `L<i>-W<w>`) is more than 128,000 UTF-8 bytes, what one environment
  variable carries. The projection is that level's stage map with each cell cut
  to its stack, environment, plan run, plan digest and environment binding:
  `::error::lane <k> env-level L<i> holds <n> cells whose env projection is <m> bytes (> 128000), past what one environment variable carries; split the change across pull requests so each env-level holds fewer cells.`;
  on an apply run, when its lock handoff, the run's cells and review decisions,
  is more than 120,000 UTF-8 bytes:
  `::error::the run's <n> cells make a lock handoff of <m> bytes (> 120000), past what one environment variable carries; split the change across pull requests.`;
  and when its outputs total more than 500,000 characters, which count each
  level's full rows and its env projection together (a projection adds about
  46% of its level's full rows):
  `::error::the outputs for <n> cells total <m> characters (> 500000), past what a job's outputs carry; split the change.`
- The snapshot of a stage's apply-check ids reaches the steps that release and
  complete those checks, each cell's `save` among them, in one environment
  variable; an early cell's `save` takes a snapshot of its own cell. When it is
  more than 120,000 UTF-8 bytes, the step taking it refuses before writing it.
  In a stage's `entry` or an apply run's `lock` none of the stage's cells then
  applies; a `complete`, which takes it again when `entry` wrote none, writes
  nothing:
  `::error::the snapshot of <n> cells is <m> bytes (> 120000), past what one environment variable carries, so this step writes no snapshot.`
- A cell `(stack, env)` runs after these cells of each stack its stack is
  `after`, directly or transitively. "The same environment" below is the
  environment of the cell each step walks from, not only the starting cell's:
  - the same environment, when the upstream stack is tagged into it;
  - otherwise each of the upstream stack's environments whose env-level is at
    or before the dependent cell's, the cell the walk started from: `needs`
    orders a later instance after the dependent. When none is, every one of its
    environments, which the inversion refusal reads (§Env apply order);
  - none, when the upstream stack carries no `env/*` tag: the order passes
    through it to its own upstream stacks, in the same environment.

  The walk covers every stack and tag of the tree, so an unchanged stack in the
  middle of a chain does not cut it.
- Plans do not follow `after`: every plan reads its upstream's current state.
  A change where the dependent reads what its upstream changes (an output, a
  data source lookup) needs two pull requests: the upstream first, applied,
  then the dependent. Nothing refuses the combined pull request: a saved plan
  goes stale only when its own state changes, not its upstream's.

## Plan artifacts

Each planned stack × environment uploads its reviewed plan under a name built
verbatim as:

- `plan.<env>.<slug>`

where `<env>` is the environment name and `<slug>` is the Terramate stack path
with every `/` replaced by `-` (e.g. `stacks/app` → `stacks-app`, so
`(stacks/app, dev-eu)` → `plan.dev-eu.stacks-app`). The engine refuses an env
name containing `.`, so the first `.` after the `plan.` prefix is always the
env↔slug boundary; a slug may itself contain `.`. Two distinct stack paths in
one environment that slug to the same value collide by construction and fail
loud in `build-matrix`, at matrix construction — before any artifact exists, so
the plan run refuses up front rather than an apply discovering the clash
afterwards (rename so the path→`-` slug is unique). Every path that builds a
matrix carries it: the plan and post-merge paths over their changed set, the
drift path over the whole tree, and `shipmate unlock` over the target
environment.

## Apply summary artifacts

Each attempted-or-blocked apply cell uploads its outcome under a name built
verbatim as:

- `apply-summary.<env>.<slug>`

using the same dot-delimited, env-first grammar as `plan.<env>.<slug>` above.
The artifact contains verbatim:

- `cell.json` — always present, keys `stack` (the Terramate stack path, displayed
  and fed to the check-name construction), `environment`,
  `result` (one of `applied`, `failed`, `blocked`), `reason` (which fail-safe
  blocked it, or why an earlier step failed first; the empty string for
  `applied`/`failed`).
- `apply.txt` — the apply step's combined stdout+stderr, published after the cell
  judged it. When a failed or cancelled apply shows a failed state write, or a
  failed one shows no OpenTofu error, the output can hold the state. The file
  then holds one of these instead, and the job log keeps the output:
  ``OpenTofu could not write the state. Its output is withheld here because it can hold the state, secrets included. The job log has it.``
  or
  ``OpenTofu ended without an error message shipmate can read. Its output is withheld here because it can hold the state, secrets included. The job log has it.``
  The cells run
  terramate with `--quiet`, so its routine lines (`terramate: Entering stack in`
  and `terramate: Executing command`) never appear; its `Error:` lines do.
  Present only when the apply step actually ran and its output was captured
  whole (absent for a cell blocked
  before then, a failed init and a plan text that did not match what was
  reviewed included).

The apply result comment's render fails loud on a `cell.json` missing schema
keys or carrying an out-of-enum `result`.

## Plan comment

Each plan posts as a new comment on the pull request,
identified by the HTML marker written verbatim as the comment's first line:

- `<!-- shipmate:summary -->`

A run whose cell count is zero writes the no-changes body only when that
zero means "no stacks changed": `detect` reported a planned count of zero. The
planned count is `detect`'s `count` output. Every other zero, one from
incomplete evidence (below), leaves the plan unknown. Every hold the summary's
gate decision writes (a `detect` that did not succeed, incomplete evidence)
posts the held body as the plan comment, which says why and makes no claim about
any plan. `gate-hold`'s hold (below) leaves the comment as it is. What a summary
job that fails part way leaves on the comment is stated with the publish hold
(below). In order, blank lines between the parts:

- the marker and the header `### shipmate plan`;
- `🔴 the gate is held`, then the verdict line's
  `at [<sha7>](<commit url>) in [run #<n>](<run url>)` ending (below);
- the hold reason: the gate description before its 140-character cut, at most
  4,000 characters, in a plain backtick fence longer than any backtick run in
  it, so a stack path it names shows as written and nothing in it renders;
- when the behind report is readable (Behind cells, below) and names a
  conflict, `⏪ the branch conflicts with <base> (update the branch
  from <base>)`, once, whether or not `detect` succeeded;
- when `detect` succeeded, one line per planned cell that left no cell summary,
  sorted by environment then stack: `🔴 <stack> (<env>): no plan summary read`,
  linking the cell's `shipmate / plan / <env> / <stack>` check, or the run when the
  head has none. At most ten, then `and N more cells have no plan summary`. A
  cell whose plan matrix job did not succeed and a cell whose summary download
  failed read the same. When `tofu init` or `tofu plan` failed with an `Error:`
  diagnostic, the cell's line is followed by the first one (from `init` or
  `plan`), colour removed and cut at 1,000 characters, in a plain backtick fence
  longer than any backtick run in it. When the cell refused the stack's backend
  (§State backend), the fence holds that refusal. A later attempt that fails in
  `plan-cell` with neither records an empty error, which clears the earlier one.
  An attempt that uploads no error (it failed before `plan-cell`, or was
  cancelled or timed out) keeps the error an earlier attempt recorded, if any.
  When an earlier attempt of this run recorded the error, `recorded by
  attempt <n> of this run` sits between the line and the fence. A cell with neither
  shows its line alone. The cell's plan job also carries an
  `::error::` annotation with it. For the autoplan that job is the linked check
  and `shipmate doctor` harvests it. An on-demand `shipmate plan` keeps it on
  its own run: `doctor` reads only the autoplan's cell checks and the
  App-mirrored head check carries no annotations. A drift or apply cell's failed
  init or refused backend, and a drift cell's failed plan, annotate the same way;
- the help hint ``Comment `shipmate help` for the available commands.``

The held body only explains a red gate, so it degrades: a failed render,
listing or write warns "the plan comment does not say why the gate is held; the
gate description says it", and the job still writes the gate.
A run whose plan job was cancelled writes no final gate (below) and keeps the
comment as it is, with a warning; a draft autoplan keeps it too (§Post-plan
topology).

A run of a head the pull request has left must not post over the live head's
comment, which its post would minimize. A run that finds the pull request
moved past its head in the publish hold's read (below) writes no comment at
all. Every comment write, the held body included, reads the head
again, which catches a push during the run, and
writes nothing when the pull request has moved past the head this run planned,
with a notice. So does a run that writes nothing because nothing changed and no
plan comment is visible. A failed second read warns and writes nothing for the
held body, and fails the job (`could not read the head of pull request #<n>, so
no plan comment was written`) before any apply check or gate is written for
the plan body or the run that writes nothing. A draft autoplan and a run whose
plan job was cancelled write no comment; for them, a moved head writes no apply
check or gate, with the notice `pull request #<n> has moved past <sha>; this run
writes no comment, apply check or gate on it`, or, when the run already wrote
its publish hold, `...; this run writes no comment or apply check on it, and its
publish hold stays there` (that hold sits on a head the merge no longer gates
on). A pull request that is no longer open, closed or merged, gets nothing
written either (`closed`), with the notice `pull request #<n> is no longer open;
this run writes no comment, apply check or gate on it`, or, when the run already
wrote its publish hold, `...; this run writes no comment or apply check on it,
and its publish hold stays there`. Every comment write also compares the pull
request's base branch with the one this run planned against: on another base
branch the run writes nothing (`retargeted`), with the notice `pull request #<n>
now targets <base>, not <planned base>; this run writes no comment, apply check
or gate on it`, or, when the run already wrote its publish hold, `...; this run
writes no comment or apply check on it, and its publish hold stays there until
the next plan run replaces it; if the base change's own run does not re-plan the
pull request, comment shipmate plan`. The base change's own `edited` run
replaces that hold when it re-plans the pull request. When a base change arrives
with no `edited` run, the hold stays until a push or `shipmate plan` re-plans
the pull request; a failed read warns (`could not read the head of pull
request #<n> (<why>); this run goes on for <sha>`) and the run goes on. Each of
these reads narrows the window to the seconds between it and the gate write;
none closes it.

Where the zero *does* mean no stacks changed, the run posts no new comment: it
rewrites the newest visible plan comment with the no-changes body, because a
pull request that planned changes and then pushed them away must not keep
displaying applies that no longer exist. With no visible plan comment (none yet,
or every one minimized), it writes none — a docs-only
or engine-pin-bump pull request carries no shipmate comment — with four
exceptions, each of which posts a new comment like a run that planned changes.
A run where `doctor` emitted a warning still posts: doctor's findings show only
on the run page (see §Comment-ops), and this comment's doctor line links that
run from the pull request. `::notice::` findings do not trigger the exception:
they are informational, and would put a comment on every quiet run. Nor do
warnings from the repository-settings probes (the gate ruleset, the review rule
and `CODEOWNERS`): they hold until an admin changes the settings, so they would
put a comment on every quiet pull request. Nor do the engine release check's
warnings that a pin differs from the latest release: the repository's maintainer
re-pins, not the pull request's author. `shipmate doctor` and the run page still
report them. A run whose comment carries the unmanaged line also posts: a pull
request that changes only stacks with no `env/*` tag plans nothing, and the
comment is where it says so; one changing only local stacks has no such line.
When the line is left out for size (below), this exception does not apply. A run
whose comment carries the lost pairs line also posts: a pull request that
removes one `env/*` tag from a stack that keeps another drops that stack /
environment pair, and the comment is where it says so; the same size rule
applies. A run a `shipmate plan` command started also posts: the comment is that
command's answer on the pull request (§Comment-ops).

Each plan run that writes the comment posts a new one, so each plan sits after
the push or command it answers in the pull request timeline, except the quiet
no-change run above, which rewrites the newest visible plan comment in place
and then minimizes the others as below. After the write, the run minimizes as
outdated every other visible plan comment by the written comment's author.
Another App's plan comments, and a doctor report that quotes the marker, are
never minimized. The minimized comments are the audit trail of
earlier plans for the PR. The write comes first, so the pull request never shows
zero plan comments: a failed minimize warns `could not minimize an earlier
shipmate comment of pull request #<n>; it stays visible: <error>` and leaves two
visible, newest last. A failed or incomplete read of which plan comments are
minimized warns `could not read which
shipmate comments of pull request #<n> are minimized, so all count as visible: <error>`.
A posting run then posts and minimizes the App's earlier plan comments anyway.
A quiet no-change run rewrites the newest plan comment, which may be a minimized
one, and minimizes nothing, so it never hides the only visible comment.

Structure, in order: the marker, the header `### shipmate plan`, a blank
line, the verdict line, a blank line, the superseded autoplan lines and a blank
line on a `shipmate plan` run whose head carries red checks of an earlier
autoplan run (below), the auto apply line and a blank line when
an autoplan started by reopening the pull request, by changing its base branch or by an unreadable event changed a cell of an `auto` environment
(§`apply_mode: auto`), the doctor line and a blank line when
`doctor` counted a warning, the unmanaged line and a blank line when
the pull request changes an unmanaged stack that is not local, the lost pairs
line and a blank line when it untags a stack / environment pair, then per
environment its heading and one line or fold-out per planned stack in it, then
a blank line and the command section when it shows (below). The environments
follow apply order: the env-levels of the table's `needs`, ties broken by name.
An environment the order does not name follows them by name, and an empty or
invalid order (the invalid one warns) orders every environment by name. In each
environment the changed cells come first, then the rest, each group sorted by
stack, so the fold-outs sit together above the unchanged lines. The plan body
has no footer and no help hint, whether or not `doctor` warned: both verdicts
are normal results and the verdict links the run. The one exception is the
command section, which shows only when the table's `command_hints` is `true`, a
cell changed and the pull request is not a draft (`shipmate apply` refuses a
draft), except its `auto` paragraphs (below), which show whatever
`command_hints` is:

```
<details><summary>shipmate commands</summary>

Comment `shipmate apply` to apply this plan.

Comment `shipmate help` for every command.

</details>
```

A bare `shipmate apply` skips an `apply_mode: targeted` environment, so the
section walks the environments holding a changed cell in apply order. Each
targeted one contributes ``Comment `shipmate apply <env>` to
apply <env>.`` at its position. The bare paragraph shows once, at the position of the
first environment that is not targeted, and only when there is one; when any
targeted paragraph renders it reads ``Comment `shipmate apply` to apply the
other environments.``. A plan that changed a targeted `prod` whose `needs` names
an untargeted `dev-eu` reads:

```
<details><summary>shipmate commands</summary>

Comment `shipmate apply` to apply the other environments.

Comment `shipmate apply prod` to apply prod.

Comment `shipmate help` for every command.

</details>
```

An autoplan started by a push or the ready-for-review click, on its first
attempt, of a pull request the run reads as not a draft (from the event, or from
a re-read when the event says draft) (§`apply_mode: auto`) gives each changed
`apply_mode: auto` environment no other pull request locks the paragraph
``<env> applies on its own (`apply_mode: auto`); if no apply starts, comment `shipmate apply`.`` at its position. The bare paragraph then
shows at the first environment neither targeted nor such, and reads `to apply
the other environments` when either kind renders. A reopen, a re-run, a
`shipmate plan` run, and an `auto` environment whose changed cells other pull
requests lock keep the bare paragraph. A plan that changed `auto` `dev-eu` reads:

```
<details><summary>shipmate commands</summary>

dev-eu applies on its own (`apply_mode: auto`); if no apply starts, comment `shipmate apply`.

Comment `shipmate help` for every command.

</details>
```

and one that also changed an untargeted `stg`:

```
<details><summary>shipmate commands</summary>

dev-eu applies on its own (`apply_mode: auto`); if no apply starts, comment `shipmate apply`.

Comment `shipmate apply` to apply the other environments.

Comment `shipmate help` for every command.

</details>
```

Without `command_hints`, or when the full section does not fit the size budget,
the section holds only the `auto` paragraphs, with no `shipmate help`
paragraph. Their room is reserved before any fold-out is sized, so a large plan
shrinks a fold-out rather than drop them. When the cell lines leave them no room
under the 65,536-character cap, they are left out with the warning "the plan
comment's cell lines leave no room under the 65,536-char comment cap for the
auto apply lines; they were left out". Known limit: the paragraph is written
before the `auto` run reads its cells, so it can name an `auto` environment
that run then skips behind a pending targeted or bare `needs` predecessor, or
holds as overlap or attempted; the remedy covers it. Neither the newest-autoplan
check nor the dispatch result is known then either, so a run that then
dispatches nothing still shows the paragraph: a newer push posts a newer
comment, and a failed dispatch replies.

An environment holding a behind cell loses its paragraph when it is targeted
and, when it is not, removes the bare paragraph, since every apply that would
reach the cell refuses; the behind lines name the remedy.

The targeted environments are the default branch table's, as `detect` read them.
A skipped `detect` or an unreadable list of them names no targeted environment,
so the section degrades to the bare paragraph as above even when every changed
environment is targeted; the unreadable list warns.

When the comment marks a changed cell `🔒 locked by`, the section adds, after
the apply paragraphs and before the `shipmate help` paragraph, one paragraph per
such environment, sorted: ``Once the apply and auto runs of #<a> and #<b>
have ended, comment `shipmate unlock <env> --evict` to release the locks #<a>
and #<b> hold; applying this pull request after that may overwrite what they
applied to <env>.`` The run wait names the known holders only, since the
eviction refuses while a known holder's run that may still apply is live
(§Comment-ops); with only an unknown holder the paragraph starts ``Comment
`shipmate unlock <env> --evict` to ...``. It names the holders of the
environment's changed locked cells, known ones ascending, then `an unknown
holder`, joined by `, ` with ``  and  `` before the last; one holder reads ``…
to release the locks #<a> holds; applying this pull request after that may
overwrite what #<a> applied to <env>.`` A lock does not prove its holder
applied anything, so the line says only "may". An environment where any such
holder blocks the eviction gets no paragraph, because the eviction would refuse
(§Comment-ops): a holder blocks when it is stacked on this pull request (§Cell
line) or its walk ran out of pages, for `--evict` and the plan comment alike,
and a holder whose read failed does not block, so it keeps the paragraph. On a
drift pull request a stacked or open holder blocks, and one whose state could not
be read gets no paragraph. Elsewhere a
holder the cell line does not mark stacked leaves the paragraph in place. A
summary re-run after a partial apply still counts an applied cell as changed,
so the paragraph can name a lock whose cell already applied; the eviction then
leaves that lock in place.

The held body and a body with no changed cell never carry it.

The doctor exception above and the doctor line's count both leave out the
repository-settings probes' warnings, a settings probe that could not run
included, and the engine release check's warnings that a pin differs from the
latest release; both count any other probe that could not run when its note is
a warning. When `doctor` fails, the comment has no doctor line and `doctor`
triggers no exception.

- **Verdict line.** `⏪ nothing planned: the branch conflicts with <base> (update
  the branch from <base>)` when `detect` found changed cells and the merge of the
  base conflicts, so it planned none, `⏪ nothing planned: <n> cell(s)
  behind <base>` when the run planned no cell and found behind cells (Behind cells,
  below), `⚪ nothing planned` when it planned no cell and found no behind cell (an autoplan posts it only
  under the exceptions above, a `shipmate plan` command always), `🟢 no changes`
  when no cell changes, else `🟡 N of M cells change`, then
  `at [<sha7>](<commit url>) in [run #<n>](<run url>)`. `<sha7>` is the first
  seven characters of the planned head commit and `<commit url>` is
  `<server>/<owner>/<repo>/commit/<sha>`; `<n>` is the run number and
  `<run url>` the run's page. When that commit is not a 40-character lowercase
  hex SHA the line ends `at an unknown commit in [run #<n>](<run url>)`. Every
  failed plan job holds the gate, and a held gate posts the held body instead,
  so this line never shows over a failed plan job. With no cell, the skipped `plan` matrix
  job's check shows its name expression literally
  (`shipmate / plan / ${{ matrix.environment }} / ${{ matrix.stack }}`, skipped), a
  platform behaviour no `if:` or `name:` change removes.
- **Behind cells.** A changed cell is behind when merging the base branch's
  tip into the head changes its stack, directly or through a module it sources,
  or removes files it owns. When the merge conflicts, every changed cell is
  behind. A behind cell is not planned; its lines name up to three base commits
  under its stack's own files (not a nested stack's). Under
  the stacked and open holder lines, in order: ``⏪ <n> cell(s) are not planned: a plan
  of this branch would leave out changes from <base> that affect them. Update the
  branch from <base>.``; one line per listed base commit, in order of first
  appearance, ``⏪ `<sha>` <subject> changed <cells> since this branch
  left <base>.``, naming each cell that lists it; when a cell has more base commits
  than it lists, ``⏪ Further base commits changed <cell> (<m>), <cell> (<m>)
  and <cell> (<m>).``, each cell with its own count; and for the cells with no
  base commit under their own files (a module they source, a `watch` file,
  removal of a whole stack nested in them), ``⏪ Merging <base> into this branch
  marks <cells> as changed (base commits `<since7>..<tip7>`).``. `<cell>` is
  `<stack> / <env>`, and `<cells>` reads `A`, `A and B` or `A, B and C`.
  A conflict renders none of them: a conflict plans no cell, and the verdict
  line states it once.
  Subjects longer than 120 characters are cut at a word boundary and end `…`; a
  subject longer than 120 characters with no whitespace in its first 120 shows as
  `…` alone. The behind lines take, in order, the room under the comment cap left
  after the lines above them (superseded autoplan, auto apply, stacked holder and
  open holder lines) and the cell lines. When every behind cell is behind on a base change,
  once a behind line does not fit, it and the rest of the behind lines are left
  out, with one warning. A report with a conflict leaves each line that does not
  fit out on its own, with a warning each. Each behind cell gets a
  queued apply check (§Apply check lifecycle), and the gate stays `pending`, ``<n>
  cell(s) behind <base>; update the branch from <base>``. An apply of the head
  refuses or holds the cell (§`apply_mode: auto`), and the commands section offers
  no apply that would reach one. A behind report the run cannot read, with
  `detect` succeeded, holds the gate (`the behind cells were not reported, so
  this run's evidence is unknown; re-plan before merging`), publishes no apply
  check, and renders no line, with a warning. When `detect` did not
  succeed, no behind check runs: the gate is `detect`'s `failure`, no behind cell
  gets an apply check, and, when the merge of the base conflicts and the report
  is readable, the held comment states the conflict once (above). Updating the
  branch from the base and pushing plans the cells on the merged tree.
- **Superseded autoplan lines.** On a `shipmate plan` run only, one line per
  earlier autoplan run, ascending run id: `⚪ <n> check(s) from autoplan run
  [#<run>](<run url>) still read red on this head; this run's plan supersedes
  them, and they stay until a push plans a new head or a re-run of that run
  replaces them.` The same run may start that re-run (§Post-plan topology,
  `summary`). A check
  counts when it is a `shipmate / plan / ` check of one of the head's
  `pull_request_target` runs of `.github/workflows/shipmate.yml`, the newest of
  that name among those runs' checks, and it completed with a conclusion other
  than `success`, `neutral` or `skipped`; an App-mirrored check of the same name
  does not hide it. A consumer job named `shipmate / plan / …` in any other workflow
  run never counts. When the autoplan runs cannot be listed, the lines are left
  out with a warning; when the cell lines leave them no room under the
  65,536-character cap, they are left out with a warning.
- **Stacked holder lines.** One line per lock holder stacked on this pull
  request (§Cell line) that holds a changed cell, lowest first: ``🔒 #<n> is
  stacked on this pull request through #<b>, #<c> and holds <k> of its changed
  cell(s). Retarget #<n> to <default branch>, apply it and merge it first, or
  close it. Then re-plan this pull request. If the lock remains, use `shipmate
  unlock <env> --evict` once #<n>'s apply and auto runs have ended.``, its chain from this pull
  request outward (` through #<b>, #<c>`, absent for a holder based on this
  pull request's head branch). Then one line per such holder whose walk was cut short, lowest
  first: `🔒 could not tell whether #<n> is stacked on this pull request
  (<reason>)`, the reason on one line, followed by `; re-plan or try the
  eviction once its apply and auto runs have ended` when no environment where `#<n>` holds a changed cell has a holder
  that blocks the eviction (the commands section above), else by `; the eviction is blocked
  by #<a>, #<b>`, naming those blocking holders (`#<n>` itself when its walk ran
  out of pages); it never changes the gate. This hint does not depend on the
  commands section: with `command_hints` off, or the section left out over the
  size budget, the line still reads the same, and `shipmate unlock <env>
  --evict` still works where nothing blocks it. When the cell lines leave them
  no room under the 65,536-character cap, they are left out with a warning. A drift
  pull request has no `could not tell` line.
- **Open holder lines.** On a drift pull request (§Comment-ops), one line per open
  lock holder that is not stacked and holds a changed cell, lowest first: `🔒 #<n>
  is open and holds <k> of the changed cell(s). Leave them until #<n> merges or
  closes: this plan would undo what it applied.` It never changes the gate. When
  the cell lines leave them no room under the 65,536-character cap, they are left
  out with a warning.
- **Doctor line.** `⚠️ shipmate doctor found N warning(s) beyond repository
  settings and the engine release check in this run: see [the run](<run url>)`,
  under any verdict. `N` leaves out the repository-settings warnings and the
  engine release check's warnings that a pin differs from the latest release,
  which the linked run also shows. When
  the cell lines leave it no room under the 65,536-character cap, it is left
  out with a warning.
- **Unmanaged line.** `⚪ N changed stack(s) carry neither an env/* tag nor
  shipmate/local and are not managed by shipmate: <paths>`, for the changed
  unmanaged stacks that are not local (§Tag grammar), naming at most ten paths
  within 1,000 characters, then `, and M more`. When not even the first path
  fits, it ends `; their paths are too long to list here.` When the cell lines
  leave it no room under the 65,536-character cap, it is left out with a
  warning.
- **Lost pairs line.** `⚪ N stack / environment pair(s) lost their env/* tag
  in this pull request and are no longer planned or applied: <pairs>`, each
  `<stack> / <env>`, for the stacks that keep another `env/*` tag; a stack that
  lost its last tag is on the unmanaged line instead, or on neither when it is
  local, so no stack is named on both. Same caps and fallback as the unmanaged
  line, ending `; their pairs are too long to list here.` A drift sweep has
  no such line. On both lines each name is
  escaped like a cell line's stack, `@` included.
- **Environment heading.** `#### <env>: N cells, M changed` (`1 cell` for one),
  with a blank line on both sides, `<env>` escaped like a cell line's.
- **Cell line.** `<circle> <stack>: <state> <a href="<url>">plan</a>`, under its
  environment's heading; the held body's lines and a plan cell's own step
  summary line name the environment, `<circle> <stack> (<env>): <state>`.
  The circle is 🟢 for no changes and 🟡 for changes, deliberately two-state: a
  destroy count also covers ordinary replacements, so impact is carried by the
  counts rather than by a severity colour. `<state>` is `no changes`, or for a
  changed cell `+a ~c -d`, then `, N import` and `, N forget` when either count
  is above zero, or `+? ~? -?` when the counts could not be derived. Counts
  that could not be derived warn `plan text for <stack> / <env> has no single
  OpenTofu tally line; its counts render as ?`. `<url>` is the cell's `shipmate / plan / <env> / <stack>` plan-job check
  run; when the check run cannot be resolved, it is the workflow-run URL.
  `<stack>` and `<env>` are escaped, and each `@` in them is followed by an
  empty HTML comment (`@<!-- -->`), so a stack path cannot mention a user or
  team; the apply comment's cell lines and its notes' bold cell names and the
  doctor report's check headers do the same. A changed cell another pull request
  holds a cell lock on ends its line with ``  🔒 locked by #<n> ``, or ``  🔒 locked by
  an unknown holder `` for an unknown holder (§Cell locks). When `#<n>` is stacked
  on this pull request (§Comment-ops defines it), the marker reads ``  🔒 locked
  by #<n>, stacked on this pull request ``, and a stacked holder line under the
  verdict names its chain and explains it. A pending gate then reads
  `stacked #<n> holds <k> cell(s); retarget it to <default branch> and merge it first` in
  place of its generic description, naming the lowest stacked holder and
  counting its changed locked cells. The marker is part of the bare line, so the
  size budget never sheds it. It degrades: a lock read that fails warns and
  marks no cell; a closed or merged `#<n>`, or a run that cannot tell this pull
  request's head branch or the default branch, renders the plain marker, no
  stacked holder line and the generic pending description; a walk of `#<n>` cut
  short renders the plain marker, a `could not tell` line (none on a drift pull
  request) and the generic pending description.
- **Fold-out.** A changed cell with plan text renders as
  `<details><summary>` + its cell line + `</summary>`, then the rendered plan
  inside a `diff`-tagged code fence (change signs moved to column 0; `~` mapped
  to `!`). OpenTofu's `Note: Objects have changed outside of OpenTofu` block,
  through its `─` rule, renders as one line,
  `ℹ️ <n> object(s) changed outside OpenTofu; the full note is in this cell's apply check.`,
  where `<n>` counts its `has changed` and `has been deleted` headers. The block
  renders unchanged unless it opens the plan and the cell's apply check holds it
  through its rule. `plan.txt`, the apply check and the step summary keep the
  full note. An unchanged cell is its bare line only.

GitHub caps issue-comment bodies at 65,536 characters. The comment is built to
a smaller budget: each changed cell's fold-out degrades, in order, full plan →
truncated plan (cut at a line boundary, with a link to the pull request's
Checks tab, where the cell's apply check holds up to 65,535 bytes of the plan,
§Check names) → the cell's bare line. The space every remaining cell's bare
line and every environment heading need is reserved up front, so an early
giant plan cannot starve a later cell, and every cell keeps its line and its
link. Every changed environment with plan text shows a fold-out before any
shows a second, unless an equal per-environment share of the room left after the
bare lines is too small to hold a truncated plan; then the cells fill in comment
order. The command section is added only after every cell is sized, only when
the whole body with it stays within the budget, and never shrinks a cell;
leaving it out warns nothing. Its `auto` paragraphs are the exception: their
room is reserved with the head, and only the 65,536-character cap drops them,
with a warning. If even the bare lines alone cannot fit the cap, the summary
fails loud rather than posting a truncated comment. Plan text is emitted only
inside a backtick fence computed to be longer than any backtick run in the text
— author-controlled plan output cannot escape the fence.

The data feeding the comment ships in the per-cell artifact
`cell-summary.<env>.<slug>`, named like the plan artifact (§Plan artifacts).
Consumers download it with the glob pattern `cell-summary.*`. It contains
verbatim:

- `cell.json` — keys `stack` (the Terramate stack path), `environment` and
  `changed` (boolean).
- `plan.txt` — the `tofu show -no-color` rendering of the reviewed plan; its
  digest is what an apply compares (§Apply-match fingerprint).

`plan-cell` (writer) and `actions/summary` (reader) are pinned by the same SHA in the
consumer's `shipmate.yml`, on its `entry.yml` reference. The summary fails loud
on a `cell.json` missing schema keys.

The publish hold step of the job that publishes (`publish` or `summary`,
§Post-plan topology) first reads the pull request's head.
When the pull request has
moved past the head this run planned, the run writes nothing on that head (no
comment, apply check or gate), with the notice
`pull request #<n> has moved past <sha>; this run writes no comment, apply check
or gate on it`, and ends green: the merge gates on the live head, not on this
one. A failed read warns (`could not read the head of pull request #<n> (<why>);
this run publishes on <sha>`) and the run publishes as below. A run that skips
its publish this way, or whose plan comment step later finds the head moved,
then decides whether the live head needs a plan. It dispatches `shipmate plan`
for the pull request when the pull request is open, the live head is not a
draft, no successful autoplan of the live head planned it, and no live autoplan
or `shipmate plan` run is about to. Every dispatch waits at least 15 s for the
push's autoplan to list; the route reads end 120 s after the first, and a live
run whose route they have not shown by then blocks the dispatch. On a dispatch
the run notices `pull request #<n> moved to <sha>, which has no autoplan run
that planned it or is in progress; dispatched shipmate plan (on demand, so no
auto apply follows it)`; otherwise it logs `pull request #<n> is <state>;
nothing dispatched`, `pull request #<n> moved to <sha>, a draft; nothing
dispatched`, `pull request #<n> moved from <sha> to <sha> while this run waited;
nothing dispatched`, `pull request #<n> moved to <sha>, which has an autoplan
run <id> in progress; nothing dispatched`, `pull request #<n> moved to <sha>;
its shipmate plan run <id> is <status> and plans the live head; nothing
dispatched` or `pull request #<n> moved to <sha>, whose autoplan run <id>
succeeded; nothing dispatched`, each naming the lowest such id. The dispatched
plan is on demand, so no auto apply follows it (§`apply_mode: auto`). It queues
behind this run in `entry.yml`'s `plan-<pr>` concurrency group; a later plan run
replaces it while it waits, and it plans the head that is live when it starts. A
hand-dispatched plan run at another ref can make the re-plan skip; `shipmate
plan` recovers. On this path a failed read, token mint or dispatch warns with
the remedy `comment shipmate plan` and dispatches nothing, and a dispatch that
may have started a plan warns to check the Actions tab before commenting it;
neither fails anything: this run's head is not the pull request's, so nothing it
writes or fails to write gates the merge.

**Re-plan after a merge.** The post-merge run's `replan` job runs after
`summary`, unless the run was cancelled, on every run attempt. It binds
`shipmate-engine`, takes the consumer's `runs_on` runner, requests no
`GITHUB_TOKEN` permission, and a failed `replan` job stays off the run's
conclusion, as a failed `warm` job does. It holds `entry.yml`'s
`post-merge-main` concurrency group while it runs, so it begins no dispatch once
10 minutes have passed since its dispatch step started, selection included: once
the budget is spent it warns ``not re-planned: the re-plan budget of 10 minutes
is spent; comment shipmate plan on #<n>, ...``, naming every pull request it did
not reach, and ends successfully. The budget bounds when a dispatch may begin,
not the job: a slow selection or a dispatch begun at its edge runs past it. The
job's 15-minute `timeout-minutes` caps the job's runtime once it starts; when it
stops the job, the pull requests it had not reached get no plan and no warning.
It mints an App token with `actions: write`, `pull-requests: read` and `checks:
read`, lists the open pull requests into the default branch, and dispatches a
comment-less `shipmate plan` for each one that is not a draft, carries an App
apply check in any state, and has a check naming a stack the push changed, or
any check when the push changed a path outside every stack. The changed stacks
include their module dependents, and a push whose previous tip is unknown, that
changed a path git quotes, or whose serialized `push` output passes 64 KiB, counts
as changing a path outside every stack. The new plan marks each cell the push changed behind (Behind cells,
above), so the pull request learns the base moved without anyone commenting.

A pull request with a live App `apply` or `auto` run is skipped and named in a
notice: ``pull request #<n> was not re-planned: its <verb> run <id> is live,
and a plan now would republish the apply checks it applies from``. Every pull
request is judged from one live run listing, and the skip covers only the runs
that listing shows live: a run that starts after it, or that it misses, can
get a plan dispatched into it. That apply never completes the new plan's checks
(§Apply check lifecycle), so they stay pending, the gate stays pending, and the
pull request applies again. A pull request whose new head's autoplan has not
yet published its apply checks when the merge lands has none on that head, so
it is not re-planned; its apply still compares the base at apply time: it
refuses or holds a behind cell, and each wave cell refuses when the base tip
moved since `detect` (§`apply_mode: auto`, Wave re-check). A failed read, an
incomplete live run listing, an App run whose title does not parse, an empty App
id or slug, an empty or malformed `push` output of `post-merge-detect`, or a
failed token mint warns and dispatches nothing; a pull request whose checks cannot be read is skipped with a
warning. Each dispatch notices ``dispatched shipmate plan for pull request #<n>:
this push may have changed a stack it plans``, or warns and goes on to the next
pull request.

The dispatched plan is on demand: it posts a new plan comment and republishes
the head's apply checks, and no auto apply follows it. An `auto` apply of the
older autoplan then refuses (§`apply_mode: auto`).
Each merge costs one plan run per selected pull request. A push that changes a
file outside every stack, the common case, selects every open pull request with
App apply checks that is not a draft, and each loses its pending `auto` apply
until it is pushed again.

The re-plan is display-only, and a pull request it skips or fails on is not
re-checked until it is planned again. A cell that pull request already applied
has a completed apply check, so no apply of its head checks it: every apply
form checks only the cells whose apply check is still pending. A base merge over that cell, after an eviction
released the pull request's lock or with a base change that planned no change
for the cell, is then re-applied by no run. The next plan of the pull request
(an autoplan of a push, or `shipmate plan`) checks every changed cell, applied
ones included, and finds the cell behind. The drift sweep reports the reverted
state.

Before it publishes the first apply check, the publishing job writes the gate
`pending` with its publish hold, `Plan run <id> holds this while it publishes;
if that run has ended, re-plan (comment shipmate plan or push)`, so a job that
dies with only some checks published leaves a hold that no refresh greens. The
job writes a `failure` hold instead, reading `re-plan this pull request (comment
shipmate plan or push): its plan run ended before writing a final gate`, when
it cannot read or build what it needs to publish the apply checks, whether or
not it downloaded a cell summary: a failed download leaves none over planned
cells. `publish` writes its publish hold in that case and stops, and `summary`
tries again. The apply checks
publish after the plan comment is written, so a plan comment that could
not be listed or written ends the job with no apply check published, and a
`shipmate apply` refuses as it does over a partial plan. A summary job
that fails part way posts a plan comment only if its `Write the plan comment`
step posted it before the failure. The job's final gate write
replaces the hold. A run whose plan job was cancelled writes no final gate; it
turns this run's publish hold `failure`, whichever attempt of the run wrote it,
reading `re-plan this pull request (comment shipmate plan or push): its plan
job was cancelled before it published`. When no attempt of the run wrote a
publish hold, the cancelled run leaves the gate as it was. A `summary` job
that fails after the publish hold leaves it to `gate-hold`, which turns it
`failure` (§Post-plan topology). Each turns only this run's publish hold, and
only while it is the newest gate.

Two publish holds stay `pending` with no writer to end them: a cancelled plan
run's, until the next plan run of the head replaces it, and the hold on a head
the pull request moved past at the plan comment step. Each blocks a merge of
the commit it is on, where a ruleset requires the gate, and no refresh greens
either.

The job publishes only the apply checks its own run has not published yet. A
`summary` that is re-run, or that runs after a `publish` that failed part way,
therefore leaves alone a check an apply has completed, or is completing, since. It refuses before writing anything when a
newer plan run of the same
head holds the gate with a hold or its publish hold (`plan run <id> holds the
gate of <sha> and is newer than this run`) or published apply checks there (`plan run <id>, newer than this run
(<id>), published apply checks on this head`), so an older run never overwrites
a newer run's gate or checks. That refusal is a notice, and the job
ends green and runs none of its later steps. For a cancelled autoplan,
"Re-run failed jobs" re-runs every failed or cancelled job, so it clears the
checks only when none of them had already uploaded its plan; a full re-run
(`gh run rerun <id>`) fails every cell that already uploaded its plan,
successful ones included, because the artifact names carry no attempt and the
upload does not overwrite. A re-run waits in `plan-<pr>` for the plan run in
flight (§Post-plan topology). The apply-check publish and the
final gate write each read the statuses again and refuse, writing nothing and failing the step, when a newer run of the same head
holds the gate by then; a
failed read writes nothing either, so the publish hold stands. A final write
whose first attempt landed although it reported a failure stays written. A write
that GitHub's secondary rate limit refuses is retried
([`docs/troubleshooting.md`](docs/troubleshooting.md) §`waiting 60 s for
GitHub's secondary rate limit, then retrying: command failed (1): gh api ...`).
A final `pending` gate is followed by a refresh, unless this run published a
queued apply check, which cannot be done yet, or found a behind cell, whose gate
only a new plan lifts: when every apply check is already done, the summary
greens the gate itself. A failed refresh warns and leaves the `pending` standing
until an apply refreshes it. A refresh refused by a hold warns that the gate is
held: it stays held until a new plan run rewrites it.

A run with incomplete evidence publishes no apply check at all, changed or not:
a `detect` or plan job that did not succeed (a plan job `skipped` while cells
were planned included); cell summaries that are not one for each planned cell; or
cell summaries the run did not count, which holds the gate with `the cell
summaries were not counted, so this run's evidence is unknown; re-plan before
merging`. The gate holds every such run except one whose plan job was
cancelled, for which it writes no final gate: it turns this run's publish hold
`failure` and leaves any other hold standing. A
plan job skipped with no cell planned is the empty matrix and is not held.
Apply checks an earlier plan run of the same head published stay, and a
`shipmate apply` applies those when that run published every one of its checks
and the head's newest plan run did too (§Apply-match fingerprint); on a head
with none it names no plan run and is refused (§Comment-ops, "undiverged").

## Apply result comment

Every apply run — targeted `shipmate apply <env>`, bare `shipmate apply` and an
`auto` apply, all through `apply.yml`; the post-merge run, `post-merge.yml`,
posts none and replies only when it refuses (§Outcome reply) — posts a fresh PR comment via
`actions/apply-summary` (Who posts, below). Unlike the plan comment above, it
carries no marker and nothing minimizes it: every run's comment is new and stays visible, so a
failure-then-retry sequence stays visible as separate comments rather than
hiding the evidence of the failure — an audit trail. A run refused or
cancelled at `apply-run.yml`'s `review` job (the pull request closed, re-pushed or
turned draft since the comment) posts no result comment and writes no gate. It
posts the outcome reply, which links the run, only when `review` admitted it: a
refusal in a check step, a claim another run owns, a claim refused or failing
before its reaction POST (its key check, token mint, or actor and id checks), a
cancel before admission, a pull request `review` read as missing or not open,
and a refused `auto` run post none. A claim whose reaction POST fails, or whose
answer is neither a new reaction nor an existing one, posts its own ``🔴 failed: could not claim this command
for its run`` reply instead (§Outcome reply; §Comment-ops, "Reactions and the
comment claim").

**Who posts.** On a run whose `detect` finds exactly one cell to apply, the
cell's `save` job posts the comment on the run's first attempt, once that cell
applied and `save` completed its apply check, and only on complete evidence:
the head's newest App apply check of the cell reads completed `success`, the cell's
summary is the only one and reads `applied`, and `detect`'s report reads
complete. A miss, a failed download or listing included, posts nothing from
`save`, and `summary` posts. `summary` posts whenever no `save` posted: a run of
more cells or none, a failed or cancelled cell, a run attempt above 1, whose
`save` jobs never post. Once `save`
posted, `summary` skips its downloads and post, and still refreshes the gate
and ends the run's check (§Apply run check). Whenever `save`'s `posted` output
does not reach `summary` after its POST landed, `summary` posts a second comment
for the run: for example after a lost runner, after the post step stopped at its
3-minute timeout, or after a POST that GitHub accepted but whose response was
lost. In the last two cases `save` stays green. After a lost runner, `save` and
the run's `waves` job read `failure`; on a run with no other waiting cell, the
second comment's verdict then reads `🔴 failed, 1 applied` beside `save`'s 🟢
one. `summary`'s verdict also reflects the failed workflow result and any
waiting cells. In every case the cell's apply check stays completed `success`. A check that reads held, titled `State not confirmed`, instead (a stale
read, or a write racing the completion) follows `docs/troubleshooting.md`
§`The apply step ran and its state is not confirmed`.

Structure, in order, blank lines between the parts, each part present only when
it has content: the header, the verdict line, an `auto` run's line
(§`apply_mode: auto`), the behind line, the error fence, one line or fold-out per row, the notes,
the footer lines, and, under any verdict but 🟢, the help hint
``Comment `shipmate help` for the available commands.`` A 🟢 comment has no
footer. A run with no rows to render is the header, the verdict line, an `auto`
run's line, the behind line, the error fence, the footer lines and, under any verdict but 🟢,
the hint. The behind line, ``⚪ not applied, behind <base>: <cells>. Update the
branch from <base> and push.``, shows when a bare or targeted `detect` refused
cells behind the base (§`apply_mode: auto`, Behind the base, bare and
targeted): it names each as `<stack> / <env>` comma-separated and the base
branch, from the report that refusal wrote, with or without a refusal text. The error fence shows when `detect` or the lock step (§Cell locks, Acquisition) failed with an
`::error::` (whatever its cause, a failed tool or API call included), or when a stage's `entry` apply-check snapshot step refused with its `refusal` output on a one-lane run, or on a run of several lanes when no lane that finishes later ends without a refusal: its first error on one
line, followed, when a failed lock acquisition left a cell lock, by each lock left and the
remedy (§Cell locks, Acquisition), in a plain code fence, cut at 4,000 characters and fenced longer than any
backtick run in it. The fence shows one error: a failed `detect` skips the lock step and the stages, a failed lock step skips the stages, and of several refused stages one shows. A job that failed without an `::error::` renders no fence.

- **Header.** `### shipmate apply <env>` for a targeted run, `### shipmate
  apply` for a bare or `auto` one; the environment headings and the footer lines name the
  environments.
- **Verdict line.** With rows: one count per display status, in the order
  `N failed`, `N not recorded`, `N not attempted`, `N blocked`, `N applied`,
  zero counts omitted, joined by `, `, then `N waiting` when cells wait (see
  the waiting line below), `N locked` when another pull request locks
  pending cells (see the locked line below) and `N held (base changed)` for an
  `auto` apply's overlap cells that are not also locked, so a cell under both
  causes counts once, under `N locked` (see the overlap line below), and
  `N held (not applied earlier)` for an `auto` apply's attempted cells (see
  the attempted line below), then
  `N environments pending` (`1 environment pending`) for the distinct
  environments the run did not apply: held for review, left to a bare apply,
  `targeted` or skipped. A targeted run's report names no other environment,
  so its line never carries this token.
  The outcome word: `refused` when the run failed on a refusal by rule: a
  cell behind the base (bare or targeted), a targeted apply's review refusal,
  a bare or targeted apply's `shipmate plan` run still live after its wait or
  replanned during it (§Comment-ops, "One apply run per pull request"),
  or a cell another pull request or an unknown holder locks, refused by the
  lock step with no lock named left (the collided call's creates never
  landed); the pull request's earlier holds, the locks it re-entered, stay
  held. Any other refusal, a lock refusal that names a lock
  left (`<n> cell lock(s) left:`), and a failed setup, tool or
  API call read `failed`, as does any other failed job. `cancelled` when no
  job failed and a job ended `cancelled`, whether the run was cancelled or
  only the job was (§Comment-ops names the causes). A run cancelled after
  `review` succeeded and admitted it posts its result comment with `cancelled`,
  unless a one-cell run's `save` posted the result comment first: that comment
  stands and no `cancelled` comment follows. `outcome` replies only when the
  run was cancelled before `review` ended or the post failed (§Outcome reply). `refused` and `cancelled` always lead the
  counts. `failed` leads them when no row is failed or blocked, so an apply run
  that dies before any cell reports (a missing/denied apply environment) still
  surfaces a failure signal. A
  not-recorded row does not suppress it: it describes one cell in one
  environment and says nothing about a different environment whose job died
  before reporting. The circle is 🔴 for any outcome word, else the worst of
  the rows' circles and, when cells wait, are locked or are overlap or attempted cells, or
  an environment is pending, ⚪ (🔴, 🟠, 🟡, ⚪, 🟢 in that order), so such a
  run is never 🟢. With no rows, the first that holds: `🔴 refused`,
  `🔴 failed`, `🔴 cancelled`,
  `⚪ nothing applied, environments are held for review`,
  `⚪ nothing applied, pending cells are held; the lines below say why` (an
  attempted cell beside a locked or overlap cell),
  `⚪ nothing applied, pending cells are locked or the base also changed their
  stacks` (a locked cell and an overlap cell, the same cell or not),
  `⚪ nothing applied, pending cells are locked`,
  `⚪ nothing applied, the base also changed the pending cells' stacks`,
  `⚪ nothing applied, an earlier apply run did not apply the pending cells`,
  `⚪ nothing applied, cells wait on pending cells they run after`,
  `⚪ nothing applied, the pending environments wait on the lines below` (a run
  that left a pending environment to a bare apply, a `targeted` one or a skipped
  one), or
  `🟢 no pending applies`. The line ends
  `at [<sha7>](<commit url>) in [run #<n>](<run url>)` for the pull request
  head, as the plan comment's does.
- **Unread report.** `🔴 could not read the detect report; see the run`, under the verdict
  (and under the auto line when there is one). The comment's fields (the dispositions,
  waiting and held cells, environment order and autoplan actor) come from `detect`'s report,
  a file with no size cap, so the limit on `detect`'s outputs does not apply to it. The
  `detect` job writes an empty, incomplete report as its first step; `apply-detect` replaces
  it with the complete one when it gets that far. The job uploads whichever is there, after a
  failed step too, as the artifact
  `apply-report-<run attempt>-<random token>`, kept 7 days. `detect` outputs that name and
  `summary`, or a one-cell run's `save`, downloads exactly it. "Re-run all jobs" runs
  `detect` again, under a new name; "Re-run failed jobs" does not re-run a `detect` that
  succeeded, so `summary` reuses its outputs and downloads the report that attempt uploaded;
  once the artifact has expired, that re-run reads the report as unread. An incomplete
  report is read only when the `detect` job failed with an `::error::` (its `refusal` output
  is non-empty), so a detect stopped by one renders no such line when its report arrives.
  The line shows when the artifact is missing (the upload or download failed, or `detect`
  never ran), or the file is unreadable, not a JSON object, incomplete with an empty detect
  `refusal` (a crash, or a failed checkout that named no error), or not the shape the
  comment reads: a field of another type, a list of environment names holding something
  else, a waiting or held cell without its string keys, a held cell neither `locked` (with a
  numeric, null or absent holder), `overlap` nor `attempted`, or a `skipped_after` value
  that is not a list of names. Every field then reads empty, which alone would read
  `🟢 no pending applies` over pending cells, so the verdict is never 🟢: a run with an outcome word
  reads it (`🔴 refused`, `🔴 failed` or `🔴 cancelled`), any other `⚪ result unknown`, or with
  rows its counts followed by `result unknown`.
- **Environment heading.** `#### <env>: N cells, <counts>` (`1 cell` for one),
  `<counts>` the verdict line's counts for that environment's rows, with a
  blank line on both sides, one per environment in the plan comment's order,
  from the report's `env_order` (a bare apply orders every
  environment with an apply check on the head, a targeted one names its
  environment).
- **Row line.** `<circle> <stack>: <state> <a href="<url>">logs</a>`, one per
  expected cell, under its environment's heading. Every row but a not
  attempted one comes first, then the not attempted rows, each group sorted by
  stack:

  | Display status | Circle | `<state>` |
  | --- | --- | --- |
  | applied | 🟢 | `+a ~c -d`, then `, N import` and `, N forget` when above zero, from the apply output's last `Apply complete!` line; `applied` when there is none |
  | not recorded | 🟠 | the applied state, then `, not recorded` |
  | failed | 🔴 | `failed` |
  | blocked | ⚪ | `blocked: <reason>` |
  | not attempted | 🟡 | `not attempted` |

  Each cell line links its apply job's log, or the workflow run when the job
  is not found. An applied, failed or not-recorded row with apply output renders as a
  fold-out (`<details><summary>` + its line + `</summary>`, then the output in
  a plain code fence); every other row is its bare line. An expected cell whose
  artifact never arrived (its stage was skipped after an upstream
  failure, or the run was cancelled before upload) is not attempted unless its
  apply check is already done (see the derivation rules below).
- **Notes**, each on its own line when it has content: `state lock held:`,
  naming each cell whose apply could not acquire the lock, the lock id, when it
  was taken, the `shipmate unlock` command, and what to do before another apply
  (§Comment-ops, "Unlocking is not recovery"); ``stale plan: <cells>. The
  cell's state changed after this plan; comment `shipmate plan`, review the new
  plan, then apply.``, naming each failed cell whose apply output holds
  OpenTofu's `│ Error: Saved plan is stale` line once its colour is stripped,
  at most five then `and <n> more`; `state not confirmed:`, naming
  the cells whose apply check is held; `not recorded:`, naming the
  not-recorded cells; and ``not attempted: the apply checks stay pending;
  retry with `shipmate apply <env>`.`` (the bare `shipmate apply` when the run
  covered all environments), qualified to run after the `state not confirmed:`
  cells are recovered when that note is present, and always followed by a
  pointer to §`The apply step ran and its state is not confirmed`.
- **Footer lines**, one per line: the bare and `auto` forms' environment
  dispositions, then, in every form, one line per lock holder and environment,
  then, in the `auto` form, the overlap line and the attempted line, then one line per waiting cell. The comment
  states no gate line: the `shipmate / gate` status shows the gate's state.

The expected cells are the cells `detect` puts in the run's waves; a `detect`
whose `cells` output is empty expects none. A cell counts as attempted when its
artifact downloaded or its apply check is already done, so the comment never
claims nothing is pending while holding evidence that an apply ran.

The disposition lines are one per environment and cause, per lock holder and
environment, or per waiting cell.
The rows form and the no-rows form carry the same set, and the size budget
never sheds a footer line — so the comment's most actionable warning cannot be
lost on either path. In the order they render:

- **targeted** — ``🟡 <env>: left pending (targeted), comment `shipmate apply <env>` ``.
- **left pending (not auto)** — ``🟡 <env>: left pending (not `apply_mode: auto`),
  comment `shipmate apply` ``, one per pending environment an `auto` apply leaves
  to a bare apply because it is neither `auto`, `targeted` nor held
  (`bare_envs`). Only the `auto` form renders it.
- **skipped** — `⚪ <env>: skipped, waits on <pred> (<remedy>)`, more than one
  predecessor separated by `; `. Each `<pred>` is a transitive `needs`
  predecessor not fully applying for a cause of its own (`skipped_after`), and
  `<remedy>` follows its kind: `` apply it first with `shipmate apply <pred>` `` for
  a `targeted` one, `it is held until the pull request is approved` for a held
  one (`` , then comment `shipmate apply <pred>` `` when also `targeted`), `a cell of
  it does not apply this run; see its line below` for one holding a locked,
  overlap, attempted or waiting cell, and otherwise, an `auto` apply's environment that is
  not `auto`, `` comment `shipmate apply`, which applies them in order ``. A detect
  report whose `skipped_after` names nothing for it renders the cause-agnostic `⚪ <env>: skipped,
  ordered after an environment not fully applying this run`.
- **held** — `⚪ <env>: held, the review state does not permit applying`. A held
  environment that is also `targeted` is listed once, here and not on a targeted
  line, with its command: ``⚪ prod: held, the review state does not permit
  applying; once it clears, comment `shipmate apply prod` ``, since a bare
  apply would not pick it up even once the hold clears. A held environment that
  is not `targeted` names no command. When any environment is held, one line
  follows: `held: get an approving review, or resolve or dismiss a
  requested-changes review. The run log's apply-detect notice names the
  decision seen.` The held lines are deliberately cause-agnostic: two
  distinct decisions hold an environment (`REVIEW_REQUIRED` on a `review: true` env,
  or `CHANGES_REQUESTED`), and only the run's
  own apply-detect notice carries which one.
- **locked** — ``🔒 locked by #<n>: <cells>. Wait for #<n> to merge or close,
  then re-plan. If #<n> has already merged or closed, comment `shipmate
  unlock <env> --evict` once #<n>'s apply and auto runs have ended.``, one per pull
  request `#<n>` holding a cell lock on pending cells of `<env>` (the report's `held_cells`
  with `cause` `locked`), naming each as `<stack> / <env>` comma-separated. A lock whose holder is
  unknown renders ``🔒 locked by an unknown holder: <cells>. Comment
  `shipmate unlock <env> --evict`.`` Every form renders these lines.
- **overlap** — ``⚪ held, the base changed these stacks after this branch left
  it: <cells>. Update the branch from the base and push.``, one line naming each
  of an `auto` apply's overlap cells (the report's `held_cells` with `cause`
  `overlap`, §`apply_mode: auto`: a stack the base changed, or a behind record)
  as `<stack> / <env>` comma-separated. Only the `auto` form renders it.
- **attempted** — ``⚪ held, an earlier apply run did not apply these
  cells: <cells>. Comment `shipmate apply` to retry.``, one line naming each of an
  `auto` apply's attempted cells (the report's `held_cells` with `cause`
  `attempted`, §`apply_mode: auto`, Attempted cells) as `<stack> / <env>`
  comma-separated. A cell is never both attempted and locked or overlap. Only
  the `auto` form renders it.
- **waiting** — `⚪ <stack> / <env>: waits on <stack> / <env>, not applied
  yet; <remedy>`, one per cell left pending because a cell it runs after
  (§Fan-out) is pending and not applying this run; the second pair is that
  blocker. Every form renders these lines. The blocker is a cell that waits on
  nothing itself when there is one, so it can apply now. `<remedy>` is
  `` it is locked by #<n>; wait for #<n> to merge or close, then re-plan. If
  #<n> has already merged or closed, comment `shipmate unlock <env> --evict`
  once #<n>'s apply and auto runs have ended `` when another pull request
  locks
  the blocker cell (`` it is locked by an unknown holder; comment
  `shipmate unlock <env> --evict` `` when its holder is unknown), whatever
  else holds its environment, followed by `. The base also changed it; update
  the branch from the base and push` when the blocker is also an overlap cell,
  else `the base also changed it; update the branch from the base and push`
  when the blocker is an overlap cell, else
  `` an earlier apply run did not apply it; comment `shipmate apply` to retry ``
  when the blocker is an attempted cell, else
  `` it is held until the pull request is approved, then comment
  `shipmate apply <env>` `` when the blocker's environment is held and
  `targeted`, `it is held until the pull request is approved` when it is held,
  `` its environment waits on its `needs` predecessors, which must apply first,
  including any held for review `` when it is skipped, and otherwise
  `` apply it first with `shipmate apply <env>` ``, each naming the blocker's
  environment. The targeted form has no held or skipped environments to
  consult, so its remedy names the lock's or `shipmate apply <env>`, even for a
  blocker that waits on a review or on `needs`.

Two audit facts are not comment lines. The render step prints each as one
`::notice::` workflow annotation in its own log, environment names escaped as
workflow-command data. The notices live in the run log, so they last as long as
the repository keeps its workflow logs. GitHub caps the annotations it renders
per step, so the annotations view can show fewer than were printed; the step's
log text holds every line:

- **review-exempt** — `<env>: review-exempt, permitted to apply without an approving
  review (review: false in .github/shipmate-config.yml)`, one per environment the
  all-environments run was permitted to apply without an approving review. It
  is the audit trail such an apply leaves: `reviewDecision` is a live
  value with no history, so once the review lands nothing else in a run
  distinguishes an apply that waited for it from one that did not. It states a
  permission, never an outcome — the set is derived before any wave runs, so a
  failed wave or a skipped env-level leaves an environment named here that
  never applied, and the text carries no completion verb.
- **no review required** — `<env>: no approving review was required, so the
  default review: true had nothing to enforce`, one per `review: true`
  environment a `NONE` decision authorized. It prints in the targeted and the
  all-environments form, and names only environments with an applied, failed
  or not-recorded row — apply ran there, so infrastructure may have changed —
  so a run with no rows never prints it. It states the authorization fact and
  never that nobody reviewed: a code-owner review can still be required at an
  approval count of 0.

Row status is derived from both the per-cell artifact and the real state of
that cell's `shipmate / apply / <env> / <stack>` check on the head SHA, which
`actions/apply-summary` reads with its own App installation token (only checks
authored by the shipmate App count, judged by the newest run per name; the
comment and the gate decide a done apply check by the same rule). The pending
apply checks say what is still to apply, so they outrank the artifact, which
only records what a cell's own job believed before its check was completed:

- 🟢 **applied** — the apply succeeded and its check is recorded.
- 🟠 **not recorded** — the apply succeeded but its check is still
  pending, because the check was not completed after the apply: the run's
  completion of the check failed, or a newer plan re-created the check. A held
  cell is never not recorded (`state not confirmed`, below).
  `shipmate / gate` stays pending, and the stack needs a re-plan. The
  `not recorded:` note ends `Re-plan.` and never says re-apply. The
  `not recorded:` note names the affected cells — capped, with
  any remainder summarized as a count, since notes are part of the comment the
  size fallback cannot shed and the usual cause strands a whole matrix at once;
  the row lines always name every one of them. Each such cell keeps its full
  fold-out output.
- A cell whose check is done but whose artifact never arrived renders as a
  bare 🟢 `applied` line — never 🟡 not attempted, and it does not drag the
  `not attempted:` note along with it.
- 🔴 **failed** / ⚪ **blocked** rows are never re-derived from check state. A
  failed row against a completed check means some other run applied that cell:
  the row over-reports, nothing is stranded, and downgrading it would let an
  unrelated run's completed check hide a real failure in this one. A failed
  apply can still have changed resources, and a failed cell whose check is
  held is named by the `state not confirmed:` note.
- **state not confirmed** is a note, not a status: it names each cell whose apply
  check is held, titled `State not confirmed` (§Apply check lifecycle). Such a
  cell's row line ends `, state not confirmed`, and it is never not recorded. The
  note names up to 5 of those cells, each followed by a `save log` link to its
  `save` job when the run's job listing holds one, adds
  ``, whose apply checks are titled `State not confirmed` `` past 5, and says:
  their apply step may have run and their state is not confirmed; never
  re-run these cells' jobs or their workflow run; while their apply checks are
  held, a `shipmate apply` of this head refuses them; once a
  check is returned by hand, an apply of its reviewed plan can create the same
  resources again; before applying or merging any plan of a
  named stack in the environment named beside it, on any pull request, follow
  `docs/troubleshooting.md`
  §`The apply step ran and its state is not confirmed`, which says when to return
  the checks.
  While it is present, the `not attempted:` note's retry command is to run
  once those cells are recovered. Every `not attempted:` note also says to
  follow that section first when a cell's `save` job log names it, because the
  note reads the apply checks: a failed check scan leaves a held cell in no
  note. The held check, not the comment, stops a later apply of the same head
  (§Apply check lifecycle, In-progress checks).

If the check scan is unavailable — an API failure (warned, degraded to no
data) or an empty `SHIPMATE_APP_ID` (warned) — every name reads as *absent*,
which means *unknown*, and the comment falls back to artifact-only status.
Absence never manufactures a not-recorded row.

`cell.json` holds the strings `stack`, `environment`, `result` and `reason`;
the validator refuses a cell missing any of them
or carrying another type. Its `result` grammar is `applied | failed | blocked`. Not recorded
is a display status derived at render time, never a value `apply-cell` writes,
so the validator still rejects an out-of-enum `result`.

The 65,536-character comment cap, the up-front reserve of every row's bare line
and the degrade ladder work the same way as the plan comment's, above, but the
apply comment sizes its fold-outs in comment order, with no per-environment
share, and the truncation direction is the opposite. A plan diff is read
top-down, so the plan comment's fold-out keeps the head. Apply output is read
for its END: a failing apply's fatal `Error:` line and a successful apply's
closing `Apply complete! Resources: ...` line are both the last thing tofu
prints, so each attempted cell's fold-out instead keeps the TAIL — full output →
truncated (front cut at a line boundary, noting that earlier output was elided,
with a link to the job log) → the row's bare line. `apply.txt` itself is read
from the end of the file (bounded, never the whole file) and decoded
permissively: a non-UTF-8 byte anywhere in it becomes a replacement character
instead of aborting the render. Terminal escape sequences (colour codes and
similar) are stripped from that text as it is read, since the apply output is
tofu's own and is not required to be colour-free. Every remaining row's bare
line and every environment heading is reserved up front. When even the bare
lines exceed the cap, the comment falls back to a compact form with no headings:
every row keeps its line, which then names its environment
(`<circle> <stack> (<env>): <state>`), and its `logs` link, a blocked row's state reads `blocked`
without its reason, and, when a row is blocked, one note follows the row lines:

`blocked: each blocked cell's reason is in its logs.`

In the compact form each environment disposition is one line naming its
environments comma-separated (`<envs>`), in the per-environment order, and the
waiting cells are one line per blocker, keeping every blocker and its remedy;
the `held:` remedy line, the locked lines, the overlap line and the attempted line are unchanged:

- `` 🟡 left pending (targeted): <envs>; comment `shipmate apply <env>` for each ``
- ``🟡 left pending (not `apply_mode: auto`): <envs>; comment `shipmate apply` ``
- `⚪ skipped, waits on <preds>: <envs>`, one per distinct `<preds>` with its
  remedies, as on the per-environment line
- `⚪ held, the review state does not permit applying: <envs>`, followed by
  `` ; once the hold clears, comment `shipmate apply <env>` for <envs> `` naming
  the held environments that are also `targeted`, when there are any
- `⚪ waiting on <stack> / <env> (<remedy>): <cells>`, one per blocker, naming
  every cell waiting on it comma-separated as `<stack> / <env>`, in first-seen
  order

A 256-cell run needs this form when every cell is blocked, because a blocked
reason is the one free text a bare line carries, and when it names hundreds of
environments in its dispositions, because each environment otherwise gets its
own footer line.
Past the compact form the render fails loud rather than post a comment that
would exceed GitHub's cap.

The data feeding the comment ships in the per-cell artifact
`apply-summary.<env>.<slug>` (see Apply summary artifacts, above); per-cell
log links resolve against the run's job-name listing by the cell job name
`<stage> / <env> / <stack> / <apply|save>`, whose stage segment is `L<i>-W<w>`, and degrade to the workflow-run URL on no match.

## Outcome reply

An apply run (targeted, bare or `auto`) or a `shipmate plan` run that ends
without posting its result posts one reply on the pull request when its
`outcome` job runs and can post; **Apply** and **Plan** below list when it does
not run, and a missing App key or a failed mint or post leaves no reply. The
`outcome` job of `apply.yml` and of `plan.yml` posts it: bound to
`shipmate-engine`, `permissions: {}`, on `ubuntu-slim`, checking nothing out. It
mints an App installation token with `pull_requests: write` to post it. A
post-merge run's `summary` posts the same reply the same way, with the verb
`post-merge` and its `detect` refusal, which the reply posts in a fence after
the verdict (§Apply check lifecycle, After a merge).

The reply is the header `### shipmate apply` (with `<env>` for a targeted
apply; an `auto` run uses `apply`), `### shipmate plan` or
`### shipmate post-merge`, a blank line, the
verdict line, a blank line, and the footer
``[<verb> run](<url>). Comment `shipmate help` for the available commands.``,
where `<url>` links the run that posts the reply and `<verb>` is `apply`,
`plan` or `post-merge`. A post-merge run's `detect` refusal takes precedence
over every verdict below: the verdict line reads
``🔴 failed: the post-merge run stopped; its reason:``, the refusal follows
in a fence, then, when it was cut, the line
``The reason was cut at 4,000 characters; the run's log holds the whole of it.``,
and the footer reads ``[post-merge run](<url>). Comment `shipmate help` for the available commands.``
(§Apply check lifecycle, After a merge). Otherwise
the verdict line is one of:

- refused: ``🔴 refused: its review check stopped the apply run before any cell applied; the reason is in that run's log.``
- cancelled: ``🔴 failed: the apply run was cancelled before it posted a result.``
- summary cancelled: ``🔴 failed: the <verb> run posted no result: its summary was cancelled before it posted a result.``,
  followed for `apply` by `` Its cells' results are on their apply checks.``
- retargeted: ``🔴 failed: the plan run posted no result: the pull request now targets another base branch. A new plan appears when the base change's own run re-plans it; if none appears, comment `shipmate plan`.``
- ended before a result: ``🔴 failed: the <verb> run ended before it posted a result; the reason is in that run's log.``
  for `plan` and `apply`; for `post-merge`, ``🔴 failed: the post-merge run failed; its reason is in the run's log.``

**Apply.** `outcome` sits in `apply.yml`, outside the pull request's apply queue
(§Comment-ops, "One apply run per pull request"), and reads the inner run only
through `apply-run.yml`'s outputs. An output that did not arrive reads empty:
every one when the call was cancelled while it waited in the queue, and a job's
own when that job never ran. A call that failed, or was cancelled after its jobs
started, still passes the results and outputs of the jobs that finished. Empty
never selects the refused text. `outcome` runs under `always()` when `review`
recorded that this run owns the command (its claim owned the comment, or the run
is `auto`), which also means the run passed every check of `apply.yml`, a
canonical pull request number included, and either `apply-run.yml` did not
output `posted` as `true` (neither `summary` nor a one-cell run's `save` posted
the result comment) or `summary` did not end `success`. When `posted` reads
`true`, `outcome` posts no reply and only ends the `shipmate / apply run` check
(§Apply run check). So no reply is posted for a dispatch that `review`'s check
steps or claim refuse (a failed claim posts its own reply), for a run whose
claim reads taken, for a run cancelled while it waits in the queue or in
`review` before the claim is recorded, or for a call that fails before `review`
records the claim, for example a load-time error or a `review` runner lost
before its outputs: the run is red, and its `shipmate / apply run` check, if
created, stays `in_progress` (§Apply run check). `actions/apply-summary` writes
`posted` only after its result comment's POST succeeded. `review` outputs
`unbound` as `true` just before its two refusals that read the pull request as
missing (a null `pullRequest`, or a query error whose body names `NOT_FOUND`) or
not `OPEN`; a failed `review` with that output, or in an `auto` run, skips
`outcome`. When the conditions above hold for any other failed `review`,
`outcome` runs with the refused text, and the reply still needs its own key
check, mint and post. The reply is:

- refused when `review` failed;
- otherwise cancelled when `apply-run.yml`'s `review`, `detect`, `lock` or
  `waves` ended `cancelled`;
- otherwise summary cancelled when `summary` ended `cancelled` and no other job
  did, for example when it arrived at a full gate-writer queue for the head;
- otherwise ended before a result.

`summary` runs after a run cancel once `review` succeeded and admitted the run,
and posts the result unless a one-cell run's `save` posted it, so the cancelled text appears only when the run was
cancelled after `review` recorded the claim and before it ended, or `summary`'s
post failed. One known limit: a cell cancelled at a full queue of its cell's
concurrency group, in a run whose `summary` post failed, gets the cancelled
text.

After posting its reply, or with no reply when `posted` reads `true`, an apply
run's `outcome` completes the run's `shipmate / apply run` check `neutral`
(§Apply run check). A reply that was not posted leaves the check `in_progress`.

**Plan.** `outcome` runs under `!cancelled()`, so a cancelled `shipmate plan`
run posts nothing: a push cancels a dispatched plan through the fence's
`cancel-in-progress`, and the push's autoplan answers. A `shipmate plan` run
replaced while it waits in `plan-<pr>`, by a later arrival such as an autoplan
re-run (§Post-plan topology, `summary`), ends cancelled and posts nothing
either; comment `shipmate plan` again. It runs only on an
on-demand run, under `summary`'s fork clause, when `summary` did not output
`superseded` as `true` and its comment write printed none of `created`,
`moved` and `closed`. A superseded run posts nothing, and neither does a run whose pull
request moved past its head, one whose plan job was cancelled included: the
live head is replanned instead (§Plan comment). A run that found the pull
request no longer open (`upsert` is `closed`) posts nothing either. A run whose plan job was
cancelled on a head that did not move replies as below. The reply is:

- summary cancelled when `summary` ended `cancelled` and the run was not
  cancelled, for example at a full gate-writer queue for the head, and
  `gate-hold` holds the gate;
- otherwise retargeted when `summary` found the pull request on another base
  branch (`upsert` is `retargeted`) and wrote nothing;
- otherwise ended before a result. That covers a `summary` that failed before
  or at its comment write, and a plan cell that ended `cancelled` without a run
  cancel (a job timeout): its `summary` holds the gate and writes no comment.
  It also covers a `summary` skipped because `detect` succeeded on a head or
  base branch other than the one `facts` resolved.

A commanded plan whose `facts` job failed after its claim owned the comment
gets the ended text, posted to the dispatch's `pr_number`, which `claim`
checked before it reacted. A run whose claim was skipped (an autoplan, the
replan) posts nothing when `facts` failed: nothing checked that number.

Either way, `outcome` runs only when the claim owned the comment or
was skipped: a run whose claim reads taken does nothing, and a failed claim has
posted its own reply.

A push to a draft pull request, or a manual cancel, cancels a dispatched
`shipmate plan` run, which then ends with no answer: a draft autoplan writes no
plan comment, and `outcome` does not run in a cancelled plan run.

A run that never reaches `outcome` (a failed `guard`, a workflow startup
failure) leaves only 👀 on the command comment.

A reply that cannot be posted warns `could not post the no-result reply` and
the job passes. A missing App key or a failed token mint fails the job, in a
run that already ended without its result.

## Apply-match fingerprint

Each plan stores a fingerprint (`fingerprint.txt` in the artifact): `sha256`
over the sorted JSON of every non-empty `TF_VAR_*` environment variable
(name→value) plus `TF_WORKSPACE` when it is set. Ephemeral credential vars
(`AWS_*`, etc.) are excluded, and so are the cell's role, credentials region,
service account and provider, and its Azure tenant, subscription and client ids:
a change to one of them in the identity between plan and apply reaches the apply
with no re-plan, and the apply runs with the new `AWS_REGION` or
`ARM_SUBSCRIPTION_ID`. A set-but-empty `TF_VAR_*` is excluded from the payload,
so it hashes identically to that variable being absent altogether — a flavor
that injects nothing and a flavor that injects an empty string for the same name
fingerprint the same way. `TF_WORKSPACE` is included because it is the
workspaces-flavor env identity and is not a `TF_VAR_*`; without it two
environments of a workspaces stack would fingerprint identically and an apply
could match the wrong environment's reviewed plan. On mismatch, apply fails safe
and reports differing variable names only — never values.

The same shape carries the planned commit. `plan-cell` reads
`git rev-parse HEAD` before any step that runs repository content and ships the
observed commit, written from that read immediately before upload, as
`planned-head.txt` inside `plan.<env>.<slug>`. `apply-cell` compares it against
its own `git rev-parse HEAD` before the decrypt and the apply. A `planned-head.txt` that disagrees with the checkout is refused, and so
is an artifact without one. The remedy is a re-plan. This is additive to the
plan-run binding the apply path already carries: each cell's plan run is read
from an App-authored apply check on that same head, so no plan run from another
head can be named. That binding bounds which plan run may be applied; this one binds each
individual plan to the tree it was produced from. Two open pull requests can
share one head commit, so the apply check's `external_id` record (§Apply check
lifecycle) carries a `pr` field that binds the plan to its pull request as well:
the targeted and the bare apply refuse, at detect, a cell they would apply whose
record names another pull request than the dispatch, or none, and the remedy is
a re-plan on that pull request. The post-merge run does not compare it.

A third record binds the plan *text* to the plan that executes. The trusted
job that publishes the plan, `publish` or `summary`, takes `sha256` over the **whole** `plan.txt` it downloaded —
computed there, never copied from the cell — and writes it as the record's
`plan_sha256` field, on the queued and the neutral check alike. The comment
embeds a capped excerpt of that file, about its first 60 000 characters with
OpenTofu's outside-changes note folded into one line (§Plan comment), and may
truncate further or show only the cell's line, and the apply check at most
65,535 UTF-8 bytes of it, so on a large plan the digest covers more than either
shows; it binds the file, not the excerpts. `apply-cell` re-renders the stored
plan with the command that produced the file (§Engine-owned tofu invocation) and
refuses unless the digest matches. The comparison runs after `init` and before
`tofu apply`, so a refusal applies nothing. An absent digest is refused too, at
detect; the remedy is a re-plan. `tofu show` of a stored plan renders the same
bytes on any runner at one tofu version and one `run.env` (§Engine-owned tofu
invocation says what the wrapper adds); both `show` and `apply` refuse a plan
file from another version, so the record carries no version field. Each run's
detect job resolves the OpenTofu version once and its cells install it (§Runner
prerequisites), so a merged `tools.tofu` change, like an engine re-pin that
moves the `VERSIONS` default, invalidates every plan awaiting apply. Its render
fails before `tofu apply`. OpenTofu's
`plan files cannot be transferred between different versions` text is in the
step log, and the one error annotation is "The stored plan was made by another
OpenTofu version: `tools.tofu` in .github/shipmate-config.yml or the engine's
VERSIONS changed since the plan. Nothing was applied. Re-plan (comment shipmate
plan or push), or after the merge open a new pull request touching the stack."

The record's `cells` field binds each apply check to the rest of its plan run:
the number of cells that run planned plus its behind cells. A plan run
publishes its apply checks one at a time, so one that fails partway leaves a
run with fewer apply checks than cells. A "Re-run all jobs" attempt of the same
run that plans a different cell set adds checks beside the first attempt's, so
the run has more checks than one count, or records that disagree on it. Either
way an apply of the published checks can lose an `after` ordering to a cell it
cannot see. A run is complete only when every App-authored
`shipmate / apply / <env> / <stack>` check whose record names it, across all of
the head's check runs and of any status, declares one `cells` integer and that
integer equals the number of distinct check names. A record with no `cells`
makes its run incomplete. The targeted apply and the bare apply refuse at
detect, after the absent-run, absent-digest and pull-request refusals, when a
cell they would apply records an incomplete run or the head's newest plan run is
incomplete; with no cell to apply, nothing is read. The refusal names every
cause it finds for a run: a record with no count, counts that disagree, and one
count that differs from the checks published. Its remedy follows the pull
request's state. While it is open and the summary job failed partway, the first
remedy is re-running the plan run's failed jobs: the re-run keeps the run id,
and its summary job publishes only the checks the run has not yet published. The
remedy that always works on an open pull request is a pushed commit, whose plan
run plans and publishes every cell afresh. A `shipmate plan` comment on the same
head is not the remedy: a re-plan that no longer plans a cell of the partial run
leaves that cell's newest check on the incomplete run.

One case leaves no record to read: a newer plan run of the same head that
published no apply check at all, because its first publish failed or incomplete
evidence withheld every check. The newest-run test then sees the older complete
run, and a bare or targeted apply applies that run's cells,
waiting first while the newer run is live (§Comment-ops, "One apply run per pull
request"): the newer run's records name no cell, so none refuses;
the gate holds and names the newer run, but no apply reads the gate. An `auto` apply
is not exposed to a newer autoplan: it reads the head's newest autoplan from the
Actions runs listing, not from the records (§`apply_mode: auto`). Nor to a newer
`shipmate plan` run of the pull request that published no apply check: `detect`
and each wave cell refuse while such a run is live and once its `shipmate / plan / detect`
job succeeded (§`apply_mode: auto`, Newer plan; §Wave re-check). Not seen: a
plan dispatched after a cell's check, one missing from a listing read seconds
after its dispatch, and a re-run of a plan run created before the plan run, at
`detect` or at the cell.

## Consumer variables and secrets

A consumer's stacks reach inputs the repository does not hold through two
channels, and both land in one cell process under one export policy.
`scripts/env-inject` is the single writer of both, and of the row's `tf_vars`,
into that process (§Env model).

- **GitHub variables, enumerated.** A called workflow sees the calling
  repository's variables and those of the environment the cell binds, so every
  reachable variable is offered to the cell with nothing to declare and nothing
  to map. A `TF_VAR_*` name has its suffix lowercased on export
  (`TF_VAR_ENDPOINT` → `TF_VAR_endpoint`), because GitHub uppercases a variable
  name on storage and OpenTofu matches `TF_VAR_<name>` case-sensitively on
  Linux.
- **`SHIPMATE_VARS`**, a GitHub variable holding a JSON object of strings. Its
  keys are exported verbatim, which is the only way to reach an OpenTofu
  variable whose declared name is not lowercase. It is itself a variable, so it
  arrives inside the enumeration and costs no workflow line.
- **`SHIPMATE_SECRETS`**, the same envelope shape held in a secret. Secrets have
  no enumeration: the calling job, the `shipmate` job or a drift file's `drift`
  job, must map `SHIPMATE_SECRETS` by name. An unmapped secret is absent in the
  callee, with no error.

An unset or empty envelope exports nothing, which is the normal case. `null` is
a written mistake and is refused, as is malformed JSON. Every extracted secret
value is masked, line by line, before anything is written, and no refusal
quotes a byte of an envelope's value. Key names are not secret and are named.

### Export policy

One policy, applied to the enumeration and to both envelopes, before any value
reaches the process.

- **Reserved names.**
  - The names `PATH`, `HOME`, `BASH_ENV`, `SHELLOPTS`, `SSH_ASKPASS`,
    `TAR_OPTIONS`, `TERRAFORM_CONFIG`, `STORAGE_EMULATOR_HOST` and
    `AZURESUBSCRIPTION_SERVICE_CONNECTION_ID`.
  - Every name that starts with `TF_`, `TOFU_`, `TM_`, `AWS_`, `SHIPMATE_`,
    `GITHUB_`, `RUNNER_`, `LD_`, `PYTHON`, `GIT_`, `OPENSSL_`, `NODE_`,
    `XDG_`, `GOOGLE_`, `GCLOUD_`, `CLOUDSDK_`, `ARM_` or `AZURE_`. Not reserved:
    `TF_VAR_*`, `TF_TOKEN_*`, `TF_HTTP_USERNAME`, `TF_HTTP_PASSWORD`,
    `TF_HTTP_CLIENT_CERTIFICATE_PEM` and `TF_HTTP_CLIENT_PRIVATE_KEY_PEM`.
  - **Per cell**, every name the environment table resolves for that cell: the
    environment's `vars`, plus `TF_WORKSPACE` under `layout: workspace`. No
    exception above applies to such a name.

  A name the entry's `vars` does not hold, such as a
  `TF_VAR_env` or `TF_VAR_region` the backend key reads, is an ordinary consumer
  variable: another channel may set it, and `run.env` may assign it with no
  read-back check. Write every variable the backend key reads into `vars`.
- **Why tool settings are reserved.** Setting a GitHub variable or secret needs
  no review, and a name such as `BASH_ENV`, `GIT_SSH_COMMAND` or
  `TF_CLI_CONFIG_FILE` makes a program of the cell run code its value chooses.
  A prefix also covers harmless names of the same program (`PYTHONUTF8`).
  This is hardening, not a boundary: whoever sets variables or secrets still
  supplies the values that stacks and providers read, and network settings such
  as `HTTPS_PROXY` still export. So do backend settings no rule above reserves, such as
  `PG_SCHEMA_NAME` and `KUBE_NAMESPACE`: write those in the stack's `backend`
  block.
- **Why Google Cloud's names are reserved.** One of them can replace the credential
  the environment table resolves, or change the project or the endpoint between
  plan and apply. They are reserved in every cell, whatever cloud it uses. Set
  the project and the region in the stack's `provider` block.
- **Why Azure's names are reserved.** One of them can replace the identity the
  environment table resolves or move the state. They are reserved in every cell,
  whatever cloud it uses. A repository variable `AZURE_CLIENT_ID` kept for another
  workflow is skipped, and the run goes on.
- **A stack that needs a second cloud** keeps that cloud's key in
  `SHIPMATE_SECRETS` under a name of its own and lets
  `terramate.config.run.env` set the provider's variable, such as
  `GOOGLE_CREDENTIALS`, from `env.<that name>`. Do not pass the key as a
  `TF_VAR_*`: it would enter the plan file and the fingerprint, so plan and
  apply could not use different keys. A second Google project needs no key: grant
  the identity's service account a role in it. In a cell whose identity is
  `gcp`, `GOOGLE_CREDENTIALS` in `run.env` would also replace the backend's
  credential.
- **A tool setting a stack needs goes in `terramate.config.run.env`**, which is
  in Git. It may read an exported variable or secret as `env.<NAME>`
  ([`docs/setup-reference.md`](docs/setup-reference.md#variables-and-secrets-your-stacks-need)
  has an example). Two limits:
  - It reaches only what runs inside `terramate run`: OpenTofu, the programs
    OpenTofu starts, and two engine scripts, the check of `run.env` itself and
    `scripts/state-backend` (§State backend). The cell's other steps, its Node actions
    among them, do not see it: set a certificate authority for those actions
    (`NODE_EXTRA_CA_CERTS`) in the environment of the self-hosted runner itself.
  - The post-merge `warm` job binds no GitHub Environment, so a secret set on an
    environment is empty there (§Terramate safeguards, "Lock files and the
    provider cache").
- **Same set, two responses.** The enumeration **skips** a reserved name; an
  envelope key that names one is **refused**. The cell's log names the skipped
  variables, never their values:
  `Not exported to this cell, reserved: <names> (CONTRACT.md §Export policy)`.
  The line leaves out names that start with `SHIPMATE_`, `GITHUB_`, `RUNNER_`
  or `AWS_` and names the cell's table holds, and is absent when no other name
  was skipped.
- **An enumerated state setting is refused**: `TF_ENCRYPTION`, every
  `TF_HTTP_*` name but the four credentials above, five that the `azurerm`
  backend reads: `ARM_ENVIRONMENT`, `ARM_METADATA_HOST`,
  `ARM_CUSTOMER_PROVIDED_KEY`, `ARM_ENCYRPTION_SCOPE` (OpenTofu's spelling) and
  `ARM_SNAPSHOT`, and six that the `gcs` backend reads:
  `GOOGLE_ENCRYPTION_KEY`, `GOOGLE_KMS_ENCRYPTION_KEY`,
  `GOOGLE_BACKEND_STORAGE_CUSTOM_ENDPOINT`, `GOOGLE_STORAGE_CUSTOM_ENDPOINT`,
  `GOOGLE_BACKEND_UNIVERSE_DOMAIN` and `STORAGE_EMULATOR_HOST`. Without it the cell could write state
  unencrypted, unlocked, without a snapshot, under another key or to another place.

  To move it:
  1. Copy the value to another name: into `SHIPMATE_SECRETS` if any part of it is
     secret, else into a variable. A value that differs per environment goes on
     each GitHub Environment, under one name. An environment's `SHIPMATE_SECRETS`
     replaces the repository's whole, so it carries every other key that
     environment needs too (§Envelopes replace, they do not merge).
  2. In a pull request of its own, add a file at the repository root whose
     `terramate.config.run.env` sets the refused name from `env.<that name>`.
     Unless the root is itself a stack or a stack watches the file, it changes no
     stack and so plans no cell that would refuse. Merge it, then update every
     open pull request: an apply runs the pull request's own revision.
  3. Delete the refused variable. Before step 2 is done, deleting it lets a cell
     run without the setting. Delete one set on the organization only when every
     repository that reads it has done step 2.

  A passphrase that sat in a variable was readable by whoever can read the
  repository's variables. Do not replace it in place: OpenTofu then cannot read
  existing state. Configure the new key with the old one as `fallback`, and drop
  the old key when every state is rewritten ([OpenTofu key
  rollover](https://opentofu.org/docs/language/state/encryption/#key-and-method-rollover)).
- **Four more enumerated names are refused** rather than skipped:
  `SHIPMATE_SECRETS`, `SHIPMATE_APP_PRIVATE_KEY` and `SHIPMATE_ENCRYPTION_KEY`,
  secrets set on the variable surface, and `SHIPMATE_PLAN_PASSPHRASE`, because a
  variable of that name can hold an encryption key. The refusal for each of the
  first three says to delete the variable, rotate what it held and set the secret; for
  `SHIPMATE_PLAN_PASSPHRASE` it says to delete the variable and, if it holds the
  current `SHIPMATE_ENCRYPTION_KEY` value, choose a new one. A rotated
  `SHIPMATE_ENCRYPTION_KEY` no longer decrypts a plan made before the rotation
  (§Plan artifact encryption, "Rotation").
- **Name validation.** Every envelope key must match `[A-Za-z_][A-Za-z0-9_]*`;
  a bad key is refused rather than sanitised.
- **Cross-channel collisions are refused**, naming both sources.

### Which environment supplies which key

| cell path | binds | tier it receives |
| --- | --- | --- |
| plan cells, drift cells | `<env>-plan` | the read key |
| apply cells, unlock cells | `<env>-apply` | the write key |
| any of the above when the env's entry holds `split: false` | bare `<env>` | one value for both paths |

Drift reads and unlock writes, so each lands on the tier that matches what it
does. **The read/write split needs the split environments**: an environment
holding `split: false` has one key serving both paths and forfeits
the split, consistent with what it already forfeits in §Env model.

### Values that differ between the two tiers

**Credentials are what should differ between `<env>-plan` and `<env>-apply`;
anything else that differs is not caught by the plan-match check.**

A non-empty `TF_VAR_*` is a fingerprint input (§Apply-match fingerprint,
above), so one that differs between the two tiers changes the fingerprint
between plan and apply, and apply refuses with `current env does not match the
reviewed plan's fingerprint`. That is fail-closed, but the message names the
variable and not the cause, so it reads as an engine bug.

**Rule: any tier-varying value uses a non-`TF_VAR_` name** — the provider's own
variable (`CONFLUENT_CLOUD_API_KEY`), never `TF_VAR_confluent_api_key`. A
`TF_VAR_` value is identical on both environments.

**The same holds over time: rotating a `TF_VAR_*` secret invalidates every
outstanding reviewed plan.** The rotation changes no configuration and needs no
tier difference — the fingerprint recorded before it no longer matches the value
the apply cell reads, and each held plan fails with the same message until it is
re-planned. Rotation is the more frequent event of the two, so a `TF_VAR_`-named
credential costs a re-plan of everything in flight each time it turns over; a
non-`TF_VAR_` name costs nothing and buys no plan-match check either.

The rule's cost is deliberate and is stated here rather than discovered: it
sends every tier-varying value into the **unhashed** namespace, where the
plan-match check cannot see it. A `CONFLUENT_CLOUD_ENDPOINT` that differs
between the tiers applies against a target nobody reviewed, silently. `AWS_*` is
already excluded from the fingerprint the same way, so this is existing
precedent rather than a new hole.

### Envelopes replace, they do not merge

An environment-level `SHIPMATE_SECRETS` replaces the repository-level one whole,
and the same holds for `SHIPMATE_VARS`: the environment level shadows the
repository level, per value, and nothing merges them key by key. An environment
envelope therefore carries every key that environment needs, not only the ones
that differ.

### These channels change nothing about what gets published

§Secrets in published output, below, is unchanged by them and must not be read
as relaxed by them. A supported envelope entry such as `TF_VAR_password` is
masked in the job log and still lands in the plan comment, the step
summary, each changed cell's apply check and the plan artifact whenever the
consumer has not marked the variable `sensitive = true`. Redaction is the consumer's job, and OpenTofu's `sensitive`
marking is the mechanism.

## Secrets in published output

Both text files shipmate publishes — the rendered plan `plan.txt` in the
plan comment, the job step summary and each changed cell's apply check,
and `apply.txt` in the apply result comment — carry whatever the tool wrote
(the cells run terramate with `--quiet`, so its routine lines never appear):
shipmate never redacts either (it replaces an `apply.txt` that can hold the
state as a whole, below), and no surface is covered by GitHub's log secret
masking. (The published text is not byte-identical — escape sequences are
stripped, undecodable bytes become replacement characters, the plan comment
folds OpenTofu's outside-changes note into one line, and over-cap
sections are truncated, per Check names, Plan comment and Apply result comment
above — but none of that removes a secret.)

Masking applies to the log stream the runner consumes. Both files are written
out of the tool's own stdout (`tofu show > plan.txt`,
`… apply 2>&1 | tee apply-output.txt`, which becomes `apply.txt`), and the runner never sees the bytes on the
file side of that write, so a value that appears as `***` in the job log is
written unmasked into the artifact, the comment and the apply check. **Do not
rely on masking for anything shipmate publishes**, including the step summary —
the comment, the apply check and the artifact are the file bytes, and nothing
redacts them on the way out. On a public repository the comments and checks are
world-readable.

An apply check's plan text stays on the check after the apply: GitHub has no
endpoint that deletes a check run (HTTP 404, probed 2026-11-01). Only the
shipmate App, which created the check, can replace that text: a PATCH with a
new `output` is accepted even after the check completes (probed 2026-11-01).
The plan job's raw log that a cut check links expires with the repository's
Actions log retention; the check's text does not.

**Redaction is the consumer's job, and OpenTofu's `sensitive` marking is the
mechanism.** A variable declared `sensitive = true`, or a provider attribute
marked sensitive in its schema, is redacted in `tofu show` output, so it does
not reach any published surface through the rendered plan or a normal apply.
Consumers must mark every secret-bearing variable and output accordingly.
Marking is best-effort, not a guarantee: it suppresses the value where OpenTofu
knows to, and error paths can still surface one. GitHub masking is not a
substitute even where it does apply — it only covers values registered as GitHub
secrets, not a credential a provider fetches at runtime.

**The job log can hold the whole state.** When OpenTofu can write the state
neither to the backend nor to `errored.tfstate`, it prints it, secrets included,
in the `apply` job's log. shipmate withholds that output from `apply.txt` and the
comment (§Apply summary artifacts), not from the log: delete the log and rotate
what it held (`docs/troubleshooting.md`
§`The apply step ran and its state is not confirmed`).

Two residual paths OpenTofu cannot redact, and shipmate does not attempt to:

- a provider or `local-exec` provisioner that writes a secret into its own
  stdout/stderr (only `apply.txt` carries stderr; this is the one exposure the
  apply surface has that the plan surface does not),
- a secret-bearing variable or output the consumer left unmarked.

Both are defects in the consuming configuration or its provider, not in the
engine, and both are equally visible in the plan artifact — the machine plan
`stack.otplan` stores values in the clear regardless of `sensitive` marking
(see Plan artifact encryption, below).

## Plan artifact encryption

The reviewed machine plan file (`stack.otplan`) is encrypted at rest in the
uploaded artifact with the key `SHIPMATE_ENCRYPTION_KEY`. `plan-cell` encrypts
the plan before upload, in the shipmate-crypt-v1 format, which is specified in
`scripts/plan-crypt`. The format is authenticated by an HMAC-SHA256 tag.
`apply-cell` decrypts the plan after download on every apply form, and verifies
the tag before it decrypts, so a wrong key or a damaged byte refuses at
`Decrypt reviewed plan artifact`, before any apply step. Consumers set
`SHIPMATE_ENCRYPTION_KEY` as a repository or organization secret and forward it by
name in the `secrets:` block of their `shipmate.yml`'s `shipmate` job.
`drift.yml` does not declare it. Never `secrets: inherit`: it
hands the engine the caller's whole secret set, and across an organization
boundary it delivers nothing at all.

Not a variable, and not a secret on one half of a split environment alone: a
secret on one environment is released only to a job that *names* that
environment, and a plan cell names its own plan environment. The same value on both `<env>-plan` and
`<env>-apply` works. These placements fail:

- **As a variable**, every cell refuses it by name (`scripts/env-inject`).
- **As a secret on `shipmate-engine`**, no plan or apply cell binds that
  environment, so the encryption key resolves to empty on both sides and every plan
  cell refuses at `Require the encryption key`, before it initializes the
  stack.
- **As a secret on `<env>-apply` alone**, every plan cell in that environment
  refuses the same way, so no apply ever has a plan.
- **As a secret on `<env>-plan` alone**, plans upload encrypted and every apply
  in that environment refuses at `Decrypt reviewed plan artifact`.
- **As different values on `<env>-plan` and `<env>-apply`**, every apply in
  that environment refuses at `Decrypt reviewed plan artifact`
  (`docs/troubleshooting.md` §`plan artifact ... failed authentication` has
  the remedy).

Scoping it to a plan environment buys nothing either. `scripts/onboard`
creates plan environments with no branch policy, so any branch's workflow can
name one and read it; a default-branch-only policy stops that, but plan-time
code from the pull request head still reaches it (`docs/hardening.md` §6).
Unlike the App private key, this secret must be readable wherever plans are
produced, which is any branch; `docs/hardening.md` #7–9 says to treat it so.

- **Required.** An empty or unset encryption key refuses: `plan-cell` before it
  initializes the stack, and `apply-cell` before the decrypt. No plan artifact uploads unencrypted.
- **Fail-safe on mismatch.** An artifact that is not a whole shipmate-crypt-v1
  file whose tag verifies fails authentication and refuses naming the causes
  (another encryption key, a rotated one or different values on `<env>-plan` and
  `<env>-apply`, or a corrupt, truncated or altered artifact)
  and points to `docs/troubleshooting.md` for each remedy; the engine cannot
  tell them apart. An openssl or disk failure on the runner refuses and tells
  you to fix the runner and comment the same apply command again
  (after an automatic apply, `shipmate apply`,
  which can also apply other environments' pending cells). An artifact that cannot be
  read names the same command for a disk failure, which is safe because the
  refusal comes before any apply step. An encrypt failure in a plan cell
  names no re-run. The apply check stays pending in each case.
- **Scope: the machine plan file.** `fingerprint.txt` and
  `planned-head.txt` are a hash and a commit sha, and stay plain. The rendered
  plan `plan.txt` — in the `cell-summary` artifact, the PR plan comment, the
  job step summary and each changed cell's apply check — stays plaintext: it is the
  deliberately-public reviewer view, as is `apply.txt`. Encryption protects the
  machine plan at rest and nothing else; redaction in the
  published text comes from `sensitive` marking (see Secrets in published output, above).
- **Both sides must agree.** `plan-cell` (encrypt) and `apply-cell` (decrypt)
  run at the commit of the engine reference that called them, which
  §Consumption's one-change rule keeps the same on both paths; the encryption key
  must match on both too. A mismatch surfaces as the fail-safe above, not a
  silent wrong apply.
- **Rotation.** A new encryption key cannot decrypt anything the old one encrypted:
  outstanding plans refuse in the apply cell (the fail-safe above).
  `docs/troubleshooting.md` §`plan artifact ... failed authentication` gives the
  remedy.

## Engine-owned tofu invocation

The engine names the `tofu` command every cell runs; a consumer repository
supplies stacks, generated `.tf`, and Terramate metadata, never the command
line. Cells call `terramate run --quiet --disable-safeguards=git-out-of-sync
--no-recursive -C <stack> -- tofu …`, so Terramate contributes the stack working
directory, its `run.env`, and the safeguard policy only:

| Cell | Commands |
|---|---|
| `plan-cell` | `tofu init -input=false -reconfigure`; `tofu plan -input=false -lock=false -out=stack.otplan`; `tofu show -no-color stack.otplan`; `tofu show -json stack.otplan` |
| `drift-cell` | `tofu init -input=false -reconfigure`; `tofu plan -input=false -lock=false -out=stack.otplan`; `tofu show -json stack.otplan` |
| `apply-cell` | `tofu init -input=false -reconfigure`; `tofu show -no-color stack.otplan`; `tofu apply -input=false stack.otplan` |
| `unlock-cell` | `tofu init -input=false -reconfigure`; `tofu plan -input=false -refresh=false`; `tofu force-unlock -force <id>` |

Every `tofu` call runs inside that wrapper, so the stack's `run.env` reaches it,
and `plan-cell`'s text render and `apply-cell`'s are the same command, which the
plan-text binding (§Apply-match fingerprint) rests on. Terramate 0.17.1 writes
its own lines to stderr only (measured), so a render's stdout is tofu's alone,
but the render depends on `run.env`: a value that differs between the plan and
apply jobs can change the render, and a changed render refuses the apply.

A consumer repository therefore needs no `script` blocks and no
`terramate.config.experiments = ["scripts"]`. `init` always passes
`-reconfigure` so a backend whose configuration is derived per-environment
re-initializes cleanly; the plan is taken with `-lock=false` (a plan is
read-only) and the apply takes the backend's lock.

Once a backend holds a workspace besides `default`, OpenTofu refuses `init` for
one that does not exist, as in the first run of a second environment under
`layout: workspace`. A plan, drift or apply cell then creates the workspace the
environment table names: `tofu init` and `tofu workspace select -or-create`, both
without `TF_WORKSPACE`, then its own `init` again. On a `gcs` or `azurerm` backend this also
writes an empty `default` state. An unlock cell creates nothing and fails, and so
does a cell whose workspace only `run.env` names.

Give all workspaces of a stack one backend location, or each workspace its own.
A location that reads `terraform.workspace` and is shared by some of them is not
supported: OpenTofu creates a workspace in the location it reads for `default`, so
where that is another one, the cell still fails and can leave an empty state there.

A new workspace on `s3`, `gcs` or `azurerm` starts with an empty state that the first cell to
use it writes, `-lock=false` or not. A plan role that may not write state cannot
do that: create each workspace first with a credential that may.

Consequence for reviewers: the exact-plan invariant — apply the reviewed
`stack.otplan` and nothing else — is enforced by the engine at a pinned SHA, not
by branch content. What a pull request can still influence is what tofu *reads*:
providers, modules, and `external` data sources all execute under the cell's
credentials, and the Terramate configuration around the cell (see
`docs/hardening.md`).

## Terramate safeguards

Terramate ships four default-on safeguards that run before `terramate run` (not
before `list` / `generate` / `experimental`). Two of the four are evaluated on
every `terramate run`; the two working-tree checks are evaluated only on the
recursive, non-`--dry-run` path, so the cells' `--no-recursive` invocations
never reach them (Terramate 0.17.1). Of the two that do run,
shipmate disables exactly one — it applies a specific reviewed SHA, the plan
artifact reviewed on the pull request, which can be legitimately behind `main`:

| Safeguard | Runs on a cell? | Policy |
|---|---|---|
| `git-out-of-sync` | yes | **disabled** — remote-freshness is the wrong assertion for the exact-plan model. Load-bearing: without the flag a cell on a reviewed SHA behind `main` refuses outright. |
| `outdated-code` | yes | kept — catches hand-edited / stale generated `.tf`, complementing the plan codegen check. Consumer-overridable — see the `terramate.config` prohibition below. |
| `git-untracked` | **no** — skipped under `--no-recursive` | never disabled by the engine, but do not rely on it: an unexpected untracked file does not block a cell. |
| `git-uncommitted` | **no** — skipped under `--no-recursive` | never disabled by the engine, but do not rely on it: a dirty tree does not block a cell. |

**Mechanism (engine-controlled).** Every engine `terramate run` passes
`--disable-safeguards=git-out-of-sync`. The policy is versioned in the engine
actions (pinned by SHA), so consumers get the correct policy for free by
pinning.

A consuming repository must not disable `outdated-code` — or `all`, which
includes it — via `disable_safeguards` in its own `terramate.config`. The
engine's flag wins for the git checks, but not for `outdated-code`: Terramate
consults the consumer's config after the engine's flags, so
`disable_safeguards = ["outdated-code"]` (or `"all"`) silences the one working
safeguard the cells still have, and the engine cannot detect or override it.
`disable_safeguards = ["git"]` leaves `outdated-code` on. Disabling
`git-untracked` or `git-uncommitted` there changes nothing for cells, which
never reach them (see the table above); it still affects the consumer's own
recursive `terramate run` invocations. The `detect` job's
`terramate generate --detailed-exit-code` still catches stale codegen —
`disable_safeguards` gates `terramate run`, not `generate` — and that command
lives in engine `plan.yml`'s `detect` job, so it is an engine backstop a consumer
cannot disable. The same step's `terramate run --dry-run` refuses a file
`terramate run` calls outdated and `generate` does not;
`disable_safeguards = ["outdated-code"]` (or `"all"`) turns that part off, as it
does in the cells.

**Consistency invariant.** The disabled-safeguard set is identical across
every engine `terramate run`, the `detect` job's dry run included — exactly
`{git-out-of-sync}`.

**Consumer gitignore requirement.** A consuming repository must gitignore the
per-run machine artifacts shipmate materializes in its working tree — the
reviewed plan (`*.otplan`), the fingerprint (`fingerprint.txt`), the planned
commit record (`planned-head.txt`), the rendered plan and cell summary
(`plan.txt`, `plan.json`, `cell.json`), and OpenTofu's working directory in each
stack (`.terraform/`). The reason is not a safeguard:
shipmate writes into the consumer's own checkout, none of those belong in a
commit, and a `terramate run` of the consumer's own that omits `--no-recursive`
refuses on them (`git-untracked` *does* fire there).

**Lock files and the provider cache.** `.terraform.lock.hcl` is not in that
list: commit it. It is OpenTofu's own recommendation for pinning provider
versions and hashes, and the provider cache serves only stacks that commit it.
A cell runs without one. `init -reconfigure` may rewrite a committed lock; that
is a tracked-file change and `git-uncommitted` never runs on a cell.

The cache is `TF_PLUGIN_CACHE_DIR`, set by `actions/setup`:

- `plan-cell`, `drift-cell` and `apply-cell` restore it before `init`, keyed on
  the runner OS, the runner architecture and a SHA-256 digest of the provider
  addresses and versions in the stack's own committed `.terraform.lock.hcl`,
  exact match. Constraint strings and hash lines are not in the key: stacks
  whose locks name the same providers at the same versions share one entry, and
  each still verifies the packages against its own lock. A lock with no
  `provider` block restores nothing.
- `drift-cell` and a post-merge run's `warm` job save it; `plan-cell` and
  `apply-cell` never do. A plan run,
  from an autoplan or a command, an unlock run and an apply cell hold the
  default branch's cache scope while they run the pull request's HCL, so
  `plan.yml`, `unlock.yml`, each apply cell's `apply` job and an apply run's
  `detect` job declare
  `cache-mode: read`, and their token cannot save an entry whatever the cell's
  HCL runs. A drift cell saves after a restore that missed, and only when
  `init` left a file in the cache; a failed save does not fail the cell.
- Every post-merge run's `warm` job saves the entry of each distinct lock on the
  merged commit, up to 256 distinct locks, so no cell needs to have run for an
  entry to exist. Its `detect` picks one stack per distinct digest among every
  managed stack, changed or not (a stack with an `env/*` tag and no
  `shipmate/local`); past 256 it warns how many locks are not warmed. `warm`
  runs one leg per pick on the cells' runner (`runs_on`), at most `max_parallel`
  at once, with only `contents: read`, on the merged commit's code. A leg
  computes the key as the cells do, on its own runner, and looks it up; on a
  miss it runs the cells' `init` with `-backend=false`, under the variables of
  that stack's first environment by name: it initializes no backend, reads no
  state, gets no cloud credential and plans nothing, and saves only when `init`
  left a file in the cache. It binds no GitHub Environment, so it gets the
  `SHIPMATE_SECRETS` the caller passes and no environment's secrets; an `init`
  that needs an environment's secret (a private module source, say) fails that
  leg only. An exact-key lookup after the save decides the outcome. A hit,
  including when another job saved the entry first, adds no warning of `warm`'s
  own (`actions/cache/save` may log its own message on that race); a miss,
  looked up twice, warns `Provider cache entry not saved`, naming the key. A leg
  runs per distinct lock on every post-merge run whose `detect` passes,
  including one with no cells; a refused `detect` runs no `warm`. It is a
  degrade job: a failed leg never fails the post-merge run, and a list that
  cannot be built warns `no provider cache warm-up: <cause>` in `detect` and
  falls back to the tools-only leg.
- An entry is keyed on its path, which lives under `RUNNER_TEMP`: a cell on a
  runner image whose `RUNNER_TEMP` differs from the saving runner's misses and
  downloads.
- The lock verifies every cached package at every reader. A cached package that
  does not match fails `init` with `does not match the content of the downloaded
  package` ([`docs/troubleshooting.md`](docs/troubleshooting.md)). When any init
  error's title starts with `Failed to install provider` after a restore that
  hit, the cell also annotates the restored entry's key and its
  `gh cache delete` command; any other failed init carries only OpenTofu's first
  error.

A lock serves the cache only when, for each provider, it names the address
OpenTofu resolves the stack's `source` to (`registry.opentofu.org/hashicorp/aws`
for `hashicorp/aws`) and carries the `h1:` hash for the runner's platform
(`linux_amd64`, or `linux_arm64` on an ARM runner). A `tofu init` or
`tofu providers lock` that reads the OpenTofu registry records every
platform's `h1:`. Otherwise OpenTofu restores the entry and downloads the
provider anyway: a lock written by Terraform (`registry.terraform.io`), one
holding only `zh:` hashes, and one holding only another platform's `h1:`, as a
`tofu init` through a provider mirror on a developer machine writes it.

Why the cache depends on a committed lock:

- OpenTofu reuses a cached provider only after checking it against the lock's
  `h1:` hash for the runner's platform. With no such hash it downloads again,
  whatever `required_providers` pins.
- The checking lock must come from Git, where it is reviewed. A lock taken from
  the cache, or `TF_PLUGIN_CACHE_MAY_BREAK_DEPENDENCY_LOCK_FILE`, makes the cache
  check itself: a planted entry then installs a tampered provider
  unauthenticated.
- The engine cannot write the lock in the cell: `tofu providers lock` downloads
  each provider to hash it and leaves the cache empty, so `init` would download
  a second time.

## Env apply order

A repository may declare a partial order over its GitHub Environments so that
one environment's stacks fully apply before another's — for example, "`eu`
fully green, then `us`." The order is each entry's `needs` in
`.github/shipmate-config.yml`: the list of environments that must complete their
applies first (its predecessors), as `needs: [dev-eu]` under
`environments.dev-us`. An environment without `needs` has no predecessors, and
one that is no environment's predecessor either is unordered relative to
everything else. It is read from the default branch, like every other setting
in that file, so a feature branch cannot reorder its own applies.

A bare `shipmate apply` topologically sorts these lists into `env-levels`
(level 0 = no predecessors): all pending applies whose
environment falls in level 0 run to completion, in stack waves that span every
environment of that level (§Fan-out), before any env-level-1 apply starts, and so
on. A failure anywhere in an env-level skips every successor level's applies
for that run — the failed environment's stacks stay pending, and
downstream environments are not touched until it is fixed and applied again. A cell
whose apply check is held, titled `State not confirmed`, is fixed by
`docs/troubleshooting.md` §`The apply step ran and its state is not confirmed`,
never by another apply, which refuses it. The number of env-levels has no limit of
its own; the stage limits apply (§Fan-out).

`needs` is a coarser order on top of `after`: it adds order between
environments and decides which instances of an upstream stack a cell runs after
(§Fan-out). A pending cell that runs after a
cell `needs` puts on a later env-level cannot be ordered, and the run refuses
before anything applies. The annotation reads:

```text
needs order inverted, fix default-branch needs or tags: <stack> / <env> before <stack> / <env>, which it runs after
- <stack> / <env> (env-level <n>) after <stack> / <env> (env-level <m>); <env>'s level comes from <env> -> ... -> <env>
Env-levels apply in order, so `after` cannot be met. Drop or reverse a `needs` entry in that chain on the default branch, or retag the stacks so the edge stays inside environments that order it.
```

One `- ` line per inverted pair. Three paths refuse, each over its own cells:

| Path | Dependent cells | Upstream cells |
| --- | --- | --- |
| plan (not a drift sweep) | the plan matrix | the plan matrix |
| bare `shipmate apply` | pending cells of every environment neither held, `targeted` nor skipped by `needs`, the skips a waiting or locked cell causes included; waiting cells count | every pending cell, held and `targeted` ones included |
| `auto` apply | pending cells of every `apply_mode: auto` environment neither held nor skipped by `needs`, the skips a waiting, locked, overlap or attempted cell causes included; waiting cells count | every pending cell, of every environment |

A plan refusal holds the gate, and the gate description carries its first error,
flattened and cut to 140 characters.
The refusal reads only the run's cells, never the whole tree: a pull request
that only changes `needs` plans no cell and passes, and the inversion surfaces
on the first pull request that changes both ends. A targeted apply and a drift sweep never refuse it.

A targeted `shipmate apply <env>` applies one environment's pending cells and
does not order by `needs`: it runs them as one env-level. A cell of it that
runs after a cell pending in another environment waits: it stays pending, the
apply comment names it and its blocker, and the rest apply. A run whose every
cell waits applies nothing and succeeds. On every form, a pending cell another
pull request holds a cell lock on stays pending and does not apply, and a cell
that runs after it waits; the lock goes when its holder merges or closes, or with
`shipmate unlock <env> --evict` (§Cell locks). `needs` still decides which environments an
upstream stack's cells are read from (§Fan-out), so a `needs` entry added after
the plan makes the cell wait instead of applying out of order. Each run applies what is ready, so no order of targeted applies
deadlocks.

A bare `shipmate apply` buckets the pending applies of every environment not
`targeted` into these env-levels. A `targeted` environment it leaves out keeps
its position in the order: environments that do not depend on it run normally at
their own level, while environments ordered (transitively) after an environment
not fully applying this run — held for review, left out as `targeted`, holding
a waiting cell, or holding a cell another pull request locks — are skipped with a
notice — their ordering precondition cannot be met in that run, exactly like a
failed predecessor level. The apply-detect notice names them
`skipped_after_targeted`, for every one of those causes.
A cell that runs after a pending cell of a held, `targeted` or skipped environment,
or after a cell another pull request locks, waits, as on the targeted form, and
its environment's other cells still apply. An environment with a waiting cell is not fully
applying, so its `needs` successors are skipped, and each new skip can make
more cells wait; the bare form computes both to one fixpoint.
Completed cells skip idempotently, so re-commenting `shipmate apply` resumes
where the previous run stopped, except for a cell whose apply check is held,
titled `State not confirmed`: a re-comment refuses it until it is recovered
(`docs/troubleshooting.md`
§`The apply step ran and its state is not confirmed`).

An `auto` apply is the bare form over the `apply_mode: auto` environments
(§`apply_mode: auto`), with three more causes of not fully applying: every pending
environment that is not `auto`, an `auto` environment holding a cell the
base also changed, or whose apply check is a behind record (an overlap cell),
and one holding a cell an earlier apply run attempted and did not apply (an
attempted cell). Each skips the environments ordered after
them, and a cell that runs after an overlap or attempted cell, or after a pending cell of an
environment that is not `auto`, waits. The apply-detect notice counts the
overlap cells as `overlap=<n>` and the attempted cells as `attempted=<n>`, and names every skipped environment
`skipped_after_targeted`, as on the bare form.

A consuming repository reaches the post-merge run, the apply path and the
unlock path through `shipmate.yml`'s one `shipmate` job, whose `entry.yml`
routes them. The `shipmate` job's `permissions:` grants the union of what every
engine job requests (§Post-plan topology; `id-token: write` in §Cloud credentials); with
fewer, the run fails at startup.
`shipmate doctor` warns that the file differs from the published one while every
engine ref in it is the commit doctor runs from, and reports a NOTICE otherwise.
