from .models import Gpu, GpuStatus


# Example simulation inputs. Memory values are fixture capacities.
SAMPLE_GPUS = (
    GpuStatus(node="gpu-sim-01", gpu_id="gpu-0", memory_gb=16, status="available"),
    GpuStatus(node="gpu-sim-02", gpu_id="gpu-0", memory_gb=24, status="available"),
    GpuStatus(node="gpu-sim-03", gpu_id="gpu-0", memory_gb=48, status="occupied"),
)


def device_key(gpu: Gpu) -> tuple[str, str]:
    return gpu.node, gpu.gpu_id
