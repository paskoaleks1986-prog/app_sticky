"""uvicorn-sticky: route connections sharing an affinity key to the same Uvicorn worker."""

from uvicorn_sticky.__about__ import __version__

from .config import StickyConfig
from .placement import sticky_uuid
from .runner import run
from .worker import WorkerInfo, current_worker

__all__ = [
    "StickyConfig",
    "WorkerInfo",
    "__version__",
    "current_worker",
    "run",
    "sticky_uuid",
]
