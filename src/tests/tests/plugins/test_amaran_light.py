import json
import sys
import threading
import time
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
from photobooth.plugins.amaran_light.user_input import elapsed_seconds, seconds_since_user_input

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
    light._config.common.turn_off_after = 0
    light._config.common.url = desktop.url
    yield light
    light.stop()


def test_disabled_does_not_connect(plugin: AmaranLight, desktop: FakeAmaranDesktop):
    plugin._config.common.enabled = False
    plugin.start()

    assert not plugin.is_started()
    plugin._start_job(countdown=0)  # ignored without error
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
    plugin._start_job(countdown=0)

    assert wait_until(lambda: desktop.intensities == [100, 600])
    assert len(desktop._connections) == 1


def test_reconnects_and_applies_latest_brightness(plugin: AmaranLight, desktop: FakeAmaranDesktop):
    plugin.start()
    assert wait_until(lambda: desktop.intensities == [100])

    desktop.close()
    assert wait_until(lambda: not plugin.is_running())
    plugin._start_job(countdown=0)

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
        with patch.object(plugin, "_start_job", wraps=plugin._start_job) as start_job:
            container.start()
            try:
                container.processing_service.trigger_action(appconfig.actions.collage[0].id)
                container.processing_service.wait_until_job_finished()
                start_job.assert_called_once()  # by the first countdown only
                assert wait_until(lambda: desktop.intensities[-1] == 100)
                assert 600 in desktop.intensities
            finally:
                container.stop()
    finally:
        pm.unregister(name="amaran_light_under_test")


@pytest.fixture()
def since_touch(monkeypatch: pytest.MonkeyPatch) -> dict[str, float | None]:
    state: dict[str, float | None] = {"seconds": 0}
    monkeypatch.setattr(amaran_light_module, "seconds_since_user_input", lambda: state["seconds"])
    return state


def _unused_since(plugin: AmaranLight, seconds: float):
    plugin._last_job_activity = time.monotonic() - seconds


def test_turns_off_without_touch_and_on_with_next_touch(plugin: AmaranLight, desktop: FakeAmaranDesktop, since_touch: dict[str, float | None]):
    plugin._config.common.turn_off_after = 60
    plugin.start()
    _unused_since(plugin, 1000)
    assert wait_until(lambda: desktop.intensities == [100])

    since_touch["seconds"] = 59
    time.sleep(0.3)
    assert desktop.sleep is False

    since_touch["seconds"] = 60
    assert wait_until(lambda: desktop.sleep)
    time.sleep(0.3)
    assert [action for action, _, _ in desktop.commands] == ["set_intensity", "set_sleep"]  # sent once only

    since_touch["seconds"] = 0
    assert wait_until(lambda: desktop.intensities == [100, 100])
    assert desktop.sleep is False


def test_stays_on_during_job_and_for_the_full_time_afterwards(plugin: AmaranLight, desktop: FakeAmaranDesktop, since_touch: dict[str, float | None]):
    since_touch["seconds"] = 1000
    plugin._config.common.turn_off_after = 60
    plugin.start()
    plugin._start_job(countdown=0)
    _unused_since(plugin, 1000)
    assert wait_until(lambda: 600 in desktop.intensities)
    time.sleep(0.3)
    assert desktop.sleep is False

    plugin._end_job()
    assert wait_until(lambda: desktop.intensities[-1] == 100)
    time.sleep(0.3)
    assert desktop.sleep is False

    _unused_since(plugin, 60)
    assert wait_until(lambda: desktop.sleep)


def test_job_turns_light_on_if_touches_are_unknown(plugin: AmaranLight, desktop: FakeAmaranDesktop, since_touch: dict[str, float | None]):
    since_touch["seconds"] = None
    plugin._config.common.turn_off_after = 60
    plugin.start()
    _unused_since(plugin, 60)
    assert wait_until(lambda: desktop.sleep)

    plugin._start_job(countdown=0)
    assert wait_until(lambda: desktop.intensities[-1:] == [600])
    assert desktop.sleep is False


def test_elapsed_seconds():
    assert elapsed_seconds(5000, 2000) == 3
    assert elapsed_seconds(1000, 0xFFFFFFFF - 999) == 2  # the counter restarted in the meantime
    assert elapsed_seconds(5000, 5010) == 0  # input is newer than the current time


def test_seconds_since_user_input():
    seconds = seconds_since_user_input()

    if sys.platform == "win32":
        assert seconds is None or seconds >= 0
    else:
        assert seconds is None


def test_fades_up_during_countdown(plugin: AmaranLight, desktop: FakeAmaranDesktop):
    plugin.start()
    assert wait_until(lambda: desktop.intensities == [100])

    plugin.sm_countdown_started(duration=1.5)
    time.sleep(0.5)
    assert 200 < desktop.intensities[-1] < 500  # halfway

    time.sleep(0.7)
    assert desktop.intensities[-1] == 600  # before the countdown ends
    steps = desktop.intensities
    assert steps == sorted(steps)
    assert len(steps) > 10

    plugin.sm_countdown_started(duration=1.5)  # next capture of the same job
    time.sleep(0.3)
    assert desktop.intensities == steps

    plugin._end_job()
    assert wait_until(lambda: desktop.intensities[-1] == 100)


def test_short_countdown_does_not_fade(plugin: AmaranLight, desktop: FakeAmaranDesktop):
    plugin.start()
    assert wait_until(lambda: desktop.intensities == [100])

    plugin.sm_countdown_started(duration=0.3)

    assert wait_until(lambda: len(desktop.intensities) == 2)
    assert desktop.intensities == [100, 600]


def test_repeats_off_until_used_again(
    plugin: AmaranLight, desktop: FakeAmaranDesktop, since_touch: dict[str, float | None], monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(amaran_light_module, "REPEAT_OFF_INTERVAL", 0.3)
    since_touch["seconds"] = 1000
    plugin._config.common.turn_off_after = 60
    plugin.start()
    _unused_since(plugin, 1000)

    def off_commands() -> int:
        return sum(args == {"sleep": True} for action, _, args in desktop.commands if action == "set_sleep")

    assert wait_until(lambda: off_commands() >= 3)

    since_touch["seconds"] = 0
    assert wait_until(lambda: desktop.intensities[-1:] == [100])
    count, brightness_commands = off_commands(), len(desktop.intensities)
    time.sleep(0.7)
    assert off_commands() == count
    assert len(desktop.intensities) == brightness_commands  # only off is repeated
