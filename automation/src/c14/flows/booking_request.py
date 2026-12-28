"""A guest asks to book: record it and ask the park whether the bungalow is free."""

from typing import Any

from prefect import flow

from c14.flows.common import FLOW_OPTIONS, logger
from c14.lib import templates
from c14.lib.inbound import InboundEmail
from c14.lib.llm import LLMError
from c14.lib.parsers import check_stay
from c14.lib.reference import make_reference
from c14.lib.routing import Event, classify
from c14.lib.services import Services, load_services
from c14.lib.state import Booking, Status


@flow(name="booking_request", **FLOW_OPTIONS)
def booking_request(email: dict[str, Any], source: str = "airbnb", dry_run: bool = False) -> str:
    mail = InboundEmail.from_payload(email)
    if classify(mail) is not Event.BOOKING_REQUEST:
        logger.info("ignored: not a booking request")
        return "ignored"
    return handle(mail, source, load_services(dry_run))


def handle(mail: InboundEmail, source: str, services: Services) -> str:
    bookings = services.store.list()
    booking = next((b for b in bookings if mail.message_id in b.message_ids), None)
    if booking and booking.status is not Status.REQUEST:
        logger.info("ignored: %s already handled this e-mail", booking.reference)
        return "duplicate"

    if booking is None:  # otherwise an earlier run stopped before mailing the park
        try:
            details = services.llm.extract_request(source, mail)
            problem = check_stay(details.guest_name, details.check_in, details.check_out)
        except LLMError as exc:
            problem = str(exc)
        if problem:
            services.notify(
                "booking request not understood",
                f"Please ask the park yourself; nothing was sent. Reason: {problem}\n\n"
                f"{templates.quote(mail)}")
            return "not_understood"

        repeat = next((b for b in bookings if b.status is not Status.WERELT_DECLINED
                       and (b.guest_name, b.check_in, b.check_out)
                       == (details.guest_name, details.check_in, details.check_out)), None)
        if repeat:
            services.notify(
                f"repeated request from {repeat.guest_name}",
                f"This looks like a booking we already know, so the park was not asked again.\n\n"
                f"{templates.summary(repeat)}\nStatus: {repeat.status}\n\n{templates.quote(mail)}")
            return "repeated"

        booking = Booking(
            reference=make_reference(details.guest_name, details.check_in),
            source=source,
            guest_name=details.guest_name,
            check_in=details.check_in,
            check_out=details.check_out,
            platform_code=details.platform_code,
            message_ids=[mail.message_id],
        )
        services.store.create(booking)

    services.mail_park(*templates.availability_check(booking))

    def asked(b: Booking) -> None:
        b.status = Status.WERELT_PENDING

    services.store.update(booking.reference, asked)
    logger.info("asked the park about %s", booking.reference)
    return Status.WERELT_PENDING
