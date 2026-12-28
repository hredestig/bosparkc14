"""Booking store: one JSON object per booking in S3."""

from collections.abc import Callable
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Any

from botocore.exceptions import ClientError
from pydantic import BaseModel, Field

BUCKET = "bosparkc14-bookings"


class Status(StrEnum):
    REQUEST = "request"
    WERELT_PENDING = "request_werelt_pending"
    WERELT_CONFIRMED = "request_werelt_confirmed"
    WERELT_DECLINED = "request_werelt_declined"
    CONFIRMED = "request_confirmed"
    PAID = "booking_paid"
    DONE = "booking_done"


class Booking(BaseModel):
    reference: str
    source: str
    guest_name: str
    check_in: date
    check_out: date
    platform_code: str | None = None
    status: Status = Status.REQUEST
    message_ids: list[str] = Field(default_factory=list)  # mails already handled
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class BookingNotFound(Exception):
    pass


class BookingStore:
    def __init__(self, s3: Any, bucket: str = BUCKET, prefix: str = "bookings/"):
        self.s3 = s3
        self.bucket = bucket
        self.prefix = prefix

    def _key(self, reference: str) -> str:
        return f"{self.prefix}{reference}.json"

    def create(self, booking: Booking) -> None:
        """Store a new booking; fails if the reference is already taken."""
        self._put(booking, IfNoneMatch="*")

    def get(self, reference: str) -> Booking:
        return self._get(self._key(reference))[0]

    def list(self) -> list[Booking]:
        pages = self.s3.get_paginator("list_objects_v2").paginate(
            Bucket=self.bucket, Prefix=f"{self.prefix}BK-")
        return [self._get(item["Key"])[0] for page in pages for item in page.get("Contents", [])]

    def update(self, reference: str, change: Callable[[Booking], None]) -> Booking:
        """Apply `change` to the stored booking, retrying if someone else wrote in between."""
        for attempt in range(5):
            booking, etag = self._get(self._key(reference))
            change(booking)
            booking.updated_at = datetime.now(UTC)
            try:
                self._put(booking, IfMatch=etag)
                return booking
            except ClientError as exc:
                conflict = _code(exc) in ("PreconditionFailed", "ConditionalRequestConflict")
                if not conflict or attempt == 4:
                    raise
        raise AssertionError("unreachable")

    def _get(self, key: str) -> tuple[Booking, str]:
        try:
            obj = self.s3.get_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            if _code(exc) == "NoSuchKey":
                raise BookingNotFound(key) from exc
            raise
        return Booking.model_validate_json(obj["Body"].read()), obj["ETag"]

    def _put(self, booking: Booking, **condition: str) -> None:
        self.s3.put_object(Bucket=self.bucket, Key=self._key(booking.reference),
                           Body=booking.model_dump_json(indent=2).encode(),
                           ContentType="application/json", **condition)


def _code(exc: ClientError) -> str:
    return exc.response["Error"]["Code"]
