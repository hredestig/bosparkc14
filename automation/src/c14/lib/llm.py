"""Claude Haiku: field extraction and reply classification."""

from datetime import date
from typing import Literal

import anthropic
from pydantic import BaseModel, Field, ValidationError

from c14.lib.inbound import InboundEmail
from c14.lib.parsers import PAYMENT_PROMPTS, REPLY_PROMPT, REQUEST_PROMPTS

MODEL = "claude-haiku-5-5"


class LLMError(Exception):
    """No usable answer; the caller leaves the decision to a human."""


class RequestDetails(BaseModel):
    guest_name: str = Field(description="Name of the guest as written; empty if absent")
    check_in: date
    check_out: date
    platform_code: str | None = Field(description="The platform's own booking code, if present")


class PaymentDetails(RequestDetails):
    payment_status: Literal["succeeded", "not_succeeded", "unclear"]


class ReplyVerdict(BaseModel):
    reason: str = Field(description="One short English sentence")
    verdict: Literal["available", "not_available", "unclear"]


class LLM:
    def __init__(self, client: anthropic.Anthropic):
        self.client = client

    def extract_request(self, source: str, email: InboundEmail) -> RequestDetails:
        return self._ask(REQUEST_PROMPTS[source], _render(email, email.body), RequestDetails)

    def extract_payment(self, source: str, email: InboundEmail) -> PaymentDetails:
        return self._ask(PAYMENT_PROMPTS[source], _render(email, email.body), PaymentDetails)

    def classify_reply(self, email: InboundEmail) -> ReplyVerdict:
        # Only the park's own words: the quoted thread can contain anything.
        text = email.reply_text
        if not text:
            return ReplyVerdict(reason="The reply contains no text of its own.", verdict="unclear")
        return self._ask(REPLY_PROMPT, text, ReplyVerdict)

    def _ask[T: BaseModel](self, system: str, content: str, output: type[T]) -> T:
        try:
            response = self.client.messages.parse(
                model=MODEL,
                max_tokens=8000,
                system=system,
                output_config={"effort": "medium"},
                messages=[{"role": "user", "content": f"<email>\n{content}\n</email>"}],
                output_format=output,
            )
        except ValidationError as exc:
            raise LLMError(f"answer did not match the schema: {exc}") from exc
        if response.stop_reason != "end_turn" or response.parsed_output is None:
            raise LLMError(f"no usable answer (stop reason: {response.stop_reason})")
        return response.parsed_output


def _render(email: InboundEmail, body: str) -> str:
    return f"Subject: {email.subject}\nDate: {email.date}\n\n{body}"
