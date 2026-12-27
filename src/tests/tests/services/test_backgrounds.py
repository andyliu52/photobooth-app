from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from photobooth.appconfig import appconfig
from photobooth.container import container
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
