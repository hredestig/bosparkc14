"""Prompts on the example mails, against the real Claude Haiku."""

import os
from datetime import date

import anthropic
import pytest
from conftest import load, quoted_request

from c14.lib.llm import LLM

pytestmark = pytest.mark.skipif(not os.environ.get("ANTHROPIC_API_KEY"),
                                reason="ANTHROPIC_API_KEY is not set")


@pytest.fixture(scope="module")
def llm():
    return LLM(anthropic.Anthropic())


@pytest.mark.parametrize("name, guest, check_in, check_out", [
    ("werelt_reply_available_1", "Anna", date(2026, 11, 27), date(2026, 11, 30)),
    ("werelt_reply_available_2", "Pavel", date(2026, 9, 5), date(2026, 9, 8)),
    ("werelt_reply_available_3", "Kevin", date(2026, 11, 6), date(2026, 11, 9)),
    ("werelt_reply_available_4", "Ravi", date(2025, 8, 1), date(2025, 8, 4)),
    ("werelt_reply_conditional", "Youssef", date(2026, 8, 10), date(2026, 8, 13)),
])
def test_extract_request(llm, name, guest, check_in, check_out):
    found = llm.extract_request("airbnb", quoted_request(name))
    assert (found.guest_name, found.check_in, found.check_out) == (guest, check_in, check_out)


@pytest.mark.parametrize("name, verdict", [
    ("werelt_reply_available_1", "available"),
    ("werelt_reply_available_2", "available"),
    ("werelt_reply_available_3", "available"),
    ("werelt_reply_available_4", "available"),
    ("werelt_reply_available_natuurhuisje", "available"),
    ("werelt_reply_conditional", "unclear"),
])
def test_classify_reply(llm, name, verdict):
    assert llm.classify_reply(load(name)).verdict == verdict


@pytest.mark.parametrize("text, verdict", [
    ("Helaas, de woning is die periode al verhuurd.", "not_available"),
    ("Goedemorgen, C14 is dan niet meer vrij.", "not_available"),
    ("Alleen de eerste twee nachten zijn nog vrij.", "unclear"),
    ("Voor hoeveel personen is het?", "unclear"),
    ("Dank voor uw bericht, wij antwoorden zo snel mogelijk.", "unclear"),
])
def test_classify_written_replies(llm, text, verdict):
    """Invented texts, until there is a real refusal in tests/data."""
    mail = load("werelt_reply_available_1").model_copy(update={"text": text, "html": ""})
    assert llm.classify_reply(mail).verdict == verdict
