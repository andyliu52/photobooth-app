"""The bucket is simulated on HTTP level, so the real client is used including its signed requests and its logging."""

import logging
import re
import threading
import time
from collections.abc import Generator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine, delete, inspect, select
from sqlalchemy.orm import Session

from photobooth.appconfig import appconfig
from photobooth.container import container
from photobooth.database.database import engine
from photobooth.database.models import Mediaitem, R2Upload
from photobooth.plugins import pm as pluggy_pm
from photobooth.plugins.r2_upload import r2_upload as plugin_module
from photobooth.plugins.r2_upload import uploader as uploader_module
from photobooth.plugins.r2_upload.photo import UnsupportedPhotoError, load_photo
from photobooth.plugins.r2_upload.r2_upload import R2Upload as R2UploadPlugin
from photobooth.plugins.r2_upload.settings import R2Settings, SettingsError, load_settings
from photobooth.services.collection import MediacollectionService
from tests.tests.util import dummy_animation, dummy_mediaitem, wait_until

ACCOUNT_ID = "0123456789abcdef0123456789abcdef"
KEY_ID = "testkeyid-do-not-log"
SECRET = "testsecret-do-not-log"
BASE_URL = "https://photos.example.com"
VALID_NAME = re.compile(r"^[0-9a-f]{32}\.(jpg|png|webp)$")  # rule of the website


@dataclass
class FakeR2:
    objects: dict[str, tuple[bytes, str]] = field(default_factory=dict)
    requests: list[tuple[str, str]] = field(default_factory=list)
    fail_put: bool = False
    fail_head: bool = False
    lose_uploads: bool = False
    put_gate: threading.Event = field(default_factory=threading.Event)
    endpoint: str = ""

    def puts(self) -> list[str]:
        return [name for method, name in self.requests if method == "PUT"]


@pytest.fixture
def r2() -> Generator[FakeR2, None, None]:
    fake = FakeR2()
    fake.put_gate.set()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            pass

        def _answer(self, status: int, size: int = 0):
            self.send_response(status)
            self.send_header("Content-Length", str(size))
            self.end_headers()

        def _name(self) -> str:
            bucket, name = self.path.lstrip("/").split("?")[0].split("/", 1)
            assert bucket == "photobooth-photos"
            fake.requests.append((self.command, name))
            return name

        def do_PUT(self):
            name = self._name()
            body = self.rfile.read(int(self.headers["Content-Length"]))
            fake.put_gate.wait(10)
            if fake.fail_put:
                return self._answer(500)
            if self.headers["If-None-Match"] == "*" and name in fake.objects:
                return self._answer(412)
            if not fake.lose_uploads:
                fake.objects[name] = (body, self.headers["Content-Type"])
            self._answer(200)

        def do_HEAD(self):
            name = self._name()
            if fake.fail_head:
                return self._answer(500)
            if name not in fake.objects:
                return self._answer(404)
            self._answer(200, len(fake.objects[name][0]))

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    fake.endpoint = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield fake
    fake.put_gate.set()
    server.shutdown()
    server.server_close()


@pytest.fixture
def plugin(r2: FakeR2, monkeypatch: pytest.MonkeyPatch) -> Generator[R2UploadPlugin, None, None]:
    """The plugin instance registered in the app, so uploads are triggered by the collection."""
    instance = pluggy_pm.get_plugin("photobooth.plugins.r2_upload.r2_upload")
    assert isinstance(instance, R2UploadPlugin)

    monkeypatch.setattr(R2Settings, "endpoint", property(lambda self: r2.endpoint))
    monkeypatch.setattr(plugin_module, "load_settings", lambda: R2Settings(ACCOUNT_ID, "photobooth-photos", KEY_ID, SECRET, BASE_URL))
    monkeypatch.setattr(uploader_module, "RETRY_DELAY", 0.05)
    monkeypatch.setattr(uploader_module.Uploader.__init__, "__defaults__", (0.05,))
    monkeypatch.setattr(instance._config.common, "enabled", True)
    monkeypatch.setattr(instance._config.common, "link_wait_time", 5)
    _clear_rows()

    instance.start()
    yield instance
    r2.put_gate.set()
    instance.stop()
    _clear_rows()


@pytest.fixture
def cs() -> MediacollectionService:
    return MediacollectionService()


def _clear_rows():
    with Session(engine) as session, session.begin():
        session.execute(delete(R2Upload))


def _row(item: Mediaitem, revision: int | None = None) -> R2Upload | None:
    with Session(engine) as session:
        return session.get(R2Upload, (item.id, item.revision if revision is None else revision))


def _status(item: Mediaitem, revision: int | None = None) -> str | None:
    row = _row(item, revision)
    return row.status if row else None


def _links(plugin: R2UploadPlugin, item: Mediaitem) -> list[str]:
    return plugin.get_share_links(item.processed, item.id, item.revision)


def _item(format: str = "JPEG", suffix: str = ".jpg") -> Mediaitem:
    item = dummy_mediaitem()
    item.processed = item.processed.with_name(f"{uuid4().hex}{suffix}")
    Image.new("RGB", (60, 40), "red").save(item.processed, format)
    return item


@pytest.mark.parametrize(
    ("format", "local_suffix", "suffix", "content_type"),
    [
        ("JPEG", ".jpg", "jpg", "image/jpeg"),
        ("JPEG", ".jpeg", "jpg", "image/jpeg"),
        ("PNG", ".png", "png", "image/png"),
        ("WEBP", ".webp", "webp", "image/webp"),
    ],
)
def test_name_and_content_type(plugin, r2, cs, format, local_suffix, suffix, content_type):
    item = _item(format, local_suffix)
    cs.add_item(item)

    links = _links(plugin, item)

    assert len(links) == 1
    name = links[0].removeprefix(f"{BASE_URL}/")
    assert VALID_NAME.match(name) and name.endswith(f".{suffix}")
    assert name.split(".")[0] not in (item.id.hex, item.processed.stem)
    assert r2.objects == {name: (item.processed.read_bytes(), content_type)}  # the finished photo, not the original


def test_retry_after_failure_uses_same_name(plugin, r2, cs):
    r2.fail_put = True
    item = _item()
    cs.add_item(item)
    assert wait_until(lambda: len(r2.puts()) >= 3)
    row = _row(item)
    assert row and row.status == "pending"

    r2.fail_put = False

    assert _links(plugin, item) == [f"{BASE_URL}/{row.object_name}"]
    assert set(r2.puts()) == {row.object_name}


def test_restart_continues_with_same_name(plugin, r2, cs):
    r2.fail_put = True
    item = _item()
    cs.add_item(item)
    assert wait_until(lambda: len(r2.puts()) >= 1)
    plugin.stop()
    row = _row(item)
    assert row

    r2.fail_put = False
    plugin.start()

    assert _links(plugin, item) == [f"{BASE_URL}/{row.object_name}"]


def test_upload_is_not_repeated_if_only_confirmation_failed(plugin, r2, cs):
    r2.fail_head = True
    item = _item()
    cs.add_item(item)
    assert wait_until(lambda: r2.requests.count(("HEAD", (r2.puts() or [""])[0])) >= 2)
    assert _status(item) == "pending"

    r2.fail_head = False

    assert len(_links(plugin, item)) == 1
    assert len(r2.puts()) == 1


def test_existing_object_is_never_overwritten(plugin, r2, cs):
    r2.fail_put = True
    item = _item()
    cs.add_item(item)
    assert wait_until(lambda: len(r2.puts()) >= 1)
    first_name = r2.puts()[0]
    r2.objects[first_name] = (b"other content", "image/jpeg")
    r2.fail_put = False

    links = _links(plugin, item)

    assert len(links) == 1 and first_name not in links[0]
    assert r2.objects[first_name][0] == b"other content"


def test_new_revision_gets_new_name(plugin, r2, cs):
    item = _item()
    cs.add_item(item)
    first = _links(plugin, item)
    first_revision = item.revision
    first_content = item.processed.read_bytes()

    Image.new("RGB", (60, 40), "blue").save(item.processed)
    item.pipeline_config = {"image_filter": "changed"}
    cs.update_item(item)
    second = _links(plugin, item)

    assert item.revision == first_revision + 1
    assert len(first) == len(second) == 1 and first != second
    assert r2.objects[first[0].rsplit("/", 1)[1]][0] == first_content
    assert r2.objects[second[0].rsplit("/", 1)[1]][0] == item.processed.read_bytes()


def test_outdated_revision_is_skipped(plugin, r2, cs):
    r2.fail_put = True
    item = _item()
    cs.add_item(item)
    assert wait_until(lambda: len(r2.puts()) >= 1)
    revision = item.revision
    item.pipeline_config = {"image_filter": "changed"}
    cs.update_item(item)
    r2.fail_put = False

    assert len(_links(plugin, item)) == 1
    assert wait_until(lambda: _status(item, revision) == "skipped")
    assert len(r2.objects) == 1


def test_no_link_before_confirmation(plugin, r2, cs):
    r2.put_gate.clear()
    item = _item()
    cs.add_item(item)
    plugin._config.common.link_wait_time = 0
    assert wait_until(lambda: len(r2.puts()) == 1)
    assert _links(plugin, item) == []

    # a request that was already waiting is answered once the upload is confirmed
    plugin._config.common.link_wait_time = 5
    result: list[list[str]] = []
    thread = threading.Thread(target=lambda: result.append(_links(plugin, item)))
    thread.start()
    time.sleep(0.2)
    assert result == []
    r2.put_gate.set()
    thread.join(5)
    assert len(result[0]) == 1


def test_no_link_if_object_is_missing_after_upload(plugin, r2, cs):
    r2.lose_uploads = True
    plugin._config.common.link_wait_time = 0
    item = _item()
    cs.add_item(item)

    assert wait_until(lambda: len(r2.puts()) >= 2)
    assert _links(plugin, item) == []


def test_no_link_and_no_new_upload_after_photo_was_removed_from_bucket(plugin, r2, cs, monkeypatch):
    item = _item()
    cs.add_item(item)
    assert len(_links(plugin, item)) == 1
    monkeypatch.setattr(uploader_module, "CONFIRMATION_VALID", uploader_module.timedelta(0))
    assert len(_links(plugin, item)) == 1

    r2.objects.clear()

    assert _links(plugin, item) == []
    assert len(r2.puts()) == 1


def test_too_many_waiting_requests_release_the_oldest(plugin, r2, cs):
    r2.put_gate.clear()
    item = _item()
    cs.add_item(item)
    results: list[list[str]] = []
    threads = [threading.Thread(target=lambda: results.append(_links(plugin, item))) for _ in range(uploader_module.MAX_WAITING + 1)]
    for thread in threads:
        thread.start()

    assert wait_until(lambda: len(results) == 1)
    assert results == [[]]

    r2.put_gate.set()
    for thread in threads:
        thread.join(5)
    assert all(len(links) == 1 for links in results[1:])


def test_saving_does_not_wait_for_r2(plugin, r2, cs):
    r2.put_gate.clear()

    start = time.monotonic()
    for _ in range(3):
        cs.add_item(_item())

    assert time.monotonic() - start < 2
    assert r2.objects == {}


def test_newest_photo_is_uploaded_first(plugin, r2, cs):
    r2.put_gate.clear()
    first, second, newest = _item(), _item(), _item()
    cs.add_item(first)
    assert wait_until(lambda: len(r2.puts()) == 1)
    cs.add_item(second)
    cs.add_item(newest)

    r2.put_gate.set()
    links = [_links(plugin, item)[0].rsplit("/", 1)[1] for item in (first, newest, second)]

    assert r2.puts() == links


def test_error_in_plugin_does_not_break_saving(plugin, cs, monkeypatch):
    def fail(*_):
        raise RuntimeError

    monkeypatch.setattr(plugin._uploader, "submit", fail)
    item = _item()
    cs.add_item(item)
    assert cs.get_item(item.id)


def test_hidden_animations_and_existing_photos_are_not_uploaded(plugin, r2, cs):
    plugin.stop()
    existing = _item()
    cs.add_item(existing)
    plugin.start()

    hidden = _item()
    hidden.show_in_gallery = False
    animation = _item()
    animation.media_type = "animation"
    for item in (hidden, animation):
        cs.add_item(item)

    for item in (existing, hidden, animation):
        assert _links(plugin, item) == []
        assert _row(item) is None
    assert r2.requests == []


def test_local_delete_keeps_uploaded_photo_and_its_name(plugin, r2, cs):
    item = _item()
    cs.add_item(item)
    assert len(_links(plugin, item)) == 1

    cs.delete_item(item)

    assert len(r2.objects) == 1
    assert _status(item) == "uploaded"
    assert {method for method, _ in r2.requests} == {"PUT", "HEAD"}


def test_share_api(plugin, r2, client: TestClient):
    appconfig.share.check_link_connection = False
    item = _item()
    container.mediacollection_service.add_item(item)

    response = client.get(f"/share/download/{item.id}")

    assert response.status_code == 200
    assert len(response.json()) == 1
    assert VALID_NAME.match(response.json()[0].removeprefix(f"{BASE_URL}/"))


def test_no_credentials_in_logs_and_api(plugin, r2, cs, client_authenticated: TestClient, caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    r2.fail_put = True
    item = _item()
    cs.add_item(item)
    assert wait_until(lambda: len(r2.puts()) >= 2)
    r2.fail_put = False
    assert len(_links(plugin, item)) == 1

    # the real address, it cannot be reached because of the closed port of the proxy
    plugin.stop()
    monkeypatch.setattr(R2Settings, "endpoint", property(lambda self: f"https://{self.account_id}.r2.cloudflarestorage.com"))
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("NO_PROXY", "")
    monkeypatch.setenv("no_proxy", "")
    plugin.start()
    offline_item = _item()
    cs.add_item(offline_item)
    assert wait_until(lambda: plugin._uploader.last_error is not None, timeout=5)

    configurable = "photobooth.plugins.r2_upload.r2_upload"
    responses = [
        client_authenticated.get(path)
        for path in (
            f"/admin/config/{configurable}",
            f"/admin/config/{configurable}/schema",
            "/admin/config/list",
            "/config",
            f"/mediacollection/{item.id}",
        )
    ]
    assert all(response.status_code == 200 for response in responses)

    output = caplog.text + "".join(response.text for response in responses) + repr(plugin.get_stats()) + repr(plugin._settings)
    assert "upload of photo" in output
    for secret in (KEY_ID, SECRET, ACCOUNT_ID, "Signature="):
        assert secret not in output


def test_not_started_without_settings(plugin, r2, cs, monkeypatch, tmp_path):
    plugin.stop()
    monkeypatch.setattr(plugin_module, "load_settings", lambda: load_settings(tmp_path / "missing.env"))
    plugin.start()

    item = _item()
    cs.add_item(item)

    assert _links(plugin, item) == []
    assert "R2_ACCOUNT_ID" in repr(plugin.get_stats())


def test_load_settings(tmp_path: Path):
    file = tmp_path / "r2.env"
    lines = [
        f"R2_ACCOUNT_ID={ACCOUNT_ID}",
        "R2_BUCKET=photobooth-photos",
        f"R2_ACCESS_KEY_ID={KEY_ID}",
        f"R2_SECRET_ACCESS_KEY={SECRET}",
        f"PHOTOS_BASE_URL={BASE_URL}/",
    ]
    file.write_text("\n".join(lines), encoding="utf-8-sig")  # with BOM as written by some Windows editors
    settings = load_settings(file)
    assert settings == R2Settings(ACCOUNT_ID, "photobooth-photos", KEY_ID, SECRET, BASE_URL)
    assert settings.endpoint == f"https://{ACCOUNT_ID}.r2.cloudflarestorage.com"
    assert settings.public_url("a.jpg") == f"{BASE_URL}/a.jpg"

    file.write_text("\n".join(lines[:-2]))
    with pytest.raises(SettingsError, match="R2_SECRET_ACCESS_KEY, PHOTOS_BASE_URL missing") as exc:
        load_settings(file)
    assert KEY_ID not in str(exc.value)


def test_large_photo_is_reduced(tmp_path: Path):
    file = tmp_path / "large.png"
    noise = np.random.default_rng(0).integers(0, 255, (600, 800, 3), dtype=np.uint8)
    Image.fromarray(noise).save(file)
    original = file.read_bytes()

    photo = load_photo(file, max_size=200_000)

    assert len(photo.data) < 200_000
    assert (photo.suffix, photo.content_type) == ("jpg", "image/jpeg")
    assert file.read_bytes() == original


def test_unsupported_and_incomplete_files(tmp_path: Path):
    for name in ("animation.gif", "animation.webp"):
        dummy_animation(tmp_path / name, size=(60, 40), num_frames=2)
        with pytest.raises(UnsupportedPhotoError):
            load_photo(tmp_path / name)

    file = tmp_path / "incomplete.jpg"
    Image.new("RGB", (600, 400)).save(file)
    file.write_bytes(file.read_bytes()[:-500])
    with pytest.raises(OSError):
        load_photo(file)


def test_migration_of_existing_database(tmp_path: Path):
    from alembic import command
    from alembic.config import Config

    import photobooth.database.database as database

    alembic = Path(database.__file__).parent / "alembic"
    url = f"sqlite:///{(tmp_path / 'test.sqlite').as_posix()}"
    config = Config(alembic / "alembic.ini")
    config.set_main_option("sqlalchemy.url", url)
    config.set_main_option("script_location", str(alembic))

    command.upgrade(config, "a832b2cdf290")
    command.upgrade(config, "head")

    migrated = create_engine(url)
    columns = {column["name"] for column in inspect(migrated).get_columns("r2uploads")}
    assert columns == set(R2Upload.__table__.columns.keys())
    with Session(migrated) as session:
        assert session.scalars(select(R2Upload)).all() == []
    migrated.dispose()

    command.downgrade(config, "a832b2cdf290")
