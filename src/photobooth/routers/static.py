import logging
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, HTMLResponse, Response

from .. import USERDATA_PATH

logger = logging.getLogger(__name__)
WEB_PATH = Path(__file__).parent.parent.parent.joinpath("web").resolve()

static_router = APIRouter(tags=["static"])


@static_router.get("/private.css")
def ui_private_css():
    """
    if private.css exists return the file content, otherwise send empty response to avoid 404
    """
    path = Path(USERDATA_PATH, "private.css")
    headers = {"Cache-Control": "no-store, no-cache, must-revalidate"}
    if not path.is_file():
        return Response("/* placeholder. create private.css in userdata folder to customize css */", headers=headers)
    else:
        return FileResponse(path=path, headers=headers)


@static_router.get("/fullscreen-button.js")
def fullscreen_button_js():
    return FileResponse(path=WEB_PATH.joinpath("fullscreen-button.js"), headers={"Cache-Control": "no-cache"})


@static_router.get("/photo-buttons.js")
def photo_buttons_js():
    return FileResponse(path=WEB_PATH.joinpath("photo-buttons.js"), headers={"Cache-Control": "no-cache"})


@static_router.get("/print-sizes.js")
def print_sizes_js():
    return FileResponse(path=WEB_PATH.joinpath("print-sizes.js"), headers={"Cache-Control": "no-cache"})


@static_router.get("/background-picker.js")
def background_picker_js():
    return FileResponse(path=WEB_PATH.joinpath("background-picker.js"), headers={"Cache-Control": "no-cache"})


@static_router.get("/payment-lock.js")
def payment_lock_js():
    return FileResponse(path=WEB_PATH.joinpath("payment-lock.js"), headers={"Cache-Control": "no-cache"})


@static_router.get("/staff-codes")
def staff_codes():
    """Page to create and print staff codes. It asks for the admin password."""
    return FileResponse(path=WEB_PATH.joinpath("staff-codes.html"), headers={"Cache-Control": "no-cache"})


@static_router.get("/")
def index():
    """Serve index.html of the bundled frontend, plus the scripts that add to it."""
    html = WEB_PATH.joinpath("frontend", "index.html").read_text(encoding="utf-8")
    # photo-buttons.js needs to be before background-picker.js, and payment-lock.js after both. print-sizes.js needs to be last.
    names = ("fullscreen-button", "photo-buttons", "background-picker", "payment-lock", "print-sizes")
    scripts = "".join(f'<script src="/{name}.js"></script>' for name in names)
    html = html.replace("</body>", f"{scripts}</body>")
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})
