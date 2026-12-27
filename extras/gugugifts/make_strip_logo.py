import sys

from PIL import Image, ImageDraw, ImageFont

font_file, target = sys.argv[1:]


def font(size, weight):
    f = ImageFont.truetype(font_file, size)
    f.set_variation_by_axes([weight])
    return f


BRONZE = (84, 80, 74, 255)
image = Image.new("RGBA", (620, 1844), (84, 80, 74, 0))
draw = ImageDraw.Draw(image)
parts = [(c, font(92, 600)) for c in "gugu"] + [(c, font(92, 300)) for c in "gifts"]
x = (620 - sum(f.getlength(c) + 2 for c, f in parts)) / 2
for char, f in parts:
    draw.text((x, 1707), char, BRONZE, f, anchor="ls")
    x += f.getlength(char) + 2
draw.text((310, 1766), "Terrell, Texas", BRONZE, font(26, 400), anchor="ms")
image.save(target)
