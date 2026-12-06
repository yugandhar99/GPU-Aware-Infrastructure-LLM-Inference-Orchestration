from orchestrator.api import create_app
from orchestrator.inference.backend import MockBackend
from orchestrator.inference.models import InferenceLimits


app = create_app(
    inference_backend=MockBackend(delay_seconds=1.5),
    inference_limits=InferenceLimits(workers=1, max_pending=8),
)
