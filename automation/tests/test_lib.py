import smtplib
from datetime import date

import pytest
from conftest import DATA, load, payload, quoted_request

from c14.lib import templates
from c14.lib.email_client import Mailer, SmtpSettings
from c14.lib.inbound import InboundEmail
from c14.lib.parsers import check_stay
from c14.lib.reference import make_reference, parse_reference
from c14.lib.routing import Event, classify
from c14.lib.state import Booking, BookingNotFound, BookingStore, Status

REPLIES = sorted(p.stem for p in DATA.glob("werelt_reply_*.eml"))
CHATS = sorted(p.stem for p in DATA.glob("airbnb_guest_message_*.eml"))


def booking(**kw):
    return Booking(**{"reference": "BK-20261127-anna-odd-owl", "source": "airbnb",
                      "guest_name": "Anna", "check_in": date(2026, 11, 27),
                      "check_out": date(2026, 11, 30), **kw})


# --- reference

@pytest.mark.parametrize("name", ["Jan de Vries", "Zoë Müller-O'Neil", "Иван", "🎉", "x" * 200])
def test_reference_survives_a_reply_subject(name):
    ref = make_reference(name, date(2026, 4, 13))
    assert ref.startswith("BK-20260413-")
    assert parse_reference(f"RE: Antw: Beschikbaarheid [{ref}] — 13–20 apr 2026") == ref


def test_no_reference():
    assert parse_reference("Re: Lopend: boekingsaanvraag") is None


# --- inbound

@pytest.mark.parametrize("name", REPLIES)
def test_reply_text_is_only_the_parks_answer(name):
    text = load(name).reply_text
    assert 10 < len(text) < 500
    assert "Airbnb" not in text and "Natuurhuisje" not in text
    assert "bosparkc14@proton.me" not in text


def test_reply_text_plain_quote_styles():
    for quote in ("Op di 1 dec 2026 om 10:00 schreef C14 <x@y.nl>:\n> Vrij?",
                  "-------- Original Message --------\nVrij?", "> Vrij?", "Van: C14\nVrij?"):
        mail = InboundEmail(message_id="1", sender="a@b.nl", subject="s", text=f"Nee.\n\n{quote}")
        assert mail.reply_text == "Nee."


def test_payload_and_eml_agree():
    mail = load("werelt_reply_available_1")
    assert InboundEmail.from_payload(payload(mail)) == mail
    assert mail.sender == "garderen@dewerelt.nl"


def test_payload_without_message_id_gets_a_stable_one():
    body = payload(load("werelt_reply_available_1"))
    del body["payload"]["Message-Id"]
    first, second = InboundEmail.from_payload(body), InboundEmail.from_payload(body)
    assert first.message_id == second.message_id != ""


@pytest.mark.parametrize("body", [{}, {"payload": []}, {"payload": {"From": "a@b.nl"}}])
def test_bad_payload(body):
    with pytest.raises(ValueError):
        InboundEmail.from_payload(body)


# --- routing

@pytest.mark.parametrize("name", CHATS)
def test_guest_chat_is_no_event(name):
    assert classify(load(name)) is None


@pytest.mark.parametrize("name", [
    "werelt_reply_available_1", "werelt_reply_available_3", "werelt_reply_available_4",
    "werelt_reply_conditional"])
def test_airbnb_request_subjects(name):
    mail = quoted_request(name)
    assert classify(mail) is Event.BOOKING_REQUEST
    assert classify(mail.model_copy(update={"sender": "someone@example.com"})) is None


def test_question_before_booking_is_no_event():
    mail = quoted_request("werelt_reply_available_2")
    assert mail.subject.startswith("Aanvraag voor ")
    assert classify(mail) is None


def test_park_mail_needs_a_reference():
    mail = load("werelt_reply_available_1")
    assert classify(mail) is None
    subject = f"Re: Beschikbaarheid [{booking().reference}]"
    assert classify(mail.model_copy(update={"subject": subject})) is Event.WERELT_REPLY


# --- state

def test_store_round_trip(s3):
    store = BookingStore(s3)
    store.create(booking())
    assert store.get(booking().reference).guest_name == "Anna"
    with pytest.raises(Exception, match="PreconditionFailed"):
        store.create(booking())
    with pytest.raises(BookingNotFound):
        store.get("BK-20200101-x-y-z")


def test_list_skips_other_keys(s3):
    BookingStore(s3).create(booking())
    BookingStore(s3, prefix="bookings/test/").create(booking(guest_name="Test"))
    s3.objects["bookings/_smoke-test.json"] = (b'{"n": 2}', "x")
    assert [b.guest_name for b in BookingStore(s3).list()] == ["Anna"]
    assert [b.guest_name for b in BookingStore(s3, prefix="bookings/test/").list()] == ["Test"]


def test_update_keeps_a_concurrent_change(s3):
    store = BookingStore(s3)
    store.create(booking())
    ref = booking().reference
    s3.before_put = lambda: store.update(ref, lambda b: b.message_ids.append("other"))
    store.update(ref, lambda b: setattr(b, "status", Status.PAID))
    assert (store.get(ref).status, store.get(ref).message_ids) == (Status.PAID, ["other"])


# --- templates and checks

@pytest.mark.parametrize("start, end, text", [
    (date(2026, 4, 13), date(2026, 4, 20), "13–20 apr 2026"),
    (date(2026, 7, 27), date(2026, 8, 2), "27 jul – 2 aug 2026"),
    (date(2026, 12, 30), date(2027, 1, 2), "30 dec 2026 – 2 jan 2027"),
])
def test_format_period(start, end, text):
    assert templates.format_period(start, end) == text


def test_availability_check():
    subject, body = templates.availability_check(booking())
    assert parse_reference(subject) == booking().reference
    assert "Aankomst: vrijdag 27 nov 2026" in body and "Vertrek: maandag 30 nov 2026" in body


def test_check_stay():
    day = date(2026, 5, 1)
    assert check_stay("Anna", day, date(2026, 5, 4)) is None
    assert check_stay(" ", day, date(2026, 5, 4))
    assert check_stay("Anna", day, day)
    assert check_stay("Anna", day, date(2027, 5, 4))


# --- outbound mail

def test_mailer(monkeypatch):
    sent = []

    class SMTP:
        def __init__(self, *args, **kw): sent.append(args)
        def __enter__(self): return self
        def __exit__(self, *exc): pass
        def starttls(self): sent.append("tls")
        def login(self, *args): sent.append(args)
        def send_message(self, msg): sent.append(msg)

    monkeypatch.setattr(smtplib, "SMTP", SMTP)
    mailer = Mailer(SmtpSettings(server="s", port=587, user="info@bosparkc14.nl", token="t"))
    mailer.send("a@example.com", "Hallo — één", "tekst <x>", "<p>bon</p>")
    assert sent[:3] == [("s", 587), "tls", ("info@bosparkc14.nl", "t")]
    msg = sent[3]
    assert (msg["To"], msg["Subject"]) == ("a@example.com", "Hallo — één")
    html = msg.get_body(("html",)).get_content()
    assert "tekst &lt;x&gt;" in html and "<p>bon</p>" in html
