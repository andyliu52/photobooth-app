from pydantic import BaseModel, ConfigDict, Field
from pydantic_settings import SettingsConfigDict

from ... import CONFIG_PATH
from ...services.config.baseconfig import BaseConfig
from ...services.config.enabled_if import enabled_if
from ...services.config.ui_labels import ui_labels


class Common(BaseModel):
    model_config = ConfigDict(json_schema_extra=enabled_if("enabled"))

    enabled: bool = Field(
        default=False,
        description="Upload new photos and collages to Cloudflare R2 and show their public link as QR code. "
        "The account and key are not entered here but in the file .photobooth/r2.env in the home folder of the user running the app. "
        "Photos taken before this was enabled are not uploaded. Deleting a photo in the gallery does not delete the uploaded copy.",
    )
    link_wait_time: int = Field(
        default=60,
        ge=0,
        le=120,
        description="Seconds to wait for a running upload before the photo is displayed without QR code. "
        "The QR code appears as soon as the upload is confirmed. If it takes longer, open the photo in the gallery again.",
    )


class R2UploadConfig(BaseConfig):
    model_config = SettingsConfigDict(
        title="Cloudflare R2 Upload Plugin Config",
        json_file=f"{CONFIG_PATH}plugin_r2upload.json",
        env_prefix="r2upload-",
        json_schema_extra=ui_labels("R2 Upload", common="Common"),
    )

    common: Common = Common()
