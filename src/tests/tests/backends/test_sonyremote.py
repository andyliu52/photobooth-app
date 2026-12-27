"""Tests the backend together with the real helper program, which is built with a simulated camera instead of Sony's SDK."""

import logging
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from photobooth.services.backends import sonyremote
from photobooth.services.backends.sonyremote import SonyRemoteBackend
from photobooth.services.config.groups.cameras import GroupCameraSonyRemote
from photobooth.utils.exceptions import BackendNotRunning

from ..util import block_until_device_is_running, get_images, wait_until

SOURCE = Path(__file__).parents[4] / "native" / "sony_remote"
PHOTO = Path("src/tests/assets/input.jpg").resolve()
FRAME = Path("src/tests/assets/input_lores.jpg").resolve()


@pytest.fixture(scope="session")
def helper(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if not shutil.which("cmake"):
        pytest.skip("cmake is needed to build the Sony helper")

    build = tmp_path_factory.mktemp("sony_remote")
    for command in (
        ["cmake", "-S", str(SOURCE), "-B", str(build), "-DSONY_MOCK_SDK=ON", "-DCMAKE_BUILD_TYPE=Release"],
        ["cmake", "--build", str(build), "--config", "Release"],
    ):
        result = subprocess.run(command, capture_output=True, text=True, errors="replace")
        if result.returncode and "CMAKE_CXX_COMPILER" in result.stderr:
            pytest.skip("a C++ compiler is needed to build the Sony helper")
        assert result.returncode == 0, result.stdout + result.stderr

    return next(path for path in build.rglob("sony_remote_helper*") if path.is_file() and path.suffix == (".exe" if sys.platform == "win32" else ""))


@pytest.fixture
def create(helper: Path, monkeypatch: pytest.MonkeyPatch):
    backends: list[SonyRemoteBackend] = []

    def _create(scenario: str = "", **config) -> SonyRemoteBackend:
        monkeypatch.setenv("MOCK_SONY_PHOTO", str(PHOTO))
        monkeypatch.setenv("MOCK_SONY_FRAME", str(FRAME))
        monkeypatch.setenv("MOCK_SONY_SCENARIO", scenario)
        backend = SonyRemoteBackend(GroupCameraSonyRemote(helper_path=str(helper), **config))
        backend._retry_delay = 0.1
        backends.append(backend)
        backend.start()
        return backend

    yield _create

    for backend in backends:
        backend.stop()


def test_get_images(create):
    backend = create()
    block_until_device_is_running(backend)
    get_images(backend)


def test_photos_are_original_and_unique(create):
    backend = create()
    first, second = backend.wait_for_still_file(), backend.wait_for_still_file()

    assert first != second
    with Image.open(PHOTO) as expected, Image.open(first) as img1, Image.open(second) as img2:
        assert img1.size == img2.size == expected.size


def test_live_view_continues_after_photo(create):
    backend = create()
    backend.wait_for_lores_image()
    backend.wait_for_still_file()
    for _ in range(5):
        backend.wait_for_lores_image()

    assert wait_until(lambda: backend.get_stats().device_fps > 5)


def test_live_view_stops_in_standby(create):
    backend = create()
    backend.wait_for_lores_image()
    backend._mode_machine.request_standby()

    assert wait_until(lambda: backend.get_stats().device_fps == 0, timeout=4)
    backend.wait_for_lores_image()  # and is switched on again if needed


@pytest.mark.parametrize(("save_to_memory_card", "expected"), [(False, {"281=1"}), (True, {"281=3", "1286=0"})])
def test_camera_is_configured_to_send_originals(create, caplog, save_to_memory_card, expected):
    caplog.set_level(logging.DEBUG)
    backend = create(save_to_memory_card=save_to_memory_card)
    block_until_device_is_running(backend)

    # 281 (0x0119) is the destination, 1286 (0x0506) the size of transferred photos
    written = {text for text in ("281=1", "281=3", "1286=0") if f"mock property {text}" in caplog.text}
    assert written == expected


def test_stale_session_is_recovered(create, monkeypatch):
    backend = create("stale_session")
    assert wait_until(backend.is_running, timeout=20)
    get_images(backend)


def test_missing_focus_is_reported_quickly(create):
    backend = create("no_focus", capture_timeout=30)
    backend.wait_for_still_file()

    with pytest.raises(RuntimeError, match="could not focus"):
        backend.wait_for_still_file()
    assert backend.is_running()


def test_raw_only_is_reported(create):
    backend = create("raw", capture_timeout=5)
    with pytest.raises(RuntimeError, match="file format to JPEG"):
        backend.wait_for_still_file()


def test_disconnect_fails_capture_and_recovers(create):
    backend = create("disconnect")
    with pytest.raises(RuntimeError, match="capture failed"):
        backend.wait_for_still_file()

    assert wait_until(lambda: not backend.is_running())
    assert wait_until(backend.is_running, timeout=10)


def test_retries_while_no_camera_is_connected(create, caplog):
    backend = create("no_camera")

    assert wait_until(lambda: caplog.text.count("no Sony camera found") > 1, timeout=10)
    assert backend.is_started()


def test_stop_releases_camera_and_helper(create, caplog):
    caplog.set_level(logging.DEBUG)
    backend = create()
    block_until_device_is_running(backend)
    process = backend._helper._process
    backend.stop()

    assert process.returncode == 0
    assert "mock camera disconnected" in caplog.text
    with pytest.raises(BackendNotRunning):
        backend.wait_for_still_file()


def test_missing_helper_is_permanent_failure(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(sonyremote, "default_helper_path", lambda: tmp_path / "missing.exe")
    backend = SonyRemoteBackend(GroupCameraSonyRemote())
    backend.start()

    assert wait_until(lambda: not backend.is_started())
    assert "Sony helper not found" in caplog.text
