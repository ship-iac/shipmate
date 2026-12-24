![shipmate: OpenTofu plan and apply, inside the pull request](assets/img/banner.svg)

# Plan, review and apply OpenTofu in the pull request

shipmate plans each changed Terramate stack in each of its environments, applies the saved plans when
you comment `shipmate apply`, and reports one status that can hold the merge until they are applied.
It runs in your repository's own GitHub Actions. No server, no database.

[Get started](docs/getting-started.md) ·
[How it works](docs/concepts.md) ·
[Live pull request](https://github.com/ship-iac/repo-example-stacks/pull/698) ·
[All docs](docs/README.md)

[![CI](https://github.com/ship-iac/shipmate/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/ship-iac/shipmate/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/ship-iac/shipmate)](https://github.com/ship-iac/shipmate/releases)
[![License](https://img.shields.io/github/license/ship-iac/shipmate)](LICENSE)

> **Early development.** Action inputs, check names and tag grammar can change between releases.
> Pin by commit SHA and read the [changelog](CHANGELOG.md) before you move the pin.

## One pull request, start to finish

![A pull request: shipmate comments the plan of one cell, a reader comments shipmate apply, shipmate comments that the cell applied, and the shipmate / gate status is success](assets/img/pull-request.svg)

1. **Open a pull request.** Each changed stack × environment pair, a *cell*, gets its own plan job and
   its own check.
2. **Read the plan.** One comment lists every cell. Each cell's apply check holds its plan.
3. **Comment `shipmate apply`.** The saved plans apply in dependency order, and the result comes back
   as a comment.
4. **Merge** once `shipmate / gate` is `success`. The merge itself applies nothing.

The picture is redrawn, and shortened, from
[repo-example-stacks#698](https://github.com/ship-iac/repo-example-stacks/pull/698), where you can read
the real plan, commands and checks.

## What it does

- **Applies the saved plan, never a new one.** An apply is refused when the commit, the plan's
  variables or the state have changed since the plan. That fixes *which* plan applies. Who must
  review it stays with your branch ruleset and environments.
- **Applies before the merge.** A ruleset that requires `shipmate / gate` holds a merge until its
  cells are applied. A bypass actor's merge is not held, and private repositories on GitHub Free have
  no rulesets.
- **Orders applies from the graph.** Stacks apply in waves along Terramate's `after` edges,
  `needs` puts one environment before another, and independent parts apply side by side.
- **Locks each cell to one pull request.** A second pull request cannot roll back what an open one
  applied. The lock is a git ref.
- **Turns drift into pull requests.** A scheduled sweep plans the default branch and opens one pull
  request per drifted environment, with the plan on it.
- **Runs without stored cloud keys.** A cell gets its cloud role through GitHub OIDC, with separate
  roles for plan and apply.
- **Checks its own setup.** `shipmate doctor` reports missing or risky settings, and an engine pin
  that differs from the latest release.

## Where everything lives

| What | Where |
| --- | --- |
| Orchestration | GitHub Actions in your repository: one workflow file that calls the engine by commit SHA |
| Configuration | `.github/shipmate-config.yml`, read from the default branch |
| Which stack runs where | `env/<name>` tags on your Terramate stacks |
| State | Your OpenTofu backend. A local backend's state is kept encrypted in the Actions cache |
| Saved plans | Actions artifacts, encrypted with a key you hold. The plan text on the pull request is readable |
| Locks | Git refs in your repository |
| Cloud credentials | A role per environment and path, assumed per job |
| GitHub App key | A secret on one GitHub Environment, open to the default branch only |

## Quickstart

You need admin on a GitHub repository of Terramate stacks, plus `gh`, `terramate` and Python 3.12
with PyYAML on your machine.

1. Tag each stack with the environments it runs in: `tags = ["env/dev-eu", "env/prod-eu"]`.
2. Describe those environments:

   ```yaml
   # .github/shipmate-config.yml
   layout: tf_vars
   environments:
     dev-eu:
       vars: {TF_VAR_env: dev-eu, TF_VAR_region: eu-west-1}
     prod-eu:
       vars: {TF_VAR_env: prod-eu, TF_VAR_region: eu-west-1}
       needs: [dev-eu]          # dev-eu applies first
       apply_mode: targeted     # only `shipmate apply prod-eu` reaches it
   ```

3. From your repository, register a GitHub App, install it, and let `onboard` create the rest:

   ```bash
   git clone https://github.com/ship-iac/shipmate ../shipmate
   git -C ../shipmate checkout "$(gh release view -R ship-iac/shipmate --json tagName --jq .tagName)"

   python3 ../shipmate/scripts/register-app --name shipmate-<owner> --repo <owner>/<repo> --out <key file>
   # Install the App on the repository in the browser, then:
   python3 ../shipmate/scripts/onboard --app-id <app-id> --key <key file> --dry-run
   ```

   Give the key file an absolute path outside both checkouts. Drop `--dry-run` when the list of writes looks right.
4. Merge the files it wrote, run `onboard` once more for the gate ruleset, then open a pull request
   that changes a stack.

[Getting started](docs/getting-started.md) has every step with its check, and cloud credentials.

## Commands

Comment these on a pull request. All but `help` need write access.

| Command | What it does |
| --- | --- |
| `shipmate plan` | Plans again. Also plans a draft |
| `shipmate apply` | Applies every pending cell, one environment level at a time. Skips `apply_mode: targeted` |
| `shipmate apply <env>` | Applies one environment |
| `shipmate unlock <env>` | Releases a stale state lock. With `--evict`, releases cells other pull requests hold |
| `shipmate doctor` | Reports setup problems. Read-only |
| `shipmate help` | Lists the commands |

[`CONTRACT.md`](CONTRACT.md#comment-ops) has the exact grammar and what each command requires.

## When it fits

| Good fit | Look elsewhere |
| --- | --- |
| Code on GitHub | Code on GitLab or Bitbucket |
| Terramate stacks and OpenTofu | Stacks without Terramate, or a pipeline that must run the Terraform CLI |
| Applying in the pull request, before the merge | Applying after the merge, a branch per environment, promoting a tag |
| Long-lived environments | An environment per pull request |
| Nothing extra to operate | A web UI or an API |

Each cell is its own job, so a private repository pays runner time per cell. One plan holds at most
256 cells.

## Why setup is not two clicks

shipmate has no server, so the App's private key lives in your repository. GitHub hands a
*repository* secret to any workflow on any branch, including a workflow file a branch introduces. So
the key is a secret on the `shipmate-engine` environment, which only the default branch can use.

That environment is the price of not operating a service. [`docs/github-app.md`](docs/github-app.md#key-exposure-boundary)
has the mechanism. [`docs/hardening.md`](docs/hardening.md) has the threat model, and
[what none of it fixes](docs/hardening.md#what-none-of-this-fixes).

## Example repositories

The first three run on local state with no cloud account, one per common layout:

| Repository | Layout |
| --- | --- |
| [repo-example-stacks](https://github.com/ship-iac/repo-example-stacks) | `tf_vars`: one configuration per stack, variables per environment |
| [repo-example-folders](https://github.com/ship-iac/repo-example-folders) | `folder`: a directory per environment and region |
| [repo-example-workspaces](https://github.com/ship-iac/repo-example-workspaces) | `workspace`: an OpenTofu workspace per environment |
| [repo-example-stacks-aws](https://github.com/ship-iac/repo-example-stacks-aws) | `tf_vars` on AWS: S3 backend with native locking, OIDC roles |

## Documentation

| To | Read |
| --- | --- |
| Set it up | [Getting started](docs/getting-started.md), then [Setup reference](docs/setup-reference.md) |
| Understand it | [Concepts](docs/concepts.md) |
| Secure it | [Branch protection](docs/branch-protection.md), [Hardening](docs/hardening.md) |
| Fix a failure | [Troubleshooting](docs/troubleshooting.md): search it for the error text |
| Look up exact behaviour | [`CONTRACT.md`](CONTRACT.md) |

[ship-iac.github.io/shipmate](https://ship-iac.github.io/shipmate/) has the same pages with search and
dark themes, and [`llms.txt`](https://ship-iac.github.io/shipmate/llms.txt) for agents.

## Project

- **Versions.** Pin every engine reference by commit SHA, never by tag or branch, and move them in one
  change ([how](docs/releasing.md#re-pin-a-consumer)). Each release has a tag, so Dependabot can
  propose the bump.
- **Contribute.** [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`docs/development.md`](docs/development.md).
  The [code of conduct](CODE_OF_CONDUCT.md) applies.
- **Report a vulnerability** in private: [`SECURITY.md`](SECURITY.md).
- **License.** [Apache-2.0](LICENSE).

**Trademarks.** Terramate is a trademark of Terramate GmbH; Terraform is a trademark of HashiCorp;
OpenTofu is a project of the Linux Foundation. shipmate is an independent project and is not
affiliated with, endorsed by, or sponsored by any of them; their marks are used only to identify the
tools shipmate works with.
