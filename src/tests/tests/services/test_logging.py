import logging
import os
import time
from collections.abc import Generator
from pathlib import Path

import pytest

from photobooth.services.logging import RecentLogsFileHandler

HOUR = 3600


def make_log(log_dir: Path, name: str, age_s: float, size: int = 10) -> Path:
    path = log_dir / name
    path.write_bytes(b"x" * size)
    os.utime(path, (time.time() - age_s, time.time() - age_s))
    return path


def log(handler: logging.Handler, message: str):
    handler.handle(logging.LogRecord("test", logging.INFO, __file__, 1, message, None, None))


@pytest.fixture
def handlers(tmp_path: Path) -> Generator[list[RecentLogsFileHandler]]:
    handlers: list[RecentLogsFileHandler] = []
    yield handlers
    for handler in handlers:
        handler.close()


def test_start_removes_logs_older_than_a_day(tmp_path: Path, handlers):
    old = [make_log(tmp_path, name, 25 * HOUR) for name in ("photobooth_20200101.log", "photobooth_20200101_120000.log", "rclone.log")]
    recent = make_log(tmp_path, "photobooth_20200102_120000.log", 23 * HOUR)
    other = make_log(tmp_path, "notes.txt", 100 * HOUR)

    handlers.append(RecentLogsFileHandler(tmp_path))

    assert not any(path.exists() for path in old)
    assert recent.exists()
    assert other.exists()


def test_running_app_starts_new_file_and_cleans_up(tmp_path: Path, handlers, monkeypatch: pytest.MonkeyPatch):
    handler = RecentLogsFileHandler(tmp_path)
    handlers.append(handler)
    log(handler, "first")
    first = Path(handler.baseFilename)
    # renamed only because the test does not wait for the next second, which is in the name
    monkeypatch.setattr(handler, "_new_filename", lambda: tmp_path / "photobooth_next.log")

    expired = make_log(tmp_path, "photobooth_20200101_120000.log", 25 * HOUR)
    rclone = make_log(tmp_path, "rclone.log", 25 * HOUR)  # could be in use while the app runs

    log(handler, "same file")
    assert expired.exists()

    handler._file_started -= HOUR
    log(handler, "second")

    assert first.read_text() == "first\nsame file\n"
    assert (tmp_path / "photobooth_next.log").read_text() == "second\n"
    assert not expired.exists()
    assert rclone.exists()


def test_total_size_is_limited(tmp_path: Path, handlers, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(RecentLogsFileHandler, "MAX_FILE_BYTES", 1000)
    monkeypatch.setattr(RecentLogsFileHandler, "MAX_TOTAL_BYTES", 5000)
    handler = RecentLogsFileHandler(tmp_path)
    handlers.append(handler)
    names = (tmp_path / f"photobooth_{number:04}.log" for number in range(1000))
    monkeypatch.setattr(handler, "_new_filename", lambda: next(names))

    for number in range(1000):
        log(handler, f"{number:099}")

    logs = sorted(tmp_path.glob("*.log"))
    assert sum(path.stat().st_size for path in logs) <= 5000
    assert len(logs) >= 4
    assert logs[-1].read_text().endswith("999\n")  # the newest are kept


def test_log_in_use_does_not_stop_logging(tmp_path: Path, handlers, monkeypatch: pytest.MonkeyPatch):
    make_log(tmp_path, "photobooth_20200101.log", 25 * HOUR)

    def refuse(*args, **kwargs):
        raise PermissionError("used by another process")

    monkeypatch.setattr(Path, "unlink", refuse)

    handler = RecentLogsFileHandler(tmp_path)
    handlers.append(handler)
    log(handler, "still logging")

    assert Path(handler.baseFilename).read_text() == "still logging\n"
