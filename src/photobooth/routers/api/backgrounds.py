import io
import logging
from functools import lru_cache
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response, status
from PIL import Image, ImageOps

from ...appconfig import appconfig
from ...container import container
from ...services.backgrounds import (
    BackgroundNotChangeableError,
    BackgroundNotFoundError,
    change_background,
    find_background,
    list_backgrounds,
    supports_background,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/backgrounds", tags=["backgrounds"])

THUMBNAIL_SIZE = (720, 480)


@router.get("")
def api_get_backgrounds():
    """Scenes to offer to guests and the actions that can use them."""
    if not appconfig.uisettings.background_picker_enable:
        return {"actions": [], "backgrounds": [], "mirror": False}

    actions = [action.id for action in (*appconfig.actions.image, *appconfig.actions.collage) if supports_background(action)]
    backgrounds = [{"file": file.name, "title": file.stem.replace("_", " "), "version": file.stat().st_mtime_ns} for file in list_backgrounds()]
    return {"actions": actions, "backgrounds": backgrounds, "mirror": appconfig.uisettings.livestream_mirror_effect}


@lru_cache(maxsize=64)
def _thumbnail(file: Path, _mtime: int) -> bytes:
    with Image.open(file) as image:
        image.draft("RGB", THUMBNAIL_SIZE)  # decodes large JPEGs much faster
        thumbnail = ImageOps.fit(ImageOps.exif_transpose(image).convert("RGB"), THUMBNAIL_SIZE)
    buffer = io.BytesIO()
    thumbnail.save(buffer, format="jpeg", quality=85)
    return buffer.getvalue()


@router.get("/{filename}/thumbnail", response_class=Response)
def api_get_background_thumbnail(filename: str):
    try:
        file = find_background(filename)
        content = _thumbnail(file, file.stat().st_mtime_ns)
    except (BackgroundNotFoundError, FileNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown background") from exc
    except OSError as exc:
        logger.warning(f"cannot read background {filename}: {exc}")
        raise HTTPException(status_code=status.HTTP_406_NOT_ACCEPTABLE, detail="Background is not a readable image") from exc

    return Response(content=content, media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})


@router.post("/change/{mediaitem_id}")
def api_change_background(mediaitem_id: UUID, background: str | None = None):
    """Give a finished photo another background, or the real one if none is given. The clients are informed as after a filter."""
    if not appconfig.uisettings.background_picker_enable:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Guests cannot choose a background")

    try:
        change_background(container.mediacollection_service, mediaitem_id, find_background(background) if background else None)
    except BackgroundNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown background") from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{mediaitem_id=} cannot be found") from exc
    except BackgroundNotChangeableError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"The background cannot be changed: {exc}") from exc
    except Exception as exc:
        logger.exception(exc)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Changing the background failed") from exc
