"""Sony backend, controls Sony cameras connected by USB using Sony's Camera Remote SDK.

The SDK is a C++ library that may not be redistributed. It is used by a small helper program, which is built from
native/sony_remote and runs as a separate process. The commands and messages exchanged are described in its main.cpp.

How it works:
    - liveview: the helper sends JPEG frames while the live view is switched on.
    - still: the helper focuses, releases the shutter and reports the path as soon as the camera transferred the photo.
    - if the camera is disconnected, the helper exits. The service is restarted by ResilientService and tries to connect again.
"""

import json
import logging
import os
import queue
import struct
import subprocess
import threading
import time
from pathlib import Path
from typing import IO

from PIL import Image

from ... import TMP_PATH
from ...utils.helper import filename_str_time
from ...utils.resilientservice import PermanentFault
from ..config.groups.cameras import GroupCameraSonyRemote
from .abstractbackend import AbstractBackend, StillRequest

logger = logging.getLogger(__name__)

# connecting may need two attempts, if the camera still holds a previous session
CONNECT_TIMEOUT = 40.0
STOP_TIMEOUT = 5.0
# time for focusing and switching modes, in addition to waiting for the photo
CAPTURE_OVERHEAD = 5.0
MAX_MESSAGE_SIZE = 64 * 1024 * 1024
# smallest full resolution of the supported cameras is much larger, but the camera can be set to transfer 2MP versions.
MIN_EXPECTED_PIXELS = 4_000_000


def default_helper_path() -> Path:
    """The folder in which native/sony_remote/build.ps1 installs the helper"""
    return Path(os.environ.get("LOCALAPPDATA", "."), "photobooth-sony", "sony_remote_helper.exe")


class HelperProcess:
    """Runs the helper and splits its output into frames and events"""

    def __init__(self, command: list[str], on_frame):
        self._on_frame = on_frame
        self.events: queue.Queue[dict] = queue.Queue()
        self._process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        assert self._process.stdout and self._process.stderr
        self._threads = [
            threading.Thread(name="sonyremote_messages", target=self._read_messages, args=(self._process.stdout,), daemon=True),
            threading.Thread(name="sonyremote_stderr", target=self._read_stderr, args=(self._process.stderr,), daemon=True),
        ]
        for thread in self._threads:
            thread.start()

    def _read_messages(self, stream: IO[bytes]):
        try:
            while len(header := stream.read(5)) == 5:
                message_type, size = struct.unpack("<cI", header)
                if size > MAX_MESSAGE_SIZE:
                    raise ValueError("invalid message received")
                payload = stream.read(size)
                if len(payload) != size:
                    break
                if message_type == b"F":
                    self._on_frame(payload)
                elif message_type == b"E":
                    self._handle_event(json.loads(payload.decode("utf-8", errors="replace")))
        except Exception as exc:
            logger.error(f"error reading from the Sony helper: {exc}")
        finally:
            self.events.put({"event": "exit"})

    def _handle_event(self, event: dict):
        if event["event"] == "log":
            level = {"debug": logging.DEBUG, "warning": logging.WARNING, "error": logging.ERROR}.get(event["level"], logging.INFO)
            logger.log(level, f"Sony helper: {event['message']}")
        elif event["event"] == "unrequested_file":
            # shutter pressed on the camera, or the RAW next to the JPEG. Not deleted, because there might be no other copy.
            logger.warning(f"the camera sent a file that was not requested, it is kept here: {event['path']}")
        else:
            self.events.put(event)

    @staticmethod
    def _read_stderr(stream: IO[bytes]):
        for line in stream:
            logger.debug(f"Sony SDK: {line.decode('utf-8', errors='replace').rstrip()}")

    def send(self, command: str):
        assert self._process.stdin
        try:
            self._process.stdin.write(f"{command}\n".encode())
            self._process.stdin.flush()
        except OSError as exc:
            raise RuntimeError("the Sony helper is not running anymore") from exc

    def stop(self):
        """Ask the helper to release the camera. If it is killed instead, the camera needs longer to accept the next connection."""
        assert self._process.stdin
        try:
            self._process.stdin.write(b"quit\n")
            self._process.stdin.close()
        except OSError:
            pass  # exited already

        try:
            self._process.wait(timeout=STOP_TIMEOUT)
        except subprocess.TimeoutExpired:
            logger.warning("the Sony helper does not stop, killing it")
            self._process.kill()
            self._process.wait()

        for thread in self._threads:
            thread.join(timeout=1)


class SonyRemoteBackend(AbstractBackend):
    def __init__(self, config: GroupCameraSonyRemote):
        self._config: GroupCameraSonyRemote = config
        super().__init__(
            orientation=config.orientation,
            num_subdevices=1,
            idle_timeout=config.camera_standby_when_inactive_time if config.camera_standby_when_inactive else None,
        )
        self._helper: HelperProcess | None = None
        self._capture_counter = 0
        self._warned_small_photo = False

    def start(self):
        super().start()

    def stop(self):
        super().stop()

    def _still_wait_timeout(self) -> float:
        return self._config.capture_timeout + CAPTURE_OVERHEAD + 1

    #
    # INTERNAL FUNCTIONS
    #

    def _handle_switchmode_init(self):
        pass

    def _handle_switchmode_still_mode(self):
        pass  # the camera can take photos with and without live view

    def _handle_switchmode_video_mode(self):
        assert self._helper
        self._helper.send("liveview on")

    def _handle_switchmode_standby(self):
        assert self._helper
        self._helper.send("liveview off")

    def _command(self) -> list[str]:
        helper_path = Path(self._config.helper_path.strip()) if self._config.helper_path.strip() else default_helper_path()
        if not helper_path.is_file():
            raise PermanentFault(f"Sony helper not found at '{helper_path}'. Build it as described in native/sony_remote/README.md")

        save_dir = Path(TMP_PATH, "sonyremote").resolve()
        save_dir.mkdir(parents=True, exist_ok=True)

        command = [str(helper_path.resolve()), "--save-dir", str(save_dir)]
        command += ["--capture-timeout-ms", str(self._config.capture_timeout * 1000), "--fps", str(self._config.preview_framerate)]
        if self._config.save_to_memory_card:
            command += ["--save-to-card"]

        return command

    def _on_frame(self, frame: bytes):
        with self._lores_data[0].condition:
            self._lores_data[0].data = frame
            self._lores_data[0].condition.notify_all()

        self._frame_tick()

    def _wait_for_event(self, names: tuple[str, ...], timeout: float) -> dict:
        assert self._helper
        deadline = time.monotonic() + timeout
        while not self._stop_event.is_set():
            try:
                event = self._helper.events.get(timeout=0.1)
            except queue.Empty:
                if time.monotonic() > deadline:
                    raise TimeoutError("the Sony helper does not respond") from None
                continue
            self._raise_if_failed(event)
            if event["event"] in names:
                return event

        raise RuntimeError("stopped while waiting for the camera")

    @staticmethod
    def _raise_if_failed(event: dict):
        if event["event"] == "fatal":
            raise RuntimeError(f"Sony camera: {event['message']}")
        if event["event"] == "exit":
            raise RuntimeError("the Sony helper exited unexpectedly")

    def setup_resource(self):
        super().setup_resource()

        self._helper = HelperProcess(self._command(), self._on_frame)
        try:
            event = self._wait_for_event(("connected",), CONNECT_TIMEOUT)
        except Exception:
            # teardown is not called if the setup fails
            self.teardown_resource()
            raise
        logger.info(f"connected to Sony camera {event['model']}")

    def teardown_resource(self):
        if self._helper:
            self._helper.stop()
            self._helper = None

    def run_service(self):
        assert self._helper

        while not self._stop_event.is_set():
            req = self._next_request()
            if req:
                if isinstance(req, StillRequest):
                    self._capture(req)
                else:
                    logger.warning(f"this backend does not support {type(req)} requests")
                continue

            self._mode_machine.process_switchmode()

            try:
                self._raise_if_failed(self._helper.events.get(timeout=0.05))
            except queue.Empty:
                pass

    def _capture(self, req: StillRequest):
        assert self._helper

        self._capture_counter += 1
        capture_id = str(self._capture_counter)
        self._helper.send(f"capture {capture_id}")

        while True:
            event = self._wait_for_event(("photo", "capture_failed"), self._config.capture_timeout + CAPTURE_OVERHEAD)
            if event["id"] == capture_id:
                break

        if event["event"] == "capture_failed":
            logger.error(f"capture failed: {event['message']}")
            req.fail(RuntimeError(event["message"]))
            return

        filepath = self._take_over(Path(event["path"]))
        self._check_size(filepath)

        with req.condition:
            req.result_file = filepath
            req.condition.notify_all()

    @staticmethod
    def _take_over(source: Path) -> Path:
        """Move the photo to a unique name, because the camera starts counting again when its card is formatted or changed."""
        target = Path(TMP_PATH, f"{filename_str_time()}_sonyremote.jpg").resolve()
        for attempt in range(10):
            try:
                return source.replace(target)
            except PermissionError:
                # Windows: the SDK or a virus scanner might still have the file open
                if attempt == 9:
                    raise
                time.sleep(0.1)
        raise AssertionError("unreachable")

    def _check_size(self, filepath: Path):
        with Image.open(filepath) as img:
            width, height = img.size

        logger.debug(f"photo received from camera, {width}x{height}")
        if width * height < MIN_EXPECTED_PIXELS and not self._warned_small_photo:
            self._warned_small_photo = True
            logger.warning(f"the camera sent a photo of {width}x{height} only. Check its JPEG image size and set 'Save Image Size' to 'Original'.")
