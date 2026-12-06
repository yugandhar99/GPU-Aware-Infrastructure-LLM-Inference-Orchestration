# Final engineering audit

**PASS WITH LIMITATIONS.** The five stages have local evidence and the Stage 5 application gate passes against the recorded database. The recorded observability inventory retains 16 HIGH findings for Grafana and 2 for Prometheus. The project is a localhost-only portfolio prototype.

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
| P1 | The caller-supplied `X-Team` header does not authenticate callers, and Prometheus has no authentication. Both require a real access-control design before exposure beyond the local demo. |
| P2 | Prometheus has 2 High findings and Grafana has 16, including the Grafana server OpenFGA advisory. Keep the stack on loopback with Grafana login enabled. Use updated service binaries after the fixes are packaged and verified. |
| P3 | Prometheus has 4 Medium and 2 Unknown findings. Grafana has 42 Medium, 1 Low, and 4 Unknown. Review the full inventory at the next image update. |

GPU placement, VRAM capacity, and inference output are simulated. Job state and reservations are process-local and reset on restart. Stage 2 exercised real CPU-only isolation controls in a previous dedicated Kind run, and this stage did not modify or rerun the cluster. Stage 4's browser capture and four live alert drills are preserved historical evidence, supplemented here by current offline rule tests and image smoke checks. There is no physical GPU throughput or production-service claim.

The first sandboxed test run stalled at the Stage 3 concurrency test and was stopped. The approved host rerun passed all 35 tests and emitted the existing Starlette TestClient deprecation warning. CI pins Python 3.14.10.

## GitHub-hosted verification

All five implementation stages are on `main` at `07bcccc9928d824b08db92eb48aad0d18fc85a74`, the merge commit for [PR #4](https://github.com/yugandhar99/gpu-llm-orchestrator/pull/4). GitHub reported seven successful checks on final PR revision `ff45f4ca8f9f504105fa6dd98af864f935ffe406`. Six checks ran in Stage 5 CI and one ran in the observability inventory. Post-merge checks on `main` were outside this verification. [Stage 5 CI run 47612222361](https://github.com/yugandhar99/gpu-llm-orchestrator/actions/runs/47612222361) · [Observability vulnerability inventory run 47612222327](https://github.com/yugandhar99/gpu-llm-orchestrator/actions/runs/47612222327)

[Stage 5 guide](STAGE5.md) · [Local working-tree checks](evidence/stage5/worktree.txt)
