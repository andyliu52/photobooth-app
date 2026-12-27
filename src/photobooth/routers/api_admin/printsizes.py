import logging

from fastapi import APIRouter, HTTPException, status

from ...appconfig import appconfig
from ...container import container
from ...services.config.config_id import ConfigId
from ...services.printsizes import PrintSize, get_print_sizes

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/printsizes", tags=["admin", "printsizes"])


@router.get("")
def api_get_print_sizes() -> list[PrintSize]:
    return get_print_sizes()


@router.patch("")
def api_set_print_sizes(changes: dict[ConfigId, bool]) -> list[PrintSize]:
    """Switch print sizes on or off by enabling their buttons. Applies at once, the services keep running."""
    enabled = {size.id: size.enabled for size in get_print_sizes()}
    if unknown := changes.keys() - enabled.keys():
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown print size: {', '.join(sorted(unknown))}")
    if not any((enabled | changes).values()):
        raise HTTPException(status.HTTP_409_CONFLICT, "Keep at least one print size on, or guests have nothing to tap.")

    triggers = appconfig.triggers.model_dump(mode="json")
    for button in triggers["buttons"]:
        button["enabled"] = changes.get(button["action_id"], button["enabled"])
    container.config_service.validate_and_set_current_and_persist("app", {"triggers": triggers})
    logger.info(f"print sizes changed: {changes}")

    return get_print_sizes()
