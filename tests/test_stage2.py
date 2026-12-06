import json
import unittest

from httpx import ASGITransport, AsyncClient

from orchestrator.api import create_app
from orchestrator.kubernetes import KubernetesWorkload, cpu_demo_pod
from orchestrator.models import Placement


class KubernetesPlanTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://testserver")
        self.addAsyncCleanup(self.client.aclose)
        self.workload = {
            "model_name": "demo-model", "required_gpu_memory_gb": 12, "gpu_count": 1,
            "team": "team-a", "priority": 0, "workload_id": "inference-demo",
        }

    async def plan(self, **overrides):
        return await self.client.post("/api/v1/kubernetes/plans", json={**self.workload, **overrides})

    async def manifests(self, **overrides):
        response = await self.plan(**overrides)
        self.assertEqual(response.status_code, 200, response.text)
        return {item["kind"]: item for item in response.json()["manifests"]}

    async def test_deterministic_plan_matches_stage1_and_holds_no_reservation(self):
        stage1 = (await self.client.post("/api/v1/placements/plan", json=self.workload)).json()
        first = await self.plan()
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.content, (await self.plan()).content)
        self.assertEqual(first.json()["placement"], stage1)
        self.assertEqual(first.json()["placement_source"], "simulated")
        self.assertEqual(first.json()["workload"], self.workload)
        self.assertEqual((await self.client.get("/api/v1/reservations")).json(), [])

    async def test_team_namespaces_and_rbac_are_scoped(self):
        for team in ("team-a", "team-b"):
            with self.subTest(team=team):
                manifests = await self.manifests(team=team)
                namespace = f"gpu-orchestrator-{team}"
                self.assertEqual(set(manifests), {
                    "Namespace", "ResourceQuota", "LimitRange", "ServiceAccount",
                    "Role", "RoleBinding", "Pod",
                })
                self.assertEqual(manifests["Namespace"]["metadata"]["name"], namespace)
                for kind in manifests.keys() - {"Namespace"}:
                    self.assertEqual(manifests[kind]["metadata"]["namespace"], namespace)
                role = manifests["Role"]
                self.assertEqual(role["rules"], [
                    {"apiGroups": [""], "resources": ["pods"], "verbs": ["get", "list"]},
                ])
                account = manifests["ServiceAccount"]["metadata"]["name"]
                binding = manifests["RoleBinding"]
                self.assertEqual(binding["subjects"], [
                    {"kind": "ServiceAccount", "name": account, "namespace": namespace},
                ])
                self.assertEqual(binding["roleRef"], {
                    "apiGroup": "rbac.authorization.k8s.io", "kind": "Role",
                    "name": role["metadata"]["name"],
                })
                self.assertEqual(manifests["Pod"]["spec"]["serviceAccountName"], account)

    async def test_restricted_security_settings(self):
        manifests = await self.manifests()
        labels = manifests["Namespace"]["metadata"]["labels"]
        self.assertEqual(labels["pod-security.kubernetes.io/enforce"], "restricted")
        self.assertIs(manifests["ServiceAccount"]["automountServiceAccountToken"], False)
        spec = manifests["Pod"]["spec"]
        self.assertIs(spec["automountServiceAccountToken"], False)
        self.assertIs(spec["securityContext"]["runAsNonRoot"], True)
        self.assertGreater(spec["securityContext"]["runAsUser"], 0)
        self.assertEqual(spec["securityContext"]["seccompProfile"], {"type": "RuntimeDefault"})
        security = spec["containers"][0]["securityContext"]
        self.assertEqual(security, {
            "allowPrivilegeEscalation": False,
            "readOnlyRootFilesystem": True,
            "capabilities": {"drop": ["ALL"]},
        })

    async def test_quota_and_limit_range_allow_one_demo_with_headroom_for_defaulted_probe(self):
        manifests = await self.manifests()
        hard = manifests["ResourceQuota"]["spec"]["hard"]
        bounds = manifests["LimitRange"]["spec"]["limits"][0]
        resources = manifests["Pod"]["spec"]["containers"][0]["resources"]
        self.assertGreaterEqual(int(hard["pods"]), 2)
        for resource, suffix in (("cpu", "m"), ("memory", "Mi")):
            with self.subTest(resource=resource):
                def quantity(value):
                    self.assertTrue(value.endswith(suffix))
                    return int(value.removesuffix(suffix))

                request = quantity(resources["requests"][resource])
                limit = quantity(resources["limits"][resource])
                self.assertLessEqual(quantity(bounds["min"][resource]), request)
                self.assertLessEqual(request, limit)
                self.assertLessEqual(limit, quantity(bounds["max"][resource]))
                self.assertLessEqual(
                    request + quantity(bounds["defaultRequest"][resource]),
                    quantity(hard[f"requests.{resource}"]),
                )
                self.assertLessEqual(
                    limit + quantity(bounds["default"][resource]),
                    quantity(hard[f"limits.{resource}"]),
                )
        self.assertGreater(2 * int(resources["limits"]["cpu"].removesuffix("m")),
                           int(hard["limits.cpu"].removesuffix("m")))

    async def test_cpu_plan_uses_simulated_device_only_as_audit_metadata(self):
        response = await self.plan(required_gpu_memory_gb=24)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["mode"], "cpu-demo")
        pod = body["manifests"][-1]
        self.assertEqual(pod["metadata"]["annotations"]["orchestrator.local/simulated-node"], "gpu-sim-02")
        self.assertNotIn("gpu-sim-02", json.dumps(pod["spec"]))
        self.assertNotIn("nvidia.com/gpu", json.dumps(body["manifests"]))
        self.assertNotIn("nodeName", pod["spec"])
        self.assertNotIn("nodeSelector", pod["spec"])

    async def test_no_capacity_includes_stage1_rejections(self):
        response = await self.plan(required_gpu_memory_gb=32)
        self.assertEqual(response.status_code, 409)
        detail = response.json()["detail"]
        self.assertEqual(detail["code"], "no_capacity")
        self.assertIsNone(detail["placement"]["selected"])
        self.assertEqual([item["reason"] for item in detail["placement"]["rejections"]],
                         ["insufficient_memory", "insufficient_memory", "occupied"])
        self.assertNotIn("manifests", detail)

    async def test_plan_respects_active_stage1_reservation(self):
        reservation = await self.client.post("/api/v1/reservations", json=self.workload)
        self.assertEqual(reservation.status_code, 201)
        response = await self.plan(team="team-b")
        self.assertEqual(response.status_code, 200)
        placement = response.json()["placement"]
        self.assertEqual(placement["selected"]["node"], "gpu-sim-02")
        self.assertEqual(placement["rejections"][0]["reason"], "reserved")

    async def test_invalid_inputs_rejected(self):
        for invalid in (
            {"team": "default"}, {"team": "Team-A"}, {"team": "team-a "}, {"team": "team-a/../team-b"},
            {"workload_id": None}, {"workload_id": "-demo"}, {"workload_id": "Demo"},
            {"workload_id": "a" * 64}, {"workload_id": "demo\n"}, {"workload_id": "demo.name"},
            {"gpu_count": 2}, {"gpu_count": True}, {"required_gpu_memory_gb": "12"},
            {"mode": "hardware-gpu"}, {"namespace": "kube-system"},
        ):
            with self.subTest(invalid=invalid):
                self.assertEqual((await self.plan(**invalid)).status_code, 422)
        payload = {key: value for key, value in self.workload.items() if key != "workload_id"}
        self.assertEqual((await self.client.post("/api/v1/kubernetes/plans", json=payload)).status_code, 422)
        self.assertEqual((await self.client.post("/api/v1/placements/plan", json=payload)).status_code, 200)

    async def test_renderer_rejects_missing_placement(self):
        workload = KubernetesWorkload.model_validate(self.workload)
        with self.assertRaisesRegex(ValueError, "eligible simulated placement"):
            cpu_demo_pod(workload, Placement(selected=None, rejections=[]))
