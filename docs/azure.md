# Azure setup

The worked example is
[example-tfvars-azure](https://github.com/ship-iac/example-tfvars-azure).
The semantics of record are [`../CONTRACT.md`](../CONTRACT.md) §Cloud credentials,
§Environment table and §State backend. This page is a setup that satisfies them.

Nothing here is required to run shipmate. The engine is cloud-agnostic by
default, and accepts other remote backends
([`../CONTRACT.md`](../CONTRACT.md) §State backend).

The result: each stack × environment is one job, a *cell*. It logs in with
GitHub's OIDC token as a Microsoft Entra application, one when it plans and
another when it applies. Neither application has a password or a certificate.
[`concepts.md`](concepts.md#cloud-login) §Cloud login shows this in one diagram.

You need:

- a shipmate release that has the `azure` identity: `v0.74.0` or later;
- an Azure subscription, and a role on it that may create resources and assign roles,
  such as Owner;
- the right to register applications in the subscription's Microsoft Entra tenant;
- `az`, logged in as that person, and `jq`;
- `gh`, logged in as an admin of the GitHub repository.

This page is the Azure part of [`getting-started.md`](getting-started.md), in three visits:

1. [Before you start](getting-started.md#before-you-start), once the stacks are tagged: every
   section up to [The environment table](#the-environment-table).
2. [Write the table](getting-started.md#write-the-table), once the App is installed:
   [The environment table](#the-environment-table). Then go on there with onboarding, which creates
   the GitHub Environments, and the setup pull request.
3. Before [the first infrastructure pull request](getting-started.md#open-your-first-infrastructure-pull-request):
   [GitHub Environments](#github-environments), [Bind the subjects](#bind-the-subjects) and
   [The first state of a stack](#the-first-state-of-a-stack).

The commands set up one environment, `dev`, of the repository `acme/infra`. Replace these
values, and run this block again in each new shell:

```bash
SUBSCRIPTION=22222222-2222-2222-2222-222222222222   # az account show --query id
TENANT=11111111-1111-1111-1111-111111111111         # az account show --query tenantId
GROUP=acme-tfstate        # the resource group to create
LOCATION=northeurope      # its location
ACCOUNT=acmetfstate       # the storage account to create; a global name, 3 to 24 of a-z and 0-9
STATE=dev-state           # the container to create for the state of dev
WORKLOAD=dev              # a container to create, in which the stacks manage blobs
PLAN=shipmate-infra-dev-plan     # the applications to create, with names no other one in the tenant has
APPLY=shipmate-infra-dev-apply
REPO=acme/infra           # the GitHub repository
```

## State in an azurerm backend

Create one storage account, with shared keys and anonymous blob access off, blob versioning
and container soft delete on, and one state container per environment:

```bash
az account set -s "$SUBSCRIPTION"
az provider register -n Microsoft.Storage --wait
az group create -n "$GROUP" -l "$LOCATION"
az storage account create -g "$GROUP" -n "$ACCOUNT" -l "$LOCATION" --sku Standard_LRS --kind StorageV2 \
  --allow-blob-public-access false --allow-shared-key-access false --min-tls-version TLS1_2
az storage account blob-service-properties update -g "$GROUP" -n "$ACCOUNT" --enable-versioning true \
  --enable-container-delete-retention true --container-delete-retention-days 30
for container in "$STATE" "$WORKLOAD"; do
  az storage container-rm create -g "$GROUP" --storage-account "$ACCOUNT" -n "$container"
done
```

- A role assigned on a container reaches that container only, so one account can hold
  the state of every environment.
- A shared key reaches every container of the account. With shared keys off, no account
  key opens it.
- The account's endpoint stays reachable from any network, which GitHub's hosted runners need.

Versioning keeps the earlier versions of each state, to recover from a bad write. A deleted
container takes its versions with it, and
[soft delete](https://learn.microsoft.com/en-us/azure/storage/blobs/soft-delete-container-overview)
keeps the whole container for 30 days.
A lifecycle rule deletes old versions, in every container of the account:

```bash
cat > lifecycle.json <<'EOF'
{"rules": [{"enabled": true, "name": "old-versions", "type": "Lifecycle",
            "definition": {"filters": {"blobTypes": ["blockBlob"]},
                           "actions": {"version": {"delete": {"daysAfterCreationGreaterThan": 365}}}}}]}
EOF
az storage account management-policy create -g "$GROUP" --account-name "$ACCOUNT" --policy @lifecycle.json
```

The rule counts from the day a version's content was written, not from the day it was
replaced ([Azure's run conditions](https://learn.microsoft.com/en-us/azure/storage/blobs/lifecycle-management-policy-structure#action-run-conditions)).
The backend's lock and unlock add versions too, and those keep the day of the content.
When a state that nobody changed for a year is overwritten, the rule can delete the version
before the write as soon as it runs. Choose a number longer than your stacks stay unchanged, or leave the rule out.

Give each stack a `key` of its own, and each environment its container:

```hcl
generate_hcl "backend.tf" {
  content {
    terraform {
      backend "azurerm" {
        storage_account_name = "acmetfstate"
        container_name       = "${var.env}-state"
        key                  = "infra${terramate.stack.path.absolute}.tfstate"
      }
    }
  }
}
```

Put the block in a `.tm.hcl` file at the repository root, run `terramate generate`, and commit that
file and the files it writes.

`var.env` is a variable the stack declares. The environment's `vars` in the
[environment table](#the-environment-table) set it as `TF_VAR_env`. For the stack
`/dns` in `dev` the state is the blob `infra/dns.tfstate` in the container
`dev-state`. The backend locks with a lease on that blob, with no setting.

For a run by hand, log in with `az login` and set `ARM_USE_AZUREAD=true`. Without it
OpenTofu asks for the account's shared key. In a cell the credentials step sets it.

shipmate never handles a state file ([`../CONTRACT.md`](../CONTRACT.md) §State backend).

## Applications

Register one application per path. First check that the names are free. This must print nothing:

```bash
az ad app list --filter "displayName eq '$PLAN' or displayName eq '$APPLY'" --query '[].displayName' -o tsv
```

If one application has the name, `az ad app create` does not refuse: it changes that application
and returns its id. A second repository bound to it shares its permissions.

Each application needs a service principal, which is what holds roles in the subscription:

```bash
PLAN_APP=$(az ad app create --display-name "$PLAN" --sign-in-audience AzureADMyOrg --query appId -o tsv)
APPLY_APP=$(az ad app create --display-name "$APPLY" --sign-in-audience AzureADMyOrg --query appId -o tsv)
PLAN_SP=$(az ad sp create --id "$PLAN_APP" --query id -o tsv)
APPLY_SP=$(az ad sp create --id "$APPLY_APP" --query id -o tsv)
```

`PLAN_APP` and `APPLY_APP` are the client ids, which the environment table names.
`PLAN_SP` and `APPLY_SP` are the ids that role assignments take.

Create no password and no certificate for either. Give them no role on the
subscription. The next two sections grant each what it needs. Environments that name
the same pair of applications share everything that pair reaches. Create a pair for
each environment to limit what one application reaches.

A user-assigned managed identity with a federated credential should work in place of an
application: not tested.

## State access

```bash
SCOPE="/subscriptions/$SUBSCRIPTION/resourceGroups/$GROUP/providers/Microsoft.Storage/storageAccounts/$ACCOUNT"
az role assignment create --role "Storage Blob Data Reader" \
  --assignee-object-id "$PLAN_SP" --assignee-principal-type ServicePrincipal \
  --scope "$SCOPE/blobServices/default/containers/$STATE"
az role assignment create --role "Storage Blob Data Contributor" \
  --assignee-object-id "$APPLY_SP" --assignee-principal-type ServicePrincipal \
  --scope "$SCOPE/blobServices/default/containers/$STATE"
```

When a command answers that the principal does not exist, wait and run it again. A new
role assignment
[can take up to 10 minutes](https://learn.microsoft.com/en-us/azure/storage/blobs/assign-azure-role-data-access)
to work.

| In the whole container | Plan application | Apply application |
| --- | --- | --- |
| Read and list every state, and the plaintext secrets in it. An encrypted state also needs its key | yes | yes |
| Create, overwrite or delete a state | no | yes |
| Take or break a lock | no | yes |
| Delete the container, which soft delete can undo | no | yes |

A plan needs no lock: shipmate plans with `-lock=false`. It does need the state to
exist ([The first state of a stack](#the-first-state-of-a-stack)).

A plan runs the pull request's code with the plan application
([`hardening.md`](hardening.md) §7–9). So whoever can push a branch can use it to read
every state in the container, and to change none.

**Use one state container per trust tier.** Give each a pair of applications of its own, so
that one application reaches the state of one tier. Grant neither application a role
that manages the storage account or its resource group, such as Contributor: it can turn shared
keys on and delete the account. Keep what the stacks manage in other resource groups
where they need such a role.

This limits an application, not a person. A stack's tags choose its environment, and a
pull request can change them: whoever can push a branch can run code with every plan
application an environment of the table uses. Required reviewers on a GitHub Environment
hold its cells, but a `-plan` environment must have none
([`hardening.md`](hardening.md#checklist) row 8). To keep a writer of one tier from the
state of another, put the tiers in repositories with different writers.

## Access to what the stacks manage

State access gives the applications nothing else. Grant the plan application read
access to what your stacks manage, and the apply application the right to change it.
Here the stacks manage blobs in one container:

```bash
az role assignment create --role "Storage Blob Data Reader" \
  --assignee-object-id "$PLAN_SP" --assignee-principal-type ServicePrincipal \
  --scope "$SCOPE/blobServices/default/containers/$WORKLOAD"
az role assignment create --role "Storage Blob Data Contributor" \
  --assignee-object-id "$APPLY_SP" --assignee-principal-type ServicePrincipal \
  --scope "$SCOPE/blobServices/default/containers/$WORKLOAD"
for principal in "$PLAN_SP" "$APPLY_SP"; do
  az role assignment create --role Reader \
    --assignee-object-id "$principal" --assignee-principal-type ServicePrincipal --scope "$SCOPE"
done
```

`azurerm_storage_blob` and `azurerm_storage_container` also read the storage account
through Azure Resource Manager. A role on the container does not cover that, so both
applications need `Reader` on the account. `Reader` shows the account's settings, and no
blob and no key.

Grant on the resource, not on the subscription. A storage role on the subscription
reaches the state containers too.

## Provider settings

```hcl
provider "azurerm" {
  storage_use_azuread = true
  features {}
}
```

- `features {}` is required, also when it is empty.
- `storage_use_azuread` makes the provider reach blobs with the job's login. A storage
  account whose shared keys are off needs it.
- The subscription comes from the environment table: the credentials step sets it as
  `ARM_SUBSCRIPTION_ID`.

The grants on this page fit `azurerm` 5 or later, which
[registers no resource provider by default](https://github.com/hashicorp/terraform-provider-azurerm/blob/main/website/docs/guides/5.0-upgrade-guide.html.markdown).
Version 4 registers a set of them in the subscription, which neither application may do: there, set
`resource_provider_registrations = "none"` in the block. Register each resource provider your
stacks need once, as `Microsoft.Storage` above.

A GitHub variable whose name starts with `ARM_` or `AZURE_` does not reach a cell under
that name, and some are refused ([`../CONTRACT.md`](../CONTRACT.md#export-policy) §Export policy).

## The environment table

`.github/shipmate-config.yml` names the tenant, the subscription and the two
applications once, as an identity. Each environment names an identity. Keep the ids in
GitHub variables. In a new shell, look the client ids up first
([Bind the subjects](#bind-the-subjects)):

```bash
gh variable set AZ_TENANT_ID -R "$REPO" -b "$TENANT"
gh variable set AZ_SUBSCRIPTION_ID -R "$REPO" -b "$SUBSCRIPTION"
gh variable set AZ_DEV_PLAN -R "$REPO" -b "$PLAN_APP"
gh variable set AZ_DEV_APPLY -R "$REPO" -b "$APPLY_APP"
```

```yaml
# .github/shipmate-config.yml
layout: tf_vars

identities:
  dev:
    azure:
      tenant: {vars: AZ_TENANT_ID}
      subscription: {vars: AZ_SUBSCRIPTION_ID}
      plan: {vars: AZ_DEV_PLAN}
      apply: {vars: AZ_DEV_APPLY}

environments:
  dev:
    vars: {TF_VAR_env: dev}
    identity: dev
```

- `plan` and `apply` are client ids, not object ids. Every value is a whole UUID.
- An id can be written out in place of `{vars: NAME}`. A variable keeps it out of the
  file, not out of the logs: a resolved value is printed there
  ([`../CONTRACT.md`](../CONTRACT.md) §Variable references).
- Whoever may edit the variables chooses the applications, without a review and also between a
  plan and its apply ([`hardening.md`](hardening.md) §7–9). Define them on the
  repository or the organization, never on `shipmate-engine`.
- Start no such variable with `ARM_` or `AZURE_`. The table can read it, but a cell does not
  export it. Most are skipped with a line in the log. One that configures the state backend,
  such as `ARM_ENVIRONMENT`, fails every cell.
- A stack that needs the subscription id in its code gets it from the environment's
  `vars`, as `TF_VAR_subscription_id: {vars: AZ_SUBSCRIPTION_ID}`. Declare that variable
  `sensitive` to keep it out of the plan comment.
- The engine reads the file from the default branch, so a pull request cannot change
  the table. Its stack tags still choose the environment and the workload, and so one
  of the applications the table lists ([State access](#state-access)).
- Merge the file before the first plan
  ([`getting-started.md`](getting-started.md) §Write the table).

An application or a subscription can differ per workload, the `workload/<name>` tag of a
stack, through a map. An Azure id takes no `{workload}` placeholder. The environment then
lists the workloads it admits:

```yaml
# .github/shipmate-config.yml
layout: tf_vars

identities:
  prod:
    azure:
      tenant: 11111111-1111-1111-1111-111111111111
      subscription:
        core: 22222222-2222-2222-2222-222222222222
        network: 33333333-3333-3333-3333-333333333333
      plan: 44444444-4444-4444-4444-444444444444
      apply:
        core: 55555555-5555-5555-5555-555555555555
        network: 66666666-6666-6666-6666-666666666666

environments:
  prod:
    vars: {TF_VAR_env: prod}
    identity: prod
    workloads: [core, network]
```

All workloads of an environment share one GitHub subject per path. Every plan cell
of `prod` can log in as every listed plan application, and every apply cell as every
listed apply application. The map keeps a stack from using the wrong application by
mistake. It does not stop code that asks for another one.

`split: false` on an environment gives its plan and apply cells one GitHub
Environment, so one subject, and both use `azure.apply`. Pull-request code then
runs with the apply application, and an identity that sets `azure.plan` is refused
([`hardening.md`](hardening.md) §7–9).

[`../CONTRACT.md`](../CONTRACT.md) §Environment table has every key and refusal.

## GitHub Environments

**Do this before you bind an application.** `scripts/onboard`
([`getting-started.md`](getting-started.md) §Run onboard) creates `dev-plan` and
`dev-apply`. It sets a deployment branch policy on `dev-apply` only. Any branch
can hold a workflow that names `dev-plan`, and without a policy that workflow gets
the environment's subject, and so the plan application.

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

The policy does not keep pull-request code away from either application, because
shipmate's own runs start at the default branch:

- A plan cell runs the pull request's code with the plan application.
- `shipmate unlock dev` runs it with the apply application, in each cell whose apply
  check is pending, and reads no review decision. Whoever can push a branch and comment the
  command reaches the apply application, unless `dev-apply` has required reviewers.
- `shipmate apply dev` runs it with the apply application too. It refuses a required but
  missing approval, unless `dev` sets `review: false`. Requested changes or an unreadable
  review decision still block it.

[`hardening.md`](hardening.md#what-pull-request-code-holds) lists what each job holds and
when it runs without an approval.

## Bind the subjects

A federated credential lets one GitHub subject log in as one application. The GitHub
Environment must exist and admit only the default branch first
([GitHub Environments](#github-environments)). Without that policy, the credential
admits a workflow on any branch.

These commands need GitHub's default subject. This must print `true`:

```bash
gh api "repos/$REPO/actions/oidc/customization/sub" --jq .use_default
```

With `false` the subject is customised, which the engine does not support
([`hardening.md`](hardening.md) §7–9). It can leave the environment out, and plan and apply jobs
then present the same subject. The commands below build the default subject only, so bind nothing
while it is customised. This goes back to the
[default](https://docs.github.com/en/actions/reference/security/oidc):

```bash
gh api -X PUT "repos/$REPO/actions/oidc/customization/sub" -F use_default=true
```

It changes the subject that every cloud sees for this repository. Before you run it, adapt each
trust policy, binding or credential that names the customised one.

In a new shell, look the client ids up:

```bash
PLAN_APP=$(az ad app list --filter "displayName eq '$PLAN'" --query '[].appId' -o tsv)
APPLY_APP=$(az ad app list --filter "displayName eq '$APPLY'" --query '[].appId' -o tsv)
printf 'plan: %s\napply: %s\n' "$PLAN_APP" "$APPLY_APP"
```

Each line must show one id: a display name is not unique. Then bind:

```bash
PREFIX=$(gh api "repos/$REPO/actions/oidc/customization/sub" --jq .sub_claim_prefix)
bind() { # <client id> <GitHub Environment>
  jq -n --arg name "$2" --arg subject "$PREFIX:environment:$2" \
    '{name: $name, issuer: "https://token.actions.githubusercontent.com", subject: $subject, audiences: ["api://AzureADTokenExchange"]}' > credential.json
  az ad app federated-credential create --id "$1" --parameters @credential.json --query subject -o tsv
}
bind "$PLAN_APP" dev-plan
bind "$APPLY_APP" dev-apply
```

Each `bind` prints the subject it admits, such as
`repo:acme@12345678/infra@987654321:environment:dev-plan`. Check that it names your
repository and the environment. The numeric ids are the
[immutable form](https://docs.github.com/en/actions/reference/security/oidc#immutable-subject-claims):
older repositories have a subject without them.

Azure compares the issuer, subject and audience these commands set
[exactly](https://learn.microsoft.com/en-us/entra/workload-id/workload-identity-federation-considerations).
When none matches, the step `Configure cloud credentials` fails with
`Azure issued no access token for the client` and names the three values the job presented. A
new credential can take minutes to work.

Rules for every credential:

- One credential per GitHub Environment, with its exact subject.
- Never give an apply application the subject of a `-plan` environment.
- An application holds
  [at most 20](https://learn.microsoft.com/en-us/entra/workload-id/workload-identity-federation-considerations)
  federated credentials. An application that several environments share needs one for each.
- Remove the credential when you delete or rename the environment. GitHub creates an
  environment when a job names it, with no protection rules, so a leftover credential
  is a way back in for whoever can push a branch.

[`troubleshooting.md`](troubleshooting.md#the-azure-login-is-refused) lists
every refusal of the login.

## The first state of a stack

The first plan of a new stack fails in `tofu init` with
`AuthorizationPermissionMismatch`. For a stack that has no state, `init` writes an empty one
under a lock, and the plan application may not write. Create that state once per
environment, with the rights of the apply application. An existing state is left as it is.

**From a workflow.** Copy
[`first-state.yml`](https://github.com/ship-iac/example-tfvars-azure/blob/main/.github/workflows/first-state.yml)
from the sample to your default branch. It runs under `<env>-apply`, checks out nothing
and runs no stack code. Change in it:

- the environments offered as options, and the names of the variables that hold the ids;
- the storage account, the container and the key, to match your `backend` block;
- the pattern of the component name, if a stack lies below another directory: it admits no `/`;
- `@main`, to the commit SHA your `shipmate.yml` pins.

If the repository has a list of allowed actions, add `opentofu/setup-opentofu@*` to it.

Then start it, and plan again when it is green:

```bash
gh workflow run first-state.yml -R "$REPO" -f environment=dev -f component=dns
```

**By hand.** You need `Storage Blob Data Contributor` on the state container. Owner of
the subscription is not enough: it holds no access to blobs. Log in once:

```bash
az login
export ARM_USE_AZUREAD=true
```

Then, for each state, in a new empty directory:

```bash
dir=$(mktemp -d) && cd "$dir" &&
printf 'terraform {\n  backend "azurerm" {}\n}\n' > main.tf &&
tofu init -input=false -reconfigure -backend-config="storage_account_name=$ACCOUNT" \
  -backend-config="container_name=$STATE" -backend-config="key=infra/dns.tfstate"
```

**Never run `tofu init` with write access in the checkout of an unreviewed branch.** It
trusts the branch's `backend` block and downloads the modules the branch names.

The empty directory does not fit two kinds of stack:

- A stack that encrypts its state needs `tofu init` with its own encryption configuration
  and key: not tested. A stack that encrypts only its plans does not.
- A stack that uses a workspace needs that workspace too. While it does not exist, a plan fails
  with the same 403, in `tofu init`, `tofu workspace select` or `tofu plan`. Create it with
  `tofu workspace new <workspace>` after the `init`: creating it by hand is not tested.

The setup ends here. Go on with
[Open your first infrastructure pull request](getting-started.md#open-your-first-infrastructure-pull-request).

## Write access for plans

A plan application that may write state needs no first state created for it. That is
convenient, and not the default here. Whoever can push a branch can then:

- **make a running apply lose its state.** The plan application can break that apply's
  lock, and the apply can then no longer save. What it created is missing from the
  state, and the next plan creates it again. Versioning does not help, because the new
  state was never written;
- **overwrite any state in the container.** The next apply acts on it unless someone
  notices. Versioning keeps the version before, for recovery.

`Storage Blob Data Contributor` is too wide for this: it can also delete every state and
the container. Use a role that reads and writes blobs and deletes none. In a new shell, look up
the service principal of the plan application, from the `PLAN_APP` of
[Bind the subjects](#bind-the-subjects), and set the scope:

```bash
PLAN_SP=$(az ad sp show --id "$PLAN_APP" --query id -o tsv)
SCOPE="/subscriptions/$SUBSCRIPTION/resourceGroups/$GROUP/providers/Microsoft.Storage/storageAccounts/$ACCOUNT"
```

Then create the role and assign it:

```bash
cat > state-role.json <<EOF
{"Name": "shipmate-state-plan", "IsCustom": true,
 "Description": "Read and write OpenTofu state blobs without deleting them.",
 "Actions": [], "NotActions": [], "NotDataActions": [],
 "DataActions": [
   "Microsoft.Storage/storageAccounts/blobServices/containers/blobs/read",
   "Microsoft.Storage/storageAccounts/blobServices/containers/blobs/write",
   "Microsoft.Storage/storageAccounts/blobServices/containers/blobs/add/action"],
 "AssignableScopes": ["/subscriptions/$SUBSCRIPTION/resourceGroups/$GROUP"]}
EOF
az role definition create --role-definition @state-role.json
ROLE=$(az role definition list --name shipmate-state-plan \
  --scope "/subscriptions/$SUBSCRIPTION/resourceGroups/$GROUP" --query '[0].id' -o tsv)
az role assignment create --role "$ROLE" \
  --assignee-object-id "$PLAN_SP" --assignee-principal-type ServicePrincipal \
  --scope "$SCOPE/blobServices/default/containers/$STATE"
```

`ROLE` is empty until Azure lists the new role. Wait, and run the last two commands again.

## What the credentials step does

You write no credentials step. Every job that runs a cell has one, before the cell.
For an `azure` identity it makes two calls:

1. It requests the job's GitHub OIDC token.
2. It exchanges the token at Microsoft Entra for an access token of the application.

If one fails, no cell step runs. If both succeed, the step exports the tenant, the
subscription, the client id and the login method as `ARM_*` variables, and no token. The
`azurerm` provider and backend then log in themselves.
[`../CONTRACT.md`](../CONTRACT.md) §Cloud credentials has the details.

A login that succeeds proves no role. A missing role shows as a 403 at `tofu init` or
later.

[`aws.md`](aws.md) §Runner choice covers which runner each job uses, for every
cloud.
