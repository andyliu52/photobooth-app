import importlib.util
import json
import sys
from pathlib import Path

import pytest
from PIL import Image

import photobooth
from photobooth.appconfig import AppConfig

SCRIPT = Path(photobooth.__file__).parent / "scripts" / "windows" / "dnp_print.py"
PAGE = (1844, 1240)
LARGE_PAGE = (1844, 2436)
PRINTERS = ["--photo-printer", "Photo", "--strip-printer", "Strips"]
ALL_PRINTERS = [*PRINTERS, "--large-printer", "Large"]


def load_script(path: Path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


dnp_print = load_script(SCRIPT)
add_print_layouts = load_script(SCRIPT.with_name("add_print_layouts.py"))


@pytest.fixture
def jobs(monkeypatch):
    """Record (printer name, sheet, copies) instead of printing."""
    jobs = []
    opened = []

    def open_printer(name):
        opened.append(name)
        return 1

    monkeypatch.setattr(dnp_print, "open_printer", open_printer)
    monkeypatch.setattr(dnp_print, "close_printer", lambda hdc: None)
    monkeypatch.setattr(dnp_print, "get_page", lambda hdc: (LARGE_PAGE if opened[-1] == "Large" else PAGE, (300, 300)))
    monkeypatch.setattr(dnp_print, "print_sheet", lambda hdc, sheet, job_name, copies: jobs.append((opened[-1], sheet, copies)))
    return jobs


def save_image(path: Path, size: tuple[int, int]) -> str:
    Image.new("RGB", size, "red").save(path)
    return str(path)


@pytest.mark.parametrize(
    ("size", "printer"),
    [((1844, 1240), "Photo"), ((1240, 1844), "Photo"), ((3840, 2160), "Photo"), ((620, 1844), "Strips"), ((1800, 600), "Strips")],
)
def test_size_selects_printer(tmp_path, jobs, size, printer):
    assert dnp_print.main([save_image(tmp_path / "image.png", size), *PRINTERS, "--copies", "2"]) == 0

    [(used_printer, sheet, copies)] = jobs
    assert (used_printer, sheet.size, copies) == (printer, PAGE, 2)


@pytest.mark.parametrize(
    ("size", "printer", "page"),
    [
        ((1844, 2436), "Large", LARGE_PAGE),
        ((2436, 1844), "Large", LARGE_PAGE),
        ((1600, 1200), "Large", LARGE_PAGE),
        ((1844, 1240), "Photo", PAGE),
        ((6192, 4128), "Photo", PAGE),
        ((620, 1844), "Strips", PAGE),
    ],
)
def test_size_selects_printer_with_6x8(tmp_path, jobs, size, printer, page):
    assert dnp_print.main([save_image(tmp_path / "image.png", size), *ALL_PRINTERS]) == 0

    [(used_printer, sheet, _)] = jobs
    assert (used_printer, sheet.size) == (printer, page)


def test_4_to_3_image_prints_as_4x6_without_large_printer(tmp_path, jobs):
    assert dnp_print.main([save_image(tmp_path / "image.png", (1600, 1200)), *PRINTERS]) == 0
    assert jobs[0][0] == "Photo"


@pytest.mark.parametrize("page_size", [PAGE, PAGE[::-1], (3688, 2480)])
def test_strip_is_doubled_across_the_cut(page_size):
    strip = Image.new("RGB", (620, 1844), "red")
    strip.paste("blue", (0, 0, 620, 922))  # top half blue

    sheet = dnp_print.compose_sheet(strip, page_size)
    assert sheet.size == page_size

    # bring the sheet back to 4 inch wide, 6 inch high: both strips upright next to each other
    if sheet.width > sheet.height:
        sheet = sheet.transpose(Image.Transpose.ROTATE_270)
        top, bottom = (0, 0, 255), (255, 0, 0)
    else:
        top, bottom = (255, 0, 0), (0, 0, 255)  # on a portrait page the sheet is turned by 180 degrees
    width, height = sheet.size
    for x in (5, width // 2 - 5, width // 2 + 5, width - 5):
        assert sheet.getpixel((x, 5)) == top
        assert sheet.getpixel((x, height - 5)) == bottom


def test_photo_fills_page_and_crops_centered():
    photo = Image.new("RGB", (3840, 2160), "red")
    photo.paste("white", (0, 0, 200, 2160))
    photo.paste("white", (3640, 0, 3840, 2160))

    sheet = dnp_print.compose_sheet(photo, PAGE)

    assert sheet.size == PAGE
    assert sheet.getpixel((5, 620)) == (255, 0, 0)
    assert sheet.getpixel((1838, 620)) == (255, 0, 0)


def test_load_image_applies_exif_rotation(tmp_path):
    image = Image.new("RGB", (300, 200))
    exif = image.getexif()
    exif[0x0112] = 6
    image.save(tmp_path / "rotated.jpg", exif=exif)

    assert dnp_print.load_image(tmp_path / "rotated.jpg").size == (200, 300)


def test_wrong_paper_size_is_rejected(tmp_path, jobs, monkeypatch, capsys):
    closed = []
    monkeypatch.setattr(dnp_print, "get_page", lambda hdc: ((2550, 3300), (300, 300)))
    monkeypatch.setattr(dnp_print, "close_printer", closed.append)

    assert dnp_print.main([save_image(tmp_path / "image.png", PAGE), *PRINTERS]) == 1
    assert "8.5 x 11.0 inch" in capsys.readouterr().err
    assert jobs == []
    assert closed == [1]


def test_large_printer_with_wrong_paper_size_is_rejected(jobs, monkeypatch, capsys):
    monkeypatch.setattr(dnp_print, "get_page", lambda hdc: (PAGE, (300, 300)))

    assert dnp_print.main([*ALL_PRINTERS, "--check"]) == 1
    assert "Set the paper size to 6x8" in capsys.readouterr().err


@pytest.mark.parametrize(("printers", "count"), [(PRINTERS, 2), (ALL_PRINTERS, 3)])
def test_check_prints_nothing(jobs, capsys, printers, count):
    assert dnp_print.main([*printers, "--check"]) == 0
    assert capsys.readouterr().out.count("OK") == count
    assert jobs == []


@pytest.mark.parametrize("args", [[], ["image.png", "--copies", "0"]])
def test_invalid_arguments(args):
    with pytest.raises(SystemExit):
        dnp_print.main([*args, *PRINTERS])


def test_layouts_are_added_once_and_select_the_right_printer():
    config = json.loads(AppConfig().model_dump_json())
    collages, buttons = len(config["actions"]["collage"]), len(config["triggers"]["buttons"])

    for _ in range(2):  # running it again must not add anything twice
        config = add_print_layouts.add_print_layouts(config, "C:\\booth\\python.exe", "C:\\booth\\dnp_print.py")
    validated = AppConfig.model_validate(config)

    assert len(validated.actions.collage) == collages + 3
    assert len(validated.triggers.buttons) == buttons + 3
    shapes = [Image.new("RGB", (c.processing.canvas_width, c.processing.canvas_height)) for c in validated.actions.collage[-3:]]
    assert [(dnp_print.is_strip(i), dnp_print.is_large(i)) for i in shapes] == [(False, False), (True, False), (False, True)]


@pytest.mark.skipif(sys.platform != "win32", reason="needs the Windows print system")
def test_print_through_windows(tmp_path):
    import win32print  # ty: ignore[import-not-found]

    printer_name = "Microsoft Print to PDF"
    installed = [printer[2] for printer in win32print.EnumPrinters(win32print.PRINTER_ENUM_LOCAL)]
    if printer_name not in installed:
        pytest.skip(f"{printer_name} is not installed")

    output = tmp_path / "print.pdf"
    hdc = dnp_print.open_printer(printer_name)
    try:
        page_size, dpi = dnp_print.get_page(hdc)
        assert min(*page_size, *dpi) > 0
        dnp_print.print_sheet(hdc, Image.new("RGB", PAGE, "red"), "test", copies=2, output_file=str(output))
    finally:
        dnp_print.close_printer(hdc)


@pytest.mark.skipif(sys.platform != "win32", reason="needs the Windows print system")
def test_unknown_printer_reports_name(capsys):
    assert dnp_print.main(["--photo-printer", "does not exist", "--strip-printer", "does not exist", "--check"]) == 1
    assert "does not exist" in capsys.readouterr().err
