"""Which print sizes the booth offers.

There is no setting of its own: a size is on if one of its buttons in triggers.buttons is enabled, so this and the trigger
settings cannot disagree. Sizes without a button are not set up and are never restricted.
"""

from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from ..appconfig import appconfig
from ..scripts.windows.dnp_print import LARGE_MAX_RATIO, STRIP_MIN_RATIO
from ..utils.exceptions import PrintSizeOffError
from .config.config_id import ConfigId
from .config.groups.share import ShareConfigurationSet

# IDs of the layouts from scripts/windows/add_print_layouts.py
PHOTO_4X6 = "Photo4x6"
STRIP_2X6 = "Strip2x6"
PHOTO_6X8 = "Photo6x8"
PRINT_SIZE_IDS = (PHOTO_4X6, STRIP_2X6, PHOTO_6X8)
PRINT_SCRIPT = "dnp_print.py"


@dataclass
class PrintSize:
    id: ConfigId
    title: str
    enabled: bool


def get_print_sizes() -> list[PrintSize]:
    """The sizes that are set up, in the order of their buttons."""
    sizes: dict[str, PrintSize] = {}
    for button in appconfig.triggers.buttons:
        if button.action_id in PRINT_SIZE_IDS:
            size = sizes.setdefault(button.action_id, PrintSize(button.action_id, button.title, False))
            size.enabled = size.enabled or button.enabled
    return list(sizes.values())


def require_print_size_on(action_id: ConfigId):
    for size in get_print_sizes():
        if size.id == action_id and not size.enabled:
            raise PrintSizeOffError(f"{size.title or size.id} is switched off right now.")


def get_print_size_of_image(path: Path) -> ConfigId:
    """The size the print script chooses for this image."""
    with Image.open(path) as image:
        ratio = max(image.size) / min(image.size)
    if ratio >= STRIP_MIN_RATIO:
        return STRIP_2X6
    return PHOTO_6X8 if ratio <= LARGE_MAX_RATIO else PHOTO_4X6


def require_printable(path: Path, action_config: ShareConfigurationSet):
    """A photo of a size that is switched off may not fit the loaded paper. Other share actions like mail are not affected."""
    if PRINT_SCRIPT in action_config.processing.share_command:
        require_print_size_on(get_print_size_of_image(path))
