"""Send one test email through Proton SMTP to check the credentials work.

Reads SMTP_SERVER, SMTP_PORT, SMTP_USER and SMTP_TOKEN from the environment
(e.g. via direnv and .envrc). Usage:

    python automation/scripts/smtp_smoke_test.py [recipient]

The recipient defaults to bosparkc14@proton.me.
"""

import os
import smtplib
import sys
from datetime import datetime
from email.message import EmailMessage


def main() -> None:
    recipient = sys.argv[1] if len(sys.argv) > 1 else "bosparkc14@proton.me"
    server = os.environ["SMTP_SERVER"]
    port = int(os.environ["SMTP_PORT"])
    user = os.environ["SMTP_USER"]
    token = os.environ["SMTP_TOKEN"]

    msg = EmailMessage()
    msg["From"] = user
    msg["To"] = recipient
    msg["Subject"] = f"SMTP test {datetime.now():%Y-%m-%d %H:%M}"
    msg.set_content("Testbericht van de boekingsautomatisering. Dit kan genegeerd worden.")

    with smtplib.SMTP(server, port, timeout=30) as smtp:
        smtp.starttls()
        smtp.login(user, token)
        smtp.send_message(msg)

    print(f"Sent test email from {user} to {recipient} via {server}:{port}")


if __name__ == "__main__":
    main()
