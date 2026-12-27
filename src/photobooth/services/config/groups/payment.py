from pydantic import BaseModel, ConfigDict, Field

from ..config_id import ConfigId
from ..enabled_if import enabled_if


class GroupPayment(BaseModel):
    """Lock the booth until a paid session is unlocked with a receipt number or a staff code."""

    model_config = ConfigDict(
        title="Paid Sessions",
        json_schema_extra=enabled_if(enabled=("lock_timeout", "retakes", "large_action_id")),
    )

    enabled: bool = Field(
        title="Lock the Booth",
        default=False,
        description="Guests can only take and print photos after they enter the number of a paid receipt or a staff code. Create staff codes on the page /staff-codes.",
    )

    lock_timeout: int = Field(
        title="Lock After (s)",
        default=180,
        ge=60,
        le=1800,
        description="Seconds without a touch until the booth locks again.",
    )

    retakes: int = Field(
        default=2,
        ge=0,
        le=20,
        description="How often guests can take a photo again before they print it.",
    )

    large_action_id: ConfigId = Field(
        title="Large Photo Action",
        default="Photo6x8",
        description="ID of the action that needs a large photo session. All other actions need a normal photo session.",
    )
