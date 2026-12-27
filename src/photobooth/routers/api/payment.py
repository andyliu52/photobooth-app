from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from ...services.config.config_id import ConfigId
from ...services.payment import UnlockError, payment_service
from ...utils.exceptions import PaymentRequiredError

router = APIRouter(prefix="/payment", tags=["payment"])


class UnlockRequest(BaseModel):
    code: str = Field(max_length=32)


@router.get("/status")
def api_get_status():
    return payment_service.status()


@router.get("/check/{action_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_check_capture(action_id: ConfigId):
    """Tells before the countdown if a photo is not included."""
    try:
        payment_service.check_capture(action_id)
    except PaymentRequiredError as exc:
        raise HTTPException(status_code=status.HTTP_402_PAYMENT_REQUIRED, detail=str(exc)) from exc


@router.post("/unlock")
def api_unlock(request: UnlockRequest):
    try:
        payment_service.unlock(request.code)
    except UnlockError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return payment_service.status()


@router.post("/touch", status_code=status.HTTP_204_NO_CONTENT)
def api_touch():
    payment_service.touch()


@router.post("/lock", status_code=status.HTTP_204_NO_CONTENT)
def api_lock():
    payment_service.lock()
