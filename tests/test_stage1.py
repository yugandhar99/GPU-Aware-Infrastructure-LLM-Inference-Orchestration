import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from httpx import ASGITransport, AsyncClient

from orchestrator.api import create_app
from orchestrator.models import GpuStatus, Workload
from orchestrator.scheduler import NoCapacity, Scheduler


REQUEST = {
    "model_name": "example-model",
    "required_gpu_memory_gb": 12,
    "gpu_count": 1,
    "team": "inference",
    "priority": 10,
}


class StageOneTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://testserver")
        self.addAsyncCleanup(self.client.aclose)

    async def plan(self, **changes):
        return await self.client.post("/api/v1/placements/plan", json=REQUEST | changes)

    async def reserve(self, **changes):
        return await self.client.post("/api/v1/reservations", json=REQUEST | changes)

    async def inventory(self):
        return (await self.client.get("/api/v1/inventory")).json()

    async def test_health_and_example_inventory(self):
        self.assertEqual((await self.client.get("/healthz")).json(), {"status": "ok"})
        inventory = await self.inventory()
        self.assertEqual(inventory["source"], "simulated")
        self.assertEqual(
            [(gpu["node"], gpu["memory_gb"], gpu["status"]) for gpu in inventory["gpus"]],
            [
                ("gpu-sim-01", 16, "available"),
                ("gpu-sim-02", 24, "available"),
                ("gpu-sim-03", 48, "occupied"),
            ],
        )

    async def test_best_fit_and_planning_is_read_only(self):
        before = await self.inventory()
        first = await self.plan()
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["selected"]["node"], "gpu-sim-01")
        self.assertEqual(first.json(), (await self.plan()).json())
        self.assertEqual((await self.plan(required_gpu_memory_gb=24)).json()["selected"]["node"], "gpu-sim-02")
        self.assertEqual(await self.inventory(), before)
        self.assertEqual((await self.client.get("/api/v1/reservations")).json(), [])

    async def test_insufficient_memory_and_busy_gpu(self):
        response = await self.plan(required_gpu_memory_gb=32)
        self.assertEqual(response.status_code, 200)
        placement = response.json()
        self.assertIsNone(placement["selected"])
        self.assertEqual(
            {item["gpu"]["node"]: item["reason"] for item in placement["rejections"]},
            {"gpu-sim-01": "insufficient_memory", "gpu-sim-02": "insufficient_memory",
             "gpu-sim-03": "occupied"},
        )
        response = await self.reserve(required_gpu_memory_gb=32)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], {"code": "no_capacity", "placement": placement})

    async def test_unsupported_gpu_count(self):
        for count in (0, 2):
            for endpoint in (self.plan, self.reserve):
                with self.subTest(count=count, endpoint=endpoint.__name__):
                    response = await endpoint(gpu_count=count)
                    self.assertEqual(response.status_code, 422)
                    self.assertEqual(response.json()["detail"][0]["loc"], ["body", "gpu_count"])

    async def test_invalid_input(self):
        for changes in (
            {"model_name": " "}, {"required_gpu_memory_gb": -1},
            {"required_gpu_memory_gb": "12"}, {"gpu_count": True}, {"team": ""},
            {"priority": -1}, {"workload_id": ""}, {"unexpected": "value"},
        ):
            with self.subTest(changes=changes):
                self.assertEqual((await self.reserve(**changes)).status_code, 422)
        self.assertEqual((await self.client.post("/api/v1/reservations", json={})).status_code, 422)
        self.assertEqual((await self.client.delete("/api/v1/reservations/bad-id")).status_code, 422)

    async def test_tie_breaks_by_node_then_device_id(self):
        devices = tuple(
            GpuStatus(node=node, gpu_id=gpu_id, memory_gb=16, status="available")
            for node, gpu_id in (("b", "gpu-0"), ("a", "gpu-1"), ("a", "gpu-0"))
        )
        workload = Workload(**REQUEST)
        for order in (devices, tuple(reversed(devices))):
            selected = Scheduler(order).plan(workload).selected
            self.assertEqual((selected.node, selected.gpu_id), ("a", "gpu-0"))

    async def test_reserve_release_and_repeat_delete(self):
        before = await self.inventory()
        response = await self.reserve(workload_id="lifecycle")
        self.assertEqual(response.status_code, 201)
        reservation = response.json()
        reservation_id = reservation["reservation_id"]
        gpu = (await self.inventory())["gpus"][0]
        self.assertEqual((gpu["status"], gpu["reservation_id"]), ("reserved", reservation_id))
        self.assertEqual((await self.plan(required_gpu_memory_gb=1)).json()["selected"]["node"], "gpu-sim-02")
        self.assertEqual((await self.client.get("/api/v1/reservations")).json(), [reservation])
        path = f"/api/v1/reservations/{reservation_id}"
        released = await self.client.delete(path)
        self.assertEqual(released.status_code, 204)
        self.assertEqual(released.content, b"")
        self.assertEqual((await self.client.delete(path)).status_code, 404)
        self.assertEqual(await self.inventory(), before)
        self.assertEqual((await self.client.get("/api/v1/reservations")).json(), [])
        again = await self.reserve(workload_id="lifecycle")
        self.assertEqual(again.status_code, 201)
        self.assertNotEqual(again.json()["reservation_id"], reservation_id)

    async def test_repeat_request_and_conflicting_identifier(self):
        first = await self.reserve(workload_id="repeat")
        replay = await self.reserve(workload_id="repeat")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(first.json(), replay.json())
        conflict = await self.reserve(workload_id="repeat", priority=20)
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(conflict.json()["detail"]["code"], "workload_conflict")
        self.assertEqual((await self.reserve(workload_id="repeat", team="another-team")).status_code, 201)
        self.assertEqual((await self.reserve(workload_id="repeat")).json(), first.json())

    def test_concurrent_requests_cannot_double_book(self):
        scheduler = Scheduler()
        workload = Workload(**(REQUEST | {"required_gpu_memory_gb": 20}))
        barrier = Barrier(8)

        def attempt(_):
            barrier.wait(timeout=10)
            try:
                return scheduler.reserve(workload)
            except NoCapacity:
                return None

        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(executor.map(attempt, range(8)))
        self.assertEqual(sum(result is not None for result in results), 1)
        reservations = scheduler.reservations()
        self.assertEqual(len(reservations), 1)
        self.assertEqual(reservations[0].gpu.node, "gpu-sim-02")

    async def test_requests_without_identifier_are_independent(self):
        first, second, third = await self.reserve(), await self.reserve(), await self.reserve()
        self.assertEqual((first.status_code, second.status_code, third.status_code), (201, 201, 409))
        self.assertNotEqual(first.json()["reservation_id"], second.json()["reservation_id"])


if __name__ == "__main__":
    unittest.main()
