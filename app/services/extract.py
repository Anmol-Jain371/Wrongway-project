"""Rule-based extraction from a spoken report.

This is deliberately NOT a language model. It is a transparent keyword table
for English, Kannada and Hindi. The UI shows the result as an editable
suggestion, and every stored report carries method="rule_based" so nothing
pretends to be AI inference.
"""

from __future__ import annotations

import re

CATEGORY_LABELS = {
    "wrong_way": "Wrong-way driving",
    "wrong_side_parking": "Wrong-side parking",
    "signal_violation": "Signal violation",
    "dangerous_driving": "Dangerous driving",
    "other": "Other",
}

# Order matters: the first category with a hit wins.
CATEGORY_KEYWORDS: list[tuple[str, list[str]]] = [
    (
        "wrong_way",
        [
            "wrong way",
            "wrong side",
            "wrong direction",
            "wrong-side",
            "one way",
            "one-way",
            "opposite direction",
            "against traffic",
            "ಎದುರು ದಿಕ್ಕು",
            "ಎದುರು ದಿಕ್ಕಿನಲ್ಲಿ",
            "ತಪ್ಪು ದಿಕ್ಕು",
            "ತಪ್ಪು ದಿಕ್ಕಿನಲ್ಲಿ",
            "ತಪ್ಪು ದಿಕ್ಕಿನ",
            "ಒನ್ ವೇ",
            "गलत दिशा",
            "उल्टी तरफ",
            "उल्टी दिशा",
            "विपरीत दिशा",
            "एक तरफ",
        ],
    ),
    (
        "wrong_side_parking",
        [
            "no parking",
            "wrong side parking",
            "parked in the middle",
            "double parked",
            "ಪಾರ್ಕಿಂಗ್",
            "गलत पार्किंग",
            "नो पार्किंग",
        ],
    ),
    (
        "signal_violation",
        [
            "jumped the signal",
            "jumping the signal",
            "jumped the light",
            "jump the signal",
            "jumping signal",
            "jump signal",
            "red light",
            "signal jump",
            "breaking the signal",
            "running the red light",
            "ಸಿಗ್ನಲ್",
            "ಜಂಪ್",
            "लाल बत्ती",
            "सिग्नल",
            "रेड लाइट",
        ],
    ),
    (
        "dangerous_driving",
        [
            "rash driving",
            "overtaking",
            "speeding",
            "zigzag",
            "racing",
            "wheelie",
            "ವೇಗ",
            "ಅಪಘಾತ",
            "तेज़",
            "रैश",
            "ओवरटेक",
        ],
    ),
]

VEHICLE_KEYWORDS: list[tuple[str, list[str]]] = [
    ("two_wheeler", ["bike", "bikes", "motorcycle", "motorcycles", "scooter", "scooters",
                     "two wheeler", "two-wheeler", "two wheelers", "ಬೈಕ್", "ಬೈಕು", "ಸ್ಕೂಟರ್",
                     "गाली", "बाइक", "स्कूटर", "दोपहिया", "मोटरसाइकिल"]),
    ("car", ["car", "cars", "taxi", "jeep", "ಕಾರ್", "ಕಾರು", "कार", "टैक्सी"]),
    ("auto", ["auto", "autos", "autorickshaw", "rickshaw", "ಆಟೋ", "ಆಟೋ ರಿಕ್ಷಾ", "ऑटो", "रिक्शा"]),
    ("bus", ["bus", "buses", "ಬಸ್", "बस"]),
    ("truck", ["truck", "trucks", "lorry", "lorries", "ಟ್ರಕ್", "ಟ್ರಕ್ಮ್", "ट्रक", "लॉरी"]),
]

_LOCATION_PATTERNS = [
    re.compile(r"\b(?:near|at|opposite|behind|beside|close to|around)\s+([^.,;!?]{2,60})", re.I),
]

# Postposition-style markers: the place name comes BEFORE the marker.
_LOCATION_MARKERS = (
    "ಹತ್ತಿರ", "ಬಳಿ", "ಸಮೀಪ", "ಎದುರು",
    "के पास", "के सामने", "के नज़दीक", "के करीब", "नज़दीक",
)

# A location phrase usually ends where the next clause starts.
_CLAUSE_BREAK = re.compile(r"\b(?:and|which|but|that|because|when|while|who|then)\b", re.I)

_TRAILING_NOISE = re.compile(
    r"\b(?:coming|going|driving|moving|please|now|today|yesterday|fast|slowly)\b.*$", re.I
)


def _latin_hit(text: str, keyword: str) -> bool:
    if any("\u0900" <= ch <= "\u097F" or "\u0C80" <= ch <= "\u0CFF" for ch in keyword):
        return keyword in text
    return re.search(rf"\b{re.escape(keyword)}\b", text, re.I) is not None


def extract_category(text: str) -> str:
    for category, keywords in CATEGORY_KEYWORDS:
        if any(_latin_hit(text, kw) for kw in keywords):
            return category
    return "other"


def extract_vehicles(text: str) -> list[str]:
    found = [name for name, keywords in VEHICLE_KEYWORDS if any(_latin_hit(text, kw) for kw in keywords)]
    return found or ["unknown"]


def _clean_phrase(phrase: str) -> str | None:
    phrase = _CLAUSE_BREAK.split(phrase)[0]
    phrase = _TRAILING_NOISE.sub("", phrase).strip(" ,.-")
    phrase = re.sub(r"^(?:the|a|an)\s+", "", phrase, flags=re.I)
    words = phrase.split()
    if len(words) > 6:
        phrase = " ".join(words[:6])
    return phrase[:120] if len(phrase) >= 3 else None


def extract_location_label(text: str) -> str | None:
    for pattern in _LOCATION_PATTERNS:
        match = pattern.search(text)
        if match:
            phrase = _clean_phrase(match.group(1))
            if phrase:
                return phrase

    # Kannada / Hindi: take the words preceding the first postposition.
    earliest_index = None
    for marker in _LOCATION_MARKERS:
        index = text.find(marker)
        if index > 0 and (earliest_index is None or index < earliest_index):
            earliest_index = index
    if earliest_index is None:
        return None

    words = text[:earliest_index].strip(" ,.-").split()
    if not words:
        return None
    return _clean_phrase(" ".join(words[-6:]))


def extract(text: str, language: str = "en-IN") -> dict:
    category = extract_category(text)
    return {
        "category": category,
        "category_label": CATEGORY_LABELS[category],
        "vehicles": extract_vehicles(text),
        "location_label": extract_location_label(text),
        "method": "rule_based",
    }
