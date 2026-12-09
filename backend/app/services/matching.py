"""Explainable multimodal matching engine with proportional weight redistribution."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Any, Optional

from app.config import Settings
from app.services.multilingual import normalize_multilingual_text

_STOPWORDS = {
    "a", "an", "the", "and", "or", "with", "for", "of", "in", "on", "at", "to", "from", "by", "is", "was", "it",
    "this", "that", "my", "unspecified", "unknown", "item", "report", "campus",
}


@dataclass(frozen=True)
class MatchEvaluation:
    compatible: bool
    score: float
    strength: str
    metrics: dict[str, float]
    reasons: list[str]
    missing_evidence: list[str]


def _tokenize(text: str) -> set[str]:
    norm = normalize_multilingual_text(text or "")["normalized"]
    tokens = re.findall(r"[a-z0-9]+", norm)
    return {t for t in tokens if len(t) > 1 and t not in _STOPWORDS}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def _seq_ratio(a: str, b: str) -> float:
    a_clean = re.sub(r"\s+", " ", (a or "").lower().strip())
    b_clean = re.sub(r"\s+", " ", (b or "").lower().strip())
    if not a_clean or not b_clean:
        return 0.0
    return SequenceMatcher(None, a_clean, b_clean).ratio()


def _dhash_similarity(hex_a: str, hex_b: str) -> float:
    """Return [0, 1] similarity from 64-bit dHash Hamming distance."""
    try:
        xor = int(hex_a, 16) ^ int(hex_b, 16)
        dist = xor.bit_count()
        return max(0.0, 1.0 - (dist / 40.0))
    except Exception:
        return 0.0


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(x * y for x, y in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(x * x for x in vec_a))
    norm_b = math.sqrt(sum(y * y for y in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (norm_a * norm_b)))


def _parse_report_datetime(date_str: str, time_str: str) -> tuple[Optional[datetime], bool]:
    """Parse YYYY-MM-DD and optional HH:mm; return (datetime, has_time)."""
    if not date_str:
        return None, False
    try:
        if time_str and re.match(r"^\d{2}:\d{2}$", time_str.strip()):
            dt = datetime.strptime(f"{date_str.strip()} {time_str.strip()}", "%Y-%m-%d %H:%M")
            return dt.replace(tzinfo=timezone.utc), True
        dt = datetime.strptime(date_str.strip(), "%Y-%m-%d").replace(hour=12, tzinfo=timezone.utc)
        return dt, False
    except ValueError:
        return None, False


def _is_meaningful(val: str) -> bool:
    clean = (val or "").strip().lower()
    return bool(clean) and clean not in {"unspecified", "unknown", "n/a", "none", "-"}


def score_visual_signal(lost: dict[str, Any], found: dict[str, Any]) -> tuple[Optional[float], list[str], list[str]]:
    """Compute visual similarity [0..100] when both reports carry image visual features."""
    vf_lost = lost.get("visual_features")
    vf_found = found.get("visual_features")
    if not vf_lost or not vf_found:
        return None, [], ["No photo provided for one or both reports; visual weight redistributed proportionally."]

    dhash_sim = _dhash_similarity(vf_lost.get("dhash", ""), vf_found.get("dhash", ""))
    hist_sim = _cosine_similarity(vf_lost.get("color_histogram", []), vf_found.get("color_histogram", []))

    ai_lost = lost.get("ai_attributes") or {}
    ai_found = found.get("ai_attributes") or {}
    tags_lost = _tokenize(" ".join(ai_lost.get("visual_tags", [])) + " " + ai_lost.get("description", ""))
    tags_found = _tokenize(" ".join(ai_found.get("visual_tags", [])) + " " + ai_found.get("description", ""))

    if tags_lost and tags_found:
        tag_sim = _jaccard(tags_lost, tags_found)
        combined = 0.35 * dhash_sim + 0.40 * hist_sim + 0.25 * tag_sim
        reason = "Visual comparison combines perceptual structure, colour distribution, and extracted photo attributes."
    else:
        combined = 0.45 * dhash_sim + 0.55 * hist_sim
        reason = "Visual comparison reflects perceptual image hash and colour distribution."

    score = round(max(0.0, min(100.0, combined * 100.0)), 1)
    return score, [reason], []


def score_description_signal(lost: dict[str, Any], found: dict[str, Any]) -> tuple[float, list[str], list[str]]:
    """Compute description, name, brand, and colour similarity [0..100]."""
    reasons: list[str] = []
    missing: list[str] = []

    name_tokens_l = _tokenize(lost.get("name", ""))
    name_tokens_f = _tokenize(found.get("name", ""))
    name_jaccard = _jaccard(name_tokens_l, name_tokens_f)
    name_seq = _seq_ratio(lost.get("name", ""), found.get("name", ""))
    name_sim = 0.65 * name_jaccard + 0.35 * name_seq

    desc_l = " ".join(
        filter(
            None,
            [
                lost.get("description", ""),
                (lost.get("ai_attributes") or {}).get("description", ""),
            ],
        )
    )
    desc_f = " ".join(
        filter(
            None,
            [
                found.get("description", ""),
                (found.get("ai_attributes") or {}).get("description", ""),
            ],
        )
    )
    desc_tokens_l = _tokenize(desc_l)
    desc_tokens_f = _tokenize(desc_f)
    desc_jaccard = _jaccard(desc_tokens_l, desc_tokens_f)
    desc_seq = _seq_ratio(desc_l, desc_f)
    desc_sim = 0.65 * desc_jaccard + 0.35 * desc_seq

    base = 0.45 * name_sim + 0.55 * desc_sim

    # Colour adjustment (cross-lingual aware)
    col_l = normalize_multilingual_text(lost.get("colour") or "")["normalized"]
    col_f = normalize_multilingual_text(found.get("colour") or "")["normalized"]
    if _is_meaningful(col_l) and _is_meaningful(col_f):
        if col_l == col_f or col_l in col_f or col_f in col_l:
            base = min(1.0, base + 0.18)
            reasons.append(f"Both reports indicate matching colour ({lost.get('colour')}).")
        else:
            base = max(0.0, base - 0.22)
            reasons.append(f"Colour mismatch noted ({lost.get('colour')} vs {found.get('colour')}).")
    else:
        missing.append("Colour was not specified on one or both reports.")

    # Brand adjustment
    brand_l = (lost.get("brand") or "").strip().lower()
    brand_f = (found.get("brand") or "").strip().lower()
    if _is_meaningful(brand_l) and _is_meaningful(brand_f):
        if brand_l == brand_f or brand_l in brand_f or brand_f in brand_l:
            base = min(1.0, base + 0.16)
            reasons.append(f"Matching brand reported ({lost.get('brand')}).")
        else:
            base = max(0.0, base - 0.25)
            reasons.append(f"Brand mismatch noted ({lost.get('brand')} vs {found.get('brand')}).")

    if name_sim >= 0.45 or desc_sim >= 0.35:
        reasons.append("Item names and descriptions share meaningful descriptive keywords.")

    return round(max(0.0, min(100.0, base * 100.0)), 1), reasons, missing


def score_location_signal(lost: dict[str, Any], found: dict[str, Any]) -> tuple[float, list[str], list[str]]:
    """Compute location compatibility [0..100] across campus, building, and specific spot."""
    reasons: list[str] = []
    missing: list[str] = []

    campus_l = normalize_multilingual_text(lost.get("campus") or "")["normalized"]
    campus_f = normalize_multilingual_text(found.get("campus") or "")["normalized"]
    campus_sim = _seq_ratio(campus_l, campus_f)
    if campus_l == campus_f or campus_sim >= 0.85:
        score = 65.0
        reasons.append(f"Both reports occurred at the same campus/venue ({lost.get('campus')}).")
    elif _jaccard(_tokenize(campus_l), _tokenize(campus_f)) > 0.3:
        score = 45.0
        reasons.append("Reports share overlapping campus/venue terms.")
    else:
        return 12.0, [f"Different campuses reported ({lost.get('campus')} vs {found.get('campus')})."], []

    bld_l = normalize_multilingual_text(lost.get("building") or "")["normalized"]
    bld_f = normalize_multilingual_text(found.get("building") or "")["normalized"]
    if _is_meaningful(bld_l) and _is_meaningful(bld_f):
        bld_sim = max(_seq_ratio(bld_l, bld_f), _jaccard(_tokenize(bld_l), _tokenize(bld_f)))
        if bld_sim >= 0.7:
            score += 22.0
            reasons.append(f"Building details align ({lost.get('building')}).")
        else:
            score -= 10.0
    else:
        missing.append("Building detail missing on one or both reports.")

    loc_l = normalize_multilingual_text(lost.get("location") or "")["normalized"]
    loc_f = normalize_multilingual_text(found.get("location") or "")["normalized"]
    if _is_meaningful(loc_l) and _is_meaningful(loc_f):
        loc_sim = max(_seq_ratio(loc_l, loc_f), _jaccard(_tokenize(loc_l), _tokenize(loc_f)))
        if loc_sim >= 0.45:
            score += 13.0
        elif loc_sim >= 0.2:
            score += 6.0
    else:
        missing.append("Specific location note missing on one or both reports.")

    return round(max(0.0, min(100.0, score)), 1), reasons, missing


def score_timestamp_signal(
    lost: dict[str, Any],
    found: dict[str, Any],
    max_window_days: int = 60,
) -> tuple[bool, float, list[str], list[str]]:
    """Compute timestamp compatibility [0..100] and whether candidate passes temporal filter."""
    dt_lost, has_t_lost = _parse_report_datetime(lost.get("date", ""), lost.get("time", ""))
    dt_found, has_t_found = _parse_report_datetime(found.get("date", ""), found.get("time", ""))
    if not dt_lost or not dt_found:
        return True, 50.0, [], ["Date or time could not be precisely compared."]

    missing: list[str] = []
    if not (has_t_lost and has_t_found):
        missing.append("Approximate time omitted on one or both reports.")

    delta_hours = (dt_found - dt_lost).total_seconds() / 3600.0
    delta_days = delta_hours / 24.0

    # Found more than 7 days before reported lost -> incompatible
    if delta_days < -7.0 or abs(delta_days) > max_window_days:
        return False, 0.0, ["Report dates fall outside compatible recovery timeline."], missing

    if -7.0 <= delta_days < -1.0:
        return True, 18.0, ["Found date precedes lost date; treated as low temporal compatibility."], missing
    if -24.0 <= delta_hours < 0:
        return True, 60.0, ["Found and lost timestamps are within 24 hours."], missing
    if 0 <= delta_hours <= 6:
        return True, 96.0, [f"Found within {max(1, int(round(delta_hours * 60)))} minutes to a few hours after lost report."], missing
    if delta_hours <= 48:
        return True, 88.0, ["Found within 48 hours of the lost report."], missing
    if delta_days <= 7:
        return True, 72.0, [f"Found within {int(round(delta_days))} days of the lost report."], missing
    if delta_days <= 21:
        return True, 52.0, [f"Found {int(round(delta_days))} days after the lost report."], missing
    return True, 30.0, [f"Found {int(round(delta_days))} days after the lost report."], missing


def evaluate_match(
    lost: dict[str, Any],
    found: dict[str, Any],
    settings: Settings,
    weights_override: Optional[dict[str, float]] = None,
) -> MatchEvaluation:
    """Evaluate a lost/found report pair with pre-filtering and proportional weight redistribution."""
    # Category compatibility filter
    cat_l = lost.get("category", "Other")
    cat_f = found.get("category", "Other")
    if cat_l != cat_f and "Other" not in (cat_l, cat_f):
        return MatchEvaluation(
            compatible=False,
            score=0.0,
            strength="weak",
            metrics={"image": 0.0, "description": 0.0, "location": 0.0, "timestamp": 0.0},
            reasons=["Incompatible item categories."],
            missing_evidence=[],
        )

    time_ok, ts_score, ts_reasons, ts_missing = score_timestamp_signal(
        lost, found, max_window_days=settings.match_date_window_days
    )
    if not time_ok:
        return MatchEvaluation(
            compatible=False,
            score=0.0,
            strength="weak",
            metrics={"image": 0.0, "description": 0.0, "location": 0.0, "timestamp": 0.0},
            reasons=ts_reasons,
            missing_evidence=ts_missing,
        )

    vis_score, vis_reasons, vis_missing = score_visual_signal(lost, found)
    desc_score, desc_reasons, desc_missing = score_description_signal(lost, found)
    loc_score, loc_reasons, loc_missing = score_location_signal(lost, found)

    w_cfg = weights_override or {}
    weights = {
        "description": float(w_cfg.get("description", settings.weight_description)),
        "location": float(w_cfg.get("location", settings.weight_location)),
        "timestamp": float(w_cfg.get("timestamp", settings.weight_timestamp)),
    }
    signals = {
        "description": desc_score,
        "location": loc_score,
        "timestamp": ts_score,
    }
    if vis_score is not None:
        weights["image"] = float(w_cfg.get("visual", settings.weight_visual))
        signals["image"] = vis_score

    total_weight = sum(weights.values()) or 1.0
    weighted_sum = sum(signals[k] * (weights[k] / total_weight) for k in signals)
    overall = round(max(0.0, min(100.0, weighted_sum)), 1)

    reasons = vis_reasons + desc_reasons + loc_reasons + ts_reasons
    brand_l = (lost.get("brand") or "").strip().lower()
    brand_f = (found.get("brand") or "").strip().lower()
    brand_mismatch = (
        _is_meaningful(brand_l)
        and _is_meaningful(brand_f)
        and brand_l != brand_f
        and brand_l not in brand_f
        and brand_f not in brand_l
    )
    campus_l = normalize_multilingual_text(lost.get("campus") or "")["normalized"]
    campus_f = normalize_multilingual_text(found.get("campus") or "")["normalized"]
    campus_mismatch = bool(campus_l and campus_f and campus_l != campus_f and _seq_ratio(campus_l, campus_f) < 0.85 and _jaccard(_tokenize(campus_l), _tokenize(campus_f)) <= 0.3)
    if brand_mismatch and campus_mismatch:
        overall = round(max(0.0, overall - 28.0), 1)
        reasons.append("Strong contradiction: both brand and campus differ across reports.")

    if overall >= 75.0:
        strength = "strong"
    elif overall >= 52.0:
        strength = "potential"
    else:
        strength = "weak"

    if not reasons:
        reasons = ["Heuristic comparison completed across available report attributes."]
    missing_evidence = vis_missing + desc_missing + loc_missing + ts_missing

    return MatchEvaluation(
        compatible=overall >= settings.match_min_score,
        score=overall,
        strength=strength,
        metrics={
            "image": vis_score if vis_score is not None else 0.0,
            "description": desc_score,
            "location": loc_score,
            "timestamp": ts_score,
        },
        reasons=reasons,
        missing_evidence=missing_evidence,
    )
