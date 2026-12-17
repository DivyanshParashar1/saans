"""Class display labels and the phrases a generated slip may use for each class."""

from __future__ import annotations

CLASS_LABEL_EN: dict[str, str] = {
    "REFER_URGENT": "Refer urgently",
    "REFER_NOW": "Refer now",
    "TREAT": "Treat and follow up",
    "HOME_CARE": "Home care",
    "REFER_EVAL": "Refer for evaluation",
    "OUT_OF_SCOPE": "Out of scope",
}

# Lower-case phrases that count as naming a class in English text.
CLASS_PHRASES: dict[str, tuple[str, ...]] = {
    "REFER_URGENT": ("refer urgently", "urgent referral"),
    "REFER_NOW": ("refer now", "immediate referral"),
    "TREAT": ("treat and follow up",),
    "HOME_CARE": ("home care",),
    "REFER_EVAL": ("refer for evaluation",),
}

SLIP_CLASSES = tuple(CLASS_PHRASES)  # OUT_OF_SCOPE never gets a slip
CLASSES_ORDERED = ("REFER_URGENT", "REFER_NOW", "TREAT", "HOME_CARE", "REFER_EVAL")
ALL_CLASSES = (*CLASSES_ORDERED, "OUT_OF_SCOPE")

LABEL_KEYS = (
    "fast_breathing",
    "difficult_breathing",
    "not_feeding",
    "vomiting_everything",
    "convulsions",
    "drowsy",
    "fever",
    "cough_days",
    "noisy_breathing",
    "blue_lips",
)
BOOL_LABEL_KEYS = tuple(k for k in LABEL_KEYS if k != "cough_days")
DANGER_LABEL_KEYS = ("convulsions", "not_feeding", "vomiting_everything", "drowsy", "blue_lips")

IMNCI_PHRASE = "first dose as per IMNCI chart"

# The protocol's own name for each class (IMNCI / SAANS wording). This is the "diagnosis" the slip states;
# it comes from code, never from the model.
PROTOCOL_CONDITION_EN: dict[str, str] = {
    "REFER_URGENT": "Very severe disease with a red-flag sign (needs ICU-level care)",
    "REFER_NOW": "Severe pneumonia or very severe disease",
    "TREAT": "Pneumonia",
    "HOME_CARE": "No pneumonia: cough or cold",
    "REFER_EVAL": "Cough for 14 days or more: needs evaluation (for example TB or asthma)",
}

# Vetted non-drug care actions the family may be told, per class, from IMNCI home-care and pre-referral
# advice. The model chooses and phrases from these; it must not invent others. Medicines are never advice
# for the family: any treatment is given by the health worker "as per IMNCI chart".
_DANGER_RETURN = (
    "Come back or go to hospital at once if breathing gets fast or hard, the child cannot feed, has fits, "
    "is very sleepy or the lips turn blue"
)
_ON_THE_WAY = (
    "Leave now; do not wait until morning; carry this slip",
    "Keep the child warm: cover the head and feet",
    "Keep breastfeeding or giving sips on the way if the child can swallow; never force feed",
    "Hold the child upright against your chest so breathing is easier",
    "Gently clean a blocked nose with a clean soft cloth",
    "If the child has a fit, lay the child on the side and put nothing in the mouth",
)
CARE_ACTIONS_EN: dict[str, tuple[str, ...]] = {
    "REFER_URGENT": (*_ON_THE_WAY, "Go to the hospital with intensive care, not the sub-centre"),
    "REFER_NOW": _ON_THE_WAY,
    "TREAT": (
        "Keep breastfeeding; feed small amounts more often",
        "Keep the child warm, but do not over-wrap",
        "Gently clean a blocked nose with a clean soft cloth before feeds",
        "Keep the child away from chulha smoke and bidi or cigarette smoke",
        "Come back after 2 days for follow-up, even if the child seems better",
        _DANGER_RETURN,
    ),
    "HOME_CARE": (
        "Keep breastfeeding; feed small amounts more often",
        "Keep the child warm, but do not over-wrap",
        "Gently clean a blocked nose with a clean soft cloth before feeds",
        "Keep the child away from chulha smoke and bidi or cigarette smoke",
        "Come back if the cough is not better in 5 days",
        _DANGER_RETURN,
    ),
    "REFER_EVAL": (
        "Go to the PHC in the next few days for a check-up; it is not an emergency",
        "Keep feeding the child well",
        "Keep the child away from chulha smoke and bidi or cigarette smoke",
        "Cover the mouth when coughing and keep the home airy",
        _DANGER_RETURN,
    ),
}
# Age-specific extras.
YOUNG_INFANT_ACTION = "Hold the baby skin-to-skin against the mother's chest to keep warm"  # < 2 months
OLDER_CHILD_ACTIONS = (  # >= 6 months, home classes only
    "Give extra fluids such as warm water or dal water",
)
SOOTHE_ACTION = "Warm water can soothe the throat; honey only for a child older than 1 year"  # >= 12 months


def care_actions(cls: str, age_months: int) -> list[str]:
    """Allowed family care actions for this class and age (empty for OUT_OF_SCOPE)."""
    acts = list(CARE_ACTIONS_EN.get(cls, ()))
    if not acts:
        return acts
    if age_months < 2:
        acts.insert(1, YOUNG_INFANT_ACTION)
    if cls in ("TREAT", "HOME_CARE"):
        if age_months >= 6:
            acts += OLDER_CHILD_ACTIONS
        if age_months >= 12:
            acts.append(SOOTHE_ACTION)
    return acts
