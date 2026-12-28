import io
import re
from pathlib import Path

import pytest
from botocore.exceptions import ClientError

from c14.lib.inbound import InboundEmail
from c14.lib.services import Services
from c14.lib.state import BookingStore

DATA = Path(__file__).parent / "data"


def load(name: str) -> InboundEmail:
    return InboundEmail.from_eml((DATA / f"{name}.eml").read_bytes())


def payload(mail: InboundEmail) -> dict:
    """The mail as ProxiedMail posts it."""
    return {"id": "1", "attachments": [], "payload": {
        "From": f"Someone <{mail.sender}>", "Subject": mail.subject, "Date": mail.date,
        "Message-Id": mail.message_id, "body-plain": mail.text, "body-html": mail.html}}


def quoted_request(name: str) -> InboundEmail:
    """The Airbnb request quoted in a park reply; stands in for a real request example."""
    reply = load(name)
    body = reply.body
    # The request starts at Airbnb's own heading; what precedes it is the thread.
    start = re.search(r"^(?:Reageer op|Beantwoord de aanvraag)", body, re.MULTILINE)
    return InboundEmail(message_id=f"<request-{name}>", sender="automated@airbnb.com",
                        subject=reply.subject.removeprefix("Re: "), date=reply.date,
                        text=body[start.start():])


class FakeS3:
    """The few S3 calls the store makes, conditional writes included."""

    def __init__(self):
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.writes = 0
        self.before_put = None

    def put_object(self, *, Bucket, Key, Body, ContentType, IfMatch=None, IfNoneMatch=None):
        if self.before_put:
            hook, self.before_put = self.before_put, None
            hook()
        current = self.objects.get(Key)
        if (IfNoneMatch == "*" and current) or (IfMatch and (not current or current[1] != IfMatch)):
            raise ClientError({"Error": {"Code": "PreconditionFailed"}}, "PutObject")
        self.writes += 1
        self.objects[Key] = (Body, f'"{self.writes}"')

    def get_object(self, *, Bucket, Key):
        if Key not in self.objects:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        body, etag = self.objects[Key]
        return {"Body": io.BytesIO(body), "ETag": etag}

    def get_paginator(self, name):
        assert name == "list_objects_v2"
        return self

    def paginate(self, *, Bucket, Prefix):
        for key in sorted(k for k in self.objects if k.startswith(Prefix)):
            yield {"Contents": [{"Key": key}]}  # one per page
        yield {}


class FakeMailer:
    def __init__(self):
        self.sent = []
        self.fail = False

    def send(self, to, subject, text, forwarded_html=""):
        if self.fail:
            raise OSError("smtp down")
        self.sent.append((to, subject, text, forwarded_html))


class FakeLLM:
    """Returns (or raises) what the test puts in `answer`."""

    answer = None

    def _reply(self, *args):
        if isinstance(self.answer, Exception):
            raise self.answer
        assert self.answer is not None, "the LLM should not have been called"
        return self.answer

    extract_request = extract_payment = classify_reply = _reply


@pytest.fixture
def s3():
    return FakeS3()


@pytest.fixture
def services(s3):
    return Services(mailer=FakeMailer(), store=BookingStore(s3), llm=FakeLLM())
