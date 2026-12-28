"""The flows on test data, with mail, S3 and the LLM faked."""

from datetime import date
from types import SimpleNamespace

import pytest
from conftest import load, payload, quoted_request

from c14.flows import booking_request as request_flow
from c14.flows import common
from c14.flows import payment_confirmation as payment_flow
from c14.flows import werelt_reply as reply_flow
from c14.lib.inbound import InboundEmail
from c14.lib.llm import LLMError, PaymentDetails, ReplyVerdict, RequestDetails
from c14.lib.reference import parse_reference
from c14.lib.routing import OWNERS_ADDRESS, PARK_ADDRESS
from c14.lib.state import Status

STAY = dict(guest_name="Anna", check_in=date(2026, 11, 27), check_out=date(2026, 11, 30),
            platform_code=None)
REQUEST = quoted_request("werelt_reply_available_1")
RECEIPT = InboundEmail(message_id="<receipt>", sender="automated@airbnb.com",
                       subject="Uitbetaling verzonden", html="<p>Bon voor Anna</p>")


@pytest.fixture(autouse=True)
def patched(monkeypatch, services):
    for module in (request_flow, reply_flow, payment_flow):
        monkeypatch.setattr(module, "load_services", lambda dry_run=False: services)


def ask(services, mail=REQUEST, **stay):
    services.llm.answer = RequestDetails(**{**STAY, **stay})
    return request_flow.booking_request.fn(payload(mail))


def reply(services, verdict="available", message_id="<reply>"):
    ref = services.store.list()[0].reference
    mail = load("werelt_reply_available_1").model_copy(
        update={"subject": f"Re: Beschikbaarheid [{ref}] — 27–30 nov 2026",
                "message_id": message_id})
    services.llm.answer = verdict and ReplyVerdict(reason="r", verdict=verdict)
    return reply_flow.werelt_reply.fn(payload(mail))


def pay(services, mail=RECEIPT, **details):
    services.llm.answer = PaymentDetails(
        **{**STAY, "guest_name": "Anna Jansen", "payment_status": "succeeded", **details})
    return payment_flow.payment_confirmation.fn(payload(mail))


def status(services):
    [booking] = services.store.list()
    return booking.status


def test_whole_cycle(services):
    assert ask(services) == status(services) == Status.WERELT_PENDING
    to, subject, _, _ = services.mailer.sent[-1]
    assert to == PARK_ADDRESS
    assert parse_reference(subject) == services.store.list()[0].reference

    assert reply(services) == status(services) == Status.WERELT_CONFIRMED
    to, subject, text, _ = services.mailer.sent[-1]
    assert to == OWNERS_ADDRESS and "ACCEPT Anna" in subject
    assert "vastgelegd" in text

    assert pay(services) == status(services) == Status.DONE
    to, _, _, html = services.mailer.sent[-1]
    assert (to, html) == (PARK_ADDRESS, "<p>Bon voor Anna</p>")
    assert len(services.mailer.sent) == 3


@pytest.mark.parametrize("name", ["airbnb_guest_message_with_request_1", "werelt_reply_available_1"])
def test_other_mail_is_ignored(services, name):
    body = payload(load(name))
    assert request_flow.booking_request.fn(body) == "ignored"
    assert reply_flow.werelt_reply.fn(body) == "ignored"
    assert services.mailer.sent == []


def test_request_delivered_twice(services):
    ask(services)
    assert ask(services) == "duplicate"
    assert len(services.mailer.sent) == 1


def test_request_resumes_after_mail_failure(services):
    services.mailer.fail = True
    with pytest.raises(OSError):
        ask(services)
    assert status(services) == Status.REQUEST
    services.mailer.fail = False
    assert ask(services) == status(services) == Status.WERELT_PENDING


def test_same_stay_requested_again(services):
    ask(services)
    again = REQUEST.model_copy(update={"message_id": "<again>"})
    assert ask(services, again) == "repeated"
    assert services.mailer.sent[-1][0] == OWNERS_ADDRESS
    # After a "no" from the park, a new request is a new question.
    reply(services, "not_available")
    assert ask(services, again) == Status.WERELT_PENDING


def test_request_not_understood(services):
    services.llm.answer = LLMError("no usable answer")
    assert request_flow.booking_request.fn(payload(REQUEST)) == "not_understood"
    assert ask(services, check_out=STAY["check_in"]) == "not_understood"
    assert {m[0] for m in services.mailer.sent} == {OWNERS_ADDRESS}
    assert services.store.list() == []


@pytest.mark.parametrize("verdict, expected, action", [
    ("not_available", Status.WERELT_DECLINED, "DECLINE"),
    ("unclear", Status.WERELT_PENDING, "READ"),
])
def test_other_replies(services, verdict, expected, action):
    ask(services)
    assert reply(services, verdict) == status(services) == expected
    assert services.mailer.sent[-1][0] == OWNERS_ADDRESS
    assert action in services.mailer.sent[-1][1]


def test_clear_reply_after_an_unclear_one(services):
    ask(services)
    reply(services, "unclear")
    assert reply(services, "available", "<reply-2>") == Status.WERELT_CONFIRMED


def test_reply_twice_and_follow_up(services):
    ask(services)
    reply(services)
    assert reply(services, None) == "duplicate"
    assert len(services.mailer.sent) == 2
    assert reply(services, None, "<later>") == "follow_up"
    assert status(services) == Status.WERELT_CONFIRMED
    assert "wrote again" in services.mailer.sent[-1][2]


def test_reply_for_unknown_booking(services, s3):
    ask(services)
    ref = services.store.list()[0].reference
    mail = load("werelt_reply_available_1").model_copy(update={"subject": f"Re: [{ref}]"})
    s3.objects.clear()
    assert reply_flow.werelt_reply.fn(payload(mail)) == "unknown_booking"
    assert services.mailer.sent[-1][0] == OWNERS_ADDRESS


@pytest.mark.parametrize("details, outcome", [
    ({"payment_status": "unclear"}, "not_paid"),
    ({"payment_status": "not_succeeded"}, "not_paid"),
    ({"guest_name": "Petra"}, "no_single_match"),
    ({"check_out": date(2026, 12, 1)}, "no_single_match"),
])
def test_payment_left_to_the_owners(services, details, outcome):
    ask(services)
    reply(services)
    assert pay(services, **details) == outcome
    assert services.mailer.sent[-1][0] == OWNERS_ADDRESS
    assert status(services) == Status.WERELT_CONFIRMED


def test_payment_before_the_park_said_yes(services):
    ask(services)
    assert pay(services) == "no_single_match"


def test_payment_twice_and_resume(services):
    ask(services)
    reply(services)
    services.mailer.fail = True
    with pytest.raises(OSError):
        pay(services)
    assert status(services) == Status.PAID
    services.mailer.fail = False
    assert pay(services) == Status.DONE
    assert pay(services) == "duplicate"


def test_dry_run_never_mails_the_park(services):
    services.dry_run = True
    ask(services)
    reply(services)
    pay(services)
    assert len(services.mailer.sent) == 3
    assert {m[0] for m in services.mailer.sent} == {OWNERS_ADDRESS}


def test_failure_hook(services, monkeypatch):
    monkeypatch.setattr(common, "load_mailer", lambda: services.mailer)
    monkeypatch.setattr(common, "url_for", lambda run: None)
    common.notify_failure(request_flow.booking_request, SimpleNamespace(name="red-fox"),
                          SimpleNamespace(message="boom"))
    assert services.mailer.sent[0][0] == OWNERS_ADDRESS and "boom" in services.mailer.sent[0][2]
