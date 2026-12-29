# Google Cloud setup

The worked example is
[example-tfvars-gcp](https://github.com/ship-iac/example-tfvars-gcp).
The semantics of record are [`../CONTRACT.md`](../CONTRACT.md) §Cloud credentials,
§Environment table and §State backend. This page is a setup that satisfies them.

Nothing here is required to run shipmate. The engine is cloud-agnostic by
default, and accepts other remote backends
([`../CONTRACT.md`](../CONTRACT.md) §State backend).

The result: each stack × environment is one job, a *cell*. It logs in with
GitHub's OIDC token through Workload Identity Federation, as one service account
when it plans and as another when it applies. No service account key exists.
[`concepts.md`](concepts.md#cloud-login) §Cloud login shows this in one diagram.

You need:

- a shipmate release that has the `gcp` identity: `v0.71.0` or later;
- a Google Cloud project with billing enabled;
- `gcloud`, logged in as someone who may administer that project;
- `gh`, logged in as an admin of the GitHub repository;
- a resource for the stacks to manage. The page uses a storage bucket that exists,
  `WORKLOAD` below. Create one first if you have none.

The commands run in one shell, top to bottom. They set up one environment,
`dev`, of the repository `acme/infra`. Replace these values:

```bash
PROJECT=acme-infra        # the project that holds the pool, the accounts and the state
NUMBER=123456789012       # that project's number
STATE=acme-tfstate        # the state bucket to create; bucket names are global
LOCATION=us-east1         # its location
OWNER_ID=12345678         # gh api repos/acme/infra --jq .owner.id
POOL=github               # the workload identity pool to create
PLAN=shipmate-plan        # the service account ids to create
APPLY=shipmate-apply
WORKLOAD=acme-assets      # an existing bucket your stacks manage objects in
REPO=acme/infra           # the GitHub repository
```

Google's page on
[identifying projects](https://docs.cloud.google.com/resource-manager/docs/view-update-projects#identifying_projects)
shows where to read the project number.

## Project and APIs

```bash
gcloud services enable iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com \
  storage.googleapis.com cloudresourcemanager.googleapis.com --project="$PROJECT"
```

Enable the API of every other Google service your stacks manage as well.

## State in a gcs backend

Create the bucket with uniform access, public access prevention and object
versioning:

```bash
gcloud storage buckets create "gs://$STATE" --project="$PROJECT" --location="$LOCATION" \
  --uniform-bucket-level-access --public-access-prevention
gcloud storage buckets update "gs://$STATE" --versioning
cat > lifecycle.json <<'EOF'
{"rule": [{"action": {"type": "Delete"},
           "condition": {"daysSinceNoncurrentTime": 7, "matchesSuffix": [".tflock"]}}]}
EOF
gcloud storage buckets update "gs://$STATE" --lifecycle-file=lifecycle.json
```

Versioning keeps the earlier versions of each state, to recover from a bad write.
It also keeps every released lock as a noncurrent version, which the lifecycle
rule deletes after 7 days. **Keep `matchesSuffix` in that rule.** Without it the
rule deletes the state history too.

Give each stack × environment a `prefix` of its own:

```hcl
generate_hcl "backend.tf" {
  content {
    terraform {
      backend "gcs" {
        bucket = "acme-tfstate"
        prefix = "${var.env}${terramate.stack.path.absolute}"
      }
    }
  }
}
```

Put the block in a `.tm.hcl` file at the repository root, run `terramate generate`, and commit that
file and the files it writes.

`var.env` is a variable the stack declares. The environment's `vars` in the
[environment table](#the-environment-table) set it as `TF_VAR_env`. For the stack
`/stacks/dns` in `dev` the state is
`gs://acme-tfstate/dev/stacks/dns/default.tfstate`, and its lock is
`default.tflock` beside it. The backend locks with no setting.

shipmate never handles a state file ([`../CONTRACT.md`](../CONTRACT.md) §State backend).

## Workload identity pool

```bash
gcloud iam workload-identity-pools create "$POOL" --project="$PROJECT" --location=global
gcloud iam workload-identity-pools providers create-oidc github --project="$PROJECT" \
  --location=global --workload-identity-pool="$POOL" \
  --issuer-uri=https://token.actions.githubusercontent.com/ \
  --attribute-mapping=google.subject=assertion.sub \
  --attribute-condition="assertion.repository_owner_id=='$OWNER_ID'"
```

- The mapping makes the GitHub token's `sub` claim the Google subject. That claim
  names the repository and the GitHub Environment the job runs in.
- The condition compares the owner's numeric id, not its name. It admits every
  repository of that owner to the token exchange.
- The exchange alone gives access to no service account. Only the binding on each
  account ([Bind the subjects](#bind-the-subjects)) separates one repository or
  environment from another.
- Set no allowed audiences on the provider. One that lists its own must include
  the default audience ([`../CONTRACT.md`](../CONTRACT.md) §Google Cloud).

## Service accounts

Create one account per path, and no key for either:

```bash
gcloud iam service-accounts create "$PLAN" --project="$PROJECT"
gcloud iam service-accounts create "$APPLY" --project="$PROJECT"
```

A new account
[can take a minute or longer](https://docs.cloud.google.com/iam/docs/service-accounts-create)
to become usable. When a grant below answers that the account does not exist, wait and
run it again.

Give them no project-wide role. The next two sections grant each what it needs.
Environments that name the same pair of accounts share everything that pair reaches.
Create a pair for each environment to limit what one account reaches.

## State access

```bash
gcloud storage buckets add-iam-policy-binding "gs://$STATE" \
  --member="serviceAccount:$PLAN@$PROJECT.iam.gserviceaccount.com" \
  --role=roles/storage.objectViewer --condition=None
gcloud storage buckets add-iam-policy-binding "gs://$STATE" \
  --member="serviceAccount:$PLAN@$PROJECT.iam.gserviceaccount.com" \
  --role=roles/storage.objectCreator --condition=None
gcloud storage buckets add-iam-policy-binding "gs://$STATE" \
  --member="serviceAccount:$PLAN@$PROJECT.iam.gserviceaccount.com" \
  --role=roles/storage.objectAdmin \
  --condition="title=locks,expression=resource.name.endsWith('.tflock')"
gcloud storage buckets add-iam-policy-binding "gs://$STATE" \
  --member="serviceAccount:$APPLY@$PROJECT.iam.gserviceaccount.com" \
  --role=roles/storage.objectAdmin --condition=None
```

The plan account writes because `tofu init` writes an empty state, under a lock,
for a stack that has none. With `objectViewer` alone the first plan of every new
stack fails.

| In the whole bucket | Plan account | Apply account |
| --- | --- | --- |
| Read and list every state, and any secret in it | yes | yes |
| Create an object that does not exist, state included | yes | yes |
| Overwrite or delete existing state | no | yes |
| Create and delete any lock | yes | yes |

A plan runs the pull request's code with the plan account
([`hardening.md`](hardening.md) §7–9). So whoever can push a branch can use it to:

- read every state in the bucket;
- delete the lock of a running apply;
- create state for a stack that has none. That stack's first apply then acts on it.

**Use one state bucket per trust tier.** With these grants a prefix separates
nothing: `tofu init` lists the bucket's objects, and a condition on `resource.name`
[cannot restrict a listing](https://docs.cloud.google.com/storage/docs/access-control/iam#conditions).
Give each tier a bucket and a pair of accounts of its own, so that one account reaches
the state of one tier.

This limits an account, not a person. A stack's tags choose its environment, and a pull
request can change them: whoever can push a branch can run code with every plan account an
environment of the table uses. Required reviewers on a GitHub Environment hold its
cells, but a `-plan` environment must have none ([`hardening.md`](hardening.md#checklist)
row 8). To keep a writer of one tier from the state of another, put the tiers in
repositories with different writers.

To revoke a grant, use `gcloud storage buckets remove-iam-policy-binding` with the
same member and role. Once the bucket's policy holds a condition, name the binding:
`--condition=None` removes the one without a condition. `--all` removes the
[conditional ones too](https://docs.cloud.google.com/sdk/gcloud/reference/storage/buckets/remove-iam-policy-binding).

## Access to what the stacks manage

State access gives the accounts nothing else. Grant the plan account read access to
what your stacks manage, and the apply account the right to change it. Here the
stacks manage objects in one bucket:

```bash
gcloud storage buckets add-iam-policy-binding "gs://$WORKLOAD" --role=roles/storage.objectViewer \
  --member="serviceAccount:$PLAN@$PROJECT.iam.gserviceaccount.com" --condition=None
gcloud storage buckets add-iam-policy-binding "gs://$WORKLOAD" --role=roles/storage.objectAdmin \
  --member="serviceAccount:$APPLY@$PROJECT.iam.gserviceaccount.com" --condition=None
```

Grant on the resource, not on the project, where the service allows it. A
project-wide storage role reaches the state bucket too.

## Project and region

Write both in the `provider` block:

```hcl
provider "google" {
  project = "acme-infra"
  region  = "us-east1"
}
```

A `gcp` identity sets neither. A GitHub variable whose name starts with `GOOGLE_`,
`GCLOUD_` or `CLOUDSDK_`, such as `GOOGLE_PROJECT`, does not reach a cell
under that name
([`../CONTRACT.md`](../CONTRACT.md#export-policy) §Export policy).

## The environment table

`.github/shipmate-config.yml` names the provider and the two accounts once, as an
identity. Each environment names an identity:

```yaml
# .github/shipmate-config.yml
layout: tf_vars

identities:
  dev:
    gcp:
      provider: projects/123456789012/locations/global/workloadIdentityPools/github/providers/github
      plan: shipmate-plan@acme-infra.iam.gserviceaccount.com
      apply: shipmate-apply@acme-infra.iam.gserviceaccount.com

environments:
  dev:
    vars: {TF_VAR_env: dev}
    identity: dev
```

- `provider` holds the project number, not the project id.
- `plan` and `apply` are full addresses.
- The engine reads the file from the default branch, so a pull request cannot change
  the table. Its stack tags still choose the environment and the workload, and so one
  of the accounts the table lists ([State access](#state-access)).
- Merge the file before the first plan
  ([`getting-started.md`](getting-started.md) §Write the table).

An account can differ per workload, the `workload/<name>` tag of a stack, through a
map or the placeholder `{workload}`. The environment then lists the workloads it
admits:

```yaml
# .github/shipmate-config.yml
layout: tf_vars

identities:
  prod:
    gcp:
      provider: projects/123456789012/locations/global/workloadIdentityPools/github/providers/github
      plan: plan-{workload}@acme-infra.iam.gserviceaccount.com
      apply:
        core: shipmate-apply@acme-infra.iam.gserviceaccount.com
        network: network-apply@acme-infra.iam.gserviceaccount.com

environments:
  prod:
    vars: {TF_VAR_env: prod}
    identity: prod
    workloads: [core, network]
```

All workloads of an environment share one GitHub subject per path. Every plan cell
of `prod` can log in as every listed plan account, and every apply cell as every
listed apply account. The map keeps a stack from using the wrong account by
mistake. It does not stop code that asks for another one.

`split: false` on an environment gives its plan and apply cells one GitHub
Environment, so one subject, and both use `gcp.apply`. Pull-request code then
runs with the apply account, and an identity that sets `gcp.plan` is refused
([`hardening.md`](hardening.md) §7–9).

[`../CONTRACT.md`](../CONTRACT.md) §Environment table has every key and refusal.

## GitHub Environments

**Do this before you bind an account.** `scripts/onboard`
([`getting-started.md`](getting-started.md) §Run onboard) creates `dev-plan` and
`dev-apply`. It sets a deployment branch policy on `dev-apply` only. Any branch
can hold a workflow that names `dev-plan`, and without a policy that workflow gets
the environment's subject, and so the plan account.

Admit only the default branch, here `main`, to `dev-plan`:

```bash
ENVIRONMENT=dev-plan
echo '{"deployment_branch_policy":{"protected_branches":false,"custom_branch_policies":true}}' |
  gh api -X PUT "repos/$REPO/environments/$ENVIRONMENT" --input -
gh api -X POST "repos/$REPO/environments/$ENVIRONMENT/deployment-branch-policies" \
  -f name=main -f type=branch
```

Then check in the repository's settings that both environments list that branch and
no other. A later `scripts/onboard` run leaves the plan environment's policy alone.

The policy does not keep pull-request code away from either account, because shipmate's
own runs start at the default branch:

- A plan cell runs the pull request's code with the plan account.
- `shipmate unlock dev` runs it with the apply account, in each cell whose apply check
  is pending, and reads no review decision. Whoever can push a branch and comment the
  command reaches the apply account, unless `dev-apply` has required reviewers.
- `shipmate apply dev` runs it with the apply account too. It refuses a required but missing
  approval, unless `dev` sets `review: false`. Requested changes or an unreadable review
  decision still block it.

[`hardening.md`](hardening.md#what-pull-request-code-holds) lists what each job holds and
when it runs without an approval.

## Bind the subjects

A binding lets one GitHub subject use one service account. Take the subject from a
token, not from a pattern. Its form
[depends on the repository](https://docs.github.com/en/actions/reference/security/oidc#immutable-subject-claims):
older repositories have one without numeric ids, and an owner can customise it.

Before you bind an account, its GitHub Environment must exist and admit only the default
branch ([GitHub Environments](#github-environments)). Without that policy, a binding
admits a workflow on any branch.

The credentials step prints the subject when Google refuses a login. With the table and
the workflow file in place as well:

1. Open a pull request that changes a stack. Its plan cells fail in the step
   `Configure cloud credentials` with `Google Cloud issued no access token for the
   service account`, and the message names the
   `principal://…/subject/…` that needs the role.
2. Check that the subject names your repository and `dev-plan`. If it does not name
   the environment, stop: the binding would admit other jobs of the repository.
3. Bind it to the plan account. The shell needs the variables from the top of this page:

   ```bash
   ACCOUNT=$PLAN
   SUBJECT='repo:acme@12345678/infra@987654321:environment:dev-plan'
   gcloud iam service-accounts add-iam-policy-binding "$ACCOUNT@$PROJECT.iam.gserviceaccount.com" \
     --project="$PROJECT" --role=roles/iam.workloadIdentityUser --condition=None \
     --member="principal://iam.googleapis.com/projects/$NUMBER/locations/global/workloadIdentityPools/$POOL/subject/$SUBJECT"
   ```

4. Comment `shipmate plan`. A new binding
   [can take minutes](https://docs.cloud.google.com/iam/docs/access-change-propagation)
   to work.
5. Comment `shipmate apply`. The apply cells are refused the same way. Check that
   the subject names `dev-apply`, and run the command of step 3 again with
   `ACCOUNT=$APPLY` and that subject. Then comment `shipmate apply` again.

Rules for every binding:

- One binding per GitHub Environment, with the exact `principal://…/subject/…`.
  A `principalSet://` member admits more than one job.
- Never bind a `-plan` subject to an apply account.
- Google refuses a subject of
  [more than 127 bytes](https://docs.cloud.google.com/iam/docs/reference/rest/v1/projects.locations.workloadIdentityPools.providers).
  A long repository or environment name can reach that.
- Remove the binding when you delete or rename the environment. GitHub creates an
  environment when a job names it, with no protection rules, so a leftover binding
  is a way back in for whoever can push a branch.

[`troubleshooting.md`](troubleshooting.md#the-google-cloud-login-is-refused) lists
every refusal of the login.

## What the credentials step does

You write no credentials step. Every job that runs a cell has one, before the cell.
For a `gcp` identity it makes three calls:

1. It requests the job's GitHub OIDC token.
2. It exchanges the token at Google's Security Token Service.
3. It requests an access token for the service account.

If one fails, no cell step runs. If all succeed, the step writes a credential file
outside the checkout and exports its path as `GOOGLE_APPLICATION_CREDENTIALS`. The
`google` provider and the `gcs` backend log in through that file.
[`../CONTRACT.md`](../CONTRACT.md) §Google Cloud has the details.

The file holds no key and no Google token. It holds the job's bearer for requesting
GitHub OIDC tokens, and that is a secret: whoever reads it can log in as the job
while the bearer is valid. On a GitHub-hosted runner it was valid for 22,200
seconds, about 6 hours (measured 2026-12-23). A cell that runs longer cannot renew its
login.

Where you run self-hosted runners, make them ephemeral. The engine does not delete the
file. The runner empties its temporary directory at the start and end of each job, so on
a reused machine a killed job leaves the file until the next job starts.

[`aws.md`](aws.md) §Runner choice covers which runner each job uses, for every
cloud.

## Two clouds in one stack

An environment logs in to one cloud. For a stack that needs a second one, keep that
cloud's key in `SHIPMATE_SECRETS` under a name of your own, and set the provider's
variable from it in `terramate.config.run.env`
([`../CONTRACT.md`](../CONTRACT.md#export-policy) §Export policy, "A stack that
needs a second cloud"). [`setup-reference.md`](setup-reference.md) §Variables and
secrets your stacks need shows a `run.env` that reads such a key.

A second Google project needs no key. Grant the service accounts a role in it.
