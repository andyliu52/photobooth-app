import os
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient


def test_read_log_requires_auth(client: TestClient):
    response = client.get("/admin/debug/log/latest", headers={"Authorization": ""})
    assert response.status_code == 401


def test_read_log(client_authenticated: TestClient):
    response = client_authenticated.get("/admin/debug/log/latest")
    assert response.status_code == 200


def test_read_log_joins_files_oldest_first(client_authenticated: TestClient, tmp_path: Path):
    for name, content, mtime in (("photobooth_b.log", "older\n", 1000), ("photobooth_a.log", "newer\n", 2000), ("rclone.log", "other\n", 3000)):
        (tmp_path / name).write_text(content)
        os.utime(tmp_path / name, (mtime, mtime))

    with patch("photobooth.routers.api_admin.debug.LOG_PATH", str(tmp_path)):
        response = client_authenticated.get("/admin/debug/log/latest")

    assert response.text.splitlines() == ["older", "newer"]


def test_read_log_empty(client_authenticated: TestClient):
    with patch.object(Path, "glob", return_value=[]):
        response = client_authenticated.get("/admin/debug/log/latest")

        assert response.status_code == 404
        assert "detail" in response.json()


def test_read_log_err(client_authenticated: TestClient):
    with patch.object(Path, "read_text", side_effect=RuntimeError()):
        response = client_authenticated.get("/admin/debug/log/latest")

        assert response.status_code == 500
        assert "detail" in response.json()
