from datagen.util import (
    devanagari_ratio,
    extract_json,
    find_near_duplicates,
    jaccard,
    shingles,
    stable_hash,
    to_ascii_digits,
)


def test_extract_plain():
    assert extract_json('{"a": 1}') == {"a": 1}


def test_extract_fenced_with_chatter():
    text = 'Sure! Here you go:\n```json\n{"complaint": "bukhar hai"}\n```\nHope that helps.'
    assert extract_json(text) == {"complaint": "bukhar hai"}


def test_extract_unlabelled_fence_and_trailing_comma():
    assert extract_json('```\n{"a": [1, 2,], "b": 2,}\n```') == {"a": [1, 2], "b": 2}


def test_extract_braces_inside_strings():
    text = 'noise {"complaint": "kya {hua} hai }"} trailing'
    assert extract_json(text) == {"complaint": "kya {hua} hai }"}


def test_extract_skips_think_block_and_earlier_junk_object():
    text = '<think>maybe {"x": 1} is the answer</think> {oops} {"ok": true}'
    assert extract_json(text) == {"ok": True}


def test_extract_devanagari_and_failures():
    assert extract_json('{"c": "बच्चे को खाँसी"}') == {"c": "बच्चे को खाँसी"}
    assert extract_json("no json here") is None
    assert extract_json('{"unterminated": "x') is None
    assert extract_json("") is None
    assert extract_json("[1, 2, 3]") is None  # arrays are not objects


def test_devanagari_ratio():
    assert devanagari_ratio("बच्चे को बुखार है") > 0.99
    assert devanagari_ratio("bachche ko bukhar hai") == 0.0
    assert 0.2 < devanagari_ratio("बच्चे को fever hai") < 0.8
    assert devanagari_ratio("12 34 ।") == 0.0
    assert to_ascii_digits("३ बार") == "3 बार"


def test_stable_hash_deterministic():
    assert stable_hash("a", 1) == stable_hash("a", 1) != stable_hash("a", 2)


def test_near_duplicates():
    a = "bachche ko teen din se khansi hai aur bukhar bhi hai doodh nahi pee raha"
    b = "bachche ko teen din se khansi hai aur bukhar bhi hai doodh nahi pee raha."  # near-identical
    c = "mera bachcha bahut sust hai aur saans tez chal rahi hai kal raat se jhatke bhi aaye"
    dropped = find_near_duplicates([a, c, b], 0.85)
    assert dropped == {2: 0}
    assert find_near_duplicates([a, c], 0.85) == {}
    assert jaccard(shingles(a), shingles(b)) > 0.9 > jaccard(shingles(a), shingles(c))
