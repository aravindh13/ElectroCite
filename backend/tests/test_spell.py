"""Spelling correction: confident fixes only, technical terms untouched."""

from app.spell import correct, vocabulary

VOCAB = vocabulary([
    "the difference between alternating current and direct current " * 3,
    "voltage voltages current currents resistance resistances capacitor capacitors explain",
    "kirchhoff law ohm ohms zener diode transistor transistors between",
    "mile mile mile",
    "and " * 100,  # common enough for the 3-letter swap
])


def test_misspellings_are_fixed():
    assert correct("difrence betwenn AC nad DC man", VOCAB)[0] == "difference between AC and DC"
    assert correct("Explian the curent in a capacitr", VOCAB)[0] == (
        "Explain the current in a capacitor"
    )


def test_possessives_are_restored():
    assert correct("Explain Ohms law", VOCAB)[0] == "Explain Ohm's law"
    assert correct("state kirchoffs current law", VOCAB)[0] == "state Kirchhoff's current law"


def test_technical_tokens_are_never_touched():
    q = "What is VCE(sat) for a 2N3904 with hFE of 100 and V_CE = 5 V? AC DC kΩ β"
    assert correct(q, VOCAB) == (q, {})


def test_correct_questions_are_unchanged():
    q = "Explain the difference between voltage and current"
    assert correct(q, VOCAB) == (q, {})


def test_uncertain_words_are_kept_and_reported():
    text, uncertain = correct("explain zenor diodes on a mobile", VOCAB)
    assert "zenor" in text and "mobile" in text  # 0.80 similarity is not enough to replace
    assert uncertain["zenor"] == ["zener"] and uncertain["mobile"] == ["mile"]


def test_short_words_only_get_letter_swaps():
    assert correct("ohm nad tha AC", VOCAB)[0] == "ohm and tha AC"  # "tha" is no swap of a word


def test_trailing_chat_filler_is_dropped_only_at_the_end():
    assert correct("explain the diode please!", VOCAB)[0] == "explain the diode"
    assert correct("a man on a mile", VOCAB)[0] == "a man on a mile"


def test_british_spellings_are_left_alone():
    vocab = VOCAB + vocabulary(["color analyze"])
    q = "analyse the colour bands"
    assert correct(q, vocab)[0] == q
