"""Decide which event an incoming e-mail is.

The flows check this themselves, so a mail that reaches the wrong webhook (or
a guest's chat message) is ignored whatever the forwarding rules let through.
"""

import re
from enum import StrEnum

from c14.lib.inbound import InboundEmail
from c14.lib.reference import parse_reference

PARK_ADDRESS = "garderen@dewerelt.nl"
OWNERS_ADDRESS = "bosparkc14@proton.me"
AIRBNB_ADDRESS = "automated@airbnb.com"

# "Lopend: boekingsaanvraag voor ..." and "Lopend: Reserveringsaanvraag voor ...".
# "Aanvraag voor ..." is a question from someone who has not booked: not for the park.
AIRBNB_REQUEST_RE = re.compile(r"^Lopend: (?:boekings|reserverings)aanvraag voor ", re.IGNORECASE)


class Event(StrEnum):
    BOOKING_REQUEST = "booking_request"
    WERELT_REPLY = "werelt_reply"


def classify(email: InboundEmail) -> Event | None:
    if email.sender == PARK_ADDRESS and parse_reference(email.subject):
        return Event.WERELT_REPLY
    if email.sender == AIRBNB_ADDRESS and AIRBNB_REQUEST_RE.match(email.subject):
        return Event.BOOKING_REQUEST
    return None
