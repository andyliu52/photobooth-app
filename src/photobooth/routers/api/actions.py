import logging
from uuid import UUID

from fastapi import APIRouter, HTTPException

from ...container import container
from ...services.backgrounds import BackgroundNotFoundError, find_background
from ...services.config.action_ids import UnknownActionError
from ...services.config.config_id import ConfigId
from ...utils.exceptions import PaymentRequiredError, PrintSizeOffError, ProcessMachineOccupiedError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/actions", tags=["actions"])


@router.get("/{action_id}")
def api_trigger_model(action_id: ConfigId, background: str | None = None, replaces: UUID | None = None):
    try:
        container.processing_service.trigger_action(action_id, find_background(background) if background else None, replaces)

    except UnknownActionError as exc:
        raise HTTPException(status_code=404, detail="Unknown action ID") from exc
    except BackgroundNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Unknown background") from exc
    except PaymentRequiredError as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from exc
    except PrintSizeOffError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ProcessMachineOccupiedError as exc:
        # raised if processingservice not idle
        raise HTTPException(status_code=400, detail=f"only one capture at a time allowed: {exc}") from exc
    except Exception as exc:
        # other errors
        logger.critical(exc, exc_info=exc)
        raise HTTPException(status_code=500, detail=f"something went wrong, Exception: {exc}") from exc
