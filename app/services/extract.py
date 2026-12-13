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
            "opposite side",
            "opposite way",
            "opposite lane",
            "against traffic",
            "against one way",
            "wrong route",
            "wrong lane",
            "wrongly",
            "wrongway",
            "reverse driving",
            "reverse lane",
            "contraflow",
            "contra flow",
            "wrong side barthide",
            "wrong side baruthe",
            "eduru dikku",
            "tappu dikku",
            "ulta aa raha",
            "ulta",
            "ulti",
            "ulti disha",
            "galat disha",
            "galat side",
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
            "எதிர் திசை",
            "தவறான திசை",
            "எதிரே",
            "ఎదురు దిశ",
            "తప్పు దిశ",
            "ఎదురుగా",
            "चुकीच्या दिशेने",
            "विरुद्ध दिशेने",
            "उलट्या दिशेने",
        ],
    ),
    (
        "wrong_side_parking",
        [
            "no parking",
            "wrong side parking",
            "wrong parking",
            "footpath parking",
            "parked on footpath",
            "parked wrongly",
            "blocking lane",
            "parked in the middle",
            "double parked",
            "ಪಾರ್ಕಿಂಗ್",
            "गलत पार्किंग",
            "नो पार्किंग",
            "பார்க்கிங்",
            "పార్కింగ్",
            "पार्किंग",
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
            "jumped signal",
            "signal break",
            "signal broke",
            "red light",
            "red signal",
            "signal jump",
            "breaking the signal",
            "running the red light",
            "ಸಿಗ್ನಲ್",
            "ಜಂಪ್",
            "लाल बत्ती",
            "सिग्नल",
            "रेड लाइट",
            "சிக்னல்",
            "சிவப்பு விளக்கு",
            "సిగ్నల్",
            "ఎరుపు దీపం",
            "लाल दिवा",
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
            "வேகமாக",
            "அபாயகரமான",
            "వేగంగా",
            "ప్రమాదకర",
            "वेगाने",
            "धोकादायक",
        ],
    ),
]

VEHICLE_KEYWORDS: list[tuple[str, list[str]]] = [
    ("two_wheeler", ["bike", "bikes", "motorcycle", "motorcycles", "scooter", "scooters",
                     "scooty", "activa", "dio", "pulsar", "bullet", "splendor", "jupiter", "ktm",
                     "2 wheeler", "2-wheeler",
                     "two wheeler", "two-wheeler", "two wheelers", "ಬೈಕ್", "ಬೈಕು", "ಸ್ಕೂಟರ್",
                     "गाड़ी", "बाइक", "स्कूटर", "दोपहिया", "मोटरसाइकिल",
                     "பைக்", "இருசக்கர", "ஸ்கூட்டர்", "బైక్", "ద్విచక్ర", "స్కూటర్",
                     "दुचाकी", "बाईक", "स्कूटर"]),
    ("car", ["car", "cars", "taxi", "cab", "jeep", "suv", "sedan", "creta", "innova", "swift",
             "fortuner", "scorpio", "thar", "nexon", "baleno", "ertiga", "brezza", "dzire",
             "wagonr", "seltos", "xuv", "alto", "ಕಾರ್", "ಕಾರು", "कार", "टैक्सी",
             "கார்", "டாக்ஸி", "కారు", "టాక్సీ", "टॅक्सी"]),
    ("auto", ["auto", "autos", "autorickshaw", "rickshaw", "ಆಟೋ", "ಆಟೋ ರಿಕ್ಷಾ", "ऑटो", "रिक्शा",
              "ஆட்டோ", "ఆటో", "ऑटो", "रिक्षा"]),
    ("bus", ["bus", "buses", "bmtc", "ksrtc", "volvo", "minibus", "ಬಸ್", "बस", "பஸ்", "బస్సు", "बस"]),
    ("truck", ["truck", "trucks", "lorry", "lorries", "tipper", "tanker", "tempo", "canter",
               "ಟ್ರಕ್", "ಟ್ರಕ್ಮ್", "ट्रक", "लॉरी", "லாரி", "டிரக்", "లారీ", "ట్రక్"]),
]

_LOCATION_PATTERNS = [
    re.compile(r"\b(?:near|at|opposite|behind|beside|close to|around|outside|towards)\s+([^.,;!?]{2,60})", re.I),
]

# Postposition-style markers: the place name comes BEFORE the marker.
_LOCATION_MARKERS = (
    "ಹತ್ತಿರ", "ಬಳಿ", "ಸಮೀಪ", "ಎದುರು",
    "के पास", "के सामने", "के नज़दीक", "के करीब", "नज़दीक",
    "அருகில்", "பக்கத்தில்", "எதிரில்",
    "దగ్గర", "వద్ద", "ఎదురుగా",
    "जवळ", "समोर", "पुढे",
)

_ROMAN_MARKERS = re.compile(
    r"\b(?:hatira|hathira|pakka|mundhe|ke\s+paas|ke\s+pas|ke\s+samne|ke\s+bahar|ke\s+aage|kitta|daggara|javal|pe|par)\b",
    re.I,
)

# A location phrase usually ends where the next clause starts.
_CLAUSE_BREAK = re.compile(r"\b(?:and|which|but|that|because|when|while|who|then)\b", re.I)

_TRAILING_NOISE = re.compile(
    r"\b(?:coming|going|driving|moving|please|now|today|yesterday|fast|slowly|"
    r"around|during|at\s+\d|in\s+the\s+(?:morning|afternoon|evening|night)|at\s+night)\b.*$",
    re.I,
)


def _is_indic(text: str) -> bool:
    """Devanagari, Tamil, Telugu or Kannada — matched as substrings, no word bounds."""
    return any(
        "\u0900" <= ch <= "\u097F"
        or "\u0B80" <= ch <= "\u0BFF"
        or "\u0C00" <= ch <= "\u0C7F"
        or "\u0C80" <= ch <= "\u0CFF"
        for ch in text
    )


def _latin_hit(text: str, keyword: str) -> bool:
    if _is_indic(keyword):
        return keyword in text
    return re.search(rf"\b{re.escape(keyword)}\b", text, re.I) is not None


def extract_category(text: str) -> str:
    for category, keywords in CATEGORY_KEYWORDS:
        if any(_latin_hit(text, kw) for kw in keywords):
            return category
    return "other"


# "near the bus stop" is a landmark, not a bus. Strip these before reading vehicles.
_LANDMARK_NOISE = re.compile(
    r"\b(?:bus\s+(?:stop|stand|bay|depot)|auto\s+stand|taxi\s+stand|car\s+park(?:ing)?|"
    r"bike\s+parking|two[- ]wheeler\s+parking|lorry\s+stand|truck\s+stand)\b"
    # The same landmarks in Kannada, Hindi, Marathi, Telugu and Tamil.
    r"|ಬಸ್\s*ನಿಲ್ದಾಣ|ಬಸ್\s*ಸ್ಟಾಪ್|ಆಟೋ\s*ಸ್ಟ್ಯಾಂಡ್"
    r"|बस\s*स्टॉप|बस\s*स्टैंड|बस\s*स्थानक|ऑटो\s*स्टैंड|ऑटो\s*स्टँड"
    r"|బస్\s*స్టాప్|ఆటో\s*స్టాండ్|பஸ்\s*நிலையம்|ஆட்டோ\s*நிலையம்",
    re.I,
)


def extract_vehicles(text: str) -> list[str]:
    cleaned = _LANDMARK_NOISE.sub(" ", text)
    found = [name for name, keywords in VEHICLE_KEYWORDS if any(_latin_hit(cleaned, kw) for kw in keywords)]
    return found or ["unknown"]


def _clean_phrase(phrase: str) -> str | None:
    phrase = _CLAUSE_BREAK.split(phrase)[0]
    phrase = _TRAILING_NOISE.sub("", phrase).strip(" ,.-")
    phrase = re.sub(r"^(?:the|a|an)\s+", "", phrase, flags=re.I)
    words = phrase.split()
    if len(words) > 6:
        phrase = " ".join(words[:6])
    return phrase[:120] if len(phrase) >= 3 else None


# Known Indian corridors/cities matched directly when speakers omit prepositions
# ("Silk Board flyover wrong way", "Connaught Place wrong direction").
_KNOWN_LANDMARKS: tuple[tuple[str, str], ...] = (
    ("connaught place", "Connaught Place Delhi"),
    ("marine drive", "Marine Drive Mumbai"),
    ("bandra kurla complex", "Bandra Kurla Complex Mumbai"),
    ("hitec city", "HITEC City Hyderabad"),
    ("banjara hills", "Banjara Hills Hyderabad"),
    ("anna salai", "Anna Salai Chennai"),
    ("t nagar", "T Nagar Chennai"),
    ("fc road", "FC Road Pune"),
    ("koregaon park", "Koregaon Park Pune"),
    ("park street", "Park Street Kolkata"),
    ("ito junction", "ITO Delhi"),
    ("western express", "Western Express Highway Mumbai"),
    ("bandra", "Bandra Mumbai"),
    ("andheri", "Andheri Mumbai"),
    ("dadar", "Dadar Mumbai"),
    ("new delhi", "New Delhi"),
    ("mumbai", "Mumbai"),
    ("hyderabad", "Hyderabad"),
    ("chennai", "Chennai"),
    ("pune", "Pune"),
    ("kolkata", "Kolkata"),
    ("electronic city phase 1", "Electronic City Phase 1"),
    ("electronic city phase one", "Electronic City Phase 1"),
    ("electronic city phase 2", "Electronic City Phase 2"),
    ("electronic city phase two", "Electronic City Phase 2"),
    ("scaler campus", "Electronic City Phase 1"),
    ("electronic city", "Electronic City"),
    ("neeladri road", "Neeladri Road"),
    ("neeladri", "Neeladri Road"),
    ("silk board flyover", "Silk Board flyover"),
    ("silk board", "Silk Board junction"),
    ("marathahalli bridge", "Marathahalli bridge"),
    ("marathahalli", "Marathahalli"),
    ("hebbal flyover", "Hebbal flyover"),
    ("hebbal", "Hebbal"),
    ("outer ring road", "Outer Ring Road"),
    ("hosur road", "Hosur Road"),
    ("sarjapur road", "Sarjapur Road"),
    ("bannerghatta road", "Bannerghatta Road"),
    ("kr market", "KR Market"),
    ("k r market", "KR Market"),
    ("kengeri", "Kengeri"),
    ("jayanagar", "Jayanagar"),
    ("indiranagar", "Indiranagar"),
    ("koramangala", "Koramangala"),
    ("bellandur", "Bellandur"),
    ("hsr layout", "HSR Layout"),
    ("whitefield", "Whitefield"),
    ("tin factory", "Tin Factory"),
    ("mekhri circle", "Mekhri Circle"),
    ("domlur", "Domlur"),
    ("yeshwanthpur", "Yeshwanthpur"),
    ("majestic", "Majestic"),
    ("mg road", "MG Road"),
    ("brigade road", "Brigade Road"),
    ("ಸಿಲ್ಕ್ ಬೋರ್ಡ್", "ಸಿಲ್ಕ್ ಬೋರ್ಡ್"),
    ("ಎಲೆಕ್ಟ್ರಾನಿಕ್ ಸಿಟಿ", "ಎಲೆಕ್ಟ್ರಾನಿಕ್ ಸಿಟಿ"),
    ("ಮರಾಠಹಳ್ಳಿ", "ಮರಾಠಹಳ್ಳಿ"),
    ("हेब्बल", "हेब्बल"),
    ("सिल्क बोर्ड", "सिल्क बोर्ड"),
    ("मराठाहल्ली", "मराठाहल्ली"),
    ("इलेक्ट्रॉनिक सिटी", "इलेक्ट्रॉनिक सिटी"),
)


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
    if earliest_index is not None:
        words = text[:earliest_index].strip(" ,.-").split()
        if words:
            return _clean_phrase(" ".join(words[-6:]))

    # Romanized Kanglish / Hinglish / Tanglish postpositions ("Silk Board hatira ...").
    roman_match = _ROMAN_MARKERS.search(text)
    if roman_match and roman_match.start() > 0:
        words = text[:roman_match.start()].strip(" ,.-").split()
        if words:
            return _clean_phrase(" ".join(words[-6:]))

    for needle, label in _KNOWN_LANDMARKS:
        if _latin_hit(text, needle):
            return label

    return None


def extract(text: str, language: str = "en-IN") -> dict:
    category = extract_category(text)
    return {
        "category": category,
        "category_label": CATEGORY_LABELS[category],
        "vehicles": extract_vehicles(text),
        "location_label": extract_location_label(text),
        "method": "rule_based",
    }
