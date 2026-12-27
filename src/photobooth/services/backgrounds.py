"""Scenes that guests can choose to replace the real background of their photos."""

from pathlib import Path
from typing import TypeVar

from .. import USERDATA_PATH
from .config.groups.actions import CollageConfigurationSet, SingleImageConfigurationSet

BACKGROUNDS_PATH = Path(USERDATA_PATH, "backgrounds")
IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")

T = TypeVar("T")


class BackgroundNotFoundError(Exception):
    pass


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

    processing = action.processing.model_copy(
        update={
            f"{prefix}remove_background": True,
            f"{prefix}img_background_enable": True,
            f"{prefix}img_background_file": background,
            f"{prefix}fill_background_enable": False,
        }
    )
    return action.model_copy(update={"processing": processing})
