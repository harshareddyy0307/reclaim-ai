"""Secure image validation, sanitization, feature extraction, and private blob storage."""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Protocol

from PIL import Image, ImageOps, UnidentifiedImageError

from app.config import Settings

ALLOWED_FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
FORMAT_EXTENSIONS = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}
MAX_PIXELS = 16_000_000


class ImageValidationError(ValueError):
    """Raised when an uploaded image fails security or format checks."""

    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class ProcessedImage:
    content: bytes
    mime_type: str
    extension: str
    content_hash: str
    width: int
    height: int
    dhash: str
    color_histogram: list[float]


def _compute_dhash(img: Image.Image) -> str:
    """Compute a 64-bit difference hash (dHash) for fast perceptual comparison."""
    gray = img.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    pixels = list(gray.get_flattened_data() if hasattr(gray, "get_flattened_data") else gray.getdata())
    bits = []
    for row in range(8):
        offset = row * 9
        for col in range(8):
            bits.append("1" if pixels[offset + col] > pixels[offset + col + 1] else "0")
    return f"{int(''.join(bits), 2):016x}"


def _compute_color_histogram(img: Image.Image) -> list[float]:
    """Compute a normalized 64-bin (4x4x4) RGB color histogram."""
    rgb = img.convert("RGB").resize((64, 64), Image.Resampling.BILINEAR)
    bins = [0] * 64
    pixels = list(rgb.get_flattened_data() if hasattr(rgb, "get_flattened_data") else rgb.getdata())
    for r, g, b in pixels:
        idx = ((r >> 6) << 4) | ((g >> 6) << 2) | (b >> 6)
        bins[idx] += 1
    total = float(len(pixels)) or 1.0
    return [round(c / total, 6) for c in bins]


def _check_magic_bytes(raw: bytes) -> bool:
    """Verify binary signature matches JPEG, PNG, or WebP."""
    if len(raw) < 12:
        return False
    if raw.startswith(b"\xff\xd8\xff"):
        return True
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return True
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return True
    return False


async def read_upload_bounded(upload_file, max_bytes: int) -> bytes:
    """Read an UploadFile in chunks without buffering unbounded payloads into memory."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload_file.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise ImageValidationError(
                "payload_too_large",
                "Choose an image smaller than or equal to 5 MB.",
                413,
            )
        chunks.append(chunk)
    return b"".join(chunks)


def validate_and_sanitize_image(
    raw: bytes,
    max_bytes: int = 5 * 1024 * 1024,
    max_dimension: int = 4096,
    normalized_max_dimension: int = 1600,
) -> ProcessedImage:
    """Validate uploaded bytes, neutralize polyglots/EXIF, resize, and compute visual features."""
    if not raw:
        raise ImageValidationError("empty_file", "Choose a non-empty image.", 422)
    if len(raw) > max_bytes:
        raise ImageValidationError(
            "payload_too_large",
            "Choose an image smaller than or equal to 5 MB.",
            413,
        )
    if not _check_magic_bytes(raw):
        raise ImageValidationError(
            "unsupported_image",
            "Choose a supported image format (JPEG, PNG or WebP).",
            422,
        )

    # Set Pillow decompression bomb guard
    old_max = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        with Image.open(io.BytesIO(raw)) as probe:
            fmt = (probe.format or "").upper()
            if fmt not in ALLOWED_FORMATS:
                raise ImageValidationError(
                    "unsupported_image",
                    "Choose a supported image format (JPEG, PNG or WebP).",
                    422,
                )
            w, h = probe.size
            if w <= 0 or h <= 0 or w > max_dimension or h > max_dimension or (w * h) > MAX_PIXELS:
                raise ImageValidationError(
                    "invalid_dimensions",
                    f"Image dimensions must be within {max_dimension}x{max_dimension} pixels.",
                    422,
                )
            probe.verify()

        # Re-open for actual pixel decode & EXIF orientation normalization + metadata strip
        with Image.open(io.BytesIO(raw)) as img:
            transposed = ImageOps.exif_transpose(img)
            # Convert to clean RGB/RGBA without palette/metadata chunks
            if fmt == "JPEG" or transposed.mode not in ("RGB", "RGBA"):
                clean = transposed.convert("RGB")
            else:
                clean = transposed.copy()

            if max(clean.size) > normalized_max_dimension:
                clean.thumbnail(
                    (normalized_max_dimension, normalized_max_dimension),
                    Image.Resampling.LANCZOS,
                )

            dhash = _compute_dhash(clean)
            histogram = _compute_color_histogram(clean)

            out = io.BytesIO()
            if fmt == "PNG":
                clean.save(out, format="PNG", optimize=True)
            elif fmt == "WEBP":
                clean.save(out, format="WEBP", quality=88, method=4)
            else:
                if clean.mode != "RGB":
                    clean = clean.convert("RGB")
                clean.save(out, format="JPEG", quality=88, optimize=True)

            sanitized = out.getvalue()
            content_hash = hashlib.sha256(sanitized).hexdigest()
            return ProcessedImage(
                content=sanitized,
                mime_type=ALLOWED_FORMATS[fmt],
                extension=FORMAT_EXTENSIONS[fmt],
                content_hash=content_hash,
                width=clean.width,
                height=clean.height,
                dhash=dhash,
                color_histogram=histogram,
            )
    except ImageValidationError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as exc:
        raise ImageValidationError(
            "invalid_image",
            "The uploaded image could not be decoded safely.",
            422,
        ) from exc
    finally:
        Image.MAX_IMAGE_PIXELS = old_max


class MediaStorage(Protocol):
    """Protocol for private blob storage (local filesystem or GCS)."""

    def put_object(self, key: str, content: bytes, content_type: str) -> None: ...
    def get_object(self, key: str) -> Optional[tuple[bytes, str]]: ...
    def delete_object(self, key: str) -> None: ...


class LocalMediaStorage:
    """Private local filesystem storage (outside static web roots)."""

    def __init__(self, base_dir: str | Path) -> None:
        self.base_dir = Path(base_dir).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _safe_path(self, key: str) -> Path:
        clean_key = key.lstrip("/").replace("\\", "/")
        candidate = (self.base_dir / clean_key).resolve()
        if not candidate.is_relative_to(self.base_dir):
            raise ValueError("Invalid media object key")
        return candidate

    def put_object(self, key: str, content: bytes, content_type: str) -> None:
        path = self._safe_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        meta = path.with_suffix(path.suffix + ".mime")
        meta.write_text(content_type, encoding="utf-8")

    def get_object(self, key: str) -> Optional[tuple[bytes, str]]:
        path = self._safe_path(key)
        if not path.is_file():
            return None
        meta = path.with_suffix(path.suffix + ".mime")
        mime = meta.read_text(encoding="utf-8").strip() if meta.is_file() else "application/octet-stream"
        return path.read_bytes(), mime

    def delete_object(self, key: str) -> None:
        path = self._safe_path(key)
        if path.is_file():
            path.unlink()
        meta = path.with_suffix(path.suffix + ".mime")
        if meta.is_file():
            meta.unlink()


class GCSMediaStorage:
    """Private Google Cloud Storage backend with no public ACLs."""

    def __init__(self, bucket_name: str, project_id: Optional[str] = None) -> None:
        from google.cloud import storage

        self._client = storage.Client(project=project_id or None)
        self._bucket = self._client.bucket(bucket_name)

    def put_object(self, key: str, content: bytes, content_type: str) -> None:
        blob = self._bucket.blob(key.lstrip("/"))
        blob.upload_from_string(content, content_type=content_type)

    def get_object(self, key: str) -> Optional[tuple[bytes, str]]:
        blob = self._bucket.blob(key.lstrip("/"))
        if not blob.exists():
            return None
        blob.reload()
        data = blob.download_as_bytes()
        return data, blob.content_type or "application/octet-stream"

    def delete_object(self, key: str) -> None:
        blob = self._bucket.blob(key.lstrip("/"))
        if blob.exists():
            blob.delete()


def create_media_storage(settings: Settings) -> MediaStorage:
    """Instantiate configured private media storage."""
    if settings.media_backend == "gcs":
        if not settings.gcs_bucket_name:
            raise RuntimeError("GCS_BUCKET_NAME must be configured when MEDIA_BACKEND=gcs")
        return GCSMediaStorage(settings.gcs_bucket_name, settings.firestore_project_id or None)
    return LocalMediaStorage(settings.local_media_dir)
