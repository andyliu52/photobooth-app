"""Print a photobooth image to a DNP DS620A on Windows without showing a dialog.

The size is chosen from the shape of the image: strips are doubled onto one 4x6 sheet and sent to the
printer entry that has the "2inch cut" enabled, 4:3 images are printed as 6x8 if a printer entry for that
size is given, everything else is printed as 4x6 photo.
See README.md in this folder for the setup.
"""

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageOps

# A 2x6 strip has a ratio of 3, the widest usual photo (16:9) 1.78.
STRIP_MIN_RATIO = 2.5
# A 6x8 has a ratio of 1.32, a 4x6 of 1.49.
LARGE_MAX_RATIO = 1.4

# The driver prints slightly over the edge: "6x4" is 6.15 x 4.13 inch (1844x1240 px at 300 dpi)
# and "6x8" is 6.15 x 8.12 inch (1844x2436 px).
SIZES_INCH = {"6x4": (4.13, 6.15), "6x8": (6.15, 8.12)}
SIZE_TOLERANCE_INCH = 0.25

# GetDeviceCaps indexes
HORZRES = 8
VERTRES = 10
LOGPIXELSX = 88
LOGPIXELSY = 90


def load_image(path: Path) -> Image.Image:
    with Image.open(path) as image:
        return ImageOps.exif_transpose(image).convert("RGB")


def get_ratio(image: Image.Image) -> float:
    return max(image.size) / min(image.size)


def is_strip(image: Image.Image) -> bool:
    return get_ratio(image) >= STRIP_MIN_RATIO


def is_large(image: Image.Image) -> bool:
    return get_ratio(image) <= LARGE_MAX_RATIO


def to_landscape(image: Image.Image) -> Image.Image:
    return image.transpose(Image.Transpose.ROTATE_90) if image.height > image.width else image


def compose_sheet(image: Image.Image, page_size: tuple[int, int]) -> Image.Image:
    """Fill the page with the photo or with two copies of the strip, cropping what does not fit."""
    long_side, short_side = max(page_size), min(page_size)
    landscape = to_landscape(image)

    if is_strip(image):
        # the printer cuts the 4 inch side in the middle, so each strip gets one half of it
        half = short_side // 2
        strip = ImageOps.fit(landscape, (long_side, half), Image.Resampling.LANCZOS)
        sheet = Image.new("RGB", (long_side, short_side), "white")
        sheet.paste(strip, (0, 0))
        sheet.paste(strip, (0, short_side - half))
    else:
        sheet = ImageOps.fit(landscape, (long_side, short_side), Image.Resampling.LANCZOS)

    page_is_portrait = page_size[1] > page_size[0]
    return sheet.transpose(Image.Transpose.ROTATE_90) if page_is_portrait else sheet


def is_page_of_size(size: str, page_size: tuple[int, int], dpi: tuple[int, int]) -> bool:
    page_inch = sorted(pixels / resolution for pixels, resolution in zip(page_size, dpi, strict=True))
    return all(abs(actual - expected) <= SIZE_TOLERANCE_INCH for actual, expected in zip(page_inch, SIZES_INCH[size], strict=True))


def open_printer(printer_name: str) -> int:
    """Open the printer with the preferences saved in Windows, including the driver's own ones like the 2inch cut."""
    # win32ui offers the same but needs the MFC runtime, which a fresh Windows does not have
    import pywintypes  # ty: ignore[import-not-found]
    import win32gui  # ty: ignore[import-not-found]

    try:
        return win32gui.CreateDC("WINSPOOL", printer_name, None)
    except pywintypes.error as exc:
        raise RuntimeError(f"Cannot open printer '{printer_name}'. Check the name in Windows under Printers & scanners.") from exc


def close_printer(hdc: int):
    import win32gui  # ty: ignore[import-not-found]

    win32gui.DeleteDC(hdc)


def get_page(hdc: int) -> tuple[tuple[int, int], tuple[int, int]]:
    """Printable size in pixels and resolution."""
    import win32print  # ty: ignore[import-not-found]

    page_size = (win32print.GetDeviceCaps(hdc, HORZRES), win32print.GetDeviceCaps(hdc, VERTRES))
    dpi = (win32print.GetDeviceCaps(hdc, LOGPIXELSX), win32print.GetDeviceCaps(hdc, LOGPIXELSY))
    return page_size, dpi


def require_page(printer_name: str, size: str, page_size: tuple[int, int], dpi: tuple[int, int]):
    if not is_page_of_size(size, page_size, dpi):
        raise RuntimeError(
            f"Printer '{printer_name}' is set to a page of {page_size[0] / dpi[0]:.1f} x {page_size[1] / dpi[1]:.1f} inch. "
            f"Set the paper size to {size} in its printing preferences."
        )


def print_sheet(hdc: int, sheet: Image.Image, job_name: str, copies: int = 1, output_file: str | None = None):
    import win32print  # ty: ignore[import-not-found]
    from PIL import ImageWin

    dib = ImageWin.Dib(sheet)
    win32print.StartDoc(hdc, (job_name, output_file, None, 0))
    try:
        for _ in range(copies):
            win32print.StartPage(hdc)
            dib.draw(ImageWin.HDC(hdc), (0, 0, *sheet.size))
            win32print.EndPage(hdc)
    except Exception:
        win32print.AbortDoc(hdc)
        raise
    win32print.EndDoc(hdc)


def check_printers(printers: list[tuple[str, str]]):
    for printer_name, size in printers:
        hdc = open_printer(printer_name)
        try:
            page_size, dpi = get_page(hdc)
        finally:
            close_printer(hdc)
        require_page(printer_name, size, page_size, dpi)
        print(f"OK: '{printer_name}' prints {page_size[0]}x{page_size[1]} px at {dpi[0]} dpi")


def print_file(path: Path, photo_printer: str, strip_printer: str, large_printer: str | None, copies: int):
    image = load_image(path)
    if is_strip(image):
        printer_name, size = strip_printer, "6x4"
    elif large_printer and is_large(image):
        printer_name, size = large_printer, "6x8"
    else:
        printer_name, size = photo_printer, "6x4"

    hdc = open_printer(printer_name)
    try:
        page_size, dpi = get_page(hdc)
        require_page(printer_name, size, page_size, dpi)
        print_sheet(hdc, compose_sheet(image, page_size), path.name, copies)
    finally:
        close_printer(hdc)
    print(f"sent {path.name} to '{printer_name}', sheets: {copies}")


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def main(args: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print 4x6 and 6x8 photos and 2x6 strips to a DNP DS620A.")
    parser.add_argument("filename", type=Path, nargs="?", help="image to print")
    parser.add_argument("--photo-printer", required=True, help="Windows printer name used for 4x6 photos")
    parser.add_argument("--strip-printer", required=True, help="Windows printer name with the 2inch cut enabled")
    parser.add_argument("--large-printer", help="Windows printer name used for 6x8 photos, needs 6x8 media")
    parser.add_argument("--copies", type=positive_int, default=1, help="number of sheets, one sheet gives two strips")
    parser.add_argument("--check", action="store_true", help="only check the page size of the printers, print nothing")
    options = parser.parse_args(args)
    if not options.check and options.filename is None:
        parser.error("filename is required")

    try:
        if options.check:
            printers = [(options.photo_printer, "6x4"), (options.strip_printer, "6x4")]
            if options.large_printer:
                printers.append((options.large_printer, "6x8"))
            check_printers(printers)
        else:
            print_file(options.filename, options.photo_printer, options.strip_printer, options.large_printer, options.copies)
    except Exception as exc:
        # the app logs stderr if the exit code is not 0
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
