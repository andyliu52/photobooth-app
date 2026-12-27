import os
from pathlib import Path

from fastapi.testclient import TestClient

from photobooth import USERDATA_PATH


def test_read_web_spa(client: TestClient):
    response = client.get("../")
    assert response.status_code == 200

    # ensure no cache on main page so frontent updates work fine
    assert "cache-control" in response.headers and "no-cache" == response.headers["cache-control"]


def test_read_web_sharepage(client: TestClient):
    response = client.get("../sharepage/")
    assert response.status_code == 200


def test_private_css_nonexisting_placeholder(client: TestClient):
    private_css_file = Path(USERDATA_PATH, "private.css")
    try:
        os.remove(private_css_file)
    except Exception:
        # ignore if file not exists
        pass

    assert not private_css_file.exists()

    response = client.get("../private.css")
    assert response.status_code == 200
    assert response.text.strip().startswith("/*")
    assert response.text.strip().endswith("*/")


def test_private_css(client: TestClient):
    TEST_STRING = "/*css-test-content*/"
    os.makedirs(USERDATA_PATH, exist_ok=True)
    with open(Path(USERDATA_PATH, "private.css"), "w") as private_css_file:
        private_css_file.write(TEST_STRING)
        private_css_file.flush()

    response = client.get("../private.css")
    assert Path(USERDATA_PATH, "private.css").exists()
    assert response.status_code == 200
    assert response.text.strip() == TEST_STRING


def test_index_loads_fullscreen_button(client: TestClient):
    response = client.get("../")
    assert response.status_code == 200
    assert response.text.count('src="/fullscreen-button.js"') == 1

    response = client.get("../fullscreen-button.js")
    assert response.status_code == 200
    assert "javascript" in response.headers["content-type"]


def test_index_loads_photo_buttons_before_background_picker(client: TestClient):
    response = client.get("../")
    assert response.text.count('src="/photo-buttons.js"') == 1
    assert response.text.index("/photo-buttons.js") < response.text.index("/background-picker.js")

    response = client.get("../photo-buttons.js")
    assert response.status_code == 200
    assert "javascript" in response.headers["content-type"]


def test_index_loads_payment_lock(client: TestClient):
    response = client.get("../")
    assert response.text.index("/background-picker.js") < response.text.index("/payment-lock.js")
    assert "javascript" in client.get("../payment-lock.js").headers["content-type"]
    assert "html" in client.get("../staff-codes").headers["content-type"]


def test_index_loads_background_picker(client: TestClient):
    response = client.get("../")
    assert response.text.count('src="/background-picker.js"') == 1

    response = client.get("../background-picker.js")
    assert response.status_code == 200
    assert "javascript" in response.headers["content-type"]


def test_index_loads_print_sizes_last(client: TestClient):
    response = client.get("../")
    assert response.text.count('src="/print-sizes.js"') == 1
    assert response.text.index("/background-picker.js") < response.text.index("/print-sizes.js")

    response = client.get("../print-sizes.js")
    assert response.status_code == 200
    assert "javascript" in response.headers["content-type"]
