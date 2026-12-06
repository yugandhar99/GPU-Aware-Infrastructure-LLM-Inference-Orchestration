from threading import Lock
from uuid import UUID, uuid4

from .inventory import SAMPLE_GPUS, device_key
from .models import Gpu, GpuStatus, Inventory, Placement, Rejection, Reservation, Workload


class NoCapacity(Exception):
    def __init__(self, placement: Placement):
        self.placement = placement


class WorkloadConflict(Exception):
    pass


class Scheduler:
    def __init__(self, gpus: tuple[GpuStatus, ...] = SAMPLE_GPUS):
        self._gpus = tuple(sorted(gpus, key=lambda gpu: (gpu.memory_gb, *device_key(gpu))))
        self._reservations: dict[UUID, Reservation] = {}
        self._by_device: dict[tuple[str, str], UUID] = {}
        self._by_workload: dict[tuple[str, str], UUID] = {}
        self._lock = Lock()

    def _inventory(self) -> list[GpuStatus]:
        devices = []
        for gpu in self._gpus:
            reservation_id = self._by_device.get(device_key(gpu))
            if reservation_id is not None:
                gpu = gpu.model_copy(update={"status": "reserved", "reservation_id": reservation_id})
            devices.append(gpu)
        return devices

    def inventory(self) -> Inventory:
        with self._lock:
            return Inventory(gpus=self._inventory())

    def _plan(self, workload: Workload) -> Placement:
        selected = None
        rejections = []
        for device in self._inventory():
            gpu = Gpu(node=device.node, gpu_id=device.gpu_id, memory_gb=device.memory_gb)
            if device.status != "available":
                rejections.append(Rejection(gpu=gpu, reason=device.status))
            elif gpu.memory_gb < workload.required_gpu_memory_gb:
                rejections.append(Rejection(gpu=gpu, reason="insufficient_memory"))
            elif selected is None:
                selected = gpu
        return Placement(selected=selected, rejections=rejections)

    def plan(self, workload: Workload) -> Placement:
        with self._lock:
            return self._plan(workload)

    def reserve(self, workload: Workload) -> tuple[Reservation, bool]:
        with self._lock:
            if workload.workload_id is not None:
                key = (workload.team, workload.workload_id)
                existing_id = self._by_workload.get(key)
                if existing_id is not None:
                    existing = self._reservations[existing_id]
                    if existing.workload != workload:
                        raise WorkloadConflict
                    return existing, False

            placement = self._plan(workload)
            if placement.selected is None:
                raise NoCapacity(placement)

            reservation = Reservation(reservation_id=uuid4(), workload=workload, gpu=placement.selected)
            self._reservations[reservation.reservation_id] = reservation
            self._by_device[device_key(reservation.gpu)] = reservation.reservation_id
            if workload.workload_id is not None:
                self._by_workload[(workload.team, workload.workload_id)] = reservation.reservation_id
            return reservation, True

    def reservations(self) -> list[Reservation]:
        with self._lock:
            return list(self._reservations.values())

    def release(self, reservation_id: UUID) -> bool:
        with self._lock:
            reservation = self._reservations.pop(reservation_id, None)
            if reservation is None:
                return False
            del self._by_device[device_key(reservation.gpu)]
            workload = reservation.workload
            if workload.workload_id is not None:
                del self._by_workload[(workload.team, workload.workload_id)]
            return True
