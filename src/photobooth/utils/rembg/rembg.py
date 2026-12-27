"""
The util is very much inspired by https://github.com/danielgatis/rembg
Thank you!
"""

from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps
from PIL.Image import Image as PILImage

from .session_factory import new_session
from .sessions.base import BaseSession


def clean_edges(img: PILImage, mask: PILImage) -> PILImage:
    """
    Soft edges like hair still contain light of the old background, which shows as a pale outline on the new one.
    Blend these pixels towards the colors of the solid foreground next to them.
    """
    mask_full = np.asarray(mask)
    edge = (mask_full > 0) & (mask_full < 250)
    if not edge.any():
        return img

    # The neighboring colors are only a rough estimate, so a quarter of the size is enough. Saves time and memory.
    size = (max(1, img.width // 4), max(1, img.height // 4))
    rgb = np.array(img.convert("RGB"))
    small = cv2.resize(rgb, size, interpolation=cv2.INTER_AREA).astype(np.float32)
    weight = (cv2.resize(mask_full, size, interpolation=cv2.INTER_AREA).astype(np.float32) / 255) ** 4  # trust solid pixels most
    radius = max(3, round(max(size) / 30))

    weight_blurred = cv2.blur(weight, (radius, radius))
    foreground = cv2.blur(small * weight[..., None], (radius, radius)) / np.maximum(weight_blurred, 1e-4)[..., None]
    foreground = cv2.resize(np.clip(foreground, 0, 255).astype(np.uint8), img.size, interpolation=cv2.INTER_LINEAR)
    # Far from any solid pixel there is nothing to estimate from, keep the original there.
    edge &= cv2.resize((weight_blurred > 1e-3).astype(np.uint8), img.size, interpolation=cv2.INTER_NEAREST) > 0

    alpha = (mask_full[edge].astype(np.float32) / 255)[:, None]
    rgb[edge] = (rgb[edge] * alpha + foreground[edge] * (1 - alpha)).astype(np.uint8)
    return Image.fromarray(rgb)


def naive_cutout(img: PILImage, mask: PILImage) -> PILImage:
    empty = Image.new("RGBA", (img.size), 0)
    cutout = Image.composite(img, empty, mask)
    return cutout


def remove(img: PILImage, session: BaseSession | None = None, only_mask: bool = False, *args: Any | None, **kwargs: Any | None) -> PILImage:
    """
    Remove the background from an input image.
    """

    # Fix image orientation
    ImageOps.exif_transpose(img, in_place=True)

    if session is None:
        session = new_session("modnet", *args, **kwargs)

    mask = session.predict(img, *args, **kwargs)

    if only_mask:
        return mask
    else:
        return naive_cutout(clean_edges(img, mask), mask)
