# Local development and tests

Use Python 3.12 and Node 22.13+ (or 24).

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r backend/requirements.txt
(cd backend && python -m unittest discover -v)
(cd frontend && npm install && npm run test:unit && npm run build)
(cd frontend && npx playwright install chromium && npm run test:e2e)
```

For separate dev servers, run `PORTAL_MODE=mock python -m uvicorn portal.api:create_app --factory --port 8000` from backend, and `npm run dev` from frontend. Open http://127.0.0.1:5173. Set LOCAL_REPO to an absolute checkout path if desired. Playwright needs both development ports free.

The backend tests exercise signup-free mock discovery, directory changes between requests, an inventory of 307 services, initialization of blank values, YAML preservation, RBAC, JWTs, local operator authentication, real HTTP request shapes with mocked Bitbucket responses, pagination, changed targets, branch/commit/PR creation, status tracking and retry after a PR-service outage. Dockerfiles, a browser-test image and a portal-specific Bitbucket test/scan pipeline are provided. Review and lock resolved dependencies and image digests in the release environment.

Delivery checks passed 39 backend tests and four frontend unit tests. The self-service regression test creates four unlisted variables in one PR, simulates its merge and checks their values when reopening the configuration. The mocked Bitbucket adapter tests add and update variables in both standard and regional files, compare the untouched sibling byte for byte and verify a legacy-to-env migration in the selected PR. All nine TypeScript/TSX source and test files passed syntax transformation. A separate Uvicorn process served the full discovery → preview → simulated PR workflow over loopback, including a service added after startup. The Mac launcher passed prompt, repeated-start and cleanup checks with a simulated Docker command. Where ruamel.yaml is unavailable the local mock path still enforces YAML checks using the source-span editor; actual Bitbucket modes require ruamel.yaml. Docker image builds, the Vite production bundle, the full Playwright UI journeys, a real Bitbucket PR and a live EKS deployment must be checked in the target environment. The test repository and cloud accounts were not accessed during implementation.
