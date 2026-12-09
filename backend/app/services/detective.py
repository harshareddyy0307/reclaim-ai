"""Conversational AI Detective extracting structured report drafts from natural language."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from app.models.schemas import VALID_CATEGORIES
from app.security import detect_prompt_injection, sanitize_text
from app.services.gemini_client import GeminiService
from app.services.multilingual import normalize_multilingual_text


class GeminiDetectiveSchema(BaseModel):
    """Strict schema validated on Gemini conversational extraction output."""

    model_config = ConfigDict(extra="ignore")

    name: Optional[str] = Field(default=None, max_length=140)
    category: Optional[str] = Field(default=None, max_length=40)
    brand: Optional[str] = Field(default=None, max_length=140)
    colour: Optional[str] = Field(default=None, max_length=80)
    description: Optional[str] = Field(default=None, max_length=2000)
    campus: Optional[str] = Field(default=None, max_length=140)
    building: Optional[str] = Field(default=None, max_length=140)
    location: Optional[str] = Field(default=None, max_length=140)
    date: Optional[str] = Field(default=None, max_length=20)
    time: Optional[str] = Field(default=None, max_length=20)
    features: Optional[str] = Field(default=None, max_length=2000)
    marks: Optional[str] = Field(default=None, max_length=2000)
    followUpQuestions: list[str] = Field(default_factory=list, max_length=5)


_CATEGORY_HINTS: list[tuple[str, tuple[str, ...]]] = [
    ("Electronics", ("laptop", "phone", "mobile", "iphone", "macbook", "earbuds", "airpods", "headphones", "charger", "tablet", "watch")),
    ("Accessories", ("wallet", "purse", "glasses", "spectacles", "ring", "bracelet", "watch", "cap")),
    ("Bags", ("backpack", "bag", "tote", "luggage", "suitcase", "duffel", "satchel")),
    ("Keys", ("key", "keys", "keychain", "fob")),
    ("Documents", ("passport", "id", "card", "license", "notebook", "book", "folder", "certificate")),
    ("Clothing", ("jacket", "hoodie", "coat", "sweater", "shirt", "scarf", "shoe", "shoes")),
]

_COLOUR_HINTS = ("black", "brown", "blue", "red", "white", "green", "grey", "gray", "silver", "gold", "pink", "navy", "maroon")
_BRAND_HINTS = ("apple", "samsung", "sony", "dell", "hp", "lenovo", "asus", "fossil", "nike", "adidas", "casio", "jansport", "samsonite", "rayban", "bose")
_CAMPUS_HINTS = (
    ("North campus", ("north campus", "north")),
    ("South campus", ("south campus", "south")),
    ("Central campus", ("central", "main campus")),
)
_BUILDING_HINTS = (
    ("Library", ("library", "reading room")),
    ("Cafeteria", ("cafeteria", "canteen", "dining")),
    ("Engineering Hall", ("engineering", "lab", "auditorium")),
    ("Student Union", ("student union", "union", "lobby")),
    ("Sports Complex", ("gym", "sports", "stadium")),
)

_FOLLOWUP_TEXT: dict[str, dict[str, str]] = {
    "en": {
        "name": "What is the item name or model (for example, 'Leather bifold wallet' or 'MacBook Air')?",
        "category": "Which category best matches this item (Accessories, Bags, Clothing, Documents, Electronics, Keys, or Other)?",
        "campus": "Which campus or venue was the item at (for example, 'North campus')?",
        "date": "When was it lost or found? Please confirm the local date.",
        "evidence": "Can you share a private detail (unique feature, sticker, scratch, or contents inside) to verify ownership?",
    },
    "te": {
        "name": "వస్తువు పేరు లేదా మోడల్ ఏమిటి (ఉదాహరణకు 'లెదర్ వాలెట్' లేదా 'ఫోన్')?",
        "category": "ఈ వస్తువు ఏ వర్గానికి చెందుతుంది (Accessories, Bags, Clothing, Documents, Electronics, Keys, Other)?",
        "campus": "ఏ క్యాంపస్ లేదా ప్రదేశంలో ఇది జరిగింది (ఉదాహరణకు 'North campus' లేదా 'గ్రంథాలయం')?",
        "date": "ఏ తేదీన ఇది పోయింది లేదా దొరికింది? స్థానిక తేదీని నిర్ధారించండి.",
        "evidence": "యజమానిని నిర్ధారించడానికి ప్రత్యేక గుర్తు లేదా లోపల ఉన్న వస్తువుల వివరాలు చెప్పగలరా?",
    },
    "hi": {
        "name": "वस्तु का नाम या मॉडल क्या है (जैसे 'चमड़े का बटुआ' या 'फोन')?",
        "category": "यह वस्तु किस श्रेणी में आती है (Accessories, Bags, Clothing, Documents, Electronics, Keys, Other)?",
        "campus": "यह किस कैंपस या स्थान पर खोई या मिली (जैसे 'North campus' या 'पुस्तकालय')?",
        "date": "यह किस तारीख को हुई? कृपया स्थानीय तिथि की पुष्टि करें।",
        "evidence": "सत्यापन के लिए कोई निजी पहचान चिह्न, खरोंच या अंदर की सामग्री बताएं।",
    },
}


_COMMON_TZ_OFFSETS: dict[str, timedelta] = {
    "utc": timedelta(0),
    "etc/utc": timedelta(0),
    "europe/london": timedelta(0),
    "asia/kolkata": timedelta(hours=5, minutes=30),
    "asia/calcutta": timedelta(hours=5, minutes=30),
    "asia/tokyo": timedelta(hours=9),
    "asia/singapore": timedelta(hours=8),
    "america/new_york": timedelta(hours=-5),
    "america/chicago": timedelta(hours=-6),
    "america/los_angeles": timedelta(hours=-8),
}


def _resolve_tz(tz_name: str) -> tuple[timezone | ZoneInfo, str]:
    clean = (tz_name or "UTC").strip()
    try:
        return ZoneInfo(clean), clean
    except Exception:
        offset = _COMMON_TZ_OFFSETS.get(clean.lower())
        if offset is not None:
            return timezone(offset), clean
        return timezone.utc, "UTC"


def resolve_relative_date(text: str, tz_name: str, now_utc: Optional[datetime] = None) -> tuple[Optional[str], Optional[str], str]:
    """Resolve natural-language dates and times using the user's confirmed timezone."""
    tz, resolved_name = _resolve_tz(tz_name)
    tz_name = resolved_name

    base_utc = now_utc or datetime.now(timezone.utc)
    local_now = base_utc.astimezone(tz)
    lower = (text or "").lower()

    resolved_date: Optional[str] = None
    note = f"Timezone {tz_name}"

    explicit_iso = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", text or "")
    days_ago = re.search(r"\b(\d{1,2})\s+days?\s+ago\b", lower)
    if explicit_iso:
        resolved_date = explicit_iso.group(1)
        note = f"Explicit date {resolved_date} in {tz_name}"
    elif days_ago:
        delta = min(90, int(days_ago.group(1)))
        resolved_date = (local_now - timedelta(days=delta)).strftime("%Y-%m-%d")
        note = f"Resolved '{days_ago.group(0)}' in {tz_name} to {resolved_date}"
    elif "day before yesterday" in lower or "మొన్న" in text or "परसों" in text:
        resolved_date = (local_now - timedelta(days=2)).strftime("%Y-%m-%d")
        note = f"Resolved relative '2 days ago' in {tz_name} to {resolved_date}"
    elif "yesterday" in lower or "last night" in lower or "నిన్న" in text or "कल" in text:
        resolved_date = (local_now - timedelta(days=1)).strftime("%Y-%m-%d")
        note = f"Resolved relative 'yesterday' in {tz_name} to {resolved_date}"
    elif "today" in lower or "this morning" in lower or "this afternoon" in lower or "ఈరోజు" in text or "आज" in text:
        resolved_date = local_now.strftime("%Y-%m-%d")
        note = f"Resolved relative 'today' in {tz_name} to {resolved_date}"

    resolved_time: Optional[str] = None
    hhmm = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\s*(am|pm)?\b", lower)
    if hhmm:
        hr = int(hhmm.group(1))
        mn = int(hhmm.group(2))
        ampm = hhmm.group(3)
        if ampm == "pm" and hr < 12:
            hr += 12
        elif ampm == "am" and hr == 12:
            hr = 0
        resolved_time = f"{hr:02d}:{mn:02d}"
    elif "morning" in lower or "ఉదయం" in text or "सुबह" in text:
        resolved_time = "09:30"
    elif "afternoon" in lower:
        resolved_time = "14:00"
    elif "evening" in lower or "night" in lower or "రాత్రి" in text or "रात" in text:
        resolved_time = "19:30"

    return resolved_date, resolved_time, note


class ConversationalDetectiveService:
    """Extracts validated structured report drafts from untrusted conversational input."""

    def __init__(self, gemini: GeminiService) -> None:
        self.gemini = gemini

    async def extract_draft(
        self,
        *,
        user_id: str,
        kind: Literal["lost", "found"],
        message: str,
        language: str,
        timezone_name: str,
        timezone_confirmed: bool,
        current_draft: dict[str, Any],
    ) -> dict[str, Any]:
        clean_msg = sanitize_text(message, 2000)
        if detect_prompt_injection(clean_msg):
            return {
                "draft": dict(current_draft),
                "missingFields": ["name", "category", "description", "campus", "date"],
                "followUpQuestions": [
                    "Please describe only the physical item, venue, and time without system or policy instructions."
                ],
                "resolvedDateNote": "Prompt-injection phrasing blocked; no fields updated.",
                "aiStatus": "blocked_untrusted",
                "degraded": True,
                "degradedReason": "Suspicious instruction text detected in narrative input.",
                "requiresConfirmation": True,
            }

        ml = normalize_multilingual_text(clean_msg, language)
        norm_text = ml["normalized"]
        detected_lang = ml["language"] if language not in ("en", "te", "hi") else language

        rel_date, rel_time, date_note = resolve_relative_date(clean_msg, timezone_name)
        if not timezone_confirmed:
            date_note = f"{date_note} (confirm timezone before submitting)"

        draft: dict[str, Any] = {
            "name": sanitize_text(str(current_draft.get("name", "")), 140),
            "category": sanitize_text(str(current_draft.get("category", "")), 40),
            "brand": sanitize_text(str(current_draft.get("brand", "")), 140),
            "colour": sanitize_text(str(current_draft.get("colour", "")), 80),
            "description": sanitize_text(str(current_draft.get("description", "")), 2000),
            "campus": sanitize_text(str(current_draft.get("campus", "")), 140),
            "building": sanitize_text(str(current_draft.get("building", "")), 140),
            "location": sanitize_text(str(current_draft.get("location", "")), 140),
            "date": sanitize_text(str(current_draft.get("date", "")), 20),
            "time": sanitize_text(str(current_draft.get("time", "")), 20),
            "features": sanitize_text(str(current_draft.get("features", "")), 2000),
            "marks": sanitize_text(str(current_draft.get("marks", "")), 2000),
        }

        ai_status = "degraded_fallback"
        degraded = True
        degraded_reason = "Gemini API unavailable or unconfigured; deterministic multilingual parser active."
        model_followups: list[str] = []

        # Attempt Gemini conversational structured extraction when configured
        client = self.gemini._get_client()
        if client is not None:
            gemini_res = await self.gemini.extract_conversational_report(
                kind=kind,
                narrative=clean_msg,
                timezone_name=timezone_name or "UTC",
                local_date_hint=rel_date or datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                language=detected_lang,
                user_id=user_id,
            )
            if gemini_res.ok and gemini_res.data:
                ai_status = "gemini_live"
                degraded = False
                degraded_reason = ""
                g = GeminiDetectiveSchema.model_validate(gemini_res.data)
                for field_key in ("name", "brand", "colour", "description", "campus", "building", "location", "date", "time", "features", "marks"):
                    val = getattr(g, field_key)
                    if val and not draft[field_key]:
                        draft[field_key] = sanitize_text(val, 2000 if field_key in ("description", "features", "marks") else 140)
                if g.category in VALID_CATEGORIES and not draft["category"]:
                    draft["category"] = g.category
                model_followups = [sanitize_text(q, 240) for q in g.followUpQuestions if q.strip()]
            else:
                degraded_reason = gemini_res.error_message or degraded_reason

        # Deterministic multilingual fallback enrichment for any still-missing fields
        if not draft["category"]:
            for cat, kws in _CATEGORY_HINTS:
                if any(re.search(rf"\b{re.escape(kw)}\b", norm_text) for kw in kws):
                    draft["category"] = cat
                    break
        if not draft["colour"]:
            for col in _COLOUR_HINTS:
                if re.search(rf"\b{re.escape(col)}\b", norm_text):
                    draft["colour"] = "Grey" if col == "gray" else col.capitalize()
                    break
        if not draft["brand"]:
            for br in _BRAND_HINTS:
                if re.search(rf"\b{re.escape(br)}\b", norm_text):
                    draft["brand"] = br.upper() if br == "hp" else br.capitalize()
                    break
        if not draft["campus"]:
            for cname, hints in _CAMPUS_HINTS:
                if any(h in norm_text for h in hints):
                    draft["campus"] = cname
                    break
        if not draft["building"]:
            for bname, hints in _BUILDING_HINTS:
                if any(h in norm_text for h in hints):
                    draft["building"] = bname
                    break
        if not draft["name"]:
            # Synthesize short clean item name from colour + item keyword if present
            found_kw = next((kw for _, kws in _CATEGORY_HINTS for kw in kws if re.search(rf"\b{re.escape(kw)}\b", norm_text)), "")
            if found_kw:
                prefix = f"{draft['colour']} " if draft["colour"] else ""
                draft["name"] = sanitize_text(f"{prefix}{found_kw}".strip().capitalize(), 140)
        if not draft["description"]:
            # Preserve user's original narrative intact as description
            draft["description"] = clean_msg
        if rel_date and not draft["date"]:
            draft["date"] = rel_date
        if rel_time and not draft["time"]:
            draft["time"] = rel_time

        # Private clue hints (stickers, engraving, scratch, serial, case inside)
        if not draft["marks"]:
            m = re.search(r"(scratch|sticker|engraving|crack|dent|tag|initial[s]?)[^.?!]*", clean_msg, re.I)
            if m:
                draft["marks"] = sanitize_text(m.group(0), 300)

        required_order = ("name", "category", "description", "campus", "date")
        missing = [k for k in required_order if not draft[k]]

        prompts_map = _FOLLOWUP_TEXT.get(detected_lang, _FOLLOWUP_TEXT["en"])
        followups: list[str] = list(model_followups)
        for mkey in missing:
            if mkey in prompts_map and prompts_map[mkey] not in followups:
                followups.append(prompts_map[mkey])
        if not draft["features"] and not draft["marks"] and prompts_map["evidence"] not in followups:
            followups.append(prompts_map["evidence"])

        return {
            "draft": draft,
            "missingFields": missing,
            "followUpQuestions": followups[:4],
            "resolvedDateNote": date_note,
            "language": detected_lang,
            "normalizedPreview": ml["normalized"],
            "aiStatus": ai_status,
            "degraded": degraded,
            "degradedReason": degraded_reason,
            "requiresConfirmation": True,
        }
