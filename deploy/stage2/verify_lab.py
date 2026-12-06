"""Verify the newly created dedicated Kind lab from the repository root."""

import asyncio 
import json
import subprocess
from copy import deepcopy

from httpx import ASGITransport, AsyncClient

from orchestrator.api import create_app
from orchestrator.kubernetes import SERVICE_ACCOUNT, TEAM_NAMESPACES


CONTEXT = "kind-gpu-llm-orchestrator-lab"
KUBECTL = ["kubectl", "--kubeconfig", ".local/kubeconfig", "--context", CONTEXT]


def kubectl(*args, resource=None, denial=None):
    result = subprocess.run(
        [*KUBECTL, *args],
        input=json.dumps(resource) if resource is not None else None,
        capture_output=True, text=True, timeout=180,
    )
    if denial is not None:
        if result.returncode == 0 or denial not in result.stderr:
            raise RuntimeError(f"Expected {denial!r}, got {result.stdout}{result.stderr}")
        print(result.stderr.strip(), flush=True)
    elif result.returncode:
        raise RuntimeError(result.stderr)
    return result.stdout


async def cpu_plan(client, team):
    response = await client.post("/api/v1/kubernetes/plans", json={
        "model_name": "demo-model",
        "required_gpu_memory_gb": 12,
        "gpu_count": 1,
        "team": team,
        "priority": 0,
        "workload_id": "inference-demo",
    })
    response.raise_for_status()
    return response.json()["manifests"]


async def lab_plans():
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        return [await cpu_plan(client, team) for team in TEAM_NAMESPACES]


def verify_team(pod, other_namespace):
    namespace = pod["metadata"]["namespace"]
    name = pod["metadata"]["name"]
    identity = [
        f"--as=system:serviceaccount:{namespace}:{SERVICE_ACCOUNT}",
        "--as-group=system:serviceaccounts",
        f"--as-group=system:serviceaccounts:{namespace}",
        "--as-group=system:authenticated",
    ]
    print(f"Namespace {namespace}", flush=True)
    print(kubectl("-n", namespace, "get", "resourcequota,limitrange,pod"), end="", flush=True)
    print(kubectl(*identity, "-n", namespace, "get", "pods", "-o", "name").strip(), flush=True)
    kubectl(*identity, "-n", namespace, "get", "pod", name, "-o", "name")
    print("Service account can list pods and get its demo pod", flush=True)
    kubectl(*identity, "-n", other_namespace, "get", "pods", denial="is forbidden")
    kubectl(*identity, "-n", namespace, "get", "secrets", denial="is forbidden")
    kubectl(*identity, "-n", namespace, "create", "role", "forbidden-role",
            "--verb=get", "--resource=secrets", "--dry-run=server", denial="is forbidden")

    probe = deepcopy(pod)
    probe["metadata"]["name"] = "admission-probe"
    container = probe["spec"]["containers"][0]
    container["securityContext"]["allowPrivilegeEscalation"] = True
    kubectl("create", "--dry-run=server", "-f", "-", resource=probe, denial="violates PodSecurity")
    container["securityContext"]["allowPrivilegeEscalation"] = False

    container["resources"]["limits"]["cpu"] = "350m"
    kubectl("create", "--dry-run=server", "-f", "-", resource=probe,
            denial="maximum cpu usage per Container is 300m")
    container["resources"]["limits"]["cpu"] = "250m"
    kubectl("create", "--dry-run=server", "-f", "-", resource=probe, denial="exceeded quota")

    del container["resources"]
    admitted = json.loads(kubectl("create", "--dry-run=server", "-o", "json", "-f", "-", resource=probe))
    resources = admitted["spec"]["containers"][0]["resources"]
    expected = {"requests": {"cpu": "50m", "memory": "16Mi"},
                "limits": {"cpu": "100m", "memory": "32Mi"}}
    if resources != expected:
        raise RuntimeError(f"Unexpected LimitRange defaults {resources}")
    print(f"LimitRange defaults {json.dumps(resources, sort_keys=True)}", flush=True)

    print(kubectl("-n", namespace, "logs", name).strip(), flush=True)
    cgroups = kubectl("-n", namespace, "exec", name, "--", "sh", "-ec",
                      "test ! -e /var/run/secrets/kubernetes.io/serviceaccount/token; "
                      "cat /sys/fs/cgroup/cpu.max /sys/fs/cgroup/memory.max").splitlines()
    quota, period = map(int, cgroups[0].split())
    if quota * 4 != period or cgroups[1] != str(32 * 1024 * 1024):
        raise RuntimeError(f"Unexpected cgroup limits {cgroups}")
    print(f"Token mount absent. Container cgroup cpu.max={cgroups[0]} memory.max={cgroups[1]}", flush=True)


def main():
    cluster = json.loads(kubectl("config", "view", "--minify", "-o", "json"))
    if cluster["contexts"][0]["context"]["cluster"] != CONTEXT:
        raise RuntimeError("Unexpected kubeconfig cluster")
    nodes = kubectl("get", "nodes", "-o", "name").splitlines()
    if nodes != ["node/gpu-llm-orchestrator-lab-control-plane"]:
        raise RuntimeError(f"Unexpected lab nodes {nodes}")
    print(f"Verified context {CONTEXT} and node {nodes[0]}", flush=True)

    plans = asyncio.run(lab_plans())
    for manifests in plans:
        for manifest in manifests:
            print(kubectl("apply", "-f", "-", resource=manifest).strip(), flush=True)
    for manifests, other in zip(plans, reversed(plans), strict=True):
        pod = manifests[-1]
        print(kubectl("-n", pod["metadata"]["namespace"], "wait", "--for=condition=Ready",
                      f"pod/{pod['metadata']['name']}", "--timeout=150s").strip(), flush=True)
        verify_team(pod, other[-1]["metadata"]["namespace"])


if __name__ == "__main__":
    main()
