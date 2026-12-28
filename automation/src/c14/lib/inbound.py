"""Incoming e-mail, as posted by the e-mail-to-webhook service."""

import hashlib
import re
from collections.abc import Mapping
from email import message_from_bytes, policy
from email.utils import parseaddr
from html.parser import HTMLParser
from typing import Any

from pydantic import BaseModel

# Start of the quoted message in a reply: Outlook's header block, Proton's
# separator, or an "On ... wrote:" line.
QUOTE_RE = re.compile(
    r"^\s*(?:(?:Van|From|Von):\s*(?:\S.*)?$"
    r"|-{2,}\s*(?:Original Message|Oorspronkelijk bericht|Forwarded message)\s*-{2,}"
    r"|(?:Op|On)\s.*(?:schreef|wrote).*:\s*$"
    r"|>)",
    re.IGNORECASE | re.MULTILINE,
)
INVISIBLE_RE = re.compile("[\u00ad\u034f\u200b-\u200f\u2060\ufeff]")


class InboundEmail(BaseModel):
    message_id: str
    sender: str  # bare address, lower case
    subject: str
    date: str = ""
    text: str = ""
    html: str = ""

    @classmethod
    def from_payload(cls, body: Mapping[str, Any]) -> "InboundEmail":
        """Read ProxiedMail's JSON: mail headers and body-* fields under "payload"."""
        fields = body.get("payload", body)
        if not isinstance(fields, Mapping):
            raise ValueError("webhook payload has no e-mail fields")
        lower = {str(k).lower(): v for k, v in fields.items() if isinstance(v, str)}
        address = parseaddr(lower.get("from") or lower.get("sender", ""))[1]
        if not address or "subject" not in lower:
            raise ValueError("webhook payload has no sender or no subject")
        return cls._build(
            message_id=lower.get("message-id", ""),
            sender=address,
            subject=lower["subject"],
            date=lower.get("date", ""),
            text=lower.get("body-plain", ""),
            html=lower.get("body-html", ""),
        )

    @classmethod
    def from_eml(cls, raw: bytes) -> "InboundEmail":
        msg = message_from_bytes(raw, policy=policy.default)
        plain = msg.get_body(preferencelist=("plain",))
        html = msg.get_body(preferencelist=("html",))
        return cls._build(
            message_id=str(msg.get("Message-ID", "")),
            sender=parseaddr(str(msg.get("From", "")))[1],
            subject=str(msg.get("Subject", "")),
            date=str(msg.get("Date", "")),
            text=plain.get_content() if plain else "",
            html=html.get_content() if html else "",
        )

    @classmethod
    def _build(cls, *, message_id: str, sender: str, subject: str, date: str,
               text: str, html: str) -> "InboundEmail":
        subject = " ".join(subject.split())  # unfold; also keeps newlines out of headers
        if not message_id.strip():
            digest = hashlib.sha256("\0".join((sender, subject, date, text, html)).encode())
            message_id = f"sha256:{digest.hexdigest()}"
        return cls(message_id=message_id.strip(), sender=sender.lower(), subject=subject,
                   date=date, text=text, html=html)

    @property
    def body(self) -> str:
        """Readable text of the whole message."""
        return tidy(self.text) or html_to_text(self.html)

    @property
    def reply_text(self) -> str:
        """Only what the sender typed, without the message they replied to."""
        body = self.body
        match = QUOTE_RE.search(body)
        return body[: match.start()].strip() if match else body


class _TextExtractor(HTMLParser):
    SKIP = {"style", "script", "head", "title"}
    BLOCK = {"p", "div", "br", "tr", "li", "table", "h1", "h2", "h3", "h4", "hr", "blockquote"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.skipping: str | None = None

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if self.skipping is None and tag in self.SKIP:
            self.skipping = tag
        elif tag in self.BLOCK:
            self.parts.append("\n")
        elif tag == "td":
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag == self.skipping:
            self.skipping = None
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.skipping is None:
            self.parts.append(" ".join(data.split("\n")))


def html_to_text(html: str) -> str:
    parser = _TextExtractor()
    parser.feed(html)
    parser.close()
    return tidy("".join(parser.parts))


def tidy(text: str) -> str:
    """Collapse layout whitespace and drop the invisible padding in newsletters."""
    lines = (" ".join(line.split()) for line in INVISIBLE_RE.sub("", text).splitlines())
    return "\n".join(line for line in lines if line)
