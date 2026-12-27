import logging
import secrets
import time
from collections import deque
from datetime import UTC, datetime, timedelta
from threading import Condition, Event
from uuid import UUID

from sqlalchemy import func, literal_column, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from ...database.database import engine
from ...database.models import Mediaitem, R2Upload
from ...utils.stoppablethread import StoppableThread
from .photo import UnsupportedPhotoError, load_photo
from .storage import R2Storage, describe_error

logger = logging.getLogger(__name__)

RETRY_DELAY = 2.0  # seconds, doubled after each failed attempt
MAX_RETRY_DELAY = 60.0
CONFIRMATION_VALID = timedelta(minutes=10)  # afterwards check again that the photo is still online before showing its link
MAX_WAITING = 8  # requests waiting for an upload, each one blocks a thread of the web server

UploadKey = tuple[UUID, int]  # mediaitem id and revision


class UploadNotConfirmedError(Exception):
    """R2 accepted the upload but the object is missing or has a different size."""


class Uploader(StoppableThread):
    """Uploads the pending rows of the database one after another, newest first because its guest is waiting for the QR code."""

    def __init__(self, storage: R2Storage, retry_delay: float = RETRY_DELAY):
        super().__init__(name="R2Uploader", daemon=True)

        self._storage = storage
        self._retry_delay = retry_delay

        self._wakeup = Event()
        self._failures: dict[UploadKey, tuple[int, float]] = {}  # number of failed attempts and time of the next one
        self._changed = Condition()  # guards _waiting, notified if an upload has finished
        self._waiting: deque[object] = deque()

        self.last_error: str | None = None

    def stop(self):
        super().stop()
        self._wakeup.set()
        with self._changed:
            self._changed.notify_all()

    def submit(self, mediaitem_id: UUID, revision: int) -> None:
        with Session(engine) as session, session.begin():
            session.execute(insert(R2Upload).values(mediaitem_id=mediaitem_id, revision=revision, status="pending").on_conflict_do_nothing())
        self._wakeup.set()

    @staticmethod
    def count_pending() -> int:
        with Session(engine) as session:
            return session.scalar(select(func.count()).select_from(R2Upload).where(R2Upload.status == "pending")) or 0

    def wait_for_name(self, mediaitem_id: UUID, revision: int, timeout: float) -> str | None:
        """Name of the uploaded photo, None if it is not online or not confirmed within the timeout."""
        deadline = time.monotonic() + timeout
        me = object()

        with self._changed:
            self._waiting.append(me)
            if len(self._waiting) > MAX_WAITING:
                self._waiting.popleft()  # the guest has probably moved on
                self._changed.notify_all()

            try:
                # the row is read while holding the condition, so a notification cannot be missed
                while (row := self._get(mediaitem_id, revision)) and row.status == "pending":
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or self.stopped() or me not in self._waiting:
                        return None
                    self._changed.wait(remaining)
            finally:
                if me in self._waiting:
                    self._waiting.remove(me)

        if not row or row.status != "uploaded" or not row.object_name:
            return None

        return row.object_name if self._is_online(row) else None

    def _is_online(self, row: R2Upload) -> bool:
        if row.confirmed_at and datetime.now(UTC) - row.confirmed_at < CONFIRMATION_VALID:
            return True

        # may be deleted from the bucket meanwhile. It is not uploaded again, because this was probably intended.
        assert row.object_name
        try:
            if self._storage.get_size(row.object_name) != row.size:
                return False
        except Exception as exc:
            logger.warning(f"could not check if the photo is still online: {describe_error(exc)}")
            return False

        self._update(row, confirmed_at=datetime.now(UTC))
        return True

    def run(self):
        while not self.stopped():
            self._wakeup.clear()  # before reading the database, so nothing submitted later is missed
            try:
                delay = self._process_next()
            except Exception as exc:
                # must never end this thread, for example if the database is locked
                logger.error(f"error processing uploads: {type(exc).__name__}")
                delay = self._retry_delay

            if delay != 0:
                self._wakeup.wait(delay)

    def _process_next(self) -> float | None:
        """Returns the seconds until there is something to do again, None if nothing is pending."""
        with Session(engine) as session:
            # rowid is the order of insertion, created_at has a resolution of 1s only and a collage is stored right after its single photos.
            rows = session.scalars(select(R2Upload).where(R2Upload.status == "pending").order_by(literal_column("rowid").desc())).all()

        now = time.monotonic()
        next_attempts = []
        for row in rows:
            _, next_attempt = self._failures.get((row.mediaitem_id, row.revision), (0, now))
            if next_attempt <= now:
                self._process(row)
                return 0  # a newer photo might be available now
            next_attempts.append(next_attempt)

        return min(next_attempts) - now if next_attempts else None

    def _process(self, row: R2Upload) -> None:
        key = (row.mediaitem_id, row.revision)
        try:
            self._upload(row)
        except Exception as exc:
            attempt = self._failures.get(key, (0, 0.0))[0] + 1
            delay = min(self._retry_delay * 2 ** min(attempt - 1, 10), MAX_RETRY_DELAY)
            self._failures[key] = (attempt, time.monotonic() + delay)
            self.last_error = describe_error(exc)
            logger.warning(f"upload of photo {row.mediaitem_id} failed (attempt {attempt}), next attempt in {delay:.0f}s: {self.last_error}")
            return

        self._failures.pop(key, None)
        with self._changed:
            self._changed.notify_all()

    def _upload(self, row: R2Upload) -> None:
        with Session(engine) as session:
            item = session.get(Mediaitem, row.mediaitem_id)
        if not item or item.revision != row.revision:
            logger.info(f"photo {row.mediaitem_id} was edited or deleted before revision {row.revision} was uploaded")
            self._update(row, status="skipped")
            return

        try:
            photo = load_photo(item.processed)
        except (UnsupportedPhotoError, FileNotFoundError) as exc:
            logger.info(f"photo {row.mediaitem_id} is not uploaded: {exc}")
            self._update(row, status="skipped")
            return

        size = len(photo.data)
        remote_size = self._storage.get_size(row.object_name) if row.object_name else None

        # Names are cached publicly and must not be used for other content, so a file that changed since the last attempt gets a new one.
        if not row.object_name or not row.object_name.endswith(f".{photo.suffix}") or remote_size not in (None, size):
            self._update(row, object_name=f"{secrets.token_hex(16)}.{photo.suffix}")
            remote_size = None
        assert row.object_name

        if remote_size is None:
            self._storage.upload(row.object_name, photo)
            if self._storage.get_size(row.object_name) != size:
                raise UploadNotConfirmedError

        self._update(row, status="uploaded", size=size, confirmed_at=datetime.now(UTC))
        self.last_error = None
        logger.info(f"photo {row.mediaitem_id} uploaded")

    @staticmethod
    def _get(mediaitem_id: UUID, revision: int) -> R2Upload | None:
        with Session(engine) as session:
            return session.get(R2Upload, (mediaitem_id, revision))

    @staticmethod
    def _update(row: R2Upload, **values) -> None:
        with Session(engine) as session, session.begin():
            stored = session.get_one(R2Upload, (row.mediaitem_id, row.revision))
            for name, value in values.items():
                setattr(stored, name, value)
                setattr(row, name, value)
