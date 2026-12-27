"""Scenes that guests can choose to replace the real background of their photos."""

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import Any, TypeVar
from uuid import UUID

from .. import TMP_PATH, USERDATA_PATH
from ..database.models import Mediaitem
from .collection import MediacollectionService
from .config.groups.actions import CollageConfigurationSet, CollageProcessing, SingleImageConfigurationSet, SingleImageProcessing
from .mediaprocessing.processes import process_and_generate_collage, process_phase1images

BACKGROUNDS_PATH = Path(USERDATA_PATH, "backgrounds")
IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")

T = TypeVar("T")

_change_lock = Lock()  # one after another, because each one needs a lot of CPU


class BackgroundNotFoundError(Exception):
    pass


class BackgroundNotChangeableError(Exception):
    """The photo was not made from single camera pictures that are still there."""


def list_backgrounds() -> list[Path]:
    if not BACKGROUNDS_PATH.is_dir():
        return []
    files = (f for f in BACKGROUNDS_PATH.iterdir() if f.is_file() and f.suffix.lower() in IMAGE_SUFFIXES and not f.name.startswith("."))
    return sorted(files, key=lambda f: f.name.lower())


def find_background(filename: str) -> Path:
    """Only files from the list are accepted, so the name cannot point to anything outside the folder."""
    for file in list_backgrounds():
        if file.name == filename:
            return file
    raise BackgroundNotFoundError(filename)


def supports_background(action: object) -> bool:
    return isinstance(action, SingleImageConfigurationSet | CollageConfigurationSet)


def with_background(action: T, background: Path) -> T:
    """Copy of the action that puts the people in front of the given image. Other action types are returned unchanged."""
    if isinstance(action, SingleImageConfigurationSet):
        prefix = ""
    elif isinstance(action, CollageConfigurationSet):
        prefix = "capture_"
    else:
        return action

    processing = action.processing.model_copy(update=_background_settings(prefix, background))
    return action.model_copy(update={"processing": processing})


def _background_settings(prefix: str, background: Path | None) -> dict[str, Any]:
    return {
        f"{prefix}remove_background": background is not None,
        f"{prefix}img_background_enable": background is not None,
        f"{prefix}img_background_file": background,
        f"{prefix}fill_background_enable": False,
    }


def change_background(collection: MediacollectionService, item_id: UUID, background: Path | None):
    """Make a finished photo again from its camera pictures, with another background or with the real one if none is given.

    The mediaitem keeps its id and gets a new revision. It stays as it was if anything fails.
    """
    with _change_lock:
        item = collection.get_item(item_id)
        with TemporaryDirectory(dir=TMP_PATH, prefix="background-", ignore_cleanup_errors=True) as folder:
            new_file = Path(folder, item.processed.name)
            if item.media_type == "image" and item.captured_original:
                image = SingleImageProcessing(**item.pipeline_config).model_copy(update=_background_settings("", background))
                config = image.model_dump(mode="json")
                _render_capture(collection, item, image, new_file)
            elif item.media_type == "collage":
                collage = CollageProcessing(**item.pipeline_config).model_copy(update=_background_settings("capture_", background))
                config = collage.model_dump(mode="json")
                slots = [slot for slot in collage.merge_definition if not slot.predefined_image]
                captures = [part for part in reversed(collection.get_items_relto_job(item.job_identifier)) if part.captured_original]
                if len(captures) != len(slots):
                    raise BackgroundNotChangeableError(f"{len(captures)} camera pictures found, but {len(slots)} needed")

                files = [Path(folder, f"capture-{index}.jpg") for index in range(len(slots))]
                for capture, slot, file in zip(captures, slots, files, strict=True):
                    _render_capture(collection, capture, collage.capture_processing(slot), file)
                process_and_generate_collage(files, Mediaitem(processed=new_file, pipeline_config=config))
            else:
                raise BackgroundNotChangeableError(f"not possible for media type {item.media_type}")

            new_file.replace(item.processed)

        item.pipeline_config = config
        collection.update_item(item)


def _render_capture(collection: MediacollectionService, capture: Mediaitem, config: SingleImageProcessing, file: Path):
    assert capture.captured_original
    if not capture.captured_original.is_file():
        raise BackgroundNotChangeableError("the camera picture is missing")
    original = collection.cache.get_cached_repr(capture, "full", processed=False)
    process_phase1images(original.filepath, Mediaitem(processed=file, pipeline_config=config.model_dump(mode="json")))
