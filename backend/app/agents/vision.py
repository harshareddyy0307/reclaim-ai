"""Vision Intelligence Agent: extracts visual attributes and complementary features."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from app.services.gemini_client import GeminiService


@dataclass(frozen=True)
class VisionInput:
    image_bytes: bytes
    mime_type: str
    image_hash: str
    dhash: str
    color_histogram: list[float]
    width: int
    height: int
    user_id: str = "system"
    run_gemini: bool = True


@dataclass(frozen=True)
class VisionOutput:
    ok: bool
    visual_features: dict[str, Any]
    ai_attributes: Optional[dict[str, Any]]
    cached: bool
    retry_status: str
    message: str


class VisionIntelligenceAgent:
    """Extracts validated attributes via Gemini multimodal AI and complementary visual descriptors."""

    name = "Vision Intelligence Agent"

    def __init__(self, gemini: GeminiService) -> None:
        self.gemini = gemini

    async def run(self, payload: VisionInput) -> VisionOutput:
        visual_features = {
            "dhash": payload.dhash,
            "color_histogram": payload.color_histogram,
            "width": payload.width,
            "height": payload.height,
        }

        if not payload.run_gemini:
            return VisionOutput(
                ok=True,
                visual_features=visual_features,
                ai_attributes=None,
                cached=False,
                retry_status="Local features only",
                message="Extracted perceptual hash and colour signature.",
            )

        res = await self.gemini.analyze_image(
            image_bytes=payload.image_bytes,
            mime_type=payload.mime_type,
            image_hash=payload.image_hash,
            user_id=payload.user_id,
        )
        if not res.ok:
            return VisionOutput(
                ok=False,
                visual_features=visual_features,
                ai_attributes=None,
                cached=res.cached,
                retry_status=res.retry_status,
                message=res.error_message or "Image attribute extraction failed.",
            )

        return VisionOutput(
            ok=True,
            visual_features=visual_features,
            ai_attributes=res.data,
            cached=res.cached,
            retry_status=res.retry_status,
            message=(
                "Retrieved cached visual attributes."
                if res.cached
                else "Extracted item attributes from uploaded photo."
            ),
        )
