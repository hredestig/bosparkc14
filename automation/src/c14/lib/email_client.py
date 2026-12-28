"""Outbound mail via Proton SMTP."""

import html as html_lib
import smtplib
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from pydantic import BaseModel


class SmtpSettings(BaseModel):
    server: str
    port: int
    user: str
    token: str


class Mailer:
    def __init__(self, settings: SmtpSettings):
        self.settings = settings

    def send(self, to: str, subject: str, text: str, forwarded_html: str = "") -> None:
        """Send a mail; `forwarded_html` is shown below the text."""
        cfg = self.settings
        msg = EmailMessage()
        msg["From"] = cfg.user
        msg["To"] = to
        msg["Subject"] = subject
        msg["Date"] = formatdate(localtime=True)
        msg["Message-ID"] = make_msgid(domain=cfg.user.partition("@")[2])
        msg.set_content(text)
        if forwarded_html:
            intro = html_lib.escape(text).replace("\n", "<br>\n")
            msg.add_alternative(f"<div>{intro}</div>\n<hr>\n{forwarded_html}", subtype="html")
        with smtplib.SMTP(cfg.server, cfg.port, timeout=30) as smtp:
            smtp.starttls()
            smtp.login(cfg.user, cfg.token)
            smtp.send_message(msg)
