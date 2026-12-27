"""Paid sessions: the booth is locked until a guest enters the number of a paid receipt or a staff code.

What a receipt includes is checked by the website, which asks Square. How much of it is used is stored here, because there is one booth.
The limits are enforced here for every way to take or print a photo, not only on the screen.
"""

import logging
import os
import re
import secrets
import time
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock, RLock
from typing import Literal, get_args
from uuid import uuid4

import requests
from dotenv import dotenv_values
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..appconfig import appconfig
from ..database.database import engine
from ..database.models import Mediaitem, PaidOrder, StaffCode
from ..utils.exceptions import PaymentRequiredError
from .config.config_id import ConfigId

logger = logging.getLogger(__name__)

# Not part of the configuration, because the admin page receives that including its secrets.
SETTINGS_FILE = Path.home() / ".photobooth" / "payment.env"
REQUEST_TIMEOUT = 15  # seconds
NOT_FOUND_RETRIES = 2  # new sales can take several seconds to appear in Square
NOT_FOUND_WAIT = 2.0  # seconds
MAX_WRONG_CODES = 5
WRONG_CODES_PAUSE = 60.0  # seconds
MAX_NEW_CODES = 200
OVERRIDE_PREFIX = "override:"
OVERRIDE_AMOUNT = 1000  # practically unlimited
TEST_PREFIX = "test:"
TEST_CODE_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # without 0, 1, I and O, which look alike

Size = Literal["standard", "large"]
StaffCodeKind = Literal["standard", "large", "print"]
SIZES: tuple[Size, ...] = get_args(Size)
SIZE_NAMES = {"standard": "4x6 photos and strips", "large": "6x8 photos"}

ASK_STAFF = "Please ask our staff for help."
LOCKED = "Please enter your receipt number first."
NOT_FOUND = "We can't find that number. Please check it and try again."
USED = "Everything on this receipt or code is used already. Want more? Ask at the register."
REFUNDED = f"This receipt was refunded. {ASK_STAFF}"
NO_MORE_PRINTS = "Want more prints? Ask at the register."

# Test codes: photo sessions, large photo sessions and extra prints of the pretended purchase, or the reason to refuse it.
TEST_CASES: dict[str, tuple[int, int, int] | str] = {
    "standard": (1, 0, 0),
    "standard_extra": (1, 0, 2),
    "standard_two": (2, 0, 0),
    "large": (0, 1, 0),
    "large_extra": (0, 1, 2),
    "large_two": (0, 2, 0),
    "both": (1, 1, 1),
    "used": USED,
    "refunded": REFUNDED,
}

UNUSED_STAFF_CODE = (StaffCode.used_at.is_(None), StaffCode.kind.not_like(f"{TEST_PREFIX}%"))


class UnlockError(Exception):
    """The message is shown to the guest."""

    def __init__(self, message: str, wrong_code: bool = False):
        super().__init__(message)
        self.wrong_code = wrong_code


@dataclass(frozen=True)
class ReceiptCheckSettings:
    url: str
    key: str = field(repr=False)


def _read_settings(file: Path | None, *names: str) -> list[str]:
    """Environment variables take precedence over the file. It is read each time, so changes need no restart."""
    file = file or SETTINGS_FILE
    # utf-8-sig because editors on Windows may add a BOM. Don't interpolate, a key could contain a $.
    values = dotenv_values(file, encoding="utf-8-sig", interpolate=False) if file.is_file() else {}
    return [(os.environ.get(name) or values.get(name) or "").strip() for name in names]


def load_override_code(file: Path | None = None) -> str | None:
    """Reusable code for staff. It is longer than a receipt number and in capital letters, like everything typed on the lock screen."""
    [code] = _read_settings(file, "OVERRIDE_CODE")
    if not code:
        return None
    if not re.fullmatch(r"[0-9A-Za-z]{6,8}", code):
        logger.error("OVERRIDE_CODE is ignored, it needs 6 to 8 letters or numbers")
        return None
    return code.upper()


def load_settings(file: Path | None = None) -> ReceiptCheckSettings | None:
    """Address and key of the website that checks receipts."""
    url, key = _read_settings(file, "RECEIPT_CHECK_URL", "RECEIPT_CHECK_KEY")
    if not url or not key:
        return None
    if not url.startswith("https://"):
        logger.error(f"RECEIPT_CHECK_URL in {file or SETTINGS_FILE} is invalid, it starts with https://")
        return None
    return ReceiptCheckSettings(url, key)


def _base_prints_left(order: PaidOrder, size: Size) -> int:
    return max(0, getattr(order, size) - getattr(order, f"{size}_printed"))


def _prints_left(order: PaidOrder, size: Size) -> int:
    return _base_prints_left(order, size) + max(0, order.extra - order.extra_printed)


def _tries_left(order: PaidOrder, size: Size) -> int:
    """No more photos once the paid one is printed. Extra prints are more copies of it."""
    if not _base_prints_left(order, size):
        return 0
    return max(0, getattr(order, size) * (1 + appconfig.payment.retakes) - getattr(order, f"{size}_taken"))


def _all_prints_left(order: PaidOrder) -> int:
    return sum(_base_prints_left(order, size) for size in SIZES) + max(0, order.extra - order.extra_printed)


def _is_used_up(order: PaidOrder) -> bool:
    return not any(_tries_left(order, size) or (size in order.photos.values() and _prints_left(order, size)) for size in SIZES)


class PaymentService:
    def __init__(self):
        self._lock = RLock()  # for the state below and the counters in the database
        self._unlock_lock = Lock()  # one code at a time, so that guessing cannot be sped up
        self._order_key: str | None = None
        self._last_touch = 0.0
        self._wrong_codes = 0
        self._paused_until = 0.0

    # --- state of the booth ---

    def _seconds_left(self) -> float:
        if self._order_key is None:
            return 0.0
        left = self._last_touch + appconfig.payment.lock_timeout - time.monotonic()
        if left <= 0:
            self._order_key = None
            return 0.0
        return left

    def _open_order(self, session: Session) -> PaidOrder | None:
        return session.get(PaidOrder, self._order_key) if self._seconds_left() else None

    def _open(self, order: PaidOrder):
        self._check_sizes_on_offer(order)
        order.opened_at = datetime.now(UTC)
        self._order_key = order.key
        self._last_touch = time.monotonic()

    def touch(self):
        with self._lock:
            if self._seconds_left():
                self._last_touch = time.monotonic()

    def lock(self):
        with self._lock:
            self._order_key = None

    def status(self) -> dict:
        if not appconfig.payment.enabled:
            return {"enabled": False, "locked": False}

        with self._lock, Session(engine) as session:
            order = self._open_order(session)
            if order is None:
                return {"enabled": True, "locked": True}
            return {
                "enabled": True,
                "locked": False,
                "override": order.key.startswith(OVERRIDE_PREFIX),
                "test": order.key.startswith(TEST_PREFIX),
                "bought": {"standard": order.standard, "large": order.large, "extra": order.extra},
                "prints_left": _all_prints_left(order),
                "seconds_left": round(self._seconds_left()),
                "large_action_id": appconfig.payment.large_action_id,
                "photos": order.photos,
                **{size: {"tries": _tries_left(order, size), "prints": _prints_left(order, size)} for size in SIZES},
            }

    def _check_sizes_on_offer(self, order: PaidOrder):
        """A size is switched off by disabling its button. Refuse to start then, so the purchase stays unused."""
        on_offer = {
            self._size_of(button.action_id)
            for button in appconfig.triggers.buttons
            if button.enabled and appconfig.action_registry().get(button.action_id, ("share",))[0] != "share"
        }
        to_print = {size for size in SIZES if size in order.photos.values() and _prints_left(order, size)}  # its photo is taken already
        needed = to_print | {size for size in SIZES if _tries_left(order, size)}
        if needed and not needed & (on_offer | to_print):
            raise UnlockError(f"The booth can't print {SIZE_NAMES[min(needed)]} right now. {ASK_STAFF}")

    # --- limits ---

    def check_capture(self, action_id: ConfigId):
        if not appconfig.payment.enabled:
            return

        size = self._size_of(action_id)
        with self._lock, Session(engine) as session:
            order = self._open_order(session)
            if order is None:
                raise PaymentRequiredError(LOCKED)
            if not getattr(order, size):
                raise PaymentRequiredError(f"Your purchase doesn't include {SIZE_NAMES[size]}. {ASK_STAFF}")
            if not _tries_left(order, size):
                raise PaymentRequiredError("You have used all your photos. Want more? Ask at the register.")
            self._last_touch = time.monotonic()

    def photo_saved(self, action_id: ConfigId, items: list[Mediaitem]):
        """Count a photo only when it is saved, so a failed or cancelled one is free. The photo is safe already, so never fail."""
        if not appconfig.payment.enabled:
            return

        size = self._size_of(action_id)
        try:
            with self._lock, Session(engine) as session, session.begin():
                # the job may have started just before the booth locked
                order = self._open_order(session) or session.scalars(select(PaidOrder).order_by(PaidOrder.opened_at.desc()).limit(1)).first()
                if order is None:
                    return
                setattr(order, f"{size}_taken", getattr(order, f"{size}_taken") + 1)
                order.photos = {**order.photos, **{str(item.id): size for item in items if item.show_in_gallery}}
                self._last_touch = time.monotonic()
                self._order_key = order.key
        except Exception as exc:
            logger.error(f"could not count the photo for the paid session, error: {exc}")

    @contextmanager
    def paid_prints(self, mediaitem: Mediaitem, copies: int) -> Generator[bool]:
        """Check that the prints are paid for, and count them if the block does not raise. Yields False for a test, which must not print."""
        if not appconfig.payment.enabled:
            yield True
            return

        with self._lock:
            with Session(engine) as session:
                order = self._open_order(session)
                if order is None:
                    raise PaymentRequiredError(LOCKED)
                size = order.photos.get(str(mediaitem.id))
                if size is None and order.key.startswith(OVERRIDE_PREFIX):
                    size = "standard"  # staff can print every photo in the gallery
                if size not in SIZES:
                    raise PaymentRequiredError("You can only print photos you have just taken.")
                left = _prints_left(order, size)
                if copies > left:
                    raise PaymentRequiredError(NO_MORE_PRINTS if not left else f"You can print {left} more. {NO_MORE_PRINTS}")
                key = order.key
                self._last_touch = time.monotonic()

            yield not key.startswith(TEST_PREFIX)

            with Session(engine) as session, session.begin():
                order = session.get_one(PaidOrder, key)
                from_base = min(copies, _base_prints_left(order, size))
                setattr(order, f"{size}_printed", getattr(order, f"{size}_printed") + from_base)
                order.extra_printed += copies - from_base

    @staticmethod
    def _size_of(action_id: ConfigId) -> Size:
        return "large" if action_id == appconfig.payment.large_action_id else "standard"

    # --- unlock ---

    def unlock(self, code: str):
        if not appconfig.payment.enabled:
            return
        code = re.sub(r"[\s#-]", "", code).upper()
        with self._unlock_lock:
            if time.monotonic() < self._paused_until:
                raise UnlockError("Too many wrong numbers. Please wait a minute or ask our staff.")
            try:
                override = load_override_code()
                if override and secrets.compare_digest(code.encode(), override.encode()):
                    self._unlock_override()
                elif self._unlock_test(code):
                    pass
                elif re.fullmatch(r"[0-9]{8}", code):
                    self._unlock_staff_code(code)
                elif re.fullmatch(r"[0-9A-Z]{4}", code):
                    self._unlock_receipt(code)
                else:
                    raise UnlockError(NOT_FOUND, wrong_code=True)
            except UnlockError as exc:
                if exc.wrong_code:
                    self._wrong_codes += 1
                    if self._wrong_codes >= MAX_WRONG_CODES:
                        self._wrong_codes = 0
                        self._paused_until = time.monotonic() + WRONG_CODES_PAUSE
                raise
            self._wrong_codes = 0

    def _unlock_override(self):
        logger.info("booth opened with the override code")
        with self._lock, Session(engine) as session, session.begin():
            order = _new_order(f"{OVERRIDE_PREFIX}{uuid4()}", standard=OVERRIDE_AMOUNT, large=OVERRIDE_AMOUNT, extra=OVERRIDE_AMOUNT)
            session.add(order)
            self._open(order)

    def _unlock_test(self, code: str) -> bool:
        """Test codes behave like a receipt, but nothing is printed and they start over once they are used up."""
        with self._lock, Session(engine) as session, session.begin():
            test_code = session.get(StaffCode, code)
            if test_code is None or not test_code.kind.startswith(TEST_PREFIX):
                return False
            case = TEST_CASES.get(test_code.kind.removeprefix(TEST_PREFIX), NOT_FOUND)
            if isinstance(case, str):
                raise UnlockError(case)

            order = session.get(PaidOrder, f"{TEST_PREFIX}{code}")
            if order and _is_used_up(order):
                session.delete(order)
                session.flush()
                order = None
            if order is None:
                standard, large, extra = case
                order = _new_order(f"{TEST_PREFIX}{code}", standard=standard, large=large, extra=extra)
                session.add(order)
            self._open(order)
        return True

    def _unlock_staff_code(self, code: str):
        with self._lock, Session(engine) as session, session.begin():
            staff_code = session.get(StaffCode, code)
            if staff_code is None:
                raise UnlockError(NOT_FOUND, wrong_code=True)

            if staff_code.kind == "print":
                if staff_code.used_at:
                    raise UnlockError("This code is used already.")
                statement = select(PaidOrder).where(PaidOrder.opened_at.is_not(None), PaidOrder.key.not_like(f"{TEST_PREFIX}%"))
                order = session.scalars(statement.order_by(PaidOrder.opened_at.desc()).limit(1)).first()
                if order is None or not order.photos:
                    raise UnlockError(f"There is no photo to print again. {ASK_STAFF}")
                order.extra += 1
            else:
                key = f"staff:{code}"
                order = session.get(PaidOrder, key)
                if order is None:
                    order = _new_order(key, standard=int(staff_code.kind == "standard"), large=int(staff_code.kind == "large"))
                    session.add(order)
                elif _is_used_up(order):
                    raise UnlockError(USED)

            staff_code.used_at = staff_code.used_at or datetime.now(UTC)
            self._open(order)

    def _unlock_receipt(self, receipt: str):
        answer = self._check_receipt(receipt)

        with self._lock, Session(engine) as session, session.begin():
            if answer is None:  # no answer, but a receipt that was open before can be opened again
                statement = select(PaidOrder).where(PaidOrder.receipt == receipt).order_by(PaidOrder.created_at.desc()).limit(1)
                order = session.scalars(statement).first()
                if order is None:
                    raise UnlockError(f"We can't check receipts right now. {ASK_STAFF}")
            else:
                key = f"receipt:{answer['order_id']}"
                bought = {name: int(answer[name]) for name in ("standard", "large", "extra")}
                order = session.get(PaidOrder, key)
                if order is None:
                    order = _new_order(key, receipt, **bought)
                    session.add(order)

            if _is_used_up(order):
                raise UnlockError(USED)
            self._open(order)

    def _check_receipt(self, receipt: str) -> dict | None:
        """What was bought, or None if there is no answer."""
        settings = load_settings()
        if settings is None:
            logger.warning(f"cannot check receipts, RECEIPT_CHECK_URL or RECEIPT_CHECK_KEY is missing in {SETTINGS_FILE}")
            return None

        for attempt in range(1 + NOT_FOUND_RETRIES):
            if attempt:
                time.sleep(NOT_FOUND_WAIT)
            try:
                response = requests.post(
                    settings.url,
                    json={"receipt": receipt},
                    headers={"Authorization": f"Bearer {settings.key}"},
                    timeout=REQUEST_TIMEOUT,
                    allow_redirects=False,
                )
                if response.status_code != 200:
                    raise ValueError(f"status {response.status_code}")
                answer = response.json()
                result = answer["status"]
                if result == "ok":
                    return {"order_id": str(answer["order_id"]), **{name: int(answer[name]) for name in ("standard", "large", "extra")}}
            except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
                logger.error(f"could not check the receipt, error: {type(exc).__name__} {exc}")
                return None

            if result == "refunded":
                raise UnlockError(REFUNDED)
            if result == "no_session":
                raise UnlockError(f"There is no photo session on this receipt. {ASK_STAFF}", wrong_code=True)
            if result != "not_found":  # ambiguous
                raise UnlockError(f"We need to check this receipt. {ASK_STAFF}")

        raise UnlockError(NOT_FOUND, wrong_code=True)

    # --- staff codes ---

    def create_staff_codes(self, kind: StaffCodeKind, count: int):
        with Session(engine) as session, session.begin():
            existing = set(session.scalars(select(StaffCode.code)))
            for _ in range(min(count, MAX_NEW_CODES)):
                while (code := f"{secrets.randbelow(10**8):08}") in existing:
                    pass
                existing.add(code)
                session.add(StaffCode(code=code, kind=kind))

    def list_staff_codes(self) -> list[dict]:
        """The codes that are not used yet."""
        with Session(engine) as session:
            statement = select(StaffCode).where(*UNUSED_STAFF_CODE).order_by(StaffCode.created_at, StaffCode.code)
            return [{"code": c.code, "kind": c.kind, "created_at": c.created_at} for c in session.scalars(statement)]

    def delete_unused_staff_codes(self):
        """For a lost sheet."""
        with Session(engine) as session, session.begin():
            session.execute(delete(StaffCode).where(*UNUSED_STAFF_CODE))

    # --- test codes ---

    def list_test_codes(self) -> list[dict]:
        """One reusable code for each case, created when they are first needed. They are random because this repository is public."""
        with self._lock, Session(engine) as session, session.begin():
            codes = {c.kind: c.code for c in session.scalars(select(StaffCode).where(StaffCode.kind.startswith(TEST_PREFIX)))}
            for kind in (f"{TEST_PREFIX}{case}" for case in TEST_CASES):
                while kind not in codes:
                    code = "TEST" + "".join(secrets.choice(TEST_CODE_LETTERS) for _ in range(4))
                    if code not in codes.values():
                        codes[kind] = code
                        session.add(StaffCode(code=code, kind=kind))
            return [{"code": codes[f"{TEST_PREFIX}{case}"], "case": case} for case in TEST_CASES]

    def restart_tests(self):
        with self._lock, Session(engine) as session, session.begin():
            session.execute(delete(PaidOrder).where(PaidOrder.key.startswith(TEST_PREFIX)))


def _new_order(key: str, receipt: str | None = None, standard: int = 0, large: int = 0, extra: int = 0) -> PaidOrder:
    counters = {f"{size}_{what}": 0 for size in SIZES for what in ("printed", "taken")}
    return PaidOrder(key=key, receipt=receipt, standard=standard, large=large, extra=extra, extra_printed=0, photos={}, **counters)


payment_service = PaymentService()
