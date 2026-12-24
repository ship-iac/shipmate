# shipmate documentation

Setup, operation and troubleshooting for a repository that consumes shipmate,
plus the two pages a maintainer of the engine needs.

## Consumers

In reading order.

| Page | What it is |
| --- | --- |
| [`getting-started.md`](getting-started.md) | One page from a Terramate repository to its first applied pull request. Start here. |
| [`setup-reference.md`](setup-reference.md) | What `scripts/onboard` writes, each GitHub Environment, the table's keys, the workflow file's routes, optional channels and recipes. |
| [`aws.md`](aws.md) | S3 backend, GitHub OIDC roles, the environment table's identities. |
| [`gcp.md`](gcp.md) | `gcs` backend, Workload Identity Federation, service accounts and what each may do, the environment table's identities. |
| [`github-app.md`](github-app.md) | Register and install the App; the `shipmate-engine` environment. |
| [`branch-protection.md`](branch-protection.md) | Require `shipmate / gate`; the reproducible ruleset. |
| [`drift.md`](drift.md) | Scheduled drift detection, applying a drift pull request, scoping a sweep, and what it costs. |
| [`troubleshooting.md`](troubleshooting.md) | `shipmate doctor`, who may ask for its report, and the failures consumers hit. |
| [`concepts.md`](concepts.md) | How it works: fan-out, checks-first, comment-ops, the environment/tag model, apply before merge. |
| [`hardening.md`](hardening.md) | Who can make the engine act at all, and what none of it fixes. |

## Maintainers

| Page | What it is |
| --- | --- |
| [`development.md`](development.md) | Repo layout, toolchain, testing model, how guard tests must be written. |
| [`releasing.md`](releasing.md) | Re-pinning a consumer with `scripts/repin`; cutting a release: the manifest-load check, publishing the tag, and smoking the live path before it. |

[`../CONTRACT.md`](../CONTRACT.md) is the spec behind all of it — check names,
the environment model, tag grammar, pinning and the comment grammar. Read it
when you need the exact semantics rather than an explanation of them.
