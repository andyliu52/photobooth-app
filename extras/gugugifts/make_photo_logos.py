"""Draw the transparent logo layers for the 4x6 and 6x8 photos.

Usage: python make_photo_logos.py <jost.woff2> <target folder>
"""

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

CREAM = (250, 247, 242)
SHADOW = (40, 37, 33)
SIZES = {"photo_4x6_logo.png": (1844, 1240), "photo_6x8_logo.png": (2436, 1844)}


def logo_layer(font_file, size):
    width, height = size
    font_size = round(width * 0.046)
    margin = round(width * 0.045)  # the printer trims the edges

    def font(weight):
        f = ImageFont.truetype(font_file, font_size)
        f.set_variation_by_axes([weight])
        return f

    spacing = font_size * 0.02
    parts = [(c, font(600)) for c in "gugu"] + [(c, font(300)) for c in "gifts"]
    x = width - margin - sum(f.getlength(c) + spacing for c, f in parts)
    mask = Image.new("L", size, 0)
    draw = ImageDraw.Draw(mask)
    for char, f in parts:
        draw.text((x, height - margin - font_size * 0.12), char, 255, f, anchor="ls")
        x += f.getlength(char) + spacing

    # A soft shadow keeps the logo readable on light photos. It is widened first, so the thin letters get as much of it as the bold ones.
    shadow = mask.filter(ImageFilter.MaxFilter(round(font_size * 0.03) * 2 + 1)).filter(ImageFilter.GaussianBlur(font_size * 0.06))
    shadow = shadow.point(lambda v: round(min(v, 170) * 0.8))
    layer = Image.new("RGBA", size, (*SHADOW, 0))
    layer.putalpha(shadow)
    text = Image.new("RGBA", size, (*CREAM, 0))
    text.putalpha(mask)
    return Image.alpha_composite(layer, text)


if __name__ == "__main__":
    font_file, target = sys.argv[1:]
    for name, size in SIZES.items():
        logo_layer(font_file, size).save(Path(target, name), optimize=True)
