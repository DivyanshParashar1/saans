from datetime import date

import pytest

from saans.pipeline.record import Scrubber, hmac_key, season


@pytest.mark.parametrize(
    ("d", "expected"),
    [
        (date(2026, 12, 1), "winter"),
        (date(2026, 2, 28), "winter"),
        (date(2026, 3, 1), "summer"),
        (date(2026, 5, 31), "summer"),
        (date(2026, 6, 1), "monsoon"),
        (date(2026, 9, 30), "monsoon"),
        (date(2026, 10, 1), "post-monsoon"),
        (date(2026, 11, 30), "post-monsoon"),
    ],
)
def test_season(d, expected):
    assert season(d) == expected


def test_hmac_is_stable_and_keyed():
    assert hmac_key("s1", "visit") == hmac_key("s1", "visit")
    assert hmac_key("s1", "visit") != hmac_key("s2", "visit")
    assert "visit" not in hmac_key("s1", "visit")


def test_scrub_names_latin_and_devanagari_and_tokens():
    s = Scrubber(["Kavita Devi", "कविता देवी", "Aarav"], places=["Rampur"])
    out = s("Kavita ji says KAVITA DEVI brought कविता देवी and Aarav from Rampur")
    assert out == "[NAME] ji says [NAME] brought [NAME] and [NAME] from [PLACE]"


@pytest.mark.parametrize(
    "text",
    ["call 9876543210 now", "+91 98765 43210", "+919876543210", "09876543210", "98765-43210", "९८७६५४३२१०"],
)
def test_scrub_phone_numbers(text):
    out = Scrubber([])(text)
    assert "[PHONE]" in out
    assert not any(ch.isdigit() for ch in out)


def test_scrub_keeps_clinical_numbers():
    assert (
        Scrubber([])("cough for 3 days, breath rate 52, spo2 94")
        == "cough for 3 days, breath rate 52, spo2 94"
    )
