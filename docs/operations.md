# Production setup and operations

## Portal repository

Create a separate portal repository and import this source. The supplied pipeline belongs there. Use env-var-test-repo as the configuration repository. Put deployment settings in your normal reviewed infrastructure configuration. Deploy the portal itself with your established ECR and Argo CD process after testing. Its runtime only proposes changes to workload configuration.

## Okta

1. Create an OIDC **Single-Page Application**. Enable Authorization Code with PKCE, assign the intended groups and use a public client without a client secret.
2. Set the sign-in redirect URI to `https://<internal-portal-host>/auth/callback` and the sign-out redirect URI to `https://<internal-portal-host>/`. Use exact URIs. Configure the portal origin as an Okta trusted origin for browser requests as required.
3. Use a custom authorization server for the portal API. Configure its audience and a delegated scope such as `config.manage`. Add a filtered **groups** claim to the **access token** and an access policy granting the SPA that scope. The backend also checks the Okta client-ID claim `cid` and `scp`. An ID token alone cannot authorize an API request.
4. Set the exact issuer (including its authorization-server path), client ID, audience, scope and portal origin in `deploy/settings.env`. Set the issuer origin in `deploy/csp.conf`. Map real Okta group names to roles in `deploy/policy.json`. Test each role with direct API requests as well as the UI.
5. Connect from the VPN, verify callback and logout, and check that expiration requires another sign-in. Tokens live in the SPA's memory. Restrict access to browser diagnostics, IdP logs and any ALB logs containing callback query strings.

## Bitbucket Cloud

Use a dedicated service account with the narrowest repository memberships. Grant the values repository the permissions needed to read files, write a feature branch/commit, read PR history and create PRs. For scoped API tokens these correspond to repository read/write and pull-request read/write scopes. Select the minimum supported scopes for these operations in your Bitbucket administration UI. Configure the exact immutable UUID of the PR author as `BITBUCKET_BOT_UUID`, including braces where returned by Bitbucket.

The adapter uses HTTP Basic authentication with the service account email and a scoped Bitbucket API token. Create a Secrets Manager secret with a JSON SecretString containing the fields `email` and `api_token`. Inject them using your organization's secret-provisioning process. Keep the token out of files, command-line arguments, screenshots, logs and the frontend. Put only the secret ARN and AWS region in backend settings. The SDK reads it through Pod Identity and refreshes its local cache every two minutes. Rotate using the same ARN.

Branch permissions are a separate control from token scopes. Protect the actual destination branch against service-account pushes, force pushes and merges. Permit the service identity to write its feature branch namespace. Restrict other writers to that namespace where supported. Preserve mandatory reviewers, merge checks and successful build requirements. Review existing Pipelines branch filters so a feature commit cannot deploy a workload ahead of PR approval. The portal API has no merge method.

Set the workspace slug and actual target branch. The adapter addresses env-var-test-repo. Set filename and environment allowlists, group roles, optional value constraints, the unlisted-variable policy and permitted Secret references in policy.json.

## Workload identity and secrets

Install the EKS Pod Identity Agent through the cluster's existing add-on management process. Run the backend on supported EKS nodes with access to the agent. The AWS SDK receives its projected Pod Identity token and endpoint from EKS. Default Kubernetes API service-account token mounting is disabled. The UI has its own service account with no AWS role.

`deploy/identity.tf` defines an IAM role and association for the `portal-api` service account in `gitops-portal`. Its trust conditions restrict the requested session tags to the cluster, namespace and service account. Its permissions allow `GetSecretValue` for only the portal's Bitbucket secret. For a customer-managed KMS key, supply its exact ARN and grant the role access in the key policy. The optional decrypt statement is constrained to Secrets Manager and the same secret ARN.

The Terraform also defines the internal ALB security group. Supply the cluster name, full secret ARN and specific corporate/VPN client CIDRs, and review the plan against your VPC. Use an existing approved security group instead if managed centrally. Keep the portal role separate from the cluster's logging role and the external-secrets controller. The portal reads no application secrets from AWS or Kubernetes. An existing ExternalSecret must populate names and keys referenced by workload charts.

## EKS deployment

1. Build and scan the frontend and backend images, push them to their approved ECR repositories, and replace the two `REPLACE_*_IMAGE` values in the Deployments with immutable image digests.
2. Fill in `deploy/settings.env` and `deploy/policy.json`. Keep `PORTAL_MODE=live`. Kustomize generates versioned ConfigMaps and updates the Deployment references when configuration changes. Platform administrators manage portal access policies via the deployment repository's reviewed change process.
3. Apply the reviewed IAM/SG resources through your infrastructure workflow. Ensure the existing AWS Load Balancer Controller, Pod Identity Agent, VPC CNI policy enforcement (or another supported NetworkPolicy engine), CoreDNS and logging collector are operational.
4. Choose two private ALB subnets in different AZs. Fill in their IDs, actual subnet CIDRs, ALB security group, internal hostname and region-matching ACM certificate ARN in `ingress.yaml`, `network.yaml`, backend settings and CSP. The ingress listens on HTTPS 443 and declares the internal scheme. Both Kubernetes Services are ClusterIP.
5. Route the private DNS hostname to the internal ALB using a private Route 53 hosted zone and corporate DNS forwarding. The ALB security group should accept HTTPS only from VPN/on-prem client CIDRs. Verify VPC routes and target security groups. The backend and UI NetworkPolicies permit ALB ingress only from the configured subnets. Adapt DNS allowances if you use NodeLocal DNS. The backend egress policy allows DNS, the Pod Identity endpoint and HTTPS. Restrict destinations further using your existing egress firewall/private Secrets Manager endpoint. Standard NetworkPolicy has no DNS-name filtering.
6. Render and validate on an authorized workstation. Use your existing platform release process to apply the portal application.

```sh
kubectl kustomize deploy > /tmp/gitops-portal-rendered.yaml
kubectl apply --dry-run=server -f /tmp/gitops-portal-rendered.yaml
terraform -chdir=deploy init
terraform -chdir=deploy plan -var-file=/path/to/reviewed.tfvars
```

The dry-run assumes the namespace already exists for validating namespaced resources. For a new namespace, stage the namespace through your normal bootstrap process. Review all replacement values before rollout. The readiness and liveness probes check process availability without continuously polling Okta, AWS or Bitbucket; the authenticated smoke test checks those dependencies.

## CloudWatch and audit

Enable application log collection using the cluster's existing CloudWatch Observability add-on/Fluent Bit setup. Configure its application log group, restricted reader access, retention and encryption under the platform logging policy. Stdout from backend pods includes one JSON event per successful submission. Confirm the collector parses the container's log field as JSON. The app pod itself needs no CloudWatch permission.

A Logs Insights query for collectors exposing parsed fields:

```text
fields @timestamp, requester, application, environment, path, branch, url, state
| filter event = "configuration_pr"
| sort @timestamp desc
| limit 100
```

For collectors wrapping the JSON in `log`, filter that field for `configuration_pr` and parse it according to the existing Fluent Bit format. Audit records carry added, updated and removed variable **names**. A Bitbucket PR creation and the application log write are separate operations. Use Bitbucket PR history to reconcile an interrupted submission or an unavailable collector. Future durable storage can implement the existing audit interface.

## Release smoke test

Sign in from the VPN as a developer and confirm staging/master access is denied by the API. Preview an approved change on a nonproduction target. Verify the Bitbucket diff touches one source file and the intended env fields. Verify the PR URL, status and corresponding audit event. Have a normal reviewer approve and merge under the existing process. Confirm Pipelines and Argo CD handle deployment. If a chart consumes variables via a ConfigMap, rollout behavior depends on that chart's pod template and restart strategy; changing this portal does not change the workload template.

Test a stale submission by loading a configuration, changing its target file through another normal PR, and reviewing the original draft. The API returns a reload conflict. Test from outside the approved network that the private portal is inaccessible.

## Troubleshooting

| Symptom | Action |
|---|---|
| Protected literal or rejected plain write | Check the sensitive-name rules and per-application format policy. The supplied policy allows new ordinary variables. Older custom policies need allow_unlisted_plain enabled once for this workflow. Use an approved Secret reference for credentials. |
| Secret reference rejected in a regional file | Check which file is selected. A legacy scalar map supports literal values. If the chart reads .Values.env, explicitly convert that file to an env list and select an approved secretKeyRef. |
| 401 | Check the issuer, API audience, client ID, scope, groups claim, token expiration, clock synchronization and connectivity to issuer keys. |
| 403 | Check backend application/environment grants and Origin. Setting a role in the browser has no effect. |
| 409 | Reload and reapply the draft. For a lost PR response, retry the identical proposal first. If a partial feature branch cannot be reused, inspect it and clean it up under your normal branch ownership policy. |
| 422 | Inspect the validation message. Check scalar types, duplicates, mixed YAML schemas, unsupported aliases and the plain/secret policy. |
| 502 or 503 | Check repository slug, branch, bot UUID, credential rotation, Pod Identity association, KMS policy, DNS and egress. Health probes may succeed while an upstream service is unavailable. |
| Okta callback or token exchange blocked | Verify exact internal redirect origin, trusted origin, audience and the issuer host in the frontend CSP. |
| Internal ALB has unhealthy targets | Check subnet CIDRs, health-check path, security groups, policy enforcement, pod probes and ingress controller events. |
