"""Render team-scoped Kubernetes manifests without contacting a cluster."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from .models import Placement, Workload


TEAM_NAMESPACES = {
    "team-a": "gpu-orchestrator-team-a",
    "team-b": "gpu-orchestrator-team-b",
}
SERVICE_ACCOUNT = "inference-demo"


class KubernetesWorkload(Workload):
    team: Literal["team-a", "team-b"]
    workload_id: Annotated[
        str, Field(min_length=1, max_length=63, pattern=r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")
    ]


class WorkloadPlan(BaseModel):
    mode: Literal["cpu-demo"] = "cpu-demo"
    placement_source: Literal["simulated"] = "simulated"
    workload: KubernetesWorkload
    placement: Placement
    manifests: list[dict]


def team_resources(team: Literal["team-a", "team-b"]) -> list[dict]:
    namespace = TEAM_NAMESPACES[team]
    metadata = {"name": SERVICE_ACCOUNT, "namespace": namespace}
    role_ref = {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": SERVICE_ACCOUNT}
    return [
        {
            "apiVersion": "v1",
            "kind": "Namespace",
            "metadata": {
                "name": namespace,
                "labels": {"pod-security.kubernetes.io/enforce": "restricted"},
            },
        },
        {
            "apiVersion": "v1",
            "kind": "ResourceQuota",
            "metadata": metadata,
            "spec": {"hard": {
                "pods": "4",
                "requests.cpu": "200m",
                "requests.memory": "64Mi",
                "limits.cpu": "400m",
                "limits.memory": "128Mi",
            }},
        },
        {
            "apiVersion": "v1",
            "kind": "LimitRange",
            "metadata": metadata,
            "spec": {"limits": [{
                "type": "Container",
                "min": {"cpu": "25m", "memory": "16Mi"},
                "max": {"cpu": "300m", "memory": "96Mi"},
                "defaultRequest": {"cpu": "50m", "memory": "16Mi"},
                "default": {"cpu": "100m", "memory": "32Mi"},
            }]},
        },
        {
            "apiVersion": "v1",
            "kind": "ServiceAccount",
            "metadata": metadata,
            "automountServiceAccountToken": False,
        },
        {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "Role",
            "metadata": metadata,
            "rules": [{"apiGroups": [""], "resources": ["pods"], "verbs": ["get", "list"]}],
        },
        {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "RoleBinding",
            "metadata": metadata,
            "roleRef": role_ref,
            "subjects": [{"kind": "ServiceAccount", "name": SERVICE_ACCOUNT, "namespace": namespace}],
        },
    ]


def cpu_demo_pod(workload: KubernetesWorkload, placement: Placement) -> dict:
    gpu = placement.selected
    if gpu is None:
        raise ValueError("A CPU demo plan requires an eligible simulated placement.")
    return {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {
            "name": workload.workload_id,
            "namespace": TEAM_NAMESPACES[workload.team],
            "annotations": {
                "orchestrator.local/placement-source": "simulated",
                "orchestrator.local/simulated-node": gpu.node,
                "orchestrator.local/simulated-gpu": gpu.gpu_id,
                "orchestrator.local/simulated-capacity-gb": str(gpu.memory_gb),
            },
        },
        "spec": {
            "serviceAccountName": SERVICE_ACCOUNT,
            "automountServiceAccountToken": False,
            "enableServiceLinks": False,
            "restartPolicy": "Never",
            "securityContext": {
                "runAsNonRoot": True,
                "runAsUser": 65534,
                "runAsGroup": 65534,
                "seccompProfile": {"type": "RuntimeDefault"},
            },
            "containers": [{
                "name": "inference-demo",
                "image": "busybox:1.37.0",
                "command": ["/bin/sh", "-ec", "id; sleep 3600"],
                "securityContext": {
                    "allowPrivilegeEscalation": False,
                    "readOnlyRootFilesystem": True,
                    "capabilities": {"drop": ["ALL"]},
                },
                "resources": {
                    "requests": {"cpu": "50m", "memory": "16Mi"},
                    "limits": {"cpu": "250m", "memory": "32Mi"},
                },
            }],
        },
    }


def render_plan(workload: KubernetesWorkload, placement: Placement) -> WorkloadPlan:
    pod = cpu_demo_pod(workload, placement)
    return WorkloadPlan(
        workload=workload, placement=placement, manifests=[*team_resources(workload.team), pod],
    )
