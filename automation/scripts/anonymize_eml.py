"""Turn a raw email export into an anonymized, readable test-data file.

The repo is public, so real exports stay in the git-ignored
automation/tests/data/raw/ and only the output of this script is committed.

What it does:
- keeps only the headers the flows care about (From, To, Cc, Reply-To,
  Subject, Date, Message-ID, In-Reply-To, References); drops routing,
  authentication and X- headers, which carry personal addresses;
- keeps the text/plain and text/html bodies, drops images and attachments;
- replaces real values from a replacements file (case-insensitive, whole
  words, keeping the original's capitalisation);
- replaces any email address not in ALLOWED_ADDRESSES with
  personN@example.com and phone numbers with a fixed fake number;
- replaces image URLs (guest profile photos) with a placeholder and strips
  query strings and fragments from other URLs (tracking tokens, user ids);
- replaces Airbnb chat-thread ids in links with a fixed fake id;
- refuses to write the output if any real value is still present.

Usage:
    python automation/scripts/anonymize_eml.py RAW.eml OUT.eml \
        [--replacements automation/tests/data/raw/replacements.json]
"""

import argparse
import json
import re
import sys
from email import message_from_bytes, policy
from email.message import EmailMessage
from pathlib import Path

DEFAULT_REPLACEMENTS = Path(__file__).resolve().parents[1] / "tests/data/raw/replacements.json"

KEEP_HEADERS = ("From", "To", "Cc", "Reply-To", "Subject", "Date",
                "Message-ID", "In-Reply-To", "References")
ID_HEADERS = {"Message-ID", "In-Reply-To", "References"}  # machine ids, kept as-is

# Addresses that are part of the process, not personal data.
ALLOWED_ADDRESSES = {
    "garderen@dewerelt.nl",
    "bosparkc14@proton.me",
    "info@bosparkc14.nl",
    "automated@airbnb.com",
    "express@airbnb.com",
    "bookings@e.nature.house",
}

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
IMAGE_URL_RE = re.compile(r"https?://[^\s\"'<>]+\.(?:jpe?g|png|gif|webp)(?:\?[^\s\"'<>]*)?", re.IGNORECASE)
PLACEHOLDER_IMAGE = "https://example.com/image.png"
AIRBNB_THREAD_RE = re.compile(r"(/hosting/thread/)\d+")  # chat thread ids
URL_QUERY_RE = re.compile(r"(https?://[^\s\"'<>?#]+)[?#][^\s\"'<>]*")
PHONE_RE = re.compile(r"(?<![\w+])(?=[\d\s+-]*\d{3})(?:\+31|0031|0)[\s-]?(?:6|[1-9]\d{1,2})(?:[\s-]?\d){6,8}(?!\w)")
FAKE_PHONE = "+31 6 12345678"


def match_case(template: str, value: str) -> str:
    if template.isupper():
        return value.upper()
    if template.islower():
        return value.lower()
    if template[:1].isupper():
        return value[:1].upper() + value[1:]
    return value


class Anonymizer:
    def __init__(self, replacements: dict[str, str]):
        self.replacements = {k: v for k, v in replacements.items() if not k.startswith("_")}
        keys = sorted(self.replacements, key=len, reverse=True)
        self.words_re = (re.compile(r"(?<!\w)(" + "|".join(map(re.escape, keys)) + r")(?!\w)",
                                    re.IGNORECASE) if keys else None)
        self.lookup = {k.lower(): v for k, v in self.replacements.items()}
        self.address_map: dict[str, str] = {}

    def _address(self, m: re.Match) -> str:
        addr = m.group(0)
        if addr.lower() in ALLOWED_ADDRESSES or addr.lower().endswith("@example.com"):
            return addr
        key = addr.lower()
        if key not in self.address_map:
            self.address_map[key] = f"person{len(self.address_map) + 1}@example.com"
        return self.address_map[key]

    def text(self, s: str) -> str:
        if self.words_re:
            s = self.words_re.sub(lambda m: match_case(m.group(0), self.lookup[m.group(0).lower()]), s)
        s = EMAIL_RE.sub(self._address, s)
        s = IMAGE_URL_RE.sub(PLACEHOLDER_IMAGE, s)  # e.g. guest profile photos
        s = URL_QUERY_RE.sub(r"\1", s)
        s = AIRBNB_THREAD_RE.sub(r"\g<1>9000000000", s)
        s = PHONE_RE.sub(FAKE_PHONE, s)
        return s

    def leftovers(self, s: str) -> list[str]:
        low = s.lower()
        return [k for k in self.replacements if k.lower() in low]


def anonymize(raw: bytes, anon: Anonymizer) -> EmailMessage:
    src = message_from_bytes(raw, policy=policy.default)
    out = EmailMessage(policy=policy.SMTP)
    for name in KEEP_HEADERS:
        value = src.get(name)
        if value is not None:
            out[name] = str(value) if name in ID_HEADERS else anon.text(str(value))

    plain = src.get_body(preferencelist=("plain",))
    html = src.get_body(preferencelist=("html",))
    if plain is not None:
        out.set_content(anon.text(plain.get_content()), cte="quoted-printable")
    if html is not None:
        html_text = anon.text(html.get_content())
        if plain is not None:
            out.add_alternative(html_text, subtype="html", cte="quoted-printable")
        else:
            out.set_content(html_text, subtype="html", cte="quoted-printable")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("raw", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--replacements", type=Path, default=DEFAULT_REPLACEMENTS)
    args = ap.parse_args()

    anon = Anonymizer(json.loads(args.replacements.read_text(encoding="utf-8")))
    msg = anonymize(args.raw.read_bytes(), anon)
    data = msg.as_bytes()

    # Check the decoded text too, not just the encoded bytes.
    decoded = "\n".join(str(v) for v in msg.values())
    for part in msg.walk():
        if part.get_content_maintype() == "text":
            decoded += "\n" + part.get_content()
    left = anon.leftovers(decoded)
    if left:
        print(f"Not written: still contains {left}", file=sys.stderr)
        return 1

    args.out.write_bytes(data)
    print(f"Wrote {args.out} ({len(data)} bytes, was {args.raw.stat().st_size})")
    if anon.address_map:
        print("Replaced addresses:", ", ".join(f"{k} -> {v}" for k, v in anon.address_map.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
