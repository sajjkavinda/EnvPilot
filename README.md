# Environment variable portal for Devs to push without nodding the Plat team 

Run the portal from this directory. The Bitbucket repository holds the service folders. Each immediate service directory becomes an application when it has a supported file at `<service>/<environment>/<filename>`. The UI labels the environments dev, staging and prod. The prod label corresponds to the master environment ID and master/ folder. The Bitbucket target branch is configured independently. The portal discovers `values.yaml`, `values-europe-central.yaml` and the older spelling `values-central-europe.yaml` independently. The first edit to a blank file writes a top-level `env` list.

## Test against Bitbucket from your Mac

1. In your Bitbucket Cloud workspace, create **env-var-test-repo** and choose its target branch. Add a file such as **payments/dev/values.yaml**. Commit it to that branch. You can use the example below or copy the **contents** of sample-repo into the repository root. An empty directory alone cannot be committed to Git.

   ```yaml
   env:
     - name: LOG_LEVEL
       value: "info"
     - name: SERVICE_PORT
       value: "8080"
   ```

2. Use a Bitbucket Cloud scoped API token belonging to a user with access to the test repository. For this local test the adapter needs user/account read (to identify the requesting operator), repository read/write and pull-request read/write. Typical scoped API-token names are `read:user:bitbucket`, `read:repository:bitbucket`, `write:repository:bitbucket`, `read:pullrequest:bitbucket`, `write:pullrequest:bitbucket`. Use the Atlassian account email for that token. Apply your usual review and branch protections to the target branch.

3. Start Docker Desktop. In Terminal, enter the extracted **env-var-portal** folder and run:

   ```sh
   bash start-bitbucket.sh
   ```

   Supply the workspace slug, email and token. Press Return at the branch prompt to use the repository’s default branch, or enter your test branch. The script starts the backend and UI, binds the UI to loopback, and prints a local access code. The browser asks for this temporary portal code. The Bitbucket token is supplied only to the backend as a Compose secret. Use a current Docker Desktop with Compose v2. The launcher keeps the two mounted secret files in a private directory on your Mac until you stop the test. Keep the printed access code private. Restart the script to generate a new code.

4. Open **http://127.0.0.1:8182** and enter the printed code. Select **Applications → payments → dev → values.yaml**. Choose **Add variable**, enter a new name such as **CHECKOUT_LABEL** and the text **wave two**, then save to draft. You can add more variables before reviewing the diff and creating one PR. Follow the link to Bitbucket and inspect the changed file. Merging follows your normal review process.

5. Add another file, for example **notifications/staging/values.yaml**, to the same branch in Bitbucket. Click **Refresh services** on the Applications page. Developers with access can add ordinary variables to the new service immediately. No portal image rebuild, database reset or application manifest is involved.

Stop the test and remove its local secret files with `bash start-bitbucket.sh stop`. For a busy port run `PORTAL_PORT=8183 bash start-bitbucket.sh` and use the URL printed by the script. Single-operator Bitbucket mode is for a developer's loopback interface. Use live mode with Okta for a shared deployment.

## Offline simulation

From this directory run `docker compose up --build -d`, then open **http://127.0.0.1:8180**. The base images and dependencies must be available at build time. This mode reads the supplied **sample-repo/** directory through a read-only bind mount. To use an existing checkout instead:

```sh
LOCAL_REPO=/absolute/path/to/env-var-test-repo docker compose up --build -d
```

Edit or add files in that checkout and click **Refresh services**. Simulated PRs and immutable branch snapshots persist in the named volume. The mounted files are read-only to the portal. Choose **example-worker → dev → values.yaml** to try Kubernetes Secret references. Stop with `docker compose down`.

## Choose the values file

Select a service and environment. **Values file** shows the filenames committed in that directory on the target branch. Inside **Add variable** or **Edit variable**, **Destination values file** lets you choose again before entering the value. Switching loads the selected file and its own values. If a variable you were editing is absent there, the dialog offers to add it. Switching with pending edits asks before discarding them. Review the full path and before/after values, then create one PR for that file.

To try both files offline, select **example-worker → dev** and edit `REGION`. `values.yaml` starts with `us-east-1` and `values-europe-central.yaml` starts with `eu-central-1`. If a filename is missing in Bitbucket, commit that file under the service/environment folder and click **Refresh services**. A blank file is enough.

## Repository contract

| Path in env-var-test-repo | Service | Environment |
|---|---|---|
| payments/dev/values.yaml | payments | dev |
| payments/dev/values-europe-central.yaml | payments | dev |
| payments/staging/values.yaml | payments | staging |
| payments/master/values.yaml | payments | master |
| notifications/dev/values.yaml | notifications | dev |

Use folder names that start with a letter, digit or underscore and contain only letters, digits, dots, underscores or hyphens (up to 128 characters). Use existing approved filenames. Nested directories, symlinks, unrelated files and unsupported environment names do not become editable targets.

The standard section is `env`, a list of name/value or name/valueFrom entries. A blank file initializes as `env: []`; its first edit writes the entries. Existing scalar maps under `env_variables` or `env_variable` can still be edited in place for older charts. For a chart that reads `.Values.env`, select **Convert … to an env list in this PR** before editing. The preview identifies the conversion. Numeric and boolean map values become strings, and protected literals must be removed or replaced with an approved Secret reference before conversion. Secret references store only the Secret name and key. Unsupported or mixed schemas fail validation.

## Configuration and tests

Developers can add new plain variables in **Add variable**. For example, use `CHECKOUT_LABEL=wave two`, `INVENTORY_REGION=eu-west-2` or a new name of your choice. The supplied policies set `allow_unlisted_plain` to `true`. A service-specific rule in `plain_rules` or a shared rule in `plain_defaults` can constrain a particular variable, such as the permitted log levels. Credentials belong in Secret references. The portal checks sensitive names and recognizable credential formats on the backend. A password can look like ordinary text, so only enter values suitable for committing to Git.

**Upgrading an existing installation.** Extract the updated portal and rerun `bash start-bitbucket.sh` once, or `docker compose up --build -d` for the offline demo. If you maintain a custom policy, add `values-europe-central.yaml` to its `filenames` list to discover that spelling. Set `"allow_unlisted_plain": true` once and remove the old `TEST_VAR` rule if you want it to accept general text. Omitting the switch preserves the older explicit allowlist. Enabling it also shows ordinary existing, previously unlisted values to users with access. Keep credentials in your secret store before enabling it for an existing repository.

Local launchers load **config/demo.json**. The EKS deployment uses **deploy/policy.json**. Both enforce role and environment grants and the approved Secret name/key pairs in `secret_refs`.

[Architecture and API](docs/architecture.md) · [Development and verification](docs/development.md) · [Shared deployment on EKS and Okta](docs/operations.md)
