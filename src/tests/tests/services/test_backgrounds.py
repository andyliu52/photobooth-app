from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from photobooth.appconfig import appconfig
from photobooth.container import container
from photobooth.database.models import Mediaitem
from photobooth.services import backgrounds
from photobooth.services.backgrounds import BackgroundNotFoundError, find_background, list_backgrounds, with_background


@pytest.fixture(autouse=True)
def scenes(tmp_path: Path):
    Image.new("RGB", (300, 200), "blue").save(tmp_path / "Pool_Front.jpg")
    Image.new("RGB", (300, 200), "green").save(tmp_path / "farm.png")
    (tmp_path / "broken.jpg").write_text("no image")
    (tmp_path / "notes.txt").write_text("not a scene")
    with patch.object(backgrounds, "BACKGROUNDS_PATH", tmp_path):
        yield tmp_path


def test_list_and_find(scenes: Path):
    assert [file.name for file in list_backgrounds()] == ["broken.jpg", "farm.png", "Pool_Front.jpg"]
    assert find_background("farm.png") == scenes / "farm.png"
    for name in ("notes.txt", "../farm.png", "missing.jpg"):
        with pytest.raises(BackgroundNotFoundError):
            find_background(name)


def test_missing_folder(scenes: Path):
    with patch.object(backgrounds, "BACKGROUNDS_PATH", scenes / "missing"):
        assert list_backgrounds() == []


def test_with_background_does_not_change_the_configuration(scenes: Path):
    file = scenes / "farm.png"

    collage = appconfig.actions.collage[0]
    before = collage.model_dump()
    processing = with_background(collage, file).processing
    capture = processing.capture_processing(processing.merge_definition[0])
    assert capture.remove_background and capture.img_background_enable and not capture.fill_background_enable
    assert capture.img_background_file == file
    assert collage.model_dump() == before

    image = appconfig.actions.image[0]
    before = image.model_dump()
    assert with_background(image, file).processing.img_background_file == file
    assert image.model_dump() == before

    video = appconfig.actions.video[0]
    assert with_background(video, file) is video


def test_api_list(client: TestClient):
    result = client.get("/backgrounds").json()
    assert [entry["title"] for entry in result["backgrounds"]] == ["broken", "farm", "Pool Front"]
    assert result["mirror"] == appconfig.uisettings.livestream_mirror_effect
    assert appconfig.actions.collage[0].id in result["actions"]
    assert appconfig.actions.video[0].id not in result["actions"]

    with patch.object(appconfig.uisettings, "background_picker_enable", False):
        assert client.get("/backgrounds").json() == {"actions": [], "backgrounds": [], "mirror": False}


def test_api_thumbnail(client: TestClient):
    response = client.get("/backgrounds/farm.png/thumbnail")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    assert client.get("/backgrounds/missing.png/thumbnail").status_code == 404
    assert client.get("/backgrounds/broken.jpg/thumbnail").status_code == 406


def test_api_action_with_background(client: TestClient, scenes: Path):
    action_id = appconfig.actions.collage[0].id
    with patch.object(container.processing_service, "trigger_action") as mock:
        assert client.get(f"/actions/{action_id}").status_code == 200
        mock.assert_called_with(action_id, None, None)
        assert client.get(f"/actions/{action_id}?background=farm.png").status_code == 200
        mock.assert_called_with(action_id, scenes / "farm.png", None)
        mock.reset_mock()
        assert client.get(f"/actions/{action_id}?background=missing.png").status_code == 404
        mock.assert_not_called()


def _take(action_id: str) -> Mediaitem:
    container.processing_service.trigger_action(action_id)
    container.processing_service.wait_until_job_finished()
    return container.mediacollection_service.get_item_latest()


@pytest.fixture()
def no_countdown(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    for action in (appconfig.actions.image[0], appconfig.actions.collage[0]):
        monkeypatch.setattr(action.jobcontrol, "countdown_capture", 0)
    monkeypatch.setattr(appconfig.actions.collage[0].jobcontrol, "countdown_capture_second_following", 0)
    monkeypatch.setattr(appconfig.actions.collage[0].jobcontrol, "ask_approval_each_capture", False)


@pytest.mark.parametrize("kind", ["image", "collage"])
def test_change_background(client: TestClient, no_countdown, kind: str, scenes: Path):
    item = _take(getattr(appconfig.actions, kind)[0].id)
    prefix = "capture_" if kind == "collage" else ""
    count = container.mediacollection_service.count()
    before = item.processed.read_bytes()
    size = Image.open(item.processed).size

    assert client.post(f"/backgrounds/change/{item.id}?background=farm.png").status_code == 200
    changed = container.mediacollection_service.get_item(item.id)
    assert changed.revision == item.revision + 1
    assert changed.pipeline_config[f"{prefix}img_background_file"] == str(scenes / "farm.png")
    assert changed.processed.read_bytes() != before
    assert Image.open(changed.processed).size == size

    assert client.post(f"/backgrounds/change/{item.id}?background=").status_code == 200
    changed = container.mediacollection_service.get_item(item.id)
    assert not changed.pipeline_config[f"{prefix}remove_background"] and not changed.pipeline_config[f"{prefix}img_background_enable"]
    assert container.mediacollection_service.count() == count


def test_failed_change_keeps_photo(client: TestClient, no_countdown):
    item = _take(appconfig.actions.collage[0].id)
    before = item.processed.read_bytes()

    assert client.post(f"/backgrounds/change/{item.id}?background=missing.png").status_code == 404
    assert client.post(f"/backgrounds/change/{item.id}?background=broken.jpg").status_code == 500
    captures = [part.captured_original for part in container.mediacollection_service.get_items_relto_job(item.job_identifier)]
    next(file for file in captures if file).unlink()
    assert client.post(f"/backgrounds/change/{item.id}?background=farm.png").status_code == 409

    unchanged = container.mediacollection_service.get_item(item.id)
    assert unchanged.processed.read_bytes() == before
    assert unchanged.revision == item.revision


def test_change_background_of_unknown_photo_or_if_disabled(client: TestClient):
    assert client.post(f"/backgrounds/change/{uuid4()}?background=farm.png").status_code == 404
    with patch.object(appconfig.uisettings, "background_picker_enable", False):
        assert client.post(f"/backgrounds/change/{uuid4()}?background=farm.png").status_code == 403
