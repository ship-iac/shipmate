# Working with coding agents

For a coding agent on a repository that uses shipmate, and for the person who sets its limits. An
agent works as a person does: it opens a pull request, reads the plan, and comments.

## Rules for an agent

Copy these into the repository's agent instructions, such as `AGENTS.md`:

```text
Infrastructure changes go through shipmate, on a pull request.
- Never run `tofu apply`, `tofu import`, `tofu state` or `tofu force-unlock` yourself.
- Open a pull request from a branch of this repository. Forks are not planned.
- Run `terramate fmt` and `terramate generate` before you push. A plan refuses stale output.
- Wait for the plan, read every cell, and report creates, changes and destroys to the reviewer.
- Do not comment `shipmate apply` or `shipmate unlock` unless a person asked for it on this change.
- Do not edit .github/workflows/ or .github/shipmate-config.yml unless that is the task.
- When a command is refused, report the reply. Do not look for another way to apply.
```

## Read the state of a pull request

Everything an agent needs is on the pull request's head commit. These calls only read:

```bash
repo=<owner>/<repo>
sha=$(gh pr view <number> -R "$repo" --json headRefOid --jq .headRefOid)

# The gate: its state, and the reason
gh api "repos/$repo/commits/$sha/statuses?per_page=100" \
  --jq 'map(select(.context == "shipmate / gate"))[0] | "\(.state): \(.description)"'

# One line per cell to apply: status, conclusion, counts, name
gh api --paginate "repos/$repo/commits/$sha/check-runs?per_page=100" \
  --jq '.check_runs[] | select(.app.slug != "github-actions")
        | select(.name | startswith("shipmate / apply / "))
        | [.status, .conclusion // "-", .output.title, .name] | @tsv'

# The plan of one cell
gh api --paginate "repos/$repo/commits/$sha/check-runs?per_page=100" \
  --jq '.check_runs[] | select(.app.slug != "github-actions")
        | select(.name == "shipmate / apply / <env> / <stack>") | .output.summary'
```

The `app.slug` filter matters: the jobs of an apply run share the name prefix, and GitHub Actions
authors those.

| On the head commit | Meaning | Next |
| --- | --- | --- |
| No `shipmate / gate` status | No plan run has published yet | Wait, then look at the pull request's shipmate run |
| Gate `pending`, apply checks `queued` | Planned, not applied | Report the plan. Wait for a person |
| Gate `pending`, description names a plan run | A plan is publishing | Wait |
| Gate `pending`, description says `behind` | The base branch changed the same stack | Update the branch |
| Gate `failure` | The plan is incomplete | Read the description. It names the failed check |
| Gate `success` | Nothing left to apply | The pull request can merge |
| Apply check title starts `Failed:` | That cell did not apply | Report the error. A person decides on the next apply |
| Apply check title is `State not saved` | The apply may have run and its state is not known saved | Stop, and follow [troubleshooting](troubleshooting.md) |

[Branch protection](branch-protection.md) lists every gate state.

## Commands

A command is a line of its own in a pull request comment, for example:

```bash
gh pr comment <number> -R <owner>/<repo> --body "shipmate plan"
```

| Command | Changes infrastructure |
| --- | --- |
| `shipmate help`, `shipmate doctor` | No |
| `shipmate plan` | No |
| `shipmate apply`, `shipmate apply <env>` | Yes |
| `shipmate unlock <env>` | No, but it releases a state lock that a running apply can hold |
| `shipmate unlock <env> --evict` | No, but the pull requests that held those cells must plan again |

👀 on the comment means shipmate accepted the command. 🚀 means a run took it. The result is a new
comment.

## Limit what an agent can apply

shipmate authorizes the account that comments. It cannot tell an agent from the person whose token
the agent uses.

- **An account with read access** can open no branch and gets every command but `shipmate help`
  refused.
- **An account with write access** can push a branch, and can apply whatever the ruleset's review
  rule allows.
- **A comment from an account whose login ends in `[bot]`** is ignored. An agent that runs as a
  GitHub App can open pull requests, which are planned, and cannot apply by comment.

Push access is authority over the engine even without a comment. A workflow file on a branch runs with
the repository's secrets, and an `apply_mode: auto` environment applies after a person's push, or a
push made with that person's token. [Hardening](hardening.md) has the settings that limit both.

Two settings hold whoever writes the comment:

- Required reviewers on the `<env>-apply` environments: a person approves each deployment
  ([hardening](hardening.md), row 6 and its plan limits).
- A ruleset with a required code-owner review, and no `review: false` on the environments that matter
  ([branch protection](branch-protection.md)).

## Pages for agents

- [`llms.txt`](https://ship-iac.github.io/shipmate/llms.txt) lists every page with a link to its
  Markdown.
- [`CONTRACT.md`](../CONTRACT.md) is the specification. Search it for a string instead of loading it
  whole.
- [Troubleshooting](troubleshooting.md) has a heading per error text.
