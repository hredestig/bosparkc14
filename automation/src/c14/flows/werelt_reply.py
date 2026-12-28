"""The park answers an availability check: tell Henning and Evelien what to do."""

from typing import Any

from prefect import flow

from c14.flows.common import FLOW_OPTIONS, logger
from c14.lib import templates
from c14.lib.inbound import InboundEmail
from c14.lib.llm import LLMError, ReplyVerdict
from c14.lib.reference import parse_reference
from c14.lib.routing import Event, classify
from c14.lib.services import Services, load_services
from c14.lib.state import Booking, BookingNotFound, Status

OUTCOMES = {
    "available": (Status.WERELT_CONFIRMED, "ACCEPT", "The park says the bungalow is free. "
                  "Please accept the request on the platform."),
    "not_available": (Status.WERELT_DECLINED, "DECLINE", "The park says the bungalow is not "
                      "free. Please decline the request on the platform."),
    "unclear": (Status.WERELT_PENDING, "READ", "The park's answer is not a plain yes or no. "
                "Please read it and decide."),
}


@flow(name="werelt_reply", **FLOW_OPTIONS)
def werelt_reply(email: dict[str, Any], dry_run: bool = False) -> str:
    mail = InboundEmail.from_payload(email)
    if classify(mail) is not Event.WERELT_REPLY:
        logger.info("ignored: not a reply from the park to an availability check")
        return "ignored"
    return handle(mail, load_services(dry_run))


def handle(mail: InboundEmail, services: Services) -> str:
    reference = parse_reference(mail.subject)
    assert reference is not None  # classify() checked it
    answer = templates.quote(mail, mail.reply_text)
    try:
        booking = services.store.get(reference)
    except BookingNotFound:
        services.notify("park reply for an unknown booking",
                        f"No booking {reference} on record. Please handle it by hand.\n\n{answer}")
        return "unknown_booking"

    if mail.message_id in booking.message_ids:
        logger.info("ignored: %s already handled this e-mail", reference)
        return "duplicate"

    if booking.status is not Status.WERELT_PENDING:
        services.notify(
            f"another park message about {booking.guest_name}",
            f"The park wrote again about a booking that is already {booking.status}. "
            f"Please check whether it changes anything.\n\n"
            f"{templates.summary(booking)}\n\n{answer}")
        services.store.update(reference, lambda b: b.message_ids.append(mail.message_id))
        return "follow_up"

    try:
        verdict = services.llm.classify_reply(mail)
    except LLMError as exc:
        verdict = ReplyVerdict(reason=str(exc), verdict="unclear")
    status, action, advice = OUTCOMES[verdict.verdict]
    services.notify(
        f"{action} {booking.guest_name}, "
        f"{templates.format_period(booking.check_in, booking.check_out)}",
        f"{advice}\n\n{templates.summary(booking)}\nHow the answer was read: {verdict.reason}"
        f"\n\n{answer}")

    def answered(b: Booking) -> None:
        b.status = status
        b.message_ids.append(mail.message_id)

    services.store.update(reference, answered)
    logger.info("%s: park reply read as %s", reference, verdict.verdict)
    return status
