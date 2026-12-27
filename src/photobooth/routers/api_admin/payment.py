from fastapi import APIRouter, status
from pydantic import BaseModel, Field

from ...services.payment import MAX_NEW_CODES, StaffCodeKind, payment_service

router = APIRouter(prefix="/payment", tags=["admin", "payment"])


class NewStaffCodes(BaseModel):
    kind: StaffCodeKind
    count: int = Field(ge=1, le=MAX_NEW_CODES)


@router.get("/staffcodes")
def api_get_staff_codes():
    return payment_service.list_staff_codes()


@router.post("/staffcodes")
def api_create_staff_codes(request: NewStaffCodes):
    payment_service.create_staff_codes(request.kind, request.count)
    return payment_service.list_staff_codes()


@router.delete("/staffcodes", status_code=status.HTTP_204_NO_CONTENT)
def api_delete_unused_staff_codes():
    payment_service.delete_unused_staff_codes()


@router.get("/testcodes")
def api_get_test_codes():
    return payment_service.list_test_codes()


@router.post("/testcodes/restart", status_code=status.HTTP_204_NO_CONTENT)
def api_restart_tests():
    payment_service.restart_tests()
