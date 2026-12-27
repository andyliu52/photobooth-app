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
        description="Dim an amaran light while the photobooth is idle and brighten it for captures. "
        "The amaran Desktop app needs to run with the light added to it.",
    )
    light_name: str = Field(
        default="100d S",
        description="Name of the light as shown in amaran Desktop. A part of the name is enough if it matches only one light. "
        "Other lights are not changed.",
    )
    idle_brightness: int = Field(
        default=10,
        ge=0,
        le=100,
        description="Brightness in percent while nobody uses the photobooth.",
    )
    turn_off_after: int = Field(
        default=60,
        ge=0,
        description="Turn the light off if the screen was not touched for this many seconds. The next touch turns it on again. "
        "It stays on during a job. 0 never turns it off. Mouse and keyboard count as touch. "
        "Touches are detected on Windows only, on other systems only jobs count.",
    )
    capture_brightness: int = Field(
        default=60,
        ge=0,
        le=100,
        description="Brightness in percent for captures. The light fades to it during the first countdown of a job and stays there "
        "until the job is finished.",
    )
    url: str = Field(
        default="ws://127.0.0.1:12345",
        title="URL",
        description="Address of the amaran Desktop app. The default is correct if it runs on the same computer.",
    )


class AmaranLightConfig(BaseConfig):
    model_config = SettingsConfigDict(
        title="Amaran Light Plugin Config",
        json_file=f"{CONFIG_PATH}plugin_amaranlight.json",
        env_prefix="amaranlight-",
        json_schema_extra=ui_labels("Amaran Light", common="Common"),
    )

    common: Common = Common()
