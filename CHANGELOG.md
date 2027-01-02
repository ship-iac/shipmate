# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

Consumers pin this engine's actions and reusable workflows by **commit SHA**, not
by tag (see `CONTRACT.md`), so a release only reaches a repository when that
repository re-pins — and every engine reference must move in one change. Each
section below names the SHA the release tags.

## [0.77.1] — 2027-01-02

Tags `e79e1ec`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.77.1` in a pull request that changes no stack: the published `shipmate.yml` fence is unchanged, and open pull requests need no manual re-plan.

### Changed

- **Error texts tell you to comment the same apply command again.** They named the bare `shipmate apply`, also after `shipmate apply <env>`. The bare command skips an environment with `apply_mode: targeted` and can apply others. After an automatic apply there is no command to repeat, and the text names `shipmate apply` (`docs/troubleshooting.md` §Repeat an apply).
- **The engine's AWS credentials step moves to `aws-actions/configure-aws-credentials` v6.3.3.** The `docs/hardening.md` allowed-actions pattern already covers it.

### Fixed

- **An apply no longer turns `shipmate / gate` green while it finds a live plan run of the same commit.** With auto-merge on, GitHub could merge before that plan was known. The gate stays `pending` and names the run, and that plan writes the gate when it publishes. When the run ended and the gate is still `pending`, comment `shipmate plan`. When no hold stands and the apply finds no live plan run but cannot read all the plan runs, the gate stays `pending` and the `summary` job fails. `CONTRACT.md` §Comment-ops lists the cases that stay open.
- **A plan hold that an apply or a plan has read keeps the gate closed when the next read fails.** A retried write could turn the gate green over it.

## [0.77.0] — 2027-01-01

Tags `b3282b6`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.77.0` in a pull request that changes no stack: the published `shipmate.yml` fence is unchanged, and open pull requests need no manual re-plan.

### Added

- **An apply cell starts beside its stage's `entry` job.** It installs its tools and waits for the stage's release. In our benchmark, ten applies of two chains a side, a dependency level took 42 s instead of 55 s. Cells start early on a run of at most 100 cells that needs at most 20 runners at once, on a GitHub-hosted runner named `ubuntu-latest`, `ubuntu-24.04`, `ubuntu-24.04-arm`, `ubuntu-26.04` or `ubuntu-26.04-arm`, when every environment of the run passes the environment check in `detect` and none has required reviewers, a wait timer or a custom rule. Every other run starts its cells after `entry` (`CONTRACT.md` §Fan-out, Early cells).

### Changed

- **Every stage of an apply shows one more job, `entry-beside`.** One of `entry` and `entry-beside` runs, the other is skipped.
- **When a stage is refused, its cells that started early are red instead of skipped.** They did not apply in this run. Read the log of `entry-beside` for the cause.
- **A cell that started early gives up when its stage is not released within 10 minutes.** It did not apply. Once the run ended, comment the same apply command again; after an automatic apply, comment `shipmate apply`, which can also apply other environments' pending cells. It happens when GitHub is slow to give `entry-beside` a runner, for example while several applies fill your runners (`docs/troubleshooting.md`).
- **Do not delete an environment or its branch policy while an apply runs.** An early cell can bind the environment before its stage refuses, and GitHub creates a deleted one again without protection. The stage still applies nothing (`CONTRACT.md` §Fan-out, Early cells).
- **On a private repository the wait counts towards the cell's billed minutes.**

### Fixed

- **The title of a failed apply check prefers the script's error to the runner's `Process completed with exit code 1.`**
- **When `entry` loses its runner, `complete` writes back the apply checks the run left in progress.** GitHub ends such a job after about 35 minutes.

## [0.76.0] — 2026-12-31

Tags `d1ebec0`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.76.0` in a pull request that changes no stack: the published `shipmate.yml` fence is unchanged, and open pull requests need no manual re-plan.

### Added

- **A pull request's plan can show its result sooner.** The new job `shipmate / plan / publish` starts beside the plan cells and writes the comment, the apply checks and the final gate once every cell succeeded. In our benchmark, ten one-cell plans a side, the gate came 14 s sooner after the last cell. It takes the first automatic plan of an opened, updated, reopened, retargeted or ready pull request, except shipmate's drift pull requests, with 1 to 19 cells and no more than `max_parallel`, on a GitHub-hosted runner named `ubuntu-latest`, `ubuntu-24.04`, `ubuntu-24.04-arm`, `ubuntu-26.04` or `ubuntu-26.04-arm`. `shipmate / plan / summary` publishes every other plan, and any plan `publish` gave up on; otherwise it is skipped. On a private repository `publish` bills runner minutes while it waits for the cells (`CONTRACT.md` §Post-plan topology).

### Changed

- **An apply that runs beside an automatic plan of the same commit can report later.** Its gate refresh, and usually its result comment, wait behind `publish`, whose timeout is 20 minutes. GitHub can take about 45 minutes to end a job that lost its runner.
- **A reply can say that an auto apply may have started.** When an auto apply is due and `summary` cannot tell whether `publish` started it, `summary` starts none and asks you to look in the Actions tab before you comment `shipmate apply` (`docs/troubleshooting.md`).

### Fixed

- **A planned cell without a summary holds the gate, also when the number of summaries is right.** Two summaries of one cell and none of another counted as complete.
- **`shipmate doctor` reads the annotations of the check that ran.** A newer skipped check of the same name hid them.

## [0.75.0] — 2026-12-30

Tags `c8a80e0`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.75.0` in a pull request that changes no stack: the published `shipmate.yml` fence is unchanged, and open pull requests need no manual re-plan.

### Changed

- **An apply run's `review` and `summary` jobs run on your `runs_on` runner instead of `ubuntu-slim`.** Both hold the App key. On a private repository they bill at that runner's rate. On a self-hosted pool they wait while it is busy, so 🚀 appears only once a runner takes `review`. When the pool goes away during an apply, the result comment can be missing, the gate is not refreshed and later applies of the pull request wait, until a runner returns or the run ends (`docs/troubleshooting.md` §Engine jobs stay queued with no runner). On a reused self-hosted runner, whatever an earlier job left on the machine runs beside the key (`docs/hardening.md`).
- **`doctor` reads the repository settings up to eight at a time.** Its findings are the same.
- **The engine reads `gh` from disk beside its first call.** On a fresh runner that call starts sooner.

### Fixed

- **The result comment of a one-cell apply ignores a `CELLS` variable set on a self-hosted runner.** The variable could point the comment at other files.

## [0.74.2] — 2026-12-30

Tags `ffa78a9`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.74.2` in a pull request that changes no stack: the published `shipmate.yml` fence is unchanged, and open pull requests need no re-plan.

### Fixed

- **A commented apply waits for a plan run of the last 15 minutes that changes status while the live runs are listed.** The engine listed live runs one status at a time, so a run that moved between two reads could be in no list. An apply could then start beside a plan of the same pull request. Dispatched runs of the last 15 minutes are now listed by creation time, whatever their status. The check that finds other live plan runs, `shipmate unlock <env> --evict`, the re-plan after a merge, the drift jobs and the apply queue read the same list.
- **An apply keeps waiting for a plan run it saw in an incomplete listing.** It could forget the run when a page failed and the plan ended before the next listing.

### Changed

- **1,000 or more dispatched runs of `shipmate.yml` in 15 minutes, ended ones included, make the listing incomplete.** A commented apply refuses when the listing is still incomplete at its 8-minute deadline, and an eviction refuses at once (`docs/troubleshooting.md`).

## [0.74.1] — 2026-12-29

Tags `7e72b9a`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.74.1` in a pull request that changes no stack: the published `shipmate.yml` fence is unchanged, and open pull requests need no re-plan.

### Fixed

- **`onboard` and `doctor` tell a tag policy from a branch policy.** In a deployment branch policy, an entry for a tag named like the default branch read as the default branch. When no branch entry admitted the default branch, `onboard` reported `ok` and GitHub refused every default-branch job that binds the environment. For environments whose branch policy it manages, `onboard` now adds the branch entry and names the tag. `doctor` warns about such a tag on `shipmate-engine`: a workflow on it can claim the App private key. The re-pin changes no environment. In Settings → Environments, add a branch entry for the default branch where only the tag has its name, then delete the tag entry.
- **The refusal of stale generated code says when `terramate generate` deletes a file.** A hand-written file with the name of a `generate_file` block that does not apply to its stack counts as stale, and `terramate generate` deletes it. The refusal now counts the files it deletes and says to rename a hand-written one first. A refusal that names only unformatted files does not say it: before you run `terramate generate`, look for files marked `[-]` in the `hcl-check` step's log (`docs/troubleshooting.md`).
- **`doctor` reads the rules of a default branch whose name holds `#` or `%`.** It could read another branch's rules instead.

### Changed

- **Engine actions pin `actions/create-github-app-token` v3.5.0.**

## [0.74.0] — 2026-12-29

Tags `4086433`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.74.0`. The fences do not change, and an environment table that is valid today stays valid with the same meaning. A repository with no GitHub variable and no `SHIPMATE_VARS` or `SHIPMATE_SECRETS` key named in the first entry below needs no other step. Otherwise delete every envelope key and every refused variable that entry names before the re-pin. When a stack needs one of the names, first set it in `terramate.config.run.env` from another name, merge, and update every open pull request. Delete an organization variable only when every repository that reads it has done so (`CONTRACT.md` §Export policy). A variable that is only skipped may stay.

### Changed — BREAKING

- **`AZURESUBSCRIPTION_SERVICE_CONNECTION_ID` and every name that starts with `ARM_` or `AZURE_` are reserved in every cell, whatever cloud it uses.** One of them can replace the credential the environment table resolves, or move the state.
  - A GitHub variable of such a name is not exported, and the cell's log names it.
  - A variable that is one of the five state settings of OpenTofu's `azurerm` backend refuses every cell that receives it, drift and unlock cells and the post-merge `warm` job on a cache miss included: `ARM_ENVIRONMENT`, `ARM_METADATA_HOST`, `ARM_CUSTOMER_PROVIDED_KEY`, `ARM_ENCYRPTION_SCOPE` (OpenTofu's spelling) and `ARM_SNAPSHOT`.
  - A key of such a name in `SHIPMATE_VARS` or `SHIPMATE_SECRETS` refuses the same cells.
  - A stack that needs such a name sets it in `terramate.config.run.env` from a name of its own. What is set there replaces what an `azure` identity gives the cell.

### Added

- **Cells log in to Azure.** An identity holds one block, `aws`, `gcp` or `azure`; `azure` takes `tenant`, `subscription` and a client id in `plan`, `apply` or both. The cell logs in with GitHub's OIDC token as a Microsoft Entra application: no client secret, no change to `shipmate.yml` and no new action to allow for the login. The login took 0.4 to 0.7 seconds per Azure cell in two measured runs. Other cells are unchanged. `docs/azure.md` takes a repository from an empty subscription to its first apply. One limit: a subscription id changed between plan and apply moves the apply to the other subscription without a new plan. `CONTRACT.md` §Variable references has the way to bind it to the plan.
- **A new stack on Azure needs its first state created before its first plan,** once per environment, because the plan application of that setup can read state and not write it. `docs/azure.md` §The first state of a stack has a workflow for it, which needs `opentofu/setup-opentofu@*` in a list of allowed actions.
- **An Azure login that is refused fails in the credentials step, before the cell runs,** and shows Azure's message. When no federated credential of the client matches, it names the issuer, the subject and the audience one needs. It also refuses a self-hosted runner whose own environment holds a non-empty `ARM_*` name, `AZURE_FEDERATED_TOKEN_FILE` or `AZURESUBSCRIPTION_SERVICE_CONNECTION_ID`. `docs/troubleshooting.md` §The Azure login is refused lists each refusal.

### Changed

- **When Google denies permission on the service account,** the refusal says to check first that the service account is the right one for the job, and never to bind an apply account to an `<env>-plan` environment.
- **A matrix row's `cred`** can also be an object of `client_id`, `subscription_id` and `tenant_id` (`CONTRACT.md` §Resolution).

## [0.73.0] — 2026-12-28

Tags `9f1bbb6`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.73.0`. The fences do not change. When your table says `layout: workspace`, check the BREAKING entry below before the re-pin. A gate an earlier release turned green stays green until a new plan replaces it: once the re-pin is on the default branch and no apply is running, comment `shipmate plan` on every open pull request.

### Security

An earlier release can turn `shipmate / gate` green over an unapplied change in each case below.

- **A plan that only moves resources counts as a change.** A resource renamed by a `moved` block read as "no changes", its apply check completed, and the rename never reached the state. Such a cell is now applied like any other. Keep the `moved` blocks of pull requests you merged under an earlier release until a plan of the stack shows no move in every environment that uses it: removing one earlier makes OpenTofu destroy the resource and create it again. After the re-pin, a drift sweep reports such a cell when its query covers the stack and no open pull request holds the cell's lock.
- **A change to a path with a non-ASCII name plans its stack.** git quotes such a path in the list Terramate reads, so a change to `stacks/app/café.tf` alone planned nothing.
- **A path holding a double quote, a backslash or a control character is refused.** Terramate finds no stack for it even now, while OpenTofu loads the file. The plan refuses a pull request that adds, edits, renames or deletes one, an apply refuses while the base brought one in after the branch started, and the post-merge run of a merge or push that changed one fails. `docs/troubleshooting.md` §`changed path(s) hold a double quote, a backslash or a control character` has the steps for each.
- **A pull request whose head and base have more than one merge base is refused.** The plan compared the head with one of them, which can hide that the branch reverts what the other holds. The history arises when the branch merged the base and the base merged an earlier state of the branch, as stacked pull requests landed with merge commits can do. Update the branch from the base and push.
- **A check listing that GitHub answers short is refused.** The plan run, `shipmate apply` and `shipmate unlock` compare the listing with GitHub's own count. Before, a missing check could turn the gate green, or let a cell held as `State not confirmed` be applied again.

### Changed — BREAKING

- **Under `layout: workspace`, two entries of the environment table may not select the same workspace,** and none may set `TF_WORKSPACE` empty. Every run refuses and names the environments, because a stack tagged with both could share one state. Before the re-pin, find out which environment the state belongs to, keep that entry's workspace, and give the other entry a name of its own. The new workspace starts empty, also for stacks whose backends already kept the two apart: move any state the other environment owns into it first, or the next apply creates those resources again. For an empty name, write `TF_WORKSPACE: default` to keep the state in `default`: removing the line selects the workspace named after the environment, and when that one is empty the next plan proposes to create every resource again.

### Changed

- **A matrix row no longer carries `config_path`.** Update any workflow of your own that reads it from a cell row; the published workflow files do not.
- **`onboard --key` refuses a file that is not one PEM private key block and nothing else.** A JSON or `.env` file with a key in it was stored whole as the App's key.
- **`onboard` and `doctor` report more.** They name protection rules on `shipmate-engine`, which hold every job that reads the App key, and they judge every ruleset that requires the gate, not the first. A rule that pins the gate to another App has a text of its own.
- **An on-demand plan copies each cell's newest check to the pull request once.** A re-run also copied the older ones.

### Fixed

- **`shipmate unlock <env> --evict` refuses while GitHub's list of live runs is short.** An apply missing from the list read as finished, so its lock could be released while it ran. The re-plan after a push skips every pull request in that case and warns: once no apply of a pull request is running, comment `shipmate plan` on it.
- **`onboard` writes to the checkout's own repository.** With `GH_REPO` set in the shell, the App key and the variables could go to another repository. Run from a subdirectory, it now lists every stack, not only those below it.
- **`shipmate apply` and `shipmate unlock` reply when their first reads fail.** The job failed with no word on the pull request. A failed read no longer refuses `shipmate plan` as coming from a fork.
- **An apply that needs no review starts even when its notice cannot be posted.** The comment run then carries the notice as a warning.
- **Automatic applies accept an Enterprise managed user.** The underscore in such a login refused every one as an unreadable permission.
- **The advice after a decryption or artifact read of an apply failed on the runner works.** It named a re-run, which every apply cell refuses. It now says to comment the same apply command again.
- **`register-app` no longer waits on a browser connection that sends nothing,** and the App key runbook passes the key on standard input, not as an argument that other users of the machine can read.

## [0.72.0] — 2026-12-27

Tags `1281571`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.72.0`. In the same commit, delete the `SHIPMATE_ENCRYPTION_KEY` line from every drift workflow file by hand: `repin` rewrites only the pins, and GitHub refuses to start a drift run that still passes it. The published `shipmate.yml` fence and the environment table do not change. An open pull request needs no re-plan unless a stack of it has a backend the first entry refuses.

### Changed — BREAKING

- **A stack needs a remote backend.** Plan, apply and drift refuse a stack with no backend, with `local` or `inmem`, or with a type shipmate does not know, before OpenTofu plans or applies anything. The plan comment names the reason and the remedy: configure a backend such as `s3` or `gcs`, or replace the stack's `env/*` tags with `shipmate/local`. `CONTRACT.md` §State backend lists the ten accepted types.
- **An apply that did not end cleanly holds its cell.** When the run was cancelled while OpenTofu applied, when OpenTofu could not write the state, when it crashed or was killed, or when the runner was lost, the state may miss what the apply did, and applying the same plan again can create resources twice. The cell's apply check now stays `in_progress`, titled `State not confirmed`, and the next apply of that head refuses it until someone has reconciled the stack: `docs/troubleshooting.md` §`The apply step ran and its state is not confirmed`. The hold covers that head only: apply no plan of the stack in that environment from a later push or another pull request before then. Before, a job that ended without reporting, as with a lost runner, already held its cell, but a cancelled apply, a failed state write and a crash of OpenTofu alone went back to `queued` and could be applied again at once.
- **The texts of a held cell changed.** The check was titled `State not saved` and listed under `state not saved:` in the apply comment; both now say `not confirmed`. The `save` job's step is `Confirm the cell's state`. Change any filter or alert on the old texts.
- **A drift workflow passes two secrets,** `SHIPMATE_APP_PRIVATE_KEY` and `SHIPMATE_SECRETS`. `shipmate.yml` still passes `SHIPMATE_ENCRYPTION_KEY`, which encrypts the stored plans.

### Removed

- **State in the Actions cache.** shipmate no longer stores, encrypts or restores a state, and `actions/state` and `actions/state-save` are gone.

### Fixed

- **OpenTofu's output is withheld from the comment and the artifact when it can hold the state.** When OpenTofu can write the state neither to the backend nor to the runner's disk, it prints the whole state, secrets included. The apply comment then carries a short text instead; the job log still has the output, and the runbook says how to delete it. Earlier releases published it: look in your apply comments and `apply-summary.*` artifacts for a line with `"serial":` and `"lineage":`, and where there is one, delete it and rotate every secret of that state.
- **A cell cancelled while the runner still set its job up is not held.** No step of it ran, so its check goes back to `queued`.
- **A cell that a lagging job listing showed and then lost is not written `Not run`.** The stage's `complete` job reads the listing again, and names the cell when no read shows how it ended.

## [0.71.1] — 2026-12-26

Tags `f9ef7fe`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.71.1` in a pull request that changes no stack: the published `shipmate.yml` fence is unchanged, and open pull requests need no re-plan.

### Fixed

- **A second environment under `layout: workspace` gets its workspace.** Once a backend holds a workspace besides `default`, OpenTofu refuses `init` for one that does not exist, so the first plan of a new environment failed. A plan, drift or apply cell now creates the workspace the environment table names. On `s3` and `gcs` this writes an empty state for the workspace, and on `gcs` also an empty `default` state. A plan role that may not write state cannot do it: create each workspace first with a credential that may. An unlock cell creates nothing (`CONTRACT.md` §Engine-owned tofu invocation).
- **An apply retries the lock commit when GitHub does not find the lock's new tree.** GitHub can answer the commit that takes the cell locks with `Tree SHA does not exist (HTTP 422)` for a tree it created one call earlier, which failed the apply before its first cell. The engine now sends that commit up to twice more, after 2 and 5 seconds; a third such answer still fails the apply.

### Security

- **Every job of `apply.yml`, `apply-run.yml` and `post-merge.yml` starts from no permission,** as in the other engine workflows. Each job already declares its own, so no permission changes.

## [0.71.0] — 2026-12-25

Tags `4c45c5e`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.71.0`. The fences do not change, and an environment table that is valid today stays valid with the same meaning. Before the re-pin, compare the names in the first entry below with the names of the GitHub variables your repository reaches (organization, repository, environment) and with the keys in `SHIPMATE_VARS` and `SHIPMATE_SECRETS`. If none is on it, open pull requests need no re-plan. For one that is:

1. If a stack needs it, merge a `terramate.config.run.env` that sets it from another name, then update every open pull request and plan it again: an apply runs the pull request's own revision. For one of the six state settings below, follow the order in `CONTRACT.md` §Export policy.
2. Delete the key from the envelope, and delete a variable that is one of the six state settings. Delete one set on the organization only when every repository that reads it has done step 1. Any other variable may stay.
3. Re-pin.

### Changed — BREAKING

- **`STORAGE_EMULATOR_HOST` and every name that starts with `GOOGLE_`, `GCLOUD_` or `CLOUDSDK_` are reserved in every cell, whatever cloud it uses.** One of them can replace the credential the environment table resolves, or change the project or the endpoint between plan and apply.
  - A GitHub variable of such a name is not exported, and the cell's log names it.
  - A variable that is one of the six state settings of OpenTofu's `gcs` backend refuses every cell that receives it, drift and unlock cells and the post-merge `warm` job on a cache miss included: `GOOGLE_ENCRYPTION_KEY`, `GOOGLE_KMS_ENCRYPTION_KEY`, `GOOGLE_BACKEND_STORAGE_CUSTOM_ENDPOINT`, `GOOGLE_STORAGE_CUSTOM_ENDPOINT`, `GOOGLE_BACKEND_UNIVERSE_DOMAIN` and `STORAGE_EMULATOR_HOST`.
  - A key of such a name in `SHIPMATE_VARS` or `SHIPMATE_SECRETS` refuses the same cells.
  - A stack that keeps using a Google key holds it in `SHIPMATE_SECRETS` under a name of its own and sets `GOOGLE_CREDENTIALS` from it in `terramate.config.run.env`. Remove that line when the stack's environment gets a `gcp` identity: it would replace the identity's credential, the state backend's included. Set the project and the region in the stack's `provider` block.

### Added

- **Cells log in to Google Cloud.** An identity holds one block, `aws` or `gcp`; `gcp` takes `provider`, the full name of a workload identity pool provider, and a service account in `plan`, `apply` or both. The cell logs in with GitHub's OIDC token through Workload Identity Federation: no service account key, no change to `shipmate.yml` and no new action to allow. `docs/gcp.md` takes a repository from an empty Google Cloud project to its first apply. One limit: a job killed during the first `tofu init` of a new stack can leave a lock and no state on a `gcs` backend. `shipmate unlock` cannot release that lock; `docs/troubleshooting.md` has the steps to delete it by hand.
- **A Google login that is refused fails in the credentials step, before the cell runs.** The step makes the login calls the Google provider will make and shows Google's message. When Google denies permission on the service account, it also names the `principal://…` to bind. It does not detect a binding that admits too much (`docs/hardening.md` §7–9). It also refuses a self-hosted runner whose own environment sets a variable that would replace the credential or its endpoint, such as `GOOGLE_CREDENTIALS`. `docs/troubleshooting.md` §The Google Cloud login is refused lists each refusal.

### Changed

- **The credentials step is named `Configure cloud credentials`,** not `Configure cloud credentials (AWS OIDC)`, and runs in every plan, drift, apply and unlock cell. In a cell that resolves no credential it logs `This cell resolves no cloud credential, so the step configures none.`; it was skipped before. An AWS role is assumed as before.
- **A matrix row carries `cred` in place of `role_arn` and `cred_region`:** an object of `role` and `region`, of `provider` and `service_account`, or `{}` (`CONTRACT.md` §Resolution). Update any workflow of your own that reads `role_arn` or `cred_region` from a cell row; the published workflow files read neither.
- **`shipmate doctor` lists credentials, not roles:** `` `<env>` resolves these credentials at the commit under examination: … ``, with `no credential` where it said `no role`. The refusal of a workload tag the environment does not list says `grants a credential to`.
- **`CONTRACT.md` §AWS OIDC is now §Cloud credentials,** and `CONTRACT.md` and `docs/hardening.md` open with a table that maps each question to its section. `docs/troubleshooting.md` opens with an index of failures by what stopped, and `docs/concepts.md` shows the cloud login in one diagram.

## [0.70.0] — 2026-12-24

Tags `59fd221`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.70.0`. The fences and the environment table do not change. Before the re-pin, compare the list below with the names of the GitHub variables your repository reaches (organization, repository, environment) and with the keys in `SHIPMATE_VARS` and `SHIPMATE_SECRETS`. If none is on it, open pull requests need no re-plan. For one that is:

1. If a stack needs it, merge a `terramate.config.run.env` that sets it from another name, then update every open pull request and plan it again: an apply runs the pull request's own revision.
2. Delete the key from the envelope, and delete a `TF_ENCRYPTION` or refused `TF_HTTP_*` variable. Delete one set on the organization only when every repository that reads it has done step 1. Any other variable may stay.
3. Re-pin.

### Changed — BREAKING

- **More variable names are reserved, because a GitHub variable or secret needs no review and these steer the programs a cell runs.** `BASH_ENV`, `PYTHONPATH` and `GIT_SSH_COMMAND`, for example, made a cell run code the value chose, an apply cell with its cloud role included.
  - Names: `HOME`, `BASH_ENV`, `SHELLOPTS`, `SSH_ASKPASS`, `TAR_OPTIONS`, `TERRAFORM_CONFIG`.
  - Prefixes: `TF_`, `TOFU_`, `TM_`, `LD_`, `PYTHON`, `GIT_`, `OPENSSL_`, `NODE_`, `XDG_`. `TF_VAR_*`, `TF_TOKEN_*`, `TF_HTTP_USERNAME`, `TF_HTTP_PASSWORD`, `TF_HTTP_CLIENT_CERTIFICATE_PEM` and `TF_HTTP_CLIENT_PRIVATE_KEY_PEM` still export.
- **What a cell does with one:**
  - A GitHub variable is not exported, and the cell's log names it: `Not exported to this cell, reserved: <names> (CONTRACT.md §Export policy)`. The line also names the `TF_` and `LD_` names reserved before, such as `TF_LOG`. It leaves out the names the environment table sets, and those that start with `AWS_`, `SHIPMATE_`, `GITHUB_` or `RUNNER_`.
  - A `TF_ENCRYPTION` variable, or a `TF_HTTP_*` one that is not a credential, refuses every cell that receives it, drift and unlock cells and the post-merge `warm` job on a cache miss included, because without it the cell could write state unencrypted, unlocked or to another place. A refused `warm` job leaves the post-merge run green. `CONTRACT.md` §Export policy gives the order in which to move it: deleting the variable first loses the setting, and replacing a state passphrase in place makes existing state unreadable.
  - A key in `SHIPMATE_VARS` or `SHIPMATE_SECRETS` refuses the same cells, as a reserved key did before.
- **Set a tool setting in `terramate.config.run.env` instead.** It may read a variable or secret of another name as `env.<NAME>`; `docs/setup-reference.md` shows it for a private module source. It does not configure Terramate itself (`TM_*`), and it does not reach the cell's Node actions, so a self-hosted runner sets `NODE_EXTRA_CA_CERTS` in its own environment.

This is hardening, not a boundary: whoever may set variables or secrets still supplies the values that stacks and providers read.

## [0.69.0] — 2026-12-23

Tags `5d95658`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.69.0`. The fences and the environment table do not change. Comment `shipmate plan` on each open pull request that reverts a change of its base branch; no other needs a re-plan.

### Changed — BREAKING

- **A drift sweep opens a pull request per drifted environment and writes no Issue.** Close the open drift Issues by hand; no engine code reads them. The pull request, `Drift in <env>: <n> stack(s)`, comes from the App on a `shipmate/drift/<env>/<run id>-<attempt>` branch and changes no file. Its plan covers the drifted cells, `shipmate apply <env>` on it applies the default branch again, and the App closes it once nothing is left to apply. It asks no code owner, since it changes no file (`docs/hardening.md`). See `docs/drift.md`.
- **A branch ruleset that stops the App from creating, force-pushing or deleting `shipmate/drift/**` must name it in `bypass_actors`,** a `pull_request` rule on `~ALL` included (`docs/hardening.md`). A ruleset on the default branch alone needs no change.
- **`drift.yml`'s `issues` job is now `report`.** Change a filter or alert on the old name.
- **In Slack, drift arrives through the `pulls` subscription, not `issues`:** `/github subscribe <owner>/<repo> pulls workflows`.

### Added

- **The sweep keeps an open drift pull request up to date.** It adds newly drifted stacks with a comment, points the pull request at the default branch's head when a listed stack is behind it, and plans it again when its plan is missing or more than 5 days old, or failed and this sweep planned every stack it lists. After a failure that no sweep covers whole, comment `shipmate plan` on it. An unchanged sweep writes nothing. Each drifted cell is planned a second time on the pull request.
- **A drift pull request applies only on a comment,** in an `apply_mode: auto` environment too, and `shipmate unlock <env> --evict` on it refuses while an open pull request holds one of its cells. A sweep does not report a cell another open pull request has locked; a notice names both.
- **The `report` jobs of one repository's sweeps run one at a time,** so a sweep can end later while another one reports. The job stops after 60 minutes.

### Changed

- **A plan finds the changed stacks against the live tip of the base branch,** from its merge base with the pull request's head. GitHub's event can name an older base, and a head that took a newer change from the base and reverted it then planned nothing.

### Removed

- **The App's `issues: write` permission.** No engine code uses it. An App that still holds it keeps working. Remove it in the App's settings once every repository the App serves is on this release: v0.68.0 and earlier still ask for it.

## [0.68.0] — 2026-12-23

Tags `52b08e7`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.68.0 --write-fence`. The environment table does not change, and open pull requests need no re-plan.

### Changed — BREAKING

- **The published `run-name` carries the comment's id on comment runs.** The fence's line ends `comment=${{ inputs.comment_id || github.event.comment.id }}`, so an `issue_comment` run is titled `shipmate · created pr=<n> ref= comment=<id>`, and the run its command dispatches carries the same id. A `shipmate.yml` with the earlier line keeps working; `shipmate doctor` reports it until a re-pin with `--write-fence`. A filter on the whole earlier title of a comment run stops matching.
- **`detect` refuses a file that `terramate run` calls outdated and `terramate generate` calls current:** a hand-written file named like a `generate_hcl` block that does not apply to its stack, because the block's `condition` is false or its `stack_filter` excludes the stack. A repository that holds one is refused on every pull request until the file or the block is renamed (`<n> file(s) refused by terramate run as outdated; rename them or their generate_hcl block: <files>`). In a managed stack such a file already failed every cell; in a stack that runs no cells it failed nothing, and now refuses too.

### Added

- **`hcl-check` runs `terramate run --dry-run` over the whole repository after a passing `terramate generate`.** It executes nothing and took about 0.2 s on 29 stacks. A dry run that fails for another reason passes with a notice, because `detect` has no cell variables. `disable_safeguards = ["outdated-code"]` turns the check off, as it does in the cells.

### Changed

- **The environment pre-flight's texts fit an apply and an unlock.** `this apply would bind GitHub Environment(s) that do not exist` is now `this run would bind GitHub Environment(s) that do not exist`, `refusing to apply` is `refusing to continue` (in the apply snapshot's stage refusals too), `apply-path environments verified:` is `environments verified:`, and the step is named `Verify the environments exist and carry a custom branch policy`.

### Fixed

- **A failed environments listing names its cause.** `could not list this repository's GitHub Environments, so the environment check did not run; refusing to continue: <cause>. …` The read is retried twice on a 5xx, a timeout and most connection errors. The remedy is a new command: it said to re-run the workflow, and a re-run of an apply applies nothing.

## [0.67.0] — 2026-12-22

Tags `447fc71`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.67.0`, make the table edits in the same commit, and re-plan open pull requests after it merges (Changed — BREAKING below). The fence does not change.

### Changed — BREAKING

- **`environments.<env>.region` is gone; the credentials region is `identities.<name>.aws.region`, which every identity requires.** An entry that still sets `region` is refused as a key this engine does not implement. An identity with no `aws.region`, or one that is empty, not a string or holds a brace, is refused (`identities.<name> sets no aws.region, and the credentials step requires one`, `identities.<name>.aws.region is empty`, `… must be a string, got …`, `… holds a brace; a region takes no placeholder.`). Environments that authenticate in different regions name different identities.
- **`layout: tf_vars` derives no variable.** `TF_VAR_env` and `TF_VAR_region` no longer come from the entry's key and region: set the variables that tell each environment apart in its `vars`, for example `vars: {TF_VAR_env: dev-eu, TF_VAR_region: eu-west-1}`. `detect` refuses an environment the run checks whose entry is missing or holds no non-empty `vars` (`layout: tf_vars derives no variable, so the entry of each environment the run checks must set the variables that tell it apart in vars, and <env> has …`). Under `tf_vars`, every structural validation refuses two entries whose non-empty `vars` are equal, empty values dropped (`… set the same vars, so a stack tagged with both runs twice on identical variables`).
- **`TF_VAR_env` and `TF_VAR_region` are ordinary names unless an environment's `vars` sets them.** They now reach a cell from GitHub variables, `SHIPMATE_VARS` and `SHIPMATE_SECRETS`, and a `terramate.config.run.env` assignment to them loses its read-back check. `TF_WORKSPACE` stays reserved in GitHub variables and both envelopes.
- **A cell that authenticates through an identity gets that identity's region as `AWS_REGION` and `AWS_DEFAULT_REGION`.** A provider or backend that names no region uses it, with no error: set the region on every provider and backend.
- **An open pull request planned before the re-pin refuses at apply** as a fingerprint mismatch when its cell's non-empty `TF_VAR_*` names or values change: `vars` sets different values or omits a name the old engine derived, or `TF_VAR_env` or `TF_VAR_region` now arrives from a GitHub variable or an envelope. Re-plan every open pull request. A change to `aws.region` alone is outside the fingerprint and reaches the apply with no re-plan.
- **An apply or unlock binding needs a custom deployment branch policy.** The environment pre-flight refuses a binding whose policy is not custom, after the missing-environment and no-policy refusals: `GitHub Environment(s) <names> have a deployment branch policy that is not a custom policy. …`. On a repository that protects its default branch with a ruleset only, a protected-branches policy admitted a branch no rule covers. Run `scripts/onboard`, which replaces the policy with a custom one naming the default branch, or switch the environment to selected branches naming the default branch.

### Changed

- **`role` and `region` are ordinary workload names;** `vars` stays reserved.
- **`shipmate doctor` warns on an apply or shared environment whose branch policy is not custom,** and its shared-environment branch-policy notice fires for a custom policy only. Its configuration verdict names the distinct-`vars` check it runs and the `tf_vars` coverage it leaves to `detect` and `scripts/onboard`.
- **The missing-environment remedies name the policy.** The pre-flight refusal ends `Either way, the bound environment needs a custom deployment branch policy.` Doctor's missing apply and shared environment findings say an apply or unlock is refused `before any cell binds it until it exists with a custom deployment branch policy`; the shared one said its apply ran in the auto-created environment. These findings and the no-policy warning name unlock, say `before any cell binds it` where they said `before any wave` or `before its first wave`, and add `in an apply, earlier stages may already have applied`.
- **The pre-flight steps are named for the custom policy:** `Verify the apply-path environments exist and carry a custom branch policy` and `Verify the unlock-path environment exists and carries a custom branch policy`.

### Fixed

- **`scripts/onboard` no longer fails with `KeyError: 'environments'`** on a `workspace` or `folder` table that has no `environments` key.
- **A stack-local `json.py` no longer breaks the `terramate.config.run.env` read-back check:** the check's Python child runs isolated from the stack directory.

## [0.66.0] — 2026-12-21

Tags `ae0e6d1`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.66.0`, and rename one log selector (Changed — BREAKING below). The fence does not change.

### Changed — BREAKING

- **The bare and auto apply notice is titled `apply-detect`, as the targeted one is.** It was `apply-all-detect`. Rename the title in any log filter that selects it.

### Changed

- **The apply result comment's held line names the renamed notice:** `The run log's apply-detect notice names the decision seen.`
- **Only the `draft` job re-reads a draft payload's flag.** `facts` and `detect` keep the payload's `draft=true`, and the warning `could not re-read whether pull request #<n> is still a draft ...; this step keeps the payload's draft=true` is gone; the `draft` job's log holds the re-read value. A plan run on a draft payload makes one API call fewer, two when the `draft` job reads the pull request ready.
- **The refusal for a run whose jobs are not named under the `shipmate` entry job names one cause:** `shipmate.yml` is not the published file, through another caller job or a job beside it. Its remedy: move any other job to its own workflow file, take the published file with `scripts/repin <consumer> <tag> --write-fence`, land it on the default branch, then push a commit to the pull request. It no longer names a run that predates the entry point. Its `docs/troubleshooting.md` heading and anchor follow the new text.
- **`cell-lock verify` refuses a malformed pull request number before a malformed environment.**
- **Texts about untagged stacks say "plans or applies" and "planned or applied",** not "deploys" and "deployed": the untagged-stack warnings and the plan comment's line for stack and environment pairs that lost their `env/*` tag.
- **`shipmate doctor`'s fork-trigger warning no longer names the `summary` and `release` jobs.** Its reasons: `detect` refuses a fork's head before any checkout, and the engine jobs that bind `shipmate-engine` run no consumer repository content.
- **A `pull_request_target` run is documented as running at the default branch, whatever the pull request's base.** `shipmate doctor` no longer warns on a branch policy on a plan environment, and `scripts/onboard` reports such an environment `ok` (exit 0) where it reported `differs` (exit 2). A policy that does not admit the default branch refuses every autoplan, shipmate-dispatched plan and drift cell binding the environment (`docs/troubleshooting.md` §A plan or drift cell is refused before its first step). The shared-environment branch-policy notice and both fork-trigger warnings name the default branch, and the plan-environment secret notice no longer says a plan environment takes no branch policy; the shared-environment notice no longer advises adding the branches pull requests target. The `build-matrix` refusal of a checkout that is not the planned head names the default branch and asks for a bug report, and the `pr-facts` refusal of a pull request missing a fact drops its checkout clause.
- **`shipmate doctor`'s variable-reference notice names `defer-auto`** among the jobs where a `shipmate-engine` Environment variable of the same name wins over the repository variable.
- **`CONTRACT.md` holds only what a consumer can observe and rely on:** names, inputs, comment texts, refusals and remedies, permissions and limits. Engine mechanism moved to docstrings and tests, and the docs lost text that repeated another page or described removed behaviour.

## [0.65.0] — 2026-12-19

Tags `cd10b18`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.65.0` once the previous engine's post-merge runs have drained (Changed — BREAKING below). The fence does not change.

### Changed — BREAKING

- **A merge applies nothing.** The post-merge run no longer applies the cells a merge left with an open apply check. It fails with `post-merge refused:`, naming every changed cell with no apply check and every cell whose latest apply check on the merged head is not done, starts no apply job, writes no `shipmate / gate`, and, when `detect` fails after mapping the merge to its pull request, `summary` attempts a reply on that pull request; a refusal over 4,000 characters is cut in the reply, which says so, and the `detect` step's log holds the whole text, best effort. A failed `detect` that mapped the pull request but wrote no refusal replies `the post-merge run failed; its reason is in the run's log.` A push that merged no pull request and changed a managed stack fails the same way, with no reply. Its refusal says no merged pull request was found and that a re-run retries the lookup. Apply every cell before merging (`shipmate apply`), and require `shipmate / gate` where your GitHub plan offers rulesets (`docs/branch-protection.md`). To recover, open a pull request that changes the listed stacks, comment `shipmate unlock <env> --evict` on it once it has planned where the merged pull request holds a lock, and apply it before merging (`docs/troubleshooting.md`). The post-merge route requests no `id-token` and takes no `SHIPMATE_ENCRYPTION_KEY`, and queues post-merge runs (`queue: max`) instead of dropping a pending one: up to 100 wait, and a run past that is cancelled with no report. A plan run whose `summary` reads its pull request no longer open writes no plan comment, apply check or final gate after that read, and posts no reply; a publish hold it wrote before stays. The consumer file does not change.
- **Re-pin only after the previous engine's post-merge runs have drained.** On an earlier engine the post-merge run applies the cells a merge left pending, and `shipmate unlock <env> --evict` no longer waits for such a run, so an old run still applying could overwrite what an evicting pull request applies. From the drain until the re-pin has merged, pause merges and pushes to the default branch, other than the re-pin, and re-runs of earlier runs. Right before the re-pin merges, `gh run list -w shipmate.yml -e push -s <status>` must list nothing for each of `requested`, `pending`, `queued`, `waiting` and `in_progress`. After the re-pin, never re-run a push run of `shipmate.yml` that started before it: a re-run uses the engine of its first attempt and can apply.
- **The post-merge run is named `post-merge`, not `deploy`,** since it applies nothing. Its jobs and checks are `shipmate / post-merge / …`, the skipped route check on every other run is `shipmate / post-merge`, and its concurrency group is `post-merge-main`. The engine workflow is `post-merge.yml` and its detect action and script `post-merge-detect`. The consumer `shipmate.yml` does not change. Remove `shipmate / deploy` and its jobs from any ruleset before re-pinning: the check no longer reports, so a ruleset requiring it blocks merges. Merge enforcement is `shipmate / gate`. Alerts and dashboards rename their selectors from `shipmate / deploy` to `shipmate / post-merge`. A post-merge run of the previous engine queues in `deploy-main` and does not wait for one in `post-merge-main`; the drain step above keeps the two from overlapping.

### Added

- **A private repository on GitHub Free is supported, without merge enforcement.** GitHub answers rulesets and branch protection there with HTTP 403 `Upgrade to GitHub Pro or make this repository public to enable this feature.` On exactly that answer `scripts/onboard` prints `unavailable gate ruleset`, creates no ruleset, leaves the approving-review and `CODEOWNERS` items out of its checklist and runs its remaining steps, where it stopped with exit 1 before; `shipmate doctor` reports one notice that merge enforcement is unavailable on this plan, in place of two `could not verify` warnings, and, when the rules read fails any other way, logs the `message`, `status` and `documentation_url` of GitHub's answer only if that answer is a body of valid UTF-8 of at most 4,096 bytes that is a JSON object holding at least one of them. Every other 403 or 404 behaves as before. On that plan every writer is trusted with the App key and each environment's apply privileges (`docs/hardening.md` §Plan prerequisites).
- **`scripts/register-app` registers the App under a personal account** when `--repo` names one. It reads the owner's account type before opening the browser, for an organization too, and refuses a type the manifest flow does not support. After the conversion it refuses an App whose owner is not the `--repo` owner, compared case-insensitively, or whose answer names no owner, before writing the key or `SHIPMATE_APP_ID`. `scripts/onboard`'s App-installation item links a personal account's installations page.

### Changed

- **`shipmate unlock <env> --evict` no longer waits for a merged holder's post-merge run,** which applies nothing. It still refuses while a holder's `apply` or `auto` run, or an unparseable dispatch run, is live. The lock refusal, the `🔒 locked by` remedy and the plan comment's eviction lines now name "apply and auto runs".
- **An apply run whose pull request merged while it ran writes its own apply checks as on an open pull request:** its first-attempt failure and not-run writes proceed under the existing completion rules instead of being skipped. A re-run still writes only its successes and held checks.
- **Texts that named the merge deploy no longer do,** among them the state-not-saved refusal, the closed pull request plan refusal, the stacked-holder line and the `shipmate unlock` state-lock summary.
- **The post-merge run's refusal for a merge listing with no base repository now names a recovery pull request:** open a new pull request that changes the stacks the merge changed and apply it before merging it, instead of applying them by hand.
- **Texts name the post-merge run by its name:** the `replan` warning when `detect` supplied no readable `push` output, the `doctor` `max_parallel` notice, and two troubleshooting sections and their anchors (`The post-merge run's summary failed releasing cell locks`, `A snapshot or post-merge detect refused the check-run listing`). The apply-run re-run notice reads "of an apply run" instead of "of a pre-merge apply", and the `doctor` notice on an environment with no approval rules reads "so applies to it wait for no reviewer or timer" instead of "so pre-merge applies to it are unreviewed".
- **The docs state apply before merge as the model.** `docs/concepts.md` §Apply before merge has the flow, what a merge the gate did not hold and a direct push to the default branch leave, and the flows shipmate does not support: applying after the merge, a branch per environment, an environment per pull request, and promoting a tag or release. The docs state that a required gate holds a merge only where the GitHub plan offers rulesets, and `docs/getting-started.md` needs a `v0.65.0` or later checkout for `scripts/onboard`.

## [0.64.0] — 2026-12-14

Tags `5d74795`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.64.0 --write-fence`: the fence changes (Changed — BREAKING below). Run `scripts/onboard` again for what it now sets (Added below). On a public repository it creates the event policy only once the new fence is on the default branch, so run it after the re-pin merges.

### Changed — BREAKING

- **The published `shipmate.yml` fence titles every run on one line and declares the optional dispatch inputs as `{}`.** Every run is titled `shipmate · <word> pr=<pr> ref=<ref> comment=<comment>`: dispatched runs keep their titles, and any other run's word is GitHub's event action or name, such as `synchronize`, `edited`, `closed`, `created` or `push`, in place of `plan`, `edit`, `release`, `comment` and `deploy`. `environment`, `ref`, `pr_number` and `comment_id` carry no `description`, `required` or `default`, so the Actions tab's "Run workflow" form shows them without descriptions, and the fence keeps four comment lines besides the pin's. `shipmate doctor` compares the `run-name` as one string, so it now reports spacing it accepted before (`CONTRACT.md` §Check names, `docs/getting-started.md` §The workflow file, `docs/troubleshooting.md` §shipmate doctor). Re-pin with `python <engine>/scripts/repin <consumer> <tag> --write-fence`, which overwrites `shipmate.yml` with the fence; review the Git diff, restore any local edit it replaced, such as a `runs_on` label or a secret mapping, and commit the result as one pull request that changes no stack. A file whose push trigger is not one plain branch gets the new pins but not the fence: reconcile it by hand from the diff the script prints.

### Added

- **`scripts/onboard` sets the encryption key, the `.gitignore` patterns and the event policy.** When complete reads find `SHIPMATE_ENCRYPTION_KEY` in no repository variable and no repository, organization or environment secret, it sets a random one as a repository secret (it reads repository variables only, not organization or environment variables); that key has no copy, so set your own first to keep one. A key held on environments only is a `todo`, and a read that fails or lists an incomplete set is `cannot check`; neither sets a key. It appends each pattern of `docs/setup-reference.md` §Working-tree files that `.gitignore` lacks, creating the file when absent; a `.gitignore` holding any `!` line gets nothing appended and a `todo` listing the missing patterns. On a public repository it creates `Allow shipmate events` once, with no retry, and reports `created` after reading it back, only when validated reads show no policy restricting `shipmate.yml`'s events and no policy named `Allow shipmate events`, and once the default branch holds `shipmate.yml` equal to the fence, pins aside; while that copy is absent, different or read but not decodable it prints a `todo` line with the manual step instead, and a 403 on that read stops the run with exit 1, as before. A matching policy that allows every event is `ok`; a matching policy that lacks an event stays the checklist `todo` row; a refused or timed-out create, a read-back that fails or differs, and a policy list or policy that cannot be judged, including an `enforcement` other than `active` or `disabled`, are `cannot check`; all of these exit 0. A `SHIPMATE_ENCRYPTION_KEY` repository variable, a symlinked or non-regular `.gitignore` and, when no policy matches, a listed policy named `Allow shipmate events` are `differs` lines, exit 2 (`docs/troubleshooting.md` §What `scripts/onboard` reports).

### Changed

- **`docs/getting-started.md` is one page from a Terramate repository to its first applied pull request.** The settings behind each step are in the new `docs/setup-reference.md`; `scripts/onboard` and the `verify-app-key` action name the section that now holds each topic.

## [0.63.1] — 2026-12-13

Tags `cb285e5`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.63.1`; the fence is v0.63.0's. A `shipmate.yml` still on the v0.62.0 fence, whose `pull_request_target` types lack `edited`, runs as under 0.63.0: a base-branch change does not re-plan it and `shipmate doctor` reports it. The docs no longer describe a remedy for it; re-pin it with `--write-fence`.

### Fixed

- **A moved head's re-plan reads a live autoplan run again before it blocks, and three refusals name their cause.** `replan` reads a live run whose route is not listed yet up to 5 times, 5 s apart, as the auto-apply readers do, so a title-edit run listed before its route no longer leaves the live head unplanned. A later stage's snapshot refusal shows in the apply result comment's error fence on a one-lane run, and on a run of several lanes when no lane that finishes later ends without a refusal. The merge deploy's refusal of a `commits/<sha>/pulls` object entry with no base repository names the entry and says to apply the merge by hand instead of re-running. `verify-environments` says no environment could be checked for a malformed stage map (`CONTRACT.md` §Plan comment, §`apply_mode: auto`, §Apply result comment; `docs/troubleshooting.md` §`could not read which pull request merged <sha>: ...`).
- **A retargeted commanded plan says why it posted nothing, and plan `detect` names more causes.** A `shipmate plan` that finds the pull request on another base branch replies that a new plan appears when the base change's own run re-plans it, and to comment `shipmate plan` if none appears. The docs describe a `shipmate.yml` whose `pull_request_target` types lack `edited` only as `shipmate doctor`'s finding. A pull-request read that fails in `detect` alone puts its cause in `shipmate / gate`, and `detect` refuses a plan whose cell list is over 120,000 bytes with `the plan's <n> cells make a cell list of <m> bytes (> 120000), ...; split the change across pull requests.` (`CONTRACT.md` §Outcome reply, §Fan-out).
- **A cell's `save` whose check read answers no check object hands the check to its stage's `complete` instead of failing, and a `complete` that repairs cells' checks reports them in at most two notices.** The `save` succeeds and sets `unwritten`, as for a check write that fails, so its lane's later stages run (`CONTRACT.md` §Apply check lifecycle). A repairing `complete` prints one notice naming the checks it left as they are and one naming those whose write failed but may already be written, each only when it names a check, instead of one notice per check. An invalid `repair` input of `actions/apply-complete` refuses with `the repair input must be true or false`, without the value.
- **Every apply cell runs the pre-apply check, whatever pull request number reaches it.** A cell outside a merge deploy that received an empty pull request number skipped the check and applied with no lock, pull request, base tip or plan record check; it now refuses at `Pre-apply check` with `SHIPMATE_PR_NUMBER must be a pull request number (got: '')`, and `apply-cell` refuses a skipped check. The published routes never send an empty number outside a merge deploy.
- **Three deadlines no longer spend the time of the step after them.** `shipmate doctor` starts no cell-summary download with less than 5 s of its 600 s budget left and names that run in its budget warning. An `auto` dispatch that timed out looks for no run and posts the `🔴 failed:` "auto apply may have started" reply, instead of reading another dispatch's run, created since five seconds before its first attempt, as its own. After an acquisition's writes succeed, its close check leaves the last 100 s of the cleanup to its delete attempts, so a slow pull request read no longer spends the time the deletes of the locks it created need (`CONTRACT.md` §Comment-ops, §Cell locks). A close check slower than its share, as little as 20 s, refuses the acquisition: delete attempts run for the locks it created, those it re-entered are kept, and the apply does not run.
- **`shipmate doctor`'s `shipmate.yml` fence finding names the keys that differ.** It lists up to six dot-joined key paths added, removed or changed against the published fence, such as `jobs.shipmate.permissions.checks`, and how many more, instead of text-diff lines that could show comment, quoting or key-order changes the comparison ignores. A `name: shipmate` on the `shipmate` job is accepted and no longer reported (`CONTRACT.md` §Post-plan topology, `docs/troubleshooting.md` §shipmate doctor).

## [0.63.0] — 2026-12-13

Tags `e476f01`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.63.0 --write-fence`, after reading the diff it prints: the fence gains the `pull_request_target` type `edited` and the `run-name` clause `edit`, and `shipmate doctor` reports a file without them. A file that keeps the v0.62.0 fence still runs; a base-branch change then does not re-plan. After the re-pin, an apply refuses a plan recorded before it (`its plan records no base branch; push a commit to re-plan`): push a commit to each open pull request to re-plan it. The merge deploy reads no record base, so merging such a pull request is unaffected.

### Changed

- **Every stage's `entry` job runs on the `runs_on` runner, not only one that acquires a one-lane run's locks.** `entry` sits on the critical path between stages, where the `ubuntu-slim` image's pickup and run time varied from 11 to 67 s per `entry`; on a private repository each stage's `entry` now bills at the `runs_on` runner's rate instead of `ubuntu-slim`'s (`CONTRACT.md` §Runner prerequisites, `docs/aws.md` §Runner choice).
- **Apply steps read each level's env projection, and the lock handoff, the apply-check snapshot, the unlock queue and the drift tree list each have a ceiling.** A lane's env-level refuses at detect past 128,000 bytes of its projection, each cell cut to stack, environment, plan run, plan digest and environment binding, instead of its full stage map, so one large level holds more cells than before. Detect's 500,000-character output cap counts the full rows and the projections together, and the projections add about 46% of a level's full rows, so a run of several levels near that cap reaches it sooner. Detect refuses an apply run whose lock handoff is over 120,000 bytes; the step taking a stage's apply-check snapshot refuses, and no cell of the stage applies, when the snapshot is; `shipmate unlock` probes no cell when its queue is. A drift sweep whose tree list is over 120,000 bytes no longer fails its `issues` job: it updates Issues, closes no Issue of a removed cell, and warns (`CONTRACT.md` §Fan-out, `docs/drift.md`).
- **The published `shipmate.yml` fence lists the `pull_request_target` type `edited`, and a base-branch change re-plans the pull request.** Its run holds `shipmate / gate` with a publish hold (`plan.yml`'s new `retarget` job, which holds the App key) before anything plans, cancels the plan run in flight, and plans the head against the new base. A title or body edit runs no job and is titled `shipmate · edit`. A plan run that finds the base branch changed under it writes no comment, apply check or gate (`upsert` result `retargeted`). `shipmate doctor` reports a fence without `edited` (`CONTRACT.md` §Post-plan topology, `docs/troubleshooting.md` §shipmate doctor).
- **Each apply check's plan record carries its base branch, and an apply refuses a plan made against another base or recording none.** `detect` refuses with `apply refused: <stack> / <env>: planned against a base branch other than <base>; push a commit to re-plan` or `...: its plan records no base branch; push a commit to re-plan`, and a wave cell with the same texts after `apply aborted for`. The merge deploy reads no record base (`CONTRACT.md` §`apply_mode: auto`, Plan base).
- **Every REST call the engine makes sends `X-GitHub-Api-Version: 2026-03-10`, and the merge deploy reads a pull request's merge commit through GraphQL.** The header goes on each `gh api` REST call of the engine's scripts and action steps; gh subcommands other than `gh api`, such as `gh issue`, `gh label`, `gh repo view`, `gh run download`, `gh secret` and `gh variable`, keep gh's own default version. The merge deploy and `shipmate unlock <env> --evict` read a pull request's merge commit through GraphQL `mergeCommit`. A merge whose `commits/<sha>/pulls` lists only other pull requests is looked up among the 100 most recently updated merged pull requests into the branch before it deploys as a push, and a merge commit two pull requests record refuses with `<sha> is the merge commit of more than one pull request (#<a>, #<b>)` (`docs/troubleshooting.md` §`could not map <sha> to the pull request that merged it ...`, §`<sha> is the merge commit of more than one pull request ...`, §`could not read which pull request merged <sha>: ...`).

### Fixed

- **Every `gh` call the engine's Python scripts make ends within a timeout.** A call is killed after 120 s (900 s for a paginated read, 480 s for an artifact download: `state-save`'s state archive, whose retries share the 480 s, so a download that stalls to its timeout gets no retry, and `shipmate doctor`'s cell summaries, all of which share 600 s) and fails with `gh did not answer within <n> s: <command>`. Every call the engine retries, writes included (the gate status, check run updates, lock holder objects, run cancels), retries a timeout as a transient failure. The `gh` calls in action shell steps are not bounded this way (`docs/troubleshooting.md` §`gh did not answer within <n> s`).
- **A dispatch that timed out is never sent again.** The engine lists `shipmate.yml`'s runs at once: a listed run of the command gets the `⚪` notice, and none gets the `🔴 failed:` reply saying a run may have started, so one command no longer starts two runs (`CONTRACT.md` §Comment-ops).
- **Every cell lock phase is bounded.** An acquisition's reads end within 180 s, its writes within 300 s after that and its cleanup and close check within 120 s more; a release's and an eviction's deletes end within 300 s. No send starts, and no wait ends, in a write phase's last 60 s, which stay for the read-back after the last send, and each read-back ends within 60 s. An acquisition's cleanup names a create whose refs were not read back `may still be held` in its log, as its `refusal` already did (`CONTRACT.md` §Cell locks).
- **The lock release, eviction, pre-apply check, re-entry fence, gate refresh, deploy `detect` and apply-check snapshots refuse a short or unattributed check listing.** The merge and close release, the merge deploy's lock release, `--evict`, the pre-apply check, the acquisition's re-entry fence, the gate refresh, the merge deploy's `detect` and the `lock`, `entry` and `complete` snapshots list only the App's check runs, counted, up to 50 pages, and refuse with `the check-run listing on <sha> is incomplete` or `the check-run listing on <sha> holds a row that is not the shipmate App's or has no valid id, name, status or conclusion` instead of reading a missing pending check as done; a release or eviction refuses before any delete and keeps every lock, and a snapshot step fails with `could not list the check runs on <sha>; the step log names the cause`. Past 50 pages on a merged head every re-run of the deploy refuses: a new pull request that changes those stacks evicts the merged pull request's locks and applies them (`docs/troubleshooting.md` §A snapshot or deploy `detect` refused the check-run listing). A merged head that is not a commit SHA refuses as an unreadable pull request state.
- **A merge deploy greens `shipmate / gate` only when every apply check its `detect` bound is done.** `detect` outputs the ids of the apply checks its stages' snapshots bind, and the deploy's `summary` reads each by id on the merged head, again once 3 s later, and writes `success` (`all <n> bound apply check(s) done`, or `nothing pending to apply` when none is bound) only when each is completed `success` or `neutral`, where it used to write `success` from the job results alone. It writes `failure` with `deploy gate got no waves result; see the run`, `deploy incomplete: its waves ended <result>; see the run`, `deploy gate got no readable apply check ids from detect; see the run`, `deploy applied nothing: its waves were skipped with <n> apply check(s) bound; see the run`, `deploy incomplete: <n> of <count> bound apply checks not done; see the run` or `deploy gate could not read the apply checks; see the run` (`CONTRACT.md` §Check names, `docs/troubleshooting.md` §A deploy wrote its gate `failure`).
- **The jobs that write cell locks stop at `timeout-minutes`.** `lock`, an acquiring stage `entry`, `release` and comment-ops `ops` stop at 30 minutes. The merge deploy's `summary` sets `timeout-minutes: 15`, which states its `ubuntu-slim` runner's own 15-minute cap explicitly (`docs/troubleshooting.md` §A lock job timed out).
- **An auto apply refused by a newer `shipmate plan` run names a remedy for a run that published no plan.** The refusal at `detect` and at a wave's cell reads ``review its plan if it published one, then comment `shipmate apply`; if it published none, comment `shipmate plan` ``, after `wait for it to finish` for a live run, instead of telling the reader to review a plan that may not exist (`CONTRACT.md` §`apply_mode: auto`, `docs/troubleshooting.md`).
- **The held plan comment names a branch conflict.** When the behind report names a conflict, the held comment shows ``⏪ the branch conflicts with <base> (update the branch from <base>)`` once, under the hold reason, so a `detect` failure on a conflicting branch also names the update (`CONTRACT.md` §Plan comment).
- **A plan run whose `detect` did not succeed publishes no apply check, not even for a behind cell.** Its gate is `detect`'s `failure`. When the behind report lists a cell the reader accepts, the summary still writes its publish hold (a failed `detect` with no such cell writes none, as before), so a summary that fails before its final gate write leaves the gate `failure`, not an earlier green (`CONTRACT.md` §Plan comment, `docs/branch-protection.md`).
- **A plan summary that reported no cell count or pending flag holds the gate.** The gate reads `failure`, "the cell summaries were not counted, so this run's evidence is unknown; re-plan before merging". It is a defensive hold: the gate step runs only after the step that writes the count and the flag succeeded, so it shows only if that step ends without them. A missing count used to end the gate step before it wrote any gate, since GitHub delivers a missing step output as an empty string, which is not an integer; a missing pending flag read as nothing pending (`CONTRACT.md` §Plan comment, `docs/branch-protection.md`).
- **The behind report reader refuses shapes `build-matrix` never emits.** A report whose tip equals its merge base, that lists a stack and environment twice, or whose cell lists fewer than three base commits with a count of more is not reported: the gate holds with "the behind cells were not reported, so this run's evidence is unknown; re-plan before merging" (`CONTRACT.md` §Plan comment, `docs/troubleshooting.md` §A cell is behind the base).
- **A title or body edit of a pull request is not read as the head's newest autoplan.** Its run routes to no plan, so the auto apply and its dispatch decision pass over it instead of refusing because a newer autoplan exists (`CONTRACT.md` §`apply_mode: auto`).
- **The merge deploy refuses a cell whose merged configuration differs from its reviewed head.** When the base changed a stack after the pull request's plan and the merge took that change, the deploy refuses with `deploy aborted: <stack> / <env>: the merged configuration differs from the reviewed head <sha> (the base changed this stack).` and names the new pull request that plans it afresh, instead of applying a plan of another configuration (`CONTRACT.md` §`apply_mode: auto`, Merged configuration, `docs/troubleshooting.md`).
- **A `save` job that could not write its cell's apply check no longer stops its lane.** It logs `failed to write apply check <id>` and succeeds, so the lane's later stages run, and the stage's `complete` job then writes only the stage's checks still `in_progress` under the run, going on past a failed write and failing at the end. A consumer secret or `::add-mask::` value that `shipmate-check-write-failed` contains, a short one such as `check` included, hides that from `complete`, since GitHub skips a job output that contains a secret's value and logs `Skip output 'unwritten' since it may contain secret`, and leaves the cell's check `in_progress`: change that value so `shipmate-check-write-failed` does not contain it (`CONTRACT.md` §Apply check lifecycle, `docs/troubleshooting.md` §An apply check never completes after a successful apply).

## [0.62.0] — 2026-12-08

Tags `c3f40eb`.

Before the re-pin, merge or close every pull request that holds an `apply / <env> / <stack>` check, and finish every deploy: re-run a failed or cancelled deploy, and recover one that refuses on every re-run as its refusal says. This release reads no check of that name, so a cell left unapplied at the re-pin stays unapplied. Do not reopen a pull request closed before the re-pin; open a new one. Re-pin with `python <engine>/scripts/repin <consumer> v0.62.0 --write-fence` in a pull request that changes no stack, merged while no `shipmate.yml` run is queued, waiting or in progress. The published `shipmate.yml` fence is replaced: `--write-fence` overwrites every local edit, so set a custom `runs_on` label again in the same commit. Do not re-run any run created before the re-pin: a re-run executes the engine commit it was created with, whose readers cannot read the runs created after it. Then push a commit to every open pull request to re-plan it: a commented `shipmate plan` does not replace a pull request's autoplan run, which the auto apply and its decision read. Update any ruleset, alert or dashboard that names an engine job check or an App apply check: the entries under Changed — BREAKING rename every one.

### Changed — BREAKING

- **The consumer's `shipmate.yml` is one job, `shipmate`, calling engine `entry.yml`.** `entry.yml` routes each event to the engine workflow for it through its jobs `plan`, `release`, `comment`, `deploy`, `apply`, `auto` and `unlock`, each with its own `if:`, permissions and only the secrets its callee declares; `plan`, `release` and `deploy` also carry their concurrency groups. The `shipmate` job grants the union of what every engine job requests, passes the three engine secrets and `runs_on`, and carries no `name:` (`docs/getting-started.md` §The workflow file, `CONTRACT.md` §Post-plan topology).
- **Every engine job `shipmate.yml` runs, and every plan job check, gains the `shipmate / ` segment.** Plan cells read `shipmate / plan / <env> / <stack>`, the plan jobs `shipmate / plan / detect`, `shipmate / plan / summary` and the rest, and the other paths `shipmate / deploy / ...`, `shipmate / apply / run / ...`, `shipmate / auto / run / ...` and `shipmate / comment / ops`. A route the event does not select shows as a skipped `shipmate / <route>` check. The App checks `shipmate / apply run` and `shipmate / plan run` and the `shipmate / gate` status keep their names, and a drift sweep's jobs keep theirs, such as `sweep / detect` (`CONTRACT.md` §Check names).
- **App apply checks are named `shipmate / apply / <env> / <stack>`.** A check named `apply / <env> / <stack>` is not read (`CONTRACT.md` §Check names).
- **A run that lists any job outside `shipmate / `, such as one created before the re-pin or by a caller whose job is not `shipmate`, stops the readers below that decide from its jobs.** An `auto` apply's `detect` and cells refuse; the plan run's auto apply decision and a ready-for-review run's `defer-auto` job dispatch no auto apply, its `defer` job plans the head itself, and the plan summary's check of a moved head dispatches no plan. Each names `` the run's jobs are not named under the `shipmate` entry job: it predates the entry point or its caller is not the published one; push a commit to re-plan; if a run created after the re-pin is refused too, `shipmate.yml` is not the published file: take it with `scripts/repin <consumer> <tag> --write-fence` and push `` in its message rather than read a missing job as "did not plan" (`docs/troubleshooting.md`).

### Changed

- **A plan run's `detect` starts beside `facts` and reads the pull request itself.** `detect` refuses a fork's head before its checkout; when `detect` succeeds, `plan` and `summary` publish only when `detect` and `facts` name one head and base branch (a failed `detect` publishes its red gate without that check), and a dispatched plan whose head moved, or whose pull request was retargeted, between the two reads plans nothing, writes no gate, logs both heads and base branches in `shipmate / plan / gate-hold`, ends its `shipmate / plan run` check `failure` (a `progress` that finds `summary` already skipped creates none, and one that `summary` skips while it creates the check ends it `neutral`) and replies with the ended text. On a payload that says draft, the new `ubuntu-slim` job `shipmate / plan / draft` re-reads the draft flag that `detect` and `summary` follow; a failed read writes `shipmate / gate` `failure` ("detect failed: could not re-read whether the pull request is a draft; push again or comment shipmate plan") instead of skipping as a draft. A ready-for-review run whose head repository is not this repository skips `defer` (`CONTRACT.md` §Post-plan topology, `docs/aws.md` §Runner choice).
- **A one-lane apply run acquires its cell locks in its first stage's `entry`, with no `lock` job.** A run whose stages form one lane skips `apply-run.yml`'s `lock` job; the `entry` of its first stage checks the lock handoff from `detect` and `review` and acquires in its step `Acquire the cell locks`, on the run's first attempt only, on the `runs_on` runner. A run of more than one lane keeps the `lock` job. The refusal texts and the apply result comment's fence are unchanged; on a one-lane run a lock refusal fails `.../waves / lane 0 of 1 / L<i>-W<w> / entry` instead of `lock`, and a lock handoff that does not arrive or does not list as many distinct cells as the run's stages hold refuses there (`CONTRACT.md` §Cell locks, `docs/troubleshooting.md`).
- **A one-cell apply run posts its result comment from the cell's `save` job,** without waiting for `waves` to resolve and `summary` to start. On the run's first attempt, once the cell applied and `save` completed its App apply check, `save` posts when that check reads completed `success`, the cell's summary reads `applied` and `detect`'s report reads complete. `summary` then skips its post, still refreshes the gate and ends the `shipmate / apply run` check. Any miss, every run of more cells and a failed cell leave the post to `summary`; a re-run attempt's `save` never posts, and whether its `summary` posts follows the re-run rules of `CONTRACT.md` §Comment-ops and §Apply result comment. The post can keep `save`, and the run's concurrency groups, up to about 5 minutes longer. Whenever `save`'s `posted` output does not reach `summary` after its post landed, `summary` posts a second comment: for example after a lost runner, after the post step stopped at its 3-minute timeout, or after a post that GitHub accepted but whose response was lost. After a lost runner, on a run with no other waiting cell, that comment reads `🔴 failed, 1 applied` beside `save`'s 🟢 one, while the cell's apply check stays `success`; `summary`'s verdict also reflects the failed workflow result and any waiting cells. When the comment posted and `summary` did not end `success`, for example cancelled at a full gate-writer queue, `apply.yml`'s `outcome` posts no reply and ends the `shipmate / apply run` check (`CONTRACT.md` §Apply result comment, §Apply run check).
- **`shipmate doctor` compares `shipmate.yml` whole with the published fence.** While every engine ref in the file is the engine commit doctor runs from, a difference from the fence that commit publishes, rendered for the default branch and compared parsed, warns and quotes up to six changed lines; the `shipmate` job's `uses:` and a non-empty `runs_on` are left out. A file pinned at another commit, such as on a re-pin pull request or at `@main`, gets a NOTICE instead. Doctor warns when the file is not one `shipmate` job calling `entry.yml`, and when the engine pins of the repository's workflow files name more than one commit. The per-job routing, `auto` `with:`, `unlock` grant, plan job name and plan `concurrency` checks are removed: `entry.yml` holds what they checked (`docs/troubleshooting.md`).
- **`apply.yml` no longer cross-checks `auto` against the dispatched verb; `entry.yml` routes both.** The three refusals naming `auto: true` or a verb other than `apply` are removed. A run without `auto` that carries no `comment_id` refuses on any event: ``apply refused: this apply carries no comment_id, so no comment can be claimed for it; comment 'shipmate apply' on the pull request instead``.

### Fixed

- **A gate refresh refuses over an incomplete check-run listing.** `gate-status refresh` lists only the head's check runs the shipmate App created (`app_id`), counted, up to 50 pages, and reads a listing whose count changed between pages, or that repeated a row, up to two more times. It exits 1 with `the check-run listing on <sha> is incomplete` and leaves `shipmate / gate` as it is when the listing is still short of its `total_count` (`<listing> advertised [<counts>] entries and returned <n>`), runs past 50 pages, repeats a row on every read (`<listing> lists a row twice`), or lists a row with no id (`<listing> lists a row with no id`), where a listing that omitted an open apply check could green the gate. Re-run the job; past 50 pages a re-run refuses again on the same head, so push a commit to plan a new head (`docs/troubleshooting.md` §`could not refresh the gate of <sha>`).
- **A dispatched plan's `shipmate / plan run` check ends when its summary was cancelled before a runner took it.** `shipmate / plan / progress` reads a `shipmate / plan / summary` listed `queued` or `waiting` with a conclusion and no runner as ended: it creates no check, or completes the one it created `failure` (`CONTRACT.md` §Plan run check).
- **A check created while the summary's finish ran is completed, best effort.** When `shipmate / plan / progress` reads the summary `in_progress` with its `End the plan run check` step not yet listed or not yet completed, whatever its earlier steps read, it reads the jobs once more 2 s later, so a finish that ran before the check existed and is listed by then no longer leaves it `in_progress`. It is one delayed re-read, not a guarantee: when the jobs API lists the finish later, the check can stay open until a later dispatched plan of the head sweeps it.
- **The plan run check says when the run wrote no plan comment.** A run whose summary succeeded without writing its plan comment (a failed held write, or a cancelled plan job) ends the check with ``The plan run ended. Its plan comment could not be written; `shipmate / gate` on the head commit carries its result.``, and a check completed after its summary ended reads `The plan run ended before this check was created; its run page has the result.` (`CONTRACT.md` §Plan run check).

## [0.61.1] — 2026-12-06

Tags `cb54e35`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.61.1` in a pull request that changes no stack; the published `shipmate.yml` fence is unchanged. Correction to 0.61.0: a re-run of failed jobs can also create the plan run check when it runs `plan / progress` again.

### Changed

- **The engine's AWS credentials step moves to `aws-actions/configure-aws-credentials` v6.3.2** in the plan, apply, drift and unlock cells (bug fixes only). The `docs/hardening.md` allowed-actions pattern `aws-actions/configure-aws-credentials@*` already covers it.

### Fixed

- **The plan comment names each base commit behind the base once.** A report of changed behind cells reads ``⏪ <n> cell(s) are not planned: a plan of this branch would leave out changes from <base> that affect them. Update the branch from <base>.``, then one line per listed base commit, ``⏪ `<sha>` <subject> changed <cells> since this branch left <base>.``, then ``⏪ Further base commits changed <cell> (<m>), ... and <cell> (<m>).`` when a cell has more base commits than it lists, and ``⏪ Merging <base> into this branch marks <cells> as changed (base commits `<since7>..<tip7>`).`` for cells with no base commit under their own files. Near the 65,536-character comment cap, the first of these lines that does not fit is left out with every behind line after it, with one warning. The queued apply check of a behind cell no longer says a plan of the branch would revert the change: ``... changed it since this branch left <base>. A plan of this branch would leave out changes from <base> that affect it. Update the branch from <base>.`` (`CONTRACT.md` §Plan comment, §Apply check lifecycle, `docs/troubleshooting.md`).
- **A behind cell's commit subject is cut at a word boundary, not mid-word.** A subject over 120 characters keeps its first 120 characters up to the last whitespace and ends `…`; one of at most 120 characters shows whole (`CONTRACT.md` §Plan comment). About 191 behind cells fit under the 100 KiB limit on build-matrix's `behind` output when each lists three distinct base commits with 120-character subjects of letters and spaces and has a 30-character stack path and a 10-character environment name; a larger serialized report (longer names, longer subjects up to the cut) fits fewer cells, and cells sharing base commits fit far more (`docs/troubleshooting.md`).
- **A lock refusal names each cell lock a failed acquisition left, and the remedy.** When the `lock` job's cleanup or close check cannot release a lock, or a create may still land, the apply result comment's fence reads ``<first error>; <n> cell lock(s) left: <ref> of `<env>` / `<stack>`, ...; pull request #<pr> holds each cell lock left: its next apply re-enters it while the pull request is open; CONTRACT.md §Cell locks states when its merge or close releases it``, a lock that may still land followed by `(may still be held)`. Past 4,000 characters it lists whole locks, then `and <k> more; the run log names every one`; a first lock too long to list whole is its ref alone. The verdict reads `failed` when the refusal names a lock left; a collision whose cleanup adds no error still reads `refused`. The run log carries the same remedy sentence (`CONTRACT.md` §Cell locks, §Apply result comment, `docs/troubleshooting.md`).
- **The lock job's close check keeps a merged pull request's lock on a pending cell.** When the pull request merged while `lock` acquired, the check sends deletes for the locks this run created and each re-entered lock whose `apply / <env> / <stack>` check is not pending on the merged head, and keeps the rest, as the merge release does: `; <ref>, ... kept: their apply check is pending on the merged head`. When those checks cannot be read it keeps every re-entered lock: `; the merged head's apply checks could not be read; the locks it re-entered are kept`. lock-acquire's App token gains `checks: read`, which the App already holds (`CONTRACT.md` §Cell locks).

## [0.61.0] — 2026-12-03

Tags `aebfda5`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.61.0` in a pull request that changes no stack; the published `shipmate.yml` fence is unchanged. Merge the re-pin only after the lock drain under Changed — BREAKING, checked again right before the merge. Correction to 0.59.0: a `SHIPMATE_APP_PRIVATE_KEY` on an environment makes the `apply` job refuse in each cell whose apply job binds that environment, in a pull request's apply and a merge deploy alike; a repository- or organization-scoped key reaches every apply cell, so every `apply` job refuses.

### Changed — BREAKING

- **A cell lock commit records its whole acquisition.** Its message is `{"pr": <number>, "acquisition": "<run id>.<run attempt>", "cells": [{"env": "<env>", "stack": "<stack>"}, ...]}`, listing every cell the apply run locked, and every ref of that acquisition targets it. A lock written by an earlier release reads as an unknown holder, which only `shipmate unlock <env> --evict` releases, and only on a pending cell that is not behind. Upgrade when `git ls-remote origin 'refs/shipmate/locks/*'` lists nothing. Merge or close the pull requests holding the listed locks and let each deploy apply all its cells. A lock that stays listed (its deploy refuses, or a close released nothing): once its cell is applied or abandoned, delete the ref by hand (`git push origin :<ref>`) before the re-pin.

### Added

- **A dispatched plan run shows on the pull request head as the App check `shipmate / plan run`.** A `shipmate plan` run, or a plan run shipmate dispatches itself, of a branch in this repository creates it `in_progress`, titled `Plan running`, while it plans. When `plan / summary` succeeds, its last step completes the check after the plan comment and the gate: `neutral` titled `Plan superseded` when the run was superseded, `failure` when it held the gate or its plan job was cancelled, `success` when it wrote its final gate, else `neutral`. When `plan / summary` fails or is cancelled while the run goes on, `plan / gate-hold` completes it `failure`. A check a cancelled run left `in_progress` is completed by the next dispatched plan run of the same head, a full re-run's included; a re-run of failed jobs completes its run's check when it is still open. The check is display only and not a required check, and no job waits for it (`CONTRACT.md` §Plan run check, `docs/troubleshooting.md` §`shipmate / plan run` stays in progress). Check names on the head: `shipmate / plan run` is new beside `plan / <env> / <stack>`, `apply / <env> / <stack>`, `shipmate / apply run` and the `shipmate / gate` status. Engine `plan.yml` gains the job `progress`, whose `plan / progress` check stays on the dispatch ref and is not mirrored onto the head; an autoplan lists it `skipped`. On `repo-example-stacks`, a commented `shipmate plan` took 126, 183 and 127 s from comment to plan comment for one cell (116, 126 and 128 s without the check) and 102, 95 and 98 s with no cell (93, 86 and 106 s without); the run ended within 1 s of the plan comment both ways.

### Changed

- **A plan comment states a branch conflict once.** When a plan has changed cells and the merge of the base conflicts, the verdict reads `⏪ nothing planned: the branch conflicts with <base> (update the branch from <base>)` and the comment lists no line per behind cell and no count line. Each cell's queued apply check still names the conflict. A plan with no changed cell never merges the base, so it has no behind cell and its verdict is `⚪ nothing planned`; whether an autoplan writes that comment is unchanged.

### Fixed

- **An apply cell retries its reviewed-plan download, and says the plan is missing or expired only when gh reports the artifact absent.** `Download reviewed plan artifact (fail-safe if missing)` retries `HTTP 429`, an `HTTP 403` whose status line says `API rate limit exceeded`, `API rate limit already exceeded` or `exceeded a secondary rate limit`, an HTTP 5xx, and an error with no HTTP status that the engine's transient patterns match (for example `Something went wrong`, a network timeout or a dropped connection) for up to 8 minutes from the first attempt, and refuses at once on any other 4xx. An attempt with more than 4 minutes left stops 2 minutes before the deadline, so a stalled first download is retried once with `timed out after <n> s`. On a GitHub Enterprise Server host, gh gets the job token as `GH_ENTERPRISE_TOKEN` and the host as `GH_HOST`. Any failure it does not report absent refuses with `the reviewed plan artifact '<artifact>' of plan run <run> could not be downloaded after <n> attempt(s): <gh text>. The reviewed plan is kept: <remedy>.`, whose remedy names the path that started the apply: `re-run the deploy` in a merge deploy, ``comment `shipmate apply` `` in an `auto` apply, else ``comment the same `shipmate apply` command``. A download step that fails with no refusal shows `the reviewed plan could not be downloaded; see the job log. The reviewed plan is kept: <remedy>` as the cell's blocked reason. The printed gh text carries each URL without its query, where a storage URL is signed (`docs/troubleshooting.md` §`reviewed plan artifact ... could not be downloaded`). gh's `no artifact matches any of the names or patterns provided`, `no valid artifacts found to download` as a line of a text with no `HTTP <status>`, or an `HTTP 410` from the GitHub artifact API's archive download, refuses at once with `the reviewed plan artifact '<artifact>' of plan run <run> is missing or expired (<gh text>).` and the re-plan remedy (§`reviewed plan artifact ... is missing or expired`). An artifact that does not hold exactly the three plan files refuses before any file moves with `the reviewed plan artifact '<artifact>' of plan run <run> does not hold the files a plan uploads.` and the re-plan remedy; one whose files would replace a path of the checkout, or pass through a symlink or a non-directory in it, refuses with `... holds <path>, which this checkout already has. Remove <path> from the branch, then re-plan (comment shipmate plan or push), or after the merge open a new pull request that removes it and touches the stack.` (§`reviewed plan artifact ... does not hold the files a plan uploads`). A plan artifact that cannot be read at decrypt names only a runner disk failure (§`plan artifact ... cannot be read`).
- **Locking and releasing many cells withstands GitHub's write throttling.** The apply run's `lock` writes one commit for all its cells and moves up to 50 lock refs per `updateRefs` call. Every lock write reads its refs back after a failed call and resends for up to 300 s, waiting out a secondary rate limit. A failed acquisition deletes the locks it created and names any it could not. A refusal over a failed lock write carries gh's error text; a refusal over another holder's lock names that holder (`docs/troubleshooting.md`).

## [0.60.0] — 2026-11-30

Tags `89c51b7`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.60.0` in a pull request that changes no stack. The published `shipmate.yml` fence changes only in the `deploy` job's display-only comment, so the script exits 2 on a file that still holds the old comment: update that comment by hand, or pass `--write-fence` only when the file holds no other local edit, such as a `runs_on` label, because it replaces every differing line. Update any ruleset, alert or dashboard that names an apply or deploy job check: the entry under Changed — BREAKING removes or renames them.

### Changed — BREAKING

- **An apply runs its populated stages in parallel lanes, so the four-env-level and eight-wave limits are gone.** A stage is one populated pair of env-level and stack wave, keyed `L<i>-W<w>`. Cells that order against each other share a lane, a run that populates more than one env-level is one lane, and lanes with the same stage keys merge into one. `apply-run.yml` and `deploy.yml` call the new `waves.yml`, which runs the lanes side by side through `lane.yml`; a lane runs its stages one at a time through `stage.yml` (`entry`, the cells, `complete`), and a failed stage stops only its own lane's later stages. Cell job checks read `apply / run / waves / lane <k> of <n> / L<i>-W<w> / <env> / <stack> / apply` and `... / save` (`deploy / waves / ...` in a merge deploy), a stage's guard, pre-flight and release run in `.../waves / lane <k> of <n> / L<i>-W<w> / entry` and its cleanup in `.../L<i>-W<w> / complete`. `<env>-apply` approvals arrive per lane. An apply run's `lock` pre-flights the first env-level's environments across every lane and flips no check; every lane's first stage, lane 0's included, pre-flights, snapshots and releases its own checks, as a merge deploy's lanes do. A run that ends before a stage's `entry` starts, or a refusal `entry` records, leaves that stage's checks as they were; an `entry` that loses its runner at any step leaves `Not run` on each cell of its stage with no other evidence, on a first attempt of a pre-merge apply run whose pull request has not merged, or in a merge deploy; a pre-merge apply run that is a re-run, or whose pull request reads merged, writes only `success` and held entries, so a check this or an earlier attempt released stays `in_progress` for the by-hand procedure, and `CONTRACT.md` §`apply_mode: auto`, Attempted cells decides whether a later `auto` run holds a `Not run` cell. `lock` snapshots only lane 0's first level; each `entry` snapshots only its own lane-level or stage key, so a missing check of another lane refuses that lane at its own `entry`, possibly after another lane started applying. The apply queue cancels a stale run waiting on approval only when every lane of it waits, re-reading its jobs right before the cancel. Detect refuses more than 256 stages, a stage of more than 256 cells, more than 256 lanes, a lane's env-level whose stage map is over 128,000 UTF-8 bytes (one environment variable; a few hundred cells), and outputs over 500,000 characters; `needs` takes any number of env-levels. The job checks `apply / run / unflip`, and `.../L<n> / snapshot` and `.../L<n> / wave<k>-release` under both `apply / run` and `deploy`, are gone, with no replacement of the same name (`CONTRACT.md` §Fan-out, §Apply check lifecycle, In-progress checks).

### Changed

- **A merge deploy that cannot read an open apply check's name states the grammar the name misses.** The refusal starts ``deploy aborted: <names>: each is an apply check whose name is not `apply / <env> / <stack>` with a valid environment name and a non-empty stack, so no cell can be read from it and its reviewed change was not applied.`` instead of calling each one a check written before apply checks were named env first, and its remedy asks for a pull request that changes each stack these checks were planned for that still exists and every other listed stack.

### Fixed

- **A cell cancelled before a runner picked up its `apply` job writes `Cancelled`, not `State not saved`.** GitHub can leave such a job listed `queued` or `waiting`, concluded `cancelled` with no steps and no runner, and its `save` skips it as never applied. An apply or merge deploy no longer reads a check held by an ended run that lists such a job as held by a run still running. The apply queue no longer names a run that lists such a job as holding the pull request's apply queue, `shipmate unlock <env> --evict` no longer refuses a merge deploy run that lists such a job as live, and an auto apply whose provenance names a newer run replies with its refusal when that run's `plan / defer` job was cancelled before a runner picked it up. A stage whose cell matrix was cancelled before a runner picked it up writes its cells `Not run`, and the next stage's guard refuses at once, naming that stage's cell matrix as never expanded. An auto apply no longer refuses with "the shipmate plan runs of this pull request could not all be listed" when a newer plan run's `plan / detect` was cancelled before a runner picked it up; that run counts as not planned.
- **An `apply` job that ended with no steps reads as never applied only when it was never assigned to a runner: `runner_id` 0 or null for that cell's `apply` job in `gh api --paginate 'repos/<repo>/actions/runs/<id>/jobs?filter=all'`, every attempt of the run, not counting re-run copies.** Any other such job may have applied before its steps were reported, so its cell is held `State not saved` unless its state is known saved (held `State not saved` when its `save` job is listed and concluded without saving the state, or at once when the run lists that apply `cancelled` with no `save` job). A job listed `queued` or `waiting` and never assigned to a runner reads as ended with any conclusion but `success`, so a stage guard waits on a `success` in that shape.

## [0.59.0] — 2026-11-28

Tags `b468954`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.59.0` in a pull request that changes no stack: the published `shipmate.yml` fence is unchanged. Before the re-pin merges, keep `SHIPMATE_APP_PRIVATE_KEY` only on the `shipmate-engine` environment: a repository- or organization-scoped key, or one on an apply environment, makes every `apply` refuse. Update any ruleset, alert or dashboard that names a job check that an entry under Changed — BREAKING removes, renames or skips. Each cell's `save` job now binds `shipmate-engine`, so that environment's deployment branch policy and protection rules apply to every cell's state save.

### Changed — BREAKING

- **An apply's waves are its populated dependency levels, renumbered from `wave0`, so an empty level starts no release job.** Dependency order across levels is kept. A change whose shallowest populated level is k runs its first wave as `wave0`: the job check `.../L<n> / wave<k>-release` becomes `.../wave0-release`, and later waves shift down the same way; rename any ruleset, alert or dashboard that names them. The eight-wave refusal counts populated levels and reads `change spans <n> populated dependency levels (> 8); split the PR.`, so a change with cells at levels 0 and 9 only applies in two waves (`CONTRACT.md` §Fan-out).
- **An apply run's call starts at once: `apply-run.yml`'s `review` claims the comment, `apply.yml`'s `queue` runs beside `run`, and `guard` runs only on a refused dispatch.** `run` and `queue` run on the negation of `guard`'s checks, `run` only in a run not cancelled, and `review` and `queue` repeat those checks before any step reads the App key. `apply / guard` runs only after `run` was skipped and fails naming the refusal, or with ``apply refused: this dispatch did not meet the apply job's conditions and no rule names why; comment 'shipmate apply' on the pull request``; it shows skipped on every other dispatch. The job check `apply / claim` is removed: the claim runs in `apply / run / review`, so the 🚀 appears when the run leaves the pull request's apply queue, and the comment belongs to the first run of it to reach `review`. No job needs `apply / queue`, and it can end after the call joined the queue. Update any ruleset, alert or dashboard that names `apply / claim`. A run that will not own its comment, such as a second run of one command, waits in the queue and holds it while `detect` runs, then ends having applied nothing and posting no result or outcome reply; its `queue` job can still cancel stale runs and post a waits reply, and when its claim reads taken, its `waiters` job can tell the runs waiting behind it while it holds the queue; a refused claim fails `review` and runs no `waiters` job. A run cancelled while it waits in the queue, or in `review` before the claim is recorded, and a run whose `review` runner is lost post no reply; comment `shipmate apply` again. "Re-run failed jobs" keeps a successful `review`, so a re-run cell refuses as before, and re-runs a failed `review` whole: when the earlier attempt's claim reacted, the re-run's claim reads taken, so the run applies nothing and posts no result or outcome reply; a claim whose POST failed may or may not have reacted, so its re-run either claims the comment and starts or reads taken; a claim that failed before its POST left no reaction, so the re-run claims the comment and starts (`CONTRACT.md` §Comment-ops, "Reactions and the comment claim", "One apply run per pull request"; §Outcome reply).
- **Each cell's `save` job completes that cell's apply checks, so a level that succeeds ends without its `complete` job.** After `apply` succeeded and the `save` step `Save the cell's state` succeeded, `save`'s `Complete this cell's apply check` step completes the cell's checks `success`, linked to the `apply` job, with the record title. `apply-env-level.yml`'s `wave0-complete` … `wave7-complete` jobs are removed, and `complete` runs only when a release or wave of the level failed or was cancelled, or the run was cancelled; it then writes every check of the level, and a `complete` that fails after its retries leaves that level's failed or cancelled cells' checks `in_progress`. Remove any ruleset, alert or dashboard reference to `.../L<n> / wave<n>-complete`, and to `.../L<n> / complete` as a job that always runs. `save` binds `shipmate-engine` and completes the checks with its App key. Saving a cell's state is subject to `shipmate-engine`'s deployment branch policy and protection rules: a `save` they reject fails before its state step, and a cell whose apply may have run is held `State not saved`. `apply` refuses at its first step when `SHIPMATE_APP_PRIVATE_KEY` reaches it, from its environment or from a repository or organization secret, so a repository- or organization-scoped key makes every `apply` refuse: ``SHIPMATE_APP_PRIVATE_KEY reaches pull-request code in this apply job: the environment <binding>, or a repository or organization secret, holds it; delete it there and keep the key only on shipmate-engine``. Delete the secret where it is and keep the key only on `shipmate-engine` (`docs/github-app.md`). A red `save` whose state step succeeded means the check write failed, not lost state: the cell's state counts as saved, the wave fails, later waves and environment levels do not start, and `complete` writes the check. Comment `shipmate apply` again, or re-run a merge deploy, to apply the cells that did not start (`CONTRACT.md` §Apply check lifecycle).
- **An apply run's `lock` runs the first populated env-level's pre-flight and releases its `wave0`, so that level's first wave starts two jobs sooner.** That level's job checks `.../L<n> / snapshot` and `.../L<n> / wave0-release` skip, and a missing or unprotected environment of that level fails `lock`; later levels run both jobs. `apply-run.yml` holds a new job, `unflip` (job check `apply / run / unflip`), which runs only when `lock` released that `wave0`, or its runner was lost, and the level's call never started, and returns those checks to `queued`, titled `Not run` (`CONTRACT.md` §Apply check lifecycle, "First level").
- **`detect` runs beside `review` and reads the pull request itself, so an apply run's `detect` starts one job sooner.** `lock` compares the two jobs' review decisions before it takes any lock and refuses the run when they differ: ``the review decision changed while this run started (review read '<review decision>', detect read '<detect decision>'); comment `shipmate apply` on the pull request again``. A `review` that admitted the run and then fails on its App token leaves `detect` running, so a bare or targeted apply can wait up to 8 minutes for plan runs before `outcome` replies; a claim whose App token fails admits nothing, and no outcome reply posts (`CONTRACT.md` §Comment-ops, "One apply run per pull request"; §Cell locks).

### Changed

- **A bare or targeted apply's wait for live `shipmate plan` runs lists them again within seconds after a listing that could not be read completely, instead of 30 seconds later.** Any incomplete listing counts: one that names more runs than it returns, a failed or malformed page, or one past its page cap; only a few such re-lists run per wait, and a poll that finds a plan run live or unreadable still sleeps 30 seconds. The wait still sleeps for at most 8 minutes, now including a listing that stays incomplete, and a read that stalls can extend it as before. The last sleep of a wait on a live plan run is cut to the 8 minutes too, so a run still live then is refused at the deadline; before, the last poll could land up to 30 seconds past it (`CONTRACT.md` §Comment-ops, "One apply run per pull request").
- **An apply run's `summary` posts the result comment, then refreshes `shipmate / gate`.** A failed comment still refreshes the gate. The comment step fails after 5 minutes, which leaves the gate refresh the rest of the job's 15 minutes. A cancel after the comment posted leaves the gate as it was until the next refresh, and no outcome reply posts; comment `shipmate apply` again to refresh it (`CONTRACT.md` §Comment-ops, "One apply run per pull request" and "The aggregate gate").
- **A `waiters` job beside the apply tells the apply runs waiting behind the run that holds the queue, so `review` ends sooner.** It runs after a successful `review` (job check `apply / run / waiters`), and no job waits for it. `summary` mints no waiters token. A run whose call joins the queue after the holder's `waiters` listed the runs is no longer told as the holder ends; the next holder's `waiters` tells it if it still waits (`CONTRACT.md` §Comment-ops, "One apply run per pull request").
- **The DAG-shape notice reads `<n> dependency levels` instead of `<n> wave levels`.** The count is unchanged: the repository's full `after` graph, not the waves an apply runs.
- **An apply that fails on a review decision the engine does not know names GitHub as the source.** It reads ``not authorized: could not determine the PR's review decision (got '<decision>'); GitHub returned a review decision this engine does not know; check the pinned engine version, then retry.`` (`docs/troubleshooting.md`).
- **The plan comment's doctor line leaves out the engine release check's warnings, and they no longer post a comment on a pull request that changes nothing.** The line reads 'beyond repository settings and the engine release check' (`CONTRACT.md` §Plan comment).
- **A publishing plan run holds `shipmate / gate` `pending`, not `failure`.** The description is unchanged. No apply greens it. The gate turns `failure` when that run's `summary` fails or its plan job is cancelled before the final write (`plan / gate-hold`, `Create/refresh gate`); a cancelled run leaves the `pending` hold until the next plan (`docs/branch-protection.md`).
- **An autoplan that dispatches an `auto` apply says so in its plan comment.** Its `shipmate commands` section names each changed `apply_mode: auto` environment no other pull request locks with ``<env> applies on its own (`apply_mode: auto`); if no apply starts, comment `shipmate apply`.``, whatever `command_hints` is; without `command_hints` the section holds only those lines. Their room is reserved before any fold-out is sized, and only the 65,536-character cap drops them, with a warning (`CONTRACT.md` §Plan comment).
- **A ready-for-review run that defers skips `defer-auto` when the plan it defers to changed no `auto` cell.** The plan run's `summary` job publishes the answer as two steps, `An auto environment changed` and `No auto environment changed`; `plan / defer` reads them and its notice adds `(auto environment changed: <state>)`. A failed read in the deferred decision, or a failed `python-yaml` step, now replies ``auto apply not started: what decides it for this ready-for-review run could not be read; comment `shipmate apply` `` when that plan published `An auto environment changed`, and warns only when it published neither (`CONTRACT.md` §`apply_mode: auto`, "Deferred dispatch").

### Fixed

- **A queue reply names the run an apply waits behind only while that apply's own call is seen waiting in the pull request's apply queue.** `queue` reads its own run's jobs, again up to three times 3 seconds apart while that listing is incomplete or shows the `review` neither `pending`, running nor done. A run whose own `review` is listed running or done, because it already holds the queue or its call ended, gets no `waits for` sentence; when the listings cannot tell, the reply names the run as before and the `queue` job warns. The `may wait for an apply run of this pull request that shipmate did not dispatch` sentence is left out in the same case. The stale-run cancels do not depend on that read, and an `auto` run that cancelled a stale run now posts a reply holding only its cancel sentences (`CONTRACT.md` §Comment-ops, "One apply run per pull request").
- **A merge deploy re-run that cannot read its own jobs completely says so.** It refuses every pending cell with ``<cells>: this deploy, run <this run id>, could not read its own jobs completely. Re-run this deploy; if it keeps failing, read its earlier attempts' cell apply and save job logs, follow docs/troubleshooting.md section The apply step ran and its state was not saved for a cell whose apply ran without saving its state, complete by hand the apply checks of cells whose change is applied and state saved, as in docs/troubleshooting.md section Return an in-progress apply check by hand, and apply the rest through a new pull request touching their stacks.`` instead of the other-run text, since returning a check to `queued` by hand cannot clear this refusal (`CONTRACT.md` §Apply check lifecycle, Re-runs).
- **An apply or merge deploy refused over a run whose `save` job saved the cell's state no longer says that run applied the cells.** The refusal reads ``<cells> were left in progress by run <id>, which may have applied them and saved any state their apply left.``: the state step of a `save` job whose apply never ran succeeds too (`CONTRACT.md` §Apply check lifecycle, In-progress checks).
- **A `shipmate apply` refused over a run that may have applied a cell without saving its state ends with the hand procedure, not a re-plan.** A same-head re-plan leaves the held check `in_progress`, so the next apply refused again; the refusal now ends ``then return or complete each check as in docs/troubleshooting.md section Return an in-progress apply check by hand.`` (`CONTRACT.md` §Apply check lifecycle, In-progress checks).
- **A bare or targeted apply commented while a `shipmate plan` run of the pull request runs waits for it, up to 8 minutes.** It then applies the records as they stand once no `shipmate plan` run of the pull request is live, refusing a cell a run it waited for planned. At the deadline it refuses naming a plan run still live when its last listing was complete, and fails when that listing was incomplete or, with none known live, a waited run could not be read. Each of these refusals and failures, and the refusal of a cell a waited run planned, says to comment the same `shipmate apply` command. A cell refused because its record changed names the plan run it records and says to review it and comment the same `shipmate apply` command (an `auto` cell, which reaches only its own plan run's cases, says to review its plan and comment `shipmate apply`); it asks for `shipmate plan` only when the record names no plan run or no plan-text digest (`CONTRACT.md` §Comment-ops, "One apply run per pull request"; §Wave re-check).
- **An `auto` run does not retry a cell an earlier apply run attempted under the same plan.** A cell whose newest apply check an earlier apply run left `Failed`, `Cancelled`, `Not run` or `Not applied`, that GitHub marked `stale`, or that an ended apply run released and never applied, stays pending: the result comment reads ``⚪ held, an earlier apply run did not apply these cells: <cells>. Comment `shipmate apply` to retry.``, the verdict counts `N held (not applied earlier)`, its `needs` successors are skipped, and the apply-all-detect notice counts `attempted=<n>`. A second `auto` run of one plan, which a ready click can start, still starts and comments. A newer autoplan of the head gives the cell a fresh check, which the next `auto` run applies. A bare or targeted `shipmate apply` retries the cell (`CONTRACT.md` §`apply_mode: auto`, Attempted cells; `docs/troubleshooting.md`).

## [0.58.1] — 2026-11-24

Tags `2644d8f`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.58.1` in a pull request that changes no stack: the published `shipmate.yml` fence is unchanged.

### Changed

- **An `auto` wave cell's provenance refusal reads the same as `detect`'s.** The wave pre-apply check words each cause with `detect`'s text after `apply aborted for <where>:`, and each ends ``push, or comment `shipmate apply` on the pull request``, except the draft and event-action refusals, which end ``comment `shipmate apply` on the pull request``, which works whatever the pull request's state (a push onto a draft plans a draft again). `detect`'s refusal of a listed run that is not a `pull_request_target` run drops its `: an auto apply applies only the plan a push started` tail (`docs/troubleshooting.md`).
- **The plan-cell pin-skew refusal reads the same in the summary, `pending-checks` and `auto-dispatch` steps, and the summary, `pending-checks`, `auto-dispatch`, `drift-issues` and apply result comment readers refuse a cell summary of the wrong type.** A missing key or a value of another type ends `-- plan-cell and the summary job must run the same engine revision; re-pin every engine reference to one commit, then re-plan (comment shipmate plan or push)`. `pending-checks`, `auto-dispatch` and `drift-issues` now refuse a cell summary value of the wrong type as the summary step does; the type refusal reads `key '<key>' must be <type>, got <type>`, followed by the reader's pin-skew sentence.

### Fixed

- **A one-cell unlock no longer replies that its cell did not run.** The `result` job reads a lone record where `download-artifact` writes it, at the download root, and no longer uploads a `shipmate-unlock-sentinel` artifact (`CONTRACT.md` §Comment-ops).
- **An apply check's duration counts from its wave's release, not from the plan that created it.** The release flip to `in_progress` sets the check's start time to the release (`CONTRACT.md` §Apply check lifecycle).
- **An artifact download no longer holds its job for three minutes after a retry.** `actions/download-artifact` keeps a job alive 180 s after a retried blob download (actions/toolkit#2575). Each engine download is now a step of its calling job with `timeout-minutes: 1` (`5` on the drift sweep, which fails on a longer hang): the plan summary's cell summaries and cell errors, the apply result's cell summaries and report, and the unlock reply's records. A cell-summary download that times out before its files land holds the gate as a shortfall, as a failed one does. An unlock reply whose download failed or timed out after every cell's record arrived now reads as a successful one; only a cell with no record reads `result unknown` (`CONTRACT.md` §Comment-ops, `docs/troubleshooting.md`).
- **A plan run's gate refresh no longer warns that the gate is held when a statuses read lags its own `pending` write.** `gate-status refresh` reads a `failure` gate from this run or an older one up to three more times, two seconds apart, and clears it only when a later read shows a newer status write that is not `failure`; a newer run's hold, or one naming no run, refuses at once. A held head refreshed by an apply or deploy run waits 6 s more before the refresh refuses.
- **An `apply_mode: auto` environment applies after a ready-for-review autoplan.** An `apply_mode: auto` environment applies after the autoplan of a pull request marked ready for review, authorized as whoever marked it ready, also when that run deferred to the push run's plan; a plan of a push onto a draft applies automatically only under that ready click, and a reopen still needs `shipmate apply`.

## [0.58.0] — 2026-11-22

Tags `795e7cf`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.58.0 --write-fence` in a pull request that changes no stack: the published `shipmate.yml` fence changes, and the apply check changes its name (### Changed — BREAKING).

### Changed — BREAKING

- **The apply check is named `apply / <env> / <stack>`, in the order of the plan check and every cell job, instead of `apply / <stack> / <env>`.** `shipmate apply` and the merge deploy do not read an apply check written before the upgrade, while `shipmate / gate` still counts it. On a pull request planned before the upgrade:
  - `shipmate apply` applies none of its cells.
  - The gate keeps the state it had: pending while any cell is unapplied, green when all were applied before the upgrade. A same-head `shipmate plan` leaves the earlier checks open and the gate pending.
  - Its merge deploy refuses, naming each open apply check that it cannot read as a cell: one whose stack is not an environment name, such as `apply / stacks/app / dev`. The remedy is a new pull request that changes each named stack. Otherwise, with a changed cell that has no new-order apply check, it refuses with `no plan run recorded`, also when every cell was applied before the upgrade.
  - A stack whose name fits the environment-name charset, such as `app`, that lost its `env/*` tag after planning is skipped by the deploy with no refusal, and its reviewed change is not applied.
  - The merge releases every lock the pull request holds, so another pull request can take and apply those cells.
  - A push to the default branch re-plans no open pull request planned before the upgrade whose stacks are not environment names, including for a change outside every stack.
  - `shipmate unlock <env>` and `shipmate unlock <env> --evict` reach none of its cells.
  - Where a stack is named like an environment and that environment like the stack, the old check of one cell carries the new name of the other and is read as that cell, which can then be skipped as applied.

  Upgrade in a pull request that changes no stack. After it merges, push a commit to every open pull request before merging any of them: the new commit's plan writes new-order checks, and none of the above applies. Update any rule or script outside shipmate that matches apply check names (`CONTRACT.md` §Check names).

- **The fence's `plan` job lets every re-run of a plan run wait for the run in flight.** `cancel-in-progress` becomes `${{ github.event_name == 'pull_request_target' && github.event.action != 'ready_for_review' && github.run_attempt == '1' }}`, so only a first-attempt push, open or reopen run cancels the run in flight, and a later arrival replaces a waiting run. `shipmate doctor` compares the `plan` job's `concurrency` with the fence's and warns when it differs: without it a re-run of a plan run cancels the plan run in flight instead of waiting, and a `shipmate plan` over a failed autoplan ends cancelled. Re-pin `shipmate.yml` with `python <engine>/scripts/repin <consumer> v0.58.0 --write-fence` after reading the diff it prints, or reconcile by hand every line the diff prints.

### Added

- **The pull request head shows a running apply run as the `shipmate / apply run` check.** Once an apply run's `review` reads `ref` as the pull request's head, the App creates the check `in_progress`, linked to the run; `summary` completes it `neutral` once the result comment posted, or `outcome` does after its reply. A check a dead run left `in_progress` is completed by the next apply run of that head. The check is display only, outside `apply / `, and never the gate; `shipmate doctor`'s harvest and the `auto` actor check skip it. The new `actions/apply-run-check` mints an App token with `checks: write` and `actions: read` (`CONTRACT.md` §Apply run check, §Outcome reply, `docs/github-app.md`).
- **A `shipmate plan` re-runs the failed plan cells of the autoplan it supersedes.** After its gate write, a `shipmate plan` whose plan job succeeded re-runs the failed jobs of the head's newest autoplan run when that run completed, no other `shipmate plan` of the pull request is live, its jobs ended only `success`, `skipped` or `failure`, at least one plan cell this run also planned failed and every failed job is such a cell or `plan / summary`, none of those cells uploaded its plan or cell summary, and it ran the same engine `plan.yml` commit. Each unmet condition logs `no autoplan re-run: <reason>` as a notice; a failed token mint or re-run request warns. Every read runs once, unretried, and nothing fails the run. Each re-run cell then carries two green `plan / <env> / <stack>` checks. The re-run's `summary` writes nothing, and holds the gate only when its read of the newer run fails; a re-plan clears that. A `shipmate plan` dispatched while the re-run is requested, or missed by the listing, is replaced in `plan-<pr>` and ends cancelled with no reply; comment it again (`CONTRACT.md` §Post-plan topology, `docs/troubleshooting.md`).

### Changed

- **The outcome reply links the run once, in its footer.** Its verdict line names the run without a link, for example `🔴 failed: the apply run was cancelled before it posted a result.`, where it read `[the apply run](<url>)` and the footer linked the same run again (`CONTRACT.md` §Outcome reply, `docs/troubleshooting.md`).
- **The apply result comment's verdict names a refused or cancelled run and counts the environments it left pending.** A run whose `detect` refused by rule (a cell behind the base, a targeted apply held for review), or whose `lock` job refused a cell another pull request or an unknown holder locks, reads `🔴 refused` (`🔴 refused, 1 not attempted` with rows) instead of `🔴 failed`; any other `detect` or `lock` error still reads `🔴 failed`. A run in which a job was cancelled and none failed reads `🔴 cancelled` (`🔴 cancelled, 1 not attempted, 2 applied` with rows). With rows, the counts end `N environments pending` (`1 environment pending`) for the distinct environments held for review, left to a bare apply, `targeted` or skipped, and add ⚪ to the circle: one applied cell with `prod` held reads `⚪ 1 applied, 1 environment pending`, not `🟢 1 applied`. `apply-detect` and `lock-acquire` output `refused_by_rule`, which `apply-summary` takes as `refused-by-rule` (`CONTRACT.md` §Apply result comment, `docs/troubleshooting.md`).
- **Each apply cell holds its stack and environment from its apply through its state save.** One apply, merge deploy or `shipmate unlock` of a stack in an environment runs at a time until the state its apply left is saved; later ones wait in arrival order, which GitHub does not guarantee, up to 100, and `shipmate unlock` waits behind a waiting apply instead of evicting it. A cell waiting for an environment approval holds its cell while it waits, as before: GitHub takes a job's concurrency group before the job's approval wait. Pull-request code no longer runs where the state is saved: the apply seals its state and hands it off, and a step that runs no pull-request code saves it under the cell's own key; a pre-merge apply's cells save no provider cache entry. When an apply may have run and its state is not known saved, the cell's apply check stays `in_progress`, titled `State not saved` and linked to the run, the apply result comment names the cell under `state not saved:` with a `save log` link, and an apply of that head, its merge deploy and a re-run of the deploy refuse the cell until its check is returned by hand. A local-backend cell on a runner that is not GitHub-hosted now refuses before it applies, naming a GitHub-hosted `runs_on` or a remote backend (`CONTRACT.md` §Apply check lifecycle, §State backend, `docs/troubleshooting.md`, `docs/hardening.md`).
- **Only merge deploys and drift cells save tool and provider cache entries, under new key prefixes.** Tool entries are keyed `shipmate-tools-v2-` and provider entries `tofu-providers-v2-`, so no entry saved before this release is restored: plan, apply and unlock jobs download and verify the tools and providers until the first merge deploy or drift run saves them. A merge deploy's `detect` (Terramate) and `warm` (both tools and the providers) jobs and drift cells save; plan, unlock and apply runs save no tool or provider entry (`CONTRACT.md` §Runner prerequisites, §Terramate safeguards, `docs/hardening.md`, `docs/troubleshooting.md`).
- **A ready-for-review run plans nothing when the pull request's push run planned and published its head while the ready click waited.** Engine `plan.yml` gains an eighth job, `defer`, bound to `shipmate-engine` on `ubuntu-slim`: it succeeds with a notice naming the earlier run, and `detect`, `plan`, `summary`, `gate-hold` and `outcome` are skipped, so the earlier plan comment, apply checks and gate stand. When it cannot tell, the run plans as before. A deferred run that has completed is never the head's newest autoplan; while it waits or runs it still is. So the push run starts no `auto` run while the ready-for-review run waits: comment `shipmate apply`. When the push run's listing lags and it dispatches one anyway, that `auto` apply no longer refuses the ready-for-review run as newer once that run has completed deferred. A re-run of a deferred run defers again: the earlier plan stands, and a push plans anew (`CONTRACT.md` §Post-plan topology, `docs/troubleshooting.md`).

### Fixed

- **A plan run's gate refresh over a held gate warns that the gate stays failure until a new plan run, and a failed mirror of a plan check names gh's error.** `Create/refresh gate` warned `it stays pending until an apply refreshes it` for a held gate too; a failed read keeps that text (`CONTRACT.md` §Plan comment, `docs/troubleshooting.md`). The mirror's warning ends with gh's error, escaped into the one annotation with the check name, where gh's lines reached the log raw.
- **A bare or `auto` apply whose review decision never arrived or holds an unknown value fails** with `could not determine the PR's review decision`, as a targeted apply does, instead of holding every environment for review. In the apply run, every form's text now names the apply run's handoff, ``the apply run's `review` job passed `detect` no decision this engine knows``, where a targeted apply named a comment-ops wiring problem (`CONTRACT.md` §Comment-ops, `docs/troubleshooting.md`).
- **The `facts` log line names where a draft flag came from.** When a `pull_request` payload says draft, `pr-facts` logs the payload's value and the re-read's result, as `draft=false (payload draft=true, re-read draft=false)`, `draft=true (payload draft=true, re-read draft=true)` or `draft=true (payload draft=true, re-read failed)`, so a stale draft payload reads apart from a real draft. Its outputs are unchanged (`docs/troubleshooting.md`).
- **A merge deploy over a check that an ended run left in progress after applying and saving the cell says so.** It refuses with `<cells> were left in progress by run <id>, which applied them and saved their state. Follow docs/troubleshooting.md section Return an in-progress apply check by hand, then re-run this deploy.` instead of the text that says their state may not be saved (`CONTRACT.md` §Apply check lifecycle).
- **A re-run of a merge deploy refuses a cell an earlier attempt may have applied without saving its state**, instead of applying the reviewed plan again over the state from before that apply: the deploy refuses with `<cells> may have been applied by an earlier attempt of this deploy, run <id>, without saving their state.`, and a cell re-run on its own refuses before it applies (`docs/troubleshooting.md`).
- **Completing the apply checks fails at once on a permanent jobs-listing error**, such as a 403 or 404, instead of retrying it for about two minutes.
- **A base change that deletes a file under a nested stack the base keeps no longer holds its parent**, in a plan's behind cells and in every apply form's behind check. A plan's behind row with no base commit under the stack's own files no longer says the plan would revert the change: it reads ``merging <base> into this branch marks this stack as changed (base commits `<since7>..<tip7>`).``, and the `auto` apply result comment's held line reads `⚪ held, the base changed these stacks after this branch left it: <cells>. Update the branch from the base and push.` (`CONTRACT.md` §Plan comment, §Apply result comment, §`apply_mode: auto`, `docs/troubleshooting.md`).
- **A pull request's apply completes only older duplicates made on the same pull request as the plan it applies.** Before, on a head shared by two pull requests, one pull request's apply wrote the other's older apply check `success` (`CONTRACT.md` §Apply check lifecycle).

## [0.57.0] — 2026-11-18

Tags `53afc4f`.

Re-pin with `python <engine>/scripts/repin <consumer> v0.57.0`: the published `shipmate.yml` fence is unchanged since 0.56.0.

### Added

- **A merge re-plans the open pull requests it may have put behind.** `deploy-detect` outputs `push`: the stacks the push changed, module dependents included, and whether it changed a path outside every stack. A new `replan` job in `deploy.yml`, after `summary` on the consumer's `runs_on` runner, runs `actions/base-push-plan`, which mints its own App token (`actions: write`, `pull-requests: read`, `checks: read`) and dispatches `shipmate plan` for each open pull request into the default branch that is not a draft and whose App apply checks name a changed stack, or that has any App apply check when the push changed a path outside every stack. A pull request with a live App `apply` or `auto` run is skipped and named; an incomplete live run listing dispatches nothing. It is display-only: every failure warns and the job is `continue-on-error`. Since it holds the consumer's deploy concurrency group (`deploy-main` in getting-started), it begins no dispatch once a 10-minute budget from its dispatch step's start is spent, and names the pull requests it did not reach; a 15-minute job timeout caps the whole job. A dispatched plan is on demand, so a pending `auto` apply of the older autoplan refuses. A comment-less `plan` dispatch now finds its run by title before a retry, as a commented one does, and is refused without the App slug (`CONTRACT.md` §Plan comment, §Comment-ops, `docs/troubleshooting.md`, `docs/aws.md`).
- **A plan marks the cells the base changed since the branch left it as behind.** `detect` reads the base branch's tip, merges it into the head and runs Terramate's change detection over the merge; a changed cell whose stack it lists, directly or through a module it sources, or every changed cell when the merge conflicts, is not planned. Each gets a queued apply check titled `Behind <base>: update the branch` and a `⏪` line in the plan comment naming the base commits, the gate stays `pending` (`<n> cell(s) behind <base>; update the branch from <base>`), and the commands section offers no apply that would reach one. A re-run attempt that plans a cell an earlier attempt of the same run marked behind publishes a plan check over that behind record. `pr-facts` outputs the base branch as `base-ref`, and `build-matrix` takes it and outputs `behind`.
- **`shipmate unlock <env>` replies with what it released.** A new `result` job in `unlock.yml` posts one reply on the pull request after the unlock legs end: ``⚪ released <n> state lock(s) in <env>: <stack> (<id>), ...``, ``⚪ released no state lock in <env>: <reason>`` when no probed cell held one or no cell had a pending apply check, or ``🔴 failed: ...`` naming each cell whose lock could not be determined or released and each cell that did not run, and, when the record download failed or the sentinel failed and no record directory arrived, naming the cells whose result is unknown, or saying that the run failed before probing any cell or its queue could not be read. The footer links the unlock run as `[unlock run](<url>)`. Every reply adds that a bare `shipmate unlock` releases OpenTofu state locks only, and that `--evict` releases another pull request's cell locks. Each unlock leg uploads a `shipmate-unlock-<n>` artifact holding its outcome, stack and environment, and `result` uploads a sentinel artifact so a lone record still downloads into its artifact's directory; a record that does not match its queue entry is ignored; `result` reads the pull request from the command comment with the job token (`pull-requests: write`, which the fence's `unlock` job already grants), checks nothing out, and its reply is display only: a failed read, download or post never fails the run (`CONTRACT.md` §Comment-ops, `docs/troubleshooting.md`).

### Changed

- **An `auto` apply refuses over a newer `shipmate plan` run of its pull request.** After the provenance check, `detect` lists the `shipmate.yml` `workflow_dispatch` runs created since the plan run (`created=>=<created_at>`), any actor, and refuses when a `shipmate plan` of the pull request with a greater id is live (``shipmate plan run <m> of this pull request is <status> and newer than plan run <n>. Wait for it to finish, review its plan, then comment `shipmate apply`.``) or completed with its `plan / detect` job succeeded, whatever its conclusion (``... planned after plan run <n>. Review its plan, then comment `shipmate apply`.``). A listing or jobs read it cannot complete refuses as `the shipmate plan runs of this pull request could not all be listed`. Each wave cell's pre-apply check repeats the check over the same window: the `shipmate plan` runs of the pull request created at or after the plan run, with a greater id, live or planned. A re-run of a plan run created before the plan run is not seen, at `detect` or at the cell. Either listing, and a completed run's jobs listing, must return as many entries as its `total_count` advertises. A completed run whose jobs listing is empty never ran a job and does not count. The autoplan listing's projection gains `created_at` (`CONTRACT.md` §`apply_mode: auto`, §Cell locks, `docs/troubleshooting.md`).
- **A bare or targeted `shipmate apply` refuses a cell behind the base.** `detect` reads the pull request's base tip, merges it into the head and runs Terramate's change detection over the cells it would apply; when the merge changes a cell's stack, or the cell's apply check records that its plan found the base changed it, the whole run refuses with ``apply refused: <n> cell(s) behind <base> (<cells>); update the branch from <base> and push.``, and the result comment names the cells on ``⚪ not applied, behind <base>: <cells>. Update the branch from <base> and push.`` An `auto` apply holds such a cell, and the merge deploy refuses one with `each was planned behind the base, so no reviewed plan exists for it`. Every pre-merge wave cell's pre-apply check now refuses when the base tip moved since `detect` or the cell's newest apply check no longer records the wave row's plan run and digest, an `auto` cell also refuses a wave row of another plan run than its provenance run, and the snapshot collects only checks recording that plan or an older one, so an apply never completes a newer plan's or a behind check. `--evict` releases no lock on a behind cell, and the result comment names a cell OpenTofu refused as a stale plan with the re-plan remedy. `detect` checks out the head's full history, blobless, on every form (`CONTRACT.md` §`apply_mode: auto`, §Cell locks, §Apply result comment, `docs/troubleshooting.md`).
- **`apply-detect` hands the apply result comment its fields as one artifact.** The eleven fields the comment renders (the environment dispositions, waiting and held cells, environment order, pusher and environments left for a bare apply) travel as one JSON file instead of eleven job outputs and action inputs, so no size or masking limit of a job output applies to them. The artifact name is unique to the call and run attempt. A missing, unreadable or unfinished report renders `🔴 could not read the detect report; see the run` and a `⚪ result unknown` verdict (`🔴 failed` when the run failed), never `🟢 no pending applies`.

### Fixed

- **A run's jobs listing that returns fewer jobs than its `total_count` reads as incomplete.** The apply queue cancels no stale apply run and tells no waiting run on such a listing, as on a failed one.
- **A merge deploy refuses a cell whose apply check another run holds in progress.** When an App apply check of a pending cell is `in_progress` with a details link to another run of the repository, `deploy-detect` reads that run and, once it reads `completed`, its jobs listing across every attempt, then the run again. The deploy refuses and applies nothing while the run, or a job of the cell it lists, has not completed, while a re-run between the reads shows as a job of a later attempt or as another status or attempt on the second read, and once it has ended with any job of the cell that does not show it never applied. A run or listing that could not be read completely, or a link that names no run of the repository, refuses too. Every such check of the cell counts, an older one under a newer re-plan check included. A cell whose holding run ended without applying it is queued with a warning, and a re-run of the deploy passes over its own checks. The wave step that runs `apply-cell` is named `Apply the cell` (`CONTRACT.md` §Apply check lifecycle, `docs/troubleshooting.md`).
- **The plan comment folds the outside-changes note only when the apply check holds it whole.** The fold is measured against the apply check's own fence and truncation line, built from the same plan text and run link the check uses, so a long backtick run later in the plan or a longer run link keeps the note unfolded when the check cannot hold it.
- **A failed dispatch prints gh's error as one escaped warning annotation.** `dispatch-body` prints the final failure, and a failed run listing, on one line as one `::warning::`, so no line of gh's text starts a workflow command.
- **Every re-plan remedy reads `Re-plan (comment shipmate plan or push), or after the merge open a new pull request touching the stack`.** The missing plan artifact refusal, the cell summary reasons and the unreadable plan artifact refusal no longer use the colon form.
- **gh's stderr from a failed apply jobs listing no longer starts workflow commands.** The apply completion jobs list the run's jobs through `apply-complete list`, which prints a failed listing's cause, gh's stderr included, on one line as one escaped `::error::` annotation; only the final attempt's diagnostics print. The stranded refusal that leaves the checks pending prints its reasons on one line, escaped, so no `%` sequence in them is decoded.
- **An apply run waiting behind another of its pull request is told which one, even when both commands arrive together.** The run holding the queue posts a pull request comment for each waiting run started by a `shipmate apply` comment from its `review` and `summary` jobs through `actions/apply-waiters`, which mints an App token with `actions: read` and `pull-requests: write`: ``[the apply run](<url>) for [this comment](<url>) waits for [the apply run](<url>) of this pull request to finish.`` It tells each waiting run once, best effort: `CONTRACT.md` lists when a waiting run is told more than once or not at all. Both steps are display only (`continue-on-error`, `timeout-minutes: 1`). Each comment starts with `<!-- shipmate:waits-<run id> -->`, and so does the `queue` reply that names the run it waits for. `queue` lists the runs of `shipmate.yml` (`CONTRACT.md` §Comment-ops, `docs/troubleshooting.md`).
- **A plan with nothing of its own to apply no longer greens the gate over an earlier plan's open apply checks.** A zero-cell or no-change plan writes `pending` (`an earlier plan's <n> apply check(s) are still open on this head; push a commit to re-plan`) while the newest App apply check of a name it does not publish is not done, and a refresh greens it once they are.
- **A reply posted by a dispatched run names that run in its footer.** The claim's not-started reply and the outcome reply read `[plan run]` or `[apply run]`, the auto apply replies from an autoplan's summary `[plan run]`, and the apply queue's notice `[apply run]`, where they read `[comment run]` while linking the plan or apply run (`CONTRACT.md` §Comment-ops).
- **`scripts/repin` resolves the tag from any engine clone that holds it, shallow or single-branch.** It fetches the whole history of `main` into `origin/main` by an explicit refspec, so a `git clone --depth 1 --branch <tag>` clone no longer fails with `Not a valid object name origin/main`, and a tag below a shallow `main`'s tip is no longer refused as not on `origin/main`. The release runbook's `main` fetches name the same destination (`docs/releasing.md`).
- **A head the pull request moved to gets a plan unless a run of it planned or is about to, and an `auto` apply starts only from the head's newest autoplan.** The replan of a moved head no longer counts a succeeded autoplan run that planned nothing: a draft-skipped run or a `closed`-event run blocks nothing, and a succeeded run blocks only when its `plan / detect` job succeeded, zero cells included. A live `shipmate plan` run of the pull request, by any actor, blocks a second one. When nothing blocks, the head's autoplan runs are listed again every 5 s for 15 s, so the push that moved the head can list its own autoplan, each listing judged whole (a re-run keeps its id), and every dispatch waits that long; the pull request is then read again, and a head that moved again, a closed pull request or a draft dispatches nothing (`moved from <sha> to <sha> while this run waited`). The logs name the case: `which has an autoplan run <id> in progress`, `its shipmate plan run <id> is <status> and plans the live head`, `whose autoplan run <id> succeeded`, and the dispatch notice `which has no autoplan run that planned it or is in progress`. An unreadable run, job or listing, a jobs listing that returns fewer jobs than its `total_count` included, warns and dispatches nothing. A draft run, a run whose plan job was cancelled, and a quiet run with no plan comment to rewrite now read the head before they end, so a head that moved under them is replanned instead of gated by a stale write; the quiet run fails on a failed read, as every comment write does. An autoplan whose payload says draft reads the draft flag once more, so a pull request marked ready seconds after a push plans that push. An autoplan dispatches no `auto` apply when the head has a newer autoplan run, and logs `autoplan run <id> of <head> is newer than this run; no auto apply started; comment shipmate apply to apply`; a listing that does not show this run yet still dispatches, with a warning; a listing that fails or is malformed dispatches nothing and replies ``🔴 failed: auto apply not started: the autoplan runs of this head could not be read; comment `shipmate apply` `` (`CONTRACT.md` §Plan comment, §`apply_mode: auto`, `docs/troubleshooting.md`).

## [0.56.0] — 2026-11-15

Tags `da8eb04`.

Re-pin with `scripts/repin <consumer> v0.56.0 --write-fence`: the published `shipmate.yml` fence gains the `comment_id` `workflow_dispatch` input and a `run-name`, and a dispatch to a fence without them answers HTTP 422.

### Changed

- **Every merge deploy saves the provider cache entry of each distinct lock.** `deploy.yml`'s `warm` job now runs one leg per distinct `.terraform.lock.hcl` provider set among every managed stack of the merged commit, changed or not, up to 256 distinct locks, on the cells' runner, at most `max_parallel` at once, on every merge deploy whose detect passes, with or without cells. A leg looks the entry up and, on a miss, runs the stack's `tofu init -backend=false` through the cells' own init under that stack's environment variables, then saves the entry the cells restore; a save that stored nothing warns `Provider cache entry not saved`, naming the key. With no managed lock naming a provider, `warm` runs one tools-only leg that still saves the OpenTofu entry. `max_parallel` now caps `warm` too. `scripts/provider-cache-key` now builds the whole key for every site (`CONTRACT.md` §Terramate safeguards, `docs/troubleshooting.md`).
- **A cell-lock holder stacked on a pull request through a chain of pull requests now reads as stacked.** The holder's base branches are walked breadth first through every open or merged pull request of this repository, at any depth, up to 20 listing pages per holder, so `shipmate unlock <env> --evict` refuses it and the plan comment marks it; the holder's stacked line names a shortest chain (`stacked on this pull request through #<b>, #<c>`), and each cell line keeps the short marker. Nothing is stacked on a pull request whose head is the default branch, and no holder is read there. One eviction refusal names every holder that blocks it with its cause: a walk out of pages refuses with a reply saying commenting again refuses the same way and to retarget the holder to the default branch, or wait until it merges or closes, after which the eviction is not blocked by it, and a failed or malformed read alone keeps the "comment again" reply. A reply past 4,000 characters keeps the whole sentences that fit, or the first one cut to fit, and says the run log names the rest. The plan comment names a holder whose walk is cut short with `🔒 could not tell whether #<h> is stacked on this pull request (<reason>)`; it adds `; re-plan or try the eviction once its apply, auto and deploy runs have ended` when no holder blocks the eviction in its environments, else `; the eviction is blocked by #<a>`. `cell-lock` decides which holders block an eviction (stacked, or a walk out of pages) once, for `--evict` and the plan comment's commands section alike. An old merged pull request from a branch in the chain into the head branch also counts as a link, which fails closed; a closed, unmerged one is not followed (`CONTRACT.md` §Comment-ops, `docs/troubleshooting.md`).
- **`shipmate unlock <env> --evict` refuses while a holder's run may still apply.** After the stacked check, when a known holder has a lock to evict, it lists the live `workflow_dispatch` runs of the repository's `shipmate.yml` and refuses, releasing nothing, while one is an `apply` or `auto` run titled for a holder (any actor, any environment), or its title does not parse, or while a merged holder's deploy (`push`) run of its merge commit is live: until its `summary` job is listed `completed`, while any job but a `warm` leg is unfinished, or while a job is listed from another run attempt, whatever the consumer names its calling job; a failed jobs listing refuses, and a run listing no job yet refuses as not started. The reply is the retryable ``🔴 failed: could not evict the cell locks in `<env>`. This run's log has the error; comment again.`` naming every run found, linked, and every read that failed: a failed or incomplete listing, a failed holder read or an unusable merge commit also refuses, and a reply past 4,000 characters keeps the header and the lines that fit, ending `and <n> more line(s); the run log names every one`. The check is a point in time: a run dispatched in the last seconds, one changing status between listings, or one a page shift skips can be missed. Locks of an unknown holder are evicted as before. The evict App token now also requests `actions: read`, a subset of the App's `actions: write`, so no re-approval is needed. The remedies that name `--evict` (the lock refusal, the apply comment's locked and waiting lines, the plan comment's evict line and the deploy refusals) now say to wait for the known holders' apply, auto and deploy runs to end (`CONTRACT.md` §Comment-ops, `docs/troubleshooting.md`).
- **An apply check's `external_id` record is compact JSON without the fingerprint.** Nothing read the fingerprint there (the apply compares the artifact's `fingerprint.txt`), and `cell.json` no longer carries it either. The record fits GitHub's 255-character `external_id` cap; a record over it refuses the plan summary.
- **Each apply check reads `in_progress` while its wave runs, and every outcome is written back to it.** A new `waveN-release` job per wave flips the wave's App apply checks to `in_progress`, linked to the apply run, right before the wave. When the wave ends, a cell that applied completes `success`, linked to its job, with its plan title restored; any other cell returns to `queued`, titled `Failed: <first error line>` (linked to its job), `Cancelled`, `Not run` or `Not applied (<conclusion>)`, so it stays in the work queue and the gate stays pending. The plan summary is never rewritten. A completed duplicate check on the head is no longer written. A cell missing from the jobs listing of a wave that ran is retried instead of being read as not run; once the retries run out it takes a `success` any listing attempt saw, else the last outcome an attempt saw unless a later attempt listed its job without a conclusion, else no write, and the level fails. A pre-merge release or completion writes only `success` once its pull request has merged, so the release flips nothing. An apply run's re-run now refuses each cell with ``an apply is never re-run (run attempt '<n>'): comment `shipmate apply` ``, as only an `auto` run did before; its release jobs write no apply check, its completion jobs write only `success`, and a merge deploy's re-run is still allowed. A completion write other than `success` leaves a check another writer completed alone; a release flip reads no check first (an accepted limit, `CONTRACT.md` §Apply check lifecycle). The apply checks record their plan title in `external_id` from the next plan on; a check created before keeps its title when it completes, so one retitled `Failed: ...` keeps that title after a later success (`CONTRACT.md` §Apply check lifecycle, `docs/troubleshooting.md`).
- **A write refused by GitHub's secondary rate limit waits 60 seconds and retries.** Completing an apply check, creating one in the plan `summary`, and every gate write retry a write whose error names GitHub's secondary rate limit after a 60-second wait, logged as `::notice::waiting 60 s for GitHub's secondary rate limit, then retrying: command failed (1): gh api ...`. A primary-limit `API rate limit exceeded` does not wait. Each script process waits at most three times, then fails as before and the gate stays pending or held; the `summary`'s `refresh` after its final `pending` write warns instead. Before each retry the plan `summary` reads the gate again and stops when a newer plan run holds it; `hold` and `deploy` re-post after a wait with no re-check: a hold can overwrite a newer run's gate (a re-plan clears it), and a deploy verdict can overwrite a hold on the merged head, where the gate no longer gates a merge. Other API calls do not wait (`docs/troubleshooting.md`).
- **The gate writers of one head wait in a queue of up to 100.** A plan, apply or deploy `summary` waits behind the head's running writer instead of a later writer cancelling it while it is pending. A `summary` that arrives at a full queue is cancelled, and on a plan run `gate-hold` holds the gate. GitHub starts queued writers in arrival order but does not guarantee it. The reply for a commanded run whose `summary` was cancelled reads `[the <verb> run](<url>) posted no result: its summary was cancelled before it posted a result.`
- **The published `shipmate.yml` fence titles a dispatched run with its verb, pull request, head and command comment.** Its `run-name` reads `shipmate · <verb> pr=<pr_number> ref=<ref> comment=<comment_id>` on a `workflow_dispatch`, an input the dispatch omits rendering empty (`CONTRACT.md` §Check names); other events keep `shipmate · plan`, `release`, `comment` and `deploy`. The `comment=` slot holds the command comment's id from a new optional `comment_id` input, which a comment's dispatch sends. The fence's `unlock` job grants `pull-requests: write`. Re-pin `shipmate.yml` with `python <engine>/scripts/repin <consumer> <tag> --write-fence` after reading the diff it prints.
- **The apply runs of one pull request run one at a time.** A later `shipmate apply` or `auto` run waits until the earlier one ends instead of interleaving with it; up to 100 wait, in arrival order that GitHub does not guarantee, and one arriving at a full queue is cancelled. A run waiting on an environment's approval holds the queue for its pull request. A run cancelled while it waits gets the reply `[the apply run](<url>) was cancelled before it posted a result.` and leaves its apply checks and the gate as they were. (`CONTRACT.md` §Comment-ops, "One apply run per pull request").
- **An apply run cancels its pull request's apply runs that wait at an older head, and says what it waits behind.** A new `queue` job in `apply.yml`, before the run joins the pull request's apply queue, cancels an App-dispatched apply or auto run whose head is no longer the pull request's and that has not started (it waits in the queue) or waits only on an environment's approval; a run with a cell or `summary` running or waiting on its own concurrency group is kept. An `apply` run replies with one ⚪ notice: `[the apply run](<url>) waits for [an earlier apply run](<url>) of this pull request to finish.`, `... may wait for [an apply run](<url>) of this pull request that shipmate did not dispatch.`, `... cancelled [an apply run](<url>) of this pull request waiting at an older head (<short sha>).`, or, when the runs could not all be listed, `... may wait for an earlier apply run of this pull request; its apply runs could not all be listed.` The job writes only when its own run's actor and triggering actor are both the App's bot login, and a failed `queue` does not stop the apply. Both the cancel and the reply read the titled `run-name` above: a `shipmate.yml` without it gets `... could not all be listed.` on every apply and nothing cancelled, so re-pin it with `python <engine>/scripts/repin <consumer> <tag> --write-fence`; `shipmate doctor` reports a `run-name` that is not the published one (`CONTRACT.md` §Comment-ops, "One apply run per pull request").

- **A command comment gets 👀 when shipmate accepts it and 🚀 when a run claims it, and one run of a comment does the work.** Comment-ops writes 👀 on every command it accepts (`help` at once, `doctor` and `unlock --evict` once the commenter's permission allows them, `plan`, `apply` and `unlock` once authorized) and no longer writes 🚀. A comment's dispatch sends the comment's id as `comment_id`. A new `claim` job in `plan.yml`, and in `apply.yml` after `guard`, adds the App's 🚀 to the comment once: the run that creates it does the work, a run that finds it already there does nothing, and any other answer replies ``🔴 failed: could not claim this command for its run, so the command was not started. Comment it again.`` and does nothing. A failed App key check or token mint in `claim` fails the run with no reply. An autoplan, the replan and `auto` skip the claim, and `guard` refuses a `verb: apply` dispatch without `comment_id`. "Re-run all jobs" of the plan run that owns the comment plans again, since GitHub deleted that run's plan artifacts (the claim reads the earlier attempts' jobs, so its App token also requests `actions: read`); of a run that lost the claim, or of an apply run, it does nothing; re-running a run whose claim failed can start it, so comment again or re-run, not both. `unlock.yml`'s `guard` adds a display-only 🚀 with the job token and requests `pull-requests: write`. A `shipmate.yml` without the fence's `comment_id` input refuses every commented verb (HTTP 422), and one whose `unlock` job lacks `pull-requests: write` fails every unlock run at startup; `shipmate doctor` reports both, and the re-pin above fixes both (`CONTRACT.md` §Comment-ops, "Reactions and the comment claim").
- **A comment's dispatch whose response was lost is retried unless this command's run is listed.** Before each retry the engine reads `shipmate.yml`'s runs back to the first attempt, each second until 10 seconds after the failed attempt, and stops only at a `workflow_dispatch` run the App dispatched whose title names this verb, pull request (or, for `unlock`, ref) and comment id; any `workflow_dispatch` run created since the first attempt no longer stops it. The notice reads ``⚪ the dispatch answered with an error, but this command's run is listed in the Actions tab, so it was not dispatched again.`` `auto` and the replan keep the earlier rule (`CONTRACT.md` §Comment-ops).
- **A dispatch refused by an older `shipmate.yml` names the remedy in its reply.** For `Unexpected inputs provided` the failure reply ends with the `python <engine>/scripts/repin <consumer> <tag> --write-fence` command; for a missing file or `workflow_dispatch` trigger it says `docs/getting-started.md` publishes the file. The auto apply reply carries the same remedy, ``🔴 failed: auto apply not started: the dispatch failed. <remedy>``, and the remedy is also an `::error::` line in the dispatching run's log (`docs/troubleshooting.md`).
- **A commanded plan whose `facts` job failed replies.** It gets ``🔴 failed: [the plan run](<url>) ended before it posted a result; the reason is in that run's log.``, posted to the dispatched pull request number that `claim` checked (`CONTRACT.md` §Outcome reply).
- **An apply run's `review` tells a missing pull request from a failed read.** A pull request GitHub answers `NOT_FOUND` for refuses with `Pull request #<n> does not exist in this repository; nothing applies.` and no reply, as a null one did; any other failed read refuses with ``Could not read pull request #<n> (gh exited <rc>); nothing applies. Comment `shipmate apply` on the pull request again.`` and gets the outcome reply (`docs/troubleshooting.md`).

### Fixed

- **`scripts/register-app` converts the manifest code with a direct HTTPS POST instead of a `gh api` command line.** The single-use code no longer reaches a subprocess argv; every failure after the POST refuses with the code scrubbed and says that a spent code needs the App deleted and registered again (`docs/github-app.md` lists the HTTPS prerequisite).

## [0.55.1] — 2026-11-12

Tags `b20df00`.

### Added

- **A public repository needs a repository Actions event policy allowing shipmate's events.** From 2026-12-02 GitHub blocks `pull_request_target` in a public repository without one, so no autoplan or `release` run starts: the run ends `startup_failure` with no job and creates no new plan check, comment or gate status (earlier results on the head may remain). A private or internal repository is unaffected. GitHub's documentation says the policy allows the events; a run under the block with the policy in place is not yet observed. `docs/getting-started.md` §Allow shipmate's events on a public repository gives the settings and a read-back command; `docs/hardening.md` row 22 and `docs/troubleshooting.md` cover the symptom and the trade-off. Consumer action on a public repository: create the policy for `.github/workflows/shipmate.yml`, enforcement active, allowing `pull_request_target`, `issue_comment`, `push` and `workflow_dispatch`.
- **`scripts/onboard` reports the event policy.** Its checklist item `a repository Actions event policy allows shipmate's events (public repository)` is `ok` on a private or internal repository. On a public one it reads the repository's policies: `ok` when an active policy for `shipmate.yml` allows every event and every such policy does; `todo` otherwise; `cannot check` on a failed read, a list longer than its one page of 100, or a policy naming a workflow path pattern (an `include` or `exclude` path that is not a non-empty run of letters, digits, `.`, `_`, `/` and `-`) or no workflow path to include. It does not read an organization or enterprise policy, and creates nothing.

### Changed

- **A retry is logged as a notice, not a warning**, so `shipmate doctor` no longer lists a recovered retry among a head's warnings.
- **Each run resolves the Terramate and OpenTofu versions once, in its detect job.** `actions/setup` takes `resolve: "true"` in a detect job, which outputs the pair as `tools`, and `versions` in a cell, which installs that pair and reads neither the table nor `VERSIONS`; `apply-env-level.yml` takes a required `tools` input. A `tools` merge during a run no longer gives it two OpenTofu versions, and no cell makes the table's contents-API read. A `setup` call with neither or both inputs, or an invalid `versions`, refuses before any download.
- **Plan `detect` checks a pull request's own `tools` before merge.** `actions/build-matrix` takes the default branch's `tools` from `setup`, refuses, under the prefix `the pull request head's .github/shipmate-config.yml: `, a head config that `setup` would refuse on the default branch (one that `env-config.load_config` refuses: invalid YAML, a top level that is not a mapping, a `layout` that is not a string, or a variable reference in a setting that accepts none), an invalid head `tools`, or a head config path that is a directory or resolves through a symlink, and downloads and verifies the checksum file and signature of each tool version the head changes, installing and running nothing. A typo or an unreleased version fails that pull request's plan instead of every plan after the merge. The rest of the head's table, such as its environments, `needs` and identities, is not checked before merge: plan `detect` reads those from the default branch.
- **A deploy run has a `warm` job**, which runs only on a deploy with no cells (on a deploy with cells, each cell that reaches its `setup` step saves the entry) and installs OpenTofu at the versions `detect` resolved, saving the cache entry for the deploy runner's operating system and architecture; a plan cell on another runner type still misses. The deploy run waits for it, so it holds the deploy concurrency group for up to 15 minutes. Its failure shows on that job only: no job, the gate, the cells or the lock release read it, and the run's conclusion ignores it.
- **A failed download names the URL that answered.** The line reads `<url> answered HTTP <code> from <answering-url> (curl exit <rc>)[; <remedy>].`, the remedy present where the step has one, the answering URL taken after redirects with its query removed, and each attempt stops after 600 seconds.

### Fixed

- **A merge deploy that runs no cell saves the OpenTofu cache entry.** A merge that changes no stack, such as a `tools.tofu` bump, left the new version's entry missing until the next apply, drift or deploy cell, so every plan cell downloaded OpenTofu until then.
- **`setup`'s verify and install steps write the `refusal` output on every failure**, its lines joined into one. The `detect` jobs of `plan.yml` and `apply.yml` read it, so a failed verify or install there reaches the gate description or the apply result comment; any other job's shows only in its log. A command that fails without a reason of its own writes one naming the step and its exit code. A curl older than 7.71 names its remedy in the install steps too.
- **A corrupt or stale tool cache entry costs a download instead of failing the job.** A restored release directory that is a symlink or not a directory, a restored file that is a symlink, and a restored archive `sha256sum` cannot read are removed and downloaded again.
- **The OpenTofu verify stops its GnuPG daemons.** The `gpg-agent` its temporary keyring started kept running after the step; it and any other daemon of that keyring are now stopped and the keyring removed whether the step passes or fails, and a failure of either never fails the step. A runner that verifies OpenTofu needs `gpgconf` beside `gpg`.
- **An apply cell looks up a saved state entry again before reporting it not saved.** When the first exact-key lookup misses, `actions/state` looks up the same key up to four more times, about 3, 10, 20 and 30 s after the miss; a save that stored nothing still fails the cell, and a failed, cancelled or skipped save reports at once.
- **The engine's Python scripts retry a transient GitHub API failure on most reads whose failure would fail the job.** A 5xx, a dropped connection or a truncated body is retried twice, 2 and 5 seconds later; the pull-request, cell-lock, merge-to-pull-request mapping, plan-comment listing and drift default-branch head reads are among them. Most of `scripts/onboard`'s reads retry the same way. A read that stays single-attempt shows no retry notice above its `command failed` annotation.
- **`shipmate unlock <env> --evict` releases only locks on cells the pull request still applies, and refuses, releasing nothing, when a holder is stacked on the pull request.** It targets the cells whose apply check is pending on the head, failed and cancelled ones included; a cell that applied or had no change keeps its holder's lock. Before any delete it reads each holder's pull request: one that is open with this pull request's head branch as its base refuses the whole command with a `🔴 refused:` reply, `` #<h> is stacked on this pull request and holds <n> of its cell(s) in <env>; applying this pull request after evicting it would overwrite what it applied. Retarget #<h> to <default branch> and merge it first, or close it, which releases its locks. ``, and a holder that cannot be read refuses with `could not tell whether #<h> is stacked on this pull request: <cause>` in the `🔴 failed:` reply. The empty reply reads ``no lock held by another pull request on a cell this pull request still applies in `<env>` ``.
- **The plan comment's commands section omits the eviction where it would refuse, and says what applying after it may overwrite.** An environment with a stacked holder of a changed cell gets no `shipmate unlock <env> --evict` line; any other reads ``Comment `shipmate unlock <env> --evict` to release the locks #<a> and #<b> hold; applying this pull request after that may overwrite what they applied to <env>.``
- **The remedy for a cell another pull request holds says to wait for the holder to merge or close and re-plan, and names eviction only for a holder that has already merged or closed, or that is unknown.** `cell-lock acquire`'s refusal and the apply comment's locked and waiting lines read ``wait for #<n> to merge or close, then re-plan. If #<n> has already merged or closed, comment `shipmate unlock <env> --evict` ``, which covers a holder whose refused deploy kept its locks; for an unknown holder they offer ``comment `shipmate unlock <env> --evict` `` at once. For an open holder that is not stacked, in an environment where no holder is stacked, the plan comment's commands section still offers `shipmate unlock <env> --evict` and says what applying after it may overwrite. A waiting line whose blocker the base also changed ends `the base also changed it; update the branch from the base and push`; when the blocker is also locked, it follows the lock's remedy as a separate, capitalized sentence.
- **A refused merge deploy's remedy states what eviction may overwrite.** `deploy-detect`'s `deploy refused: <n> pending cell(s) are locked by another pull request` and a deploy cell's `its cell lock is held by <who>, not by this deploy's pull request` end with ``Open a pull request that changes these stacks. Comment `shipmate unlock <env> --evict` on it to release the locks <who> hold(s); applying it after that may overwrite what <who|they> applied to <env>. The eviction releases only locks on the new pull request's pending cells in <env>, any holder's, so wait for any holder still open to merge or close first. Then apply it.``, one such pair per environment (`this stack` in the cell's refusal). `docs/troubleshooting.md` §A merge deploy refused orders the recovery: wait for an open holder, update the branch once one merged, then evict and apply.
- **A merge deploy maps a push only to the pull request that merged it.** `deploy-detect` takes the pull request whose `merge_commit_sha` is the pushed commit; when `commits/<sha>/pulls` lists pull requests but none records it, the deploy runs as a push with the warning `could not map <sha> to the pull request that merged it: #<n> contains it but none records it as its merge commit; deploying it as a push to <branch>`, instead of deploying an earlier merged pull request's plans.

### Security

- **The engine judges only the `shipmate / gate` statuses the shipmate App's bot user created.** A status of that name posted with another token, such as a workflow `GITHUB_TOKEN` granted `statuses: write` or a personal access token, cannot hide a hold from a gate refresh or stop a plan run as a newer run's hold. Each `scripts/gate-status` invocation that lists the gate statuses (`newest`, `refuse-newer`, a `refresh` that reaches its hold check, a `post` whose write retries) first reads the bot user, `users/<slug>[bot]`: one more API read. No consumer action.
- **The plan, apply and unlock cells leave no copy of the job's git token in their checkout.** Treat the job token as held by the pull request's code all the same; `docs/hardening.md` §What pull-request code holds states what pull-request code holds in each job that runs it and when each runs without anyone's approval. Consumer code in one of those cells, such as an `external` data source or a wrapper script, that ran authenticated `git` against `origin` through the persisted token fails on a private repository: give that code a credential of its own through `SHIPMATE_SECRETS`.

## [0.55.0] — 2026-11-09

Tags `e2c1771`.

### Added

- **A `shipmate plan` comment names each earlier autoplan run whose checks still read red on the head**, one line per run under the verdict: `⚪ <n> check(s) from autoplan run [#<run>](<url>) still read red on this head; this run's plan supersedes them, and they stay until a push plans a new head or a re-run of that run replaces them.`
- **The plan comment names a lock holder stacked on this pull request.** A changed cell whose holder is open and has this pull request's head branch as its base ends `🔒 locked by #<n>, stacked on this pull request`; one line per such holder under the verdict, lowest first, reads `🔒 #<n> is stacked on this pull request and holds <k> of its changed cell(s); merging this pull request first makes its deploy refuse. Retarget #<n> to <default branch> and merge it first.`; and a pending gate reads `stacked #<n> holds <k> cell(s); retarget it to <default branch> and merge it first`. `actions/pr-facts` emits the head branch as `head-ref`, and the plan run's `summary` reads each holder's pull request once.
- **A dispatched apply, `auto` included, or a `shipmate plan` run that ends without posting its result replies on the pull request**, from a new `outcome` job in `apply.yml` and `plan.yml` (bound to `shipmate-engine`, on `ubuntu-slim`). The reply links the run and reads `🔴 refused: its review check stopped [the apply run](<url>) before any cell applied; the reason is in that run's log.`, `🔴 failed: [the apply run](<url>) was cancelled before it posted a result.`, `🔴 failed: [the <verb> run](<url>) posted no result: a newer run for this head replaced its summary.` (for `apply` followed by ``  Its cells' results are on their apply checks. ``) or `🔴 failed: [the <verb> run](<url>) ended before it posted a result; the reason is in that run's log.` A cancelled `shipmate plan` run does not reply: a push's autoplan answers it, except on a draft pull request, and a manual cancel gets no answer. An apply run whose `guard` failed, a plan run whose `facts` failed, and a run that failed at startup do not reply either. A refused `review` replies unless it read the pull request as missing or not open, and never in an `auto` run.

### Changed

- **`shipmate doctor` posts each report as a new comment and minimizes the earlier ones as outdated**, as the plan comment does, instead of rewriting one comment in place.
- **The plan comment gives every environment with a changed cell that has plan text a fold-out before any environment gets a second one.** Each environment's first changed cell with plan text gets an equal share of the room left after the cell lines, then what is left goes in comment order to every changed cell still without a full fold-out, so a later environment's only change no longer renders as a bare line.
- **Each apply check completes in the job after its wave, and no apply check reads in progress.** `apply-env-level.yml` gains `wave0-complete` … `wave7-complete`, each completing its wave's checks; `complete` then completes the whole level again, and alone completes a cancelled wave's checks. `snapshot` still fails before any wave when the App key is missing, revoked or wrong.
- **The plan comment folds OpenTofu's `Objects have changed outside of OpenTofu` note into one line**, `ℹ️ <n> object(s) changed outside OpenTofu; the full note is in this cell's apply check.`; the apply check and the step summary keep the full note.
- **The plan comment's `shipmate commands` section names ``shipmate apply <env>`` for each `apply_mode: targeted` environment holding a changed cell**, and the bare `shipmate apply` once, at the first changed environment that is not targeted, all in apply order; that line reads ``Comment `shipmate apply` to apply the other environments.`` when a targeted line renders and ``Comment `shipmate apply` to apply this plan.`` otherwise. `build-matrix` emits the table's targeted environments as `targeted_envs`, which `actions/summary` reads as `targeted-envs`.
- **The merge deploy refuses to apply over another pull request's cell lock.** `deploy-detect` refuses the whole run with `deploy refused: <n> pending cell(s) are locked by another pull request`, naming each holder and every pending cell, applies nothing, and, when the deploy mapped the merge to its pull request, the deploy's lock release then releases the merged pull request's locks on its pending cells too. A deploy wave cell whose lock another pull request took after `detect` refuses with `its cell lock is held by <who>, not by this deploy's pull request`. Both name one recovery: open a pull request that changes the stacks, comment `shipmate unlock <env> --evict` on it, then apply it.
- **A lock whose holder cannot be read reads `an unknown holder` on every surface**: the plan comment, the apply result comment, the waiting remedy and the eviction reply, where it read `an unreadable lock`, and both new deploy refusals.
- **The curl downloads in `actions/setup` retry until 120 seconds have passed instead of three times.**
- **`actions/setup` installs OpenTofu with its own curl download, verified against the signed `tofu_<v>_SHA256SUMS` like Terramate's**, so consumers may drop `opentofu/setup-opentofu@*` from their allowed actions. A failed install reads `OpenTofu install failed` (`docs/troubleshooting.md`).
- **`actions/setup` caches each tool's release files per version, runner OS and architecture, and re-verifies every restored file**; a file that fails is downloaded again with the warning `Tool cache entry failed verification`, naming the entry's `gh cache delete` command. Plan and unlock runs only restore, through `setup`'s new `cache-save` input; entries come from apply, deploy and drift runs.
- **`shipmate plan` and `shipmate apply` post no started reply**; the `🚀` reaction acknowledges them. `shipmate unlock` keeps its started reply. Nothing collapses a reply any more.
- **Every plan run that writes the plan comment, except a quiet nothing-changed one, posts a new one and minimizes the App's earlier ones as outdated**, so each plan sits after the push or command it answers. A failed minimize warns `could not minimize an earlier shipmate comment of pull request #<n>; it stays visible: <error>`. A nothing-changed run with no doctor warning, unmanaged or lost pairs line or `shipmate plan` command posts none: it rewrites the newest visible plan comment in place and minimizes the others, and writes nothing when none is visible. `scripts/upsert-comment` gains `--new`, and `--update-only` now PATCHes the newest visible plan comment.
- **The plan comment's log lines drop "sticky"**: the step `Upsert sticky comment` is `Write the plan comment`; `the pull request was a draft when this run started and was not planned; the plan comment was left as it is`; `::warning::the plan job was cancelled, so this run writes no final gate; the plan comment was left as it is`; `::warning::the plan comment does not say why the gate is held; the gate description says it`; `::error::could not list this pull request's comments, so no plan comment was written; re-plan this pull request (comment shipmate plan or push)`; `::error::could not read the head of pull request #<n>, so no plan comment was written; re-plan this pull request (comment shipmate plan or push)`; and `::error::could not write the comment: <error>`, which the doctor report's write shares.

### Fixed

- **A dispatch that fails with a server or network error is retried twice unless a run may have started, and the reply says which**: a comment's `plan`, `apply` or `unlock`, the `auto` apply and the live-head plan alike. Before each retry the engine lists `shipmate.yml`'s `workflow_dispatch` runs and stops when one was created since five seconds before the first attempt (`CONTRACT.md` §Comment-ops).
- **A merge deploy whose `commits/<sha>/pulls` stays empty finds its pull request among the 100 most recently updated closed pull requests of the branch**, matched on `merge_commit_sha` with `merged_at` set. With no match it warns `could not map <sha> to a merged pull request (...); deploying it as a push to <branch>` before it deploys as a push.
- **A plan run whose pull request has moved past its head no longer writes its plan comment, apply checks or final gate there, and dispatches a plan for the live head when no autoplan run of it is unfinished or succeeded.** A move seen before the publish hold writes nothing and ends green with `::notice::pull request #<n> has moved past <sha>; this run writes no comment, apply check or gate on it`; a move seen at the comment write leaves any publish hold it already wrote (whose text says to re-plan) and any mirrored checks, writes no comment, apply check or final gate, and ends green with `::notice::pull request #<n> has moved past <sha>; its plan comment was not written`. When the pull request is open, the live head is not a draft and has no autoplan run unfinished or succeeded (for example, a re-run of the stale run cancelled its autoplan), it dispatches `shipmate plan` with `::notice title=dispatch::pull request #<n> moved to <sha>, which has no unfinished or succeeded autoplan run; dispatched shipmate plan (on demand, so no auto apply follows it)`. A failure on that path warns with the remedy `comment shipmate plan`, or to check the Actions tab first when the dispatch may have started a plan.

## [0.54.0] — 2026-11-01

Tags `5698f17`.

### Added

- **`tools` in `.github/shipmate-config.yml` chooses the Terramate and OpenTofu versions every job installs**, each `X.Y.Z` at or above the floor in the engine's `VERSIONS`, read from the default branch; an absent tool installs the engine's default. A merged `tools.tofu` change invalidates every plan awaiting apply, as a re-pin that moves the default does.
- **`actions/setup` verifies every Terramate and OpenTofu download against the release's signed checksum file**, with signer keys committed in the engine (`keys/`), and refuses on any failure. `setup` needs `gpg` and `base64` on the runner (`CONTRACT.md` §Runner prerequisites).
- **An apply of a plan another OpenTofu version made fails with the re-plan remedy** beside OpenTofu's `plan files cannot be transferred between different versions`.
- **A `setup` refusal reaches the gate and the apply result comment**: a failed resolve or verify step (a missing runner tool, a checksum-file download, the signature or signer check, or a missing checksum line) is the plan `detect` job's `refusal`, so it becomes the `shipmate / gate` description, and the apply `detect` job's, so the apply result comment shows it. A failed `Install Terramate` or `Install OpenTofu` step writes no refusal.
- **`shipmate doctor` lists each tool's version and its source** (`tools` or `VERSIONS`) under `tool versions every run installs, from the default branch`.
- **A stack tagged `shipmate/local` and no `env/*` tag is kept out of CI on purpose**: no unmanaged notice, plan comment line, lost-tag warning or `scripts/onboard` item names it, and a stack carrying it beside an `env/*` tag refuses the run (`CONTRACT.md` §Tag grammar).

### Changed

- **A level's apply checks read in progress while it applies, and queued again if it ends without completing them.** `apply-env-level.yml`'s `snapshot` job binds `shipmate-engine` and fails before any wave when the App key is missing or the App token cannot be minted.
- **The publish hold's description says it holds the gate only while its plan run publishes, and to re-plan if that run has ended**: `Plan run <id> holds this while it publishes; if that run has ended, re-plan (comment shipmate plan or push)`.
- **Each changed cell's `apply / <stack> / <env>` check shows its plan and counts**: the title is the plan's `+a ~c -d`, the summary the plan in a `diff` fence, cut at 65,535 UTF-8 bytes with a link to the plan run, whose plan job's raw log has the full plan. The plan stays on the check after it is applied.
- **Every job that runs `setup` reads `.github/shipmate-config.yml` from the default branch** with one contents-API read on its `GITHUB_TOKEN`, which needs `contents: read` (every engine job that runs `setup` grants it), and parses it with `python3` ≥ 3.12 and PyYAML (`CONTRACT.md` §Runner prerequisites). A table that cannot be read or parsed now also fails the jobs that did not read it before: plan cells, drift cells, apply waves and unlock cells.
- **`apply-cell`'s re-plan remedies read `Re-plan (comment shipmate plan or push), or after the merge open a new pull request touching the stack.`**: the refusals for a plan without a planned-commit record, a plan of another commit, a fingerprint mismatch, a plan that does not render to its reviewed text, and a plan another OpenTofu version made. A plan-text digest that never reached the cell ends `Re-pin every engine reference to one commit. Then re-plan (comment shipmate plan or push), or after the merge open a new pull request touching the stack.` The cell summary's blocked reasons for these refusals carry the same remedy.
- **A plan cut in the plan comment links the pull request's Checks tab** (`see the cell's apply check in the Checks tab`) instead of the cell's plan check.

## [0.53.1] — 2026-10-30

Tags `639755d`.

### Fixed

- A transient `gh` failure (a 5xx, a dropped connection, a truncated body) of a `shipmate / gate` read or write or a check-run listing is retried twice, 2 and 5 seconds apart, each retry with a warning. Before retrying its write, the plan summary re-checks for a newer run's hold, and a gate refresh for any hold.
- **A plan comment says why no `auto` apply follows an autoplan not started by a push.** When an autoplan of a pull request that is not a draft was not started by a push (marking it ready, reopening it or another non-push event started it, or its event could not be read) and changes a cell of an `apply_mode: auto` environment that no other pull request locks, the comment carries ``⚪ auto apply not started: <reason>; push a commit, or comment `shipmate apply`.`` under its verdict. The `summary` job reads the `auto` environments from `detect`'s new `auto_envs` output instead of reading the table again.
- **The plan comment's `shipmate commands` section names ``shipmate unlock <env> --evict`` for each environment holding a changed cell it marks `🔒 locked by`**, beside `shipmate apply`, which applies nothing for a locked cell.
- An `apply_mode: auto` apply's result comment says, under its verdict, that the run was dispatched as an auto apply, and names the login that triggered its autoplan when `detect` admitted that login.

## [0.53.0] — 2026-10-29

Tags `b8cb366`.

### Changed — BREAKING

Re-pin in one commit (`docs/releasing.md` §Re-pin a consumer): run `python <engine>/scripts/repin <consumer> v0.53.0 --write-fence`, rename the table keys below in `.github/shipmate-config.yml`, and grant the App `contents: write` before the re-pin merges. `--write-fence` writes nothing when the push trigger holds more than one plain branch (exit 2): then apply the diff it prints to `shipmate.yml` by hand.

- **The `shipmate.yml` fence changes, and `scripts/repin --write-fence` writes it.** The `plan` job's `cancel-in-progress` becomes `${{ github.event_name == 'pull_request_target' && github.event.action != 'ready_for_review' }}` (`shipmate doctor` does not compare it). The `pull_request_target` types gain `closed`, the `plan` job's `if:` excludes `closed`, a new `release` job calls `release.yml` on `closed`, and `run-name` names it `release`. The `verb` input gains the option `auto`, a new `auto` job calls `apply.yml` with `auto: true` on `verb: auto`, and the `apply` and `auto` jobs grant `pull-requests: read`, which every apply needs: each wave cell reads the pull request, and the `auto` form's `detect` does too. Without the grant every `shipmate apply` run fails at startup. `shipmate doctor` compares seven job `if:` expressions, keyed by job id.
- **The App needs `contents: write`, to write the cell lock refs.** Change the App's Contents permission from Read-only to Read and write and accept the installation's pending permission request (`docs/github-app.md`). Without it every `shipmate apply` refuses at its `lock` job, and the `release` job, the merge deploy's lock release and `shipmate unlock <env> --evict` fail.
- **Environment table keys are renamed; the old spellings refuse as unknown keys, whatever their value.** Rename them in `.github/shipmate-config.yml` in the re-pin commit, and delete an old key set to its default (`shared: false`, `gated: true`, `explicit: false`):
  - `shared: true` → `split: false`
  - `gated: false` → `review: false`
  - `explicit: true` → `apply_mode: targeted`
  - `tf_vars:` → `vars:`
- **The `apply-all-detect` log notice renames its fields** `excluded_explicit`, `skipped_after_explicit`, `applied_ungated` to `excluded_targeted`, `skipped_after_targeted`, `applied_exempt`. Update anything that parses the notice.
- **A runner that runs an `apply_mode: auto` detect needs `git` ≥ 2.38** (`git merge-tree --write-tree`; `CONTRACT.md` §Runner prerequisites). GitHub-hosted runners carry it; check a self-hosted runner's `git --version`.

### Added

- **A cell an open pull request applies is locked to it until it merges or closes; another pull request's apply leaves that cell pending and names the holder.** The lock is a git ref per cell, `refs/shipmate/locks/<env>/<key>`, taken by a new `lock` job in `apply.yml` before the first env-level and released by the new `release.yml` on close, by the merge deploy's `summary` once a cell applies, or by eviction. The merge deploy ignores locks. A cell another pull request takes between `detect` and `lock` refuses the whole run; commenting `shipmate apply` again recomputes.
- **Each pre-merge apply cell, on every apply form and a "Re-run failed jobs" included, runs a pre-apply check before its cloud credentials.** It refuses a cell whose lock the pull request no longer holds, and a pull request that closed or whose head moved since `detect`, with ``apply aborted for `<env>` / `<stack>`: <why>`` (`CONTRACT.md` §Cell locks).
- **`shipmate unlock <env> --evict` releases the cell locks other pull requests hold on this pull request's cells in `<env>`, and comments on each holder's pull request.** It needs write access and dispatches nothing. Bare `shipmate unlock <env>` still releases only an OpenTofu state lock.
- **The plan comment ends a changed cell's line with `🔒 locked by #<n>` when another pull request holds its lock**, or `🔒 locked by an unreadable lock` for a lock whose holder cannot be read. A failed lock read there warns and marks nothing.
- **`shipmate doctor` reports `shipmate.yml` `pull_request_target` types that differ from the fence's**, naming what each missing type loses and any extra type.
- **The apply result comment names each lock holder: ``🔒 locked by #<n>: <cells>. Wait for #<n> to merge or close, then re-plan, or comment `shipmate unlock <env> --evict`.``**, counts `N locked` in the verdict, and gives a waiting cell whose blocker is locked the lock's remedy.
- **`apply_mode: auto` applies an environment after its autoplan, with no comment.** The entry must also hold `review: false`. After a complete autoplan of a ready pull request that changes a cell of an `auto` environment, the plan run's `summary` dispatches `verb: auto`, and the `auto` run applies the `auto` environments' pending cells, authorized as the pusher's write access. It refuses unless it runs as the shipmate App, the pull request is mergeable at the dispatched head, and every cell it applies records the head's newest autoplan; it holds a cell whose stack the merge of the base into the branch changes, directly or through a module, or removes files in, never for a base change the branch already holds (`overlap=<n>` in the apply-all-detect notice; a merge conflict refuses the run; the runner needs `git` ≥ 2.38), skips an environment whose `needs` predecessor does not fully apply, and leaves other environments to a bare apply. Each of its wave cells also refuses on a re-run (run attempt above 1), a draft pull request, a pusher who no longer passes the pusher check, a moved base branch, a newer autoplan of the head, or a newest plan record that names another run or no push event action. A failed dispatch replies `auto apply not started`. `CONTRACT.md` §`apply_mode: auto` has every condition, `docs/troubleshooting.md` every refusal.
- **`shipmate doctor` names each `apply_mode: auto` environment after the `apply_mode` line**, since a push to a ready pull request applies it after a complete autoplan, with no approving review and no comment. The line is absent when no entry sets `auto`.

### Changed

- **Bare-apply comment line `left pending (explicit)` reads `left pending (targeted)`.**
- The review-exempt reply to a targeted `shipmate apply` and the matching apply-log notice say `review-exempt` and `review: false` where they said `ungated` and `gated: false`; the no-review notice names `review: true`; `onboard` labels shared environments `shared (split: false):` where it printed `shared:`.
- **A `shipmate plan` dispatch queues behind a plan run of the same pull request in flight instead of cancelling it, so a draft run started before the comment no longer ends cancelled.** A push, open or reopen run, or a re-run of one, still cancels.

### Fixed

- **A bare `shipmate apply` that applied nothing but left a `targeted` or skipped environment pending reads `⚪ nothing applied, the pending environments wait on the lines below`, not `🟢 no pending applies`.**
- **The partial-publish refusal names every cause it finds for a run, and its remedy follows the pull request's state.** A record with no planned cell count is named beside a count mismatch or disagreement in the same run. While the pull request is open it offers re-running the failed jobs or a push; the merge deploy offers a new pull request touching the stacks.

## [0.52.0] — 2026-10-24

Tags `2ecf618`.

### Changed

- **A dispatched `shipmate plan` or `shipmate apply` run collapses the started reply that links it as outdated once it posts its result.** The plan run collapses it after writing its gate, when its sticky comment was created or updated; the apply run after posting its result comment. A run that posts no result keeps the reply (`CONTRACT.md` §Comment-ops). A `shipmate plan` that plans no cell posts the `⚪ nothing planned` comment.

### Fixed

- **A branch behind its base plans only the stacks its own commits change, not stacks only the base changed.** Plan detect diffs from the merge base of the pull request's base and head. A stack both changed still plans against the base's applied state, so its plan shows the base's change reverted: update the branch from the base before applying it.
- **`repin` prints `pins updated <file>` and `pins unchanged <file>`, naming what each line measures, and only for a file holding an engine ref.**

## [0.51.0] — 2026-10-21

Tags `7d46d73`.

### Added

- **`python <engine>/scripts/repin <consumer> <tag> --write-fence` writes the release's fence over a differing `shipmate.yml`, after printing the diff of what it replaces.** It keeps the file's push branch and replaces every other differing line, a changed `runs_on` or secret mapping included. When `shipmate.yml` is absent, or differs and its push trigger holds anything but one plain branch, it re-pins every workflow file but does not overwrite `shipmate.yml`, and exits 2. `scripts/onboard`'s `differs beyond its pin` line names the flag.
- **`command_hints: true` in `.github/shipmate-config.yml` ends a plan comment with a folded `shipmate commands` section.** Only on a plan comment whose gate is not held, with a changed cell, on a pull request that is not a draft, and when the section fits the comment budget without shrinking a cell. Off by default; read from the default branch, so re-pin to `v0.51.0` before adding it: an older engine refuses the key.

### Changed

- **The fence's `plan` job no longer cancels a run in flight when the pull request is marked ready for review; the ready run queues behind it.** Re-pin `shipmate.yml` with `python <engine>/scripts/repin <consumer> v0.51.0 --write-fence` after reading the diff it prints, or reconcile the two lines by hand (the `cancel-in-progress` line and the comment above it).

### Fixed

- **A plan's `detect` names why its formatting and codegen checks failed instead of "change detection did not succeed".** Unformatted HCL and stale generated code annotate up to nine files with their remedy (`run terramate fmt`, `run terramate generate`); the held comment names the first failing check's files (fmt's first), up to ten, and the command to run, and the gate as much of that as its 140 characters hold. An evaluation error names `terramate generate`'s first error; a tool that exits otherwise names its output, and one that does not start names the OS error.
- **Every cell's `terramate run`, its `run.env` check included, runs with `--quiet`, so terramate's `Entering stack` and `Executing command` lines leave the job logs and the apply result comment's log.**

## [0.50.0] — 2026-10-21

Tags `5e8bde1`.

### Changed — BREAKING

- **Caller jobs are named for their verb and every cell job name ends in the stack: plan checks read `plan / <env> / <stack>` (and `plan / facts`, `plan / detect`, `plan / summary`), apply and deploy cell jobs `<caller> / L<n> / <env> / <stack>` without the inner `apply`, drift cells `sweep / <env> / <stack>` and unlock cells `unlock / <env> / <stack>`.** In `shipmate.yml` set `name: plan` on the `plan` job, `name: comment` on `comment-ops` and `name: deploy` on `deploy`, and in each drift file `name: sweep` on the `drift` job (`scripts/repin` diffs `shipmate.yml` only); then push a commit to each open pull request so its plan checks carry the new names.
- **The secret `SHIPMATE_PLAN_PASSPHRASE` is renamed `SHIPMATE_ENCRYPTION_KEY`; it encrypts plan artifacts and cached local state.** Run `gh secret set SHIPMATE_ENCRYPTION_KEY` with the old secret's value (the same value keeps cached state readable), delete `SHIPMATE_PLAN_PASSPHRASE`, and rename the mapping under `secrets:` in `shipmate.yml` and in every drift file (`scripts/repin` diffs `shipmate.yml` only). A cell refuses a GitHub variable named `SHIPMATE_PLAN_PASSPHRASE`, as it does one named `SHIPMATE_ENCRYPTION_KEY`.

### Fixed

- **The missing-encryption-key refusal reads `SHIPMATE_ENCRYPTION_KEY is not set or is empty`, since it also fires on an empty value.**
- **The shared-head apply refusal names each cell's plan run beside its pull request, and the partial-publish refusal offers re-running the plan run's failed jobs only when every named run published fewer apply checks than its one planned cell count.**
- **A drift sweep fails its `detect` job when it cannot read the default branch or reads it empty, instead of skipping every sweep job green.**
- **Plan, apply and drift cells run `tofu show` inside `terramate run`, so a `run.env` `TF_DATA_DIR` reaches it.**
- **A failed `tofu init` is annotated with OpenTofu's first error; the `gh cache delete` remedy appears only for a provider install failure after a cache hit.**
- **A plan run whose `summary` finds that a newer plan run holds the gate ends green at its hold step with the newer-run refusal as a notice, so re-running a cancelled autoplan clears its checks; a plan run of the same pull request that starts while the re-run is in flight cancels the re-run instead.**
- **A held plan comment shows each failed cell's first OpenTofu `Error:` from its `init` or `plan` log in a fence under its line, from the cell's latest attempt that failed inside plan-cell, labelled `recorded by attempt <n> of this run` when an earlier attempt recorded it. Any other plan-cell failure, one whose `init` and `plan` logs hold no OpenTofu `Error:` diagnostic, records an empty error. When an attempt uploads no error file (it failed before plan-cell ran: checkout, setup, credentials; it was cancelled or timed out; or the error write or upload step failed), the cell keeps the error an earlier attempt recorded, if any.**

### Changed

- **`docs/aws.md` §Runner choice gives the true reason the drift `issues` job stays on the `runs_on` runner: an `ubuntu-slim` job stops at 15 minutes, and the work of `issues` grows with the sweep's drifted cells and the repository's open drift Issues. `v0.49.1` said its runtime had no bound under rate limits.**
- **OpenTofu 1.13.1 replaces 1.12.4.** A plan made on 1.12.4 is refused at apply, so push a commit to each open pull request to re-plan it.
- **A plan comment for a run that planned no cell headlines `⚪ nothing planned` instead of `🟢 no changes`.**
- **Repository-settings warnings (gate ruleset, review rule, `CODEOWNERS`) no longer post a plan comment for a pull request that changes nothing; a plan comment names the count of the other `doctor` warnings and links the run.**
- **The plan and apply result comments group their cells under one `#### <env>: N cells, <counts>` heading per environment, in apply order (the `needs` levels, ties by name), with changed, failed and blocked cells first; a cell line under a heading no longer repeats `(<env>)`.**
- **The footer link of a comment-ops reply reads `comment run` instead of `run`, since it links the run that handled the comment.**
- **The `shipmate.yml` fence in `docs/getting-started.md` carries shorter comments, each keeping its reason.**
- **`docs/hardening.md` row 12 and its allowed-actions list name the engine's pattern `ship-iac/shipmate/*@*`, as `scripts/onboard` prints it, and `CONTRACT.md` §Consumption names `ship-iac/shipmate` in place of `<owner>/shipmate`.**

## [0.49.1] — 2026-10-18

Tags `7b52512`.

### Fixed

- **A `shipmate apply` refused at `detect` names the refusal in its pull-request comment: the first error of the `::error::` on one line, a failed tool or API call included, in a code fence under the `🔴 failed` verdict, instead of the verdict alone. The post-merge deploy still posts no comment; its refusal stays in the `detect` annotation.**

### Changed

- **The plan gate's `detect failed:` description and the held comment's reason carry the whole first error of a `detect` failure, its continuation lines included (for example `gh`'s error output), not only its first line.**
- **`docs/aws.md` §Runner choice says why the drift `issues` job stays on the `runs_on` runner: an `ubuntu-slim` job stops at 15 minutes, and `issues` makes Issue calls per drifted cell, per cell with an open Issue and per Issue of a removed cell, under secondary rate limits, so its runtime has no bound.**
- **`docs/getting-started.md` says what the strict required check costs: each merge puts every other open pull request behind the base, and each update re-plans it, one plan run per update; an already-applied pull request whose stacks nothing else touched usually re-plans with no changes and its gate goes `success` without another apply, otherwise `pending` until applied again.**

## [0.49.0] — 2026-10-18

Tags `8496be2`.

### Fixed

- **A plan run whose summary job published only some apply checks no longer lets an apply take the published subset; the apply refuses until the plan run's failed jobs are re-run or a pushed commit plans every cell afresh.** Apply checks published before this release carry no planned cell count, so push a commit to each open pull request after re-pinning. A pull request planned before the re-pin and merged after it with cells still pending has a deploy that refuses; a new pull request touching those stacks plans and applies them.

## [0.48.0] — 2026-10-18

Tags `b60c376`.

### Changed

- **The heavy engine jobs (`detect`, the cells and `summary` in `plan.yml`, `detect`, `drift` and `issues` in `drift.yml`, `detect` and the apply cells in `apply.yml` and `deploy.yml`, `detect` and `unlock` in `unlock.yml`, and `ops` in `comment-ops.yml`) run on a `runs_on` input that defaults to `ubuntu-26.04-arm`. A consumer that passes none moves from `ubuntu-latest` to arm64. `apply.yml`, `deploy.yml`, `unlock.yml` and `comment-ops.yml` now take `runs_on`; no input is removed. The `shipmate.yml` fence sets the label once with `runs_on: &runner ubuntu-26.04-arm` on `plan`, and shares `plan`'s secrets with `deploy` and `apply` through `&engine-secrets`. A self-hosted or x64-only account sets the anchor, and each drift file's `runs_on:`, to its own label. `scripts/repin` prints the fence diff and exits 2 for a `shipmate.yml` without the anchors.**

## [0.47.1] — 2026-10-18

Tags `73caa27`.

### Fixed

- **A plan or drift cell whose `tofu plan` fails annotates its check with OpenTofu's first `Error:` diagnostic, colour removed and cut at 1,000 characters, instead of only `Process completed with exit code 1.`; `shipmate doctor` lists it for the autoplan, while an on-demand `shipmate plan` keeps it on its own run. The sticky plan comment's `no plan summary read` line is unchanged and links that check.**

### Changed

- **`docs/getting-started.md` §The table's `gated` row says that at 0 required approving reviews `gated` changes nothing.**
- **Engine actions pin `actions/create-github-app-token` v3.3.0, `actions/download-artifact` v8.0.2 and `actions/upload-artifact` v7.0.2.**

## [0.47.0] — 2026-10-17

Tags `00fa6af`.

### Added

- **`scripts/onboard`'s checklist reads the repository's Actions settings and marks `docs/hardening.md` rows 10, 12 and 20 `ok`, `todo` or `cannot check`. A `todo` prints the `gh api -X PUT` calls for that row, except rows 12 and 20 while Actions are disabled, which point to Settings. `shipmate doctor`'s report says: `` _Not checked: the repository's Actions settings (docs/hardening.md rows 10 to 12 and 20), which no token a workflow can obtain reads. `scripts/onboard` checks rows 10, 12 and 20._ ``**
- **`scripts/repin <consumer> <tag>` re-pins every engine ref in a consumer's `.github/workflows/*.yml` and `*.yaml` files to a release tag. It writes nothing unless the tag is a `vX.Y.Z` tag on `origin/main` that agrees with `origin`'s tag of that name (a tag `origin` lacks is pinned with a note), every ref can be rewritten, every called engine workflow exists at the tag and the tag's `shipmate` fence renders. It then prints the diff from that fence to `shipmate.yml`, pins masked, or `shipmate.yml matches the <tag> fence`, and exits 2 when `shipmate.yml` differs or is absent. `docs/releasing.md` § Re-pin a consumer runs it.**

### Changed

- **`docs/getting-started.md` §The table holds the environment table: the layout choice, the GitHub Environment count, and one decision table for `gated`, `explicit`, `shared`, `needs` and `after` across both apply forms, the merge deploy, approving review and environment reviewers. `scripts/onboard`'s missing-table item points to it.**
- **`scripts/onboard` prints the diff from the published fence to `shipmate.yml`, pins masked and indented, after a `differs beyond its pin, not overwritten` line, and its `pin-only` line reads `move every engine ref in one commit with scripts/repin (docs/releasing.md)`.**
- **`docs/hardening.md`'s allowed-actions list drops `astral-sh/setup-uv`, which only the engine's own CI uses.**
- **A failed plan job's gate description names its first cell with no plan summary read: `shipmate / <stack> / <env> has no plan summary; fix its plan or re-plan`, or `shipmate / <stack> / <env> and <N> more have no plan summary; fix their plans or re-plan`. When no such cell is known or the text passes 140 characters, it reads `plan incomplete (plan job: failure); fix the failing plan checks before merging`.**
- **A plan run that holds `shipmate / gate` for a failed `detect`, a failed plan job or incomplete evidence replaces the sticky plan comment, or posts one when the pull request has none: `🔴 the gate is held` with the head, the hold reason in a fence, then, when `detect` succeeded, one line per cell with no plan summary read (`🔴 <stack> (<env>): no plan summary read` and a link to its plan check, at most ten, then `and N more cells have no plan summary`), then the help hint. A failed held write warns and the gate still holds.**
- **Every plan comment write reads the pull request's head just before it writes. When the head differs from the one the run planned, the write is skipped with `::notice::pull request #<n> has moved past <sha>; its sticky plan comment belongs to the newer head's run and was not written`; when the head cannot be read, a held write warns as above and any other plan comment write fails the summary job with `::error::could not read the head of pull request #<n>, so the sticky plan comment was not updated; re-plan this pull request (comment shipmate plan or push)`.**
- **The apply checks publish after the plan comment, so a failed comment write publishes none, and the newer-run refusal (`plan run <id> holds the gate of <sha> and is newer than this run ...`) is checked again just before they publish.**
- **The comment-ops `ops` job runs on `ubuntu-latest` instead of `ubuntu-slim` for every pull-request comment that names `shipmate`, so a `shipmate apply`, `shipmate unlock` or `shipmate doctor` comment no longer installs PyYAML with `apt-get` (7.6 s in one consumer's run); on a private repository each such job bills at the standard runner rate.**

### Fixed

- **A multi-line `::error::` from any engine script a workflow step runs keeps every line in its annotation, a failed gate refresh in the plan summary logs gh's error as a warning annotation, and `reply-comment` no longer prints the reply body on a failed POST.**

## [0.46.0] — 2026-10-15

Tags `ec6aea5`.

### Changed — BREAKING

- **Plan artifacts and cached local state use the authenticated shipmate-crypt-v1 format: a header, a random salt, the AES-256-CTR ciphertext and an HMAC-SHA256 tag, keyed by one 600,000-iteration PBKDF2-SHA256 derivation per operation and bound to the file's kind and, for state, its cache prefix, and each decrypt verifies the tag before openssl reads the file. A plan artifact or state entry written by an earlier release refuses as not shipmate-crypt-v1: re-plan open pull requests, and on a local backend delete the `state/` entries with the command the refusal names, which discards that state (OpenTofu stops tracking those resources). Generate `SHIPMATE_PLAN_PASSPHRASE` with `openssl rand -base64 32` (`docs/getting-started.md`): anyone who can read the repository's Actions runs can download the ciphertext, and a later rotation makes every cached state entry refuse again, so rotate a human-chosen passphrase at this re-pin.**

### Added

- **A `shipmate plan`, `shipmate apply` or `shipmate unlock` whose dispatch succeeded posts a notice reply on the pull request: `started [the <verb> run](<url>)` when the dispatch answer carries a usable run id, otherwise one naming the Actions tab. A reply that cannot be posted is a warning.**
- **`max_parallel` in `.github/shipmate-config.yml` caps each plan and drift sweep matrix at that many jobs at once, 10 when absent. It takes a whole number from 1 to 256 and no variable reference; anything else refuses every operation that reads the table. `shipmate doctor` reads it back.**
- **The comment of an apply run in which cells' state was not saved carries a `state not saved:` note naming up to 5 of those cells and counting the rest, whose job logs show `The apply step ran and its state was not saved`, from a new `state_lost` field in each `cell.json` whose summary artifact uploaded. It says never to re-run these cells' jobs or their workflow run, that a re-run, a `shipmate apply` comment, or a merge can apply their reviewed plans again against the state from before the apply, and to follow `docs/troubleshooting.md` before applying or merging any plan of a named stack in the environment named beside it, on any pull request; while it is present, the `not attempted:` note's retry waits for those cells' recovery, and that note always adds a pointer to the same section. Later runs' comments do not know the state was lost.**

### Changed

- **A plan artifact or state cache entry that fails authentication (another passphrase, different values on `<env>-plan` and `<env>-apply`, a corrupt, truncated or altered file, or a state entry copied under another stack's or environment's key) refuses before openssl runs, with `plan artifact ... failed authentication` or `state cache entry ... failed authentication`, instead of a corrupt plan failing at the render step on `tofu show`. The state refusal names no delete command; `docs/troubleshooting.md` tells the causes apart.**
- **An openssl or disk failure on the runner, a missing openssl included, and an artifact or entry that cannot be read refuse with an `::error::` line instead of a traceback. A decrypt's openssl or disk failure names a re-run of the job or a runner fix; a plan artifact that cannot be read names a re-plan or a safe re-run, and a state entry a safe re-run; an encrypt failure names no re-run and points at `docs/troubleshooting.md`.**
- **An apply cell whose apply step ran and whose state was not saved (the save failed, was cancelled or was not verified, or was skipped because the apply left no state file or an empty one) prints an `::error::`, and an unverified or skipped save now fails the job as a failed save did, so its apply check stays pending: the apply step ran and its state was not saved or not verified; never re-run this job or its workflow run; a re-run, a `shipmate apply` comment, or a merge can apply this cell's reviewed plan again against the state from before the apply; before applying or merging any plan of this stack in this environment, on any pull request, follow `docs/troubleshooting.md` §`The apply step ran and its state was not saved`, which holds the recovery procedure. A first apply that fails before OpenTofu writes any state prints it too; that section names the case.**
- **The apply comment's `not recorded:` note ends `Re-plan.` instead of `Re-plan and re-apply.`**
- **Every plan and drift sweep now runs at most 10 cell jobs at once, the `max_parallel` default, so one over 10 cells runs in batches; apply waves and unlock stay uncapped. A `shared: true` environment's reviewers or wait timer apply again to each batch of a plan or sweep over the cap.**
- **The gate hold a plan run writes while it publishes its apply checks names the run and says to re-plan only once it has ended: `plan run <id> holds this gate while it publishes; re-plan (comment shipmate plan or push) if that run has ended`.**
- **The plan, both apply forms and the merge deploy refuse a Terramate stack ordering cycle, a stack ordered after itself included, when they read the run-graph and before any other ordering check, naming the stacks on it. The plan refuses even with no cell to plan, instead of failing each planned cell on the loop, and the deploy's refusal also lists the merge's pending cells. Every plan but a drift sweep now runs `terramate experimental run-graph` and refuses when it fails, a plan with no cell and one in a repository with no `needs` included, so a cycle refuses the plan of every pull request whose head carries it.**
- **A `shipmate apply` on a head with no apply check naming a plan run replies: `` no reviewed plan for the current PR head: no apply check on it names a plan run. If `shipmate / gate` is red, its description says why; if it is green, there is nothing to apply; otherwise wait for this head's plan run, or start one (comment `shipmate plan` or push), then `shipmate apply` again. ``**
- **A plan summary that finds a newer plan run of its head prints one refusal at its publish-hold and final-gate checks: `plan run <id> holds the gate of <sha> and is newer than this run (<id>); this run stops without writing its final gate. Re-plan this pull request (comment shipmate plan or push) if that run did not finish.`**
- **The apply comment's blocked reason for a plan artifact that cannot be decrypted names each cause (no passphrase, an artifact from an earlier release, failed authentication, an openssl or disk failure) and points at `docs/troubleshooting.md`; the render reason also covers a stored plan that cannot be rendered.**
- **`apply-complete` re-reads a lagging jobs listing after 2, 3 and 5 seconds and then every 10 seconds, instead of every 10 seconds from the first retry; the total sleep stays 110 seconds.**

### Fixed

- **`actions/state` verifies a save by looking its entry up under the exact save key and reports the result as a `saved` output, so a save that `actions/cache/save` reports as successful while the cache stored nothing no longer counts as saved.**
- **`actions/dispatch` and `actions/apply-complete` send their API request bodies on stdin instead of writing them to a `body.json` in the job workspace. A dispatch that fails to build its request body or create the temporary file for gh's error output posts the `🔴 failed:` reply too.**
- **A failed write of the sticky plan comment or the doctor report annotates gh's whole error, not only its first line. A plan comment that cannot be listed now fails the `summary` job too, instead of warning while the gate is written over the previous head's plan comment. Either failure stops the job before its gate write: a publish hold the run wrote stays until the pull request is re-planned, and a run that planned no cell leaves the head's gate as it was.**
- **The merge deploy's stranded-check and `needs` inversion refusals say the fix pull request's cells are applied before merge under a required gate (`shipmate apply`, and `shipmate apply <env>` for an `explicit` environment), or by its deploy otherwise, instead of by its deploy alone.**
- **A plan run whose plan job did not succeed (a plan job skipped because no cell was planned counts as succeeded), whose planned cell count was not reported, or whose cell summaries do not match that count publishes no apply check, so a pre-merge `shipmate apply` cannot apply its cells. Apply checks an earlier plan run of the same head published stay.**
- **A detect refusal's annotation carries every line of its message, and a literal `%0A` or `%25` in a stack path shows verbatim, as it now does in detect's warnings and notices, the drift `tags` query included. The `needs` inversion refusal's first line, the one the gate description shows, leads with its remedy, so the gate's 140-character cut drops stack names rather than the fix: `needs order inverted, fix default-branch needs or tags: <stack> / <env> before <stack> / <env>, which it runs after`.**
- **A failed check-runs listing in the apply snapshot, the `shipmate apply` authorization step or the plan summary's publish hold prints an `::error::` naming the head commit, instead of failing the step with the cause in the log only.**

## [0.45.0] — 2026-10-13

Tags `45ed9ae`.

### Added

- **Applies order cells across environments by `after`. A cell whose upstream cell in another environment is pending and not applying in the run waits: its apply check stays pending, the apply comment names it, its blocker and the blocker's remedy, and the rest of the run applies. A bare `shipmate apply` also skips the `needs` successors of an environment with a waiting cell.**
- **The plan, a bare `shipmate apply` and the merge deploy refuse a `needs` order that puts a stack's upstream cell on a later env-level than the stack's own cell, naming each inverted pair and the `needs` chain.**

### Changed

- **The apply comment's skipped line reads `ordered after an environment not fully applying this run`.**
- **Every engine job binds `shipmate-engine` with `deployment: false`, so plan, apply, deploy, drift and comment runs create no deployment on it. GitHub fails such a job while the environment has a custom deployment protection rule; `scripts/onboard` reports an enabled one with the command that removes it.**
- **Detect and `scripts/onboard` read every stack's tags with one `terramate debug show metadata` call instead of one call per stack. A stack `terramate list` names that the metadata prints no tags for refuses, naming it, and so does a metadata line that does not parse.**
- **The plan and deploy detect jobs check out the full history without file contents (`filter: blob:none`); git fetches a file's contents when a diff or read needs them.**
- **The plan workflow's `facts` job runs on `ubuntu-slim` whatever `runs_on` the caller passes.**

### Fixed

- **Gate writers on one head commit run one at a time: the plan, apply and deploy runs' `summary` jobs share a `shipmate-gate-<head sha>` concurrency group, so a refresh and a re-plan can no longer interleave a read and a write. A plan summary cancelled while pending holds the gate until a fresh plan.**
- **A plan summary greens its own `pending` gate when it published no queued apply check and every apply check on the head is already done, so an apply that finished before the summary wrote no longer leaves the gate pending. A hold found by that refresh is a warning on the plan run, not an error.**
- **A plan summary publishes no apply check its own run already published and refuses before writing anything when a newer plan run of the head holds the gate or published checks there, so a re-run never resets an applied cell to pending or overwrites a newer run's gate. It holds the gate when it cannot read the gate statuses, list the apply checks or build the ones to publish, even when no cell summary arrived, and its final write refuses over a newer run's hold.**
- **An apply run refused at its review binding posts no apply comment and writes no gate.**
- **`shipmate doctor`'s line for a valid `.github/shipmate-config.yml` shows `scripts/onboard --app-id <id> --dry-run` with its placeholder intact instead of `&lt;id&gt;`.**
- **The reply to a malformed `shipmate` comment names the token it refused, in a code span, when the token is non-empty, at most 40 characters and holds no backtick, and describes it otherwise; an unknown verb is quoted under the same rule.**
- **The plan comment names each stack / environment pair a pull request drops by removing one of a stack's two or more `env/*` tags; a stack that lost its last tag stays on the unmanaged line. An `@` in a stack or environment name anywhere in the plan, apply or doctor comment outside a code span is followed by an empty HTML comment, so a stack path cannot mention a user or team.**
- **`shipmate doctor` warns when a `pull_request` rule requires code-owner review and the default branch's `CODEOWNERS` owns no path (no file, or no line naming a pattern and an owner), since that review then holds no pull request; `scripts/onboard` reports it as a `todo`.**
- **An apply run whose gate refresh fails, on a hold found once every apply check is done or on an API error, still posts its apply comment with the run's results; the run stays red.**
- **A root stack's run-graph entry now matches its tags and checks, so its cells order, deploy and apply: the run-graph keyed the root stack differently from `terramate list` and the tag metadata, so ordering its cell into a wave refused "stack '.' is not a node in the run-graph".**
- **A refused deploy writes the merged head's gate `failure` ("deploy stopped at detect (failure), nothing applied; see the run") instead of keeping the pre-merge gate and failing its summary on a missing head SHA: deploy detect names the head before any refusal past head validation.**

## [0.44.3] — 2026-10-12

Tags `50a2d44`.

### Security

- **A local backend's cached state was plaintext in the default branch's Actions cache, readable by any pull-request workflow, a fork's included, and plans uploaded unencrypted when `SHIPMATE_PLAN_PASSPHRASE` was unset. Both are now encrypted, and every plan, apply and local-state restore or save refuses without the secret.** Set `SHIPMATE_PLAN_PASSPHRASE` as a repository or organization secret, and map it in each drift workflow file's `secrets:` (a local-backend drift sweep refuses at `Initialize the stack` (its `Restore state` step) without it). Then delete every `state/` cache entry: `gh cache list --repo <owner>/<repo> --key state/ --limit 1000 --json id --jq '.[].id' | xargs -n1 gh cache delete --repo <owner>/<repo>`. Deleting discards that state: OpenTofu no longer tracks the resources it recorded. A sample stack's null and random resources re-create; a real resource can collide with or be duplicated by its re-creation.
- **The apply workflow refuses a dispatch unless its pull request is open, not a draft and from this repository, and its head commit is the dispatched `ref`: the `pr_number` and `ref` inputs were bound to nothing, so a writer could apply an unreviewed head under another pull request's approval.**
- **Each apply check records the pull request its plan was made on, and an apply refuses a cell whose check records another pull request or none; re-plan on the pull request to clear it.** Plans made before the upgrade carry no pull request number and no encryption, and a deleted `state/` entry makes a local-backend plan stale: re-plan every open pull request after re-pinning, and apply or merge a pull request with pending cells before re-pinning.
- **`shipmate apply` and `shipmate unlock` refuse a pull request whose head is in a fork or a deleted repository.**
- **An apply, unlock or post-merge deploy refuses, before it starts, to bind a GitHub Environment with no deployment branch policy.** Run `shipmate doctor` before re-pinning; `scripts/onboard` sets the policy.
- **`shipmate doctor` warns on an apply or shared GitHub Environment with no deployment branch policy; run `scripts/onboard` to scope it to the default branch.**

## [0.44.2] — 2026-10-11

Tags `230b988`.

### Added

- **A plan run warns, naming each stack and environment, when a pull request removes one `env/*` tag from a stack that keeps another.**

### Fixed

- **An environment named `shipmate-engine` is refused as a table entry, a `needs` element, a stack's `env/*` tag and a dispatched environment: a `shared: true` entry of that name bound the engine's own environment, which holds the App private key.**

## [0.44.1] — 2026-10-11

Tags `39e5d0e`.

### Changed

- **The sole-maintainer posture is two values, `required_approving_review_count: 0` and `require_last_push_approval` off; code-owner review stays on instead of off or narrowed. At count 0 GitHub required no code-owner review from a pull request author who individually owns the changed files and held a non-owner's, so a `CODEOWNERS` entry for `/.github/shipmate-config.yml` and `/.github/CODEOWNERS`, added on its own pull request, holds a pull request opened with a leaked App key. A pull request changing only unowned files, and a commit pushed onto the owner's pull request, stay unreviewed. `CONTRACT.md` now holds a gated environment only on a non-owner's pull request changing owned files (`docs/branch-protection.md` §Reproducible ruleset).**

### Fixed

- **A plan summary that fails after publishing some apply checks leaves the gate held instead of greenable by an apply of the published cells.**
- **The hold for a cell-summary shortfall says to re-plan (comment `shipmate plan` or push) instead of re-running the summary job, which republished pending checks over cells applied since.**
- **An apply refused over a held gate names where the cause is, the gate's status description, and that only a new plan run clears the hold.**
- **`scripts/onboard`'s CODEOWNERS item asks for an entry covering the IaC, the workflows, `/.github/shipmate-config.yml` and `/.github/CODEOWNERS`, the plan-summary engine-mismatch refusals say to re-pin every engine reference to one commit and re-plan, and the missing-artifact and plaintext-plan apply refusals say to comment `shipmate plan` or push, or after the merge open a new pull request touching the stack, instead of re-running the plan jobs.**

## [0.44.0] — 2026-10-11

Tags `038dcf7`.

### Changed — BREAKING

- **The engine config is `.github/shipmate-config.yml`, written as YAML. Every value is read as written, and a duplicate key, an anchor, an alias or a tag refuses (`CONTRACT.md` §Keys). An empty `region`, and a variable reference on `shared`, `explicit` or `gated`, refuse too.**
- **Runners need Python 3.12 or later and PyYAML ≥ 6. The engine installs `python3-yaml` where it is missing and `sudo` needs no password (`CONTRACT.md` §Runner prerequisites).**
- **The comment grammar is `shipmate <verb> [env]`. A token after the env, or an env holding anything but lowercase letters, digits, `-` and `_`, gets the malformed error, and `shipmate destroy` gets the unknown-verb error.**
- **Runners need curl 7.71 or later (`CONTRACT.md` §Runner prerequisites). Setup always passes `--retry-all-errors`, and an older curl fails the Terramate install with a message naming the floor.**

### Added

- **A pull request that removes a stack's last `env/*` tag gets a warning on its plan run naming the stack.**

### Changed

- **`shipmate doctor`'s `shipmate.yml` drift-call warning says what such a job does: it runs on that file's triggers.**
- **Per-cell jobs and the apply, drift and unlock detect jobs check out only the commit they run, so a stack that reads git history in a plan, apply, drift or unlock cell sees one commit.**
- **An empty run-graph with pending applies refuses naming the first stack that is not a run-graph node, instead of saying the run-graph produced no levels.**
- **build-matrix's `all-stacks` and `no-pull-request` inputs are one `sweep` input, read only when exactly `true`.**
- **The apply review re-read displays as `review` instead of `review / decision`.**
- **`scripts/onboard` reports a plan or shared environment's protection shape in `shipmate doctor`'s words, one `differs` line per finding, and its adoption checklist item ends with the re-run step in place of a separate gate ruleset item.**

### Fixed

- **A deploy or bare `shipmate apply` prints the DAG-shape notice before a refusal for too many dependency levels; the bare apply printed none.**
- **An `env/<name>` tag whose name the environment table could not hold (a `.`, a `/`, a `-plan`/`-apply` suffix) refuses the run; before, under `layout: folder` or `workspace`, a dotted name could make two cells share one plan artifact.**
- **`shipmate doctor` parses workflow files as YAML: an `if: >-` block scalar, a block-style `options:` list and a wholly inline `on:` mapping are read as GitHub reads them, and a file that does not parse gets one `workflow parse` notice.**
- **A deploy refuses a head SHA that is not 40 lowercase hex characters, whether it came from the merged pull request or from the pushed commit, before the deploy reads that commit's checks or artifacts.**
- **A deploy refused for an apply check on a stack that lost its `env/*` tag names every unapplied cell of the merge, and offers a remedy for a deliberate untag (`docs/troubleshooting.md` §A deploy refused an apply check on a stack that lost its env tag).**
- **`shipmate doctor`'s missing-environment finding says that a missing apply environment refuses the apply before any wave.**

## [0.43.0] — 2026-10-08

Tags `ce6faac`.

### Added

- **Each drift workflow file can pass engine `drift.yml` a `tags` query, so one file sweeps only the cells it selects (`docs/drift.md` §Scoping a sweep).**
- **`shipmate doctor` reports a notice when no workflow file calls the engine's `drift.yml`, and warns when `shipmate.yml` still does.**
- **The plan comment names the changed stacks that carry no `env/*` tag, and a pull request changing only such stacks gets a comment.**
- **`shipmate doctor` names the AWS accounts each environment's OIDC subject reaches.**
- **`scripts/onboard`'s checklist reports the working tree's stacks with no `env/*` tag, the stack-tag refusals a plan would raise, workload tags against the table, and the cells no drift file sweeps, with drift queries or clauses matching no cell and sweeps above 256 cells (`docs/troubleshooting.md` §What `scripts/onboard` reports). Its `.github/shipmate-config.yml` item is `todo` when a `needs` entry names an environment no stack tags. None changes the exit code.**

### Changed

- **Drift moves out of `shipmate.yml` into its own workflow file: delete the `drift` job, the `schedule` trigger and the `drift` verb option from `shipmate.yml`, and save the `shipmate drift` fence in `docs/getting-started.md` under any file name in `.github/workflows/`, one file per sweep, in the re-pin commit. `scripts/onboard` writes only `shipmate.yml`.**
- **`shipmate doctor` expects `shipmate.yml`'s `verb` options to be `[plan, apply, unlock]`.**
- **A drift Issue closed because its cell is no longer managed says the stack or environment left the repository, or the stack carries no `env/*` tag.**
- **A stack with no `env/*` tag is unmanaged: it is skipped with a notice that counts the unmanaged stacks and names up to ten, instead of failing the run (`CONTRACT.md` §Tag grammar).**
- **A deploy refuses when its merged pull request holds an open apply check on a stack that lost its `env/*` tag after it was planned, and names every other open check of that merge, which it does not apply either: open a new pull request that retags each stranded stack and changes every other named stack; its deploy applies all of them. Re-running the refused deploy refuses again (`docs/troubleshooting.md`).**
- **`scripts/onboard` no longer refuses a stack with no `env/*` tag, and provisions every environment the checkout's `.github/shipmate-config.yml` declares as well as every one a stack tags, and names a declared entry no stack tags on its `.github/shipmate-config.yml` checklist item.**
- **`scripts/onboard` no longer refuses a `shared: true` entry that no stack tags; it provisions the bare `<env>` like any other entry.**
- **`shipmate doctor`'s and `scripts/onboard`'s shared-environment protection messages say those rules stall every drift sweep covering the environment, and `build-matrix`'s head-repository, head-commit and `tags` refusals name a drift sweep as the workflow with no pull request.**

### Fixed

- **`shipmate doctor`'s failed-mint reply and App-permission warning, and `docs/github-app.md`, name the step a release adding an App permission needs: add it in the registered App's settings, then accept the request.**
- **`scripts/onboard`'s lock-file checklist item names `tofu init -backend=false`, which works before a stack's modules are installed.**
- **`shipmate doctor` matches only the engine's own reusable workflows: a call to another repository's workflow of the same name no longer counts.**
- **`shipmate doctor` warns when the default branch's `pull_request` rule requires last-push approval at 0 approving reviews, which blocks a sole maintainer's merge, and `docs/branch-protection.md` names last-push approval as the third setting a sole maintainer turns off.**
- **`shipmate doctor`'s report no longer says the commit's runs had not finished because a cell's apply check is waiting to be applied.**
- **`shipmate doctor`'s report shows the engine placeholders `<env>`, `<stack>`, `<caller job>` and `<callee job>` with their angle brackets instead of as `&lt;env&gt;`.**
- **`scripts/onboard` flags a committed lock that lacks the registry's `zh:` hashes, as a `tofu init` through a plugin cache writes it, and its remedy and `docs/getting-started.md` add `tofu providers lock -platform=linux_amd64` after `tofu init -backend=false`.**
- **`scripts/onboard`'s App installation item links the organization's App installations page instead of a URL with an `<org>` placeholder.**
- **A plan or drift detect names every stack carrying two `workload/*` tags, and any environment-table or `workloads` list refusal after them, in one run instead of stopping at the first stack, while a stack-path collision or the matrix cell cap still refuses on its own.**
- **A `shipmate / gate` failed by detect names the first `::error::` line in its description, as `detect failed: <that line>`, instead of the generic "change detection did not succeed" text.**
- **The environment table refuses a `needs` chain deeper than the four env levels a deploy applies, naming the chain, instead of validating and failing at deploy.**

## [0.42.0] — 2026-10-04

Tags `1120418`.

### Added

- **`shipmate doctor` names each gated environment at 0 required approvals: a note while code-owner review is on, a warning while it is off.**
- **The apply run's log carries a notice annotation naming each gated environment applied with no approving review required.**
- **A cell whose `tofu init` fails after restoring a provider cache entry names that entry's key in an error annotation.**
- **`scripts/onboard`'s closing checklist names the stacks without a git-tracked `.terraform.lock.hcl`.**
- **`shipmate doctor` lists the role each environment resolves, per path and workload.**
- **A listed workload that no stack tags is warned about on the paths that scan the whole tree.**
- **`apply.yml` called without `environment` runs a bare apply of every environment the review decision allows, in `needs` order.**
- **The drift run's log names how many drift cell summaries it loaded.**
- **`actions/setup` checks the Terramate and OpenTofu downloads against sha256 digests pinned in `VERSIONS`, and refuses a mismatch or a runner other than Linux `x86_64` or `arm64`.**
- **The drift run closes an open `drift: <env> / <stack>` Issue whose stack or environment left the drift sweep.**

### Changed

- **Credentials live only in `identities.<name>`: rewrite each environment's `aws` block as an `identities.<name>` entry (`CONTRACT.md` §Environment table) in the re-pin commit.**
- **A stack carrying two `workload/*` tags is refused at detect.**
- **A workload tag outside the environment's `workloads` list is refused at detect, naming every such cell.**
- **A draft pull request's run writes `shipmate / gate` pending, naming the draft and the two ways to plan it.**
- **The bare-apply comment lists a held `explicit` environment once, with both reasons and the `shipmate apply <env>` command.**
- **An invalid `.github/shipmate-config.yml` is refused with every structural error it holds, one annotation each.**
- **`scripts/onboard` takes no `--team`.**
- **`scripts/onboard --key` is needed only while `shipmate-engine` holds no App private key.**
- **`scripts/onboard`'s closing checklist marks each item `ok`, `todo` or `cannot check` from what the run read.**
- **The provider cache serves only stacks with a committed `.terraform.lock.hcl`, keyed on the lock's provider addresses and versions, and drift and apply cells save it; plan cells never do.**
- **Plan cells render the text and JSON plans concurrently.**
- **The control jobs that run no `tofu` run on `ubuntu-slim`.**
- **The plan summary's and `shipmate doctor`'s App tokens request `environments: read`; the plan-environment secret probe has no token of its own and no not-checked warning.**
- **Comments by bots or without `shipmate` start no engine `ops` job.**
- **The workflow file's `comment-ops` job has no concurrency group, so a later comment no longer cancels a command still waiting to run; delete the `concurrency:` block from that job.**
- **`shipmate apply`, `shipmate unlock`, `shipmate plan` and `shipmate doctor` require write or admin permission on the repository; the `gate` key and the App's `members` permission are removed; delete `gate` in the re-pin commit.**
- **Plan, apply and doctor comments share one shape: a header, a verdict line linking the commit and the run, and one line per cell or finding. Refusals, failures, notices and help share the header and end with a run link. The help hint shows only where action is needed: on a refusal or a failure, and under an apply or doctor verdict that is not 🟢; a plan comment never shows it. The apply comment's gate, ungated and no-review lines moved to the gate check and the run log.**
- **A stack at path `apply` or `shipmate` plans; `build-matrix` no longer refuses either.**
- **`actions/setup` downloads Terramate with curl instead of `terramate-io/terramate-action`, which consumers may drop from their allowed-actions list; a self-hosted runner's own curl config applies.**
- **`apply-all.yml` is gone: in the re-pin commit, replace the workflow file's `targeted` and `all` jobs with one `apply` job calling `apply.yml` with `environment`, `ref` and `pr_number` (`docs/getting-started.md`).**
- **Every path reads `.github/shipmate-config.yml` through the contents API from the default branch; the could-not-be-read refusal no longer names a ref, and a failed `gh`, `git` or `terramate` call in CI annotates with its stderr below the error line.**
- **`shipmate doctor` checks `shipmate.yml`'s job name, dispatch wiring and routing as one probe, so one unreadable file degrades all three together, and a file that calls no engine plan workflow is reported once.**
- **`shipmate doctor`'s `needs` and `explicit` notices end a cut list with ``  … and N more `` and never cut an item inside.**
- **The `apply` and `unlock` guard refusal names the check it makes: the dispatching actor is not a `[bot]`.**
- **`shipmate doctor` reads `.github/workflows/shipmate.yml` by path, and a missing one draws the unreadable notice.**

### Removed

- **`.github/shipmate-config.yml` has no `schema_version` key; the engine refuses it as an unknown setting, so delete it in the re-pin commit.**
- **The drift workflow and `actions/build-matrix` take no `tags` input; every sweep covers every cell. In the re-pin commit, delete `tags:` from the drift job's `with:`, because an undeclared input fails the whole workflow file at load.**
- **`scripts/onboard` takes no `--vars-at-org`; it always writes the repository `SHIPMATE_APP_ID`.**
- **The deploy and drift workflows take no `SHIPMATE_SLACK_WEBHOOK` secret and post nothing to Slack; GitHub's Slack app (`/github subscribe <owner>/<repo> issues workflows`) posts workflow runs and drift Issue opens and closes, and does not re-post an Issue that stays open. In the re-pin commit, delete the secret's mapping from the workflow file's `deploy` and `drift` jobs, because a secret the callee does not declare fails the whole workflow file at load; the secret on `shipmate-engine` can be deleted. `scripts/onboard` no longer lists the secret, and no job refuses a variable of that name: one left set is skipped silently while its URL stays readable, so delete it and rotate the webhook.**
- **`shipmate doctor` no longer prunes older copies of a replanned cell before reading its environments, and drops the two warnings that pruning raised; the environments it reports are unchanged, except that a failed download no longer drops one.**
- **`cell.json` in `cell-summary.*`, `apply-summary.*` and `drift-summary.*` has no `stack_path` (plan, apply) or `stack_name` (drift) key; read `stack`.**

### Fixed

- **`shipmate plan` and `shipmate unlock` runs cannot save an Actions-cache entry: `plan.yml` and `unlock.yml` declare `cache-mode: read`.**
- **The Terramate download retries transient errors three times, and a failed install names its cause in one annotation: the URL and status for a failed download, or the missing curl.**
- **`shipmate / gate`'s hold is read from every page of the head's status contexts, so a head carrying many no longer lets an apply green a held gate.**
- **`scripts/onboard` and `scripts/register-app` write UTF-8 on a Windows console, and the docs run them with `python`.**
- **The provider cache no longer serves an empty entry saved by a detect job.**
- **A stack name or annotation text spelling an HTML entity, such as `&#91;`, renders as written in a shipmate comment.**
- **A `rocket` reaction that cannot be posted no longer fails an authorized comment command before its dispatch.**

## [0.41.0] — 2026-09-28

Tags `7ff9345`.

### Added

- **A cell refuses `SHIPMATE_APP_PRIVATE_KEY` and `SHIPMATE_PLAN_PASSPHRASE` set as GitHub
  variables.**

### Changed

- **`onboard` creates the gate ruleset once `.github/workflows/shipmate.yml` is on the default
  branch**, so the first pull request merges without a bypass. A gate required before then is
  reported.
- **`onboard` renders the repository's default branch into `push: branches`**, and refuses one
  it cannot write there unquoted.
- **`onboard` qualifies the reviewer step on private repositories.**
- **Four error messages name the current cause.**

## [0.40.0] — 2026-09-28

Tags `30ba9e7`.

### Added

- **`actions/verify-app-key`**, the App-key precondition that runs before every App-token
  mint except comment-ops'. It replaces eight inline copies.

### Changed

- **`shipmate doctor` has fourteen probes, not sixteen.** The probes that warned about a
  retired `plan_run_id` or `mode` input in `shipmate.yml` are gone.
- **The apply review job shows as `<caller> / review / decision`.** Both apply paths call one
  engine `apply-review.yml`.
- **`scripts/onboard --vars-at-org` takes only `SHIPMATE_APP_ID`**; any other value, a comma
  list included, is refused. The checklist drops the older-pin caveat for
  `gate.approver_team`.
- **`apply-snapshot`'s empty-App-id refusal** uses `apply-gate`'s wording, which points at
  `docs/github-app.md`.

### Removed

- **Composite action inputs every engine caller set to the same value:** `github-token`,
  `stack-name` on the cell actions, `setup`'s `terramate-version` / `tofu-version`,
  `cells-dir`, plan-cell's `retention-days`, and dispatch's `dispatch-ref` / `repository`.
  `setup` installs the versions in the release's `VERSIONS` file. comment-ops' unread
  `is-command` output is gone too.

### Fixed

- **A missing `checks.jsonl` is annotated.** The apply result step logs a `::warning::`
  instead of rendering the comment without apply-check state.

## [0.39.0] — 2026-09-27

Tags `ca75e4e`.

### Changed — BREAKING

- **The Slack webhook is the secret `SHIPMATE_SLACK_WEBHOOK` on `shipmate-engine`,** mapped
  by name on the `deploy` and `drift` jobs. The `SLACK_WEBHOOK` variable is no longer read.
- **A `SHIPMATE_SLACK_WEBHOOK` variable fails the deploy and drift runs** in the last step of
  `deploy.yml`'s `summary` job and `drift.yml`'s `issues` job. A cell refuses one too.

### Fixed

- **The deploy failure notice fails its step on a rejected webhook** (`curl
  --fail-with-body`).

## [0.38.0] — 2026-09-27

Tags `2435bdb`.

### Fixed

- **An import-only plan counts as a change.** `scripts/plan-classify` read an `import`
  block's resource as unchanged, so its cell got a neutral apply check and never applied.
- **The plan comment's counts come from the plan text the apply verifies**, not from the plan
  cell's `cell.json`, which no longer carries `add`, `change` or `destroy`.

## [0.37.0] — 2026-09-27

Tags `352eb83`.

### Changed — BREAKING

- **`.github/shipmate-config.yml` takes its final key names.** Top level: `schema_version`,
  `layout` (`tf_vars`, `workspace` or `folder`), `environments.<name>` and `gate`.
  `gate` holds `approver_team`. An entry holds `region`, `tf_vars`, `aws`, `shared`,
  `needs`, `explicit` and `gated`. A variable reference is `{vars: NAME}`. Any other
  key refuses as unknown.
- An entry name outside the env-name charset, or with a `-plan` / `-apply` suffix, refuses.
  `explicit` and `gated` are booleans and accept no variable reference.

## [0.36.0] — 2026-09-26

Tags `836b768`.

### Added

- **Any string value in `.github/shipmate-config.yml` can name a GitHub variable** with
  `{var: NAME}`, resolved by every reader of the file. An unset or empty variable or an
  invalid name refuses. `shipmate doctor` lists every reference. The detect actions,
  `comment-ops` and `summary` take a new `github-vars` input.

## [0.35.0] — 2026-09-26

Tags `6c6aed1`.

### Changed

- **A `run.env` override is refused in the cell, not at detect.** `scripts/env-inject`
  refuses before `tofu init` when a row's `tf_vars` come back changed or unset through
  `terramate run`. `run.env` may now set `TF_VAR_env` under `layout: folder` and
  `TF_WORKSPACE` under `dry` and `folder`.

### Fixed

- **A `run.env` that rewrites a table-resolved variable no longer passes**, including a
  stack-conditional rewrite, a `run.env` block below the root, a name from an environment's
  `vars`, and the dispatched `shipmate apply` path.

## [0.34.0] — 2026-09-25

Tags `3c9c71e`.

### Changed — BREAKING

- **The state path is read from `tofu init`, not declared.** `state_suffix` is removed from
  every reusable workflow, and the `plan-cell`, `drift-cell` and `apply-cell` actions'
  `state-path` input is gone. A backend other than `local` skips the state steps.
  `scripts/onboard` drops `--state-suffix`.

## [0.33.0] — 2026-09-25

Tags `c22c2c3`.

### Changed — BREAKING

- **A shared environment is declared in the table** with `shared: true` in an
  `environments.<env>` entry. The `SHIPMATE_SHARED_ENVS` variable is no longer read, the
  `shared-envs` action inputs are gone, and `scripts/onboard` drops `--shared`. Every cell
  job binds `${{ matrix.env_binding }}`. `shipmate doctor` reads the mode from the default
  branch's file.

## [0.32.0] — 2026-09-25

Tags `10d16e0`.

### Changed

- **Engine actions resolve through `$/`, with no checkout.** The 25 `actions/checkout` steps
  and the `.shipmate-engine/` directory are gone. Self-hosted runners need 2.336.0 or newer.

## [0.31.0] — 2026-09-20

Tags `4172108`.

### Changed — BREAKING

- **The approvers team and the ungated-environment list move into `.github/shipmate-config.yml`**
  as `gate.approvers_team` and `gate.ungated_envs`, read from the default branch.
  `SHIPMATE_APPROVERS_TEAM` and `SHIPMATE_UNGATED_ENVS` are no longer read at any level.

### Added

- **`gate` in `.github/shipmate-config.yml`**, holding `approvers_team` (a bare team slug) and
  `ungated_envs` (a list of bare env names). An empty value means what it says.
- **An optional `version` key**, which must be the integer `1`.

### Changed

- **The engine pins nothing of itself.** Every job that runs an engine action checks
  `ship-iac/shipmate` out at `job.workflow_sha` into `.shipmate-engine/` and runs its actions
  from there. The composite actions are engine-internal. `internal-pins.yml`,
  `dev/pin_status.py` and `dev/repin_internal.py` are gone.
- **`actions/comment-ops` and both apply paths' detect resolve `gate.ungated_envs` from the
  default branch's file.** comment-ops reads it through the contents API.
- **An unresolvable gate table refuses `shipmate apply` and `shipmate unlock` comments.**
- **The user-facing sentences name the setting, not the variable.**
- **`shipmate doctor` reports the approvers team from the file** and warns when the slug does
  not resolve in the org (`report` mode only).
- **`scripts/onboard` no longer writes `SHIPMATE_APPROVERS_TEAM`;** `--team` is printed in
  the by-hand checklist. `--vars-at-org` accepts `SHIPMATE_APP_ID` only.

### Removed

- **The `SHIPMATE_APPROVERS_TEAM` and `SHIPMATE_UNGATED_ENVS` repository variables,** and the
  `approvers-team` / `ungated-envs` inputs of `actions/comment-ops`, `actions/apply-detect`
  and `actions/apply-all-detect`.
- **`scripts/onboard` stops reporting the retired six-file workflow layout** and the
  `TERRAMATE_VERSION` and `TOFU_VERSION` repository variables.
- **`docs/upgrading.md` §Past migrations.**

### Fixed

- **An uppercase entry in `explicit_envs` or `gate.ungated_envs` is refused** rather than
  silently matching nothing. Breaking for a file carrying such an entry.
- **A key that references an environment no stack tags now warns by name:** `explicit_envs`,
  `env_order` keys and predecessors, and `gate.ungated_envs`.

## [0.30.0] — 2026-09-15

Tags `f1688c0`.

### Changed — BREAKING

- **The environment table moves out of Terramate globals into `.github/shipmate-config.yml`,** as
  four top-level keys — `layout`, `environments`, `env_order`, `explicit_envs` — read from
  the default branch. The `globals "shipmate"` block is no longer read.

### Changed

- **`env_order` and `explicit_envs` are read from the default branch**, not the checked-out
  tree.
- **Validation is strict about top-level keys and reserved names.** A fifth top-level key is
  refused by name, as is a top-level control name used as an `env_order` key.
- **One validation entry point covers all four fields.**
- **`shipmate doctor` validates the file at the commit under examination** through the
  contents API.
- **Reading the table needs Python 3.11 on the runner.** `scripts/env-config` refuses with
  the version it found.
- **`scripts/onboard`'s by-hand checklist asks for `.github/shipmate-config.yml`.**

### Removed

- **The Terramate worktree-and-evaluate read path**: no `git worktree`, no
  `terramate experimental eval`, no second evaluation in `scripts/env-order`.
- **The `layout: null` refusal.**

## [0.29.0] — 2026-09-14

Tags `1923428`. A consumer's GitHub variables and a `SHIPMATE_SECRETS` envelope reach every cell.

## [0.28.0] — 2026-09-13

Tags `b0d9a41`. A cell's identity, roles and regions come from a `globals "shipmate"` table read from the default branch, not from GitHub Environment variables.

## [0.27.1] — 2026-09-12

Tags `55bf06b`. The helper scripts share one module loader, and the wave and environment-level limits are enforced inside the functions that emit them.

## [0.27.0] — 2026-09-07

Tags `457ea2b`. One `.github/workflows/shipmate.yml` per consumer replaces six workflow files, and `shipmate doctor` gains a routing probe.

## [0.26.0] — 2026-09-06

Tags `c622ff7`. `scripts/onboard` reconciles a consumer repository's environments, App key, variables, ruleset and workflow shims in one command.

## [0.25.0] — 2026-09-06

Tags `9e12610`. The plan, drift and comment-ops job graphs move into the engine, and plan and drift check names gain a `shipmate / ` prefix.

## [0.24.0] — 2026-09-05

Tags `9916735`. The reviewed plan text is bound to the plan that executes: `actions/apply-cell` refuses a stored plan whose rendered text differs.

## [0.23.0] — 2026-09-05

Tags `d780e60`. A dispatched verb that never starts says so on the pull request, and `shipmate plan` naming a fork's pull request is refused.

## [0.22.2] — 2026-09-05

Tags `83d69cb`. The embedded Python in `actions/` moves to `scripts/`, where `ruff` lints it.

## [0.22.1] — 2026-09-05

Tags `71e1aa4`. Comments and docstrings are cut to the repository cap, and docs pages read one claim per sentence.

## [0.22.0] — 2026-08-31

Tags `cda2a93`. `actions/build-matrix` takes a `tags` query, so a drift sweep can cover a slice of the repository.

## [0.21.0] — 2026-08-29

Tags `11b31b5`. Each verb has its own consumer workflow file, and `shipmate unlock` runs in its own reusable workflow, off the apply path.

## [0.20.0] — 2026-08-27

Tags `dbcc4c5`. `shipmate plan` is a verb, and `actions/pr-facts` is the one producer of every pull-request fact the plan path decides on.

## [0.19.0] — 2026-08-25

Tags `270c03b`. Each apply check carries its plan run id, so a partially failed plan run's healthy cells are individually applicable.

## [0.18.0] — 2026-08-23

Tags `468429a`. The fork refusal keys on the head repository the wrapper states and refuses by default.

## [0.17.0] — 2026-08-23

Tags `5f4a022`. A reviewed plan carries the commit it was produced from, and an apply refuses a plan produced from a different tree.

## [0.16.2] — 2026-08-22

Tags `69da4e4`. `scripts/lock-info` strips OpenTofu's colour escape sequences, so `shipmate unlock` recognises the lock it reads.

## [0.16.1] — 2026-08-22

Tags `da5a5ff`. Fixes `v0.16.0`'s `actions/apply-detect` manifest, which did not load and broke the apply and deploy paths.

## [0.16.0] — 2026-08-22

Tags `4fda446`. A stranded state lock is visible on the pull request and releasable with `shipmate unlock <env>`.

## [0.15.0] — 2026-08-17

Tags `19de76c`. `SHIPMATE_UNGATED_ENVS` names the environments `shipmate apply` may apply without an approving review.

## [0.14.2] — 2026-08-13

Tags `741118f`. `shipmate doctor` reports ambiguous environment naming even when the declared environment set is unknown.

## [0.14.1] — 2026-08-12

Tags `8cceb4a`. A `local` backend selecting its environment through `TF_WORKSPACE` can plan.

## [0.14.0] — 2026-08-12

Tags `f485a78`. An apply that binds a GitHub Environment which does not exist is refused before any wave runs.

## [0.13.0] — 2026-08-12

Tags `181413c`. Plan and apply bind `<env>-plan` and `<env>-apply`, and `SHIPMATE_SHARED_ENVS` opts an environment into one bare `<env>` for both.

## [0.12.0] — 2026-08-11

Tags `e9eb27d`. The engine's secrets are passed by name instead of `secrets: inherit`, and an empty App key names its cause.

## [0.11.0] — 2026-08-11

Tags `4034746`. `AWS_ROLE_ARN_<WORKLOAD>` selects the apply role per workload, and `detect` fails when `terramate.config.run.env` rewrites an identity variable.

## [0.10.0] — 2026-08-09

Tags `bbd9a74`. The plan path is one `pull_request_target` workflow with a `summary` job, and plans run against the branch tip.

## [0.9.0] — 2026-08-09

Tags `12bdceb`. The cells invoke `terramate run … -- tofu …` and name the commands themselves instead of running `script` blocks.

## [0.8.1] — 2026-08-08

Tags `bec15e4`. `apply-complete` re-reads a lagging jobs listing for up to two minutes instead of stranding apply checks.

## [0.8.0] — 2026-08-08

Tags `5ee006b`. `actions/apply-detect` drops the per-wave outputs `wave0` … `wave7` in favour of the aggregate `waves` object.

## [0.7.2] — 2026-08-07

Tags `6973262`. A plan with exactly one changed cell creates its pending apply check.

## [0.7.1] — 2026-08-07

Tags `2fdf60f`. `SHIPMATE_APP_PRIVATE_KEY` is not a required `workflow_call` secret, so a dispatched `shipmate apply <env>` runs with the key on `shipmate-engine`.

## [0.7.0] — 2026-08-07

Tags `6be3d34`. The apply path can mint an AWS OIDC token, and the apply and drift cells accept an empty `state-path` for a remote backend.

## [0.6.0] — 2026-08-06

Tags `4fbb572`. `shipmate doctor` reports the secrets a plan environment holds, warning if `SHIPMATE_APP_PRIVATE_KEY` is among them.

## [0.5.0] — 2026-08-04

Tags `a5a823f`. The consumer wiring the `shipmate / gate` status depends on is checked on every plan run and by a `shipmate doctor` probe.

## [0.4.0] — 2026-08-03

Never tagged; these changes shipped in `0.5.0`.

## [0.3.1] — 2026-08-03

Tags `1efbee8`. The gate cannot be written green over unread plan evidence, and `gate-refresh` refuses to overwrite a failing gate.

## [0.3.0] — 2026-08-03

Tags `e576103`. No `pull_request`-triggered job holds the App private key, and fork pull requests are refused outright.

## [0.2.3] — 2026-07-31

Tags `07c2de1`. `terramate-io/terramate-action` moves to v3.3.0, which carries a template-injection patch.

## [0.2.2] — 2026-07-31

Tags `28d28f7`. The approvers-team membership state is compared for equality, so a `grep -q` exit 141 under `pipefail` cannot refuse a member's apply.

## [0.2.1] — 2026-07-31

Tags `8beba59`. The post-merge gate's scan is in-process, so a `grep -q` / SIGPIPE verdict cannot green a failed deploy.

## [0.2.0] — 2026-07-29

Tags `c77e2cd`. The apply check name becomes `apply / <stack> / <env>`, and workflow and job display names read as shipmate.

## [0.1.0] — 2026-07-27

Tags `aa4d8b7`. First tagged release: per-cell plan checks, wave-ordered exact-plan applies, comment-ops, the `shipmate / gate` status, post-merge deploy and nightly drift issues.
