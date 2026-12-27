import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
import requests
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.orm import Session

from photobooth.appconfig import appconfig
from photobooth.container import container
from photobooth.database.database import engine
from photobooth.database.models import PaidOrder, StaffCode
from photobooth.services import payment
from photobooth.services.payment import PaymentService, ReceiptCheckSettings, UnlockError, load_override_code, load_settings, payment_service
from photobooth.utils.exceptions import PaymentRequiredError, ShareCommandError


@pytest.fixture(autouse=True)
def paid():
    with Session(engine) as session, session.begin():
        session.execute(delete(PaidOrder))
        session.execute(delete(StaffCode))
    appconfig.payment.enabled = True
    collage = appconfig.actions.collage[0]
    appconfig.actions.collage.append(collage.model_copy(update={"id": "Photo6x8"}))
    appconfig.triggers.buttons.append(appconfig.triggers.buttons[0].model_copy(update={"action_id": "Photo6x8", "enabled": True}))
    payment_service.lock()
    with (
        patch.object(payment, "NOT_FOUND_WAIT", 0),
        patch.object(payment, "load_override_code", return_value=None),
        patch.object(payment, "load_settings", return_value=ReceiptCheckSettings("https://x.test", "k")),
    ):
        yield
    payment_service.lock()


@pytest.fixture
def service():
    return PaymentService()


def staff_code(service: PaymentService, kind="standard") -> str:
    before = {c["code"] for c in service.list_staff_codes()}
    service.create_staff_codes(kind, 1)
    return next(c["code"] for c in service.list_staff_codes() if c["code"] not in before)


def square(**answer):
    return patch.object(payment.requests, "post", return_value=Mock(status_code=200, json=lambda: answer))


def ok(standard=0, large=0, extra=0):
    return square(status="ok", order_id="order1", standard=standard, large=large, extra=extra)


def take(service: PaymentService, action="Photo4x6"):
    service.check_capture(action)
    item: Any = SimpleNamespace(id=uuid4(), show_in_gallery=True)
    service.photo_saved(action, [item])
    return item


def print_(service: PaymentService, item, copies=1):
    with service.paid_prints(item, copies):
        pass


def test_disabled_changes_nothing(service: PaymentService):
    appconfig.payment.enabled = False
    assert service.status() == {"enabled": False, "locked": False}
    print_(service, take(service), 4)


def test_locked(service: PaymentService):
    assert service.status()["locked"]
    with pytest.raises(PaymentRequiredError):
        service.check_capture("Photo4x6")
    with pytest.raises(PaymentRequiredError):
        print_(service, SimpleNamespace(id=uuid4()))


def test_session_limits(service: PaymentService):
    code = staff_code(service)
    service.unlock(f"{code[:4]} {code[4:]}")
    with pytest.raises(PaymentRequiredError, match="6x8"):
        service.check_capture("Photo6x8")

    photos = [take(service) for _ in range(3)]
    with pytest.raises(PaymentRequiredError):
        service.check_capture("Photo4x6")
    with pytest.raises(PaymentRequiredError):
        print_(service, SimpleNamespace(id=uuid4()))  # photo of somebody else
    with pytest.raises(PaymentRequiredError):
        print_(service, photos[0], 2)
    print_(service, photos[0])
    with pytest.raises(PaymentRequiredError):
        print_(service, photos[2])

    service.lock()
    with pytest.raises(UnlockError, match="used"):
        service.unlock(code)


def test_no_new_photo_after_the_print(service: PaymentService):
    with ok(standard=1, extra=1):
        service.unlock("r2b3")
    photo = take(service)
    print_(service, photo)
    with pytest.raises(PaymentRequiredError):
        service.check_capture("Photo4x6")
    print_(service, photo)  # the extra one
    with pytest.raises(PaymentRequiredError):
        print_(service, photo)


def test_failed_print_is_not_counted(service: PaymentService):
    service.unlock(staff_code(service))
    photo = take(service)
    with pytest.raises(ShareCommandError):
        with service.paid_prints(photo, 1):
            raise ShareCommandError()
    print_(service, photo)


def test_two_sessions_and_sizes_on_one_receipt(service: PaymentService):
    with ok(standard=1, large=1, extra=2):
        service.unlock("R2B3")
        small, large = take(service), take(service, "Photo6x8")
        print_(service, small, 3)
        print_(service, large)
        with pytest.raises(PaymentRequiredError):
            print_(service, large)
        service.lock()
        with pytest.raises(UnlockError):
            service.unlock("R2B3")


def test_lock_after_timeout_and_reopen(service: PaymentService):
    with ok(standard=1):
        service.unlock("R2B3")
        photo = take(service)
        service._last_touch -= appconfig.payment.lock_timeout + 1
        assert service.status()["locked"]
        service.unlock("R2B3")
        assert list(service.status()["photos"]) == [str(photo.id)]
        assert service.status()["standard"] == {"tries": 2, "prints": 1}


def test_print_code_reopens_last_photo_once(service: PaymentService):
    code = staff_code(service, "print")
    with pytest.raises(UnlockError, match="no photo"):
        service.unlock(code)

    service.unlock(staff_code(service))
    photo = take(service)
    print_(service, photo)
    service.lock()
    service.unlock(code)
    print_(service, photo)
    service.lock()
    with pytest.raises(UnlockError, match="used"):
        service.unlock(code)


@pytest.mark.parametrize("result", ["not_found", "refunded", "no_session", "ambiguous"])
def test_refused_receipts(service: PaymentService, result):
    with square(status=result) as post:
        with pytest.raises(UnlockError):
            service.unlock("R2B3")
    assert post.call_count == (3 if result == "not_found" else 1)
    assert service.status()["locked"]


def test_size_switched_off(service: PaymentService):
    button = appconfig.triggers.buttons[-1]
    button.enabled = False
    with ok(large=1):
        with pytest.raises(UnlockError, match="6x8"):
            service.unlock("R2B3")
        button.enabled = True
        service.unlock("R2B3")


def test_no_internet(service: PaymentService):
    offline = patch.object(payment.requests, "post", side_effect=requests.ConnectionError())
    with offline, pytest.raises(UnlockError, match="right now"):
        service.unlock("R2B3")
    with ok(standard=1):
        service.unlock("R2B3")
    service.lock()
    with offline:
        service.unlock("R2B3")
    assert not service.status()["locked"]


def test_guessing_is_paused(service: PaymentService):
    code = staff_code(service)
    for _ in range(5):
        with pytest.raises(UnlockError, match="can't find"):
            service.unlock("123")
    with pytest.raises(UnlockError, match="Too many"):
        service.unlock(code)
    service._paused_until = time.monotonic()
    service.unlock(code)


def test_override(service: PaymentService):
    with patch.object(payment, "load_override_code", return_value="77XYZ8"), patch.object(payment.requests, "post") as post:
        for _ in range(2):  # reusable, and in small letters too
            service.unlock("77xyz8")
            assert service.status()["override"]
            small, large = [take(service) for _ in range(5)][0], take(service, "Photo6x8")
            print_(service, small, 4)
            print_(service, large, 4)
            print_(service, SimpleNamespace(id=uuid4()))  # any photo in the gallery
            service.lock()
            assert service.status()["locked"]
        for _ in range(5):
            with pytest.raises(UnlockError, match="can't find"):
                service.unlock("77XYZ9")
        with pytest.raises(UnlockError, match="Too many"):
            service.unlock("77XYZ8")
        post.assert_not_called()


def test_override_setting(tmp_path):
    file = tmp_path / "payment.env"
    assert load_override_code(file) is None
    for value, expected in (("77xyZ8", "77XYZ8"), ("R2B3", None), ("", None)):
        file.write_text(f"OVERRIDE_CODE={value}\n")
        assert load_override_code(file) == expected


def test_settings(tmp_path):
    file = tmp_path / "payment.env"
    assert load_settings(file) is None
    file.write_text("RECEIPT_CHECK_URL=http://x.test\nRECEIPT_CHECK_KEY=secret\n")
    assert load_settings(file) is None
    file.write_text("RECEIPT_CHECK_URL=https://x.test\nRECEIPT_CHECK_KEY=secret\n")
    settings = load_settings(file)
    assert settings and settings.key == "secret" and "secret" not in repr(settings)


def test_api_locks_photos_and_prints(client: TestClient):
    action = appconfig.actions.image[0].id
    assert client.get("/payment/status").json()["locked"]
    assert client.get(f"/payment/check/{action}").status_code == 402
    assert client.get(f"/actions/{action}").status_code == 402
    assert client.post(f"/share/actions/latest/{appconfig.share.actions[0].id}").status_code == 402
    assert client.post("/payment/unlock", json={"code": "123"}).status_code == 403


def test_api_photo_is_counted(client: TestClient):
    assert client.post("/payment/unlock", json={"code": staff_code(payment_service)}).status_code == 200
    assert client.get(f"/actions/{appconfig.actions.image[0].id}").status_code == 200
    container.processing_service.wait_until_job_finished()
    status = client.get("/payment/status").json()
    assert status["standard"] == {"tries": 2, "prints": 1}
    assert list(status["photos"]) == [str(container.mediacollection_service.get_item_latest().id)]
    client.post("/payment/lock")
    assert client.get("/payment/status").json()["locked"]


def test_admin_staff_codes(client: TestClient):
    client.headers.pop("Authorization", None)
    assert client.get("/admin/payment/staffcodes").status_code == 401


def test_admin_creates_staff_codes(client_authenticated: TestClient):
    codes = client_authenticated.post("/admin/payment/staffcodes", json={"kind": "print", "count": 3}).json()
    assert len({c["code"] for c in codes}) == 3 and all(len(c["code"]) == 8 for c in codes)
    assert client_authenticated.delete("/admin/payment/staffcodes").status_code == 204
    assert client_authenticated.get("/admin/payment/staffcodes").json() == []


def test_test_codes(service: PaymentService):
    codes = {c["case"]: c["code"] for c in service.list_test_codes()}
    assert codes == {c["case"]: c["code"] for c in service.list_test_codes()}
    assert service.list_staff_codes() == []
    service.delete_unused_staff_codes()

    for case, message in (("used", "used already"), ("refunded", "refunded")):
        for _ in range(6):  # no pause, because the code is right
            with pytest.raises(UnlockError, match=message):
                service.unlock(codes[case])

    code = codes["large_extra"]
    for _ in range(2):  # starts over once it is used up
        service.unlock(code.lower())
        status = service.status()
        assert status["test"] and status["bought"] == {"standard": 0, "large": 1, "extra": 2} and status["prints_left"] == 3
        photo = take(service, "Photo6x8")
        with service.paid_prints(photo, 1) as really_print:
            assert not really_print
        service.lock()
        service.unlock(code)
        assert service.status()["prints_left"] == 2
        print_(service, photo, 2)
        service.lock()

    service.unlock(code)
    take(service, "Photo6x8")
    service.restart_tests()
    assert service.status()["locked"]
    service.unlock(code)
    assert not service.status()["photos"]

    with pytest.raises(UnlockError, match="no photo"):  # a free print is for the last real guest
        service.unlock(staff_code(service, "print"))


def test_only_a_test_does_not_print(client: TestClient):
    code = next(c["code"] for c in payment_service.list_test_codes() if c["case"] == "standard")
    action = appconfig.share.actions[0]
    for unlock_with, prints in ((code, 0), (staff_code(payment_service), 1)):
        payment_service.unlock(unlock_with)
        client.get(f"/actions/{appconfig.actions.image[0].id}")
        container.processing_service.wait_until_job_finished()
        action.processing.share_blocked_time = 0
        with patch("photobooth.services.share.subprocess.run", return_value=Mock(stdout=b"", stderr=b"")) as run:
            assert client.post(f"/share/actions/latest/{action.id}").status_code == 200
        assert run.call_count == prints
        assert payment_service.status()["prints_left"] == 0
        payment_service.lock()
