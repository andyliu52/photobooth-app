import json
import threading
from collections.abc import Generator
from typing import Any
from unittest.mock import patch

import pytest
from websockets.protocol import State
from websockets.sync.server import ServerConnection, serve

from photobooth.appconfig import appconfig
from photobooth.container import container
from photobooth.plugins.amaran_light import amaran_light as amaran_light_module
from photobooth.plugins.amaran_light.amaran_light import AmaranLight

from ..util import wait_until

LIGHT = {"node_id": "400N5-000001", "name": "amaran 100d S #1"}
OTHER_LIGHTS = [
    {"node_id": "400H5-000002", "name": "amaran PT2c #1"},
    {"node_id": "400H5-000003", "name": "amaran PT2c #2"},
]


class FakeAmaranDesktop:
    """Answers like amaran Desktop does for version 1 of its protocol."""

    def __init__(self, port: int = 0):
        self.lights: list[dict[str, str]] = [LIGHT, *OTHER_LIGHTS]
        self.sleep = False
        self.refuse = False
        self.commands: list[tuple[str, str | None, Any]] = []
        self._connections: list[ServerConnection] = []
        self._server = serve(self._handle, "127.0.0.1", port)
        self.port: int = self._server.socket.getsockname()[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    @property
    def url(self) -> str:
        return f"ws://127.0.0.1:{self.port}"

    @property
    def intensities(self) -> list[int]:
        return [args["intensity"] for action, _, args in self.commands if action == "set_intensity"]

    def push_events(self, count: int):
        for _ in range(count):
            self._connections[-1].send(json.dumps({"type": "event", "event": "intensity_changed", "data": 1}))

    def close(self):
        self._server.shutdown()
        for connection in self._connections:
            connection.close()
        self._thread.join(timeout=5)

    def _handle(self, ws: ServerConnection):
        self._connections.append(ws)
        for raw in ws:
            message = json.loads(raw)
            action, args = message["type"], message.get("args")

            if self.refuse:
                ws.send(json.dumps({"code": 2001, "message": "invalid token", "request": message}))
                continue

            if action.startswith("set_"):
                self.commands.append((action, message.get("node_id"), args))
            if action == "set_sleep":
                self.sleep = args["sleep"]

            ws.send(json.dumps({"type": "event", "event": "intensity_changed", "data": 1}))
            data = {"get_fixture_list": self.lights, "get_sleep": self.sleep}.get(action)
            ws.send(json.dumps({"code": 0, "message": "ok", "request": {"type": action}, "data": {"type": action, "data": data}}))


@pytest.fixture()
def desktop() -> Generator[FakeAmaranDesktop, None, None]:
    fake = FakeAmaranDesktop()
    yield fake
    fake.close()


@pytest.fixture()
def plugin(desktop: FakeAmaranDesktop, monkeypatch: pytest.MonkeyPatch) -> Generator[AmaranLight, None, None]:
    monkeypatch.setattr(amaran_light_module, "COMMAND_INTERVAL", 0.01)

    light = AmaranLight()
    light._retry_delay = 0.05
    light._config.common.enabled = True
    light._config.common.light_name = "100d"
    light._config.common.idle_brightness = 10
    light._config.common.capture_brightness = 60
    light._config.common.url = desktop.url
    yield light
    light.stop()


def test_disabled_does_not_connect(plugin: AmaranLight, desktop: FakeAmaranDesktop):
    plugin._config.common.enabled = False
    plugin.start()

    assert not plugin.is_started()
    plugin.set_brightness(50)  # ignored without error
    assert desktop.commands == []


def test_only_selected_light_is_set_to_idle_on_start(plugin: AmaranLight, desktop: FakeAmaranDesktop):
    plugin.start()

    assert wait_until(lambda: len(desktop.commands) == 1)
    assert desktop.commands == [("set_intensity", LIGHT["node_id"], {"intensity": 100})]


def test_wakes_light(plugin: AmaranLight, desktop: FakeAmaranDesktop):
    desktop.sleep = True
    plugin.start()

    assert wait_until(lambda: desktop.intensities == [100])
    assert [action for action, _, _ in desktop.commands] == ["set_sleep", "set_intensity"]
    assert desktop.sleep is False


def test_exact_name_wins_over_partial_match(plugin: AmaranLight, desktop: FakeAmaranDesktop):
    desktop.lights = [{"node_id": "a", "name": "Key light"}, {"node_id": "b", "name": "Key"}]
    plugin._config.common.light_name = "key"
    plugin.start()

    assert wait_until(lambda: len(desktop.commands) == 1)
    assert desktop.commands[0][1] == "b"


@pytest.mark.parametrize("name", ["PT2c", "unknown"])
def test_ambiguous_or_unknown_light_changes_nothing(plugin: AmaranLight, desktop: FakeAmaranDesktop, name: str):
    plugin._config.common.light_name = name
    plugin.start()

    assert wait_until(lambda: len(desktop._connections) >= 2)  # it tries again
    assert wait_until(lambda: desktop._connections[0].state is State.CLOSED)
    assert desktop.commands == []


def test_refused_request_is_retried(plugin: AmaranLight, desktop: FakeAmaranDesktop):
    desktop.refuse = True
    plugin.start()
    assert wait_until(lambda: len(desktop._connections) >= 2)

    desktop.refuse = False
    assert wait_until(lambda: desktop.intensities == [100])


def test_many_events_while_idle(plugin: AmaranLight, desktop: FakeAmaranDesktop):
    plugin.start()
    assert wait_until(lambda: desktop.intensities == [100])

    desktop.push_events(200)
    plugin.set_brightness(60)

    assert wait_until(lambda: desktop.intensities == [100, 600])
    assert len(desktop._connections) == 1


def test_reconnects_and_applies_latest_brightness(plugin: AmaranLight, desktop: FakeAmaranDesktop):
    plugin.start()
    assert wait_until(lambda: desktop.intensities == [100])

    desktop.close()
    assert wait_until(lambda: not plugin.is_running())
    plugin.set_brightness(60)

    restarted = FakeAmaranDesktop(port=desktop.port)
    try:
        assert wait_until(lambda: restarted.intensities == [600], timeout=12)
        plugin.stop()
    finally:
        restarted.close()


def test_bright_during_job_and_idle_afterwards(plugin: AmaranLight, desktop: FakeAmaranDesktop):
    plugin.start()
    assert wait_until(lambda: desktop.intensities == [100])

    pm = container.pluginmanager_service.pm
    assert "photobooth.plugins.amaran_light.amaran_light" in container.pluginmanager_service.list_plugins()
    pm.register(plugin, name="amaran_light_under_test")
    try:
        with patch.object(plugin, "set_brightness", wraps=plugin.set_brightness) as set_brightness:
            container.start()
            try:
                set_brightness.reset_mock()  # starting the container calls the start hook again
                container.processing_service.trigger_action(appconfig.actions.collage[0].id)
                container.processing_service.wait_until_job_finished()
                levels = [call.args[0] for call in set_brightness.call_args_list]
                assert levels[0] == 60
                assert levels[-1] == 10
                assert set(levels[:-1]) == {60}
                assert wait_until(lambda: desktop.intensities[-1] == 100)
                assert 600 in desktop.intensities
            finally:
                container.stop()
    finally:
        pm.unregister(name="amaran_light_under_test")
