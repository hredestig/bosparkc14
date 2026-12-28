"""Booking references: BK-<check-in>-<guest name>-<two random words>."""

import re
from datetime import date

from coolname import generate_slug
from slugify import slugify

REFERENCE_RE = re.compile(r"\[(BK-\d{8}-[a-z0-9-]+)\]")


def make_reference(guest_name: str, check_in: date) -> str:
    name = slugify(guest_name, max_length=40, word_boundary=True) or "gast"
    return f"BK-{check_in:%Y%m%d}-{name}-{generate_slug(2)}"


def parse_reference(subject: str) -> str | None:
    """The booking reference in an e-mail subject, or None."""
    match = REFERENCE_RE.search(subject)
    return match.group(1) if match else None
