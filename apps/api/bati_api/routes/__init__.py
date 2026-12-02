"""
Presentation layer: HTTP endpoints and server-rendered pages.

Each module is one area of the UI. Routes only translate between HTTP and the
services (form fields in, HTML/JSON out) and map service errors to HTTP
status codes with ``common.http_error``; they hold no business logic.
"""

from .bgmix import router as bgmix_router
from .bsniffer import router as bsniffer_router
from .file_browser import router as file_browser_router
from .genetuner import router as genetuner_router
from .home import router as home_router
from .projects import router as projects_router
from .runs import router as runs_router
from .system import router as system_router
from .tbex import router as tbex_router

__all__ = [
    "bgmix_router",
    "bsniffer_router",
    "file_browser_router",
    "genetuner_router",
    "home_router",
    "projects_router",
    "runs_router",
    "system_router",
    "tbex_router",
]
