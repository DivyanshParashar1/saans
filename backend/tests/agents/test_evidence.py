"""Evidence must be grounded in the current caregiver turn."""

import pytest

from saans.agents.evidence import grounded_quote

FITS = "danger_signs.convulsions"
FEED = "danger_signs.cannot_drink_or_feed"
VOMIT = "danger_signs.vomits_everything"
DAYS = "cough_days"
BREATH = "red_flags.gasping_or_irregular_breathing"


@pytest.mark.parametrize(
    "text,quote,fact,value,expected",
    [
        ("He had a fit", "a fit", FITS, True, "a fit"),
        ("Vomits every feed", "vomits every feed", VOMIT, True, "Vomits every feed"),
        ("Breathing is irregular", "breathing is irregular", BREATH, True, "Breathing is irregular"),
        ("He had FITS last night.", "fits last night", FITS, True, "FITS last night"),
        ("चार दिन से खाँसी है और कल रात झटके आए", "झटके आए", FITS, True, "झटके आए"),
        ("झटके नहीं आए।", "झटके नहीं आए", FITS, False, "झटके नहीं आए"),
        ("Doodh nahi pee raha", "nahi pee raha", FEED, True, "nahi pee raha"),
        ("He can’t drink", "can't drink", FEED, True, "can’t drink"),
        ("दूध पी रही है", "दूध पी रही है", FEED, False, "दूध पी रही है"),
        ("Vomits everything", "vomits everything", VOMIT, True, "Vomits everything"),
        ("खाँसी ४ दिन से है", "4 दिन", DAYS, 4, "४ दिन"),
        ("खाँसी दो हफ़्ते से है", "दो हफ़्ते", DAYS, 14, "दो हफ़्ते"),
        ("Cough for four days", "four days", DAYS, 4, "four days"),
        ("Teen din se", "teen din", DAYS, 3, "Teen din"),
        ("No cough at all, just taking very long breaths", "No cough at all", DAYS, 0, "No cough at all"),
        (
            "Cold hands and feet",
            "cold hands and feet",
            "red_flags.cold_hands_and_feet",
            True,
            "Cold hands and feet",
        ),
    ],
)
def test_returns_verbatim_span(text, quote, fact, value, expected):
    assert grounded_quote(text, quote, fact, value) == expected


@pytest.mark.parametrize(
    "text,quote,fact,value",
    [
        ("He had fits", "had fits yesterday", FITS, True),
        ("He had fits", "had", FITS, True),
        ("He had fits", "fits", FEED, True),
        ("He had fits", "fits", FITS, 1),
        ("No fits", "fits", FITS, True),
        ("No fits", "no fits", FITS, True),
        ("झटके नहीं आए", "झटके", FITS, True),
        ("No fits", "fits", FITS, False),
        ("Maybe fits", "fits", FITS, True),
        ("He cannot drink", "drink", FEED, False),
        ("दूध नहीं पी रही", "पी रही", FEED, False),
        ("vomits occasionally", "vomits occasionally", VOMIT, True),
        ("3 days", "3 days", DAYS, 2),
        ("३ दिन", "३ दिन", DAYS, True),
        ("fever for four days", "four days", DAYS, 4),
        ("cough for 3.5 days", "5 days", DAYS, 5),
        ("दो तीन दिन से खांसी है", "तीन दिन", DAYS, 3),
        ("cough for 3-4 days", "4 days", DAYS, 4),
        ("no cough", "cough", DAYS, 0),
        ("benefits", "fits", FITS, True),
        ("yes", "yes", FITS, True),
        ("yes", "", FITS, True),
        ("he is fit", "fit", FITS, True),
        ("he is fit", "he is fit", FITS, True),
        ("vomits every morning", "vomits every morning", VOMIT, True),
        ("vomits all morning", "vomits all morning", VOMIT, True),
        ("irregular heartbeat", "irregular heartbeat", BREATH, True),
        ("no difficulty drinking", "no difficulty drinking", FEED, True),
        ("पीने में कोई दिक्कत नहीं है", "पीने में कोई दिक्कत नहीं है", FEED, True),
        ("no, he had fits", "had fits", FITS, True),
        ("no fits but had seizures earlier", "no fits", FITS, False),
        ("cough for 4 days, no cough", "no cough", DAYS, 0),
        ("blue shirt", "blue shirt", "red_flags.cyanosis", True),
        ("बच्ची हिल नहीं रही है", "हिल नहीं रही", "infant_signs.reduced_movement", False),
    ],
)
def test_rejects_unsubstantiated_chips(text, quote, fact, value):
    assert grounded_quote(text, quote, fact, value) is None


@pytest.mark.parametrize(
    "text,quote,fact",
    [
        ("She has coughing fits", "fits", FITS),
        ("He has fits of coughing", "fits of coughing", FITS),
        ("A fit of laughter", "A fit", FITS),
        ("The shirt fits him", "fits", FITS),
        ("खाँसी के दौरे आते हैं", "दौरे आते हैं", FITS),
        ("Khansi ke daure aate hain", "daure", FITS),
        ("No fever with fits", "No fever with fits", FITS),
        ("बुखार नहीं है पर झटके आए", "बुखार नहीं है पर झटके आए", FITS),
        ("No fever with cough", "No fever with cough", DAYS),
        ("She whistles while playing", "whistles", "danger_signs.stridor_when_calm"),
        ("खेलते समय सीटी बजाता है", "सीटी बजाता है", "danger_signs.stridor_when_calm"),
        ("She whistles while running", "whistles", "danger_signs.stridor_when_calm"),
        ("He keeps stopping the toy ruk ruk", "ruk ruk", BREATH),
        ("The baby has cold hands", "cold hands", "red_flags.cold_hands_and_feet"),
        ("He cannot pee", "cannot pee", FEED),
        ("Milk is very hot", "very hot", "infant_signs.abnormal_temperature"),
    ],
)
def test_disambiguation_requires_more_than_an_isolated_keyword(text, quote, fact):
    for value in (0, 3) if fact == DAYS else (True, False):
        assert grounded_quote(text, quote, fact, value) is None


@pytest.mark.parametrize(
    "text,quote,fact,value",
    [
        ("No fever but she had fits", "had fits", FITS, True),
        ("He had coughing fits, then had seizures", "had seizures", FITS, True),
        ("दौरा नहीं आया। खाँसी है।", "दौरा नहीं आया", FITS, False),
        (
            "She has noisy breathing when calm",
            "noisy breathing when calm",
            "danger_signs.stridor_when_calm",
            True,
        ),
        ("शांत रहने पर साँस में सीटी है", "शांत रहने पर साँस में सीटी है", "danger_signs.stridor_when_calm", True),
        ("Saans ruk ruk ke aati hai", "Saans ruk ruk ke aati hai", BREATH, True),
    ],
)
def test_distinct_clauses_and_explicit_context_remain_available(text, quote, fact, value):
    assert grounded_quote(text, quote, fact, value) == quote
