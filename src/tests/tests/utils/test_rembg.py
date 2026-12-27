import logging
import tracemalloc
from collections.abc import Generator
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from photobooth.utils.rembg.rembg import clean_edges, remove
from photobooth.utils.rembg.session_factory import new_session
from photobooth.utils.rembg.sessions import sessions_names
from photobooth.utils.rembg.sessions.base import BaseSession
from photobooth.utils.rembg.sessions.modnet import fill_missing_parts

logger = logging.getLogger(name=None)


@pytest.fixture(params=sessions_names)
def _session(request) -> Generator[BaseSession, None, None]:
    sess = new_session(request.param)
    yield sess


def test_all_models(_session: BaseSession, tmp_path: Path):
    input_image = Image.open("src/tests/assets/input_lores.jpg")

    output_path = tmp_path / "rembg_cutout.png"
    output = remove(input_image, session=_session)
    output.save(output_path)

    output_path = tmp_path / "rembg_mask.png"
    output = remove(input_image, session=_session, only_mask=True)
    output.save(output_path)


def test_pilgram_memconsumption(_session: BaseSession):
    input_image = Image.open("src/tests/assets/input.jpg")

    # Start tracing memory
    tracemalloc.start()

    remove(input_image, session=_session)

    # Get memory snapshot
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    peak_mib = peak / (1024 * 1024)
    logger.info(f"Peak memory usage = {peak_mib:.2f} MiB")

    assert peak_mib < 100  # Set reasonable memory threshold


def test_clean_edges_removes_old_background():
    """a dark person on a white wall: the half transparent edge must get darker, everything else stays the same."""
    pixels = np.full((800, 1200, 3), 255, np.uint8)
    pixels[:, :600] = 20
    pixels[:, 600:612] = 137  # half person, half wall
    mask = np.zeros((800, 1200), np.uint8)
    mask[:, :600] = 255
    mask[:, 600:612] = 128

    result = np.asarray(clean_edges(Image.fromarray(pixels), Image.fromarray(mask)))

    assert result[400, 606].max() < 90
    assert (result[:, :600] == 20).all()
    assert (result[:, 612:] == 255).all()


def test_fill_missing_parts():
    mask = np.zeros((800, 1200), np.uint8)
    mask[200:, 300:600] = 255
    second = mask.copy()
    second[:, 590:700] = 120  # not sure, must be ignored
    mask[600:, 400:500] = 0  # a missing leg, reaching the lower edge of the photo

    result = np.asarray(fill_missing_parts(Image.fromarray(mask), Image.fromarray(second)))

    assert (result[620:, 400:500] == 255).all()
    assert (result[:, 600:] == 0).all()
    assert (result[:200] < 10).all()  # nearly nothing is added outside


def test_modnet_keeps_dark_trousers():
    """The left person's leg between shirt and dress was erased, so the new background showed through."""
    mask = remove(Image.open("src/tests/assets/input.jpg"), session=new_session("modnet"), only_mask=True)
    leg = np.asarray(mask)[2020:2150, 480:780]
    assert (leg > 200).mean() > 0.95
