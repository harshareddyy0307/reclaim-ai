"""Multilingual normalization utilities supporting English, Telugu, and Hindi.

Preserves original user-authored descriptions verbatim while generating normalized
English semantic tokens so the matching engine connects reports across languages.
"""

from __future__ import annotations

import re
from typing import Literal

SupportedLanguage = Literal["en", "te", "hi"]

# Cross-lingual Lost & Found lexicon mapping Telugu & Hindi scripts and common
# Romanized terms to normalized English matching keywords.
_LEXICON: dict[str, str] = {
    # Items - Telugu script
    "వాలెట్": "wallet",
    "పర్సు": "wallet purse",
    "బ్యాగ్": "bag backpack",
    "సంచి": "bag",
    "ఫోన్": "phone mobile",
    "మొబైల్": "mobile phone",
    "లాప్‌టాప్": "laptop",
    "లాప్టాప్": "laptop",
    "తాళాలు": "keys key",
    "తాళం": "key keys",
    "గడియారం": "watch",
    "కళ్ళద్దాలు": "glasses spectacles",
    "కళ్లద్దాలు": "glasses spectacles",
    "గుర్తింపు": "id card",
    "కార్డు": "card",
    "బాటిల్": "bottle",
    "పుస్తకం": "book notebook",
    "గొడుగు": "umbrella",
    "చార్జర్": "charger",
    "ఇయర్‌బడ్స్": "earbuds",
    # Items - Hindi Devanagari
    "बटुआ": "wallet",
    "पर्स": "wallet purse",
    "बैग": "bag backpack",
    "बस्ता": "backpack bag",
    "फ़ोन": "phone mobile",
    "फोन": "phone mobile",
    "मोबाइल": "mobile phone",
    "लैपटॉप": "laptop",
    "चाबी": "key keys",
    "चाबियाँ": "keys key",
    "चाबियां": "keys key",
    "घड़ी": "watch",
    "चश्मा": "glasses spectacles",
    "पहचान": "id card",
    "कार्ड": "card",
    "बोतल": "bottle",
    "किताब": "book notebook",
    "कॉपी": "notebook",
    "छतरी": "umbrella",
    "चार्जर": "charger",
    "ईयरबड्स": "earbuds",
    "हेलमेट": "helmet",
    "ज्वेलरी": "jewelry",
    "अंगूठी": "ring",
    # Materials & Colours - Telugu
    "నల్ల": "black",
    "నలుపు": "black",
    "గోధుమ": "brown",
    "నీలం": "blue",
    "ఎరుపు": "red",
    "తెలుపు": "white",
    "తెల్ల": "white",
    "ఆకుపచ్చ": "green",
    "బూడిద": "grey",
    "వెండి": "silver",
    "బంగారు": "gold",
    "తోలు": "leather",
    "చర్మపు": "leather",
    # Materials & Colours - Hindi
    "काला": "black",
    "काली": "black",
    "काले": "black",
    "भूरा": "brown",
    "भूरी": "brown",
    "नीला": "blue",
    "नीली": "blue",
    "लाल": "red",
    "सफेद": "white",
    "सफ़ेद": "white",
    "हरा": "green",
    "हरी": "green",
    "स्लेटी": "grey",
    "चांदी": "silver",
    "सोना": "gold",
    "चमड़े": "leather",
    "चमड़ा": "leather",
    # Venues & Campus Locations - Telugu & Hindi
    "గ్రంథాలయం": "library",
    "గ్రంథాలయంలో": "library",
    "లైబ్రరీ": "library",
    "క్యాంటీన్": "canteen cafeteria",
    "క్యాంపస్": "campus",
    "తరగతి": "classroom",
    "ల్యాబ్": "lab",
    "హాస్టల్": "hostel",
    "గేట్": "gate",
    "పుस्तकालय": "library",
    "पुस्तकालय": "library",
    "कैंटीन": "canteen cafeteria",
    "कैंपस": "campus",
    "कक्षा": "classroom",
    "प्रयोगशाला": "lab",
    "छात्रावास": "hostel",
    "गेट": "gate",
    # Actions & context
    "పోయింది": "lost",
    "పోగొట్టుకున్నాను": "lost",
    "దొరికింది": "found",
    "खो": "lost",
    "खोया": "lost",
    "मिला": "found",
    "मिली": "found",
    # Common Romanized Telugu/Hindi tokens
    "batua": "wallet",
    "chabi": "key keys",
    "chabiyan": "keys key",
    "ghadi": "watch",
    "chashma": "glasses spectacles",
    "pustak": "book",
    "pustakam": "book",
    "nalupu": "black",
    "tellupu": "white",
    "neelam": "blue",
    "kala": "black",
    "bhoora": "brown",
    "neela": "blue",
    "safed": "white",
    "talalu": "keys key",
    "sanchi": "bag",
    "granthalayam": "library",
    "pustakalaya": "library",
}


def detect_language(text: str, preferred: str = "auto") -> SupportedLanguage:
    """Detect Telugu, Hindi, or English from Unicode script ranges or explicit preference."""
    if preferred in ("en", "te", "hi"):
        # Script still takes priority when text clearly contains Telugu/Devanagari characters
        if any("\u0c00" <= ch <= "\u0c7f" for ch in (text or "")):
            return "te"
        if any("\u0900" <= ch <= "\u097f" for ch in (text or "")):
            return "hi"
        return preferred  # type: ignore[return-value]
    if any("\u0c00" <= ch <= "\u0c7f" for ch in (text or "")):
        return "te"
    if any("\u0900" <= ch <= "\u097f" for ch in (text or "")):
        return "hi"
    return "en"


def normalize_multilingual_text(text: str, language: str = "auto") -> dict[str, str]:
    """Preserve original text while appending normalized English tokens for cross-lingual matching."""
    raw = (text or "").strip()
    detected = detect_language(raw, language)
    if not raw:
        return {"language": detected, "original": "", "normalized": ""}

    expanded_tokens: list[str] = []
    lowered = raw.lower()
    for term, english_equiv in _LEXICON.items():
        if term.isascii():
            if re.search(rf"\b{re.escape(term)}\b", lowered):
                expanded_tokens.extend(english_equiv.split())
        elif term in raw or term in lowered:
            expanded_tokens.extend(english_equiv.split())

    # Include ASCII words from raw text plus deduplicated normalized English equivalents
    ascii_tokens = re.findall(r"[a-z0-9]+", lowered)
    seen: list[str] = []
    for tok in [*ascii_tokens, *expanded_tokens]:
        if tok not in seen:
            seen.append(tok)

    return {
        "language": detected,
        "original": raw,
        "normalized": " ".join(seen),
    }
