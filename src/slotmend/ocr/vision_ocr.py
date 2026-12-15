"""Local-only Vietnamese chat screenshot OCR:
1) Primary: Local Ollama Vision (default: qwen3-vl:2b on 127.0.0.1:11434) with smart empty-content retry.
2) Zero-download offline fallback (Windows): Built-in Windows WinRT OcrEngine (100% local, zero cloud calls).

Privacy invariants:
- Connects ONLY to localhost (127.0.0.1 / localhost / [::1]) or local Windows OS WinRT API.
- Never sends images to external servers; never logs image contents or extracted chat text.
- Never mutates calendar directly; returns transcribed text for mandatory user review.
"""

from __future__ import annotations

import base64
import os
import re
import subprocess
import sys
import tempfile
from contextlib import suppress
from pathlib import Path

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

OCR_RETRY_PROMPT = (
    "Copy every line of chat text shown in this screenshot verbatim. "
    "Output only the lines of text with no commentary."
)

WINRT_OCR_PS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$ImgPath = $env:SLOTMEND_OCR_TMP_PATH
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await-WinRT($winRtTask, $resultType) {
    $netTask = $asTaskGeneric.MakeGenericMethod($resultType).Invoke($null, @($winRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}

$file = Await-WinRT ([Windows.Storage.StorageFile]::GetFileFromPathAsync($ImgPath)) ([Windows.Storage.StorageFile])
$stream = Await-WinRT ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await-WinRT ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await-WinRT ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])

$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) {
    $langs = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages
    if ($langs.Count -gt 0) {
        $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($langs[0])
    }
}
if ($null -eq $engine) {
    exit 2
}
$result = Await-WinRT ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
foreach ($line in $result.Lines) {
    Write-Output $line.Text
}
"""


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


def _detect_ext(raw_bytes: bytes) -> str:
    if raw_bytes.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if raw_bytes[:4] == b"RIFF":
        return ".webp"
    return ".png"


def is_winrt_ocr_available() -> bool:
    return sys.platform == "win32"


def is_vision_ocr_available(timeout_s: float = 0.5) -> bool:
    url, model = get_ocr_config()
    try:
        with httpx.Client(trust_env=False, timeout=timeout_s) as client:
            resp = client.get(f"{url}/api/tags")
            if resp.status_code == 200:
                models = resp.json().get("models", [])
                names = [str(m.get("name", "")) for m in models]
                if any(
                    n == model or n.startswith(f"{model}:") or model.split(":")[0] in n
                    for n in names
                ):
                    return True
    except Exception:
        pass
    return is_winrt_ocr_available()


def _clean_ocr_text(raw: str) -> str:
    cleaned = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
    cleaned = re.sub(r"^```[a-zA-Z]*\n?", "", cleaned)
    cleaned = re.sub(r"\n?```$", "", cleaned)
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    return "\n".join(lines)


def _merge_wrapped_chat_lines(lines: list[str]) -> str:
    """Re-join soft-wrapped lines inside phone chat bubbles into clean speaker turns."""
    merged: list[str] = []
    speaker_start = re.compile(r"^[A-Za-zÀ-ỹ0-9_.\- ]{1,24}\s*:")
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if not merged or speaker_start.match(line):
            merged.append(line)
        else:
            merged[-1] = f"{merged[-1]} {line}"
    return "\n".join(merged)


def extract_chat_with_winrt_ocr(image_bytes: bytes, timeout_s: float = 15.0) -> OcrExtractResult:
    """Zero-download offline Windows WinRT OCR fallback (temp file deleted immediately in finally)."""
    if sys.platform != "win32":
        return OcrExtractResult(
            ok=False,
            model="windows_winrt_ocr",
            error="Windows WinRT OCR chỉ hỗ trợ trên Windows.",
        )

    ext = _detect_ext(image_bytes)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tf:
            tf.write(image_bytes)
            tmp_path = Path(tf.name)
        env = dict(os.environ)
        env["SLOTMEND_OCR_TMP_PATH"] = str(tmp_path.resolve())
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                WINRT_OCR_PS_SCRIPT,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=timeout_s,
            check=False,
        )
    except Exception:
        return OcrExtractResult(
            ok=False,
            model="windows_winrt_ocr",
            error="Không thể chạy Windows WinRT OCR cục bộ.",
        )
    finally:
        if tmp_path is not None:
            with suppress(Exception):
                tmp_path.unlink(missing_ok=True)

    if proc.returncode != 0:
        return OcrExtractResult(
            ok=False,
            model="windows_winrt_ocr",
            error="Windows WinRT OCR không trả về văn bản từ ảnh này.",
        )

    raw_lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    text = _merge_wrapped_chat_lines(raw_lines)
    if not text:
        return OcrExtractResult(
            ok=False,
            model="windows_winrt_ocr",
            error="Không đọc được dòng chữ nào bằng Windows WinRT OCR.",
        )
    return OcrExtractResult(
        ok=True,
        chat_text=text,
        model="windows_winrt_ocr",
        warnings=[
            "Đã dùng Windows OCR cục bộ sẵn có (không cần Ollama). "
            "Nếu máy chưa cài gói ngôn ngữ tiếng Việt, hãy kiểm tra nhanh dấu tiếng Việt trước khi bấm Phân tích."
        ],
    )


def _call_ollama_vision_once(
    url: str,
    model: str,
    b64_img: str,
    prompt: str,
    temperature: float,
    timeout_s: float,
) -> tuple[str, str]:
    payload = {
        "model": model,
        "stream": False,
        "options": {"temperature": temperature, "num_predict": 2048, "repeat_penalty": 1.1},
        "messages": [
            {
                "role": "user",
                "content": prompt,
                "images": [b64_img],
            }
        ],
    }
    with httpx.Client(trust_env=False, timeout=timeout_s) as client:
        resp = client.post(f"{url}/api/chat", json=payload)
        resp.raise_for_status()
        body = resp.json()
        msg = body.get("message", {})
        return str(msg.get("content", "")), str(msg.get("thinking", ""))


def extract_chat_from_image(
    image_bytes: bytes,
    timeout_s: float = 45.0,
    engine: str = "auto",
) -> OcrExtractResult:
    """Transcribe a chat screenshot locally:
    - engine='auto': tries local Ollama Vision (with smart retry), falls back to offline Windows WinRT OCR.
    - engine='ollama': local Ollama Vision only.
    - engine='winrt': zero-download offline Windows WinRT OCR only.
    """
    valid, reason = validate_image_bytes(image_bytes)
    url, model = get_ocr_config()
    if not valid:
        return OcrExtractResult(ok=False, model=model, error=reason)

    if engine == "winrt":
        return extract_chat_with_winrt_ocr(image_bytes)

    b64_img = base64.b64encode(image_bytes).decode("ascii")
    ollama_reachable = True
    text = ""
    try:
        raw_content, _ = _call_ollama_vision_once(
            url, model, b64_img, OCR_PROMPT, temperature=0.2, timeout_s=timeout_s
        )
        text = _clean_ocr_text(raw_content)
        # Smart retry once if thinking model spent tokens without closing thinking block
        if not text:
            raw_retry, _ = _call_ollama_vision_once(
                url, model, b64_img, OCR_RETRY_PROMPT, temperature=0.4, timeout_s=timeout_s
            )
            text = _clean_ocr_text(raw_retry)
    except Exception:
        ollama_reachable = False

    if text:
        return OcrExtractResult(
            ok=True,
            chat_text=text,
            model=model,
            warnings=[
                "Nội dung trích xuất từ ảnh chụp (OCR cục bộ). Vui lòng kiểm tra nhanh trước khi bấm Phân tích đề xuất."
            ],
        )

    # Automatic offline Windows WinRT fallback in 'auto' mode (never leaves machine!)
    if engine == "auto" and is_winrt_ocr_available():
        winrt_res = extract_chat_with_winrt_ocr(image_bytes)
        if winrt_res.ok:
            if not ollama_reachable:
                winrt_res.warnings.insert(
                    0,
                    f"Ollama ({model} trên 127.0.0.1:11434) chưa chạy; đã tự động chuyển sang Windows OCR cục bộ sẵn có.",
                )
            else:
                winrt_res.warnings.insert(
                    0,
                    f"Mô hình {model} không trả về văn bản; đã tự động chuyển sang Windows OCR cục bộ.",
                )
            return winrt_res

    if not ollama_reachable:
        return OcrExtractResult(
            ok=False,
            model=model,
            error=(
                f"Không thể kết nối OCR cục bộ ({model} trên 127.0.0.1:11434). "
                "Hãy chạy 'ollama serve' và đảm bảo đã tải mô hình cục bộ, hoặc dán văn bản chat thủ công."
            ),
        )
    return OcrExtractResult(
        ok=False,
        model=model,
        error="Không đọc được dòng hội thoại nào từ ảnh chụp. Vui lòng thử ảnh rõ nét hơn hoặc dán chữ thủ công.",
    )
