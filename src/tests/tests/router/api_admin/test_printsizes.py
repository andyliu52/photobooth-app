import json
from collections.abc import Generator
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from photobooth.appconfig import AppConfig, appconfig
from photobooth.container import container
from photobooth.scripts.windows.add_print_layouts import add_print_layouts
from photobooth.utils.exceptions import PrintSizeOffError

API = "/admin/printsizes"


@pytest.fixture
def booth(client_authenticated: TestClient) -> Generator[TestClient, None, None]:
    config = add_print_layouts(json.loads(AppConfig().model_dump_json()), "python", "dnp_print.py")
    container.config_service.validate_and_set_current_and_persist("app", {key: config[key] for key in ("actions", "triggers", "share")})
    yield client_authenticated
    container.config_service.reset("app")


def get_enabled(booth: TestClient):
    return {size["id"]: size["enabled"] for size in booth.get(API).json()}


def test_needs_login(booth: TestClient):
    booth.headers.pop("Authorization")
    assert booth.get(API).status_code == 401
    assert booth.patch(API, json={"Photo6x8": False}).status_code == 401


def test_switch_changes_only_the_button(booth: TestClient):
    before = appconfig.model_dump(mode="json")
    assert get_enabled(booth) == {"Photo4x6": True, "Strip2x6": True, "Photo6x8": True}

    response = booth.patch(API, json={"Photo6x8": False})

    assert response.status_code == 200
    assert response.json()[2] == {"id": "Photo6x8", "title": "6x8 Photo", "enabled": False}
    before["triggers"]["buttons"][2]["enabled"] = False
    assert appconfig.model_dump(mode="json") == before
    assert AppConfig().model_dump(mode="json") == before  # persisted
    assert booth.get("/config").json()["triggers"]["buttons"][2]["enabled"] is False  # what the start screen reads


def test_change_in_trigger_settings_shows_up(booth: TestClient):
    triggers = appconfig.triggers.model_dump(mode="json")
    triggers["buttons"][0]["enabled"] = False
    container.config_service.validate_and_set_current_and_persist("app", {"triggers": triggers})
    assert get_enabled(booth)["Photo4x6"] is False


def test_last_size_stays_on(booth: TestClient):
    assert booth.patch(API, json={"Photo4x6": False, "Strip2x6": False}).status_code == 200
    response = booth.patch(API, json={"Photo6x8": False})
    assert response.status_code == 409
    assert get_enabled(booth) == {"Photo4x6": False, "Strip2x6": False, "Photo6x8": True}


def test_unknown_size(booth: TestClient):
    assert booth.patch(API, json={"Collage1": False}).status_code == 404


def test_size_off_cannot_be_taken(booth: TestClient):
    booth.patch(API, json={"Photo6x8": False})

    response = booth.get("/actions/Photo6x8")
    assert response.status_code == 409
    assert response.json()["detail"] == "6x8 Photo is switched off right now."
    with pytest.raises(PrintSizeOffError):  # also not by keyboard or GPIO
        container.processing_service.trigger_action("Photo6x8")
    assert not container.processing_service.is_occupied()


@pytest.mark.parametrize(("size", "status"), [((2436, 1844), 409), ((1844, 1240), 200), ((620, 1844), 200)])
def test_photo_of_size_off_is_not_printed(booth: TestClient, tmp_path: Path, size: tuple[int, int], status: int):
    booth.patch(API, json={"Photo6x8": False})
    item = container.mediacollection_service.get_item_latest()
    item.processed = tmp_path / "photo.jpg"
    Image.new("RGB", size).save(item.processed)

    with (
        patch.object(container.mediacollection_service, "get_item", return_value=item),
        patch("photobooth.services.share.subprocess.run") as run,
        patch.object(container.share_service, "record_successful_share", return_value=1) as count,
    ):
        assert booth.post(f"/share/actions/{item.id}/Print001").status_code == status
    assert run.called == count.called == (status == 200)


def test_other_share_actions_ignore_sizes(booth: TestClient, tmp_path: Path):
    booth.patch(API, json={"Photo4x6": False})
    item = container.mediacollection_service.get_item_latest()
    item.processed = tmp_path / "photo.jpg"
    Image.new("RGB", (1844, 1240)).save(item.processed)
    with patch.object(container.mediacollection_service, "get_item", return_value=item), patch("photobooth.services.share.subprocess.run") as run:
        assert booth.post(f"/share/actions/{item.id}/Mail0001").status_code == 200
    run.assert_called_once()


def test_booth_without_print_layouts_is_not_restricted(client_authenticated: TestClient):
    assert client_authenticated.get(API).json() == []
