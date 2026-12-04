"""
Home page (project list) and the "useful links" form.
"""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.status import HTTP_303_SEE_OTHER

from ..services.overview_service import list_home_entries
from ..services.useful_links_service import add_useful_link, list_useful_links
from .common import templates

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
def home(request: Request):
    """Project cards (one per genome, grouped by multi-genome project) and useful links."""
    return templates.TemplateResponse(
        "home.html",
        {
            "request": request,
            "entries": list_home_entries(),
            "useful_links": list_useful_links(),
            "link_error": request.query_params.get("link_error", ""),
        },
    )


@router.post("/useful-links")
def add_useful_link_route(nickname: str = Form(...), url: str = Form(...)):
    """Add a link to the home page panel."""
    try:
        add_useful_link(nickname, url)
        location = "/?msg=" + quote("Useful link added")
    except ValueError as exc:
        location = "/?link_error=" + quote(str(exc))
    return RedirectResponse(url=location, status_code=HTTP_303_SEE_OTHER)
