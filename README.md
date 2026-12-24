# shipmate

Plan and apply OpenTofu from pull requests with Terramate and GitHub Actions. No server, no database.

An apply runs the exact plan saved for its commit and never re-plans: a plan
whose variable fingerprint changed, or that state moved under, is refused
([`CONTRACT.md`](CONTRACT.md) §Apply-match fingerprint, §Comment-ops, §Apply
result comment). That fixes which plan
applies, not who reviewed it. [`CONTRACT.md`](CONTRACT.md) §Comment-ops states
the reviews and approvals an apply waits for; an `apply_mode: auto` environment
needs no approving code review.

shipmate applies before merge. A `shipmate apply` comment, or the autoplan for
an `apply_mode: auto` environment, applies a pull request's saved plans; the
merge starts no apply. Where the GitHub plan offers rulesets, a ruleset that
requires `shipmate / gate` from the shipmate App holds the merges it applies to
until the gate is `success`; a bypass actor's merge is not held.
[`docs/concepts.md`](docs/concepts.md) §Apply before merge has the flow, what a
merge the gate did not hold leaves, and the flows shipmate does not support.

## See it run

[repo-example-stacks#698](https://github.com/ship-iac/repo-example-stacks/pull/698)
bumps one stack's version and shows the plan comment, the apply by
`shipmate apply` comment, `shipmate / gate` turning `success`, and the merge.

## Status

shipmate is in early development. Action inputs, check names, and tag grammar
may change between commits. Pin every shipmate reusable workflow by commit SHA,
never by a tag or branch name: a commit SHA is immutable, so the engine a
workflow runs changes only when its pin changes. Whether a pin bump is reviewed
depends on the repository's own rules. Each release has a tag, which lets
Dependabot's `github-actions` ecosystem propose the bump. Move every engine
reference in one change ([`docs/releasing.md`](docs/releasing.md) §Re-pin a
consumer). `shipmate doctor` reports a pin that differs from the latest release.
See [`CONTRACT.md`](CONTRACT.md) §Consumption.

## Why setup is not two clicks

shipmate has no server, so the App's private key lives in your repository.
GitHub hands a *repository* secret to any workflow on any branch, including a
workflow file a branch introduces. So the key is not a repository secret: it
lives as an environment secret on `shipmate-engine`, whose deployment branch
policy names only the default branch.

The one extra environment is the price of not operating a service.

[`docs/github-app.md`](docs/github-app.md) §Key-exposure boundary has the
mechanism. [`docs/hardening.md`](docs/hardening.md) has the full threat model
and what it deliberately does not claim.

## Documentation

Start with [`docs/getting-started.md`](docs/getting-started.md), one page from a
Terramate repository to its first applied pull request.
[`docs/README.md`](docs/README.md) indexes the docs pages,
[`CONTRACT.md`](CONTRACT.md) is the spec, and
[`CONTRIBUTING.md`](CONTRIBUTING.md) covers contributing.

## Example repositories

Three sample repos exercise shipmate end to end against local state with zero
cloud credentials, one per common IaC layout. They are the best place to see the
workflows wired up:

- [repo-example-stacks](https://github.com/ship-iac/repo-example-stacks) — `tf_vars` layout, variable-driven backend (`TF_VAR_env` / `TF_VAR_region`)
- [repo-example-folders](https://github.com/ship-iac/repo-example-folders) — folder-per-env/region (no injected identity variables)
- [repo-example-workspaces](https://github.com/ship-iac/repo-example-workspaces) — workspace-per-env (`TF_WORKSPACE`)

Two more run on a real cloud and need its credentials:

- [repo-example-stacks-aws](https://github.com/ship-iac/repo-example-stacks-aws) — the `stacks` flavor flattened (stacks at the repo root, plus `sandbox/box`) on AWS: S3 backend with native locking, GitHub OIDC roles, one SSM parameter per stack × environment
- [repo-example-tfvars-gcp](https://github.com/ship-iac/repo-example-tfvars-gcp) — `tf_vars` layout on Google Cloud: `gcs` backend, Workload Identity Federation, one storage object per stack × environment

## Development

[`docs/development.md`](docs/development.md) has the repository layout, the
toolchain, and the testing model. See also [`CONTRIBUTING.md`](CONTRIBUTING.md).

**Trademarks.** Terramate is a trademark of Terramate GmbH; Terraform is a
trademark of HashiCorp; OpenTofu is a project of the Linux Foundation. shipmate
is an independent project and is not affiliated with, endorsed by, or sponsored
by any of them; their marks are used only to identify the tools shipmate works
with.
