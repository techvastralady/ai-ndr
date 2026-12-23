"""Customer phrasings seen in real NDR call transcripts (2026-12-23), as a Hindi speech recogniser writes them.

Only the wording is kept here: no customer data. Each case was misunderstood before the fix."""

from datetime import date

import pytest

from app.agent.kit import get_kit
from app.agent.nlu import NLU

TODAY = date(2026, 12, 23)


@pytest.fixture(scope="module")
def nlu() -> NLU:
    return NLU(get_kit())


@pytest.mark.parametrize("text", ["यस", "ओके", "येस", "हाँ सही है", "सही है"])
def test_devanagari_english_yes(nlu: NLU, text: str) -> None:
    r = nlu.understand(text, TODAY)
    assert r.yes and not r.no


@pytest.mark.parametrize("text", ["नई", "नई नई", "नो", "no", "नहीं नहीं"])
def test_bare_no_is_only_no(nlu: NLU, text: str) -> None:
    r = nlu.understand(text, TODAY)
    assert r.no and not r.yes
    # a bare "no" must not borrow an outcome from a longer kit phrase such as "no cash"
    assert r.intent is None or get_kit().intents[r.intent].outcome is None


def test_bare_yes_does_not_update_the_address(nlu: NLU) -> None:
    r = nlu.understand("सही है", TODAY)
    assert r.intent is None or get_kit().intents[r.intent].outcome is None


def test_longer_phrases_still_win(nlu: NLU) -> None:
    assert nlu.understand("no cash", TODAY).intent == "I035"
    assert nlu.understand("address sahi hai", TODAY).intent == "I024"
    assert not nlu.understand("नई address पर भेज दो", TODAY).no  # "नई" inside a sentence can mean "new"


def test_wrong_number_in_devanagari(nlu: NLU) -> None:
    r = nlu.understand("रॉंग नंबर", TODAY)
    assert get_kit().intents[r.intent].outcome == "WRONG_NUMBER"  # type: ignore[index]


@pytest.mark.parametrize("text", ["कौन सा प्रोडक्ट है", "konsa product hai"])
def test_which_product_is_an_order_question(nlu: NLU, text: str) -> None:
    assert nlu.understand(text, TODAY).intent == "I069"


@pytest.mark.parametrize(
    ("text", "outcome"),
    [
        ("रिचेजुल करो", "REATTEMPT_CONFIRMED"),  # "reschedule karo" as the recogniser spells it
        ("मिल गई है वो", "ALREADY_DELIVERED"),
        ("I want a open packet Delivery.", "REATTEMPT_CONFIRMED"),  # open-box delivery (kit I049)
        ("इंदी नहीं, मदाम.", "HUMAN_TRANSFER"),  # does not speak Hindi -> team in their language
        ("कंफर्म बाद में बोलेंगे", "CALLBACK"),
    ],
)
def test_real_answers_to_the_reschedule_question(nlu: NLU, text: str, outcome: str) -> None:
    r = nlu.understand(text, TODAY)
    assert r.intent and get_kit().intents[r.intent].outcome == outcome


def test_yeah_okay_is_yes(nlu: NLU) -> None:
    assert nlu.understand("या, ओकी", TODAY).yes
