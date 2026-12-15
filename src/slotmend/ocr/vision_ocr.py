"""Local-only Vietnamese chat screenshot OCR via local Ollama Vision (default: qwen3-vl:2b).

Privacy invariants:
- Connects ONLY to localhost (127.0.0.1 / localhost / [::1]).
- Processes uploaded bytes strictly in memory; never writes user screenshots to disk.
- Never mutates calendar directly; returns transcribed text for mandatory user review.
"""

from __future__ import annotations

import base64
import os
import re

import httpx

from slotmend.contracts import OcrExtractResult

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_OCR_MODEL = "qwen3-vl:2b"
MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MiB

OCR_PROMPT = (
    "Read all Vietnamese chat messages in this image verbatim, one line per message "
    "as 'Speaker: message'. Preserve all Vietnamese diacritics, times, dates, and "
    "venue names accurately. Output ONLY the transcribed lines."
)


def get_ocr_config() -> tuple[str, str]:
    url = os.environ.get("SLOTMEND_OLLAMA_URL", DEFAULT_OLLAMA_URL).rstrip("/")
    model = os.environ.get("SLOTMEND_OCR_MODEL", DEFAULT_OCR_MODEL)
    if not (
        url.startswith("http://127.0.0.1")
        or url.startswith("http://localhost")
        or url.startswith("http://[::1]")
    ):
        url = DEFAULT_OLLAMA_URL
    return url, model


def validate_image_bytes(raw_bytes: bytes) -> tuple[bool, str]:
    """Validate supported image format via magic bytes and enforce size ceiling."""
    if not raw_bytes:
        return False, "Tệp ảnh rỗng."
    if len(raw_bytes) > MAX_IMAGE_BYTES:
        return False, "Ảnh vượt quá giới hạn 10 MB."
    is_png = raw_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    is_jpeg = raw_bytes.startswith(b"\xff\xd8\xff")
    is_webp = raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP"
    if not (is_png or is_jpeg or is_webp):
        return False, "Chỉ hỗ trợ ảnh chụp định dạng PNG, JPEG hoặc WebP."
    return True, "ok"


def is_vision_ocr_available(timeout_s: float = 0.5) -> bool:
    url, model = get_ocr_config()
    try:
        with httpx.Client(trust_env=False, timeout=timeout_s) as client:
            resp = client.get(f"{url}/api/tags")
            if resp.status_code != 200:
                return False
            models = resp.json().get("models", [])
            names = [str(m.get("name", "")) for m in models]
            return any(n == model or n.startswith(f"{model}:") or model.split(":")[0] in n for n in names)
    except Exception:
        return False


def _clean_ocr_text(raw: str) -> str:
    cleaned = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
    cleaned = re.sub(r"^```[a-zA-Z]*\n?", "", cleaned)
    cleaned = re.sub(r"\n?```$", "", cleaned)
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    return "\n".join(lines)


def extract_chat_from_image(
    image_bytes: bytes,
    timeout_s: float = 45.0,
) -> OcrExtractResult:
    """Transcribe a chat screenshot locally using Ollama Vision. Never writes image to disk."""
    valid, reason = validate_image_bytes(image_bytes)
    url, model = get_ocr_config()
    if not valid:
        return OcrExtractResult(ok=False, model=model, error=reason)

    b64_img = base64.b64encode(image_bytes).decode("ascii")
    payload = {
        "model": model,
        "stream": False,
        "options": {"temperature": 0.2, "num_predict": 2048, "repeat_penalty": 1.1},
        "messages": [
            {
                "role": "user",
                "content": OCR_PROMPT,
                "images": [b64_img],
            }
        ],
    }

    try:
        with httpx.Client(trust_env=False, timeout=timeout_s) as client:
            resp = client.post(f"{url}/api/chat", json=payload)
            resp.raise_for_status()
            body = resp.json()
            raw_content = str(body.get("message", {}).get("content", ""))
    except Exception:
        return OcrExtractResult(
            ok=False,
            model=model,
            error=(
                f"Không thể kết nối OCR cục bộ ({model} trên 127.0.0.1:11434). "
                "Hãy chạy 'ollama serve' và đảm bảo đã tải mô hình cục bộ, hoặc dán văn bản chat thủ công."
            ),
        )

    text = _clean_ocr_text(raw_content)
    if not text:
        return OcrExtractResult(
            ok=False,
            model=model,
            error="Không đọc được dòng hội thoại nào từ ảnh chụp. Vui lòng thử ảnh rõ nét hơn hoặc dán chữ thủ công.",
        )

    return OcrExtractResult(
        ok=True,
        chat_text=text,
        model=model,
        warnings=[
            "Nội dung trích xuất từ ảnh chụp (OCR cục bộ). Vui lòng kiểm tra nhanh trước khi bấm Phân tích đề xuất."
        ],
    )
