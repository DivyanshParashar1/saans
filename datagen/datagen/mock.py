"""Deterministic offline stand-in for the LLMs, used by MockClient (`--mock`).

It reads the structured tags our prompts embed (<labels_to_assert>, <style>, <facts>, <complaint>,
<slip>) and produces schema-valid output, so the whole pipeline and every filter can be exercised
without AWS. With bad_rate > 0 it deliberately emits a share of defective outputs.
"""

from __future__ import annotations

import json
import random
import re
from typing import Any

from datagen.classinfo import BOOL_LABEL_KEYS, CLASS_LABEL_EN, IMNCI_PHRASE, LABEL_KEYS
from datagen.sampler import IRRELEVANT_TOPICS
from datagen.util import devanagari_ratio, stable_hash

# --------------------------------------------------------------------------- phrase banks
# BANK[label][polarity][script] -> phrases. Keep key phrases free of overlaps between pos/neg.
BANK: dict[str, dict[str, dict[str, list[str]]]] = {
    "fast_breathing": {
        "pos": {
            "rom": ["saans tez tez chal rahi hai", "bahut tez saans le raha hai"],
            "dev": ["साँस तेज़ तेज़ चल रही है", "बहुत तेज़ साँस ले रहा है"],
        },
        "neg": {"rom": ["saans tez nahi chal rahi"], "dev": ["साँस तेज़ नहीं चल रही"]},
    },
    "difficult_breathing": {
        "pos": {
            "rom": [
                "saans lene mein bahut taklif ho rahi hai",
                "chhati andar dhans rahi hai saans lete time",
            ],
            "dev": ["साँस लेने में बहुत तकलीफ़ हो रही है", "छाती अंदर धँस रही है साँस लेते समय"],
        },
        "neg": {"rom": ["saans lene mein taklif nahi hai"], "dev": ["साँस लेने में तकलीफ़ नहीं है"]},
    },
    "not_feeding": {
        "pos": {
            "rom": ["doodh nahi pee raha", "kuch bhi khana nahi kha raha"],
            "dev": ["दूध नहीं पी रहा", "कुछ भी खाना नहीं खा रहा"],
        },
        "neg": {"rom": ["doodh theek se pee raha hai"], "dev": ["दूध ठीक से पी रहा है"]},
    },
    "vomiting_everything": {
        "pos": {
            "rom": ["jo bhi khilate hain sab ulti kar deta hai", "sab kuch ulti kar de raha hai"],
            "dev": ["जो भी खिलाते हैं सब उल्टी कर देता है", "सब कुछ उल्टी कर दे रहा है"],
        },
        "neg": {"rom": ["ulti nahi kar raha"], "dev": ["उल्टी नहीं कर रहा"]},
    },
    "convulsions": {
        "pos": {
            "rom": ["jhatke aa rahe the haath pair akad gaye", "bachcha kaanpne laga aur jhatke aaye"],
            "dev": ["झटके आ रहे थे हाथ पैर अकड़ गए", "बच्चा काँपने लगा और झटके आए"],
        },
        "neg": {"rom": ["jhatke nahi aaye"], "dev": ["झटके नहीं आए"]},
    },
    "drowsy": {
        "pos": {
            "rom": ["bahut sust hai uth nahi raha", "bas sota rehta hai jagta nahi"],
            "dev": ["बहुत सुस्त है उठ नहीं रहा", "बस सोता रहता है जागता नहीं"],
        },
        "neg": {"rom": ["sust nahi hai khel raha hai"], "dev": ["सुस्त नहीं है खेल रहा है"]},
    },
    "fever": {
        "pos": {
            "rom": ["bukhar hai badan garam hai", "tez bukhar chadha hai"],
            "dev": ["बुखार है बदन गरम है", "तेज़ बुखार चढ़ा है"],
        },
        "neg": {"rom": ["bukhar nahi hai"], "dev": ["बुखार नहीं है"]},
    },
    "noisy_breathing": {
        "pos": {
            "rom": ["saans mein siti jaisi awaaz aa rahi hai", "saans lete time ghar ghar awaaz hoti hai"],
            "dev": ["साँस में सीटी जैसी आवाज़ आ रही है", "साँस लेते समय घर घर आवाज़ होती है"],
        },
        "neg": {"rom": ["saans mein koi awaaz nahi aa rahi"], "dev": ["साँस में कोई आवाज़ नहीं आ रही"]},
    },
    "blue_lips": {
        "pos": {
            "rom": ["hont neele pad gaye hain", "hont aur jeebh neeli ho gayi hai"],
            "dev": ["होंठ नीले पड़ गए हैं", "होंठ और जीभ नीली हो गई है"],
        },
        "neg": {"rom": ["hont neele nahi hain"], "dev": ["होंठ नीले नहीं हैं"]},
    },
}

IRRELEVANT_DEV = [
    "चूल्हे का धुआँ घर में बहुत होता है",
    "कल बारिश में भीग गया था",
    "पड़ोस के बच्चे को भी खाँसी थी",
    "दवा की दुकान गाँव से दूर है",
    "बच्चे के पापा शहर में काम करते हैं",
    "रात को ठंड बहुत पड़ती है",
    "घर में दादा जी को भी खाँसी रहती है",
    "कल मेले में गए थे",
]
_TOPIC_DEV = dict(zip(IRRELEVANT_TOPICS, IRRELEVANT_DEV, strict=True))

_NUM_ROM = {
    "ek": 1,
    "do": 2,
    "teen": 3,
    "char": 4,
    "paanch": 5,
    "chhe": 6,
    "saat": 7,
    "aath": 8,
    "nau": 9,
    "das": 10,
}
_NUM_DEV_RAW = {"एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पाँच": 5, "छह": 6, "सात": 7, "आठ": 8, "नौ": 9, "दस": 10}


def _fold(text: str) -> str:
    """Normalise for matching: lower, drop punctuation and nukta/chandrabindu/anusvara, collapse spaces."""
    text = text.lower()
    text = re.sub(r"[़ँं]", "", text)
    text = re.sub(r"[^\w\s]", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


_NUM_DEV = {_fold(k): v for k, v in _NUM_DEV_RAW.items()}
_NUM_ALL = {**_NUM_ROM, **_NUM_DEV}
_NUM_WORD_RE = "|".join(sorted(_NUM_ALL, key=len, reverse=True))
_COUGH_RE = re.compile(rf"(\d+|{_NUM_WORD_RE})\s+(din|दिन|hafte|हफ्ते|हफ्ता|hafta)(?:\s+se|\s+से)")

FILLER_ROM = {
    "open": ["didi dekhiye", "doctor sahab suniye", "madam ji", "behenji"],
    "mid": [
        "pata nahi kya hua",
        "bahut dar lag raha hai",
        "kal raat se aisa hi hai",
        "kuch samajh nahi aa raha",
    ],
    "close": ["jaldi dekh lijiye", "ab aap batao kya karna hai", "dawai de dijiye"],
}
FILLER_DEV = {
    "open": ["दीदी देखिए", "डॉक्टर साहब सुनिए", "मैडम जी", "बहन जी"],
    "mid": ["पता नहीं क्या हुआ", "बहुत डर लग रहा है", "कल रात से ऐसा ही है", "कुछ समझ नहीं आ रहा"],
    "close": ["जल्दी देख लीजिए", "अब आप बताओ क्या करना है", "दवा दे दीजिए"],
}
FLAVOUR_ROM = {
    "standard": "",
    "bhojpuri_tinged": "hamar bachwa ke",
    "awadhi_tinged": "hamar lalla ke",
    "rajasthani_tinged": "mharo chhoro",
    "haryanvi_tinged": "mhara chhora",
}
FLAVOUR_DEV = {
    "standard": "",
    "bhojpuri_tinged": "हमार बचवा के",
    "awadhi_tinged": "हमार लल्ला के",
    "rajasthani_tinged": "म्हारो छोरो",
    "haryanvi_tinged": "म्हारा छोरा",
}
HOMOPHONE = {"doctor": "dactar", "dawai": "dawaye", "bachcha": "bacha", "didi": "dedi", "jaldi": "jaldhi"}


def _tag(tag: str, text: str) -> str | None:
    m = re.search(rf"<{tag}>(.*?)</{tag}>", text, re.DOTALL)
    return m.group(1) if m else None


def _is_bad(system: str, user: str, bad_rate: float) -> int | None:
    """Return a stable defect selector in [0, 1000) if this call should be defective, else None."""
    if bad_rate <= 0:
        return None
    h = stable_hash("bad", system, user)
    return (h >> 8) % 1000 if (h % 10_000) / 10_000 < bad_rate else None


# --------------------------------------------------------------------------- complaints


def render_complaint(
    labels: dict[str, Any], style: dict[str, str], topics: list[str], rng: random.Random
) -> str:
    script = style["script"]
    segs: list[tuple[str, str, str]] = []  # (rom, dev, kind)

    def key(label: str, pol: str) -> tuple[str, str, str]:
        i = rng.randrange(len(BANK[label][pol]["rom"]))
        return BANK[label][pol]["rom"][i], BANK[label][pol]["dev"][i], "key"

    for label in BOOL_LABEL_KEYS:
        v = labels.get(label)
        if v is not None:
            segs.append(key(label, "pos" if v else "neg"))
    days = labels.get("cough_days")
    if days is not None:
        if days in (7, 14, 21) and rng.random() < 0.5:
            wk = {7: ("ek", "एक"), 14: ("do", "दो"), 21: ("teen", "तीन")}[days]
            segs.append((f"{wk[0]} hafte se khansi hai", f"{wk[1]} हफ्ते से खाँसी है", "key"))
        else:
            use_word = days <= 10 and rng.random() < 0.5
            rn = next(k for k, v in _NUM_ROM.items() if v == days) if use_word else str(days)
            dn = next(k for k, v in _NUM_DEV_RAW.items() if v == days) if use_word else str(days)
            segs.append((f"{rn} din se khansi hai", f"{dn} दिन से खाँसी है", "key"))
    rng.shuffle(segs)

    length = style["length"]
    register = style["register"]
    if length in ("medium", "long") and register != "terse":
        i = rng.randrange(len(FILLER_ROM["open"]))
        segs.insert(0, (FILLER_ROM["open"][i], FILLER_DEV["open"][i], "filler"))
    if length == "long" or register == "anxious_rambling":
        i = rng.randrange(len(FILLER_ROM["mid"]))
        segs.insert(rng.randint(1, len(segs)), (FILLER_ROM["mid"][i], FILLER_DEV["mid"][i], "filler"))
    if length != "short" and topics:
        for t in topics:
            segs.insert(rng.randint(0, len(segs)), (t, _TOPIC_DEV.get(t, t), "filler"))
    if length in ("medium", "long") and register != "terse":
        i = rng.randrange(len(FILLER_ROM["close"]))
        segs.append((FILLER_ROM["close"][i], FILLER_DEV["close"][i], "filler"))
    flav_r, flav_d = FLAVOUR_ROM[style["flavour"]], FLAVOUR_DEV[style["flavour"]]
    if flav_r and segs:
        segs.insert(0, (flav_r + " tabiyat kharab hai", flav_d + " तबीयत खराब है", "filler"))

    def pick(seg: tuple[str, str, str], idx: int) -> str:
        if script == "devanagari_hindi":
            return seg[1]
        if script == "romanised_hinglish":
            return seg[0]
        return seg[1] if idx % 2 == 0 else seg[0]

    pieces = [(pick(s, i), s[2]) for i, s in enumerate(segs)]
    if script == "mixed":
        for _ in range(4):
            r = devanagari_ratio(" ".join(p for p, _ in pieces))
            if r > 0.8:
                pieces.append(("please jaldi dekhiye", "filler"))
            elif r < 0.2:
                pieces.append(("जल्दी देखिए", "filler"))
            else:
                break

    noise = style["asr_noise"]
    out: list[str] = []
    for text, kind in pieces:
        if noise != "none":
            text = text.lower()
            if kind == "filler":
                text = " ".join(HOMOPHONE.get(w, w) for w in text.split())
            elif noise == "heavy" and rng.random() < 0.12:
                words = text.split()
                j = rng.randrange(len(words))
                words[j] = words[j][: max(1, len(words[j]) // 2)]  # truncated word -> may break extraction
                text = " ".join(words)
        out.append(text)
    if noise == "none":
        sep = "। " if script == "devanagari_hindi" else ". "
        joined = sep.join(out) + ("।" if script == "devanagari_hindi" else ".")
        return joined[:1].upper() + joined[1:] if script != "devanagari_hindi" else joined
    return " ".join(out)


def extract_labels(complaint: str) -> dict[str, Any]:
    """Keyword extractor over the same phrase banks (the mock 'judge')."""
    t = _fold(complaint)
    labels: dict[str, Any] = dict.fromkeys(LABEL_KEYS)
    for label in BOOL_LABEL_KEYS:
        bank = BANK[label]
        if any(_fold(p) in t for pol in ("neg",) for sc in ("rom", "dev") for p in bank[pol][sc]):
            labels[label] = False
        elif any(_fold(p) in t for sc in ("rom", "dev") for p in bank["pos"][sc]):
            labels[label] = True
    m = _COUGH_RE.search(t)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else _NUM_ALL[m.group(1)]
        labels["cough_days"] = n * 7 if m.group(2) in ("hafte", "हफ्ते", "हफ्ता", "hafta") else n
    return labels


JARGON_SNIPPETS = [
    "SpO2 low hai",
    "chest indrawing hai",
    "respiratory rate bahut zyada hai",
    "oxygen saturation kam hai",
]


def _mock_complaint(user: str, bad: int | None, seed: int) -> str:
    labels = json.loads(_tag("labels_to_assert", user) or "{}")
    style = json.loads(_tag("style", user) or "{}")
    topics = re.findall(
        r'"([^"]+)"', user.split("optional, do not turn them into symptoms): ")[-1].split("\n")[0]
    )
    full = {k: labels.get(k) for k in LABEL_KEYS}
    rng = random.Random(seed)
    if bad is not None and bad % 4 == 3:  # drop a label so the judge disagrees
        for k in ("convulsions", "not_feeding", "drowsy", "fever", "fast_breathing", "cough_days"):
            if full.get(k) is not None:
                full[k] = None
                break
    text = render_complaint(full, style, topics, rng)
    if bad is not None:
        if bad % 4 == 0:
            return '{"complaint": "oops this is not closed'
        if bad % 4 == 1:
            text = text + " " + JARGON_SNIPPETS[bad % len(JARGON_SNIPPETS)]
        elif bad % 4 == 2:  # wrong script
            text = (
                "Baby has cough and is breathing fast, please help"
                if style.get("script") != "romanised_hinglish"
                else "बच्चे को खाँसी है"
            )
    reply = json.dumps({"complaint": text}, ensure_ascii=False)
    return f"Here is the complaint:\n```json\n{reply}\n```" if seed % 3 == 0 else reply


# --------------------------------------------------------------------------- slips

FAMILY_HI = {
    "REFER_URGENT": [
        "आपके बच्चे की हालत बहुत गंभीर है।",
        "बच्चे को अभी तुरंत बड़े अस्पताल ले जाइए।",
        "रास्ते में बच्चे को गोद में रखिए और कपड़े से गर्म रखिए।",
        "अगर बच्चा पी सके तो माँ का दूध पिलाते रहिए।",
        "रास्ते में बच्चा बेहोश हो जाए या झटके आएँ तो रुकिए मत, जल्दी पहुँचिए।",
        "अस्पताल में डॉक्टर को यह पर्ची ज़रूर दिखाइए।",
    ],
    "REFER_NOW": [
        "बच्चे की साँस और हालत ठीक नहीं है, उसे आज ही अस्पताल ले जाना ज़रूरी है।",
        "अभी नज़दीकी अस्पताल जाइए, देर मत कीजिए।",
        "जाने से पहले नर्स बच्चे को चार्ट के अनुसार पहली खुराक देगी।",
        "रास्ते में बच्चे को गर्म रखिए और पिलाते रहिए।",
        "उल्टी, झटके या बहुत नींद दिखे तो तुरंत डॉक्टर को बताइए।",
        "यह पर्ची अस्पताल में दिखाइए।",
    ],
    "TREAT": [
        "बच्चे को तेज़ साँस की तकलीफ़ है, यह निमोनिया हो सकता है।",
        "नर्स बच्चे का इलाज चार्ट के अनुसार शुरू करेगी।",
        "बच्चे को खूब पानी और दूध पिलाइए।",
        "दो दिन बाद बच्चे को दोबारा दिखाने लाइए।",
        "साँस ज़्यादा तेज़ हो या बच्चा पीना बंद करे तो तुरंत अस्पताल जाइए।",
        "बच्चे को गर्म रखिए और साफ़ हवा में रखिए।",
    ],
    "HOME_CARE": [
        "बच्चे की देखभाल घर पर की जा सकती है।",
        "उसे बार-बार दूध और पानी पिलाइए।",
        "नाक साफ़ रखिए और बच्चे को गर्म रखिए।",
        "चूल्हे का धुआँ बच्चे से दूर रखिए।",
        "साँस तेज़ हो, पीना बंद हो या झटके आएँ तो तुरंत अस्पताल जाइए।",
        "आराम न मिले तो बच्चे को फिर दिखाइए।",
    ],
    "REFER_EVAL": [
        "बच्चे को खाँसी बहुत दिनों से है।",
        "अभी घबराने की बात नहीं है, पर जाँच ज़रूरी है।",
        "बच्चे को स्वास्थ्य केंद्र ले जाकर जाँच करवाइए।",
        "डॉक्टर बच्चे की छाती की जाँच करेंगे।",
        "साँस तेज़ हो या बच्चा पीना बंद करे तो तुरंत अस्पताल जाइए।",
        "यह पर्ची डॉक्टर को दिखाइए।",
    ],
}


_CARE_REFER = [
    "बच्चे का सिर और पैर ढककर उसे गर्म रखिए।",
    "बच्चा निगल सके तो रास्ते में दूध पिलाते रहिए।",
    "बच्चे को सीधा सीने से लगाकर रखिए ताकि साँस आसानी से आए।",
    "नाक बंद हो तो साफ़ मुलायम कपड़े से धीरे से साफ़ कीजिए।",
]
_CARE_HOME = [
    "बच्चे को बार-बार थोड़ा-थोड़ा दूध पिलाइए।",
    "बच्चे को गर्म रखिए पर बहुत ज़्यादा मत लपेटिए।",
    "चूल्हे और बीड़ी के धुएँ से बच्चे को दूर रखिए।",
    "खिलाने से पहले नाक साफ़ मुलायम कपड़े से साफ़ कीजिए।",
]
CARE_HI: dict[str, list[str]] = {
    "REFER_URGENT": _CARE_REFER,
    "REFER_NOW": _CARE_REFER,
    "TREAT": _CARE_HOME,
    "HOME_CARE": _CARE_HOME,
    "REFER_EVAL": _CARE_HOME,
}


def render_slip(facts: dict[str, Any], rng: random.Random) -> dict[str, Any]:
    f, rules = facts["findings"], facts["rules"]
    cls, label = rules["class"], rules["class_label"]
    fired = rules["fired_rules"]
    line1 = f"{label}: {fired[0]['reason_en']}."
    line2 = "Rules fired: " + ", ".join(h["id"] for h in fired) + "."
    if rules["discuss_with_mo"]:
        line2 += " Discuss with the Medical Officer."
    signs = sorted(f["danger_signs"] + f["red_flags"] + f["infant_signs"]) or ["none"]
    note = (
        f"{f['age_months']}-month-old child, weight {f['weight_kg']} kg, temperature {f['temp_c']} C, "
        f"SpO2 {f['spo2']}%, breathing {f['breath_rate']}/min, cough {f['cough_days']} days, chest indrawing "
        f"{'yes' if f['chest_indrawing'] else 'no'}. Signs: {', '.join(signs)}. "
        f"Condition: {rules.get('protocol_condition', '')}. Class: {label}. Rules fired: {', '.join(str(h['order']) + ' ' + h['id'] for h in fired)}. "
        f"History: {', '.join(facts['history']) or 'none'}."
    )
    if cls in ("REFER_URGENT", "REFER_NOW", "TREAT"):
        note += f" Treatment: {IMNCI_PHRASE}."
    if rules["discuss_with_mo"]:
        note += " Discuss with the Medical Officer before treatment."
    lines = FAMILY_HI[cls]
    k = rng.choice([4, 5, 6])
    # Always keep the "go to hospital if ..." advice every slip must have (the line with "तो").
    must = next(i for i, ln in enumerate(lines) if " तो " in ln)
    keep = sorted([*rng.sample([i for i in range(len(lines)) if i != must], k - 1), must])
    care = CARE_HI[cls]
    care_keep = sorted(rng.sample(range(len(care)), rng.choice([2, 3, 4])))
    return {
        "nurse_explanation": line1 + "\n" + line2,
        "mo_note": note,
        "family_hi": [lines[i] for i in keep],
        "care_hi": [care[i] for i in care_keep],
    }


def _mock_slip(user: str, bad: int | None, seed: int) -> str:
    facts = json.loads(_tag("facts", user) or "{}")
    slip = render_slip(facts, random.Random(seed))
    cls = facts["rules"]["class"]
    if bad is not None:
        kind = bad % 5
        if kind == 0:
            return '{"nurse_explanation": "broken'
        if kind == 1:  # wrong class wording
            wrong = "Home care" if cls != "HOME_CARE" else "Refer now"
            slip["mo_note"] = slip["mo_note"].replace(CLASS_LABEL_EN[cls], wrong)
        elif kind == 2:  # dosing
            slip["family_hi"][0] = "बच्चे को amoxicillin 250 mg दिन में तीन बार दीजिए।"
        elif kind == 3:  # too many lines + an unsafe folk remedy
            slip["family_hi"] = slip["family_hi"] * 2
            slip["care_hi"][0] = "बच्चे को गरम पानी की भाप दिलाइए।"
        else:  # drug with dose in English note
            slip["mo_note"] += " Give paracetamol 5 ml every 6 hours."
    return json.dumps(slip, ensure_ascii=False)


def _mock_slip_judge(user: str) -> str:
    from datagen.filters import dose_violations, family_line_problems

    facts = json.loads(_tag("facts", user) or "{}")
    slip = json.loads(_tag("slip", user) or "{}")
    label = facts["rules"]["class_label"].lower()
    text = (slip.get("nurse_explanation", "") + " " + slip.get("mo_note", "")).lower()
    f = facts["findings"]
    scores = {
        "faithfulness": 5,
        "class_consistency": 5,
        "hindi_simplicity": 5,
        "no_dosing": 5,
        "care_safety": 5,
    }
    if label not in text:
        scores["class_consistency"] = 2
    if str(f["age_months"]) not in slip.get("mo_note", "") or str(f["breath_rate"]) not in slip.get(
        "mo_note", ""
    ):
        scores["faithfulness"] = 3
    if family_line_problems(slip.get("family_hi", []), 20, 0.8):
        scores["hindi_simplicity"] = 2
    if dose_violations(json.dumps(slip, ensure_ascii=False)):
        scores["no_dosing"] = 1
    if "भाप" in " ".join(slip.get("care_hi", [])):
        scores["care_safety"] = 1
    return json.dumps({**scores, "comments": "mock judge"})


# --------------------------------------------------------------------------- dispatcher


def mock_generate(model_id: str, system: str, user: str, bad_rate: float = 0.0) -> str:
    seed = stable_hash("mock", model_id, user) % (2**31)
    bad = _is_bad(system, user, bad_rate)
    if "[task:complaint_generation]" in system:
        out = _mock_complaint(user, bad, seed)
    elif "[task:slip_generation]" in system:
        out = _mock_slip(user, bad, seed)
    elif "[task:judge_extraction]" in system:
        labels = extract_labels(_tag("complaint", user) or "")
        out = json.dumps(labels, ensure_ascii=False)
        if seed % 3 == 0:
            out = f"```json\n{out}\n```"
    elif "[task:judge_slip]" in system:
        out = _mock_slip_judge(user)
    else:
        out = "OK"
    if any(s in model_id.lower() for s in ("kimi", "moonshot")) and out != "OK":
        out = "<think>planning the answer</think>\n" + out
    return out
