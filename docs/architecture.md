# Architecture

One repository provides the discovery contract. The backend pins the configured target branch to a commit and lists files at a maximum depth of three, following Bitbucket pagination. Indexing uses directory metadata. Values bodies are fetched separately when an authorized target is opened. The service list checks the branch head on each refresh and reuses the catalog when the revision matches. Role checks are keyed by service and environment.

The backend resolves a server-generated target ID. It compares SHA-256 of the original file bytes before staging a change, round-trips supported YAML and verifies the result. Other YAML fields and unaffected byte ranges survive the edit. Blank input is the one case initialized as a new env list. A legacy scalar map can be explicitly converted on the selected file with convert_to_env. The conversion preserves key order and unrelated settings and turns scalars into string entries. Both preview and submission use the same change operations.

Submission creates a request-specific feature branch at the checked revision, uploads one file and verifies the parent, changed paths and content. The API rechecks discovery and target content before opening a PR. Identical retries can recover an existing commit or PR. A conflicting target or unexpected branch produces HTTP 409. Normal Bitbucket merge controls govern later changes. The application writes no Kubernetes resources. Audit records include user, variable names, operation types, file, branch, time and PR status. Values stay out of audit logs.

The mock adapter snapshots mounted files for reproducible simulated commits. The single-operator Bitbucket adapter reads its API token from a Docker secret and requires a separate random bearer code on API requests. Production uses Okta PKCE, RS256 JWT validation, group-based authorization and AWS Secrets Manager via Pod Identity. The React client stores bearer credentials in memory.

## API

FastAPI exposes the generated contract at /api/openapi.json. GET /api/applications refreshes discovery. Each service has /api/applications/{id}, /environments and /config or /variables (the latter three appended to the service path). To load a config, supply environment and configuration target ID. POST /api/config/validate, /api/config/preview and /api/config/pull-requests accept an explicit proposal with a version, UUIDv4 request ID and typed edits. GET /api/pull-requests and /api/pull-requests/{id} return authorized history and status. /health and /ready check the running process.

## Troubleshooting

| Symptom | Check |
|---|---|
| No services | Verify the workspace slug and target branch. Commit at least one file named values.yaml, values-europe-central.yaml or values-central-europe.yaml under service/dev, service/staging or service/master. Refresh services. |
| Repository or branch unavailable | Check the exact branch, token read scopes and repository membership. |
| Local access code rejected | Use the code from the latest start-bitbucket.sh invocation. |
| Bitbucket identity check failed | Check Atlassian email, API token, account-read scope and network access. |
| 403 opening a file | Check your service and environment grants in the active policy. |
| 409 on submit | Reload the latest file and review again. An already-created partial branch is preserved for inspection. |
| Protected literal or rejected new setting | Check sensitive names, recognizable credentials and explicit value rules. For a custom allowlist, check allow_unlisted_plain. Secret references require a supported chart and an approved Secret name/key. |
| Port in use | Set PORTAL_PORT before startup. Use the resulting loopback URL. |
