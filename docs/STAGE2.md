# Stage 2 Kubernetes resource allocation and workload isolation

`POST /api/v1/kubernetes/plans` takes the Stage 1 workload fields, with `team` restricted to `team-a` or `team-b` and a required DNS-label `workload_id` of up to 63 characters. The endpoint runs the existing read-only placement calculation against current simulated inventory, including active Stage 1 reservations. It returns the validated workload, selected simulated GPU, rejected devices and reasons, and ordered Kubernetes resource documents as JSON. It returns HTTP 422 for invalid inputs and HTTP 409 with placement details when no simulated GPU qualifies. The API renders documents without reserving a GPU or contacting Kubernetes.

```bash
curl -fsS http://127.0.0.1:8000/api/v1/kubernetes/plans \
  -H 'Content-Type: application/json' \
  -d '{"model_name":"demo-model","required_gpu_memory_gb":12,"gpu_count":1,"team":"team-a","priority":0,"workload_id":"inference-demo"}'
```

The renderer maps teams to fixed namespaces. It emits a Namespace with Restricted Pod Security enforcement, a ResourceQuota, a LimitRange, a ServiceAccount, a read-only pod Role and its RoleBinding, then a demo Pod. The service account can get and list pods in its own namespace. The Pod runs BusyBox as UID 65534 with RuntimeDefault seccomp, a read-only root filesystem, all Linux capabilities dropped and privilege escalation disabled. Both the Pod and ServiceAccount disable API token automount.

| Resource | CPU | Memory |
| --- | --- | --- |
| Demo Pod requests / limits | 50m / 250m | 16 MiB / 32 MiB |
| Namespace quota on requests / limits | 200m / 400m | 64 MiB / 128 MiB |
| LimitRange container minimum / maximum | 25m / 300m | 16 MiB / 96 MiB |
| LimitRange default request / limit | 50m / 100m | 16 MiB / 32 MiB |

Each namespace also has a four-Pod quota. CPU and memory totals can constrain admission before that count is reached. Identical requests against identical inventory state produce the same plan. The workload ID becomes the Pod name within its team namespace. The team allowlist maps plan inputs to namespaces. Callers with access to the local API can request either team's plan, while Kubernetes separately enforces the service-account permissions.

## Boundaries

The CPU demo container reports its identity and sleeps for one hour. The simulated node, GPU ID and memory capacity appear in audit annotations, and Kubernetes schedules the Pod using its CPU and memory resources. The lab verifies kernel cgroup settings on running Pods and admission behavior. Network isolation, real inference, physical GPU execution, VRAM enforcement, fractional GPU allocation and MIG are outside the demonstrated scope.

The [hardware example](../deploy/stage2/hardware-gpu.yaml) is a standalone manifest for a GPU-enabled environment. It requests and limits one integer `nvidia.com/gpu` device. Keep it out of the CPU lab, including through Kustomize. Its verification was offline YAML rendering, parsing and integer resource checks.

## Reproduce offline checks

From the repository root with the Stage 1 virtual environment, kubectl and a system Python with PyYAML available:

```bash
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m pip --no-cache-dir check
kubectl kustomize deploy/stage2
set -o pipefail
kubectl kustomize deploy/stage2 | python3 -c 'import sys, yaml; obj, = yaml.safe_load_all(sys.stdin); assert (obj["apiVersion"], obj["kind"]) == ("v1", "Pod"); resources = obj["spec"]["containers"][0]["resources"]; values = [resources[key]["nvidia.com/gpu"] for key in ("requests", "limits")]; assert all(type(value) is int and value == 1 for value in values); print("PASS: one v1 Pod with matching integer GPU request and limit of 1")'
```

## Reproduce live checks

Run from the repository root only if the dedicated cluster does not already exist and Docker and memory checks pass. The preflight lists cluster names without accessing their Kubernetes APIs. Leave any existing dedicated cluster in place and skip live work if its name is already present.

```bash
(
  set -eu
  docker version
  kind version
  kubectl version --client
  free -m
  df -h .
  nproc
  docker info --format 'Docker CPUs={{.NCPU}} memory_bytes={{.MemTotal}}'
  test "$(docker info --format '{{.MemTotal}}')" -ge 4294967296
  clusters=$(kind get clusters)
  if printf '%s\n' "$clusters" | rg -qx gpu-llm-orchestrator-lab; then
    printf '%s\n' 'Dedicated cluster already exists. Live work stopped.'
    exit 1
  fi
  umask 077
  mkdir -p .local
  kind create cluster --name gpu-llm-orchestrator-lab --kubeconfig .local/kubeconfig \
    --config deploy/stage2/kind.yaml --retain --wait 120s
  .venv/bin/python -m deploy.stage2.verify_lab
)
```

The [verification script](../deploy/stage2/verify_lab.py) checks the dedicated context and expected single node before applying the CPU plan. Each cluster command passes `--kubeconfig .local/kubeconfig --context kind-gpu-llm-orchestrator-lab`. Authorization probes impersonate each service account with its standard groups. The invalid Pod probes and denied Role creation use server-side dry run. The script reads each running Pod's cgroup v2 CPU and memory ceilings and checks for the absence of the default token mount. The lab remains in place after verification.

| Check | Mode | Recorded result |
| --- | --- | --- |
| Stage 1 regression and Stage 2 planning tests | Offline | 19 passed, including all 10 Stage 1 tests |
| Hardware GPU example | Offline | Rendered and parsed as one Pod with integer GPU request and limit of 1 |
| Dedicated Kind setup | Live | Single control-plane node became Ready |
| Both team Pods | Live | Running during verification, UID 65534, no token mount, 250m CPU and 32 MiB memory cgroup limits |
| Own pod reads and cross-team/privileged actions | Live | Own get/list allowed. Cross-team pod list, own Secret list and Role creation denied for both identities |
| Admission | Live | Restricted Pod Security, LimitRange maximum and ResourceQuota denials confirmed. LimitRange defaults confirmed |

[Offline transcript](evidence/stage2/offline.txt) · [Lab preflight](evidence/stage2/preflight.txt) · [Live transcript](evidence/stage2/live.txt)
