"""Account and key of the bucket.

They are not part of the plugin configuration, because the admin page receives that including its secrets, and the file manager of the
admin page can open every file in the data folder. So they are read from a file in the home folder of the user instead.
"""

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

SETTINGS_FILE = Path.home() / ".photobooth" / "r2.env"


class SettingsError(Exception):
    """The settings are incomplete or invalid. The message never contains a value."""


@dataclass(frozen=True)
class R2Settings:
    account_id: str = field(repr=False)
    bucket: str
    access_key_id: str = field(repr=False)
    secret_access_key: str = field(repr=False)
    photos_base_url: str

    @property
    def endpoint(self) -> str:
        return f"https://{self.account_id}.r2.cloudflarestorage.com"

    def public_url(self, object_name: str) -> str:
        return f"{self.photos_base_url}/{object_name}"


def load_settings(file: Path | None = None) -> R2Settings:
    """Environment variables take precedence over the file."""
    file = file or SETTINGS_FILE
    names = ("R2_ACCOUNT_ID", "R2_BUCKET", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "PHOTOS_BASE_URL")
    # utf-8-sig because editors on Windows may add a BOM. Don't interpolate, a key could contain a $.
    values = dotenv_values(file, encoding="utf-8-sig", interpolate=False) if file.is_file() else {}
    settings = {name: (os.environ.get(name) or values.get(name) or "").strip() for name in names}

    missing = [name for name, value in settings.items() if not value]
    if missing:
        raise SettingsError(f"{', '.join(missing)} missing, enter it in {file}")
    if not re.fullmatch(r"[0-9a-f]{32}", settings["R2_ACCOUNT_ID"]):
        raise SettingsError(f"R2_ACCOUNT_ID in {file} is invalid, it has 32 characters (0-9, a-f)")
    if not settings["PHOTOS_BASE_URL"].startswith("https://"):
        raise SettingsError(f"PHOTOS_BASE_URL in {file} is invalid, it starts with https://")

    return R2Settings(
        account_id=settings["R2_ACCOUNT_ID"],
        bucket=settings["R2_BUCKET"],
        access_key_id=settings["R2_ACCESS_KEY_ID"],
        secret_access_key=settings["R2_SECRET_ACCESS_KEY"],
        photos_base_url=settings["PHOTOS_BASE_URL"].rstrip("/"),
    )
