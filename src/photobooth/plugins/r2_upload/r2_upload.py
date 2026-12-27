import logging
from pathlib import Path
from uuid import UUID

from ...database.models import Mediaitem
from ...models.genericstats import GenericStats, SubStats
from .. import hookimpl
from ..base_plugin import BasePlugin
from .config import R2UploadConfig
from .settings import R2Settings, SettingsError, load_settings
from .storage import R2Storage
from .uploader import Uploader

logger = logging.getLogger(__name__)

STOP_TIMEOUT = 5  # seconds, a running upload is not interrupted. It continues after the next start if necessary.


class R2Upload(BasePlugin[R2UploadConfig]):
    def __init__(self):
        super().__init__()
        self._config = R2UploadConfig()

        self._settings: R2Settings | None = None
        self._uploader: Uploader | None = None
        self._settings_error: str | None = None

    def __str__(self):
        return "Cloudflare R2 Upload"

    @hookimpl
    def start(self):
        self._settings_error = None

        if not self._config.common.enabled:
            logger.info("R2 upload plugin is disabled")
            return

        try:
            self._settings = load_settings()
        except SettingsError as exc:
            self._settings_error = str(exc)
            logger.error(f"photos are not uploaded to R2: {exc}")
            return

        self._uploader = Uploader(R2Storage(self._settings))
        self._uploader.start()

    @hookimpl
    def stop(self):
        if self._uploader:
            self._uploader.stop()
            self._uploader.join(timeout=STOP_TIMEOUT)
            self._uploader = None

    @hookimpl
    def collection_item_saved(self, mediaitem: Mediaitem):
        # animations and videos are not supported by the website, hidden items are only parts of a collage.
        if not self._uploader or not mediaitem.show_in_gallery or mediaitem.media_type not in ("image", "collage"):
            return

        try:
            self._uploader.submit(mediaitem.id, mediaitem.revision)
        except Exception as exc:
            # sharing must never break taking photos
            logger.error(f"could not queue photo {mediaitem.id} for upload: {type(exc).__name__}")

    @hookimpl
    def get_share_links(self, filepath_local: Path, identifier: UUID, revision: int) -> list[str]:
        uploader, settings = self._uploader, self._settings
        if not uploader or not settings:
            return []

        # The frontend asks for the links only once after a photo is displayed, so the answer has to wait for the upload.
        object_name = uploader.wait_for_name(identifier, revision, self._config.common.link_wait_time)
        return [settings.public_url(object_name)] if object_name else []

    @hookimpl
    def get_stats(self) -> GenericStats | None:
        if not self._config.common.enabled:
            return None

        stats = GenericStats(id="hook-plugin-r2upload", name="R2 Upload")
        if self._uploader:
            stats.stats.append(SubStats("Waiting for upload", self._uploader.count_pending()))
            stats.stats.append(SubStats("Last error", self._uploader.last_error))
        else:
            stats.stats.append(SubStats("Error", self._settings_error or "not started"))
        return stats
