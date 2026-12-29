# Documentation

Each page is one of three kinds. A *task* page is a procedure to follow. A *concept* page explains.
A *reference* page is for looking things up.

## Set it up

| Page | Kind | Read it to |
| --- | --- | --- |
| [Getting started](getting-started.md) | Task | Take a Terramate repository to its first applied pull request. Start here |
| [GitHub App](github-app.md) | Task | Register and install the App, place its key, rotate it |
| [Branch protection](branch-protection.md) | Task | Require `shipmate / gate`, and look up what each gate state means |
| [AWS](aws.md) | Task | Set up the S3 backend and the GitHub OIDC roles |
| [Google Cloud](gcp.md) | Task | Set up the `gcs` backend, Workload Identity Federation and the service accounts |
| [Azure](azure.md) | Task | Set up the `azurerm` backend, the Entra applications and a new stack's first state |
| [Setup reference](setup-reference.md) | Reference | See what `scripts/onboard` writes, each environment, the workflow file's routes and optional recipes |

## Understand it

| Page | Kind | Read it to |
| --- | --- | --- |
| [Concepts](concepts.md) | Concept | Follow a pull request through plan, checks, apply and merge |
| [Hardening](hardening.md) | Concept | Learn who can make the engine act, how to limit that, and what no setting fixes |

## Operate it

| Page | Kind | Read it to |
| --- | --- | --- |
| [Troubleshooting](troubleshooting.md) | Task | Find a failure by its error text, or read a `shipmate doctor` report |
| [Drift](drift.md) | Task | Schedule a drift sweep, apply a drift pull request, see what a sweep costs |
| [Re-pin a consumer](releasing.md#re-pin-a-consumer) | Task | Move a repository to a new release |
| [Working with coding agents](agents.md) | Reference | Let an agent read plans and gate states, and limit what it can apply |

## Look it up

| Page | Kind | Read it to |
| --- | --- | --- |
| [`CONTRACT.md`](../CONTRACT.md) | Reference | Get exact semantics: check names, configuration keys, tag and comment grammar, permissions |
| [Changelog](../CHANGELOG.md) | Reference | See what each release changed and how to move to it |

## Work on shipmate

| Page | Kind | Read it to |
| --- | --- | --- |
| [Contributing](../CONTRIBUTING.md) | Task | Report a problem, propose a change, send it |
| [Development](development.md) | Reference | Find your way in the repository, run the checks, write a guard test |
| [Releasing](releasing.md) | Task | Cut a release |
| [Governance](../GOVERNANCE.md) | Reference | See who decides and how a maintainer is added |
| [Maintainers](../MAINTAINERS.md) | Reference | See who maintains shipmate |
| [Security policy](../SECURITY.md) | Task | Report a vulnerability in private |
| [Code of conduct](../CODE_OF_CONDUCT.md) | Reference | Conduct and enforcement |
