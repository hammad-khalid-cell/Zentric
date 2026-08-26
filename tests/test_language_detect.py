import pytest
from app.core.language_detect import detect_language, has_language_signal


def test_plain_english_is_english():
    assert detect_language("Where is my order? It's very late.") == "english"


def test_roman_urdu_keyword_is_detected():
    assert detect_language("mera parcel kab tak aayega") == "roman_urdu"


def test_mixed_message_with_urdu_marker_is_roman_urdu():
    assert detect_language("bhai yeh delivery abhi tak nahi aai, kab milegi?") == "roman_urdu"


def test_word_boundary_does_not_false_positive():
    # "der" (roman urdu for "late") must not match inside "order" or "delivered"
    assert detect_language("Please check the order status, it was delivered yesterday.") == "english"


# --- messages that carry no language at all ---------------------------------
#
# Found live: a customer held an entire conversation in Roman Urdu, sent a bare tracking
# number, and got one English reply back in the middle of it. `detect_language` is binary
# and must answer, so it called `trk47901` "english" — fine when averaging a reach metric
# over thousands of rows, wrong when the answer is used as an instruction to mirror.


@pytest.mark.parametrize("text", [
    "trk47901", "TRK47901", "  TRK12345  ", "12345", "TRK12345.", "",
])
def test_a_bare_identifier_has_no_language_to_mirror(text):
    assert has_language_signal(text) is False


@pytest.mark.parametrize("text", [
    "Meri delivery late kyun hai?",
    "Can you send it tomorrow?",
    "ok",
    "TRK12345 ka status kya hai?",   # identifier plus real words
])
def test_a_message_with_words_does_carry_a_language(text):
    assert has_language_signal(text) is True


def test_the_signal_check_is_independent_of_which_language_it_is():
    """It answers 'is there a language here', not 'which one' — those are separate
    questions, and conflating them is what produced the English reply."""
    assert has_language_signal("Mera parcel kahan hai") is True
    assert has_language_signal("Where is my parcel") is True
    assert has_language_signal("TRK99999") is False
