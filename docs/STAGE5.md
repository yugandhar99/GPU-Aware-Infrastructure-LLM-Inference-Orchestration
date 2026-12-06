# Stage 5 · DevSecOps and local engineering audit

Stage 5 adds validation and tightens the Compose API runtime with a read-only root filesystem, all Linux capabilities dropped, and privilege escalation disabled via `no-new-privileges`.

## GitHub Actions

[PR #4](https://github.com/yugandhar99/gpu-llm-orchestrator/pull/4) merged into `main` at `07bcccc9928d824b08db92eb48aad0d18fc85a74`. All seven checks passed on the final PR revision, with six checks in Stage 5 CI and one in the observability inventory. Post-merge checks on `main` were outside this verification. [Stage 5 CI run 47612222361](https://github.com/yugandhar99/gpu-llm-orchestrator/actions/runs/47612222361) · [Observability vulnerability inventory run 47612222327](https://github.com/yugandhar99/gpu-llm-orchestrator/actions/runs/47612222327)

Both workflows run on pull requests and pushes to `main` on GitHub-hosted Ubuntu 24.04. They use read-only repository contents permission and disable checkout credential persistence. No project secrets, cloud credentials, Kubernetes cluster, GPU, deployment, or image publishing are required.

| Job | Pass criteria |
| --- | --- |
| Python tests and dependency integrity | Install the pinned dependencies from wheels, pass `pip check`, and pass the full suite. |
| Static checks and Git history secrets | Python and shell syntax, Ruff source and selected security rules, local Markdown links, original screenshot bytes, and redacted Gitleaks history scan pass. |
| Offline Kubernetes manifests and policy | Kustomize renders one restricted GPU Pod with matching integer request and limit. Existing CPU plan tests verify namespaced RBAC and resource policy. |
| Compose, Prometheus and alert rules | Compose schema and loopback/runtime policy checks pass. Pinned promtool validates the scrape config, four rules, and firing/non-firing fixtures. |
| Build and smoke-test the hardened API container | Build from the existing digest-pinned base and exercise real HTTP in a disposable container with restrictive flags and no network attachment. |
| Trivy source, dependencies and API image gate | Verify dependency scan coverage, require zero source secret findings and zero High/Critical findings in Python dependencies and the API image. Lower severities remain in the output. |
| Read-only Prometheus and Grafana vulnerability inventory | Build Grafana, pull the pinned Prometheus image, and print all severities. Findings alone do not fail this separate workflow. Pull, build, scan, and report errors fail the job. The inventory is outside the application gate. |

The standalone inventory is for the localhost-only demo boundary in the security review. The inventory run linked above contains the hosted job log. [CI workflow](../.github/workflows/stage5-ci.yml) · [Inventory workflow](../.github/workflows/stage5-inventory.yml) · [Security review](STAGE5-SECURITY.md)

## Reproduce locally

Run from the repository root. CI uses Python 3.14.10, kubectl 1.37.3, Trivy 0.77.0, Gitleaks 8.30.0, and the Python audit tooling pins. The check scripts use Docker and Compose from the runner or host. The checkout and Python setup action commit SHAs were checked against their upstream release tags. The Trivy installer checks the published Linux x86-64 archive SHA-256, and the Kubernetes job checks the kubectl binary SHA-256. The Stage 4 Dockerfiles use pinned base digests and resolve current Alpine package upgrades at build time. Trivy refreshes its advisory database at run time.

```bash
.venv/bin/python -m pip install -r requirements.txt -r deploy/stage5/requirements.txt
.venv/bin/python -m pip check
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python deploy/stage5/validate.py source
.venv/bin/ruff check --select E9,F63,F7,F82,S102,S307,S501,S506,S608,S609 orchestrator deploy tests docs/evidence
.venv/bin/python deploy/stage5/validate.py links
kubectl version --client
.venv/bin/python deploy/stage5/validate.py kubernetes
.venv/bin/python -m unittest discover -s tests -p test_stage2.py -v
STAGE5_PYTHON=.venv/bin/python bash deploy/stage5/checks.sh observability
bash deploy/stage5/checks.sh build-api
bash deploy/stage5/checks.sh smoke
bash deploy/stage5/checks.sh history
bash deploy/stage5/checks.sh build-grafana
bash deploy/stage5/checks.sh smoke-grafana
bash deploy/stage5/scan.sh refresh
bash deploy/stage5/scan.sh gate
bash deploy/stage5/scan.sh inventory
git diff --check
```

Source scanning uses a temporary snapshot of tracked and nonignored files. Raw Trivy JSON and the database stay in the ignored `.local/stage5/` directory. Sanitized dependency and vulnerability rows omit raw secret values. [Local evidence](evidence/stage5) · [Final audit](FINAL_AUDIT.md)
