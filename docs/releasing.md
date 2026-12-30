# Releasing

Consumers pin shipmate's reusable workflows by commit SHA. The engine itself has
no pins: every engine step calls its action as `$/actions/<name>`, which GitHub
resolves in this repository at the commit of the reusable workflow the consumer
pinned, and the engine's own nested workflows, such as `apply-run.yml`,
`waves.yml`, `lane.yml` and `stage.yml`, are reached as `./.github/workflows/<file>`. One commit, one tree.
`scripts/tests/test_engine_self_reference.py` refuses a
`ship-iac/shipmate/<path>@<sha>` reference in any workflow or action manifest.

## Consumers move every engine ref in one change

The engine's reusable workflows share inputs and secrets across a release, so a consumer
re-pins every `uses:` line in one commit — the one in `shipmate.yml` and the one in each drift
workflow file (§ Re-pin a consumer) — and never merges a Dependabot pull request that bumps
one line alone.

### Re-pin a consumer

`<consumer>` is the consumer repository's checkout and `vX.Y.Z` the release tag. Make every
table and consumer-file edit the release's CHANGELOG `### Removed` and `### Changed` lines
name in the re-pin commit itself. The re-pin pull request's runs use the default branch's old
pin and table, so the edits take effect together at merge.

1. Rewrite every engine ref. `<engine>` is any clone of the engine that holds the tag,
   shallow or single-branch:

   ```bash
   python <engine>/scripts/repin <consumer> vX.Y.Z [--write-fence]
   ```

   It fetches the whole history of `main` into `origin/main` and checks, before it writes
   anything:

   - the tag has the `vX.Y.Z` form and resolves as a tag, never as a branch of that name;
   - when `origin` holds the tag, it names the same commit as the local tag. A stale local
     tag refuses with the remedy `git tag -d vX.Y.Z && git fetch origin tag vX.Y.Z`. A tag
     `origin` lacks passes, because the release smoke re-pins before the push, and the
     output says `origin has no tag vX.Y.Z: pinning to a local tag`;
   - its commit is on `origin/main`, because a commit reachable only from a branch stops
     resolving once that branch is force-pushed or deleted;
   - the directory holds at least one engine ref;
   - every engine ref in every `.yml` and `.yaml` file directly in
     `<consumer>/.github/workflows/` is spelled `ship-iac/shipmate/...` and ends its line as
     `@<sha> # vX.Y.Z` or `@<sha>" # vX.Y.Z`, trailing blanks allowed, after the rewrite,
     `<sha>` being the tag's commit;
   - every engine workflow the consumer calls exists at the tag;
   - the tag's `shipmate` fence in `docs/getting-started.md` renders.

   A refusal writes nothing. A ref listed as `<file>:<line>: <text>`, the line as it stands on
   disk, is one the script does not rewrite: `@main`, a single-quoted ref, a case-variant slug,
   or text after or glued to the `# vX.Y.Z` label. Fix it by hand and run the script again.
   A listed missing workflow is a callee the release deleted or renamed: make the
   consumer-file edit the release's CHANGELOG entries name, in the same commit.

2. Read its output. The first line is `vX.Y.Z -> <sha>`, the commit the run resolved; on
   exit 0 or 2 every ref names it. The end is the diff from the tag's fence to
   `shipmate.yml`, pins masked. A non-empty diff means the release changed the fence, or the
   file carries a local edit. Reconcile `shipmate.yml` by hand in the same commit, or take the
   fence whole with `--write-fence`: it keeps the file's push branch and replaces every other
   differing line, so the diff it prints is what it replaced. It writes nothing unless the
   push trigger holds one plain branch and nothing else. The exit code says the same:

   | Exit | Meaning |
   | --- | --- |
   | 0 | every engine ref pinned to the tag, and `shipmate.yml` matches the fence or `--write-fence` wrote it |
   | 1 | a refusal or a usage error; nothing written |
   | 2 | every engine ref pinned to the tag, and `shipmate.yml` differs from the fence or is absent |

   A re-run that writes nothing exits 0 or 2 by the same rule.

3. Commit the rewrite as one commit. The script does not commit.

## Manifest load

`.github/workflows/manifest-load.yml` lets GitHub parse every action manifest,
because GitHub is what parses them in production and `yaml.safe_load` is more
permissive. An unquoted description containing a comma inside a `{ }` flow
mapping splits — in flow context a comma is a separator — so PyYAML yields an
extra key named for the tail of the sentence and accepts the file, while
`GitHub.DistributedTask.ObjectTemplating` refuses it outright. `v0.16.0` shipped
that in `actions/apply-detect`, and the `detect` job of every targeted
`shipmate apply <env>` and `shipmate unlock`, the only jobs that loaded it, died
in `Set up job`, before its first step.

The workflow is one job with one step per action, each `if: false` and each
`uses:` one action at the remote ref `ship-iac/shipmate/actions/<name>@main`.
Both halves are load-bearing, measured 2026-08-22:

| step form | `if: false` | comma-split manifest |
| --- | --- | --- |
| `ship-iac/shipmate/actions/x@<ref>` | yes | **fails in `Set up job`** |
| `./actions/x` | yes | passes — never parsed |
| either form | no | fails, and the action runs |

The runner downloads and parses *remote* action manifests while setting the job
up, before any step's `if:` is evaluated; a *local* `./actions/x` manifest is only
read when its step executes. So the remote ref plus `if: false` buys the
production parse without running anything — no action needs inputs, an App token,
a live PR or `terramate`/`tofu`. The whole job takes about six seconds.
`continue-on-error` is not an alternative: it masks precisely the manifest-load
failure being hunted.

Three limits, all deliberate:

- **Merge-time, not PR-time.** `uses:` takes no expressions, so the ref cannot
  follow a PR head, and `@main` is the only ref that stays correct. This runs on
  push to `main`, so it must never be a required status check. It still runs
  before any tag is cut, which is where `v0.16.0` escaped — but its push run
  covers whichever commit was the tip then, not necessarily the release SHA, so
  `## Publishing the release` below checks that commit and dispatches the
  workflow when nothing covers it.
- **Coverage is asserted locally.** The workflow is silent about actions it does
  not list, so `scripts/tests/test_manifest_load_workflow_covers_every_action.py`
  compares its whole step list against the `actions/*/` tree — a new action with
  no step, a step that lost `if: false`, and a step rewritten to a local ref each
  fail there.
- **The engine repository cannot enable SHA-pinning enforcement.** Measured
  2026-08-30: with "require actions to be pinned to a full-length commit SHA"
  on, this job failed in `Set up job`; that run's error named an action since
  removed: `The action ship-iac/shipmate/actions/apply-all-detect@main is not
  allowed in ship-iac/shipmate because all actions must be pinned to a
  full-length commit SHA`. GitHub documents exemptions for `./path` actions and for reusable
  workflows referenced by tag; neither covers this run, whose error names the
  same repository as owner and as consumer — so a self-referencing
  `owner/repo/path@ref` is not exempt. And `uses:` takes no expressions, so the
  ref cannot be a SHA that follows `main`. For this workflow
  in this repository no form keeps both the check and the setting — short of
  moving `manifest-load.yml` to a repository that does not enable it, at the
  cost of a second repository; consumer repositories enable it
  (`docs/hardening.md` row 20) and this one does not.

## Bump Terramate or OpenTofu

`VERSIONS` holds each tool's default (`terramate=`, `tofu=`), which a consumer's `tools`
overrides, and its floor (`terramate_min=`, `tofu_min=`), the oldest version a `tools` value
may name. Edit `VERSIONS` only: `actions/setup` verifies every release against its signed
checksum file at run time.

- Set `terramate=` or `tofu=` to the new default.
- Raise `terramate_min=` or `tofu_min=` only when the engine starts relying on a feature of a
  newer release, or on a signer key rotation (§Rotate a signer key). A default bump leaves the floor alone, so a consumer whose `tools` names an
  older version keeps installing it after the re-pin.
- After changing `terramate=`, put the new version on `PATH` and run
  `uv run pytest scripts/tests/test_hcl_check.py -k real_terramate`. The test must pass, not
  skip; CI has no `terramate` and skips it. On a failure, run the script's three commands on the
  test's tree and compare:
  - `terramate run` refuses the tree in other words: update the markers in `scripts/hcl-check`.
  - Only the `run.env` error prints: Terramate evaluates `run.env` first, and a failing one hides
    an outdated file. Hold the bump until `hcl-check` can read the tree another way.
  - `generate` reports the file, or `run` accepts the tree: re-check whether `hcl-check` still
    needs the dry run.
- After changing `tofu=`, put the new version on `PATH` and run
  `uv run pytest scripts/tests/test_apply_end.py scripts/tests/test_state_backend.py`. No test may
  skip; CI has no `tofu` and skips those that run it. `scripts/apply-end` reads OpenTofu's own
  words, and a reworded title lets a cell whose state was not written be applied again.
  - Run the command `test_apply_end.py` names for `apply-interrupted-twice.raw` and compare the
    title of its error.
  - Compare `ACCEPTED` in `scripts/state-backend` with the new version's
    `internal/backend/init/init.go`. A type it lacks is refused.

A default bump moves the OpenTofu version of every consumer without `tools.tofu`, so its
re-pin invalidates every plan awaiting apply (`CONTRACT.md` §Apply-match fingerprint).

### Rotate a signer key

Neither key carries an expiry: the OpenTofu primary key
`E3E6E43D84CB852EADB0051D0C0AF313E5FD9F80` was created 2023-11-15, and Terramate's
`cosign.pub` is byte-identical in its releases from v0.10.0 on. A rotation starts only when
upstream changes its signer. From that release on, `setup` refuses every install the new key
signs (`docs/troubleshooting.md` §`Terramate checksum verification failed` or `OpenTofu checksum
verification failed`), plan `detect` refuses every pull request that moves `tools` to such a
release, and only an
engine release carrying the new key clears it. Each verify step accepts one signer, so a
release the old key signed stops verifying once its key is replaced.

- OpenTofu: replace `keys/opentofu.asc` with `https://get.opentofu.org/opentofu.asc`, check
  its primary key fingerprint against one OpenTofu publishes from another host, and write
  that fingerprint into the `signer` constant of `verify_tofu` in
  `actions/setup/release.sh` and `_SIGNER` in `scripts/tests/test_setup_verify_checksums.py`.
- Terramate: replace `keys/terramate-cosign.pub` with the `cosign.pub` asset of a release the
  new key signs. It has no source outside Terramate's GitHub releases: Terramate's repository
  writes it from a secret at release time, and its documentation does not publish it. The
  committed key is trusted as committed on 2026-10-31, byte-identical in the v0.10.0,
  v0.14.0, v0.17.1 and v0.17.3 releases.
- Set the tool's default (`terramate=` or `tofu=`) and its floor (`terramate_min=` or
  `tofu_min=`) in `VERSIONS` to the first release the new key signs, or later. A default
  the old key signed would fail every install without `tools`, and a floor below the new
  key would accept versions that pass `tools` validation and then always fail verification.
- Re-capture the genuine fixtures in `scripts/tests/fixtures/release-sums/` from a release
  the new key signs, as their `README` records, and update the digests
  `test_setup_verify_checksums.py` expects: the old fixtures do not verify against the new
  key.

## Publishing the release

After `manifest-load` is green on `main`,
cut a GitHub Release. This is what makes `shipmate doctor`'s pin-freshness
staleness comparison work for consumers, and what lets a consumer's Dependabot
propose a pin bump — Dependabot resolves a SHA-pinned action through this
repository's tag namespace.

Only `example-tfvars-aws` is re-pinned at release. The other five samples,
`example-tfvars-gcp`, `example-folders-gcp`, `example-workspaces-gcp`,
`example-testbed-gcp` and `example-tfvars-azure`, reference the engine at `@main` and exercise it on their own
triggers (pull requests, merges, their drift sweeps); they carry no pin to move and no
release-freshness alarm.

The four whose names end in `-gcp` run on Google Cloud. To exercise `main`'s Google Cloud login before a tag, open a
pull request on `example-testbed-gcp` whose plan shows a change, comment
`shipmate apply`, and check that every changed cell's apply check and the gate are green. The apply
writes state and locks in a `gcs` backend. It runs no AWS and no Azure step: those run
only on `example-tfvars-aws` and `example-tfvars-azure`. To exercise the Azure login and the
`azurerm` backend, do the same on `example-tfvars-azure`.

Releases on this repository are immutable, so a published tag cannot later be
re-pointed at a different commit. It is a repository setting, not a property of
the release, toggled with `PUT` / `DELETE` on that same API path rather than a
field on the repository object — confirm it is still on before cutting:

```bash
gh api repos/ship-iac/shipmate/immutable-releases   # {"enabled":true,...}
```

Write the release's `CHANGELOG.md` section first, in its own PR, and cut the tag
at that merge commit: the section describes what consumers get when they
re-pin, so it belongs in the tree they pin, not in a commit that arrives after
it. A commit cannot name its own SHA, so the section's SHA line is backfilled by
the first commit after the tag.

If the tree carries an `Unreleased` heading — `## Unreleased` in
`CHANGELOG.md` — rename it to the version in that same PR and
`grep -rn "Unreleased" CHANGELOG.md docs/` for the cross-references that name the
section, or the release ships pointing at a heading that no longer exists.

### Smoke the live path before the tag

The runbook's ordering is right — release first, samples after — but it also
means the first time the release-pinned path runs the new engine code for real is
after the tag exists. A sample that follows `main` runs that code before the tag,
on its own triggers. For a feature whose whole surface is a live Actions path, the
release is therefore cut on unexercised code unless such a sample has run it. `v0.16.0` was tagged with an
action manifest GitHub could not parse (targeted apply and unlock dead), a
dispatch that could not reach the engine at all (empty `required: true` input,
HTTP 422), and a parser blind to the ANSI colour OpenTofu emits on a runner. All
three are boundary behaviours no unit test reaches, and each surfaced in the
first minutes of live use — three patch releases.

So before cutting the tag, run the thinnest live exercise of the new path, on
the release commit, from `example-tfvars-aws`:

1. Re-pin `example-tfvars-aws` to the release commit on a scratch branch,
   never its default branch — a re-pin on `main` with no release cut yet is
   exactly the backwards staleness that makes the pin probe report
   correctly-pinned consumers as stale and tell them to re-pin backwards.

   The script takes a tag, so create the annotated tag in the engine clone first, on
   `<release-sha>`, and do not push it yet. The block creates the tag only when absent and the
   scratch branch from the sample's `origin/main`:

   ```bash
   [[ <release-sha> =~ ^[0-9a-f]{40}$ ]] && \
     { git rev-parse -q --verify refs/tags/vX.Y.Z >/dev/null || git tag -a vX.Y.Z -m vX.Y.Z <release-sha>; } && \
     test "$(git rev-parse 'vX.Y.Z^{commit}')" = <release-sha> && \
     git -C ../example-tfvars-aws fetch origin +refs/heads/main:refs/remotes/origin/main && \
     git -C ../example-tfvars-aws checkout -b smoke/vX.Y.Z origin/main && \
     python scripts/repin ../example-tfvars-aws vX.Y.Z
   ```

   `<release-sha>` is the full lowercase 40-hex commit, `main`'s tip. § Re-pin a consumer
   covers the script's checks and output. When it exits 1 listing refs or missing workflows,
   fix those on the scratch branch and run its line alone again. When it exits 2, reconcile
   `shipmate.yml` with the diff it prints, by hand or by running the line again with
   `--write-fence`; that is not a failure. Any other refusal of the
   script is a stop, below. Then commit the re-pin on `smoke/vX.Y.Z` as one commit and push
   it; step 2 dispatches that pushed branch:

   ```bash
   git -C ../example-tfvars-aws push -u origin smoke/vX.Y.Z
   ```

   **Any other stop starts the smoke over.** That covers a refused check in the block above,
   a failed smoke, and a release SHA that moves. Run this cleanup, fix the cause, and run
   step 1 again. Each line succeeds whether or not its tag or branch exists:

   ```bash
   git -C ../example-tfvars-aws checkout -f main
   git -C ../example-tfvars-aws branch -D smoke/vX.Y.Z 2>/dev/null || true
   git -C ../example-tfvars-aws push origin --delete smoke/vX.Y.Z 2>/dev/null || true
   git tag -d vX.Y.Z 2>/dev/null || true
   ```

   **The scratch branch carries the whole re-pin commit.** Its workflow-file edits are
   what the dispatch loads: a new pin under an old body is the load-time rejection
   described below, not a smoke result. Its table edits are never read: every path reads
   `.github/shipmate-config.yml` from the default branch, which still holds the old table.

   The same gap has a second form the re-pin cannot reach at all: a consumer's
   allowed-actions list is a repository setting, not a file. Under
   `docs/hardening.md` row 12 a consumer restricts `allowed_actions` to a named
   pattern list, and those patterns end `@*` — so a version bump is absorbed,
   but a third-party action this release *adds or renames* is not. The first run
   after the re-pin then stops in `Set up job` naming it.
   `scripts/tests/test_third_party_actions_consumers_must_allow.py` reddens when
   the engine's third-party set changes, so you find out while committing rather
   than from a consumer. When it does: add the pattern to `docs/hardening.md`'s
   list and to `ALLOWED_PATTERNS` in `scripts/onboard`. The release cannot change
   a consumer's list; `scripts/onboard` reports the missing pattern and prints the
   `PUT` that adds it.

2. Drive the consumer's workflow file directly at the pushed branch, with the inputs
   `actions/dispatch` would send — exactly those inputs, and no others:

   ```bash
   gh workflow run shipmate.yml --repo ship-iac/example-tfvars-aws --ref smoke/vX.Y.Z \
     -f verb=apply -f environment=dev -f ref=<40-char-sha> -f pr_number=<n> \
     -f comment_id=<id>
   ```

   A `workflow_dispatch` runs a workflow only if the file exists on the
   repository's default branch — the same resolution constraint as the
   paragraph below — so `--ref` picks which branch's copy runs, not whether the
   file is dispatchable at all. `shipmate.yml` is on every sample's default
   branch, so `--ref` runs the scratch branch's copy. The command above sends
   exactly the inputs `actions/dispatch` builds for an apply. `<id>` is the id
   of any comment on pull request `<n>`, such as one you post for the smoke.
   Nothing claims it: the dispatch runs as your login, not the shipmate App, so
   `apply.yml` skips `run` and its `guard` refuses it at its bot-actor check,
   which is this dispatch's expected end (below). Sending it is what checks that
   the scratch branch's `shipmate.yml` declares the input: a file without it
   answers HTTP 422.

   **Not by commenting the verb.** An `issue_comment` workflow always runs from
   the repository's default branch, and the engine's `actions/dispatch` dispatches
   on `github.event.repository.default_branch` — so a comment
   drives the default branch's copy of `shipmate.yml` and dispatches that same
   copy, still on the *old* pin. The scratch
   branch is never read, and the smoke goes green without touching the new
   code.
3. A green smoke runs step 1's cleanup without its `git tag -d` line, which throws the
   scratch branch away and keeps the tag, then cuts the release as below, which pushes the tag. A
   failed smoke runs the whole cleanup. Nothing reaches the sample's default branch before
   the tag is pushed and released.

**What this catches, and what it cannot.** It catches the class that genuinely
needs a consumer: the consumer file's `workflow_dispatch` input declarations
meeting the body the engine sends. Either half of that pair is rejected right
here, with no job started, and nothing in this repository can see it — an input
the engine sends that the file does not declare is a 422 "Unexpected inputs
provided", and a `required: true` input in that file that the engine does not send
is a 422 "not provided". It also resolves and
parses the engine reusable workflow at the new SHA, because that happens when the
run graph is built.

It cannot reach a composite action's manifest. The job holding the engine's `$/`
action refs never starts: `detect` runs only inside `run`'s call, and `run`
is skipped for any actor not ending in `[bot]` — correctly, since a direct human
dispatch is what `guard` exists to refuse. A skipped job sets nothing up, so nothing
fetches or parses its actions. `v0.16.0`'s unparseable `apply-detect/action.yml`
survives this exercise. Catching that class is engine CI's job, not a sample's:
`## Manifest load` above does it on every push to `main`, one commit before a
tag. Nor does it cover the comment leg — parse, authorize, route — which by
construction runs the sample's default-branch workflows and so is only
exercised after the re-pin.

A dispatch of a drift file the sample's default branch already holds
(`gh workflow run drift.yml --repo ship-iac/example-tfvars-aws --ref smoke/vX.Y.Z`) runs the scratch branch's copy,
so it loads `drift.yml` at the pin that copy carries, and runs `detect`, which parses
`actions/setup` and `actions/build-matrix` at that SHA. It skips the `drift` and `report`
jobs, which run only at the default branch, so `drift-cell` and `drift-pulls` stay
unparsed. Read it as green when `detect` succeeded; the cells first run on the drift
file's first dispatch or schedule after the re-pin merges.

When the release refuses a key the default branch's table still holds, a `verb=plan`
dispatch on the scratch branch, or that drift-file dispatch, stops at detect on that
key: expected. That release's smoke is the `verb=apply` dispatch plus the check below on the
samples that follow `main`. Otherwise a `verb=plan`
dispatch on the scratch branch, sent with `-f verb=plan -f pr_number=<n>` and
no `comment_id` (the shape of a plan run's replan of a moved head, which no claim
gates; with one, `claim` refuses your login and `detect` does not run), runs `detect` and
`facts` and fails every other job it starts: the cells, which bind
`<env>-plan`, and `progress`, `summary`, `gate-hold` and `outcome`, which bind
`shipmate-engine`. The deployment branch policy of those environments allows the
default branch only, so each fails at startup: zero steps, no log, and the
reason only in the check-run annotations — `Branch "smoke/vX.Y.Z" is not
allowed to deploy to <environment> due to environment protection rules.`
Read that run as green when `detect` and `facts` succeeded and each failed job carries this
annotation; any other failure is a finding. On the release-pinned path the plan cells, the
gate status, the plan comment and the apply checks get their first live run after the
tag; a sample that follows `main` runs them before it. Do not
loosen a branch policy to smoke them: that hands the App key or the plan role to every branch.

**A release that refuses a key of the old table needs a second check**, on the samples
that follow `main`. The `verb=apply` dispatch checks the consumer file's inputs, but it stops
at the bot check and reaches no table code.

1. Before the engine change merges, open the new-table pull request of every sample that
   follows `main` and get each gate green. Each sample reads its own default branch's
   table, and afterwards the new engine refuses the old table on any later plan.
2. Merge the engine change, then all those pull requests at once, with no push or re-plan
   between: either one turns that pull request's gate red, because the new engine refuses the
   old table it still reads.
3. With `main` at the release commit, open a pull request on one of the samples that
   changes at least one stack. An empty plan or apply reads green and proves nothing.
4. Expect the changed cell's plan, `apply` and `save` jobs to succeed.

Smoke proves the dispatch wiring resolves; acceptance proves the behaviour is
right.

Then cut the release:

Confirm `manifest-load` is green on that exact commit. Its push-to-main run
covers whichever commit was `main`'s tip at the time, and a run that was
cancelled or never triggered leaves no coverage at all, silently:

```bash
gh run list --workflow manifest-load.yml --json headSha,conclusion --jq '.[] | select(.headSha == "<release-sha>")'
# nothing, or not success? dispatch it -- the release SHA is main's tip by now,
# and the steps' @main resolves to that same tip:
gh workflow run manifest-load.yml --ref main
```

A red `manifest-load` means a fix commit, so the release SHA moves: smoke the new release
commit, starting with the cleanup in step 1 of § Smoke the live path before the tag.

Push the annotated tag the smoke created; when no smoke created it, the block creates it
here. It tags only `main`'s tip. When a check before the push refuses, fix a mistyped
`<release-sha>` and run the block again; otherwise the smoke and the cut disagree on the
commit: smoke again, starting with that cleanup. When only
`gh release create` fails, the tag is already pushed: run that line alone again.

```bash
[[ <release-sha> =~ ^[0-9a-f]{40}$ ]] && \
  git fetch origin +refs/heads/main:refs/remotes/origin/main && \
  test "$(git rev-parse origin/main)" = <release-sha> && \
  { git rev-parse -q --verify refs/tags/vX.Y.Z >/dev/null || git tag -a vX.Y.Z -m vX.Y.Z <release-sha>; } && \
  test "$(git rev-parse 'vX.Y.Z^{commit}')" = <release-sha> && \
  git push origin vX.Y.Z && \
  gh release create vX.Y.Z --title vX.Y.Z --generate-notes --verify-tag
```

**Push the tag first; `--target` does not work on this repository.**
`gh release create vX.Y.Z --target <sha>` is rejected on this repository — `tag_name is not a valid tag` / `Release.target_commitish is invalid`,
with the release SHA verified as `main`'s tip through the API in the same breath.
Observed on `v0.14.2`; the cause was not diagnosed, so treat only the two-step
form above as known-good. `--verify-tag` is what keeps the second command from
inventing a tag when the push did not land.

Three constraints, each with a specific failure mode:

- **Tag the commit consumers pin.** That is the release SHA, meaning `main`'s
  tip, which is also the commit `example-tfvars-aws` is re-pinned to.
  `doctor` resolves the tag with `repos/{slug}/commits/{tag}` and compares that
  SHA against each consumer pin; tagging any earlier commit instead reports
  correctly-pinned consumers as stale.
- **Never mark a release as prerelease.** `repos/{slug}/releases/latest` returns
  only the newest non-draft, non-prerelease release. A prerelease `v0.2.0` leaves `latest` pointing at `v0.1.0`, so every
  consumer correctly pinned to `v0.2.0`'s SHA is told its pin differs from the
  latest release and is instructed to re-pin backwards.
- **Releases are cut from `main` only.** A tag on a side branch names a commit
  that no consumer can reach by reading `main`, and one that `manifest-load`
  never ran against — it runs on push to `main`, so a side-branch commit has
  never had its manifests parsed by GitHub.

The order matters. Cut the release first, then re-pin `example-tfvars-aws`
to that same SHA, annotating the pin `# vX.Y.Z`. Re-pinning first would leave
the sample on a commit with no release, which is exactly the state the probe
reads as staleness.

Run `python scripts/repin ../example-tfvars-aws vX.Y.Z` (§ Re-pin a consumer). Its
ancestor check refuses a tag not reachable from `origin/main`, so it cannot re-pin a sample
to a branch commit.

**A re-pin pull request changes no stack.** Change a value in a stack in a follow-up pull
request. A re-pin-only pull request produces no apply checks, and its autoplan runs the
previous engine, because `pull_request_target` takes the workflow from the default branch,
which still carries the old pin; a comment's dispatch before the re-pin lands also runs
the previous pin from the default branch. The follow-up's plan and apply exercise the new
engine.

The version line is `v0.x` while the action inputs, check names, and tag grammar
are still declared unstable in `README.md`. `--generate-notes` diffs against the
previous tag.

If a release is skipped, the probe is the alarm — but only on
`example-tfvars-aws`, and only once it moves past the release: its plan
runs' annotations then warn that the pin differs from the latest release. The
five `@main` samples carry a standing branch-ref warning instead and never
compare against a release. The state in between — engine merged, the sample not
yet re-pinned, no release cut — is silent, so do not rely on the alarm to
remember this step for you.
