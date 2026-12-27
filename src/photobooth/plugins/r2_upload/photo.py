import io
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps

MAX_SIZE = 10_000_000  # bytes, files need to be smaller

# format detected by Pillow: suffix and content type. The website serves no other types.
FORMATS = {
    "JPEG": ("jpg", "image/jpeg"),
    "PNG": ("png", "image/png"),
    "WEBP": ("webp", "image/webp"),
}


class UnsupportedPhotoError(Exception):
    """The file cannot be shared, trying again does not help."""


@dataclass(frozen=True)
class Photo:
    data: bytes
    suffix: str
    content_type: str


def load_photo(file: Path, max_size: int = MAX_SIZE) -> Photo:
    """Read the file and check that it is a complete image. Too large images are converted to a smaller JPEG, the file itself is not changed."""
    data = file.read_bytes()

    # raises OSError if the image is truncated, for example because it is written at the moment.
    with Image.open(io.BytesIO(data)) as image:
        if image.format not in FORMATS or getattr(image, "is_animated", False):
            raise UnsupportedPhotoError(f"{image.format} image cannot be shared")
        image.load()

        suffix, content_type = FORMATS[image.format]
        if len(data) < max_size:
            return Photo(data, suffix, content_type)

        return Photo(_shrink(image, max_size), *FORMATS["JPEG"])


def _shrink(image: Image.Image, max_size: int) -> bytes:
    icc_profile = image.info.get("icc_profile")
    image = ImageOps.exif_transpose(image)
    if image.has_transparency_data:
        rgba = image.convert("RGBA")
        image = Image.new("RGB", rgba.size, "white")
        image.paste(rgba, mask=rgba.getchannel("A"))
    image = image.convert("RGB")

    while True:
        for quality in (90, 80):
            buffer = io.BytesIO()
            image.save(buffer, "JPEG", quality=quality, icc_profile=icc_profile)
            if buffer.tell() < max_size:
                return buffer.getvalue()

        image = image.resize((max(1, image.width * 3 // 4), max(1, image.height * 3 // 4)), Image.Resampling.LANCZOS)
