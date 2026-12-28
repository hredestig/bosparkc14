"""E-mail texts: Dutch to the park, English to Henning and Evelien."""

from datetime import date

from c14.lib.inbound import InboundEmail
from c14.lib.state import Booking

MONTHS = "jan feb mrt apr mei jun jul aug sep okt nov dec".split()
WEEKDAYS = "maandag dinsdag woensdag donderdag vrijdag zaterdag zondag".split()


def format_date(day: date) -> str:
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


def format_period(start: date, end: date) -> str:
    if start.year != end.year:
        return f"{format_date(start)} – {format_date(end)}"
    if start.month != end.month:
        return f"{start.day} {MONTHS[start.month - 1]} – {format_date(end)}"
    return f"{start.day}–{format_date(end)}"


def availability_check(booking: Booking) -> tuple[str, str]:
    subject = (f"Beschikbaarheid [{booking.reference}] — "
               f"{format_period(booking.check_in, booking.check_out)}")
    body = f"""Beste receptie,

We hebben een boekingsaanvraag ontvangen voor bungalow C14:

Aankomst: {_long_date(booking.check_in)}
Vertrek: {_long_date(booking.check_out)}
Gast: {booking.guest_name}

Is de bungalow in deze periode nog vrij?

Wilt u bij het beantwoorden het onderwerp van deze e-mail ongewijzigd laten?

Met vriendelijke groet,
Evelien en Henning
"""
    return subject, body


def receipt_forward(booking: Booking) -> tuple[str, str]:
    subject = (f"Boeking bevestigd [{booking.reference}] — "
               f"{format_period(booking.check_in, booking.check_out)}")
    body = f"""Beste receptie,

De boeking voor bungalow C14 is betaald en gaat door:

Aankomst: {_long_date(booking.check_in)}
Vertrek: {_long_date(booking.check_out)}
Gast: {booking.guest_name}

De bevestiging staat hieronder.

Met vriendelijke groet,
Evelien en Henning
"""
    return subject, body


def summary(booking: Booking) -> str:
    return (f"{booking.guest_name}, {format_period(booking.check_in, booking.check_out)} "
            f"({booking.source}, {booking.reference})")


def quote(email: InboundEmail, text: str | None = None) -> str:
    return (f"--- {email.sender}: {email.subject} ---\n"
            f"{(email.body if text is None else text)[:4000]}")


def _long_date(day: date) -> str:
    return f"{WEEKDAYS[day.weekday()]} {format_date(day)}"
