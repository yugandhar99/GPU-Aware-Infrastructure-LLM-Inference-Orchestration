# Final local engineering audit

**PASS WITH LIMITATIONS.** The five stages have local evidence and the Stage 5 application gate passes against the recorded database. The localhost-only observability inventory retains 18 High findings. **CI NOT YET VERIFIED** on GitHub. The branch was created from clean `main` at `a07ae72`, which matched the live remote at the start of the audit.

| Stage | Implementation and result | Evidence |
| --- | --- | --- |
| 1 · Placement | 10 tests. Eight concurrent contenders yielded one simulated GPU reservation. Standalone HTTP health and inventory passed in the original check. | [Tests](evidence/stage1/checks.txt) · [Concurrency](evidence/stage1/concurrency.txt) · [HTTP](evidence/stage1/host-http-smoke.txt) |
| 2 · Kubernetes | 19 cumulative tests. Two real Kind CPU Pods ran with 250m CPU and 32 MiB memory; namespaced RBAC and admission denials verified. Stage 5 rechecked the nine offline policy tests and Kustomize GPU example. | [Live Kind](evidence/stage2/live.txt) · [Stage 5 checks](evidence/stage5/checks.txt) |
| 3 · Inference | 30 cumulative tests. Deterministic mock output, bounded admission, concurrent replay, cancellation, transient retry, deadline handling, and lease recovery verified. | [Tests](evidence/stage3/checks.txt) · [Failure and recovery](evidence/stage3/failure.txt) |
| 4 · Observability | 35 cumulative tests. Four live alert drills and six Grafana panels previously verified. The tracked screenshot is byte-identical to the baseline. | [Traffic](evidence/stage4/drill.txt) · [Outage](evidence/stage4/availability.txt) · [Panel samples](evidence/stage4/grafana.txt) · [Screenshot](images/stage4-grafana.png) |
| 5 · DevSecOps | 35 tests passed on Python 3.14.4 and `pip check` passed. Static source, Kubernetes policy, Compose, promtool, image build and smoke, Trivy, Gitleaks, Markdown links, and Actions syntax all checked locally. | [Checks](evidence/stage5/checks.txt) · [Tooling](evidence/stage5/tooling.txt) · [Compose and rules](evidence/stage5/observability.txt) · [API smoke](evidence/stage5/api-smoke.txt) · [Grafana smoke](evidence/stage5/grafana-smoke.txt) · [Image IDs and users](evidence/stage5/images.txt) · [Security](STAGE5-SECURITY.md) |

## Outstanding priorities

| Priority | Findings and decision |
| --- | --- |
| P0 | No Critical findings or secret matches in the recorded scan scope. |
| P1 | The API team identifier is spoofable by design, and Prometheus has no authentication. Both require a real access-control design before exposure beyond the local demo. |
| P2 | Prometheus has 2 High findings and Grafana has 16, including the Grafana server OpenFGA advisory. Keep the stack on loopback with Grafana login enabled. Use updated service binaries after the fixes are packaged and verified. |
| P3 | Prometheus has 4 Medium and 2 Unknown findings. Grafana has 42 Medium, 1 Low, and 4 Unknown. Review the full inventory at the next image update. |

GPU placement, VRAM capacity, and inference output are simulated. Job state and reservations are process-local and reset on restart. Stage 2 exercised real CPU-only isolation controls in a previous dedicated Kind run, and this stage did not modify or rerun the cluster. Stage 4's browser capture and four live alert drills are preserved historical evidence, supplemented here by current offline rule tests and image smoke checks. There is no physical GPU throughput or production-service claim.

The first sandboxed test run stalled at the Stage 3 concurrency test and was stopped. The approved host rerun passed all 35 tests and emitted the existing Starlette TestClient deprecation warning. CI pins Python 3.14.10.

The seven hosted jobs are defined and both workflow files were linted locally. GitHub runner execution, checkout and tool installation in the hosted environment, and remote check reporting await an authorized push or pull request. No commit, push, pull request, or deployment is part of this audit. [Stage 5 guide](STAGE5.md) · [Working-tree checks](evidence/stage5/worktree.txt)
