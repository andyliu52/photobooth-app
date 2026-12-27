import json
import logging
import threading
import time
from contextlib import ExitStack
from typing import Any

from statemachine import Event, State
from websockets.sync.client import ClientConnection, connect

from ...utils.resilientservice import QuietCrashReporter, ResilientService
from .. import hookimpl
from ..base_plugin import BasePlugin
from .config import AmaranLightConfig

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT = 4
COMMAND_INTERVAL = 0.25  # a light processes one command every 200ms, if there are more only the last one is applied


class AmaranLight(ResilientService, BasePlugin[AmaranLightConfig]):
    def __init__(self):
        # amaran Desktop may start later than the photobooth or be closed at any time, so keep trying without flooding the log.
        super().__init__(max_backoff=10, crash_reporter=QuietCrashReporter("AmaranLight"))

        self._config: AmaranLightConfig = AmaranLightConfig()

        self._ws: ClientConnection | None = None
        self._ws_context: ExitStack = ExitStack()  # closes the connection
        self._node_id: str | None = None

        # only the latest brightness matters, so there is no queue. It is kept while disconnected and applied on reconnect.
        self._brightness: int = 0
        self._brightness_changed: threading.Event = threading.Event()

    def __str__(self):
        return f"Amaran Light ({self._config.common.light_name})"

    @hookimpl
    def start(self):
        """To start the resilient service"""

        if not self._config.common.enabled:
            logger.info("amaran light plugin disabled")
            return

        self.set_brightness(self._config.common.idle_brightness)

        super().start()

    @hookimpl
    def stop(self):
        """To stop the resilient service"""

        super().stop()

    @hookimpl
    def sm_on_enter_state(self, source: State, target: State, event: Event):
        if target.id == "counting":
            self.set_brightness(self._config.common.capture_brightness)
        elif target.id == "finished":
            self.set_brightness(self._config.common.idle_brightness)

    def set_brightness(self, percent: int):
        """Returns immediately, the service thread talks to the light so it cannot delay a capture."""
        self._brightness = percent
        self._brightness_changed.set()

    def setup_resource(self):
        # the app usually runs on the same computer, so do not use a proxy that might be configured in the system.
        self._ws = self._ws_context.enter_context(connect(self._config.common.url, open_timeout=REQUEST_TIMEOUT, close_timeout=1, proxy=None))

        try:
            self._node_id = self._find_light(self._config.common.light_name)
        except Exception:
            self.teardown_resource()  # not called by the resilient service if the setup fails
            raise

        logger.info(f"connected to amaran Desktop, using light {self._node_id}")

        self._brightness_changed.set()

    def teardown_resource(self):
        self._node_id = None
        self._ws = None
        self._ws_context.close()

    def run_service(self):
        assert self._ws

        while not self._stop_event.is_set():
            if self._brightness_changed.is_set():
                # clear before reading: a change in the meantime sets it again and is applied in the next loop.
                self._brightness_changed.clear()
                self._apply_brightness(self._brightness)
                continue

            # The app pushes events that need to be consumed. This also detects if the app was closed.
            try:
                self._ws.recv(timeout=0.1)
            except TimeoutError:
                pass

    def _apply_brightness(self, percent: int):
        if self._request("get_sleep"):
            self._request("set_sleep", {"sleep": False})
            self._stop_event.wait(COMMAND_INTERVAL)

        self._request("set_intensity", {"intensity": percent * 10})
        self._stop_event.wait(COMMAND_INTERVAL)

        logger.debug(f"set amaran light to {percent}%")

    def _find_light(self, name: str) -> str:
        lights: dict[str, str] = {light["node_id"]: light.get("name") or "" for light in self._request("get_fixture_list") or []}

        matches = [node_id for node_id, light_name in lights.items() if light_name.lower() == name.lower()]
        if not matches:
            matches = [node_id for node_id, light_name in lights.items() if name.lower() in light_name.lower()]

        if len(matches) != 1:
            raise RuntimeError(f"{len(matches)} lights match the name '{name}', need exactly one. Available lights: {list(lights.values())}")

        return matches[0]

    def _request(self, action: str, args: dict[str, Any] | None = None) -> Any:
        """Send a request to amaran Desktop and wait for its response. Raises if it is refused or not answered."""
        assert self._ws

        # Version 1 of the protocol works without an API key. The documented version 2 requires one:
        # https://tools.sidus.link/openapi/docs/usage
        message: dict[str, Any] = {
            "version": 1,
            "client_id": "photobooth-app",
            "type": action,
            "action": action,
            "request": {"type": action},
        }
        if self._node_id:
            message["node_id"] = self._node_id
        if args:
            message["args"] = args

        self._ws.send(json.dumps(message))

        deadline = time.monotonic() + REQUEST_TIMEOUT
        while True:
            response = json.loads(self._ws.recv(timeout=max(0, deadline - time.monotonic())))

            if response.get("type") == "event":
                continue

            if response.get("code") != 0:
                raise RuntimeError(f"amaran Desktop refused '{action}': code {response.get('code')}, {response.get('message')}")

            data = response.get("data")
            nested = data if isinstance(data, dict) else {}
            if action not in ((response.get("request") or {}).get("type"), response.get("action"), nested.get("type")):
                continue

            return nested["data"] if "data" in nested else data
