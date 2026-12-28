"""The platform reports a payment: forward the receipt to the park.

Not yet tried on a real Airbnb receipt: tests/data has no example.
"""

from typing import Any

from prefect import flow
from slugify import slugify

from c14.flows.common import FLOW_OPTIONS, logger
from c14.lib import templates
from c14.lib.inbound import InboundEmail
from c14.lib.llm import LLMError, PaymentDetails
from c14.lib.parsers import check_stay
from c14.lib.routing import classify
from c14.lib.services import Services, load_services
from c14.lib.state import Booking, Status

# PAID is included to finish a run that stopped before the receipt was sent.
PAYABLE = {Status.WERELT_CONFIRMED, Status.CONFIRMED, Status.PAID}


@flow(name="payment_confirmation", **FLOW_OPTIONS)
def payment_confirmation(email: dict[str, Any], source: str = "airbnb",
                         dry_run: bool = False) -> str:
    mail = InboundEmail.from_payload(email)
    if not mail.sender.endswith("@airbnb.com") or classify(mail) is not None:
        logger.info("ignored: not a payment e-mail")
        return "ignored"
    return handle(mail, source, load_services(dry_run))


def handle(mail: InboundEmail, source: str, services: Services) -> str:
    bookings = services.store.list()
    if any(mail.message_id in b.message_ids for b in bookings):
        logger.info("ignored: already handled this e-mail")
        return "duplicate"

    def ask_owners(reason: str) -> None:
        services.notify(
            "payment e-mail needs a look",
            f"Nothing was sent to the park. Reason: {reason}\n"
            f"If the booking is paid, please forward the receipt to the park yourself.\n\n"
            f"{templates.quote(mail)}")

    try:
        payment = services.llm.extract_payment(source, mail)
        problem = check_stay(payment.guest_name, payment.check_in, payment.check_out)
    except LLMError as exc:
        problem = str(exc)
    if problem:
        ask_owners(problem)
        return "not_understood"
    if payment.payment_status != "succeeded":
        ask_owners(f"the payment status is {payment.payment_status}")
        return "not_paid"

    matches = [b for b in bookings if b.status in PAYABLE and b.source == source
               and _same_stay(b, payment)]
    if len(matches) != 1:
        ask_owners(f"{len(matches)} bookings match {payment.guest_name}, "
                   f"{templates.format_period(payment.check_in, payment.check_out)}")
        return "no_single_match"
    booking = matches[0]

    def paid(b: Booking) -> None:
        b.status = Status.PAID

    def done(b: Booking) -> None:
        b.status = Status.DONE
        b.message_ids.append(mail.message_id)

    services.store.update(booking.reference, paid)
    subject, text = templates.receipt_forward(booking)
    if not mail.html:
        text = f"{text}\n{mail.body}\n"
    services.mail_park(subject, text, mail.html)
    services.store.update(booking.reference, done)
    logger.info("%s: receipt sent to the park", booking.reference)
    return Status.DONE


def _same_stay(booking: Booking, payment: PaymentDetails) -> bool:
    # Requests carry a first name only, receipts may carry the full name.
    return ((booking.check_in, booking.check_out) == (payment.check_in, payment.check_out)
            and _first_name(booking.guest_name) == _first_name(payment.guest_name))


def _first_name(name: str) -> str:
    return slugify(name).partition("-")[0]
