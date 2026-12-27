import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, get_args

from sqlalchemy import UUID, Boolean, Enum, ForeignKey, Integer, String, event
from sqlalchemy.dialects.sqlite import JSON
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.sql import func

from .types import DimensionTypes, MediaitemTypes, PathType, R2UploadStatus, UtcDateTime


class Base(DeclarativeBase):
    pass


class UsageStats(Base):
    __tablename__ = "usagestats"

    action_id: Mapped[str] = mapped_column(String(8), primary_key=True)
    action_type: Mapped[str] = mapped_column(String)
    count: Mapped[int] = mapped_column(Integer, default=0)
    last_used_at: Mapped[datetime] = mapped_column(UtcDateTime, server_default=func.now())


class ShareLimits(Base):
    __tablename__ = "sharelimits"

    action_id: Mapped[str] = mapped_column(String(8), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0)
    last_used_at: Mapped[datetime] = mapped_column(UtcDateTime, server_default=func.now())


class Mediaitem(Base):
    __tablename__ = "mediaitems"

    rowid: Mapped[int] = mapped_column(Integer, system=True)  # used to get last item (https://stackoverflow.com/a/78857439)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), default=uuid.uuid4, primary_key=True)
    media_type: Mapped[MediaitemTypes] = mapped_column(Enum(*get_args(MediaitemTypes)))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, server_default=func.now())

    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # used for cache invalidation/browser cache busting

    job_identifier: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), default=None)

    # the original as captured from camera. Defaults to false because phase2 items (collage, animations) to not have a captured original
    captured_original: Mapped[Path | None] = mapped_column(PathType, default=None)
    # processed full-dimension, filter pipeline applied
    processed: Mapped[Path] = mapped_column(PathType)

    pipeline_config: Mapped[dict[str, Any]] = mapped_column(JSON)  # json config of pipeline
    show_in_gallery: Mapped[bool] = mapped_column(Boolean, default=True)

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__}> ({self.processed.name})"


@event.listens_for(Mediaitem, "before_update")
def increment_revision(mapper, connection, target):
    target.revision = (target.revision or 0) + 1


class Cacheditem(Base):
    __tablename__ = "cacheditems"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)

    # following are the unique combination to identify if a cached obj is avail or no
    mediaitem_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("mediaitems.id"), index=True)
    dimension: Mapped[DimensionTypes] = mapped_column(Enum(*get_args(DimensionTypes)), index=True)
    processed: Mapped[bool] = mapped_column(Boolean, index=True)

    # revision is used to detect if the original mediaitem was updated (new filter applied, or something)
    # originally (before v9) we used updated_at/created_at but it has only 1s accuracy and can cause problems on fast systems
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    filepath: Mapped[Path] = mapped_column(PathType)

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__}> filepath: {self.filepath}, dimension: {self.dimension}"


class R2Upload(Base):
    """Public name of a photo in the R2 bucket, one per revision.

    Not linked to the mediaitem on purpose: the row stays if the photo is deleted locally, because the uploaded copy stays online.
    """

    __tablename__ = "r2uploads"

    mediaitem_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)

    # set before the first upload attempt, so retries and restarts use the same name.
    object_name: Mapped[str | None] = mapped_column(String, unique=True, default=None)
    status: Mapped[R2UploadStatus] = mapped_column(String, default="pending", index=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, server_default=func.now())
    # last time R2 confirmed that the object exists
    confirmed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, default=None)
    size: Mapped[int | None] = mapped_column(Integer, default=None)


class PaidOrder(Base):
    """What was bought with a receipt or a staff code, and how much of it is used."""

    __tablename__ = "paidorders"

    key: Mapped[str] = mapped_column(String, primary_key=True)  # receipt:<order id>, staff:<code>, override:<id> or test:<code>
    receipt: Mapped[str | None] = mapped_column(String, index=True, default=None)  # to open it again without internet

    standard: Mapped[int] = mapped_column(Integer, default=0)
    large: Mapped[int] = mapped_column(Integer, default=0)
    extra: Mapped[int] = mapped_column(Integer, default=0)  # additional prints of any size

    standard_printed: Mapped[int] = mapped_column(Integer, default=0)
    large_printed: Mapped[int] = mapped_column(Integer, default=0)
    extra_printed: Mapped[int] = mapped_column(Integer, default=0)
    standard_taken: Mapped[int] = mapped_column(Integer, default=0)
    large_taken: Mapped[int] = mapped_column(Integer, default=0)

    photos: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)  # id of the mediaitem: size, the newest is last
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, server_default=func.now())
    opened_at: Mapped[datetime | None] = mapped_column(UtcDateTime, index=True, default=None)


class StaffCode(Base):
    """One-time code for redos and for sales that cannot be checked with Square."""

    __tablename__ = "staffcodes"

    code: Mapped[str] = mapped_column(String(8), primary_key=True)
    kind: Mapped[str] = mapped_column(String)  # standard, large, print or test:<case>, which is reusable
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, server_default=func.now())
    used_at: Mapped[datetime | None] = mapped_column(UtcDateTime, default=None)
