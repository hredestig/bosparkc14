"""The outside world as the flows see it: mail, booking store and LLM."""

from dataclasses import dataclass

import anthropic
from prefect.blocks.system import Secret
from prefect_aws import AwsCredentials

from c14.lib.email_client import Mailer, SmtpSettings
from c14.lib.llm import LLM
from c14.lib.routing import OWNERS_ADDRESS, PARK_ADDRESS
from c14.lib.state import BookingStore


@dataclass
class Services:
    mailer: Mailer
    store: BookingStore
    llm: LLM
    dry_run: bool = False

    def mail_park(self, subject: str, text: str, forwarded_html: str = "") -> None:
        """Mail the park. In a dry run the mail goes to the owners instead."""
        if self.dry_run:
            self.mailer.send(OWNERS_ADDRESS, f"[TEST, to park] {subject}", text, forwarded_html)
        else:
            self.mailer.send(PARK_ADDRESS, subject, text, forwarded_html)

    def notify(self, subject: str, text: str) -> None:
        prefix = "[TEST] " if self.dry_run else ""
        self.mailer.send(OWNERS_ADDRESS, f"{prefix}C14: {subject}", text)


def load_mailer() -> Mailer:
    return Mailer(SmtpSettings.model_validate(Secret.load("smtp-credentials").get()))


def load_services(dry_run: bool = False) -> Services:
    """Build the services from the Prefect blocks made by scripts/setup_prefect_blocks.py."""
    return Services(
        mailer=load_mailer(),
        # Test bookings live apart, so they never match a real payment or reply.
        store=BookingStore(AwsCredentials.load("bookings-s3").get_s3_client(),
                           prefix="bookings/test/" if dry_run else "bookings/"),
        llm=LLM(anthropic.Anthropic(api_key=Secret.load("anthropic-api-key").get())),
        dry_run=dry_run,
    )
